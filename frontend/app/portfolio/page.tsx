'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowRight, TriangleAlert, Clock, Inbox } from 'lucide-react';
import {
  PageContainer,
  PageHeader,
  SectionCard,
  StatCard,
  CorrelationCard,
  SeverityBadge,
  ConfidenceMeter,
  ReasonCodeTag,
  DomainTag,
  ActionButton,
  ShipmentStatus,
  VarianceValue,
  SeverityLegend,
  EmptyState,
  StatSkeleton,
} from '@/components/keel';
import type { Escalation, CorrelationGroup, Shipment } from '@/lib/keel/placeholder';
import {
  ApiError,
  fetchPortfolio,
  fetchScheduleComparison,
  toCorrelationGroup,
  toEscalation,
  toShipment,
  type ApiScheduleRow,
} from '@/lib/keel/api';

export default function PortfolioPage() {
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [run, setRun] = useState<{
    id: number;
    finishedAt: string | null;
    shipmentsChecked: number;
    itemsPromoted: number;
    notes: string;
  } | null>(null);
  const [counts, setCounts] = useState({
    correlationGroups: 0,
    correlatedShipments: 0,
    escalations: 0,
    findings: 0,
  });
  const [escalations, setEscalations] = useState<Escalation[]>([]);
  const [correlationGroups, setCorrelationGroups] = useState<CorrelationGroup[]>([]);
  const [shipments, setShipments] = useState<Shipment[]>([]);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [portfolio, scheduleRows] = await Promise.all([
        fetchPortfolio(),
        fetchScheduleComparison().catch(() => [] as ApiScheduleRow[]),
      ]);

      const mappedEscalations = portfolio.escalations.map(toEscalation);
      setEscalations(mappedEscalations);
      setCorrelationGroups(portfolio.correlation_groups.map(toCorrelationGroup));
      setCounts({
        correlationGroups: portfolio.counts.correlation_groups,
        correlatedShipments: portfolio.counts.correlated_shipments,
        escalations: portfolio.counts.escalations,
        findings: portfolio.counts.findings,
      });
      setRun(
        portfolio.run
          ? {
              id: portfolio.run.id,
              finishedAt: portfolio.run.finished_at,
              shipmentsChecked: portfolio.run.shipments_checked,
              itemsPromoted: portfolio.run.items_promoted,
              notes: `${portfolio.run.status === 'complete' ? 'Complete' : portfolio.run.status} pass over ${portfolio.run.shipments_checked} shipment(s).`,
            }
          : null
      );

      const escalationsByShipment = new Map<string, Escalation[]>();
      for (const e of mappedEscalations) {
        const list = escalationsByShipment.get(e.shipmentId) || [];
        list.push(e);
        escalationsByShipment.set(e.shipmentId, list);
      }
      setShipments(
        scheduleRows.map((row) =>
          toShipment(row, escalationsByShipment.get(row.equipment_code) || [])
        )
      );
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : 'Failed to load the portfolio.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const topEscalations = escalations.slice(0, 4);

  const stats = [
    {
      label: 'Shipments watched',
      value: shipments.length,
      hint: 'Active in portfolio',
      trend: 'flat' as const,
      attention: false,
    },
    {
      label: 'Open escalations',
      value: counts.escalations,
      hint: 'Awaiting a human decision',
      trend: undefined,
      attention: counts.escalations > 0,
    },
    {
      label: 'Correlated shipments',
      value: counts.correlatedShipments,
      hint: `${counts.correlationGroups} shared-cause cluster(s)`,
      trend: undefined,
      attention: false,
    },
    {
      label: 'Findings this pass',
      value: counts.findings,
      hint: run ? `Run #${run.id}` : 'No runs recorded yet',
      trend: undefined,
      attention: false,
    },
  ];

  if (loading) {
    return (
      <PageContainer>
        <PageHeader
          eyebrow="Loading…"
          title="Portfolio"
          description="Every shipment Keel is watching, the risks it judged material this pass, and the shared causes tying them together."
        />
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <StatSkeleton key={i} />
          ))}
        </div>
      </PageContainer>
    );
  }

  if (loadError) {
    return (
      <PageContainer>
        <PageHeader eyebrow="Portfolio" title="Portfolio" />
        <EmptyState
          icon={TriangleAlert}
          title="Could not load the portfolio"
          description={loadError}
          action={
            <ActionButton tone="neutral" onClick={load}>
              Retry
            </ActionButton>
          }
        />
      </PageContainer>
    );
  }

  return (
    <PageContainer>
      <PageHeader
        eyebrow={run ? `Run #${run.id} · ${run.finishedAt ?? 'in progress'}` : 'No runs yet'}
        title="Portfolio"
        description="Every shipment Keel is watching, the risks it judged material this pass, and the shared causes tying them together."
        actions={
          <>
            <Link href="/activity">
              <ActionButton tone="neutral" icon={Clock}>
                Run history
              </ActionButton>
            </Link>
            <Link href="/escalations">
              <ActionButton tone="signal" icon={TriangleAlert}>
                Review queue · {escalations.length}
              </ActionButton>
            </Link>
          </>
        }
      />

      {/* Headline stats */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {stats.map((s) => (
          <StatCard
            key={s.label}
            label={s.label}
            value={s.value}
            hint={s.hint}
            trend={s.trend}
            trendIntent={s.attention ? 'risk' : 'neutral'}
            attention={s.attention}
          />
        ))}
      </div>

      {/* Main grid: escalations preview + side rail */}
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        {/* Escalation preview */}
        <div className="lg:col-span-2">
          <SectionCard
            eyebrow="Needs a human"
            title="Top escalations"
            padded={topEscalations.length === 0}
            actions={
              <Link
                href="/escalations"
                className="inline-flex items-center gap-1 text-xs font-medium text-fg-muted outline-none transition-colors hover:text-fg focus-visible:ring-2 focus-visible:ring-signal"
              >
                Open queue
                <ArrowRight className="size-3.5" />
              </Link>
            }
          >
            {topEscalations.length === 0 ? (
              <EmptyState
                icon={Inbox}
                title="Nothing awaiting review"
                description="No open escalations from the latest pass."
              />
            ) : (
              <ul className="divide-y divide-line">
                {topEscalations.map((e) => (
                  <li
                    key={e.findingId}
                    className="group relative flex items-start gap-4 px-4 py-3.5 transition-colors hover:bg-raised/40"
                  >
                    {e.effectivePriority >= 90 && (
                      <span className="absolute inset-y-2 left-0 w-[2px] rounded-full bg-signal/70" />
                    )}
                    <div className="flex w-24 shrink-0 flex-col gap-1.5">
                      <span className="font-mono text-sm font-semibold text-fg">{e.shipmentId}</span>
                      <DomainTag domain={e.riskDomain} />
                    </div>

                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <SeverityBadge severity={e.severity} size="sm" />
                        <ReasonCodeTag code={e.reasonCode} action={e.action} />
                        {e.correlationBoost > 0 && (
                          <span className="font-mono text-[0.625rem] text-stage-correlation">
                            +{e.correlationBoost} corr
                          </span>
                        )}
                      </div>
                      <p className="mt-1.5 line-clamp-2 text-sm text-fg-muted">{e.verdict}</p>
                    </div>

                    <div className="hidden w-28 shrink-0 flex-col items-end gap-1.5 sm:flex">
                      <span className="label-micro">Confidence</span>
                      <ConfidenceMeter value={e.confidence} size="sm" />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </SectionCard>

          {/* Watchlist */}
          <SectionCard
            className="mt-6"
            eyebrow="Portfolio"
            title="Shipments"
            padded={shipments.length === 0}
          >
            {shipments.length === 0 ? (
              <EmptyState
                icon={Inbox}
                title="No schedule data available"
                description="The schedule comparison endpoint returned no rows."
              />
            ) : (
              <ul className="divide-y divide-line">
                {shipments.map((s) => (
                  <li key={s.id} className="flex items-center gap-4 px-4 py-3">
                    <span className="w-16 shrink-0 font-mono text-sm font-semibold text-fg">
                      {s.id}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm text-fg">{s.equipmentName}</p>
                      <p className="mt-0.5 font-mono text-[0.6875rem] text-fg-subtle">
                        {s.originPort} → {s.destinationPort} · {s.supplier}
                      </p>
                    </div>
                    <div className="hidden w-20 shrink-0 text-right sm:block">
                      <span className="label-micro block">Variance</span>
                      <VarianceValue days={s.varianceDays} className="text-sm" />
                    </div>
                    <div className="w-24 shrink-0 text-right">
                      <ShipmentStatus status={s.status} className="justify-end" />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </SectionCard>
        </div>

        {/* Side rail: correlation + legend */}
        <div className="flex flex-col gap-6">
          <div>
            <div className="mb-3 flex items-center justify-between">
              <p className="eyebrow">Shared-cause clusters</p>
              <span className="font-mono text-xs text-fg-subtle">
                {correlationGroups.length} active
              </span>
            </div>
            <div className="flex flex-col gap-3">
              {correlationGroups.length === 0 ? (
                <p className="rounded-lg border border-dashed border-line px-4 py-6 text-center text-xs text-fg-subtle">
                  No correlated clusters this pass.
                </p>
              ) : (
                correlationGroups.map((g) => <CorrelationCard key={g.id} group={g} href="/escalations" />)
              )}
            </div>
          </div>

          <SectionCard eyebrow="Reference" title="Severity scale">
            <p className="mb-3 text-xs text-fg-subtle">
              One color language, calm to alarm, reused across every severity in the product.
            </p>
            <SeverityLegend />
            <div className="mt-4 grid grid-cols-5 overflow-hidden rounded-md border border-line">
              {[12, 34, 52, 70, 90].map((v) => (
                <div key={v} className="flex flex-col items-center gap-1.5 bg-panel px-1 py-2.5">
                  <SeverityBadge severity={v} showLabel={false} size="sm" />
                </div>
              ))}
            </div>
          </SectionCard>

          {run && (
            <SectionCard eyebrow="This pass" title={`Run #${run.id}`}>
              <dl className="grid grid-cols-2 gap-y-3 text-sm">
                <dt className="text-fg-subtle">Shipments</dt>
                <dd className="text-right font-mono text-fg">{run.shipmentsChecked}</dd>
                <dt className="text-fg-subtle">Findings</dt>
                <dd className="text-right font-mono text-fg">{counts.findings}</dd>
                <dt className="text-fg-subtle">Promoted</dt>
                <dd className="text-right font-mono text-signal">{run.itemsPromoted}</dd>
                <dt className="text-fg-subtle">Clusters</dt>
                <dd className="text-right font-mono text-fg">{counts.correlationGroups}</dd>
              </dl>
              <p className="mt-3 border-t border-line pt-3 text-xs leading-relaxed text-fg-subtle">
                {run.notes}
              </p>
            </SectionCard>
          )}
        </div>
      </div>
    </PageContainer>
  );
}
