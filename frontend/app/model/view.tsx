'use client';

import {
  ErrorState, PageContainer, PageHeader, PanelSkeleton, SectionCard, StatCard,
} from '@/components/keel';
import { BarList } from '@/components/charts/bars';
import { ReliabilityChart } from '@/components/charts/reliability';
import { useApi } from '@/lib/keel/api';
import { percent } from '@/lib/keel/format';
import type { ModelCard, Scores } from '@/lib/keel/types';
import { cn } from '@/lib/utils';

export function ModelView() {
  const { data, error, reload } = useApi<ModelCard>('/model');
  if (!data) {
    return (
      <PageContainer>
        <PageHeader title="Model" />
        {error ? <ErrorState message={error} onRetry={reload} /> : <PanelSkeleton />}
      </PageContainer>
    );
  }
  const { metrics: m, simulation } = data;
  const rows: [string, Scores][] = [
    ['Keel', m.model],
    ["The lane's own late rate", m.baselines.lane_record],
    ['Network late rate', m.baselines.network_rate],
    ['Always the average', m.baselines.constant],
  ];
  const gain = m.gain_over_lane_record.roc_auc;

  return (
    <PageContainer>
      <PageHeader
        title="Model"
        description={`How well Keel predicts late deliveries, measured on ${m.test_shipments.toLocaleString('en-US')} real shipments it had not seen (${m.test_period}).`}
      />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Ranking (ROC AUC)" value={m.model.roc_auc.toFixed(2)} hint="0.5 is guessing, 1 is perfect" />
        <StatCard
          label="Late shipments caught" value={percent(m.top_fifth.share_of_late_caught)}
          hint="By checking the riskiest fifth"
        />
        <StatCard
          label="Delay bound holds" value={percent(m.delay_bound.conformal_coverage)}
          hint={`Of the time, against a target of ${percent(m.delay_bound.target_coverage)}`}
        />
        <StatCard
          label="Trained on" value={m.training.shipments.toLocaleString('en-US')}
          hint={`Deliveries to ${m.training.countries} countries`}
        />
      </div>

      <div className="mt-6 grid items-start gap-6 xl:grid-cols-2">
        <SectionCard title="Against simpler methods" description="Higher is better for AUC, lower for Brier score" padded={false}>
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-line text-xs text-fg-subtle">
                <th scope="col" className="px-4 py-2.5 text-left font-medium">Method</th>
                <th scope="col" className="px-4 py-2.5 text-right font-medium">ROC AUC</th>
                <th scope="col" className="px-4 py-2.5 text-right font-medium">Brier</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map(([label, scores], i) => (
                <tr key={label} className={cn(i === 0 ? 'text-fg' : 'text-fg-muted')}>
                  <td className="px-4 py-2.5">{label}</td>
                  <td className="px-4 py-2.5 text-right font-mono tabular-nums">
                    {/* One number for everything cannot rank anything. */}
                    {scores === m.baselines.constant ? 'none' : scores.roc_auc.toFixed(3)}
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono tabular-nums">{scores.brier.toFixed(3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="border-t border-line px-4 py-3 text-xs text-fg-subtle">
            The gain over the lane&apos;s own record is {gain.mean.toFixed(3)} AUC, with a 95% interval of{' '}
            {gain.low.toFixed(3)} to {gain.high.toFixed(3)}. It is real but modest: past behaviour on a lane is already a strong guide.
          </p>
        </SectionCard>

        <SectionCard title="Are its probabilities honest?" description="Points on the dashed line mean predicted and actual rates match">
          <ReliabilityChart bins={m.reliability} />
        </SectionCard>

        <SectionCard title="What it relies on" description="Share of the model's total gain">
          <BarList
            items={m.feature_importance.slice(0, 8).map((f) => ({ key: f.feature, label: f.label, value: f.share }))}
            format={percent}
          />
        </SectionCard>

        <SectionCard title="Limits">
          <ul className="flex list-disc flex-col gap-3 pl-4 text-sm text-fg-muted">
            <li>
              It learned from {m.training.dataset}, {m.training.period}. Those were health supplies, not transformers. Keel
              uses only features that carry over, such as supplier, lane and lead time records, and says when an input is
              unlike the training data.
            </li>
            <li>
              It predicts late handover only. Factory overruns, port events and shared causes come from the simulation, whose
              spreads are judgement: {Object.entries(simulation.activity_sigma).map(([k, v]) => `${k} ${percent(v)}`).join(', ')}.
            </li>
            <li>The costs and effects of mitigation actions are planning assumptions, not quotes.</li>
            <li>It overstates the risk of the safest shipments slightly, as the chart shows.</li>
          </ul>
        </SectionCard>
      </div>
    </PageContainer>
  );
}
