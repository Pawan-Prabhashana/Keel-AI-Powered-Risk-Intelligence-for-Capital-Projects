import Link from 'next/link';
import { Waypoints, ArrowRight } from 'lucide-react';
import { cn } from '@/lib/utils';
import { severityMeta } from '@/lib/keel/tokens';
import type { CorrelationGroup } from '@/lib/keel/placeholder';

const CAUSE_LABEL: Record<CorrelationGroup['causeType'], string> = {
  shared_port: 'Shared port',
  shared_route: 'Shared route',
  shared_supplier: 'Shared supplier',
  shared_country: 'Shared country',
};

/**
 * CorrelationCard — the "one analyst can't see this" signal. A shared root
 * cause that ties several shipments together, with the member shipments as
 * chips. The severity edge tracks the group's peak.
 */
export function CorrelationCard({
  group,
  href,
  className,
}: {
  group: CorrelationGroup;
  href?: string;
  className?: string;
}) {
  const meta = severityMeta(group.severity);
  return (
    <div
      className={cn(
        'relative overflow-hidden rounded-lg border border-line bg-panel',
        className
      )}
    >
      {/* severity edge */}
      <div className="absolute inset-y-0 left-0 w-[3px]" style={{ backgroundColor: meta.cssVar }} />

      <div className="pl-5 pr-4 py-4">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Waypoints className="size-4 text-stage-correlation" />
            <span className="font-mono text-[0.6875rem] uppercase tracking-wider text-fg-subtle">
              {CAUSE_LABEL[group.causeType]}
            </span>
          </div>
          <span
            className={cn('font-mono text-xs font-semibold', meta.fg)}
            title="Group peak severity"
          >
            sev {group.severity}
          </span>
        </div>

        <h3 className="mt-2 font-display text-base font-semibold tracking-tight text-fg">
          {group.causeLabel}
        </h3>
        <p className="mt-1.5 text-sm leading-relaxed text-fg-muted">{group.headline}</p>

        {/* Member shipment chips */}
        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          {group.members.map((m) => {
            const mMeta = severityMeta(m.severity);
            return (
              <span
                key={m.findingId}
                className="inline-flex items-center gap-1.5 rounded-md border border-line bg-well px-2 py-1"
              >
                <span
                  className="size-1.5 rounded-full"
                  style={{ backgroundColor: mMeta.cssVar }}
                />
                <span className="font-mono text-xs font-medium text-fg">{m.shipmentId}</span>
                <span className="text-[0.6875rem] text-fg-subtle">{m.riskDomain}</span>
              </span>
            );
          })}
        </div>

        {href && (
          <Link
            href={href}
            className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-fg-muted outline-none transition-colors hover:text-fg focus-visible:ring-2 focus-visible:ring-signal"
          >
            Inspect cluster
            <ArrowRight className="size-3.5" />
          </Link>
        )}
      </div>
    </div>
  );
}
