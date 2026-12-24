'use client';

import { useEffect, useRef, useState } from 'react';

/** The rendered width of an element, kept up to date. */
export function useWidth(initial = 640) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(initial);
  useEffect(() => {
    if (!ref.current) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(240, entry.contentRect.width)));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

export function Legend({ items }: { items: { label: string; color: string; line?: boolean }[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1">
      {items.map((item) => (
        <li key={item.label} className="flex items-center gap-1.5 text-xs text-fg-muted">
          <span
            className={item.line ? 'h-0.5 w-3.5 rounded' : 'size-2.5 rounded-[3px]'}
            style={{ backgroundColor: item.color }}
          />
          {item.label}
        </li>
      ))}
    </ul>
  );
}

/** Follows a mark. Rendered inside a `relative` container. */
export function Tooltip({
  x,
  y,
  width,
  children,
}: {
  x: number;
  y: number;
  width: number;
  children: React.ReactNode;
}) {
  const align = x > width * 0.75 ? '-100%' : x < width * 0.25 ? '0%' : '-50%';
  return (
    <div
      role="status"
      className="pointer-events-none absolute z-10 w-max max-w-56 rounded-md border border-line-strong bg-raised px-2.5 py-1.5 text-xs text-fg-muted shadow-lg"
      style={{ left: x, top: y, transform: `translate(${align}, calc(-100% - 8px))` }}
    >
      {children}
    </div>
  );
}

/** Every chart can also be read as a table. */
export function DataView({ head, rows }: { head: string[]; rows: React.ReactNode[][] }) {
  return (
    <details className="group mt-3">
      <summary className="w-fit cursor-pointer list-none rounded text-xs text-fg-subtle underline decoration-line-strong underline-offset-4 hover:text-fg-muted">
        Show as a table
      </summary>
      <div className="mt-2 max-h-56 overflow-auto rounded-md border border-line">
        <table className="w-full text-xs">
          <thead className="sticky top-0 bg-raised">
            <tr>
              {head.map((cell) => (
                <th key={cell} scope="col" className="px-3 py-1.5 text-left font-medium text-fg-muted">
                  {cell}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j} className="px-3 py-1.5 font-mono tabular-nums text-fg-muted">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
