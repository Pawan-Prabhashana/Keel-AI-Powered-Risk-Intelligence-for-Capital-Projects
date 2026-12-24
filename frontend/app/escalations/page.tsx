'use client';

import { useCallback, useEffect, useState } from 'react';
import { Check, X, Ban, TriangleAlert, Inbox } from 'lucide-react';
import {
  PageContainer,
  PageHeader,
  DataTable,
  type Column,
  SeverityBadge,
  RiskPill,
  ConfidenceMeter,
  ReasonCodeTag,
  DomainTag,
  DetailPanel,
  ReasoningChain,
  ActionButton,
  Field,
  EmptyState,
  TableSkeleton,
} from '@/components/keel';
import { severityMeta } from '@/lib/keel/tokens';
import type { Escalation, ReasoningStep } from '@/lib/keel/placeholder';
import {
  ApiError,
  fetchEscalations,
  fetchFindingReasoning,
  submitFindingFeedback,
  toEscalation,
  toReasoningStep,
} from '@/lib/keel/api';

type Decision = 'approved' | 'overridden' | 'dismissed';

export default function EscalationsPage() {
  const [escalations, setEscalations] = useState<Escalation[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const [selected, setSelected] = useState<Escalation | null>(null);
  const [open, setOpen] = useState(false);

  const [reasoning, setReasoning] = useState<ReasoningStep[] | null>(null);
  const [reasoningLoading, setReasoningLoading] = useState(false);
  const [reasoningError, setReasoningError] = useState<string | null>(null);

  const [decisionPending, setDecisionPending] = useState<Decision | null>(null);
  const [decisionError, setDecisionError] = useState<string | null>(null);
  const [lastLearning, setLastLearning] = useState<string | null>(null);

  const loadEscalations = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const { escalations: rows } = await fetchEscalations();
      setEscalations(rows.map(toEscalation));
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : 'Failed to load escalations.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadEscalations();
  }, [loadEscalations]);

  const openFor = async (row: Escalation) => {
    setSelected(row);
    setOpen(true);
    setDecisionError(null);
    setLastLearning(null);
    setReasoning(null);
    setReasoningError(null);
    setReasoningLoading(true);
    try {
      const panel = await fetchFindingReasoning(row.findingId);
      setReasoning(panel.reasoning.map(toReasoningStep));
    } catch (err) {
      setReasoningError(
        err instanceof ApiError ? err.message : 'Failed to load the reasoning chain.'
      );
    } finally {
      setReasoningLoading(false);
    }
  };

  const decide = async (decision: Decision) => {
    if (!selected) return;
    setDecisionPending(decision);
    setDecisionError(null);
    try {
      const result = await submitFindingFeedback(selected.findingId, { decision });
      setLastLearning(
        result.adjustment_profile.suggested_stance === 'neutral'
          ? 'Recorded. No adjustment profile yet for this shipment/domain.'
          : `Learned: ${result.adjustment_profile.rationale}`
      );
      // The finding is no longer open once a decision is recorded - drop it
      // from the queue and close the panel rather than show a stale row.
      setEscalations((prev) => (prev ? prev.filter((e) => e.findingId !== selected.findingId) : prev));
      setOpen(false);
    } catch (err) {
      setDecisionError(
        err instanceof ApiError ? err.message : 'Failed to record the decision.'
      );
    } finally {
      setDecisionPending(null);
    }
  };

  const columns: Column<Escalation>[] = [
    {
      key: 'priority',
      header: 'Pri',
      numeric: true,
      width: '64px',
      sortValue: (r) => r.effectivePriority,
      cell: (r) => (
        <span className="inline-flex items-center gap-1.5">
          <span className="font-semibold">{r.effectivePriority}</span>
          {r.correlationBoost > 0 && (
            <span className="text-[0.625rem] text-stage-correlation">+{r.correlationBoost}</span>
          )}
        </span>
      ),
    },
    {
      key: 'shipment',
      header: 'Shipment',
      width: '96px',
      sortValue: (r) => r.shipmentId,
      cell: (r) => <span className="font-mono font-semibold text-fg">{r.shipmentId}</span>,
    },
    {
      key: 'domain',
      header: 'Domain',
      width: '110px',
      sortValue: (r) => r.riskDomain,
      cell: (r) => <DomainTag domain={r.riskDomain} />,
    },
    {
      key: 'severity',
      header: 'Severity',
      numeric: true,
      width: '90px',
      sortValue: (r) => r.severity,
      cell: (r) => <RiskPill severity={r.severity} />,
    },
    {
      key: 'confidence',
      header: 'Confidence',
      width: '150px',
      align: 'left',
      sortValue: (r) => r.confidence,
      cell: (r) => <ConfidenceMeter value={r.confidence} size="sm" />,
    },
    {
      key: 'reason',
      header: 'Reason',
      sortValue: (r) => r.reasonCode,
      cell: (r) => <ReasonCodeTag code={r.reasonCode} action={r.action} />,
    },
    {
      key: 'verdict',
      header: 'Verdict',
      className: 'max-w-[280px]',
      cell: (r) => (
        <span className="line-clamp-1 text-fg-muted">{r.verdict}</span>
      ),
    },
  ];

  return (
    <PageContainer>
      <PageHeader
        eyebrow="The human queue"
        title="Escalations"
        description="Only genuinely uncertain, high-stakes findings reach this queue. Everything else Keel handled itself. Sorted by effective priority — correlation-boosted items rise."
      />

      {loading && <TableSkeleton rows={6} cols={7} />}

      {!loading && loadError && (
        <EmptyState
          icon={TriangleAlert}
          title="Could not load escalations"
          description={loadError}
          action={
            <ActionButton tone="neutral" onClick={loadEscalations}>
              Retry
            </ActionButton>
          }
        />
      )}

      {!loading && !loadError && escalations && escalations.length === 0 && (
        <EmptyState
          icon={Inbox}
          title="Nothing awaiting review"
          description="Every finding from the latest pass was resolved automatically. That's the system working, not a gap in it."
        />
      )}

      {!loading && !loadError && escalations && escalations.length > 0 && (
        <>
          <DataTable
            columns={columns}
            rows={escalations}
            getRowKey={(r) => String(r.findingId)}
            onRowClick={openFor}
            activeRowKey={selected ? String(selected.findingId) : undefined}
            initialSort={{ key: 'priority', dir: 'desc' }}
          />

          <p className="mt-3 text-xs text-fg-subtle">
            {escalations.length} awaiting review · click a row to open its reasoning chain
          </p>
        </>
      )}

      {/* Detail panel — the reasoning chain behind the selected escalation */}
      <DetailPanel
        open={open}
        onOpenChange={setOpen}
        headerAccent={selected ? severityMeta(selected.severity).cssVar : undefined}
        eyebrow={selected ? `Finding #${selected.findingId} · ${selected.createdAt}` : ''}
        title={
          selected ? (
            <span className="flex items-center gap-2">
              <span className="font-mono">{selected.shipmentId}</span>
              <span className="text-fg-subtle">/</span>
              <span className="capitalize">{selected.riskDomain}</span>
            </span>
          ) : (
            ''
          )
        }
        subtitle={
          selected && (
            <div className="flex flex-wrap items-center gap-2">
              <SeverityBadge severity={selected.severity} size="sm" />
              <ReasonCodeTag code={selected.reasonCode} action={selected.action} />
            </div>
          )
        }
        footer={
          <div className="flex flex-col gap-2">
            {decisionError && <p className="text-xs text-sev-high">{decisionError}</p>}
            {lastLearning && <p className="text-xs text-fg-subtle">{lastLearning}</p>}
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs text-fg-subtle">Record your decision</span>
              <div className="flex items-center gap-2">
                <ActionButton
                  tone="ghost"
                  icon={Ban}
                  disabled={decisionPending !== null}
                  onClick={() => decide('dismissed')}
                >
                  {decisionPending === 'dismissed' ? 'Dismissing…' : 'Dismiss'}
                </ActionButton>
                <ActionButton
                  tone="neutral"
                  icon={X}
                  disabled={decisionPending !== null}
                  onClick={() => decide('overridden')}
                >
                  {decisionPending === 'overridden' ? 'Overriding…' : 'Override'}
                </ActionButton>
                <ActionButton
                  tone="signal"
                  icon={Check}
                  disabled={decisionPending !== null}
                  onClick={() => decide('approved')}
                >
                  {decisionPending === 'approved' ? 'Approving…' : 'Approve'}
                </ActionButton>
              </div>
            </div>
          </div>
        }
      >
        {selected && (
          <div className="flex flex-col gap-5">
            {/* Snapshot */}
            <div className="grid grid-cols-2 gap-4 rounded-lg border border-line bg-panel p-4">
              <Field label="Severity" mono>
                {selected.severity}
              </Field>
              <Field label="Confidence" mono>
                {selected.confidence}
              </Field>
              <Field label="Priority" mono>
                {selected.priority}
                {selected.correlationBoost > 0 && (
                  <span className="ml-1 text-stage-correlation">
                    +{selected.correlationBoost} → {selected.effectivePriority}
                  </span>
                )}
              </Field>
              <Field label="Material" mono>
                {selected.isMaterial ? 'yes' : 'no'}
              </Field>
            </div>

            {/* Rationale */}
            <div>
              <p className="label-micro mb-2">Policy rationale</p>
              <p className="rounded-lg border border-signal/20 bg-signal/[0.06] p-3 text-sm leading-relaxed text-fg">
                {selected.rationale}
              </p>
            </div>

            {/* Reasoning chain */}
            <div>
              <p className="label-micro mb-3">Reasoning chain</p>
              {reasoningLoading && (
                <div className="flex flex-col gap-3">
                  {[0, 1, 2].map((i) => (
                    <div key={i} className="h-12 animate-pulse rounded bg-well" />
                  ))}
                </div>
              )}
              {!reasoningLoading && reasoningError && (
                <p className="text-xs text-sev-high">{reasoningError}</p>
              )}
              {!reasoningLoading && !reasoningError && reasoning && reasoning.length === 0 && (
                <p className="text-xs text-fg-subtle">
                  No reasoning steps recorded for this finding.
                </p>
              )}
              {!reasoningLoading && !reasoningError && reasoning && reasoning.length > 0 && (
                <ReasoningChain steps={reasoning} />
              )}
            </div>
          </div>
        )}
      </DetailPanel>
    </PageContainer>
  );
}
