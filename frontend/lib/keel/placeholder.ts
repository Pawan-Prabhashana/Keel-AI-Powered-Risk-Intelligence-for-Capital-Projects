/**
 * Static placeholder data for Phase 8. Shapes mirror the backend so Phase 9
 * swaps these constants for fetch() calls with no component changes. The
 * content echoes the seeded demo: shipments 123456/57/58, the Hamburg cluster,
 * the two-slip story on 123456, the suppressed logistics domain on 123457.
 */

import type {
  FindingAction,
  ReasonCode,
  Stage,
  TrendDirection,
} from './tokens';

export type RiskDomain = 'political' | 'tariff' | 'logistics' | 'schedule';

export interface Shipment {
  id: string;
  equipmentName: string;
  supplier: string;
  originPort: string;
  destinationPort: string;
  originCountry: string;
  p6DueDate: string;
  forecastDate: string;
  varianceDays: number;
  peakSeverity: number;
  openEscalations: number;
  status: 'on_track' | 'watch' | 'at_risk' | 'breached';
}

export interface Escalation {
  findingId: number;
  shipmentId: string;
  riskDomain: RiskDomain;
  severity: number;
  confidence: number;
  isMaterial: boolean;
  action: FindingAction;
  reasonCode: ReasonCode;
  rationale: string;
  priority: number;
  correlationBoost: number;
  effectivePriority: number;
  createdAt: string;
  verdict: string;
}

export interface CorrelationMember {
  findingId: number;
  shipmentId: string;
  riskDomain: RiskDomain;
  severity: number;
}

export interface CorrelationGroup {
  id: number;
  causeType: 'shared_port' | 'shared_route' | 'shared_supplier' | 'shared_country';
  causeLabel: string;
  headline: string;
  shipmentIds: string[];
  dominantDomain: RiskDomain;
  severity: number;
  members: CorrelationMember[];
}

export interface LearningProfile {
  shipmentId: string;
  domain: RiskDomain;
  stance: 'suppress_unless_new_evidence' | 'downweight' | 'trust_more' | 'neutral';
  confidenceDelta: number;
  corrections: number;
  approvals: number;
  baselineSeverity: number | null;
  rationale: string;
  evidence: number[];
}

export interface MonitorRun {
  id: number;
  startedAt: string;
  finishedAt: string | null;
  status: 'running' | 'complete' | 'failed';
  shipmentsChecked: number;
  itemsPromoted: number;
  findings: number;
  correlationGroups: number;
  notes: string;
}

export interface ReasoningStep {
  index: number;
  stage: Stage;
  origin: 'agent' | 'system';
  content: string;
  tool?: string;
  confidence?: number;
}

/* ---- Portfolio headline stats --------------------------------------- */

export const PORTFOLIO_STATS = [
  { label: 'Shipments watched', value: 3, mono: true, trend: 'flat' as TrendDirection, hint: 'Active in portfolio' },
  { label: 'Open escalations', value: 6, mono: true, trend: 'rising' as TrendDirection, hint: '+2 since last run', attention: true },
  { label: 'Correlated shipments', value: 2, mono: true, trend: 'rising' as TrendDirection, hint: '1 shared-cause cluster' },
  { label: 'Auto-resolved', value: 5, mono: true, trend: 'rising' as TrendDirection, hint: 'Closed without a human' },
];

/* ---- Latest run ------------------------------------------------------ */

export const LATEST_RUN: MonitorRun = {
  id: 6,
  startedAt: '2026-07-20 06:00:00',
  finishedAt: '2026-07-20 06:22:00',
  status: 'complete',
  shipmentsChecked: 3,
  itemsPromoted: 2,
  findings: 19,
  correlationGroups: 1,
  notes: 'Second slip on 123456. Highest severity recorded so far.',
};

/* ---- Escalation queue (priority desc) ------------------------------- */

export const ESCALATIONS: Escalation[] = [
  {
    findingId: 16,
    shipmentId: '123456',
    riskDomain: 'schedule',
    severity: 81,
    confidence: 87,
    isMaterial: true,
    action: 'escalate',
    reasonCode: 'RECURRING_ACCELERATING',
    rationale:
      'This schedule risk is material, at its worst recorded level (severity 81; prior path 66 → 81) and still climbing, so the trend needs a decision even though the agent is fairly sure.',
    priority: 100,
    correlationBoost: 10,
    effectivePriority: 100,
    createdAt: '2026-07-20 06:04:00',
    verdict:
      'Slip 2 of 2. Dispatch moves again, 2026-07-24 → 2026-08-07 (14 more days). Cumulative slip is 28 days; 19 days past P6.',
  },
  {
    findingId: 8,
    shipmentId: '123457',
    riskDomain: 'logistics',
    severity: 68,
    confidence: 78,
    isMaterial: true,
    action: 'escalate',
    reasonCode: 'NEW_EVIDENCE_AFTER_OVERRIDE',
    rationale:
      'A human previously set this logistics risk aside at severity 60, but it is now severity 68 or has slipped again, so the earlier call no longer holds.',
    priority: 88,
    correlationBoost: 10,
    effectivePriority: 98,
    createdAt: '2026-07-20 06:11:00',
    verdict:
      'Bremerhaven reroute cancelled by the carrier; booking reverted to Hamburg for the 2026-07-29 sailing. Hamburg queue exposure is back.',
  },
  {
    findingId: 15,
    shipmentId: '123458',
    riskDomain: 'tariff',
    severity: 55,
    confidence: 62,
    isMaterial: false,
    action: 'escalate',
    reasonCode: 'HIGH_STAKES_LOW_CONFIDENCE',
    rationale:
      'Severity 55 makes this tariff risk consequential but confidence is only 62, so a human’s judgment changes the outcome.',
    priority: 80,
    correlationBoost: 0,
    effectivePriority: 80,
    createdAt: '2026-07-13 06:15:00',
    verdict:
      'Draft reclassification would move switchgear assemblies into a higher duty band (2.7% → 4.1%). Cost exposure, not a delivery-date threat.',
  },
  {
    findingId: 4,
    shipmentId: '123456',
    riskDomain: 'logistics',
    severity: 45,
    confidence: 66,
    isMaterial: false,
    action: 'escalate',
    reasonCode: 'HIGH_STAKES_LOW_CONFIDENCE',
    rationale:
      'Severity 45 lands on a shipment that is already slipping repeatedly but confidence is only 66, so a human’s judgment changes the outcome.',
    priority: 80,
    correlationBoost: 10,
    effectivePriority: 90,
    createdAt: '2026-06-22 06:04:00',
    verdict:
      'Hamburg container terminal reporting a 3-day berth backlog after a ver.di warning strike. Delay still absorbed by float.',
  },
  {
    findingId: 12,
    shipmentId: '123458',
    riskDomain: 'tariff',
    severity: 35,
    confidence: 60,
    isMaterial: false,
    action: 'escalate',
    reasonCode: 'HIGH_STAKES_LOW_CONFIDENCE',
    rationale:
      'Severity 35 makes this tariff risk consequential but confidence is only 60, so a human’s judgment changes the outcome.',
    priority: 60,
    correlationBoost: 0,
    effectivePriority: 60,
    createdAt: '2026-07-06 06:16:00',
    verdict:
      'Consultation opened on EU customs reclassification for switchgear assemblies. No duty change in force; watching.',
  },
  {
    findingId: 7,
    shipmentId: '123456',
    riskDomain: 'political',
    severity: 30,
    confidence: 55,
    isMaterial: false,
    action: 'escalate',
    reasonCode: 'HEURISTIC_UNCERTAIN',
    rationale:
      'This political finding looks high-stakes but its severity was inferred from the agent’s wording rather than judged, so a human should confirm it.',
    priority: 55,
    correlationBoost: 0,
    effectivePriority: 55,
    createdAt: '2026-06-29 06:18:00',
    verdict:
      'Malaysian federal budget debate mentions port levies. No draft measure affects Penang discharge for this cargo class.',
  },
];

/* ---- Correlation ----------------------------------------------------- */

export const CORRELATION_GROUPS: CorrelationGroup[] = [
  {
    id: 3,
    causeType: 'shared_port',
    causeLabel: 'Port of Hamburg',
    headline:
      '2 shipments routing through Hamburg (123456, 123457) are showing schedule risk in the same run, peaking at severity 81.',
    shipmentIds: ['123456', '123457'],
    dominantDomain: 'schedule',
    severity: 81,
    members: [
      { findingId: 16, shipmentId: '123456', riskDomain: 'schedule', severity: 81 },
      { findingId: 8, shipmentId: '123457', riskDomain: 'logistics', severity: 68 },
    ],
  },
];

/* ---- Shipments ------------------------------------------------------- */

export const SHIPMENTS: Shipment[] = [
  {
    id: '123456',
    equipmentName: 'LV Switchgear — 400V/5000A Switchboard-1',
    supplier: 'Company A',
    originPort: 'Hamburg',
    destinationPort: 'Penang',
    originCountry: 'Germany',
    p6DueDate: '2026-07-19',
    forecastDate: '2026-08-07',
    varianceDays: 28,
    peakSeverity: 81,
    openEscalations: 3,
    status: 'breached',
  },
  {
    id: '123457',
    equipmentName: 'LV Switchgear — 400V/5000A Switchboard-2',
    supplier: 'Company A',
    originPort: 'Hamburg',
    destinationPort: 'Singapore',
    originCountry: 'Germany',
    p6DueDate: '2026-07-26',
    forecastDate: '2026-07-29',
    varianceDays: 3,
    peakSeverity: 68,
    openEscalations: 1,
    status: 'at_risk',
  },
  {
    id: '123458',
    equipmentName: 'LV Switchgear — 400V/5000A Switchboard-3',
    supplier: 'Company A',
    originPort: 'Wilhelmshaven',
    destinationPort: 'Singapore',
    originCountry: 'Germany',
    p6DueDate: '2026-08-02',
    forecastDate: '2026-08-01',
    varianceDays: -1,
    peakSeverity: 55,
    openEscalations: 2,
    status: 'watch',
  },
];

/* ---- Learning -------------------------------------------------------- */

export const LEARNING_PROFILES: LearningProfile[] = [
  {
    shipmentId: '123457',
    domain: 'logistics',
    stance: 'suppress_unless_new_evidence',
    confidenceDelta: -16,
    corrections: 2,
    approvals: 0,
    baselineSeverity: 58,
    rationale:
      'A human has set aside logistics risk on this shipment 2 times, so logistics findings start 16 points lower and are held back unless severity rises above 58 or the schedule slips again.',
    evidence: [2, 4],
  },
  {
    shipmentId: '123456',
    domain: 'political',
    stance: 'downweight',
    confidenceDelta: -8,
    corrections: 1,
    approvals: 0,
    baselineSeverity: 40,
    rationale:
      'A human set aside a political finding on this shipment once, so borderline political findings are reported rather than escalated until the picture changes.',
    evidence: [3],
  },
  {
    shipmentId: '123456',
    domain: 'schedule',
    stance: 'trust_more',
    confidenceDelta: 6,
    corrections: 0,
    approvals: 2,
    baselineSeverity: null,
    rationale:
      'A human has confirmed schedule escalations on this shipment 2 times, so schedule judgments here carry 6 points more confidence.',
    evidence: [9, 11],
  },
];

/* ---- Activity / runs log -------------------------------------------- */

export const RUNS: MonitorRun[] = [
  { id: 6, startedAt: '2026-07-20 06:00', finishedAt: '2026-07-20 06:22', status: 'complete', shipmentsChecked: 3, itemsPromoted: 2, findings: 4, correlationGroups: 1, notes: 'Second slip on 123456. Highest severity recorded so far.' },
  { id: 5, startedAt: '2026-07-13 06:00', finishedAt: '2026-07-13 06:17', status: 'complete', shipmentsChecked: 3, itemsPromoted: 1, findings: 3, correlationGroups: 1, notes: '123457 rerouted and auto-resolved after the human override.' },
  { id: 4, startedAt: '2026-07-06 06:00', finishedAt: '2026-07-06 06:19', status: 'complete', shipmentsChecked: 3, itemsPromoted: 2, findings: 3, correlationGroups: 1, notes: 'First confirmed dispatch slip on 123456.' },
  { id: 3, startedAt: '2026-06-29 06:00', finishedAt: '2026-06-29 06:21', status: 'complete', shipmentsChecked: 3, itemsPromoted: 2, findings: 3, correlationGroups: 1, notes: 'Open-ended Hamburg strike. Two shipments escalated.' },
  { id: 2, startedAt: '2026-06-22 06:00', finishedAt: '2026-06-22 06:14', status: 'complete', shipmentsChecked: 3, itemsPromoted: 0, findings: 3, correlationGroups: 0, notes: 'Hamburg berth backlog appears. Watching, not escalating.' },
  { id: 1, startedAt: '2026-06-15 06:00', finishedAt: '2026-06-15 06:11', status: 'complete', shipmentsChecked: 3, itemsPromoted: 0, findings: 3, correlationGroups: 0, notes: 'Weekly baseline sweep. Nothing material.' },
];

/* ---- One reasoning chain (the top escalation) ----------------------- */

export const SAMPLE_REASONING: ReasoningStep[] = [
  { index: 0, stage: 'triage', origin: 'system', content: 'Shipment 123456 included in this monitoring pass. Schedule shows 28 days behind plan. 7 prior findings across 6 checks on record.' },
  { index: 1, stage: 'tool_selected', origin: 'agent', content: 'Agent used the schedule comparison tool to gather evidence for this judgment.', tool: 'EquipmentSchedulePlugin.get_schedule_comparison' },
  { index: 2, stage: 'evidence', origin: 'agent', content: 'Second dispatch movement: 2026-07-24 → 2026-08-07.', tool: 'EquipmentSchedulePlugin.get_schedule_comparison', confidence: 87 },
  { index: 3, stage: 'evidence', origin: 'agent', content: 'Prior slip on 2026-07-06 was also 14 days; same supplier.', confidence: 86 },
  { index: 4, stage: 'trend_read', origin: 'system', content: 'RECURRING schedule: severity rising (66 → 81) over 2 prior checks, peak 81. Schedule slips: +14d on 2026-07-06; +14d on 2026-07-20 (28d cumulative). Flags: repeated_slip, risk_accelerating, chronic.', tool: 'TrendAnalyzer.analyze' },
  { index: 5, stage: 'materiality', origin: 'system', content: 'MATERIAL to this delivery. Recorded severity 81 at confidence 87, judged by the agent path. Schedule variance at this check: 28d.', confidence: 87 },
  { index: 6, stage: 'decision', origin: 'system', content: 'ESCALATE — RECURRING_ACCELERATING (priority 100). This schedule risk is material, at its worst recorded level and still climbing, so the trend needs a decision even though the agent is fairly sure.', tool: 'EscalationPolicy.decide', confidence: 87 },
  { index: 7, stage: 'correlation', origin: 'system', content: 'Part of a 2-shipment cluster: Port of Hamburg (123456, 123457). Queue priority already at the 100 ceiling, so the +10 bump changes nothing. The finding’s action is unchanged — correlation raises visibility only.', tool: 'CorrelationEngine.analyze_run' },
];
