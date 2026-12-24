import { cn } from '@/lib/utils';
import { STAGE_META, type Stage } from '@/lib/keel/tokens';

/**
 * StageChip — labels a step in a reasoning chain. Each of the eight stages has
 * a consistent low-chroma hue so a chain is scannable by color. An `origin`
 * of "system" (Keel derived it) vs "agent" (the model reported it) is shown as
 * a subtle suffix — the two must never be confused.
 */
export function StageChip({
  stage,
  origin,
  size = 'md',
  className,
}: {
  stage: Stage;
  origin?: 'agent' | 'system';
  size?: 'sm' | 'md';
  className?: string;
}) {
  const meta = STAGE_META[stage];
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded border font-mono font-medium uppercase tracking-wider',
        size === 'sm' ? 'px-1.5 py-0.5 text-[0.625rem]' : 'px-2 py-0.5 text-[0.6875rem]',
        className
      )}
      style={{
        color: meta.cssVar,
        borderColor: `color-mix(in oklab, ${meta.cssVar} 32%, transparent)`,
        backgroundColor: `color-mix(in oklab, ${meta.cssVar} 10%, transparent)`,
      }}
    >
      <span className="size-1 rounded-full" style={{ backgroundColor: meta.cssVar }} />
      {meta.label}
      {origin && (
        <span className="ml-0.5 text-fg-subtle normal-case tracking-normal opacity-80">
          {origin === 'system' ? 'sys' : 'agent'}
        </span>
      )}
    </span>
  );
}
