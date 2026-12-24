'use client';

import { Suspense, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Ban, Check, Inbox, X } from 'lucide-react';
import {
  ActionButton, type Column, ConfidenceMeter, DataTable, DetailPanel, DomainTag, EmptyState,
  ErrorState, PageContainer, PageHeader, ReasonCodeTag, ReasoningChain, RiskPill, SeverityBadge,
  Skeleton, TableSkeleton,
} from '@/components/keel';
import { STATUS_CHANGED } from '@/components/keel/keel-shell';
import { messageOf, post, useApi } from '@/lib/keel/api';
import { moment } from '@/lib/keel/format';
import { severityMeta } from '@/lib/keel/tokens';
import type { Decision, Escalation, FindingPanel, LearningProfile, Status } from '@/lib/keel/types';

const COLUMNS: Column<Escalation>[] = [
  {
    key: 'priority', header: 'Priority', numeric: true, width: '84px',
    sortValue: (r) => r.effective_priority, cell: (r) => r.effective_priority,
  },
  {
    key: 'shipment', header: 'Shipment', sortValue: (r) => r.shipment_id,
    cell: (r) => <span className="font-mono font-semibold text-fg">{r.shipment_id}</span>,
  },
  { key: 'domain', header: 'Risk', sortValue: (r) => r.risk_domain, cell: (r) => <DomainTag domain={r.risk_domain} /> },
  {
    key: 'severity', header: 'Severity', numeric: true, sortValue: (r) => r.severity,
    cell: (r) => <RiskPill severity={r.severity} />,
  },
  {
    key: 'confidence', header: 'Confidence', sortValue: (r) => r.confidence,
    cell: (r) => <ConfidenceMeter value={r.confidence} size="sm" />,
  },
  {
    key: 'reason', header: 'Why you are asked', sortValue: (r) => r.reason_code ?? '',
    cell: (r) => r.reason_code && <ReasonCodeTag code={r.reason_code} />,
  },
  {
    key: 'verdict', header: 'Finding', className: 'max-w-96',
    cell: (r) => <span className="block truncate">{r.verdict_text}</span>,
  },
];

const CHOICES: { decision: Decision; label: string; icon: typeof Check; tone: 'signal' | 'neutral' | 'ghost'; hint: string }[] = [
  { decision: 'approved', label: 'Confirm', icon: Check, tone: 'signal', hint: 'The risk is real. Keel stops asking unless it gets worse.' },
  { decision: 'overridden', label: 'Overrule', icon: X, tone: 'neutral', hint: 'Keel misjudged it. The risk leaves the forecast.' },
  { decision: 'dismissed', label: 'Dismiss', icon: Ban, tone: 'ghost', hint: 'Not worth raising. Keel holds similar findings back.' },
];

function Review({ item, onDone, onClose }: { item: Escalation; onDone: (learned: string) => void; onClose: () => void }) {
  const { data, error, reload } = useApi<FindingPanel>(`/findings/${item.finding_id}`);
  const readOnly = useApi<Status>('/status').data?.read_only ?? false;
  const [note, setNote] = useState('');
  const [pending, setPending] = useState<Decision | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  const decide = async (decision: Decision) => {
    setPending(decision);
    setFailed(null);
    try {
      const result = await post<{ adjustment_profile: LearningProfile }>(
        `/findings/${item.finding_id}/feedback`, { decision, reviewer_note: note.trim() || null }
      );
      const { suggested_stance: stance, rationale } = result.adjustment_profile;
      onDone(stance === 'neutral' ? 'Decision recorded.' : `Decision recorded. ${rationale}`);
    } catch (reason) {
      setFailed(messageOf(reason));
      setPending(null);
    }
  };

  return (
    <DetailPanel
      open
      onOpenChange={(open) => !open && onClose()}
      headerAccent={severityMeta(item.severity).cssVar}
      title={<><span className="font-mono">{item.shipment_id}</span> {item.risk_domain} risk</>}
      subtitle={
        <div className="flex flex-wrap items-center gap-2">
          <SeverityBadge severity={item.severity} size="sm" />
          <ConfidenceMeter value={item.confidence} size="sm" />
          <span className="text-xs text-fg-subtle">{moment(item.created_at)}</span>
        </div>
      }
      footer={
        <div className="flex flex-col gap-3">
          <label className="text-xs text-fg-muted">
            Note (optional)
            <textarea
              value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={2000} disabled={readOnly}
              className="mt-1 w-full resize-none rounded-md border border-line-strong bg-well px-2.5 py-2 text-sm text-fg"
            />
          </label>
          {readOnly && <p className="text-xs text-fg-subtle">Decisions are turned off in this demo.</p>}
          {failed && <p role="alert" className="text-xs text-sev-high">{failed}</p>}
          <div className="flex flex-wrap gap-2">
            {CHOICES.map((c) => (
              <ActionButton
                key={c.decision} tone={c.tone} icon={c.icon} title={c.hint}
                disabled={readOnly || pending !== null} onClick={() => decide(c.decision)}
              >
                {pending === c.decision ? 'Saving' : c.label}
              </ActionButton>
            ))}
          </div>
        </div>
      }
    >
      <div className="flex flex-col gap-5">
        <p className="text-sm leading-relaxed text-fg">{item.verdict_text}</p>
        <div className="rounded-lg border border-signal/20 bg-signal/[0.06] p-3">
          <p className="label-micro mb-2">Why you are asked</p>
          <p className="text-sm leading-relaxed text-fg-muted">{item.rationale}</p>
        </div>
        <Link href={`/shipments/${item.shipment_id}`} className="text-sm text-fg underline underline-offset-4">
          Open the shipment
        </Link>
        <div>
          <p className="label-micro mb-3">How Keel got here</p>
          {data ? (
            <ReasoningChain steps={data.reasoning} />
          ) : error ? (
            <ErrorState message={error} onRetry={reload} />
          ) : (
            <div className="flex flex-col gap-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-12" />)}</div>
          )}
        </div>
      </div>
    </DetailPanel>
  );
}

function Queue() {
  const router = useRouter();
  const wanted = Number(useSearchParams().get('finding')) || null;
  const { data, error, reload } = useApi<{ escalations: Escalation[] }>('/escalations');
  const [learned, setLearned] = useState<string | null>(null);
  const selected = data?.escalations.find((e) => e.finding_id === wanted) ?? null;
  const select = (id: number | null) =>
    router.replace(id ? `/escalations?finding=${id}` : '/escalations', { scroll: false });

  if (error && !data) return <ErrorState message={error} onRetry={reload} />;
  if (!data) return <TableSkeleton rows={6} cols={6} />;
  return (
    <>
      {learned && (
        <p role="status" className="mb-4 rounded-md border border-line-strong bg-raised px-4 py-3 text-sm text-fg-muted">
          {learned}
        </p>
      )}
      {data.escalations.length === 0 ? (
        <EmptyState
          icon={Inbox} title="Nothing is waiting for you"
          description="Keel handled everything in the last pass on its own."
        />
      ) : (
        <DataTable
          columns={COLUMNS} rows={data.escalations} getRowKey={(r) => String(r.finding_id)}
          onRowClick={(r) => { setLearned(null); select(r.finding_id); }}
          activeRowKey={selected ? String(selected.finding_id) : undefined}
          initialSort={{ key: 'priority', dir: 'desc' }}
        />
      )}
      {selected && (
        <Review
          key={selected.finding_id} item={selected} onClose={() => select(null)}
          onDone={(message) => {
            setLearned(message);
            select(null);
            reload();
            window.dispatchEvent(new Event(STATUS_CHANGED));
          }}
        />
      )}
    </>
  );
}

export function EscalationsView() {
  return (
    <PageContainer>
      <PageHeader
        title="Escalations"
        description="Findings where your judgment changes the outcome: high stakes, and either uncertain or getting worse."
      />
      <Suspense fallback={<TableSkeleton rows={6} cols={6} />}><Queue /></Suspense>
    </PageContainer>
  );
}
