import Link from 'next/link';
import { SectionCard } from '@/components/keel/primitives';
import { RiskPill } from '@/components/keel/severity';
import type { CorrelationGroup } from '@/lib/keel/types';

const CAUSE: Record<CorrelationGroup['cause_type'], string> = {
  shared_port: 'Same port',
  shared_route: 'Same route',
  shared_supplier: 'Same supplier',
  shared_country: 'Same country of origin',
};

/** Root causes that hit several shipments at once. */
export function SharedCauses({ groups }: { groups: CorrelationGroup[] }) {
  return (
    <SectionCard title="Shared causes" padded={false} description="One event or supplier behind several risks">
      <ul className="divide-y divide-line">
        {groups.map((g) => (
          <li key={g.correlation_group_id} className="px-4 py-3">
            <div className="flex items-baseline justify-between gap-3">
              <p className="text-sm font-medium text-fg">{g.cause_label.replace(/^[^:]+: /, '')}</p>
              <RiskPill severity={g.severity} />
            </div>
            <p className="mt-1 text-xs text-fg-subtle">
              {CAUSE[g.cause_type]}:{' '}
              {g.shipment_ids.map((id, i) => (
                <span key={id}>
                  {i > 0 && ', '}
                  <Link href={`/shipments/${id}`} className="font-mono text-fg-muted hover:text-fg hover:underline">{id}</Link>
                </span>
              ))}
            </p>
          </li>
        ))}
      </ul>
    </SectionCard>
  );
}
