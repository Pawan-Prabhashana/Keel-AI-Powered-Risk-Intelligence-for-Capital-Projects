'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ArrowRight, Inbox } from 'lucide-react';
import {
  ActionLink, DomainTag, EmptyState, ErrorState, OutlookTag, PageContainer,
  PageHeader, PanelSkeleton, ReasonCodeTag, SectionCard, SeverityBadge, SharedCauses, StatCard,
  StatSkeleton,
} from '@/components/keel';
import { RouteMap } from '@/components/keel/route-map';
import { useApi } from '@/lib/keel/api';
import { days, day, moment, percent, plural, usd } from '@/lib/keel/format';
import type { Portfolio } from '@/lib/keel/types';

const seeAll = 'inline-flex items-center gap-1 text-xs font-medium text-fg-muted hover:text-fg';

export function PortfolioView() {
  const router = useRouter();
  const { data, error, reload } = useApi<Portfolio>('/portfolio');

  if (error && !data) {
    return (
      <PageContainer>
        <PageHeader title="Portfolio" />
        <ErrorState message={error} onRetry={reload} />
      </PageContainer>
    );
  }
  if (!data) {
    return (
      <PageContainer>
        <PageHeader title="Portfolio" />
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => <StatSkeleton key={i} />)}
        </div>
        <PanelSkeleton className="mt-6" />
      </PageContainer>
    );
  }

  const { risk, shipments, escalations, correlation_groups: groups, run } = data;
  const costly = [...shipments].sort((a, b) => b.forecast.expected_cost - a.forecast.expected_cost);

  return (
    <PageContainer>
      <PageHeader
        title="Portfolio"
        description={run ? `Last checked ${moment(run.finished_at ?? run.started_at)}.` : 'Not checked yet.'}
        actions={
          <>
            <ActionLink href="/planner">Plan mitigation</ActionLink>
            {escalations.length > 0 && (
              <ActionLink href="/escalations" tone="signal">Review {plural(escalations.length, 'finding')}</ActionLink>
            )}
          </>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard
          label="Expected delay cost" value={usd(risk.expected_cost)}
          hint={`1 in 20 chance of more than ${usd(risk.p95_cost)}`}
        />
        <StatCard
          label="Shipments likely late" value={`${risk.expected_late.toFixed(1)} of ${shipments.length}`}
          hint="Average over the simulations"
        />
        <StatCard
          label="Waiting for review" value={escalations.length}
          hint="Findings that need a person" attention={escalations.length > 0}
        />
        <StatCard
          label="Shared causes" value={groups.length}
          hint="Risks hitting several shipments"
        />
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <div className="flex min-w-0 flex-col gap-6 xl:col-span-2">
          <SectionCard title="Routes" padded={false}>
            <RouteMap shipments={shipments} />
          </SectionCard>

          <SectionCard
            title="Costliest shipments"
            padded={false}
            actions={<Link href="/shipments" className={seeAll}>All shipments <ArrowRight className="size-3.5" /></Link>}
          >
            <ul className="divide-y divide-line">
              {costly.slice(0, 6).map((s) => (
                <li key={s.id}>
                  <button
                    type="button"
                    onClick={() => router.push(`/shipments/${s.id}`)}
                    className="flex w-full items-center gap-4 px-4 py-3 text-left transition-colors hover:bg-raised/50"
                  >
                    <span className="w-16 shrink-0 font-mono text-sm font-semibold text-fg">{s.id}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm text-fg">{s.equipment}</span>
                      <span className="mt-0.5 block truncate text-xs text-fg-subtle">
                        {s.project_name}, needed {day(s.needed_on)}
                      </span>
                    </span>
                    <span className="hidden w-28 shrink-0 sm:block">
                      <OutlookTag pMiss={s.forecast.p_miss} />
                      <span className="mt-0.5 block text-xs text-fg-subtle">
                        {percent(s.forecast.p_miss)}, {days(s.forecast.expected_days_late)}
                      </span>
                    </span>
                    <span className="w-16 shrink-0 text-right font-mono text-sm tabular-nums text-fg">
                      {usd(s.forecast.expected_cost)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </SectionCard>
        </div>

        <div className="flex min-w-0 flex-col gap-6">
          <SectionCard
            title="Needs a decision"
            padded={escalations.length === 0}
            actions={escalations.length > 0 && (
              <Link href="/escalations" className={seeAll}>Open queue <ArrowRight className="size-3.5" /></Link>
            )}
          >
            {escalations.length === 0 ? (
              <EmptyState icon={Inbox} title="Nothing is waiting for you" />
            ) : (
              <ul className="divide-y divide-line">
                {escalations.slice(0, 4).map((e) => (
                  <li key={e.finding_id} className="px-4 py-3">
                    <Link href={`/escalations?finding=${e.finding_id}`} className="block">
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-sm font-semibold text-fg">{e.shipment_id}</span>
                        <DomainTag domain={e.risk_domain} />
                        <SeverityBadge severity={e.severity} size="sm" />
                      </span>
                      <span className="mt-1.5 line-clamp-2 text-sm text-fg-muted">{e.verdict_text}</span>
                      {e.reason_code && <ReasonCodeTag code={e.reason_code} className="mt-2" />}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </SectionCard>

          {groups.length > 0 && <SharedCauses groups={groups} />}
        </div>
      </div>
    </PageContainer>
  );
}
