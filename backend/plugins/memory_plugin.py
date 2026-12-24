"""Memory plugin for the risk agents.

Lets an agent read what Keel already knows about a shipment before it commits
to a judgment, so it can say whether a situation is new or recurring.
"""

import json
from semantic_kernel.functions.kernel_function_decorator import kernel_function

from services.memory_service import MemoryService


class MemoryPlugin:
    """A plugin for reading a shipment's prior findings."""

    def __init__(self, connection_string=None):
        self.connection_string = connection_string
        self.memory = MemoryService(connection_string)

    @kernel_function(description="Gets a short plain-text summary of a shipment's prior risk findings")
    def get_history_summary(self, shipment_id: str) -> str:
        """Returns a one-paragraph history summary for a shipment.

        Args:
            shipment_id: The equipment/shipment code, e.g. "123456"

        Returns:
            JSON with the summary text and whether any history exists.
        """
        try:
            print(f"Called get_history_summary for {shipment_id}")
            summary = self.memory.summarize_history(str(shipment_id))
            return json.dumps({
                "shipment_id": str(shipment_id),
                "has_history": self.memory.has_history(str(shipment_id)),
                "summary": summary,
            }, default=str)
        except Exception as e:
            print(f"Error in get_history_summary: {str(e)}")
            return json.dumps({"shipment_id": str(shipment_id), "error": str(e)})

    @kernel_function(description="Gets computed trends for a shipment: severity direction, slip history, recurrence")
    def get_shipment_trends(self, shipment_id: str) -> str:
        """Returns the trend picture for a shipment.

        Every number is computed from stored numeric fields: severity
        trajectories per risk domain with a rising/falling/flat direction,
        incremental and cumulative schedule slips, whether each domain is new
        or recurring, and the repeated_slip / risk_accelerating / chronic flags.

        Args:
            shipment_id: The equipment/shipment code, e.g. "123456"

        Returns:
            JSON with the full trend dict.
        """
        try:
            print(f"Called get_shipment_trends for {shipment_id}")
            return json.dumps(
                self.memory.get_shipment_trends(str(shipment_id)), default=str
            )
        except Exception as e:
            print(f"Error in get_shipment_trends: {str(e)}")
            return json.dumps({"shipment_id": str(shipment_id), "error": str(e)})

    @kernel_function(description="Gets what humans have previously decided about a risk domain on a shipment")
    def get_feedback_context(self, shipment_id: str, risk_domain: str) -> str:
        """Returns the standing human guidance for a shipment and risk domain.

        Tells the agent whether reviewers have repeatedly set this kind of
        risk aside here (so it should require clear new evidence before
        flagging it again) or repeatedly confirmed it.

        Args:
            shipment_id: The equipment/shipment code, e.g. "123456"
            risk_domain: political, tariff, logistics or schedule.

        Returns:
            JSON with the stance, a one-sentence rationale and the counts.
        """
        try:
            print(f"Called get_feedback_context for {shipment_id}/{risk_domain}")
            profile = self.memory.get_feedback_profile(str(shipment_id), risk_domain)
            return json.dumps({
                "shipment_id": str(shipment_id),
                "risk_domain": risk_domain,
                "stance": profile["suggested_stance"],
                "guidance": profile["rationale"],
                "dispositions": profile["dispositions"],
                "requires_new_evidence": (
                    profile["suggested_stance"] == "suppress_unless_new_evidence"
                ),
                "new_evidence_threshold_severity": profile["baseline_severity"],
            }, default=str)
        except Exception as e:
            print(f"Error in get_feedback_context: {str(e)}")
            return json.dumps({
                "shipment_id": str(shipment_id),
                "risk_domain": risk_domain,
                "error": str(e),
            })

    @kernel_function(description="Gets a shipment's recent risk findings, most recent first")
    def get_shipment_history(self, shipment_id: str, limit: int = 10) -> str:
        """Returns the recent findings recorded for a shipment.

        Args:
            shipment_id: The equipment/shipment code, e.g. "123456"
            limit: How many findings to return (most recent first).

        Returns:
            JSON with the finding count and the findings themselves.
        """
        try:
            print(f"Called get_shipment_history for {shipment_id}")
            history = self.memory.get_shipment_history(str(shipment_id), limit=int(limit))
            return json.dumps({
                "shipment_id": str(shipment_id),
                "count": len(history),
                "findings": history,
            }, default=str)
        except Exception as e:
            print(f"Error in get_shipment_history: {str(e)}")
            return json.dumps({"shipment_id": str(shipment_id), "error": str(e)})
