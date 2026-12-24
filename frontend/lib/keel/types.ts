import type { ReasonCode, Stage } from './tokens';

export type RiskDomain = 'political' | 'tariff' | 'logistics' | 'schedule';
export type Decision = 'approved' | 'overridden' | 'dismissed';
export type RunStatus = 'running' | 'complete' | 'failed';

export interface ForecastSummary {
  as_of: string;
  needed_on: string;
  forecast_on: string;
  variance_days: number;
  p_miss: number;
  p_slip: number;
  p50_on: string;
  p80_on: string;
  p95_on: string;
  expected_days_late: number;
  expected_cost: number;
  tail_cost: number;
  delay_cost_per_day: number;
}

export interface Shipment {
  id: string;
  equipment: string;
  category: string;
  mode: string;
  incoterm: string;
  value_usd: number;
  weight_kg: number;
  ordered_on: string;
  needed_on: string;
  project_name: string;
  project_city: string;
  project_country: string;
  supplier_name: string;
  supplier_city: string;
  supplier_country: string;
  origin_port: string;
  origin_country: string;
  origin_latitude: number;
  origin_longitude: number;
  destination_port: string;
  destination_country: string;
  destination_latitude: number;
  destination_longitude: number;
  delay_cost_per_day: number;
}

export interface ShipmentRow extends Shipment {
  forecast: ForecastSummary;
  peak_severity: number;
  open_escalations: number;
}

export interface Milestone {
  seq: number;
  name: string;
  kind: string;
  planned_on: string;
  forecast_on: string;
  actual_on: string | null;
}

export interface Contribution {
  feature: string;
  label: string;
  value: number | string | null;
  contribution: number;
}

export interface HistogramBar {
  from: string;
  offset: number;
  days: number;
  share: number;
  late: boolean;
}

export interface ForecastPoint {
  as_of: string;
  p_miss: number;
  p80_on: string;
  expected_days_late: number;
}

export interface ForecastDetail extends ForecastSummary {
  histogram: HistogramBar[];
  drivers: { key: string; label: string; days: number }[];
  events: { domain: RiskDomain; probability: number; impact_days: number; shared: boolean }[];
  model: {
    p_late: number;
    upper90_days: number;
    contributions: Contribution[];
    out_of_range: string[];
  };
  history: ForecastPoint[];
}

export interface Finding {
  id: number;
  shipment_id: string;
  risk_domain: RiskDomain;
  severity: number;
  confidence: number;
  is_material: number;
  status: 'escalated' | 'informational' | 'auto_resolved';
  verdict_text: string | null;
  escalation_reason: ReasonCode | null;
  escalation_rationale: string | null;
  created_at: string;
  human_decision: { decision: Decision; reviewer_note: string | null } | null;
}

export interface CorrelationGroup {
  correlation_group_id: number;
  cause_type: 'shared_port' | 'shared_route' | 'shared_supplier' | 'shared_country';
  cause_label: string;
  headline: string | null;
  shipment_ids: string[];
  shipment_count: number;
  severity: number;
  members: { finding_id: number; shipment_id: string; risk_domain: RiskDomain; severity: number }[];
}

export interface Precedent {
  finding_id: number;
  shipment_id: string;
  risk_domain: RiskDomain;
  severity: number;
  verdict_text: string;
  created_at: string;
  human_decision: Decision | null;
  human_note: string | null;
}

export interface ShipmentDetail {
  shipment: Shipment;
  milestones: Milestone[];
  forecast: ForecastDetail;
  findings: Finding[];
  correlations: CorrelationGroup[];
  precedents: Precedent[];
}

export interface MitigationOption {
  key: string;
  label: string;
  assumption: string;
  cost: number;
  saving: number;
  net_benefit: number;
  p_miss: number;
  expected_days_late: number;
}

export interface Mitigations {
  shipment_id: string;
  baseline: { p_miss: number; expected_days_late: number; expected_cost: number };
  options: MitigationOption[];
}

export interface Escalation {
  finding_id: number;
  shipment_id: string;
  risk_domain: RiskDomain;
  severity: number;
  confidence: number;
  is_material: number;
  priority: number;
  correlation_boost: number;
  effective_priority: number;
  reason_code: ReasonCode | null;
  rationale: string | null;
  verdict_text: string | null;
  created_at: string;
}

export interface ReasoningStep {
  step_index: number;
  stage: Stage;
  content: string;
  tool_used: string | null;
  confidence_at_step: number | null;
  origin: 'agent' | 'system';
}

export interface FindingPanel extends Omit<Finding, 'id' | 'human_decision'> {
  finding_id: number;
  reasoning: ReasoningStep[];
}

export interface Run {
  id: number;
  started_at: string;
  finished_at: string | null;
  status: RunStatus;
  shipments_checked: number;
  items_promoted: number;
  notes: string | null;
}

export interface RunRow extends Run {
  findings: number;
  correlation_groups: number;
}

export interface PortfolioRisk {
  expected_cost: number;
  p80_cost: number;
  p95_cost: number;
  expected_late: number;
}

export interface Portfolio {
  run: Run | null;
  risk: PortfolioRisk;
  shipments: ShipmentRow[];
  escalations: Escalation[];
  correlation_groups: CorrelationGroup[];
}

export interface LearningProfile {
  shipment_id: string;
  domain: RiskDomain;
  suggested_stance: 'suppress_unless_new_evidence' | 'downweight' | 'trust_more' | 'neutral';
  suggested_confidence_delta: number;
  correction_count: number;
  approval_count: number;
  baseline_severity: number | null;
  rationale: string;
  evidence: number[];
}

export interface Learning {
  profiles: LearningProfile[];
  agreement: { band: string; reviewed: number; agreed: number }[];
}

export interface PlanAction {
  shipment_id: string;
  key: string;
  label: string;
  cost: number;
  saving: number;
  net_benefit: number;
  p_miss: number;
}

export interface PlanPreview {
  budget: number;
  cost: number;
  expected_saving: number;
  net_benefit: number;
  actions: PlanAction[];
}

export interface Plan {
  id: number;
  budget: number;
  cost: number;
  expected_saving: number;
  actions: PlanAction[];
  status: 'proposed' | 'approved' | 'rejected';
  decision_note: string | null;
  decided_at: string | null;
  created_at: string;
}

export interface FrontierPoint {
  budget: number;
  cost: number;
  expected_saving: number;
  net_benefit: number;
}

export interface Status {
  assistant: string;
  web_agents: boolean;
  read_only: boolean;
  open_escalations: number;
  latest_run: Run | null;
}

export interface Scores {
  roc_auc: number;
  average_precision: number;
  brier: number;
  log_loss: number;
}

interface Interval {
  mean: number;
  low: number;
  high: number;
}

export interface ModelCard {
  metrics: {
    test_period: string;
    test_shipments: number;
    test_late_rate: number;
    model: Scores;
    baselines: Record<'lane_record' | 'network_rate' | 'constant', Scores>;
    gain_over_lane_record: Record<'roc_auc' | 'average_precision' | 'brier', Interval>;
    calibration_error: number;
    reliability: { predicted: number; observed: number; count: number }[];
    top_fifth: { share_of_late_caught: number; precision: number };
    delay_bound: { target_coverage: number; conformal_coverage: number; mean_bound_days: number };
    feature_importance: { feature: string; label: string; share: number }[];
    training: {
      dataset: string;
      shipments: number;
      suppliers: number;
      countries: number;
      period: string;
      late_rate: number;
    };
  };
  simulation: {
    activity_sigma: Record<string, number>;
    event_impact_days: Record<string, number>;
    supplier_correlation: number;
  };
}

export interface Grounding {
  checked: number;
  supported: number;
  unsupported: string[];
}

export interface ToolCall {
  name: string;
  input: Record<string, unknown>;
  ok?: boolean;
}

export interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  tool_calls: ToolCall[];
  grounding: Grounding | null;
  model: string | null;
}

export interface Conversation {
  id: string;
  title: string;
  updated_at: string;
  messages: number;
}

export type AssistantEvent =
  | { type: 'start'; conversation_id: string }
  | { type: 'tool'; name: string; input: Record<string, unknown>; ok: boolean }
  | { type: 'text'; text: string }
  | { type: 'reset' }
  | { type: 'done'; answer: string; grounding: Grounding; tools: ToolCall[]; model: string }
  | { type: 'error'; message: string };
