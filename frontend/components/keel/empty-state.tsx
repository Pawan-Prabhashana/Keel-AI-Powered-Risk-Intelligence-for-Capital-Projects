import { TriangleAlert } from 'lucide-react';
import { ActionButton } from '@/components/keel/bits';
import { cn } from '@/lib/utils';

/**
 * EmptyState: the honest "nothing here" panel. Calm, never alarming; an empty
 * escalation queue is good news, so it reads nominal, not error.
 */
export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  className,
}: {
  icon?: React.ComponentType<{ className?: string }>;
  title: string;
  description?: string;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center rounded-lg border border-dashed border-line px-6 py-14 text-center',
        className
      )}
    >
      {Icon && (
        <div className="mb-3 flex size-10 items-center justify-center rounded-full bg-well text-fg-subtle">
          <Icon className="size-5" />
        </div>
      )}
      <p className="text-sm font-medium text-fg">{title}</p>
      {description && <p className="mt-1 max-w-sm text-xs text-fg-subtle">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** A failed load, with a way to try again. */
export function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <EmptyState
      icon={TriangleAlert}
      title="This could not be loaded"
      description={message}
      action={<ActionButton onClick={onRetry}>Try again</ActionButton>}
    />
  );
}
