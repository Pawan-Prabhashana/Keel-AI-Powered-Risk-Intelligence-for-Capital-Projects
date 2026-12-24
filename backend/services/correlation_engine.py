"""Finds risks that are really one risk wearing several shipments' clothes.

An analyst looking at one shipment at a time sees three separate logistics
problems. Looking across the portfolio, they are one port strike. This engine
does that pass: after a monitor run records its findings, it groups shipments
that share a root cause AND are showing related risk in the same run.

WHAT COUNTS AS A SHARED CAUSE (one sentence each):

  shared_port      Two or more shipments whose route touches the same port,
                   each showing logistics or schedule risk - a port problem
                   surfaces as disrupted movement or a slipped date.
  shared_route     Two or more shipments on the same origin->destination lane,
                   each showing logistics risk.
  shared_supplier  Two or more shipments from the same supplier, each showing
                   schedule risk - a supplier problem surfaces as dates moving.
  shared_country   Two or more shipments originating in the same country, each
                   showing political or tariff risk.

The domain filter is the relevance rule: two shipments sharing a port are not
correlated because one has a tariff question and the other a port strike. The
shared cause has to be a plausible explanation for both.

CORRELATION IS ADDITIVE. It never changes a finding's action, never creates a
finding, and never turns an auto-resolved item into an escalation. All it does
is group findings and raise their position in the queue a human already works
through, by a bounded amount, recorded in the trace.
"""

from typing import Any, Dict, List, Optional

from repositories import CorrelationRepo, FindingsRepo
from repositories.reasoning_repo import ReasoningRepo
from services.reasoning_recorder import CORRELATION, correlation_step
from utils import db as _db

# ---------------------------------------------------------------------------
# BANDS - every number the engine depends on, in one tunable block.
# ---------------------------------------------------------------------------

# Distinct shipments needed before a shared cause is a cluster rather than a
# coincidence. Two is the minimum that can be called a pattern.
MIN_GROUP_SIZE = 2

# A finding must be at least this severe to count as evidence of a shared
# cause. Keeps a shipment that is quietly on-track from being swept into a
# cluster because it happens to use the same port.
MIN_MEMBER_SEVERITY = 40

# Queue priority added to a finding that belongs to a correlation group. Small
# and bounded: correlation raises visibility, it does not manufacture urgency.
# Applied on top of the policy's priority at read time - the policy's own
# number is never overwritten.
CORRELATION_PRIORITY_BOOST = 10

# ---------------------------------------------------------------------------

CAUSE_SHARED_PORT = "shared_port"
CAUSE_SHARED_ROUTE = "shared_route"
CAUSE_SHARED_SUPPLIER = "shared_supplier"
CAUSE_SHARED_COUNTRY = "shared_country"

# The relevance rule, as data: which risk domains a given shared cause can
# plausibly explain.
RELEVANT_DOMAINS = {
    CAUSE_SHARED_PORT: ("logistics", "schedule"),
    CAUSE_SHARED_ROUTE: ("logistics",),
    CAUSE_SHARED_SUPPLIER: ("schedule",),
    CAUSE_SHARED_COUNTRY: ("political", "tariff"),
}

# Shipment attributes. Origin country is taken from the shipping port rather
# than dim_manufacturing_location: the sample data holds several unrelated
# manufacturing addresses per item, while the shipping port is consistent.
SHIPMENT_ATTRIBUTES_QUERY = """
SELECT DISTINCT
    eq.equipment_code,
    s.supplier_name,
    s.supplier_number,
    li.shipping_port,
    li.receiving_port
FROM dim_equipment eq
LEFT JOIN dim_logistics_info li ON li.equipment_id = eq.equipment_id
LEFT JOIN dim_supplier s       ON s.supplier_id = li.supplier_id
ORDER BY eq.equipment_code
"""


def _port_name(port: Optional[str]) -> Optional[str]:
    """Normalises "Hamburg, Germany" to "Hamburg"."""
    if not port:
        return None
    return port.split(",")[0].strip() or None


def _country(port: Optional[str]) -> Optional[str]:
    """Pulls the country out of a "City, Country" port string."""
    if not port or "," not in port:
        return None
    return port.split(",")[-1].strip() or None


def _plural(count: int, noun: str) -> str:
    """"1 shipment" / "3 shipments"."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


# cause_type -> the prefix its cause_label carries.
_LABEL_PREFIXES = {
    CAUSE_SHARED_PORT: "Port of ",
    CAUSE_SHARED_ROUTE: "Route: ",
    CAUSE_SHARED_SUPPLIER: "Supplier: ",
    CAUSE_SHARED_COUNTRY: "Origin country: ",
}


def _cause_display(cause_type: str, label: str) -> str:
    """Strips the label prefix so headlines read naturally."""
    prefix = _LABEL_PREFIXES.get(cause_type, "")
    return label[len(prefix):] if prefix and label.startswith(prefix) else label


def _dominant_domain(members: List[Dict[str, Any]]) -> Optional[str]:
    """The domain most of the cluster is showing.

    Ties break toward the domain carrying the worst finding, so a two-domain
    cluster is named after the risk that actually sets its severity.
    """
    if not members:
        return None

    counts: Dict[str, int] = {}
    peaks: Dict[str, int] = {}
    for member in members:
        domain = member["risk_domain"]
        severity = int(member["severity"] or 0)
        counts[domain] = counts.get(domain, 0) + 1
        peaks[domain] = max(peaks.get(domain, 0), severity)

    return sorted(
        counts.items(), key=lambda kv: (-kv[1], -peaks[kv[0]], kv[0])
    )[0][0]


class CorrelationEngine:
    """Groups a run's findings by shared root cause."""

    def __init__(self, connection_string: str = None):
        """Args:
            connection_string: SQLite path handed to the repositories.
        """
        self.connection_string = connection_string
        self.findings = FindingsRepo(connection_string)
        self.correlations = CorrelationRepo(connection_string)

    # -- shipment attributes ------------------------------------------------

    def shipment_attributes(self) -> Dict[str, Dict[str, Any]]:
        """Returns {shipment_id: {supplier, ports, route, country}}.

        Read straight from the schedule tables the schedule plugin exposes,
        without the Semantic Kernel dependency.
        """
        attributes: Dict[str, Dict[str, Any]] = {}
        conn = _db.connect(self.connection_string)
        try:
            for row in conn.execute(SHIPMENT_ATTRIBUTES_QUERY).fetchall():
                code = str(row["equipment_code"])
                if code in attributes:
                    continue

                origin = _port_name(row["shipping_port"])
                destination = _port_name(row["receiving_port"])
                attributes[code] = {
                    "shipment_id": code,
                    "supplier_name": row["supplier_name"],
                    "supplier_number": row["supplier_number"],
                    "origin_port": origin,
                    "destination_port": destination,
                    "ports": [p for p in (origin, destination) if p],
                    "route": f"{origin} -> {destination}" if origin and destination else None,
                    "origin_country": _country(row["shipping_port"]),
                }
        except Exception as e:
            print(f"Error reading shipment attributes: {e}")
        finally:
            conn.close()

        return attributes

    # -- clustering ---------------------------------------------------------

    def _cluster(
        self,
        cause_type: str,
        findings: List[Dict[str, Any]],
        key_for_shipment,
        attributes: Dict[str, Dict[str, Any]],
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Buckets a run's findings by one kind of shared cause.

        Args:
            cause_type: One of the CAUSE_* constants.
            findings: The run's findings.
            key_for_shipment: attrs -> list of keys this shipment belongs to
                (a shipment touches two ports, but has one supplier).
            attributes: Shipment attribute lookup.

        Returns:
            {shared key: [findings]}, before the size rule is applied.
        """
        relevant = RELEVANT_DOMAINS[cause_type]
        buckets: Dict[str, List[Dict[str, Any]]] = {}

        for finding in findings:
            if finding["risk_domain"] not in relevant:
                continue
            if int(finding["severity"] or 0) < MIN_MEMBER_SEVERITY:
                continue

            attrs = attributes.get(str(finding["shipment_id"]))
            if not attrs:
                continue

            for key in key_for_shipment(attrs) or []:
                if key:
                    buckets.setdefault(key, []).append(finding)

        return buckets

    def _headline(
        self,
        cause_type: str,
        label: str,
        shipment_ids: List[str],
        dominant_domain: str,
        max_severity: int,
    ) -> str:
        """Writes the group's one-sentence signal from real member data."""
        ships = _plural(len(shipment_ids), "shipment")
        ids = ", ".join(sorted(shipment_ids))
        name = _cause_display(cause_type, label)

        phrasing = {
            CAUSE_SHARED_PORT: f"{ships} routing through {name}",
            CAUSE_SHARED_ROUTE: f"{ships} on the {name} lane",
            CAUSE_SHARED_SUPPLIER: f"{ships} supplied by {name}",
            CAUSE_SHARED_COUNTRY: f"{ships} originating in {name}",
        }[cause_type]

        return (
            f"{phrasing} ({ids}) are showing {dominant_domain} risk in the same run, "
            f"peaking at severity {max_severity}."
        )

    def _build_group(
        self,
        cause_type: str,
        key: str,
        members: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """Turns a bucket into a group payload, or None if it is too small."""
        shipment_ids = sorted({str(f["shipment_id"]) for f in members})
        if len(shipment_ids) < MIN_GROUP_SIZE:
            return None

        label = {
            CAUSE_SHARED_PORT: f"Port of {key}",
            CAUSE_SHARED_ROUTE: f"Route: {key}",
            CAUSE_SHARED_SUPPLIER: f"Supplier: {key}",
            CAUSE_SHARED_COUNTRY: f"Origin country: {key}",
        }[cause_type]

        # Group severity is the MAX of its members, not a sum: the group is as
        # urgent as its worst-affected shipment. Summing would let a handful of
        # minor findings masquerade as one major one.
        max_severity = max(int(f["severity"] or 0) for f in members)

        dominant_domain = _dominant_domain(members)

        return {
            "cause_type": cause_type,
            "cause_key": key,
            "cause_label": label,
            "shipment_ids": shipment_ids,
            "shipment_count": len(shipment_ids),
            "member_count": len(members),
            "severity": max_severity,
            "dominant_domain": dominant_domain,
            "headline": self._headline(
                cause_type, label, shipment_ids, dominant_domain, max_severity
            ),
            "members": [
                {
                    "finding_id": f["id"],
                    "shipment_id": f["shipment_id"],
                    "risk_domain": f["risk_domain"],
                    "severity": f["severity"],
                    "status": f["status"],
                }
                for f in sorted(members, key=lambda f: -int(f["severity"] or 0))
            ],
        }

    def detect(self, run_id: int) -> List[Dict[str, Any]]:
        """Finds the clusters in a run without writing anything.

        Returns:
            Group payloads, most severe first.
        """
        findings = self.findings.list_for_run(run_id, limit=500)
        if not findings:
            return []

        attributes = self.shipment_attributes()

        buckets = {
            CAUSE_SHARED_PORT: self._cluster(
                CAUSE_SHARED_PORT, findings, lambda a: a["ports"], attributes),
            CAUSE_SHARED_ROUTE: self._cluster(
                CAUSE_SHARED_ROUTE, findings, lambda a: [a["route"]], attributes),
            CAUSE_SHARED_SUPPLIER: self._cluster(
                CAUSE_SHARED_SUPPLIER, findings, lambda a: [a["supplier_name"]], attributes),
            CAUSE_SHARED_COUNTRY: self._cluster(
                CAUSE_SHARED_COUNTRY, findings, lambda a: [a["origin_country"]], attributes),
        }

        groups = []
        for cause_type, keyed in buckets.items():
            for key, members in keyed.items():
                group = self._build_group(cause_type, key, members)
                if group:
                    groups.append(group)

        groups.sort(key=lambda g: (-g["severity"], -g["shipment_count"], g["cause_label"]))
        return groups

    # -- persistence --------------------------------------------------------

    def analyze_run(self, run_id: int) -> List[Dict[str, Any]]:
        """Detects and persists the correlation groups for one run.

        Recomputing a run replaces its groups rather than piling more on, so
        the pass is safe to re-run. Groups from earlier runs are left alone as
        history. Never raises: correlation failing must not break a pass.

        Returns:
            The persisted group payloads, most severe first.
        """
        try:
            groups = self.detect(run_id)
        except Exception as e:
            print(f"Error detecting correlations for run {run_id}: {e}")
            return []

        try:
            # Rewrite this run's groups; members cascade away with them. The
            # boosts go too, so a shipment that drops out of a cluster stops
            # being promoted in the queue.
            self.correlations.delete_groups_for_run(run_id)
            self.findings.clear_correlation_boosts(run_id)

            for group in groups:
                group_id = self.correlations.create_group(
                    cause_type=group["cause_type"],
                    cause_label=group["cause_label"],
                    shipment_count=group["shipment_count"],
                    max_severity=group["severity"],
                    monitor_run_id=run_id,
                )
                self.correlations.add_members(
                    group_id, [m["finding_id"] for m in group["members"]]
                )
                # shipment_count / max_severity are derived, not trusted.
                self.correlations.refresh_stats(group_id)
                group["correlation_group_id"] = group_id

            self._apply_visibility_boost(groups)

            print(
                f"[correlation] run {run_id}: {len(groups)} group(s) "
                + ", ".join(f"{g['cause_label']} x{g['shipment_count']}" for g in groups)
            )
            return groups
        except Exception as e:
            print(f"Error persisting correlations for run {run_id}: {e}")
            return []

    def _apply_visibility_boost(self, groups: List[Dict[str, Any]]) -> int:
        """Marks member findings so the queue sorts them higher.

        Sets finding_history.correlation_boost and appends a CORRELATION step
        to the finding's reasoning chain. This is additive and bounded: the
        policy's own escalation_priority is never overwritten and the
        finding's status/action is untouched. Setting it twice is idempotent.
        """
        boosted = 0
        for group in groups:
            for member in group["members"]:
                finding_id = member["finding_id"]
                try:
                    self.findings.set_correlation_boost(
                        finding_id, CORRELATION_PRIORITY_BOOST
                    )
                    boosted += 1
                except Exception as e:
                    print(f"Error boosting finding {finding_id}: {e}")
                    continue

                try:
                    self._record_correlation_step(finding_id, group)
                except Exception as e:
                    print(f"Error tracing correlation for finding {finding_id}: {e}")
        return boosted

    def _record_correlation_step(self, finding_id: int, group: Dict[str, Any]):
        """Appends the CORRELATION step to a member's reasoning chain.

        Appended at the end of the existing chain, after DECISION, because
        correlation happens after the decision and does not revise it.
        """
        finding = self.findings.get(finding_id)
        if not finding:
            return

        base_priority = int(finding.get("escalation_priority") or 0)
        step = correlation_step(group, base_priority, CORRELATION_PRIORITY_BOOST)

        reasoning = ReasoningRepo(self.connection_string)
        # Re-analysing a run rewrites the step in place rather than stacking
        # copies: the correlation step always sits at the same index.
        existing = reasoning.list_for_finding(finding_id)
        index = next(
            (s["step_index"] for s in existing if s["stage"] == CORRELATION),
            reasoning.next_step_index(finding_id),
        )
        reasoning.upsert(
            finding_id=finding_id,
            step_index=index,
            stage=step["stage"],
            content=step["content"],
            tool_used=step["tool_used"],
            confidence_at_step=step["confidence_at_step"],
            origin=step["origin"],
        )

    # -- reads --------------------------------------------------------------

    def groups_for_run(self, run_id: int) -> List[Dict[str, Any]]:
        """Returns the stored groups for a run, rebuilt into payload shape."""
        payloads = []
        for row in self.correlations.list_groups_for_run(run_id):
            members = self.correlations.list_members(row["id"])
            shipment_ids = sorted({str(m["shipment_id"]) for m in members})

            dominant_domain = _dominant_domain(members)

            payloads.append({
                "correlation_group_id": row["id"],
                "monitor_run_id": row.get("monitor_run_id"),
                "cause_type": row["cause_type"],
                "cause_label": row["cause_label"],
                "shipment_ids": shipment_ids,
                "shipment_count": row["shipment_count"],
                "member_count": len(members),
                "severity": row["max_severity"],
                "dominant_domain": dominant_domain,
                "headline": self._headline(
                    row["cause_type"], row["cause_label"], shipment_ids,
                    dominant_domain or "risk", row["max_severity"],
                ) if shipment_ids else None,
                "created_at": row["created_at"],
                "members": [
                    {
                        "finding_id": m["finding_id"],
                        "shipment_id": m["shipment_id"],
                        "risk_domain": m["risk_domain"],
                        "severity": m["severity"],
                        "status": m["status"],
                    }
                    for m in members
                ],
            })

        payloads.sort(key=lambda g: (-(g["severity"] or 0), g["cause_label"]))
        return payloads

    def groups_for_shipment(self, shipment_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        """Returns the groups a shipment appears in, newest first."""
        return self.correlations.list_groups_for_shipment(str(shipment_id), limit=limit)
