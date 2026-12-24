import type { Contribution } from '@/lib/keel/types';

/** Horizontal bars with the value at the tip. */
export function BarList({
  items,
  format,
  color = 'var(--chart-on-time)',
}: {
  items: { key: string; label: string; value: number }[];
  format: (value: number) => string;
  color?: string;
}) {
  const peak = Math.max(...items.map((i) => i.value), 1e-9);
  return (
    <ul className="flex flex-col gap-3">
      {items.map((item) => (
        <li key={item.key}>
          <p className="text-sm text-fg-muted">{item.label}</p>
          <div className="mt-1 flex items-center gap-2">
            <div
              className="h-2 min-w-0.5 rounded-r-[4px]"
              style={{ width: `calc((100% - 5.5rem) * ${item.value / peak})`, backgroundColor: color }}
            />
            <span className="whitespace-nowrap font-mono text-xs tabular-nums text-fg">
              {format(item.value)}
            </span>
          </div>
        </li>
      ))}
    </ul>
  );
}

const describe = ({ feature, value }: Contribution): string | null => {
  if (value === null) return 'unknown';
  if (typeof value === 'string') return value.replace('_', ' ');
  if (feature.endsWith('late_rate')) return `${Math.round(value * 100)}%`;
  if (feature.endsWith('mean_delay')) return `${value.toFixed(1)} days`;
  if (feature === 'lead_time_days') return `${Math.round(value)} days`;
  if (feature.endsWith('volume')) return `${Math.round(Math.expm1(value))}`;
  // Stored as rounded logs, so only the leading digits are meaningful.
  const amount = Number(Math.expm1(value).toPrecision(3)).toLocaleString('en-US');
  if (feature === 'log_value') return `$${amount}`;
  if (feature === 'log_weight') return `${amount} kg`;
  if (feature === 'via_hub') return value ? 'yes' : 'no';
  return String(value);
};

/** What pushed the learned risk up (right) or down (left), from TreeSHAP. */
export function ContributionBars({ items }: { items: Contribution[] }) {
  const peak = Math.max(...items.map((i) => Math.abs(i.contribution)), 1e-9);
  return (
    <ul className="flex flex-col gap-2.5">
      {items.map((item) => {
        const up = item.contribution > 0;
        const width = `${(Math.abs(item.contribution) / peak) * 50}%`;
        return (
          <li key={item.feature}>
            <div className="flex items-baseline justify-between gap-3 text-xs">
              <span className="text-fg-muted">{item.label}</span>
              <span className="shrink-0 font-mono tabular-nums text-fg">{describe(item)}</span>
            </div>
            <div className="relative mt-1 h-2">
              <span className="absolute inset-y-[-2px] left-1/2 w-px bg-line-strong" />
              <span
                className={up ? 'absolute left-1/2 h-2 rounded-r-[4px]' : 'absolute right-1/2 h-2 rounded-l-[4px]'}
                style={{ width, backgroundColor: up ? 'var(--chart-late)' : 'var(--chart-on-time)' }}
              />
              <span className="sr-only">{up ? 'raises' : 'lowers'} the risk</span>
            </div>
          </li>
        );
      })}
    </ul>
  );
}
