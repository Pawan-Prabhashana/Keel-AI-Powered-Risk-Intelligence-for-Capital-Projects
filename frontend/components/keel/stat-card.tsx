import { cn } from '@/lib/utils';

/** A headline number. `attention` marks the one that needs a person. */
export function StatCard({
  label,
  value,
  hint,
  attention = false,
}: {
  label: string;
  value: React.ReactNode;
  hint?: string;
  attention?: boolean;
}) {
  return (
    <div
      className={cn(
        'relative overflow-hidden rounded-lg border bg-panel p-4',
        attention ? 'border-signal/30' : 'border-line'
      )}
    >
      {attention && <div className="absolute inset-x-0 top-0 h-px bg-signal/50" />}
      <p className="label-micro">{label}</p>
      <p
        className={cn(
          'mt-3 font-display text-3xl font-semibold tracking-tight',
          attention ? 'text-signal' : 'text-fg'
        )}
      >
        {value}
      </p>
      {hint && <p className="mt-1.5 text-xs text-fg-subtle">{hint}</p>}
    </div>
  );
}
