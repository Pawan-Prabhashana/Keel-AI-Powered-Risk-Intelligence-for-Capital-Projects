import { cn } from '@/lib/utils';

/**
 * Skeleton: a single shimmering placeholder bar. Uses the well surface so it
 * sits quietly inside a panel while data loads.
 */
export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('animate-pulse rounded bg-well', className)} />;
}

/**
 * A table-shaped loading state.
 */
export function TableSkeleton({ rows = 5, cols = 5 }: { rows?: number; cols?: number }) {
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-panel">
      <div className="flex gap-4 border-b border-line px-4 py-2.5">
        {Array.from({ length: cols }).map((_, i) => (
          <Skeleton key={i} className="h-3 flex-1" />
        ))}
      </div>
      <div className="divide-y divide-line">
        {Array.from({ length: rows }).map((_, r) => (
          <div key={r} className="flex items-center gap-4 px-4 py-3">
            {Array.from({ length: cols }).map((_, c) => (
              <Skeleton
                key={c}
                className={cn('h-3.5 flex-1', c === 0 && 'max-w-[90px]')}
              />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * A card-shaped loading state for stat rows.
 */
export function StatSkeleton() {
  return (
    <div className="rounded-lg border border-line bg-panel p-4">
      <Skeleton className="h-2.5 w-20" />
      <Skeleton className="mt-4 h-8 w-16" />
      <Skeleton className="mt-3 h-2.5 w-28" />
    </div>
  );
}

/** A tall panel while its contents load. */
export function PanelSkeleton({ className }: { className?: string }) {
  return (
    <div className={cn('rounded-lg border border-line bg-panel p-4', className)}>
      <Skeleton className="h-3 w-32" />
      <Skeleton className="mt-4 h-48 w-full" />
    </div>
  );
}
