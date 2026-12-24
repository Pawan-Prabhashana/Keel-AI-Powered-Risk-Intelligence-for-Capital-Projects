-- SQLite schema (ported from create_table.sql / SQL Server)
-- Type mapping: IDENTITY -> AUTOINCREMENT, VARCHAR/NVARCHAR -> TEXT,
-- DATETIME DEFAULT GETDATE() -> TEXT DEFAULT CURRENT_TIMESTAMP,
-- UNIQUEIDENTIFIER -> TEXT, BIT -> INTEGER, DECIMAL -> REAL, DATE -> TEXT (ISO).

PRAGMA foreign_keys = ON;

CREATE TABLE dim_project (
    project_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    project_code    TEXT NOT NULL UNIQUE,
    project_name    TEXT NOT NULL,
    project_country TEXT,
    project_location TEXT,
    created_date    TEXT DEFAULT CURRENT_TIMESTAMP,
    modified_date   TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE dim_work_package (
    work_package_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    work_package_code TEXT NOT NULL UNIQUE,
    work_package_name TEXT NOT NULL,
    wbs               TEXT,
    created_date      TEXT DEFAULT CURRENT_TIMESTAMP,
    modified_date     TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE dim_equipment (
    equipment_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_code TEXT NOT NULL UNIQUE,
    equipment_name TEXT NOT NULL,
    equipment_type TEXT,
    specifications TEXT,
    created_date   TEXT DEFAULT CURRENT_TIMESTAMP,
    modified_date  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE dim_milestone (
    milestone_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    milestone_number      TEXT,
    milestone_activity    TEXT NOT NULL,
    milestone_description TEXT,
    created_date          TEXT DEFAULT CURRENT_TIMESTAMP,
    modified_date         TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (milestone_activity, milestone_description)
);

CREATE TABLE dim_supplier (
    supplier_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_number TEXT NOT NULL UNIQUE,
    supplier_name   TEXT NOT NULL,
    contact_name    TEXT,
    contact_number  TEXT,
    email_address   TEXT,
    created_date    TEXT DEFAULT CURRENT_TIMESTAMP,
    modified_date   TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE dim_equipment_supplier (
    equipment_supplier_id INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id  INTEGER NOT NULL,
    supplier_id   INTEGER NOT NULL,
    unit_cost     REAL NOT NULL,
    is_preferred  INTEGER DEFAULT 0,
    lead_time_days INTEGER,
    remarks       TEXT,
    created_date  TEXT DEFAULT CURRENT_TIMESTAMP,
    modified_date TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (equipment_id) REFERENCES dim_equipment(equipment_id),
    FOREIGN KEY (supplier_id) REFERENCES dim_supplier(supplier_id),
    UNIQUE (equipment_id, supplier_id)
);

CREATE TABLE fact_purchase_order (
    purchase_order_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_order_number TEXT NOT NULL,
    line_item        TEXT,
    project_id       INTEGER NOT NULL,
    work_package_id  INTEGER NOT NULL,
    supplier_id      INTEGER NOT NULL,
    equipment_id     INTEGER NOT NULL,
    short_text       TEXT,
    remarks          TEXT,
    amount           REAL,
    created_date     TEXT DEFAULT CURRENT_TIMESTAMP,
    modified_date    TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (project_id) REFERENCES dim_project(project_id),
    FOREIGN KEY (work_package_id) REFERENCES dim_work_package(work_package_id),
    FOREIGN KEY (supplier_id) REFERENCES dim_supplier(supplier_id),
    FOREIGN KEY (equipment_id) REFERENCES dim_equipment(equipment_id),
    UNIQUE (purchase_order_number, line_item)
);

CREATE TABLE fact_p6_schedule (
    p6_schedule_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id           INTEGER NOT NULL,
    work_package_id      INTEGER NOT NULL,
    equipment_id         INTEGER NOT NULL,
    milestone_id         INTEGER NOT NULL,
    p6_schedule_due_date TEXT NOT NULL,
    created_date         TEXT DEFAULT CURRENT_TIMESTAMP,
    modified_date        TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (project_id) REFERENCES dim_project(project_id),
    FOREIGN KEY (work_package_id) REFERENCES dim_work_package(work_package_id),
    FOREIGN KEY (equipment_id) REFERENCES dim_equipment(equipment_id),
    FOREIGN KEY (milestone_id) REFERENCES dim_milestone(milestone_id)
);

CREATE TABLE fact_equipment_milestone_schedule (
    equipment_milestone_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id      INTEGER NOT NULL,
    project_id        INTEGER NOT NULL,
    work_package_id   INTEGER NOT NULL,
    milestone_id      INTEGER NOT NULL,
    purchase_order_id INTEGER,
    equipment_milestone_due_date TEXT NOT NULL,
    status            TEXT DEFAULT 'Active',
    created_date      TEXT DEFAULT CURRENT_TIMESTAMP,
    modified_date     TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (equipment_id) REFERENCES dim_equipment(equipment_id),
    FOREIGN KEY (project_id) REFERENCES dim_project(project_id),
    FOREIGN KEY (work_package_id) REFERENCES dim_work_package(work_package_id),
    FOREIGN KEY (milestone_id) REFERENCES dim_milestone(milestone_id),
    FOREIGN KEY (purchase_order_id) REFERENCES fact_purchase_order(purchase_order_id)
);

CREATE TABLE dim_manufacturing_location (
    manufacturing_location_id INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id     INTEGER NOT NULL,
    supplier_id      INTEGER NOT NULL,
    location_address TEXT NOT NULL,
    created_date     TEXT DEFAULT CURRENT_TIMESTAMP,
    modified_date    TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (equipment_id) REFERENCES dim_equipment(equipment_id),
    FOREIGN KEY (supplier_id) REFERENCES dim_supplier(supplier_id)
);

CREATE TABLE dim_logistics_info (
    logistics_info_id INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id      INTEGER NOT NULL,
    supplier_id       INTEGER NOT NULL,
    logistics_method  TEXT NOT NULL,
    shipping_port     TEXT,
    receiving_port    TEXT,
    created_date      TEXT DEFAULT CURRENT_TIMESTAMP,
    modified_date     TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (equipment_id) REFERENCES dim_equipment(equipment_id),
    FOREIGN KEY (supplier_id) REFERENCES dim_supplier(supplier_id)
);

-- Agent / logging tables
CREATE TABLE dim_agent_event_log (
    log_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id        TEXT NOT NULL,
    agent_name      TEXT NOT NULL,
    event_time      TEXT NOT NULL,
    action          TEXT NOT NULL,
    result_summary  TEXT,
    user_query      TEXT,
    agent_output    TEXT,
    conversation_id TEXT NOT NULL,
    session_id      TEXT,
    created_date    TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE dim_agent_thinking_log (
    thinking_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_name            TEXT NOT NULL,
    thinking_stage        TEXT NOT NULL,
    thought_content       TEXT NOT NULL,
    thinking_stage_output TEXT,
    agent_output          TEXT,
    conversation_id       TEXT NOT NULL,
    session_id            TEXT,
    agent_ref_id        TEXT,
    model_deployment_name TEXT,
    thread_id             TEXT,
    user_query            TEXT,
    status                TEXT DEFAULT 'success',
    created_date          TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE fact_risk_report (
    report_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    filename        TEXT NOT NULL,
    blob_url        TEXT NOT NULL,
    report_type     TEXT DEFAULT 'comprehensive',
    created_date    TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ---------------------------------------------------------------------------
-- Agent memory / reasoning persistence (Phase 1)
--
-- shipment_id is the business key of the equipment shipment being watched
-- (dim_equipment.equipment_code today). It is TEXT and intentionally not a
-- foreign key: there is no shipment table yet, and findings must survive the
-- shipment rows they describe.
-- ---------------------------------------------------------------------------

-- One row per full agent pass over the portfolio.
CREATE TABLE monitor_run (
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

CREATE INDEX idx_monitor_run_started_at ON monitor_run(started_at);
CREATE INDEX idx_monitor_run_status     ON monitor_run(status);

-- Every risk finding an agent produces for a shipment, over time.
CREATE TABLE finding_history (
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

CREATE INDEX idx_finding_history_shipment    ON finding_history(shipment_id);
CREATE INDEX idx_finding_history_run         ON finding_history(monitor_run_id);
CREATE INDEX idx_finding_history_created_at  ON finding_history(created_at);
CREATE INDEX idx_finding_history_status      ON finding_history(status);
CREATE INDEX idx_finding_history_domain      ON finding_history(risk_domain);
-- Drives the "history for this shipment, newest first" read path.
CREATE INDEX idx_finding_history_shipment_created
    ON finding_history(shipment_id, created_at);

-- The step-by-step "why" behind a finding.
CREATE TABLE reasoning_trace (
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

CREATE INDEX idx_reasoning_trace_finding    ON reasoning_trace(finding_id);
CREATE INDEX idx_reasoning_trace_created_at ON reasoning_trace(created_at);

-- A human's decision on an escalated finding.
CREATE TABLE human_feedback (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    finding_id            INTEGER NOT NULL,
    decision              TEXT NOT NULL
                          CHECK (decision IN ('approved', 'overridden', 'dismissed')),
    reviewer_note         TEXT,
    corrected_is_material INTEGER CHECK (corrected_is_material IN (0, 1)),
    created_at            TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (finding_id) REFERENCES finding_history(id) ON DELETE CASCADE
);

CREATE INDEX idx_human_feedback_finding    ON human_feedback(finding_id);
CREATE INDEX idx_human_feedback_created_at ON human_feedback(created_at);
CREATE INDEX idx_human_feedback_decision   ON human_feedback(decision);

-- Findings across shipments that share one root cause.
CREATE TABLE correlation_group (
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

CREATE INDEX idx_correlation_group_cause_type ON correlation_group(cause_type);
CREATE INDEX idx_correlation_group_created_at ON correlation_group(created_at);
CREATE INDEX idx_correlation_group_run        ON correlation_group(monitor_run_id);

CREATE TABLE correlation_member (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    correlation_group_id INTEGER NOT NULL,
    finding_id           INTEGER NOT NULL,
    created_at           TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (correlation_group_id) REFERENCES correlation_group(id) ON DELETE CASCADE,
    FOREIGN KEY (finding_id) REFERENCES finding_history(id) ON DELETE CASCADE,
    UNIQUE (correlation_group_id, finding_id)
);

CREATE INDEX idx_correlation_member_group   ON correlation_member(correlation_group_id);
CREATE INDEX idx_correlation_member_finding ON correlation_member(finding_id);
