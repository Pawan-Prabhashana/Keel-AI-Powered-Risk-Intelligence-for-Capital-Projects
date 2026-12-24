import { describe, expect, it } from 'vitest';
import { day, days, outlook, percent, usd } from '@/lib/keel/format';

describe('format', () => {
  it('shows days in UTC whatever the machine time zone is', () => {
    expect(day('2027-02-20')).toBe('20 Feb 2027');
    expect(day('2026-12-24 23:59:00')).toBe('24 Dec 2026');
  });
  it('never claims certainty from a simulation', () => {
    expect(percent(0.996)).toBe('>99%');
    expect(percent(0.004)).toBe('<1%');
    expect(percent(0)).toBe('0%');
    expect(percent(1)).toBe('100%');
  });
  it('compacts money', () => {
    expect(usd(-6_500)).toBe('-$7K');
    expect([usd(950), usd(85_750), usd(2_205_066), usd(14_800_000)]).toEqual(['$950', '$86K', '$2.21M', '$14.8M']);
  });
  it('writes days in words', () => {
    expect([days(1), days(2.74), days(27.97)]).toEqual(['1 day', '2.7 days', '28 days']);
  });
  it('grades the outlook', () => {
    expect([0.05, 0.3, 0.6, 0.9].map((p) => outlook(p).label)).toEqual(['On track', 'Watch', 'At risk', 'Likely late']);
  });
});
