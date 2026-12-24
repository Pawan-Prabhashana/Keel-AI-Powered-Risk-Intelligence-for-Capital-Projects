'use client';

import { useEffect, useState } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  Activity, BrainCircuit, Gauge, GraduationCap, MessageSquareText, Search, Ship, SlidersHorizontal,
  TriangleAlert,
} from 'lucide-react';
import KeelLogo from '@/components/keel_logo.png';
import { CommandPalette } from '@/components/keel/command-palette';
import { useApi } from '@/lib/keel/api';
import { moment } from '@/lib/keel/format';
import type { Status } from '@/lib/keel/types';
import { cn } from '@/lib/utils';

export const NAV = [
  { href: '/portfolio', label: 'Portfolio', icon: Gauge },
  { href: '/escalations', label: 'Escalations', icon: TriangleAlert },
  { href: '/shipments', label: 'Shipments', icon: Ship },
  { href: '/planner', label: 'Planner', icon: SlidersHorizontal },
  { href: '/assistant', label: 'Assistant', icon: MessageSquareText },
  { href: '/learning', label: 'Learning', icon: GraduationCap },
  { href: '/model', label: 'Model', icon: BrainCircuit },
  { href: '/activity', label: 'Activity', icon: Activity },
];

/** Pages dispatch this after a decision or a pass so the counters catch up. */
export const STATUS_CHANGED = 'keel:status-changed';

export function KeelShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { data: status, error, reload } = useApi<Status>('/status', 30_000);
  const [paletteOpen, setPaletteOpen] = useState(false);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener('keydown', onKey);
    window.addEventListener(STATUS_CHANGED, reload);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener(STATUS_CHANGED, reload);
    };
  }, [reload]);

  useEffect(() => {
    // On a phone the menu scrolls sideways; keep the current page in view.
    void document
      .querySelector('#mobile-nav [aria-current]')
      ?.scrollIntoView({ inline: 'center', block: 'nearest' });
  }, [pathname]);

  const waiting = status?.open_escalations ?? 0;
  const run = status?.latest_run;

  const links = NAV.map(({ href, label, icon: Icon }) => {
    const active = pathname === href || pathname.startsWith(`${href}/`);
    return (
      <Link
        key={href}
        href={href}
        aria-current={active ? 'page' : undefined}
        className={cn(
          'flex shrink-0 items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors',
          active ? 'bg-well text-fg' : 'text-fg-muted hover:bg-raised/60 hover:text-fg'
        )}
      >
        <Icon className={cn('size-4 shrink-0', active ? 'text-fg' : 'text-fg-subtle')} />
        {label}
        {href === '/escalations' && waiting > 0 && (
          <span className="ml-auto rounded-full bg-signal/15 px-1.5 font-mono text-[0.6875rem] font-semibold text-signal">
            {waiting}
          </span>
        )}
      </Link>
    );
  });

  return (
    <div className="min-h-screen bg-bg text-fg md:flex">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-raised focus:px-3 focus:py-2"
      >
        Skip to content
      </a>

      <aside className="sticky top-0 hidden h-screen w-56 shrink-0 flex-col border-r border-line bg-surface md:flex">
        <Link href="/portfolio" className="flex items-center gap-2.5 px-4 py-4">
          <Image src={KeelLogo} alt="" className="size-7 invert" priority unoptimized />
          <span className="font-display text-[0.95rem] font-bold tracking-[0.14em]">KEEL</span>
        </Link>
        <nav aria-label="Main" className="flex flex-1 flex-col gap-0.5 overflow-y-auto px-2.5 py-2">
          {links}
        </nav>
        <div className="border-t border-line px-4 py-3 text-xs text-fg-subtle">
          {error ? (
            <p className="text-sev-critical">Backend unreachable</p>
          ) : run ? (
            <>
              <p className="flex items-center gap-1.5 text-fg-muted">
                <span
                  className={cn(
                    'size-1.5 rounded-full',
                    run.status === 'complete' && 'bg-sev-nominal',
                    run.status === 'running' && 'animate-attention bg-signal',
                    run.status === 'failed' && 'bg-sev-critical'
                  )}
                />
                Pass {run.id} {run.status}
              </p>
              <p className="mt-1">{moment(run.finished_at ?? run.started_at)}</p>
            </>
          ) : (
            <p>No passes yet</p>
          )}
          {status?.read_only && <p className="mt-1">Read-only demo</p>}
        </div>
      </aside>

      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-20 border-b border-line bg-bg/90 backdrop-blur">
          <div className="flex h-12 items-center justify-between gap-3 px-4 md:px-8">
            <Link href="/portfolio" className="flex items-center gap-2 md:hidden">
              <Image src={KeelLogo} alt="" className="size-6 invert" unoptimized />
              <span className="font-display text-sm font-bold tracking-[0.14em]">KEEL</span>
            </Link>
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="flex items-center gap-2 rounded-md border border-line bg-panel px-2.5 py-1.5 text-xs text-fg-subtle transition-colors hover:text-fg-muted md:w-72"
            >
              <Search className="size-3.5" />
              <span className="hidden flex-1 text-left sm:inline">Find a shipment or page</span>
              <kbd className="kbd hidden md:inline">Ctrl K</kbd>
            </button>
          </div>
          <nav id="mobile-nav" aria-label="Main" className="flex gap-1 overflow-x-auto px-3 pb-2 md:hidden">
            {links}
          </nav>
        </header>
        <main id="main">{children}</main>
      </div>

      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
    </div>
  );
}
