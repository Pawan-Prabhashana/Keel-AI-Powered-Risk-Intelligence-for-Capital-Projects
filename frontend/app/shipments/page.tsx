'use client';

import {
  PageContainer,
  PageHeader,
  DataTable,
  type Column,
  SeverityBar,
  ShipmentStatus,
  VarianceValue,
} from '@/components/keel';
import { SHIPMENTS, type Shipment } from '@/lib/keel/placeholder';

const STATUS_ORDER: Record<Shipment['status'], number> = {
  breached: 3,
  at_risk: 2,
  watch: 1,
  on_track: 0,
};

export default function ShipmentsPage() {
  const columns: Column<Shipment>[] = [
    {
      key: 'id',
      header: 'Code',
      width: '84px',
      sortValue: (r) => r.id,
      cell: (r) => <span className="font-mono font-semibold text-fg">{r.id}</span>,
    },
    {
      key: 'equipment',
      header: 'Equipment',
      sortValue: (r) => r.equipmentName,
      cell: (r) => (
        <div className="min-w-0">
          <p className="truncate text-fg">{r.equipmentName}</p>
          <p className="font-mono text-[0.6875rem] text-fg-subtle">{r.supplier}</p>
        </div>
      ),
    },
    {
      key: 'route',
      header: 'Route',
      sortValue: (r) => r.originPort,
      cell: (r) => (
        <span className="font-mono text-xs text-fg-muted">
          {r.originPort} → {r.destinationPort}
        </span>
      ),
    },
    {
      key: 'p6',
      header: 'P6 Due',
      numeric: true,
      width: '110px',
      sortValue: (r) => r.p6DueDate,
      cell: (r) => <span className="text-fg-muted">{r.p6DueDate}</span>,
    },
    {
      key: 'forecast',
      header: 'Forecast',
      numeric: true,
      width: '110px',
      sortValue: (r) => r.forecastDate,
      cell: (r) => <span className="text-fg-muted">{r.forecastDate}</span>,
    },
    {
      key: 'variance',
      header: 'Variance',
      numeric: true,
      width: '90px',
      sortValue: (r) => r.varianceDays,
      cell: (r) => <VarianceValue days={r.varianceDays} />,
    },
    {
      key: 'peak',
      header: 'Peak severity',
      width: '150px',
      align: 'left',
      sortValue: (r) => r.peakSeverity,
      cell: (r) => <SeverityBar severity={r.peakSeverity} />,
    },
    {
      key: 'open',
      header: 'Open',
      numeric: true,
      width: '64px',
      sortValue: (r) => r.openEscalations,
      cell: (r) => (
        <span className={r.openEscalations > 0 ? 'text-signal' : 'text-fg-subtle'}>
          {r.openEscalations}
        </span>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      width: '110px',
      sortValue: (r) => STATUS_ORDER[r.status],
      cell: (r) => <ShipmentStatus status={r.status} />,
    },
  ];

  return (
    <PageContainer>
      <PageHeader
        eyebrow="Portfolio"
        title="Shipments"
        description="Every equipment shipment Keel is watching, with its schedule variance, peak risk this cycle, and open escalations."
      />
      <DataTable
        columns={columns}
        rows={SHIPMENTS}
        getRowKey={(r) => r.id}
        initialSort={{ key: 'peak', dir: 'desc' }}
      />
      <p className="mt-3 text-xs text-fg-subtle">{SHIPMENTS.length} shipments in portfolio</p>
    </PageContainer>
  );
}
