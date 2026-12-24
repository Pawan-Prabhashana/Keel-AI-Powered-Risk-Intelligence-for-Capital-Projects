'use client';

import { useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
import { geoGraticule10, geoNaturalEarth1, geoPath } from 'd3-geo';
import { feature } from 'topojson-client';
import type { GeometryCollection, Topology } from 'topojson-specification';
import world from 'world-atlas/land-110m.json';
import { outlook, percent } from '@/lib/keel/format';
import { severityMeta } from '@/lib/keel/tokens';
import type { ShipmentRow } from '@/lib/keel/types';

const WIDTH = 960;
const HEIGHT = 430;

const land = feature(
  world as unknown as Topology,
  (world as unknown as Topology).objects.land as GeometryCollection
);

/** Every active shipment, origin to destination, coloured by its outlook. */
export function RouteMap({ shipments }: { shipments: ShipmentRow[] }) {
  const router = useRouter();
  const [active, setActive] = useState<string | null>(null);

  const { base, grid, routes } = useMemo(() => {
    const projection = geoNaturalEarth1()
      .rotate([-55, 0])
      .fitExtent([[-40, -10], [WIDTH + 40, HEIGHT + 70]], { type: 'Sphere' });
    const path = geoPath(projection);
    return {
      base: path(land) ?? '',
      grid: path(geoGraticule10()) ?? '',
      routes: [...shipments]
        // Draw the riskiest last so they sit on top.
        .sort((a, b) => a.forecast.p_miss - b.forecast.p_miss)
        .map((s) => {
          const from: [number, number] = [s.origin_longitude, s.origin_latitude];
          const to: [number, number] = [s.destination_longitude, s.destination_latitude];
          return {
            shipment: s,
            line: path({ type: 'LineString', coordinates: [from, to] }) ?? '',
            from: projection(from)!,
            to: projection(to)!,
          };
        }),
    };
  }, [shipments]);

  const shown = shipments.find((s) => s.id === active);

  return (
    <div>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="w-full" role="group" aria-label="Shipment routes">
        <path d={grid} fill="none" stroke="var(--line)" strokeWidth={0.5} opacity={0.5} />
        <path d={base} fill="var(--well)" stroke="var(--line-strong)" strokeWidth={0.5} />
        {routes.map(({ shipment, line, from, to }) => {
          const color = severityMeta(outlook(shipment.forecast.p_miss).severity).cssVar;
          const dim = active !== null && active !== shipment.id;
          return (
            <a
              key={shipment.id}
              href={`/shipments/${shipment.id}`}
              aria-label={`${shipment.id}, ${shipment.origin_port} to ${shipment.destination_port}, ${percent(shipment.forecast.p_miss)} chance of missing its date`}
              className="cursor-pointer outline-none"
              style={{ opacity: dim ? 0.2 : 1 }}
              onPointerEnter={() => setActive(shipment.id)}
              onPointerLeave={() => setActive(null)}
              onFocus={() => setActive(shipment.id)}
              onBlur={() => setActive(null)}
              onClick={(e) => {
                e.preventDefault();
                router.push(`/shipments/${shipment.id}`);
              }}
            >
              <path d={line} fill="none" stroke="transparent" strokeWidth={14} />
              <path
                d={line} fill="none" stroke={color} strokeLinecap="round"
                strokeWidth={active === shipment.id ? 2.5 : 1.5}
              />
              <circle cx={from[0]} cy={from[1]} r={3} fill="var(--panel)" stroke={color} strokeWidth={1.5} />
              <circle cx={to[0]} cy={to[1]} r={4} fill={color} stroke="var(--panel)" strokeWidth={1.5} />
            </a>
          );
        })}
      </svg>
      <p className="min-h-9 border-t border-line px-4 py-2.5 text-xs text-fg-subtle">
        {shown ? (
          <>
            <span className="font-mono font-semibold text-fg">{shown.id}</span>{' '}
            <span className="text-fg-muted">
              {shown.equipment}, {shown.origin_port} to {shown.destination_port}.{' '}
              {percent(shown.forecast.p_miss)} chance of missing its date.
            </span>
          </>
        ) : (
          'Lines join origin and destination ports. They are not the sailed route.'
        )}
      </p>
    </div>
  );
}
