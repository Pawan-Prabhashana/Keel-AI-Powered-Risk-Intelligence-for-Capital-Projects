'use client';

import Link from 'next/link';
import { Check, Download, MessageSquareText } from 'lucide-react';
import {
  ActionLink, ConfidenceMeter, DomainTag, ErrorState, OutlookTag, PageContainer,
  PageHeader, PanelSkeleton, SectionCard, SeverityBadge, SharedCauses, StatCard,
  StatSkeleton,
} from '@/components/keel';
import { BarList, ContributionBars } from '@/components/charts/bars';
import { DeliveryHistogram } from '@/components/charts/delivery-histogram';
import { LineChart } from '@/components/charts/line-chart';
import { useApi } from '@/lib/keel/api';
import { day, days, mode, percent, plural, shortDay, usd, usdExact } from '@/lib/keel/format';
import type { Milestone, Mitigations, ShipmentDetail } from '@/lib/keel/types';
import { cn } from '@/lib/utils';

const LIST = new Intl.ListFormat('en', { type: 'conjunction' });
const DECISIONS = { approved: 'Confirmed', overridden: 'Overruled', dismissed: 'Dismissed' };

function MilestoneTrack({ milestones }: { milestones: Milestone[] }) {
  const next = milestones.find((m) => !m.actual_on)?.seq;
  return (
    <ol className="grid gap-4 sm:grid-cols-3 xl:grid-cols-6">
      {milestones.map((m) => {
        const slip = Math.round(
          (Date.parse(m.actual_on ?? m.forecast_on) - Date.parse(m.planned_on)) / 86_400_000
        );
        return (
          <li key={m.seq} className="flex gap-3 sm:block">
            <div className="flex items-center sm:mb-2.5">
              <span
                className={cn(
                  'flex size-5 shrink-0 items-center justify-center rounded-full border',
                  m.actual_on ? 'border-transparent bg-well text-fg-muted'
                    : m.seq === next ? 'border-signal bg-signal/15' : 'border-line-strong'
                )}
              >
                {m.actual_on && <Check className="size-3" />}
                {m.seq === next && <span className="size-1.5 rounded-full bg-signal" />}
              </span>
              <span className="ml-3 hidden h-px flex-1 bg-line sm:block" />
            </div>
            <div>
              <p className={cn('text-sm', m.actual_on ? 'text-fg-muted' : 'text-fg')}>{m.name}</p>
              <p className="mt-0.5 font-mono text-xs text-fg-subtle">
                {day(m.actual_on ?? m.forecast_on)}
              </p>
              {slip > 0 && <p className="mt-0.5 text-xs text-sev-high">{plural(slip, 'day')} behind plan</p>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function Options({ id }: { id: string }) {
  const { data, error, reload } = useApi<Mitigations>(`/shipments/${id}/mitigations`);
  if (error && !data) return <ErrorState message={error} onRetry={reload} />;
  if (!data) return <PanelSkeleton />;
  return (
    <SectionCard
      title="What can be done"
      description="Each action is simulated on the same draws as the forecast above."
      padded={false}
    >
      {data.options.length === 0 ? (
        <p className="p-4 text-sm text-fg-muted">No action applies at this stage.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-line text-right text-xs text-fg-subtle">
                <th scope="col" className="px-4 py-2.5 text-left font-medium">Action</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Cost</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Saves</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Net benefit</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Chance of missing</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              <tr className="text-right font-mono tabular-nums text-fg-subtle">
                <td className="px-4 py-3 text-left font-sans">Do nothing</td>
                <td /><td /><td />
                <td className="px-4 py-3">{percent(data.baseline.p_miss)}</td>
              </tr>
              {data.options.map((o) => (
                <tr key={o.key} className="text-right align-top font-mono tabular-nums text-fg">
                  <td className="min-w-64 px-4 py-3 text-left font-sans">
                    {o.label}
                    <span className="mt-1 block max-w-prose text-xs text-fg-subtle">{o.assumption}</span>
                  </td>
                  <td className="px-4 py-3">{usd(o.cost)}</td>
                  <td className="px-4 py-3">{usd(o.saving)}</td>
                  <td className={cn('px-4 py-3', o.net_benefit < 0 && 'text-fg-subtle')}>{usd(o.net_benefit)}</td>
                  <td className="px-4 py-3">{percent(o.p_miss)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </SectionCard>
  );
}

export function ShipmentView({ id }: { id: string }) {
  const { data, error, reload } = useApi<ShipmentDetail>(`/shipments/${encodeURIComponent(id)}`);

  if (error && !data) {
    return (
      <PageContainer>
        <PageHeader title={id} />
        <ErrorState message={error} onRetry={reload} />
      </PageContainer>
    );
  }
  if (!data) {
    return (
      <PageContainer>
        <PageHeader title={id} />
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => <StatSkeleton key={i} />)}
        </div>
        <PanelSkeleton className="mt-6" />
      </PageContainer>
    );
  }

  const { shipment: s, forecast: f, findings, milestones, correlations, precedents } = data;
  const history = f.history.map((p) => ({
    x: Date.parse(p.as_of), y: p.p_miss * 100, label: day(p.as_of),
  }));

  return (
    <PageContainer>
      <PageHeader
        title={<><span className="font-mono">{s.id}</span> {s.equipment}</>}
        description={`${s.supplier_name}, ${s.supplier_country}, for ${s.project_name}. ${mode(s.mode)} from ${s.origin_port} to ${s.destination_port}. ${usdExact(s.value_usd)}, ${s.incoterm}.`}
        actions={
          <>
            <ActionLink icon={MessageSquareText} href={`/assistant?q=${encodeURIComponent(`Why is ${s.id} at risk, and what should we do?`)}`}>Ask about it</ActionLink>
            <ActionLink icon={Download} href={`/api/shipments/${s.id}/brief.docx`} download>Word brief</ActionLink>
          </>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard
          label="Chance of missing the date" value={percent(f.p_miss)}
          hint={`Needed ${day(f.needed_on)}`} attention={f.p_miss >= 0.5}
        />
        <StatCard
          label="Supplier forecast" value={shortDay(f.forecast_on)}
          hint={f.variance_days > 0 ? `${plural(f.variance_days, 'day')} late` : `${plural(-f.variance_days, 'day')} in hand`}
        />
        <StatCard label="80% likely by" value={shortDay(f.p80_on)} hint={`Half of outcomes by ${shortDay(f.p50_on)}`} />
        <StatCard
          label="Expected delay cost" value={usd(f.expected_cost)}
          hint={`${days(f.expected_days_late)} at ${usd(f.delay_cost_per_day)} a day`}
        />
      </div>

      <SectionCard className="mt-6" title="Milestones"><MilestoneTrack milestones={milestones} /></SectionCard>

      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <SectionCard
          className="xl:col-span-2" title="When it could arrive"
          description="10,000 simulated deliveries" actions={<OutlookTag pMiss={f.p_miss} />}
        >
          <DeliveryHistogram forecast={f} />
        </SectionCard>
        <SectionCard title="What drives the delay" description="Expected days late from each cause">
          {f.drivers.length === 0 ? (
            <p className="text-sm text-fg-muted">No single cause adds measurable delay.</p>
          ) : (
            <BarList
              items={f.drivers.slice(0, 6).map((d) => ({ key: d.key, label: d.label, value: d.days }))}
              format={days} color="var(--chart-late)"
            />
          )}
        </SectionCard>
      </div>

      <div className="mt-6"><Options id={s.id} /></div>

      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <div className="flex min-w-0 flex-col gap-6 xl:col-span-2">
          <SectionCard title="Current findings" padded={false}>
            <ul className="divide-y divide-line">
              {findings.map((x) => (
                <li key={x.id} className="px-4 py-3.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <DomainTag domain={x.risk_domain} />
                    <SeverityBadge severity={x.severity} size="sm" />
                    <span className="flex items-center gap-1.5 text-xs text-fg-subtle">
                      Confidence <ConfidenceMeter value={x.confidence} size="sm" />
                    </span>
                    {x.status === 'escalated' && !x.human_decision && (
                      <Link
                        href={`/escalations?finding=${x.id}`}
                        className="ml-auto text-xs font-medium text-signal underline-offset-4 hover:underline"
                      >
                        Needs a decision
                      </Link>
                    )}
                    {x.human_decision && (
                      <span className="ml-auto text-xs text-fg-muted">{DECISIONS[x.human_decision.decision]}</span>
                    )}
                  </div>
                  <p className="mt-2 text-sm text-fg-muted">{x.verdict_text}</p>
                  {x.human_decision?.reviewer_note && (
                    <p className="mt-1.5 text-xs text-fg-subtle">Reviewer: {x.human_decision.reviewer_note}</p>
                  )}
                </li>
              ))}
            </ul>
          </SectionCard>
          {precedents.length > 0 && (
            <SectionCard title="Similar cases" padded={false}>
              <ul className="divide-y divide-line">
                {precedents.map((p) => (
                  <li key={p.finding_id} className="px-4 py-3 text-sm">
                    <p className="flex items-center gap-2">
                      <Link href={`/shipments/${p.shipment_id}`} className="font-mono font-semibold text-fg hover:underline">
                        {p.shipment_id}
                      </Link>
                      <span className="text-xs text-fg-subtle">{day(p.created_at)}</span>
                    </p>
                    <p className="mt-1 text-fg-muted">{p.verdict_text}</p>
                    {p.human_decision && (
                      <p className="mt-1.5 text-xs text-fg-subtle">
                        {DECISIONS[p.human_decision]}{p.human_note && `: ${p.human_note}`}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            </SectionCard>
          )}
          {history.length > 1 && (
            <SectionCard title="Chance of missing the date, by pass">
              <LineChart
                points={history} yMax={100} height={180}
                formatX={(x) => shortDay(new Date(x).toISOString().slice(0, 10))}
                formatY={(y) => `${Math.round(y)}%`}
                xTicks={history.filter((_, i) => i % 2 === 0).map((p) => p.x)}
                head={['Pass', 'Chance']}
                summary={`From ${Math.round(history[0].y)}% to ${Math.round(history[history.length - 1].y)}% over ${history.length} passes.`}
              />
            </SectionCard>
          )}
        </div>

        <div className="flex min-w-0 flex-col gap-6">
          <SectionCard
            title="Learned late-delivery risk"
            description={`${percent(f.model.p_late)} chance of a late handover, from delivery records`}
            actions={<Link href="/model" className="text-xs text-fg-muted hover:text-fg">About the model</Link>}
          >
            <ContributionBars items={f.model.contributions} />
            <p className="mt-4 text-xs text-fg-subtle">
              Bars to the right raise the risk, bars to the left lower it.
              {f.model.out_of_range.length > 0 &&
                ` Treat this with care: ${LIST.format(f.model.out_of_range)} ${f.model.out_of_range.length > 1 ? 'are' : 'is'} outside what the model was trained on.`}
            </p>
          </SectionCard>
          {correlations.length > 0 && <SharedCauses groups={correlations} />}
        </div>
      </div>
    </PageContainer>
  );
}
