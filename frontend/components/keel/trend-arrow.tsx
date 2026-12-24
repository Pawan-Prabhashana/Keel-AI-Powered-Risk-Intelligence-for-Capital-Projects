import { ArrowDownRight, ArrowUpRight, Minus } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { TrendDirection } from '@/lib/keel/tokens';

/**
 * TrendArrow — direction glyph for a severity trajectory or a stat delta.
 *
 * `intent` controls whether "rising" is bad (risk going up, default) or good
 * (a headline count that we want to grow). Rising-risk is amber-warm; falling
 * is calm teal; flat is muted.
 */
export function TrendArrow({
  direction,
  intent = 'risk',
  label,
  className,
}: {
  direction: TrendDirection;
  intent?: 'risk' | 'neutral';
  label?: string;
  className?: string;
}) {
  const Icon = direction === 'rising' ? ArrowUpRight : direction === 'falling' ? ArrowDownRight : Minus;

  const tone =
    intent === 'neutral'
      ? 'text-fg-subtle'
      : direction === 'rising'
        ? 'text-sev-high'
        : direction === 'falling'
          ? 'text-sev-nominal'
          : 'text-fg-subtle';

  return (
    <span className={cn('inline-flex items-center gap-1', tone, className)}>
      <Icon className="size-3.5" />
      {label && <span className="font-mono text-xs tabular-nums">{label}</span>}
    </span>
  );
}
