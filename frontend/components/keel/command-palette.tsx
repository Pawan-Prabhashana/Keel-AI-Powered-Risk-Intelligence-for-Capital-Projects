'use client';

import { useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
import * as Dialog from '@radix-ui/react-dialog';
import { CornerDownLeft } from 'lucide-react';
import { useApi } from '@/lib/keel/api';
import type { ShipmentRow } from '@/lib/keel/types';
import { cn } from '@/lib/utils';

const PAGES = ['Portfolio', 'Escalations', 'Shipments', 'Planner', 'Assistant', 'Learning', 'Model', 'Activity'];

function Results({ onPick }: { onPick: (href: string) => void }) {
  const [query, setQuery] = useState('');
  const [cursor, setCursor] = useState(0);
  const { data } = useApi<{ shipments: ShipmentRow[] }>('/shipments');

  const items = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    const matches = (text: string) => words.every((word) => text.toLowerCase().includes(word));
    const shipments = (data?.shipments ?? [])
      .filter((s) => matches(`${s.id} ${s.equipment} ${s.supplier_name} ${s.project_name} ${s.origin_port} ${s.destination_port}`))
      .map((s) => ({ href: `/shipments/${s.id}`, label: s.equipment, detail: s.id }));
    const pages = PAGES.filter(matches).map((page) => ({
      href: `/${page.toLowerCase()}`, label: page, detail: 'Page',
    }));
    const found = words.length ? [...shipments, ...pages] : [...pages, ...shipments];
    if (words.length) {
      found.push({
        href: `/assistant?q=${encodeURIComponent(query.trim())}`,
        label: `Ask: ${query.trim()}`, detail: 'Assistant',
      });
    }
    return found.slice(0, 9);
  }, [query, data]);

  const selected = Math.min(cursor, items.length - 1);

  return (
    <>
      <input
        autoFocus
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setCursor(0);
        }}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault();
            setCursor((selected + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length);
          }
          if (e.key === 'Enter' && items[selected]) onPick(items[selected].href);
        }}
        role="combobox"
        aria-expanded
        aria-controls="palette-results"
        aria-activedescendant={`palette-${selected}`}
        aria-label="Search"
        placeholder="Shipment, supplier, port, page or a question"
        className="w-full border-b border-line bg-transparent px-4 py-3.5 text-base text-fg outline-none placeholder:text-fg-subtle"
      />
      <ul id="palette-results" role="listbox" className="max-h-80 overflow-y-auto p-1.5">
        {items.map((item, i) => (
          <li key={item.href} id={`palette-${i}`} role="option" aria-selected={i === selected}>
            <button
              type="button"
              tabIndex={-1}
              onPointerMove={() => setCursor(i)}
              onClick={() => onPick(item.href)}
              className={cn(
                'flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-sm',
                i === selected ? 'bg-well text-fg' : 'text-fg-muted'
              )}
            >
              <span className="min-w-0 flex-1 truncate">{item.label}</span>
              <span className="shrink-0 font-mono text-xs text-fg-subtle">{item.detail}</span>
              {i === selected && <CornerDownLeft className="size-3.5 text-fg-subtle" />}
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

export function CommandPalette({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const router = useRouter();
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/60" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed left-1/2 top-[12vh] z-50 w-[min(36rem,calc(100vw-2rem))] -translate-x-1/2 overflow-hidden rounded-lg border border-line-strong bg-raised shadow-2xl"
        >
          <Dialog.Title className="sr-only">Find a shipment or page</Dialog.Title>
          <Results
            onPick={(href) => {
              onOpenChange(false);
              router.push(href);
            }}
          />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
