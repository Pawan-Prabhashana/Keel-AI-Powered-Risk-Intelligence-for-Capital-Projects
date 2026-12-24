import { cn } from '@/lib/utils';
import type { RiskDomain, Shipment } from '@/lib/keel/placeholder';

/**
 * DomainTag — the risk domain (political / tariff / logistics / schedule) as a
 * quiet mono tag. Domains are neutral classification, not severity, so they
 * stay in the text tiers.
 */
export function DomainTag({ domain, className }: { domain: RiskDomain; className?: string }) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded border border-line bg-well px-1.5 py-0.5 font-mono text-[0.6875rem] uppercase tracking-wide text-fg-muted',
        className
      )}
    >
      {domain}
    </span>
  );
}

const STATUS_META: Record<
  Shipment['status'],
  { label: string; dot: string; text: string }
> = {
  on_track: { label: 'On track', dot: 'var(--sev-nominal)', text: 'text-sev-nominal' },
  watch: { label: 'Watch', dot: 'var(--sev-low)', text: 'text-sev-low' },
  at_risk: { label: 'At risk', dot: 'var(--sev-high)', text: 'text-sev-high' },
  breached: { label: 'Breached', dot: 'var(--sev-critical)', text: 'text-sev-critical' },
};

/**
 * ShipmentStatus — a status dot + label for a shipment's overall health.
 */
export function ShipmentStatus({
  status,
  className,
}: {
  status: Shipment['status'];
  className?: string;
}) {
  const meta = STATUS_META[status];
  return (
    <span className={cn('inline-flex items-center gap-1.5', className)}>
      <span className="size-1.5 rounded-full" style={{ backgroundColor: meta.dot }} />
      <span className={cn('text-xs font-medium', meta.text)}>{meta.label}</span>
    </span>
  );
}

/**
 * VarianceValue — signed schedule variance in days. Ahead of plan is calm,
 * behind plan warms with the size of the slip.
 */
export function VarianceValue({ days, className }: { days: number; className?: string }) {
  const tone =
    days <= 0
      ? 'text-sev-nominal'
      : days <= 7
        ? 'text-sev-low'
        : days <= 20
          ? 'text-sev-high'
          : 'text-sev-critical';
  const sign = days > 0 ? '+' : '';
  return (
    <span className={cn('font-mono font-semibold tabular-nums', tone, className)}>
      {sign}
      {days}d
    </span>
  );
}

type ActionTone = 'signal' | 'neutral' | 'ghost';

const ACTION_TONE: Record<ActionTone, string> = {
  signal:
    'border border-signal/40 bg-signal/15 text-signal hover:bg-signal/20',
  neutral:
    'border border-line-strong bg-well text-fg hover:bg-raised',
  ghost: 'border border-transparent text-fg-muted hover:bg-well hover:text-fg',
};

/**
 * ActionButton — the console's button. `signal` is the amber CTA reserved for
 * attention-grade actions (Review, Escalate); everything else is neutral.
 */
export function ActionButton({
  tone = 'neutral',
  icon: Icon,
  children,
  className,
  ...props
}: {
  tone?: ActionTone;
  icon?: React.ComponentType<{ className?: string }>;
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      className={cn(
        'inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors',
        'outline-none focus-visible:ring-2 focus-visible:ring-signal disabled:opacity-50',
        ACTION_TONE[tone],
        className
      )}
      {...props}
    >
      {Icon && <Icon className="size-3.5" />}
      {children}
    </button>
  );
}
