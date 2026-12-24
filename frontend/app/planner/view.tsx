'use client';

import { useState } from 'react';
import Link from 'next/link';
import { Check, X } from 'lucide-react';
import {
  ActionButton, EmptyState, ErrorState, PageContainer, PageHeader, PanelSkeleton, SectionCard, StatCard,
} from '@/components/keel';
import { LineChart } from '@/components/charts/line-chart';
import { messageOf, post, useApi, useDebounced } from '@/lib/keel/api';
import { moment, percent, plural, usd, usdExact } from '@/lib/keel/format';
import type { FrontierPoint, Plan, PlanPreview, PortfolioRisk, Status } from '@/lib/keel/types';

const STEP = 10_000;

function PastPlans({ plans, onChange }: { plans: Plan[]; onChange: () => void }) {
  const [failed, setFailed] = useState<string | null>(null);
  const [pending, setPending] = useState<number | null>(null);
  const decide = async (id: number, status: 'approved' | 'rejected') => {
    setPending(id);
    setFailed(null);
    try {
      await post(`/plans/${id}/decision`, { status });
      onChange();
    } catch (reason) {
      setFailed(messageOf(reason));
    } finally {
      setPending(null);
    }
  };
  return (
    <SectionCard
      className="mt-6" title="Saved plans" padded={false}
      description="Approving records the decision. Keel never books or pays for anything."
    >
      {failed && <p role="alert" className="px-4 pt-3 text-xs text-sev-high">{failed}</p>}
      <ul className="divide-y divide-line">
        {plans.map((plan) => (
          <li key={plan.id} className="flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
            <div className="min-w-0 flex-1">
              <p className="text-sm text-fg">
                Plan {plan.id}: {plural(plan.actions.length, 'action')} for {usd(plan.cost)}, saving {usd(plan.expected_saving)}
              </p>
              <p className="mt-0.5 truncate text-xs text-fg-subtle">
                {moment(plan.created_at)}. {plan.actions.map((a) => a.shipment_id).join(', ')}
              </p>
            </div>
            {plan.status === 'proposed' ? (
              <div className="flex gap-2">
                <ActionButton tone="signal" icon={Check} disabled={pending !== null} onClick={() => decide(plan.id, 'approved')}>
                  Approve
                </ActionButton>
                <ActionButton icon={X} disabled={pending !== null} onClick={() => decide(plan.id, 'rejected')}>
                  Reject
                </ActionButton>
              </div>
            ) : (
              <span className={plan.status === 'approved' ? 'text-sm text-sev-nominal' : 'text-sm text-fg-subtle'}>
                {plan.status === 'approved' ? 'Approved' : 'Rejected'}
              </span>
            )}
          </li>
        ))}
      </ul>
    </SectionCard>
  );
}

function Planner({ points, risk }: { points: FrontierPoint[]; risk: PortfolioRisk }) {
  const most = Math.ceil(points[points.length - 1].budget / STEP) * STEP;
  const [budget, setBudget] = useState(Math.round((most * 0.3) / STEP) * STEP);
  const settled = useDebounced(budget, 200);
  const preview = useApi<PlanPreview>(`/plans/preview?budget=${settled}`);
  const saved = useApi<{ plans: Plan[] }>('/plans');
  const readOnly = useApi<Status>('/status').data?.read_only ?? false;
  // Keep the last plan on screen while the next one is computed.
  const [shown, setShown] = useState<PlanPreview | null>(null);
  if (preview.data && preview.data !== shown) setShown(preview.data);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const plan = shown;

  const save = async () => {
    setSaving(true);
    setFailed(null);
    try {
      await post('/plans', { budget: settled });
      saved.reload();
    } catch (reason) {
      setFailed(messageOf(reason));
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <SectionCard>
        <label htmlFor="budget" className="text-sm text-fg-muted">Budget</label>
        <div className="mt-1 flex flex-wrap items-center gap-x-6 gap-y-3">
          <output htmlFor="budget" className="w-40 font-display text-3xl font-semibold text-fg">{usdExact(budget)}</output>
          <input
            id="budget" type="range" min={0} max={most} step={STEP} value={budget}
            onChange={(e) => setBudget(Number(e.target.value))}
            className="h-6 min-w-52 flex-1 cursor-pointer accent-(--chart-on-time)"
          />
        </div>
      </SectionCard>

      {preview.error && <div className="mt-6"><ErrorState message={preview.error} onRetry={preview.reload} /></div>}

      {plan && (
        <>
          <div className="mt-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Spend" value={usd(plan.cost)} hint={`${usd(Math.max(plan.budget - plan.cost, 0))} left over`} />
            <StatCard label="Expected saving" value={usd(plan.expected_saving)} hint={`Of ${usd(risk.expected_cost)} expected delay cost`} />
            <StatCard label="Net benefit" value={usd(plan.net_benefit)} />
            <StatCard
              label="Return" value={plan.cost ? `${(plan.expected_saving / plan.cost).toFixed(1)}x` : 'None'}
              hint="Saved per dollar spent"
            />
          </div>

          <div className="mt-6 grid gap-6 xl:grid-cols-2">
            <SectionCard
              title="Best use of this budget" padded={false}
              actions={plan.actions.length > 0 && (
                <ActionButton tone="signal" onClick={save} disabled={readOnly || saving || budget !== settled}
                  title={readOnly ? 'Saving is turned off in this demo.' : undefined}>
                  {saving ? 'Saving' : 'Save as a plan'}
                </ActionButton>
              )}
            >
              {failed && <p role="alert" className="px-4 pt-3 text-xs text-sev-high">{failed}</p>}
              {plan.actions.length === 0 ? (
                <p className="p-4 text-sm text-fg-muted">No action pays for itself within this budget.</p>
              ) : (
                <ul className="divide-y divide-line">
                  {plan.actions.map((a) => (
                    <li key={a.shipment_id} className="flex items-center gap-4 px-4 py-3">
                      <Link href={`/shipments/${a.shipment_id}`} className="w-16 shrink-0 font-mono text-sm font-semibold text-fg hover:underline">
                        {a.shipment_id}
                      </Link>
                      <div className="min-w-0 flex-1">
                        <p className="text-sm text-fg-muted">{a.label}</p>
                        <p className="mt-0.5 text-xs text-fg-subtle">{percent(a.p_miss)} chance of missing afterwards</p>
                      </div>
                      <p className="shrink-0 text-right font-mono text-sm tabular-nums text-fg">
                        {usd(a.cost)}
                        <span className="block text-xs text-fg-subtle">saves {usd(a.saving)}</span>
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </SectionCard>
            <SectionCard title="What more budget buys" description="Expected saving from the best plan at each budget">
              <LineChart
                points={points.map((p) => ({ x: p.budget, y: p.expected_saving, label: `${usd(p.budget)} budget` }))}
                formatX={usd} formatY={usd} marker={budget} head={['Budget', 'Expected saving']}
                summary={`Savings rise to ${usd(points[points.length - 1].expected_saving)} as the budget grows, with diminishing returns.`}
              />
            </SectionCard>
          </div>
        </>
      )}
      {saved.data && saved.data.plans.length > 0 && <PastPlans plans={saved.data.plans} onChange={saved.reload} />}
    </>
  );
}

export function PlannerView() {
  const { data, error, reload } = useApi<{ points: FrontierPoint[]; risk: PortfolioRisk }>('/plans/frontier');
  return (
    <PageContainer>
      <PageHeader
        title="Planner"
        description="Set a budget. Keel simulates every action on every shipment and picks the combination that saves the most."
      />
      {error && !data ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data ? (
        <PanelSkeleton />
      ) : data.points.length === 0 ? (
        <EmptyState title="No action pays for itself right now" description="The portfolio is in good shape, or its problems cannot be bought off." />
      ) : (
        <Planner points={data.points} risk={data.risk} />
      )}
    </PageContainer>
  );
}
