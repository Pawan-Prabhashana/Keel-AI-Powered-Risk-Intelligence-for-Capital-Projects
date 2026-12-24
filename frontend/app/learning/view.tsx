'use client';

import { GraduationCap } from 'lucide-react';
import {
  DomainTag, EmptyState, ErrorState, PageContainer, PageHeader, PanelSkeleton, SectionCard,
} from '@/components/keel';
import { useApi } from '@/lib/keel/api';
import type { Learning, LearningProfile } from '@/lib/keel/types';
import { cn } from '@/lib/utils';

const STANCE: Record<LearningProfile['suggested_stance'], string> = {
  suppress_unless_new_evidence: 'Held back unless something new appears',
  downweight: 'Reported, not escalated, when borderline',
  trust_more: 'Trusted a little more',
  neutral: 'Unchanged',
};

export function LearningView() {
  const { data, error, reload } = useApi<Learning>('/learning');
  const reviewed = data?.agreement.reduce((sum, band) => sum + band.reviewed, 0) ?? 0;

  return (
    <PageContainer>
      <PageHeader
        title="Learning"
        description="What your decisions taught Keel. Every adjustment is capped, cites the decisions behind it and is dropped as soon as new evidence appears."
      />
      {error && !data ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data ? (
        <PanelSkeleton />
      ) : reviewed === 0 ? (
        <EmptyState
          icon={GraduationCap} title="Nothing learned yet"
          description="Decide on a finding in Escalations and its effect will show up here."
        />
      ) : (
        <div className="grid items-start gap-6 xl:grid-cols-3">
          <SectionCard className="xl:col-span-2" title="Active adjustments" padded={false}>
            {data.profiles.length === 0 && <p className="p-4 text-sm text-fg-muted">No decision so far calls for one.</p>}
            <ul className="divide-y divide-line">
              {data.profiles.map((p) => (
                <li key={`${p.shipment_id}-${p.domain}`} className="flex gap-4 px-4 py-4">
                  <div className="min-w-0 flex-1">
                    <p className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-semibold text-fg">{p.shipment_id}</span>
                      <DomainTag domain={p.domain} />
                      <span className="text-sm text-fg">{STANCE[p.suggested_stance]}</span>
                    </p>
                    <p className="mt-2 max-w-prose text-sm text-fg-muted">{p.rationale}</p>
                    <p className="mt-2 text-xs text-fg-subtle">Based on decision{p.evidence.length > 1 && 's'} {p.evidence.join(', ')}</p>
                  </div>
                  <p className="shrink-0 text-right">
                    <span className={cn('font-mono text-lg font-semibold', p.suggested_confidence_delta < 0 ? 'text-sev-high' : 'text-sev-nominal')}>
                      {p.suggested_confidence_delta > 0 && '+'}{p.suggested_confidence_delta}
                    </span>
                    <span className="block text-xs text-fg-subtle">confidence</span>
                  </p>
                </li>
              ))}
            </ul>
          </SectionCard>

          <SectionCard title="Do reviewers agree?" description="Confirmed findings, by how sure Keel was">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-fg-subtle">
                  <th scope="col" className="pb-2 font-medium">Confidence</th>
                  <th scope="col" className="pb-2 text-right font-medium">Confirmed</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {data.agreement.map((band) => (
                  <tr key={band.band}>
                    <td className="py-2 text-fg-muted">{band.band}</td>
                    <td className="py-2 text-right font-mono tabular-nums text-fg">
                      {band.reviewed ? `${band.agreed} of ${band.reviewed}` : 'No reviews'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {reviewed < 30 && (
              <p className="mt-3 text-xs text-fg-subtle">
                With {reviewed} reviews this is a tally, not yet a measure of accuracy.
              </p>
            )}
          </SectionCard>
        </div>
      )}
    </PageContainer>
  );
}
