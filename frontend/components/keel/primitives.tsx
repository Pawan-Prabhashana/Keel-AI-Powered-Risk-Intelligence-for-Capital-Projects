import { cn } from '@/lib/utils';

/**
 * Page frame — consistent gutters and max width for every section.
 */
export function PageContainer({
  className,
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className={cn('mx-auto w-full max-w-[1400px] px-5 py-6 md:px-8 md:py-8', className)}>
      {children}
    </div>
  );
}

/**
 * PageHeader — eyebrow, title, description and a right-aligned action slot.
 */
export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
  className,
}: {
  eyebrow?: string;
  title: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn('mb-6 flex flex-wrap items-end justify-between gap-4', className)}>
      <div className="min-w-0">
        {eyebrow && <p className="eyebrow mb-2">{eyebrow}</p>}
        <h1 className="font-display text-2xl font-semibold tracking-tight text-fg">{title}</h1>
        {description && (
          <p className="mt-1.5 max-w-2xl text-sm text-fg-muted">{description}</p>
        )}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

/**
 * SectionCard — the primary container. A panel with an optional titled header
 * bar. This is the box everything on the console lives in.
 */
export function SectionCard({
  title,
  eyebrow,
  actions,
  padded = true,
  className,
  bodyClassName,
  children,
}: {
  title?: React.ReactNode;
  eyebrow?: string;
  actions?: React.ReactNode;
  padded?: boolean;
  className?: string;
  bodyClassName?: string;
  children: React.ReactNode;
}) {
  return (
    <section
      className={cn(
        'overflow-hidden rounded-lg border border-line bg-panel',
        'shadow-[0_1px_0_0_rgba(255,255,255,0.02)_inset,0_10px_30px_-24px_rgba(0,0,0,0.9)]',
        className
      )}
    >
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            {eyebrow && <p className="eyebrow mb-1">{eyebrow}</p>}
            {title && (
              <h2 className="truncate text-sm font-semibold tracking-tight text-fg">{title}</h2>
            )}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cn(padded && 'p-4', bodyClassName)}>{children}</div>
    </section>
  );
}

/**
 * Field label / value pair rendered as a definition row. Value uses mono.
 */
export function Field({
  label,
  children,
  mono = false,
  className,
}: {
  label: string;
  children: React.ReactNode;
  mono?: boolean;
  className?: string;
}) {
  return (
    <div className={cn('flex flex-col gap-1', className)}>
      <span className="label-micro">{label}</span>
      <span className={cn('text-sm text-fg', mono && 'font-mono tracking-tight')}>{children}</span>
    </div>
  );
}

/**
 * MonoValue — the canonical way to render a datum. Numbers are the product.
 */
export function MonoValue({
  children,
  className,
  tone,
}: {
  children: React.ReactNode;
  className?: string;
  tone?: string; // a text color utility
}) {
  return (
    <span className={cn('font-mono tabular-nums tracking-tight', tone, className)}>{children}</span>
  );
}
