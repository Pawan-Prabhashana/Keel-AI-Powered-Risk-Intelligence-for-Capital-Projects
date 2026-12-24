'use client';

import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, Circle, XCircle, TriangleAlert } from 'lucide-react';
import {
  PageContainer,
  PageHeader,
  SectionCard,
  MonoValue,
  ActionButton,
  EmptyState,
} from '@/components/keel';
import type { MonitorRun } from '@/lib/keel/placeholder';
import { ApiError, fetchRuns, toMonitorRun } from '@/lib/keel/api';

export default function ActivityPage() {
  const [runs, setRuns] = useState<MonitorRun[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const { runs: rows } = await fetchRuns();
      setRuns(rows.map(toMonitorRun));
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : 'Failed to load run history.');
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
        eyebrow="Monitor runs"
        title="Activity"
        description="Every full agent pass over the portfolio. Each run reads prior history, judges each shipment, and writes its findings back."
      />

      {loading && (
        <SectionCard padded={false}>
          <div className="divide-y divide-line">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-20 animate-pulse bg-well/40 px-4 py-4" />
            ))}
          </div>
        </SectionCard>
      )}

      {!loading && loadError && (
        <EmptyState
          icon={TriangleAlert}
          title="Could not load run history"
          description={loadError}
          action={
            <ActionButton tone="neutral" onClick={load}>
              Retry
            </ActionButton>
          }
        />
      )}

      {!loading && !loadError && runs && runs.length === 0 && (
        <EmptyState
          icon={Circle}
          title="No runs recorded yet"
          description="Once a monitoring pass completes, it will show up here."
        />
      )}

      {!loading && !loadError && runs && runs.length > 0 && (
        <SectionCard padded={false}>
          <ol className="divide-y divide-line">
            {runs.map((run, i) => (
              <li key={run.id} className="flex gap-4 px-4 py-4">
                {/* timeline node */}
                <div className="relative flex flex-col items-center">
                  {run.status === 'complete' ? (
                    <CheckCircle2 className="size-4 text-sev-nominal" />
                  ) : run.status === 'failed' ? (
                    <XCircle className="size-4 text-sev-high" />
                  ) : (
                    <Circle className="size-4 text-fg-subtle" />
                  )}
                  {i < runs.length - 1 && <span className="mt-1 w-px flex-1 bg-line" />}
                </div>

                <div className="min-w-0 flex-1 pb-1">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <span className="font-display text-sm font-semibold text-fg">
                      Run #{run.id}
                    </span>
                    <span className="font-mono text-xs text-fg-subtle">{run.startedAt}</span>
                    <span
                      className={
                        run.status === 'complete'
                          ? 'rounded border border-sev-nominal/25 bg-sev-nominal/10 px-1.5 py-0.5 font-mono text-[0.625rem] uppercase tracking-wide text-sev-nominal'
                          : run.status === 'failed'
                            ? 'rounded border border-sev-high/25 bg-sev-high/10 px-1.5 py-0.5 font-mono text-[0.625rem] uppercase tracking-wide text-sev-high'
                            : 'rounded border border-line-strong bg-well px-1.5 py-0.5 font-mono text-[0.625rem] uppercase tracking-wide text-fg-muted'
                      }
                    >
                      {run.status}
                    </span>
                  </div>
                  {run.notes && <p className="mt-1.5 text-sm text-fg-muted">{run.notes}</p>}

                  <div className="mt-2.5 flex flex-wrap gap-x-5 gap-y-1 font-mono text-[0.6875rem] text-fg-subtle">
                    <span>
                      <MonoValue className="text-fg-muted">{run.shipmentsChecked}</MonoValue> checked
                    </span>
                    <span>
                      <MonoValue className="text-fg-muted">{run.findings}</MonoValue> findings
                    </span>
                    <span>
                      <MonoValue className={run.itemsPromoted > 0 ? 'text-signal' : 'text-fg-muted'}>
                        {run.itemsPromoted}
                      </MonoValue>{' '}
                      promoted
                    </span>
                    <span>
                      <MonoValue className="text-fg-muted">{run.correlationGroups}</MonoValue> clusters
                    </span>
                  </div>
                </div>
              </li>
            ))}
          </ol>
        </SectionCard>
      )}
    </PageContainer>
  );
}
