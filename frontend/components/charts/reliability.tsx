'use client';

import { useState } from 'react';
import { DataView, Tooltip, useWidth } from './frame';
import type { ModelCard } from '@/lib/keel/types';

const PAD = { top: 12, right: 12, bottom: 38, left: 46 };
const MAX = 0.5;

/** Predicted against observed late rates. Points on the diagonal are honest. */
export function ReliabilityChart({ bins }: { bins: ModelCard['metrics']['reliability'] }) {
  const { ref, width: available } = useWidth(360);
  const [active, setActive] = useState<number | null>(null);
  const width = Math.min(available, 420);
  const height = width * 0.85;
  const sx = (v: number) => PAD.left + (v / MAX) * (width - PAD.left - PAD.right);
  const sy = (v: number) => height - PAD.bottom - (v / MAX) * (height - PAD.top - PAD.bottom);
  const show = (v: number) => `${Math.round(v * 100)}%`;

  return (
    <div ref={ref}>
      <div className="relative" style={{ width }}>
        <svg width={width} height={height} role="img" aria-label="Predicted late rates track observed late rates.">
          {[0, 0.1, 0.2, 0.3, 0.4, 0.5].map((t) => (
            <g key={t} fontSize={11} fill="var(--fg-subtle)">
              <line x1={sx(0)} x2={sx(MAX)} y1={sy(t)} y2={sy(t)} stroke="var(--line)" />
              <text x={sx(0) - 8} y={sy(t) + 4} textAnchor="end">{show(t)}</text>
              <text x={sx(t)} y={height - PAD.bottom + 16} textAnchor="middle">{show(t)}</text>
            </g>
          ))}
          <text x={(sx(0) + sx(MAX)) / 2} y={height - 4} fontSize={11} textAnchor="middle" fill="var(--fg-muted)">
            Predicted chance of being late
          </text>
          <text
            transform={`translate(11 ${(sy(0) + sy(MAX)) / 2}) rotate(-90)`}
            fontSize={11} textAnchor="middle" fill="var(--fg-muted)"
          >
            Actually late
          </text>
          <line
            x1={sx(0)} y1={sy(0)} x2={sx(MAX)} y2={sy(MAX)}
            stroke="var(--fg-muted)" strokeWidth={1.5} strokeDasharray="6 4"
          />
          {bins.map((bin, i) => (
            <g key={i} onPointerEnter={() => setActive(i)} onPointerLeave={() => setActive(null)}>
              <circle cx={sx(bin.predicted)} cy={sy(bin.observed)} r={14} fill="transparent" />
              <circle
                cx={sx(bin.predicted)} cy={sy(bin.observed)} r={5}
                fill="var(--chart-on-time)" stroke="var(--panel)" strokeWidth={2}
              />
            </g>
          ))}
        </svg>
        {active !== null && (
          <Tooltip x={sx(bins[active].predicted)} y={sy(bins[active].observed)} width={width}>
            Predicted <strong className="text-fg">{show(bins[active].predicted)}</strong>, observed{' '}
            <strong className="text-fg">{show(bins[active].observed)}</strong>
            <br />
            {bins[active].count} shipments
          </Tooltip>
        )}
      </div>
      <DataView
        head={['Predicted', 'Observed', 'Shipments']}
        rows={bins.map((b) => [show(b.predicted), show(b.observed), b.count])}
      />
    </div>
  );
}
