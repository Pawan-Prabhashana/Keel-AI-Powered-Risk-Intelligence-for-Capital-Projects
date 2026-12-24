import { cn } from '@/lib/utils';
import { StageChip } from '@/components/keel/stage-chip';
import { STAGE_META } from '@/lib/keel/tokens';
import type { ReasoningStep } from '@/lib/keel/placeholder';

/**
 * ReasoningChain — the "why" behind a finding, rendered as an ordered,
 * color-coded trace. Each step shows its stage, origin (agent vs system) and
 * content, connected by a spine so the chain reads top-to-bottom. This is the
 * body Phase 9 drops into the DetailPanel.
 */
export function ReasoningChain({
  steps,
  className,
}: {
  steps: ReasoningStep[];
  className?: string;
}) {
  return (
    <ol className={cn('relative', className)}>
      {steps.map((step, i) => {
        const meta = STAGE_META[step.stage];
        const last = i === steps.length - 1;
        return (
          <li key={step.index} className="relative flex gap-3 pb-4 last:pb-0">
            {/* spine + node */}
            <div className="relative flex flex-col items-center">
              <span
                className="mt-1 size-2.5 shrink-0 rounded-full ring-4 ring-surface"
                style={{ backgroundColor: meta.cssVar }}
              />
              {!last && <span className="mt-1 w-px flex-1 bg-line" />}
            </div>

            {/* content */}
            <div className="min-w-0 flex-1 pb-1">
              <div className="flex flex-wrap items-center gap-2">
                <StageChip stage={step.stage} origin={step.origin} size="sm" />
                {step.tool && (
                  <span className="font-mono text-[0.625rem] text-fg-subtle">{step.tool}</span>
                )}
                {typeof step.confidence === 'number' && (
                  <span className="ml-auto font-mono text-[0.625rem] text-fg-subtle">
                    conf {step.confidence}
                  </span>
                )}
              </div>
              <p className="mt-1.5 text-sm leading-relaxed text-fg-muted">{step.content}</p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
