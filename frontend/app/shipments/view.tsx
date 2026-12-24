'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import {
  type Column, DataTable, EmptyState, ErrorState, OutlookTag, PageContainer, PageHeader,
  TableSkeleton, VarianceValue,
} from '@/components/keel';
import { useApi } from '@/lib/keel/api';
import { day, mode, percent, usd } from '@/lib/keel/format';
import type { ShipmentRow } from '@/lib/keel/types';

const COLUMNS: Column<ShipmentRow>[] = [
  {
    key: 'id', header: 'Shipment', sortValue: (r) => r.id,
    cell: (r) => (
      <div className="max-w-72">
        <p className="font-mono font-semibold text-fg">{r.id}</p>
        <p className="truncate text-xs text-fg-muted">{r.equipment}</p>
      </div>
    ),
  },
  {
    key: 'supplier', header: 'Supplier', sortValue: (r) => r.supplier_name,
    cell: (r) => (
      <div>
        <p>{r.supplier_name}</p>
        <p className="text-xs text-fg-subtle">{r.supplier_country}</p>
      </div>
    ),
  },
  {
    key: 'route', header: 'Route', sortValue: (r) => r.origin_port,
    cell: (r) => (
      <div>
        <p>{r.origin_port} to {r.destination_port}</p>
        <p className="text-xs text-fg-subtle">{mode(r.mode)}</p>
      </div>
    ),
  },
  { key: 'needed', header: 'Needed', numeric: true, sortValue: (r) => r.needed_on, cell: (r) => day(r.needed_on) },
  {
    key: 'variance', header: 'Supplier forecast', numeric: true, sortValue: (r) => r.forecast.variance_days,
    cell: (r) => <VarianceValue days={r.forecast.variance_days} />,
  },
  {
    key: 'risk', header: 'Chance of missing', numeric: true, sortValue: (r) => r.forecast.p_miss,
    cell: (r) => (
      <span className="inline-flex items-center gap-3">
        <OutlookTag pMiss={r.forecast.p_miss} />
        <span className="w-10">{percent(r.forecast.p_miss)}</span>
      </span>
    ),
  },
  {
    key: 'cost', header: 'Expected cost', numeric: true, sortValue: (r) => r.forecast.expected_cost,
    cell: (r) => usd(r.forecast.expected_cost),
  },
];

export function ShipmentsView() {
  const router = useRouter();
  const [query, setQuery] = useState('');
  const { data, error, reload } = useApi<{ shipments: ShipmentRow[] }>('/shipments');
  const needle = query.trim().toLowerCase();
  const rows = (data?.shipments ?? []).filter((s) =>
    [s.id, s.equipment, s.supplier_name, s.project_name, s.origin_port, s.destination_port]
      .join(' ').toLowerCase().includes(needle)
  );

  return (
    <PageContainer>
      <PageHeader
        title="Shipments"
        description="Supplier forecast is days against the date the site needs the equipment."
        actions={
          <input
            type="search" value={query} onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter" aria-label="Filter shipments"
            className="w-48 rounded-md border border-line-strong bg-panel px-3 py-1.5 text-sm text-fg placeholder:text-fg-subtle"
          />
        }
      />
      {error && !data ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data ? (
        <TableSkeleton rows={8} cols={6} />
      ) : rows.length === 0 ? (
        <EmptyState title={needle ? `Nothing matches "${query}"` : 'There are no active shipments'} />
      ) : (
        <DataTable
          columns={COLUMNS} rows={rows} getRowKey={(r) => r.id}
          onRowClick={(r) => router.push(`/shipments/${r.id}`)}
          initialSort={{ key: 'cost', dir: 'desc' }}
        />
      )}
    </PageContainer>
  );
}
