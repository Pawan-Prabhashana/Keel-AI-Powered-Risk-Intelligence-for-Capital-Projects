import { cn } from '@/lib/utils';
import type { FindingAction, ReasonCode } from '@/lib/keel/tokens';

/**
 * ReasonCodeTag: renders an escalation-policy reason code as a mono tag. The
 * tone follows the *action*, not the code: escalate reads amber (attention),
 * inform reads muted, auto-resolve reads calm. This keeps the queue honest —
 * the loud tags are the ones that need a person.
 */

const ACTION_STYLE: Record<FindingAction, string> = {
  escalate: 'text-signal border-signal/30 bg-signal/10',
  inform: 'text-fg-muted border-line-strong bg-well',
  auto_resolve: 'text-sev-nominal border-sev-nominal/25 bg-sev-nominal/10',
};

/** Human-readable labels for the codes. */
const REASON_LABEL: Record<ReasonCode, string> = {
  HIGH_STAKES_LOW_CONFIDENCE: 'High stakes · low confidence',
  RECURRING_ACCELERATING: 'Recurring · accelerating',
  NEW_EVIDENCE_AFTER_OVERRIDE: 'New evidence after override',
  NEW_MATERIAL_RISK: 'New material risk',
  HEURISTIC_UNCERTAIN: 'Heuristic · uncertain',
  STABLE_KNOWN_RISK: 'Stable known risk',
  CONFIDENT_LOW_RISK: 'Confident · low risk',
  CONFIDENT_MODERATE_RISK: 'Confident · moderate',
  LOW_CONFIDENCE_LOW_STAKES: 'Low confidence · low stakes',
  HUMAN_ALREADY_DECIDED: 'Human already decided',
  HUMAN_ACKNOWLEDGED: 'Human confirmed',
  FEEDBACK_SUPPRESSED: 'Feedback · suppressed',
  FEEDBACK_DOWNWEIGHTED: 'Feedback · downweighted',
};

export function reasonCodeLabel(code: ReasonCode): string {
  return REASON_LABEL[code] ?? code;
}

export function ReasonCodeTag({
  code,
  action = 'escalate',
  variant = 'label',
  className,
}: {
  code: ReasonCode;
  action?: FindingAction;
  /** `raw` shows the SCREAMING_CODE; `label` shows the friendly version. */
  variant?: 'raw' | 'label';
  className?: string;
}) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded border px-2 py-0.5 font-mono text-[0.6875rem] font-medium',
        ACTION_STYLE[action],
        className
      )}
      title={code}
    >
      {variant === 'raw' ? code : reasonCodeLabel(code)}
    </span>
  );
}
