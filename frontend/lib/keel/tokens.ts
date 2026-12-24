/**
 * The single source of truth for Keel's meaning-bearing visual language in
 * TypeScript. Colors here are token *names* (Tailwind classes / CSS var
 * references), never raw hex: the hexes live in globals.css.
 */

/* ---- Severity -------------------------------------------------------- */

export type SeverityBand = 'nominal' | 'low' | 'elevated' | 'high' | 'critical';

export interface SeverityMeta {
  band: SeverityBand;
  label: string;
  /** Tailwind text color utility (foreground use). */
  fg: string;
  /** Tailwind bg utility at low alpha (badge fill). */
  bg: string;
  /** Tailwind border utility at mid alpha. */
  border: string;
  /** Raw CSS var, for canvas / inline styles. */
  cssVar: string;
}

const SEVERITY_META: Record<SeverityBand, SeverityMeta> = {
  nominal: {
    band: 'nominal',
    label: 'Nominal',
    fg: 'text-sev-nominal',
    bg: 'bg-sev-nominal/12',
    border: 'border-sev-nominal/30',
    cssVar: 'var(--sev-nominal)',
  },
  low: {
    band: 'low',
    label: 'Low',
    fg: 'text-sev-low',
    bg: 'bg-sev-low/12',
    border: 'border-sev-low/30',
    cssVar: 'var(--sev-low)',
  },
  elevated: {
    band: 'elevated',
    label: 'Elevated',
    fg: 'text-sev-elevated',
    bg: 'bg-sev-elevated/12',
    border: 'border-sev-elevated/30',
    cssVar: 'var(--sev-elevated)',
  },
  high: {
    band: 'high',
    label: 'High',
    fg: 'text-sev-high',
    bg: 'bg-sev-high/12',
    border: 'border-sev-high/30',
    cssVar: 'var(--sev-high)',
  },
  critical: {
    band: 'critical',
    label: 'Critical',
    fg: 'text-sev-critical',
    bg: 'bg-sev-critical/12',
    border: 'border-sev-critical/30',
    cssVar: 'var(--sev-critical)',
  },
};

/** Maps a 0 to 100 severity to its band. Bands are documented in globals.css. */
export function severityBand(severity: number): SeverityBand {
  if (severity >= 80) return 'critical';
  if (severity >= 60) return 'high';
  if (severity >= 45) return 'elevated';
  if (severity >= 25) return 'low';
  return 'nominal';
}

export function severityMeta(severity: number): SeverityMeta {
  return SEVERITY_META[severityBand(severity)];
}

export function severityMetaForBand(band: SeverityBand): SeverityMeta {
  return SEVERITY_META[band];
}

/* ---- Reasoning stages ------------------------------------------------ */

export type Stage =
  | 'triage'
  | 'tool_selected'
  | 'evidence'
  | 'trend_read'
  | 'feedback'
  | 'materiality'
  | 'decision'
  | 'correlation';

export const STAGE_META: Record<Stage, { label: string; fg: string; cssVar: string }> = {
  triage: { label: 'Triage', fg: 'text-stage-triage', cssVar: 'var(--stage-triage)' },
  tool_selected: { label: 'Tool', fg: 'text-stage-tool', cssVar: 'var(--stage-tool)' },
  evidence: { label: 'Evidence', fg: 'text-stage-evidence', cssVar: 'var(--stage-evidence)' },
  trend_read: { label: 'Trend', fg: 'text-stage-trend', cssVar: 'var(--stage-trend)' },
  feedback: { label: 'Feedback', fg: 'text-stage-feedback', cssVar: 'var(--stage-feedback)' },
  materiality: {
    label: 'Materiality',
    fg: 'text-stage-materiality',
    cssVar: 'var(--stage-materiality)',
  },
  decision: { label: 'Decision', fg: 'text-stage-decision', cssVar: 'var(--stage-decision)' },
  correlation: {
    label: 'Correlation',
    fg: 'text-stage-correlation',
    cssVar: 'var(--stage-correlation)',
  },
};

/* ---- Escalation actions / reason codes ------------------------------- */

export type FindingAction = 'escalate' | 'inform' | 'auto_resolve';

export const ACTION_META: Record<
  FindingAction,
  { label: string; tone: SeverityBand | 'neutral' }
> = {
  escalate: { label: 'Escalate', tone: 'high' },
  inform: { label: 'Inform', tone: 'low' },
  auto_resolve: { label: 'Auto-resolved', tone: 'neutral' },
};

/** The reason codes the escalation policy can emit (phases 4 & 6). */
export type ReasonCode =
  | 'HIGH_STAKES_LOW_CONFIDENCE'
  | 'RECURRING_ACCELERATING'
  | 'NEW_EVIDENCE_AFTER_OVERRIDE'
  | 'NEW_MATERIAL_RISK'
  | 'HEURISTIC_UNCERTAIN'
  | 'STABLE_KNOWN_RISK'
  | 'CONFIDENT_LOW_RISK'
  | 'CONFIDENT_MODERATE_RISK'
  | 'LOW_CONFIDENCE_LOW_STAKES'
  | 'HUMAN_ALREADY_DECIDED'
  | 'HUMAN_ACKNOWLEDGED'
  | 'FEEDBACK_SUPPRESSED'
  | 'FEEDBACK_DOWNWEIGHTED';

export type TrendDirection = 'rising' | 'falling' | 'flat';
