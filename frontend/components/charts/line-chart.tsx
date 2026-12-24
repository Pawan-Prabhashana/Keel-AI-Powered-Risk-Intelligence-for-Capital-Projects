'use client';

import { useState } from 'react';
import { DataView, Tooltip, useWidth } from './frame';

export interface LinePoint {
  x: number;
  y: number;
  label: string;
}

const PAD = { top: 14, right: 14, bottom: 26, left: 48 };

/** Round tick values covering 0 to `max`. */
function ticks(max: number, count = 4): number[] {
  const raw = max / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((s) => s >= raw) ?? raw;
  return Array.from({ length: Math.ceil(max / step - 1e-9) + 1 }, (_, i) => i * step);
}

/** One series over a numeric x axis, with a crosshair. */
export function LineChart({
  points,
  formatX,
  formatY,
  xTicks,
  yMax,
  marker,
  head,
  summary,
  height = 220,
}: {
  points: LinePoint[];
  formatX: (x: number) => string;
  formatY: (y: number) => string;
  xTicks?: number[];
  yMax?: number;
  /** A highlighted x position, such as the chosen budget. */
  marker?: number;
  head: [string, string];
  summary: string;
  height?: number;
}) {
  const { ref, width } = useWidth();
  const [active, setActive] = useState<number | null>(null);
  const minX = points[0].x;
  const maxX = points[points.length - 1].x;
  const yTicks = ticks(yMax ?? Math.max(...points.map((p) => p.y), 1e-9));
  const top = yTicks[yTicks.length - 1];
  const sx = (x: number) => PAD.left + ((x - minX) / (maxX - minX || 1)) * (width - PAD.left - PAD.right);
  const sy = (y: number) => height - PAD.bottom - (y / top) * (height - PAD.top - PAD.bottom);
  const path = points.map((p, i) => `${i ? 'L' : 'M'}${sx(p.x)},${sy(p.y)}`).join('');
  const base = sy(0);
  const bottomTicks = xTicks ?? ticks(maxX, Math.max(2, Math.floor(width / 130))).filter((t) => t <= maxX);

  const nearest = (clientX: number, box: DOMRect) => {
    const x = clientX - box.left;
    return points.reduce((best, p, i) => (Math.abs(sx(p.x) - x) < Math.abs(sx(points[best].x) - x) ? i : best), 0);
  };
  const last = points.length - 1;

  return (
    <div>
      <div ref={ref} className="relative">
        <svg
          width={width}
          height={height}
          role="img"
          aria-label={summary}
          tabIndex={0}
          onPointerMove={(e) => setActive(nearest(e.clientX, e.currentTarget.getBoundingClientRect()))}
          onPointerLeave={() => setActive(null)}
          onBlur={() => setActive(null)}
          onKeyDown={(e) => {
            if (e.key === 'ArrowRight') setActive((i) => Math.min(last, (i ?? -1) + 1));
            if (e.key === 'ArrowLeft') setActive((i) => Math.max(0, (i ?? last + 1) - 1));
          }}
        >
          {yTicks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={width - PAD.right} y1={sy(t)} y2={sy(t)} stroke="var(--line)" />
              <text x={PAD.left - 8} y={sy(t) + 4} fontSize={11} textAnchor="end" fill="var(--fg-subtle)">
                {formatY(t)}
              </text>
            </g>
          ))}
          {bottomTicks.map((t) => (
            <text
              key={t} x={sx(t)} y={height - 8} fontSize={11} fill="var(--fg-subtle)"
              textAnchor={sx(t) > width - 40 ? 'end' : 'middle'}
            >
              {formatX(t)}
            </text>
          ))}
          <path d={`${path}L${sx(maxX)},${base}L${sx(minX)},${base}z`} fill="var(--chart-on-time)" opacity={0.1} />
          <path d={path} fill="none" stroke="var(--chart-on-time)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          {marker !== undefined && marker >= minX && marker <= maxX && (
            <line
              x1={sx(marker)} x2={sx(marker)} y1={PAD.top} y2={base}
              stroke="var(--fg-muted)" strokeWidth={1.5} strokeDasharray="6 4"
            />
          )}
          {active !== null && (
            <line x1={sx(points[active].x)} x2={sx(points[active].x)} y1={PAD.top} y2={base} stroke="var(--line-strong)" />
          )}
          <circle
            cx={sx(points[active ?? last].x)} cy={sy(points[active ?? last].y)} r={5}
            fill="var(--chart-on-time)" stroke="var(--panel)" strokeWidth={2}
          />
        </svg>
        {active !== null && (
          <Tooltip x={sx(points[active].x)} y={sy(points[active].y)} width={width}>
            <strong className="text-fg">{formatY(points[active].y)}</strong>
            <br />
            {points[active].label}
          </Tooltip>
        )}
      </div>
      <DataView head={head} rows={points.map((p) => [p.label, formatY(p.y)])} />
    </div>
  );
}
