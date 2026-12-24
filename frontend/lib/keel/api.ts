/**
 * The one place the frontend talks to the Keel backend. Every real fetch and
 * every backend response type lives here; pages call these functions and get
 * back the same TS interfaces the Phase 8 placeholder data used, so the
 * presentational components never had to change shape to go live.
 *
 * Base URL is overridable via NEXT_PUBLIC_KEEL_API_URL for deployments where
 * the API isn't on localhost:8000 (the FastAPI app in backend/api/app.py
 * enables CORS from any origin, so a direct browser fetch is fine).
 */

import type {
  Escalation,
  CorrelationGroup,
  CorrelationMember,
  LearningProfile,
  MonitorRun,
  ReasoningStep,
  RiskDomain,
  Shipment,
} from './placeholder';
import type { ReasonCode, Stage } from './tokens';

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_KEEL_API_URL || 'http://localhost:8000';

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      cache: 'no-store',
      ...init,
      headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    });
  } catch {
    throw new ApiError(
      `Could not reach the Keel API at ${API_BASE_URL}${path}. Is the backend running?`,
      0
    );
  }

  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body?.detail ? JSON.stringify(body.detail) : JSON.stringify(body);
    } catch {
      /* body wasn't JSON - fall back to statusText */
    }
    throw new ApiError(`${path} failed (${res.status}): ${detail}`, res.status);
  }

  if (res.status === 204) return undefined as T;
  return res.json();
}

/* ---- Raw backend shapes (snake_case, mirrors services/memory_service.py) */

export interface ApiEscalation {
  finding_id: number;
  shipment_id: string;
  monitor_run_id: number | null;
  risk_domain: RiskDomain;
  severity: number;
  confidence: number;
  is_material: number;
  priority: number;
  correlation_boost: number;
  effective_priority: number;
  reason_code: string | null;
  rationale: string | null;
  verdict_text: string | null;
  schedule_variance_days: number | null;
  created_at: string;
}

export interface ApiReasoningStep {
  step_index: number;
  stage: string;
  content: string;
  tool_used: string | null;
  confidence_at_step: number | null;
  origin: 'agent' | 'system';
  created_at: string;
}

export interface ApiCorrelationMember {
  finding_id: number;
  shipment_id: string;
  risk_domain: RiskDomain;
  severity: number;
  status: string;
}

export interface ApiCorrelationGroup {
  correlation_group_id: number;
  monitor_run_id: number | null;
  cause_type: string;
  cause_label: string;
  shipment_ids: string[];
  shipment_count: number;
  member_count: number;
  severity: number;
  dominant_domain: RiskDomain | null;
  headline: string | null;
  created_at: string;
  members: ApiCorrelationMember[];
}

export interface ApiFindingReasoning {
  finding_id: number;
  shipment_id: string;
  monitor_run_id: number | null;
  risk_domain: RiskDomain;
  severity: number;
  confidence: number;
  is_material: number;
  status: string;
  verdict_text: string | null;
  schedule_variance_days: number | null;
  created_at: string;
  decision: {
    reason_code: string | null;
    rationale: string | null;
    priority: number;
    status: string;
  };
  human_review: {
    decision: string;
    reviewer_note: string | null;
    corrected_is_material: number | null;
    created_at: string;
  } | null;
  correlation: {
    boost: number;
    effective_priority: number;
    groups: unknown[];
  };
  reasoning: ApiReasoningStep[];
}

export interface ApiLearningProfile {
  shipment_id: string;
  domain: RiskDomain;
  suggested_stance: LearningProfile['stance'];
  suggested_confidence_delta: number;
  correction_count: number;
  approval_count: number;
  baseline_severity: number | null;
  rationale: string;
  evidence: number[];
}

export interface ApiLearningSummary {
  active_profile_count: number;
  by_stance: Record<string, number>;
  profiles: ApiLearningProfile[];
}

export interface ApiRun {
  id: number;
  started_at: string;
  finished_at: string | null;
  status: MonitorRun['status'];
  shipments_checked: number;
  items_promoted: number;
  notes: string | null;
  findings: number;
  correlation_groups: number;
}

export interface ApiPortfolio {
  run: {
    id: number;
    started_at: string;
    finished_at: string | null;
    status: MonitorRun['status'];
    shipments_checked: number;
    items_promoted: number;
  } | null;
  correlation_groups: ApiCorrelationGroup[];
  escalations: ApiEscalation[];
  counts: {
    correlation_groups: number;
    correlated_shipments: number;
    escalations: number;
    findings: number;
  };
  correlated_shipments: string[];
}

export interface ApiScheduleRow {
  project_code: string;
  project_country: string;
  equipment_code: string;
  equipment_name: string;
  supplier_name: string;
  shipping_port: string | null;
  receiving_port: string | null;
  manufacturing_location: string | null;
  p6_schedule_due_date: string;
  equipment_milestone_due_date: string;
  days_variance: number;
}

export interface FeedbackRequestBody {
  decision: 'approved' | 'overridden' | 'dismissed';
  reviewer_note?: string;
  corrected_is_material?: 0 | 1;
}

export interface ApiFeedbackResult {
  status: string;
  feedback_id: number;
  finding_id: number;
  shipment_id: string;
  risk_domain: RiskDomain;
  severity: number;
  confidence: number;
  is_material: number;
  decision: string;
  reviewer_note: string | null;
  corrected_is_material: number | null;
  // Shaped like ApiLearningProfile, minus shipment_id/domain (redundant here).
  adjustment_profile: {
    suggested_stance: LearningProfile['stance'];
    suggested_confidence_delta: number;
    correction_count: number;
    approval_count: number;
    baseline_severity: number | null;
    rationale: string;
    evidence: number[];
  };
}

/* ---- Endpoint calls --------------------------------------------------- */

export function fetchEscalations() {
  return apiFetch<{ escalations: ApiEscalation[] }>('/api/escalations');
}

export function fetchFindingReasoning(findingId: number) {
  return apiFetch<ApiFindingReasoning>(`/api/findings/${findingId}/reasoning`);
}

export function submitFindingFeedback(findingId: number, body: FeedbackRequestBody) {
  return apiFetch<ApiFeedbackResult>(`/api/findings/${findingId}/feedback`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function fetchLearningSummary() {
  return apiFetch<ApiLearningSummary>('/api/learning/summary');
}

export function fetchPortfolio(runId?: number) {
  const qs = runId ? `?run_id=${runId}` : '';
  return apiFetch<ApiPortfolio>(`/api/portfolio${qs}`);
}

export function fetchRuns(limit = 50) {
  return apiFetch<{ runs: ApiRun[] }>(`/api/runs?limit=${limit}`);
}

export function fetchScheduleComparison() {
  return apiFetch<ApiScheduleRow[]>('/schedule/comparison');
}

/* ---- Adapters: API shape -> the presentational types the UI already has */

export function toEscalation(row: ApiEscalation): Escalation {
  return {
    findingId: row.finding_id,
    shipmentId: row.shipment_id,
    riskDomain: row.risk_domain,
    severity: row.severity,
    confidence: row.confidence,
    isMaterial: !!row.is_material,
    // This endpoint only ever returns open escalations, so the action is
    // always "escalate" - it is the queue itself, not a mixed feed.
    action: 'escalate',
    reasonCode: (row.reason_code as ReasonCode) || 'HEURISTIC_UNCERTAIN',
    rationale: row.rationale || 'No rationale recorded for this escalation.',
    priority: row.priority,
    correlationBoost: row.correlation_boost,
    effectivePriority: row.effective_priority,
    createdAt: row.created_at,
    verdict: row.verdict_text || '(no verdict text recorded)',
  };
}

export function toCorrelationMember(m: ApiCorrelationMember): CorrelationMember {
  return {
    findingId: m.finding_id,
    shipmentId: m.shipment_id,
    riskDomain: m.risk_domain,
    severity: m.severity,
  };
}

const CAUSE_TYPE_MAP: Record<string, CorrelationGroup['causeType']> = {
  shared_port: 'shared_port',
  shared_route: 'shared_route',
  shared_supplier: 'shared_supplier',
  shared_country: 'shared_country',
};

export function toCorrelationGroup(g: ApiCorrelationGroup): CorrelationGroup {
  return {
    id: g.correlation_group_id,
    causeType: CAUSE_TYPE_MAP[g.cause_type] || 'shared_port',
    causeLabel: g.cause_label,
    headline: g.headline || `${g.shipment_count} shipments tied by ${g.cause_label}.`,
    shipmentIds: g.shipment_ids,
    dominantDomain: g.dominant_domain || 'schedule',
    severity: g.severity,
    members: g.members.map(toCorrelationMember),
  };
}

export function toLearningProfile(p: ApiLearningProfile): LearningProfile {
  return {
    shipmentId: p.shipment_id,
    domain: p.domain,
    stance: p.suggested_stance,
    confidenceDelta: p.suggested_confidence_delta,
    corrections: p.correction_count,
    approvals: p.approval_count,
    baselineSeverity: p.baseline_severity,
    rationale: p.rationale,
    evidence: p.evidence,
  };
}

export function toMonitorRun(r: ApiRun): MonitorRun {
  return {
    id: r.id,
    startedAt: r.started_at,
    finishedAt: r.finished_at,
    status: r.status,
    shipmentsChecked: r.shipments_checked,
    itemsPromoted: r.items_promoted,
    findings: r.findings,
    correlationGroups: r.correlation_groups,
    notes: r.notes || '',
  };
}

const STAGE_SET: ReadonlySet<string> = new Set<Stage>([
  'triage',
  'tool_selected',
  'evidence',
  'trend_read',
  'feedback',
  'materiality',
  'decision',
  'correlation',
]);

/** Turns one raw schedule row plus the escalations that mention its equipment
 * code into a portfolio Shipment row. Status is derived honestly from real
 * variance/severity, not guessed. */
export function toShipment(row: ApiScheduleRow, escalationsForShipment: Escalation[]): Shipment {
  const peakSeverity = escalationsForShipment.reduce((max, e) => Math.max(max, e.severity), 0);
  const varianceDays = Math.round(row.days_variance ?? 0);

  let status: Shipment['status'] = 'on_track';
  if (peakSeverity >= 80 || varianceDays > 20) status = 'breached';
  else if (peakSeverity >= 45 || varianceDays > 7) status = 'at_risk';
  else if (peakSeverity > 0 || varianceDays > 0) status = 'watch';

  return {
    id: row.equipment_code,
    equipmentName: row.equipment_name,
    supplier: row.supplier_name,
    originPort: row.shipping_port || row.manufacturing_location || '—',
    destinationPort: row.receiving_port || row.project_country || '—',
    originCountry: row.manufacturing_location || '—',
    p6DueDate: row.p6_schedule_due_date,
    forecastDate: row.equipment_milestone_due_date,
    varianceDays,
    peakSeverity,
    openEscalations: escalationsForShipment.length,
    status,
  };
}

export function toReasoningStep(s: ApiReasoningStep): ReasoningStep {
  return {
    index: s.step_index,
    // Unknown stages fall back to "triage" rather than crashing the chain -
    // the reasoning log can outlive the fixed stage list.
    stage: (STAGE_SET.has(s.stage) ? s.stage : 'triage') as Stage,
    origin: s.origin,
    content: s.content,
    tool: s.tool_used || undefined,
    confidence: s.confidence_at_step ?? undefined,
  };
}
