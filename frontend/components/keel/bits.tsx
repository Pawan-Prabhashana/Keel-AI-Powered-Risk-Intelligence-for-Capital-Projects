import Link from 'next/link';
import { cn } from '@/lib/utils';
import { outlook } from '@/lib/keel/format';
import { severityMeta } from '@/lib/keel/tokens';
import type { RiskDomain } from '@/lib/keel/types';

/**
 * DomainTag: the risk domain (political / tariff / logistics / schedule) as a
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

/** How a shipment is likely to turn out, from its chance of missing the need date. */
export function OutlookTag({ pMiss, className }: { pMiss: number; className?: string }) {
  const { label, severity } = outlook(pMiss);
  const meta = severityMeta(severity);
  return (
    <span className={cn('inline-flex items-center gap-1.5 whitespace-nowrap', className)}>
      <span className="size-1.5 rounded-full" style={{ backgroundColor: meta.cssVar }} />
      <span className={cn('text-xs font-medium', meta.fg)}>{label}</span>
    </span>
  );
}

/**
 * VarianceValue, signed schedule variance in days. Ahead of plan is calm,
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

const ACTION_BASE =
  'inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors disabled:opacity-50';

interface ActionLook {
  tone?: ActionTone;
  icon?: React.ComponentType<{ className?: string }>;
}

/** The console's button. `signal` is amber and reserved for what needs a person. */
export function ActionButton({
  tone = 'neutral',
  icon: Icon,
  children,
  className,
  ...props
}: ActionLook & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" className={cn(ACTION_BASE, ACTION_TONE[tone], className)} {...props}>
      {Icon && <Icon className="size-3.5" />}
      {children}
    </button>
  );
}

/** A link that looks like an ActionButton. Downloads bypass the router. */
export function ActionLink({
  tone = 'neutral',
  icon: Icon,
  children,
  href,
  download = false,
}: ActionLook & { href: string; children: React.ReactNode; download?: boolean }) {
  const className = cn(ACTION_BASE, ACTION_TONE[tone]);
  const content = (
    <>
      {Icon && <Icon className="size-3.5" />}
      {children}
    </>
  );
  return download ? (
    <a href={href} download className={className}>{content}</a>
  ) : (
    <Link href={href} className={className}>{content}</Link>
  );
}
