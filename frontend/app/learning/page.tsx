'use client';

import { useCallback, useEffect, useState } from 'react';
import { GraduationCap, ShieldCheck, ShieldAlert, ShieldMinus, TriangleAlert } from 'lucide-react';
import {
  PageContainer,
  PageHeader,
  SectionCard,
  DomainTag,
  MonoValue,
  ActionButton,
  EmptyState,
} from '@/components/keel';
import type { LearningProfile } from '@/lib/keel/placeholder';
import { ApiError, fetchLearningSummary, toLearningProfile } from '@/lib/keel/api';

const STANCE_META: Record<
  LearningProfile['stance'],
  { label: string; icon: React.ComponentType<{ className?: string }>; tone: string; ring: string }
> = {
  suppress_unless_new_evidence: {
    label: 'Suppress unless new evidence',
    icon: ShieldAlert,
    tone: 'text-sev-high',
    ring: 'border-sev-high/30',
  },
  downweight: {
    label: 'Downweight',
    icon: ShieldMinus,
    tone: 'text-sev-elevated',
    ring: 'border-sev-elevated/25',
  },
  trust_more: {
    label: 'Trust more',
    icon: ShieldCheck,
    tone: 'text-sev-nominal',
    ring: 'border-sev-nominal/25',
  },
  neutral: {
    label: 'Neutral',
    icon: ShieldMinus,
    tone: 'text-fg-muted',
    ring: 'border-line',
  },
};

export default function LearningPage() {
  const [profiles, setProfiles] = useState<LearningProfile[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const summary = await fetchLearningSummary();
      setProfiles(summary.profiles.map(toLearningProfile));
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : 'Failed to load learning profiles.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <PageContainer>
      <PageHeader
        eyebrow="Closed feedback loop"
        title="What Keel has learned"
        description="Human corrections become bounded, explainable adjustments per shipment and domain. Every profile cites the feedback it rests on — delete those rows and it reverts to neutral."
        actions={
          <span className="inline-flex items-center gap-2 rounded-md border border-line bg-panel px-3 py-1.5">
            <GraduationCap className="size-4 text-fg-subtle" />
            <MonoValue className="text-sm text-fg">{profiles?.length ?? '—'}</MonoValue>
            <span className="text-xs text-fg-subtle">active profiles</span>
          </span>
        }
      />

      {loading && (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-44 animate-pulse rounded-lg border border-line bg-well" />
          ))}
        </div>
      )}

      {!loading && loadError && (
        <EmptyState
          icon={TriangleAlert}
          title="Could not load learning profiles"
          description={loadError}
          action={
            <ActionButton tone="neutral" onClick={load}>
              Retry
            </ActionButton>
          }
        />
      )}

      {!loading && !loadError && profiles && profiles.length === 0 && (
        <EmptyState
          icon={GraduationCap}
          title="Nothing learned yet"
          description="No human feedback has been recorded, so every domain is still neutral. Approve, override or dismiss a finding on the Escalations page to start building a profile."
        />
      )}

      {!loading && !loadError && profiles && profiles.length > 0 && (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {profiles.map((p, i) => {
            const meta = STANCE_META[p.stance];
            const Icon = meta.icon;
            return (
              <SectionCard key={i} className={meta.ring} padded>
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-sm font-semibold text-fg">{p.shipmentId}</span>
                    <DomainTag domain={p.domain} />
                  </div>
                  <span
                    className={`font-mono text-lg font-semibold tabular-nums ${
                      p.confidenceDelta < 0 ? 'text-sev-high' : 'text-sev-nominal'
                    }`}
                  >
                    {p.confidenceDelta > 0 ? '+' : ''}
                    {p.confidenceDelta}
                  </span>
                </div>

                <div className={`mt-3 inline-flex items-center gap-1.5 ${meta.tone}`}>
                  <Icon className="size-3.5" />
                  <span className="text-xs font-medium">{meta.label}</span>
                </div>

                <p className="mt-3 text-sm leading-relaxed text-fg-muted">{p.rationale}</p>

                <div className="mt-4 grid grid-cols-3 gap-2 border-t border-line pt-3">
                  <div>
                    <p className="label-micro">Corrections</p>
                    <MonoValue className="text-sm text-fg">{p.corrections}</MonoValue>
                  </div>
                  <div>
                    <p className="label-micro">Approvals</p>
                    <MonoValue className="text-sm text-fg">{p.approvals}</MonoValue>
                  </div>
                  <div>
                    <p className="label-micro">Guard @</p>
                    <MonoValue className="text-sm text-fg">
                      {p.baselineSeverity ?? '—'}
                    </MonoValue>
                  </div>
                </div>

                <p className="mt-3 font-mono text-[0.625rem] text-fg-subtle">
                  cites human_feedback [{p.evidence.join(', ')}]
                </p>
              </SectionCard>
            );
          })}
        </div>
      )}
    </PageContainer>
  );
}
