import { expect, it } from 'vitest';
import { createEventParser } from '@/lib/keel/api';

it('rebuilds events split across network chunks', () => {
  const parse = createEventParser();
  const stream = 'data: {"type":"text","text":"a\\nb"}\n\ndata: {"type":"reset"}\n\n';
  const events = [...stream].flatMap((character) => parse(character));
  expect(events).toEqual([{ type: 'text', text: 'a\nb' }, { type: 'reset' }]);
});

it('returns several events from one chunk and keeps the remainder', () => {
  const parse = createEventParser();
  expect(parse('data: {"type":"reset"}\n\ndata: {"type":"reset"}\n\ndata: {"ty')).toHaveLength(2);
  expect(parse('pe":"reset"}\n\n')).toHaveLength(1);
});
