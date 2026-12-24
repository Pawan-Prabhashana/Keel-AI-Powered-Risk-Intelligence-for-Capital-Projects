'use client';

import { usePathname } from 'next/navigation';
import { SidebarProvider } from '@/components/ui/sidebar';
import { SiteHeader } from '@/components/site-header';
import { KeelShell } from '@/components/keel/keel-shell';

/**
 * Routes that predate the Keel instrument (chat, reports, thinking-logs,
 * dashboard). They keep their original header + sidebar so nothing breaks;
 * they simply inherit the new dark token palette.
 */
const LEGACY_PREFIXES = ['/chat', '/reports', '/thinking-logs', '/dashboard'];

/**
 * Picks the app chrome from the URL so the two worlds coexist without moving
 * a single file: the Keel shell for the new sections, the legacy header for
 * everything that was here before.
 */
export function ConditionalChrome({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() ?? '/';
  const isLegacy = LEGACY_PREFIXES.some((p) => pathname.startsWith(p));

  if (isLegacy) {
    return (
      <SidebarProvider className="flex flex-col">
        <SiteHeader />
        {children}
      </SidebarProvider>
    );
  }

  return <KeelShell>{children}</KeelShell>;
}
