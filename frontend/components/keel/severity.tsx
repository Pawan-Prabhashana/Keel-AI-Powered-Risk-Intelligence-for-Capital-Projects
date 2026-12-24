import { cn } from '@/lib/utils';
import {
  severityMeta,
  severityMetaForBand,
  type SeverityBand,
} from '@/lib/keel/tokens';

/**
 * SeverityBadge — a labelled band chip with the mono severity number. The
 * single most-repeated atom in the product; the severity color language lives
 * here and nowhere else.
 */
export function SeverityBadge({
  severity,
  showValue = true,
  showLabel = true,
  size = 'md',
  className,
}: {
  severity: number;
  showValue?: boolean;
  showLabel?: boolean;
  size?: 'sm' | 'md';
  className?: string;
}) {
  const meta = severityMeta(severity);
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-md border font-medium',
        meta.bg,
        meta.border,
        meta.fg,
        size === 'sm' ? 'px-1.5 py-0.5 text-[0.6875rem]' : 'px-2 py-1 text-xs',
        className
      )}
    >
      <span className="size-1.5 rounded-full" style={{ backgroundColor: meta.cssVar }} />
      {showValue && (
        <span className="font-mono font-semibold tabular-nums">
          {Math.round(severity)}
        </span>
      )}
      {showLabel && <span className="uppercase tracking-wide">{meta.label}</span>}
    </span>
  );
}

/**
 * RiskPill — a compact solid dot + number, for dense table cells where a full
 * badge is too heavy.
 */
export function RiskPill({ severity, className }: { severity: number; className?: string }) {
  const meta = severityMeta(severity);
  return (
    <span className={cn('inline-flex items-center gap-1.5', className)}>
      <span className="size-2 rounded-[3px]" style={{ backgroundColor: meta.cssVar }} />
      <span className={cn('font-mono text-sm font-semibold tabular-nums', meta.fg)}>
        {Math.round(severity)}
      </span>
    </span>
  );
}

/**
 * SeverityBar — a thin filled meter, for a shipment's peak severity at a
 * glance. Fill color tracks the band.
 */
export function SeverityBar({
  severity,
  className,
}: {
  severity: number;
  className?: string;
}) {
  const meta = severityMeta(severity);
  return (
    <div className={cn('flex items-center gap-2', className)}>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-well">
        <div
          className="h-full rounded-full transition-all"
          style={{
            width: `${Math.max(3, Math.min(100, severity))}%`,
            backgroundColor: meta.cssVar,
          }}
        />
      </div>
      <span className={cn('w-8 shrink-0 text-right font-mono text-xs font-semibold', meta.fg)}>
        {Math.round(severity)}
      </span>
    </div>
  );
}

/** The five bands, for legends and the styleguide. */
export const SEVERITY_BANDS: SeverityBand[] = [
  'nominal',
  'low',
  'elevated',
  'high',
  'critical',
];

export function SeverityLegend({ className }: { className?: string }) {
  return (
    <div className={cn('flex flex-wrap items-center gap-x-4 gap-y-2', className)}>
      {SEVERITY_BANDS.map((band) => {
        const meta = severityMetaForBand(band);
        return (
          <span key={band} className="inline-flex items-center gap-1.5">
            <span className="size-2 rounded-[3px]" style={{ backgroundColor: meta.cssVar }} />
            <span className="text-xs text-fg-muted">{meta.label}</span>
          </span>
        );
      })}
    </div>
  );
}
