'use client';

import { useState } from 'react';
import { DataView, Legend, Tooltip, useWidth } from './frame';
import { day, percent, plural, shortDay } from '@/lib/keel/format';
import type { ForecastDetail } from '@/lib/keel/types';

const HEIGHT = 190;
const TOP = 22;
const BOTTOM = 22;

/** Simulated delivery dates, split at the date the site needs the equipment. */
export function DeliveryHistogram({ forecast }: { forecast: ForecastDetail }) {
  const { ref, width } = useWidth();
  const [active, setActive] = useState<number | null>(null);
  const bars = forecast.histogram;
  const slot = width / bars.length;
  const peak = Math.max(...bars.map((b) => b.share));
  const plot = HEIGHT - TOP - BOTTOM;
  const step = bars[0].days;
  const at = (offset: number) => ((offset - bars[0].offset) / step) * slot;
  const need = at(0);
  const showNeed = need >= 0 && need <= width;
  const range = (i: number) => {
    const bar = bars[i];
    // The outermost bars also hold everything beyond them.
    if (i === bars.length - 1) return `${day(bar.from)} or later`;
    if (bar.days === 1) return day(bar.from);
    const end = new Date(`${bar.from}T00:00:00Z`);
    end.setUTCDate(end.getUTCDate() + bar.days - 1);
    return `${shortDay(bar.from)} to ${day(end.toISOString().slice(0, 10))}`;
  };
  const every = Math.ceil(bars.length / Math.max(3, Math.floor(width / 110)));

  return (
    <div>
      <Legend
        items={[
          { label: 'Arrives in time', color: 'var(--chart-on-time)' },
          { label: 'Arrives late', color: 'var(--chart-late)' },
        ]}
      />
      <div ref={ref} className="relative mt-2" onPointerLeave={() => setActive(null)}>
        <svg
          width={width}
          height={HEIGHT}
          role="img"
          aria-label={`${percent(forecast.p_miss)} of simulated deliveries arrive after ${day(forecast.needed_on)}.`}
        >
          <line x1={0} x2={width} y1={HEIGHT - BOTTOM} y2={HEIGHT - BOTTOM} stroke="var(--line-strong)" />
          {bars.map((bar, i) => {
            const height = Math.max(bar.share > 0 ? 1.5 : 0, (bar.share / peak) * plot);
            const barWidth = Math.min(24, slot - 2);
            const x = i * slot + (slot - barWidth) / 2;
            const y = HEIGHT - BOTTOM - height;
            const r = Math.min(4, height, barWidth / 2);
            return (
              <g key={bar.from} onPointerEnter={() => setActive(i)}>
                <rect x={i * slot} y={0} width={slot} height={HEIGHT} fill="transparent" />
                <path
                  d={`M${x},${HEIGHT - BOTTOM}V${y + r}q0,${-r} ${r},${-r}h${barWidth - 2 * r}q${r},0 ${r},${r}V${HEIGHT - BOTTOM}z`}
                  fill={bar.late ? 'var(--chart-late)' : 'var(--chart-on-time)'}
                  opacity={active === null || active === i ? 1 : 0.55}
                />
                {i % every === 0 && i * slot < width - 44 && (
                  <text x={i * slot} y={HEIGHT - 6} fontSize={11} fill="var(--fg-subtle)">
                    {shortDay(bar.from)}
                  </text>
                )}
              </g>
            );
          })}
          {showNeed && (
            <g pointerEvents="none">
              <line
                x1={need} x2={need} y1={TOP - 6} y2={HEIGHT - BOTTOM}
                stroke="var(--fg-muted)" strokeWidth={1.5} strokeDasharray="6 4"
              />
              <text
                x={need} y={11} fontSize={11} fill="var(--fg-muted)"
                textAnchor={need > width * 0.8 ? 'end' : need < width * 0.2 ? 'start' : 'middle'}
              >
                Needed {shortDay(forecast.needed_on)}
              </text>
            </g>
          )}
        </svg>
        {active !== null && (
          <Tooltip x={(active + 0.5) * slot} y={HEIGHT - BOTTOM - (bars[active].share / peak) * plot} width={width}>
            <strong className="text-fg">{(bars[active].share * 100).toFixed(1)}%</strong> of outcomes
            <br />
            {range(active)}
          </Tooltip>
        )}
      </div>
      <DataView
        head={['Delivered', 'Share', 'Outcome']}
        rows={bars.map((bar, i) => [
          range(i),
          `${(bar.share * 100).toFixed(1)}%`,
          bar.late ? `Late, ${plural(Math.max(bar.offset, 1), 'day')} or more` : 'In time',
        ])}
      />
    </div>
  );
}
