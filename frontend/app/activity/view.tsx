'use client';

import { useEffect, useState } from 'react';
import { Play } from 'lucide-react';
import {
  ActionButton, type Column, DataTable, ErrorState, PageContainer, PageHeader, TableSkeleton,
} from '@/components/keel';
import { STATUS_CHANGED } from '@/components/keel/keel-shell';
import { messageOf, post, useApi } from '@/lib/keel/api';
import { moment } from '@/lib/keel/format';
import type { RunRow, Status } from '@/lib/keel/types';

const STATUS = {
  complete: <span className="text-sev-nominal">Complete</span>,
  running: <span className="text-signal">Running</span>,
  failed: <span className="text-sev-critical">Failed</span>,
};

const COLUMNS: Column<RunRow>[] = [
  { key: 'id', header: 'Pass', numeric: true, width: '64px', sortValue: (r) => r.id, cell: (r) => r.id },
  { key: 'started', header: 'Started', sortValue: (r) => r.started_at, cell: (r) => moment(r.started_at) },
  { key: 'status', header: 'Status', sortValue: (r) => r.status, cell: (r) => STATUS[r.status] },
  { key: 'checked', header: 'Shipments', numeric: true, sortValue: (r) => r.shipments_checked, cell: (r) => r.shipments_checked },
  { key: 'findings', header: 'Findings', numeric: true, sortValue: (r) => r.findings, cell: (r) => r.findings },
  { key: 'escalated', header: 'Escalated', numeric: true, sortValue: (r) => r.items_promoted, cell: (r) => r.items_promoted },
  { key: 'groups', header: 'Shared causes', numeric: true, sortValue: (r) => r.correlation_groups, cell: (r) => r.correlation_groups },
  { key: 'notes', header: 'Notes', className: 'whitespace-normal min-w-64', cell: (r) => r.notes },
];

export function ActivityView() {
  const { data: status } = useApi<Status>('/status');
  const { data, error, reload } = useApi<{ runs: RunRow[] }>('/runs');
  const [failed, setFailed] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const running = data?.runs.some((r) => r.status === 'running') ?? false;

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(reload, 1500);
    return () => {
      clearInterval(timer);
      window.dispatchEvent(new Event(STATUS_CHANGED));
    };
  }, [running, reload]);

  const start = async () => {
    setStarting(true);
    setFailed(null);
    try {
      await post('/runs');
      window.dispatchEvent(new Event(STATUS_CHANGED));
      reload();
    } catch (reason) {
      setFailed(messageOf(reason));
    } finally {
      setStarting(false);
    }
  };

  return (
    <PageContainer>
      <PageHeader
        title="Activity"
        description={
          status?.web_agents
            ? 'A pass forecasts every shipment and sends agents to search the web for risks to the costliest ones.'
            : 'A pass forecasts every shipment. Add an Anthropic key and it also searches the web for new risks.'
        }
        actions={
          <ActionButton tone="signal" icon={Play} onClick={start} disabled={starting || running || status?.read_only}>
            {running ? 'Pass running' : 'Run a pass'}
          </ActionButton>
        }
      />
      {failed && <p role="alert" className="mb-4 text-sm text-sev-high">{failed}</p>}
      {error && !data ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data ? (
        <TableSkeleton rows={8} cols={7} />
      ) : (
        <DataTable columns={COLUMNS} rows={data.runs} getRowKey={(r) => String(r.id)} initialSort={{ key: 'id', dir: 'desc' }} />
      )}
    </PageContainer>
  );
}
