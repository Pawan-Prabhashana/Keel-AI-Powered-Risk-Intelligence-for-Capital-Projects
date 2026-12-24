-- Keel schema (SQLite). Bump SCHEMA_VERSION in utils/db.py when this changes.
--
-- Dates are ISO text. Timestamps are UTC, "YYYY-MM-DD HH:MM:SS".

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------------
-- Portfolio
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS project (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    code               TEXT NOT NULL UNIQUE,
    name               TEXT NOT NULL,
    country            TEXT NOT NULL,
    city               TEXT NOT NULL,
    latitude           REAL NOT NULL,
    longitude          REAL NOT NULL,
    -- What one day of late delivery costs the project.
    delay_cost_per_day REAL NOT NULL CHECK (delay_cost_per_day >= 0)
);

CREATE TABLE IF NOT EXISTS supplier (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    code      TEXT NOT NULL UNIQUE,
    name      TEXT NOT NULL,
    country   TEXT NOT NULL,
    city      TEXT NOT NULL,
    latitude  REAL NOT NULL,
    longitude REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS port (
    code      TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    country   TEXT NOT NULL,
    latitude  REAL NOT NULL,
    longitude REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS shipment (
    id               TEXT PRIMARY KEY,
    project_id       INTEGER NOT NULL REFERENCES project(id),
    supplier_id      INTEGER NOT NULL REFERENCES supplier(id),
    equipment        TEXT NOT NULL,
    category         TEXT NOT NULL,
    mode             TEXT NOT NULL CHECK (mode IN ('ocean', 'air', 'air_charter', 'road')),
    origin_port      TEXT NOT NULL REFERENCES port(code),
    destination_port TEXT NOT NULL REFERENCES port(code),
    incoterm         TEXT NOT NULL,
    value_usd        REAL NOT NULL CHECK (value_usd > 0),
    weight_kg        REAL NOT NULL CHECK (weight_kg > 0),
    order_lines      INTEGER NOT NULL DEFAULT 1,
    ordered_on       TEXT NOT NULL,
    -- The date the construction schedule needs it on site.
    needed_on        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_shipment_project  ON shipment(project_id);
CREATE INDEX IF NOT EXISTS idx_shipment_supplier ON shipment(supplier_id);

CREATE TABLE IF NOT EXISTS shipment_milestone (
    shipment_id TEXT NOT NULL REFERENCES shipment(id) ON DELETE CASCADE,
    seq         INTEGER NOT NULL,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('engineering', 'manufacturing', 'testing',
                                              'dispatch', 'transit', 'delivery')),
    planned_on  TEXT NOT NULL,
    actual_on   TEXT,
    PRIMARY KEY (shipment_id, seq)
);

-- Every forecast date a supplier has ever given for a milestone. The newest
-- row at or before a given moment is what was believed at that moment, so the
-- slip history can be replayed instead of being overwritten.
CREATE TABLE IF NOT EXISTS milestone_forecast (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    shipment_id TEXT NOT NULL,
    seq         INTEGER NOT NULL,
    forecast_on TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    FOREIGN KEY (shipment_id, seq) REFERENCES shipment_milestone(shipment_id, seq)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_milestone_forecast
    ON milestone_forecast(shipment_id, seq, recorded_at);

-- Completed deliveries. Feeds the history features of the delay model.
CREATE TABLE IF NOT EXISTS supplier_delivery (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_id  INTEGER NOT NULL REFERENCES supplier(id),
    destination  TEXT NOT NULL,
    mode         TEXT NOT NULL,
    ordered_on   TEXT NOT NULL,
    scheduled_on TEXT NOT NULL,
    delivered_on TEXT NOT NULL,
    value_usd    REAL NOT NULL,
    weight_kg    REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_supplier_delivery ON supplier_delivery(supplier_id, delivered_on);

-- ---------------------------------------------------------------------------
-- Agent memory: runs, findings, reasoning, feedback, correlation
--
-- finding_history.shipment_id is deliberately not a foreign key: findings are
-- an audit trail and must outlive the shipments they describe.
-- ---------------------------------------------------------------------------

-- One row per full agent pass over the portfolio.
CREATE TABLE IF NOT EXISTS monitor_run (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at       TEXT,
    shipments_checked INTEGER NOT NULL DEFAULT 0,
    items_promoted    INTEGER NOT NULL DEFAULT 0,
    status            TEXT NOT NULL DEFAULT 'running'
                      CHECK (status IN ('running', 'complete', 'failed')),
    notes             TEXT,
    created_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_monitor_run_started_at ON monitor_run(started_at);
CREATE INDEX IF NOT EXISTS idx_monitor_run_status     ON monitor_run(status);

-- Every risk finding an agent produces for a shipment, over time.
CREATE TABLE IF NOT EXISTS finding_history (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    shipment_id    TEXT NOT NULL,
    monitor_run_id INTEGER,
    risk_domain    TEXT NOT NULL
                   CHECK (risk_domain IN ('political', 'tariff', 'logistics', 'schedule')),
    severity       INTEGER NOT NULL DEFAULT 0 CHECK (severity   BETWEEN 0 AND 100),
    confidence     INTEGER NOT NULL DEFAULT 0 CHECK (confidence BETWEEN 0 AND 100),
    verdict_text   TEXT,
    is_material    INTEGER NOT NULL DEFAULT 0 CHECK (is_material IN (0, 1)),
    status         TEXT NOT NULL DEFAULT 'informational'
                   CHECK (status IN ('informational', 'escalated', 'auto_resolved')),
    -- Schedule variance (forecast minus planned, in days) as observed at the
    -- time of this check. Nullable: only set when schedule data was available.
    -- Slip deltas are computed by differencing this across runs - never by
    -- parsing numbers out of verdict_text.
    schedule_variance_days INTEGER,
    -- Why the escalation policy landed on this finding's status: the reason
    -- code, its one-sentence rationale, and the 0-100 queue priority.
    escalation_reason    TEXT,
    escalation_rationale TEXT,
    escalation_priority  INTEGER DEFAULT 0,
    -- Queue-visibility bump for a finding that belongs to a correlation
    -- group. Added to escalation_priority at read time; the policy's own
    -- priority is never overwritten and the finding's status never changes.
    correlation_boost    INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (monitor_run_id) REFERENCES monitor_run(id)
);

CREATE INDEX IF NOT EXISTS idx_finding_history_shipment    ON finding_history(shipment_id);
CREATE INDEX IF NOT EXISTS idx_finding_history_run         ON finding_history(monitor_run_id);
CREATE INDEX IF NOT EXISTS idx_finding_history_created_at  ON finding_history(created_at);
CREATE INDEX IF NOT EXISTS idx_finding_history_status      ON finding_history(status);
CREATE INDEX IF NOT EXISTS idx_finding_history_domain      ON finding_history(risk_domain);
-- Drives the "history for this shipment, newest first" read path.
CREATE INDEX IF NOT EXISTS idx_finding_history_shipment_created
    ON finding_history(shipment_id, created_at);

-- The step-by-step "why" behind a finding.
CREATE TABLE IF NOT EXISTS reasoning_trace (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    finding_id          INTEGER NOT NULL,
    step_index          INTEGER NOT NULL,
    stage               TEXT NOT NULL,
    content             TEXT,
    tool_used           TEXT,
    confidence_at_step  INTEGER CHECK (confidence_at_step BETWEEN 0 AND 100),
    -- Who produced this step: "agent" when the model reported it, "system"
    -- when Keel derived it from stored data. Never blur the two - a derived
    -- step must not be shown as something the agent found.
    origin              TEXT NOT NULL DEFAULT 'system'
                        CHECK (origin IN ('agent', 'system')),
    created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (finding_id) REFERENCES finding_history(id) ON DELETE CASCADE,
    UNIQUE (finding_id, step_index)
);

CREATE INDEX IF NOT EXISTS idx_reasoning_trace_finding    ON reasoning_trace(finding_id);
CREATE INDEX IF NOT EXISTS idx_reasoning_trace_created_at ON reasoning_trace(created_at);

-- A human's decision on an escalated finding.
CREATE TABLE IF NOT EXISTS human_feedback (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    finding_id            INTEGER NOT NULL,
    decision              TEXT NOT NULL
                          CHECK (decision IN ('approved', 'overridden', 'dismissed')),
    reviewer_note         TEXT,
    corrected_is_material INTEGER CHECK (corrected_is_material IN (0, 1)),
    created_at            TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (finding_id) REFERENCES finding_history(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_human_feedback_finding    ON human_feedback(finding_id);
CREATE INDEX IF NOT EXISTS idx_human_feedback_created_at ON human_feedback(created_at);
CREATE INDEX IF NOT EXISTS idx_human_feedback_decision   ON human_feedback(decision);

-- Findings across shipments that share one root cause.
CREATE TABLE IF NOT EXISTS correlation_group (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    -- The pass that detected this cluster. NULL for hand-authored history
    -- that predates run-scoped correlation. A run's groups are rewritten
    -- when it is re-analysed, keyed by (monitor_run_id, cause_type, cause_label).
    monitor_run_id INTEGER,
    cause_type     TEXT NOT NULL
                   CHECK (cause_type IN ('shared_port', 'shared_route',
                                         'shared_supplier', 'shared_country')),
    cause_label    TEXT NOT NULL,
    shipment_count INTEGER NOT NULL DEFAULT 0,
    max_severity   INTEGER NOT NULL DEFAULT 0 CHECK (max_severity BETWEEN 0 AND 100),
    created_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (monitor_run_id) REFERENCES monitor_run(id)
);

CREATE INDEX IF NOT EXISTS idx_correlation_group_cause_type ON correlation_group(cause_type);
CREATE INDEX IF NOT EXISTS idx_correlation_group_created_at ON correlation_group(created_at);
CREATE INDEX IF NOT EXISTS idx_correlation_group_run        ON correlation_group(monitor_run_id);

CREATE TABLE IF NOT EXISTS correlation_member (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    correlation_group_id INTEGER NOT NULL,
    finding_id           INTEGER NOT NULL,
    created_at           TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (correlation_group_id) REFERENCES correlation_group(id) ON DELETE CASCADE,
    FOREIGN KEY (finding_id) REFERENCES finding_history(id) ON DELETE CASCADE,
    UNIQUE (correlation_group_id, finding_id)
);

CREATE INDEX IF NOT EXISTS idx_correlation_member_group   ON correlation_member(correlation_group_id);
CREATE INDEX IF NOT EXISTS idx_correlation_member_finding ON correlation_member(finding_id);

-- ---------------------------------------------------------------------------
-- Quantitative forecasts and plans
-- ---------------------------------------------------------------------------

-- One simulated forecast per shipment per run, kept so forecasts can be
-- compared over time and scored against what happened.
CREATE TABLE IF NOT EXISTS delivery_forecast (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    shipment_id        TEXT NOT NULL,
    monitor_run_id     INTEGER REFERENCES monitor_run(id) ON DELETE CASCADE,
    as_of              TEXT NOT NULL,
    p_slip             REAL NOT NULL,
    p_miss             REAL NOT NULL,
    p50_on             TEXT NOT NULL,
    p80_on             TEXT NOT NULL,
    p95_on             TEXT NOT NULL,
    expected_days_late REAL NOT NULL,
    expected_cost      REAL NOT NULL,
    UNIQUE (shipment_id, monitor_run_id)
);

CREATE INDEX IF NOT EXISTS idx_delivery_forecast ON delivery_forecast(shipment_id, as_of);

-- A set of mitigation actions Keel proposed. Nothing is ever executed: a plan
-- stays "proposed" until a person approves or rejects it.
CREATE TABLE IF NOT EXISTS mitigation_plan (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    budget          REAL NOT NULL,
    cost            REAL NOT NULL,
    expected_saving REAL NOT NULL,
    actions         TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'proposed'
                    CHECK (status IN ('proposed', 'approved', 'rejected')),
    decision_note   TEXT,
    decided_at      TEXT,
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Assistant transcripts, including which tools ran and the grounding check.
CREATE TABLE IF NOT EXISTS assistant_message (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content         TEXT NOT NULL,
    tool_calls      TEXT NOT NULL DEFAULT '[]',
    grounding       TEXT,
    model           TEXT,
    input_tokens    INTEGER NOT NULL DEFAULT 0,
    output_tokens   INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_assistant_message ON assistant_message(conversation_id, id);
