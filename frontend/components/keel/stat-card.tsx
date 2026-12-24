import { cn } from '@/lib/utils';
import { TrendArrow } from '@/components/keel/trend-arrow';
import type { TrendDirection } from '@/lib/keel/tokens';

/**
 * StatCard — a big mono number with a label, an optional trend and hint.
 * The portfolio's headline readouts. `attention` flags the one stat that
 * should pull the eye (escalations) with the signal accent.
 */
export function StatCard({
  label,
  value,
  hint,
  trend,
  trendIntent = 'neutral',
  attention = false,
  className,
}: {
  label: string;
  value: React.ReactNode;
  hint?: string;
  trend?: TrendDirection;
  trendIntent?: 'risk' | 'neutral';
  attention?: boolean;
  className?: string;
}) {
  return (
    <div
      className={cn(
        'relative overflow-hidden rounded-lg border bg-panel p-4',
        attention ? 'border-signal/30' : 'border-line',
        className
      )}
    >
      {/* attention accent hairline */}
      {attention && <div className="absolute inset-x-0 top-0 h-px bg-signal/50" />}

      <div className="flex items-center justify-between">
        <p className="label-micro">{label}</p>
        {trend && <TrendArrow direction={trend} intent={trendIntent} />}
      </div>

      <div className="mt-3 flex items-baseline gap-2">
        <span
          className={cn(
            'font-mono text-3xl font-semibold tabular-nums tracking-tight',
            attention ? 'text-signal' : 'text-fg'
          )}
        >
          {value}
        </span>
      </div>

      {hint && <p className="mt-1.5 text-xs text-fg-subtle">{hint}</p>}
    </div>
  );
}
