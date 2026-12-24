import { cn } from '@/lib/utils';

/**
 * ConfidenceMeter — how sure the agent is, 0–100. Deliberately rendered in
 * cool neutral tones and as discrete segments so it never reads as severity
 * (which is a solid colored band). Low confidence dims the fill; it does not
 * turn red — uncertainty is not danger.
 */
export function ConfidenceMeter({
  value,
  segments = 10,
  showValue = true,
  size = 'md',
  className,
}: {
  value: number;
  segments?: number;
  showValue?: boolean;
  size?: 'sm' | 'md';
  className?: string;
}) {
  const clamped = Math.max(0, Math.min(100, value));
  const filled = Math.round((clamped / 100) * segments);
  // Confidence is dimmer when it is low — a faint read is a faint signal.
  const strong = clamped >= 75;
  const fillColor = strong ? 'bg-fg-muted' : clamped >= 50 ? 'bg-fg-subtle' : 'bg-fg-faint';

  return (
    <div className={cn('inline-flex items-center gap-2', className)} title={`Confidence ${clamped}`}>
      <div className={cn('flex items-center', size === 'sm' ? 'gap-[2px]' : 'gap-[3px]')}>
        {Array.from({ length: segments }).map((_, i) => (
          <span
            key={i}
            className={cn(
              'rounded-[1px] transition-colors',
              size === 'sm' ? 'h-2.5 w-[3px]' : 'h-3.5 w-1',
              i < filled ? fillColor : 'bg-well'
            )}
          />
        ))}
      </div>
      {showValue && (
        <span
          className={cn(
            'font-mono text-xs font-semibold tabular-nums',
            strong ? 'text-fg-muted' : 'text-fg-subtle'
          )}
        >
          {Math.round(clamped)}
        </span>
      )}
    </div>
  );
}
