'use client';

import Link from 'next/link';
import Image from 'next/image';
import { usePathname } from 'next/navigation';
import {
  Gauge,
  TriangleAlert,
  Ship,
  GraduationCap,
  Activity,
  Palette,
  Radio,
} from 'lucide-react';
import KeelLogo from '@/components/keel_logo.png';
import { cn } from '@/lib/utils';
import { ESCALATIONS, LATEST_RUN } from '@/lib/keel/placeholder';

interface NavItem {
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  /** Amber attention count (escalations). */
  count?: number;
}

const PRIMARY_NAV: NavItem[] = [
  { href: '/portfolio', label: 'Portfolio', icon: Gauge },
  { href: '/escalations', label: 'Escalations', icon: TriangleAlert, count: ESCALATIONS.length },
  { href: '/shipments', label: 'Shipments', icon: Ship },
  { href: '/learning', label: 'Learning', icon: GraduationCap },
  { href: '/activity', label: 'Activity', icon: Activity },
];

const UTILITY_NAV: NavItem[] = [{ href: '/styleguide', label: 'Style Guide', icon: Palette }];

function NavRow({ item, active }: { item: NavItem; active: boolean }) {
  const Icon = item.icon;
  return (
    <Link
      href={item.href}
      aria-current={active ? 'page' : undefined}
      className={cn(
        'group relative flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors',
        'outline-none focus-visible:ring-2 focus-visible:ring-signal focus-visible:ring-offset-0',
        active ? 'bg-well text-fg' : 'text-fg-muted hover:bg-raised/60 hover:text-fg'
      )}
    >
      {/* Active rail marker — quiet, not the signal accent (that's for risk). */}
      <span
        className={cn(
          'absolute left-0 top-1/2 h-5 w-[2px] -translate-y-1/2 rounded-full transition-all',
          active ? 'bg-fg-muted opacity-100' : 'opacity-0'
        )}
      />
      <Icon
        className={cn(
          'size-4 shrink-0 transition-colors',
          active ? 'text-fg' : 'text-fg-subtle group-hover:text-fg-muted'
        )}
      />
      <span className="flex-1 truncate font-medium">{item.label}</span>
      {typeof item.count === 'number' && item.count > 0 && (
        <span className="ml-auto inline-flex min-w-5 items-center justify-center rounded-full bg-signal/15 px-1.5 font-mono text-[0.6875rem] font-semibold text-signal ring-1 ring-inset ring-signal/30">
          {item.count}
        </span>
      )}
    </Link>
  );
}

export function KeelShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() ?? '';
  const isActive = (href: string) => pathname === href || pathname.startsWith(href + '/');

  return (
    <div className="flex min-h-screen bg-bg text-fg">
      {/* ---- Left rail ---------------------------------------------------- */}
      <aside className="sticky top-0 z-30 hidden h-screen w-[236px] shrink-0 flex-col border-r border-line bg-surface md:flex">
        {/* Brand */}
        <Link
          href="/portfolio"
          className="flex items-center gap-2.5 border-b border-line px-4 py-4 outline-none focus-visible:ring-2 focus-visible:ring-signal"
        >
          <Image
            src={KeelLogo}
            alt="Keel"
            className="size-7 shrink-0 opacity-95 invert"
            priority
          />
          <div className="flex flex-col leading-none">
            <span className="font-display text-[0.95rem] font-bold tracking-[0.14em] text-fg">
              KEEL
            </span>
            <span className="mt-1 font-mono text-[0.5625rem] uppercase tracking-[0.22em] text-fg-subtle">
              Delivery Risk
            </span>
          </div>
        </Link>

        {/* Primary nav */}
        <nav className="flex flex-1 flex-col gap-0.5 overflow-y-auto px-2.5 py-3">
          <p className="label-micro px-2.5 pb-1.5 pt-1">Monitor</p>
          {PRIMARY_NAV.map((item) => (
            <NavRow key={item.href} item={item} active={isActive(item.href)} />
          ))}

          <div className="my-2 h-px bg-line" />

          <p className="label-micro px-2.5 pb-1.5 pt-1">System</p>
          {UTILITY_NAV.map((item) => (
            <NavRow key={item.href} item={item} active={isActive(item.href)} />
          ))}
        </nav>

        {/* System status footer */}
        <div className="border-t border-line px-4 py-3">
          <div className="flex items-center gap-2">
            <span className="relative flex size-1.5">
              <span className="absolute inline-flex size-full rounded-full bg-sev-nominal opacity-60" />
              <span className="relative inline-flex size-1.5 rounded-full bg-sev-nominal" />
            </span>
            <span className="font-mono text-[0.6875rem] uppercase tracking-wider text-fg-muted">
              Run #{LATEST_RUN.id} · {LATEST_RUN.status}
            </span>
          </div>
          <p className="mt-1 font-mono text-[0.625rem] text-fg-subtle">
            synced {LATEST_RUN.finishedAt}
          </p>
        </div>
      </aside>

      {/* ---- Main column -------------------------------------------------- */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Slim command bar */}
        <header className="sticky top-0 z-20 flex h-12 items-center justify-between gap-4 border-b border-line bg-bg/85 px-5 backdrop-blur">
          <div className="flex items-center gap-2 text-fg-subtle">
            <Radio className="size-3.5 text-sev-nominal" />
            <span className="font-mono text-[0.6875rem] uppercase tracking-[0.2em]">
              Keel Console
            </span>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden items-center gap-2 rounded-md border border-line bg-panel px-2.5 py-1 sm:inline-flex">
              <span className="size-1.5 rounded-full bg-sev-nominal" />
              <span className="font-mono text-[0.6875rem] uppercase tracking-wider text-fg-muted">
                Live
              </span>
            </span>
            <Link
              href="/escalations"
              className="inline-flex items-center gap-2 rounded-md border border-signal/25 bg-signal/10 px-2.5 py-1 text-signal transition-colors hover:bg-signal/15 focus-visible:ring-2 focus-visible:ring-signal"
            >
              <TriangleAlert className="size-3.5" />
              <span className="font-mono text-[0.6875rem] font-semibold">
                {ESCALATIONS.length} awaiting review
              </span>
            </Link>
            <span className="hidden items-center gap-1 md:inline-flex">
              <kbd className="kbd">⌘</kbd>
              <kbd className="kbd">K</kbd>
            </span>
          </div>
        </header>

        <main className="min-w-0 flex-1">{children}</main>
      </div>
    </div>
  );
}
