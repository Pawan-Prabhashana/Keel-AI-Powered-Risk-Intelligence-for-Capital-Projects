/** Number and date formatting. Dates from the API are plain days or UTC stamps. */

const DAY = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const SHORT_DAY = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const MOMENT = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
});

function parse(value: string): Date {
  return new Date(value.length > 10 ? `${value.replace(' ', 'T')}Z` : `${value}T00:00:00Z`);
}

export const day = (value: string) => DAY.format(parse(value));
export const shortDay = (value: string) => SHORT_DAY.format(parse(value));
/** A UTC timestamp in the reader's own time zone. */
export const moment = (value: string) => MOMENT.format(parse(value));

export const percent = (share: number) => {
  if (share > 0 && share < 0.01) return '<1%';
  if (share < 1 && share > 0.99) return '>99%';
  return `${Math.round(share * 100)}%`;
};

export function usd(amount: number): string {
  if (amount < 0) return `-${usd(-amount)}`;
  const size = amount;
  if (size >= 1e6) return `$${(amount / 1e6).toFixed(size >= 1e7 ? 1 : 2)}M`;
  if (size >= 1e3) return `$${Math.round(amount / 1e3)}K`;
  return `$${Math.round(amount)}`;
}

export const usdExact = (amount: number) =>
  `${amount < 0 ? '-' : ''}$${Math.round(Math.abs(amount)).toLocaleString('en-US')}`;

export const days = (count: number) => {
  const rounded = Math.abs(count) < 10 ? Math.round(count * 10) / 10 : Math.round(count);
  return `${rounded} ${rounded === 1 ? 'day' : 'days'}`;
};

export const plural = (count: number, noun: string) => `${count} ${noun}${count === 1 ? '' : 's'}`;

const MODES: Record<string, string> = { ocean: 'Ocean', air: 'Air', air_charter: 'Air charter', road: 'Road' };
export const mode = (value: string) => MODES[value] ?? value;

/** Risk level of a chance of missing the need date, on the severity scale. */
export function outlook(pMiss: number): { label: string; severity: number } {
  if (pMiss >= 0.8) return { label: 'Likely late', severity: 85 };
  if (pMiss >= 0.5) return { label: 'At risk', severity: 65 };
  if (pMiss >= 0.2) return { label: 'Watch', severity: 50 };
  return { label: 'On track', severity: 10 };
}
