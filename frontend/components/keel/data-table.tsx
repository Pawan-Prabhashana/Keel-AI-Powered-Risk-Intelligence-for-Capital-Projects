'use client';

import { useMemo, useState } from 'react';
import { ChevronDown, ChevronUp, ChevronsUpDown } from 'lucide-react';
import { cn } from '@/lib/utils';

export interface Column<T> {
  /** Stable key; also the sort key when the value is primitive. */
  key: string;
  header: string;
  /** Render the cell. */
  cell: (row: T) => React.ReactNode;
  /** Sort accessor. Omit to make the column unsortable. */
  sortValue?: (row: T) => number | string;
  /** Numeric columns render mono + right-aligned by convention. */
  numeric?: boolean;
  align?: 'left' | 'right' | 'center';
  width?: string;
  className?: string;
}

type SortState = { key: string; dir: 'asc' | 'desc' } | null;

/**
 * DataTable: the console's dense list. Numeric columns are mono and
 * right-aligned so figures line up; headers with a sort accessor are
 * clickable. Presentational and generic, hand it rows and columns.
 */
export function DataTable<T>({
  columns,
  rows,
  getRowKey,
  onRowClick,
  activeRowKey,
  initialSort,
  className,
}: {
  columns: Column<T>[];
  rows: T[];
  getRowKey: (row: T) => string;
  onRowClick?: (row: T) => void;
  activeRowKey?: string;
  initialSort?: SortState;
  className?: string;
}) {
  const [sort, setSort] = useState<SortState>(initialSort ?? null);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = columns.find((c) => c.key === sort.key);
    if (!col?.sortValue) return rows;
    const dir = sort.dir === 'asc' ? 1 : -1;
    return [...rows].sort((a, b) => {
      const av = col.sortValue!(a);
      const bv = col.sortValue!(b);
      if (av < bv) return -1 * dir;
      if (av > bv) return 1 * dir;
      return 0;
    });
  }, [rows, columns, sort]);

  const toggleSort = (key: string) =>
    setSort((prev) =>
      prev?.key === key
        ? prev.dir === 'asc'
          ? { key, dir: 'desc' }
          : null
        : { key, dir: 'desc' }
    );

  const alignClass = (c: Column<T>) =>
    (c.align ?? (c.numeric ? 'right' : 'left')) === 'right'
      ? 'text-right'
      : (c.align ?? 'left') === 'center'
        ? 'text-center'
        : 'text-left';

  return (
    <div className={cn('overflow-x-auto rounded-lg border border-line bg-panel', className)}>
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr className="border-b border-line">
            {columns.map((c) => {
              const sortable = !!c.sortValue;
              const active = sort?.key === c.key;
              return (
                <th
                  key={c.key}
                  scope="col"
                  style={{ width: c.width }}
                  className={cn(
                    'select-none whitespace-nowrap px-3 py-2.5 align-middle text-xs font-medium text-fg-subtle',
                    alignClass(c)
                  )}
                >
                  {sortable ? (
                    <button
                      type="button"
                      onClick={() => toggleSort(c.key)}
                      className={cn(
                        'inline-flex items-center gap-1 rounded outline-none transition-colors hover:text-fg-muted focus-visible:ring-2 focus-visible:ring-signal',
                        active && 'text-fg-muted',
                        (c.align ?? (c.numeric ? 'right' : 'left')) === 'right' &&
                          'flex-row-reverse'
                      )}
                    >
                      {c.header}
                      {active ? (
                        sort!.dir === 'asc' ? (
                          <ChevronUp className="size-3" />
                        ) : (
                          <ChevronDown className="size-3" />
                        )
                      ) : (
                        <ChevronsUpDown className="size-3 opacity-40" />
                      )}
                    </button>
                  ) : (
                    c.header
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {sorted.map((row) => {
            const key = getRowKey(row);
            const isActive = key === activeRowKey;
            return (
              <tr
                key={key}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                tabIndex={onRowClick ? 0 : undefined}
                onKeyDown={
                  onRowClick
                    ? (e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          onRowClick(row);
                        }
                      }
                    : undefined
                }
                className={cn(
                  'transition-colors',
                  onRowClick && 'cursor-pointer outline-none focus-visible:bg-raised',
                  isActive ? 'bg-well' : onRowClick && 'hover:bg-raised/60'
                )}
              >
                {columns.map((c) => (
                  <td
                    key={c.key}
                    style={{ width: c.width }}
                    className={cn(
                      'whitespace-nowrap px-3 py-2.5 align-middle text-fg-muted',
                      c.numeric && 'font-mono tabular-nums text-fg',
                      alignClass(c),
                      c.className
                    )}
                  >
                    {c.cell(row)}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
