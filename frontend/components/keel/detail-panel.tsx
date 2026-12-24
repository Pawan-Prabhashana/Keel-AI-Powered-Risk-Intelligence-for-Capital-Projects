'use client';

import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet';
import { X } from 'lucide-react';
import { cn } from '@/lib/utils';

/**
 * DetailPanel — a right-hand slide-over. In phase 9 this holds the full
 * reasoning chain for an escalation; here it is a styled, keyboard-dismissible
 * shell (Esc / overlay click / close button) ready to accept that content.
 *
 * Works controlled (`open` / `onOpenChange`) or uncontrolled via `trigger`.
 */
export function DetailPanel({
  open,
  onOpenChange,
  trigger,
  eyebrow,
  title,
  subtitle,
  headerAccent,
  footer,
  children,
  className,
}: {
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  trigger?: React.ReactNode;
  eyebrow?: string;
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  /** A CSS color (var) for the header top accent line. */
  headerAccent?: string;
  footer?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      {trigger && <SheetTrigger asChild>{trigger}</SheetTrigger>}
      <SheetContent
        side="right"
        className={cn(
          // [&>button]:hidden suppresses shadcn's built-in absolute close so
          // our own header close is the only one.
          'w-full gap-0 border-l border-line bg-surface p-0 sm:max-w-[540px] [&>button]:hidden',
          className
        )}
      >
        {headerAccent && (
          <div className="h-[3px] w-full" style={{ backgroundColor: headerAccent }} />
        )}
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
          <div className="min-w-0">
            {eyebrow && <p className="eyebrow mb-1.5">{eyebrow}</p>}
            <SheetTitle className="font-display text-lg font-semibold tracking-tight text-fg">
              {title}
            </SheetTitle>
            {subtitle ? (
              <SheetDescription asChild>
                <div className="mt-1 text-sm text-fg-muted">{subtitle}</div>
              </SheetDescription>
            ) : (
              <SheetDescription className="sr-only">{eyebrow || 'Details'}</SheetDescription>
            )}
          </div>
          <SheetClose className="rounded-md p-1.5 text-fg-subtle outline-none transition-colors hover:bg-well hover:text-fg focus-visible:ring-2 focus-visible:ring-signal">
            <X className="size-4" />
            <span className="sr-only">Close</span>
          </SheetClose>
        </div>

        {/* Body */}
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>

        {footer && <div className="border-t border-line bg-panel px-5 py-3">{footer}</div>}
      </SheetContent>
    </Sheet>
  );
}
