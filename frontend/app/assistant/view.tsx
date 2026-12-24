'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { ArrowUp, Plus, ShieldAlert, ShieldCheck, Square } from 'lucide-react';
import { ActionButton } from '@/components/keel';
import { askAssistant, get, messageOf, useApi } from '@/lib/keel/api';
import type { AssistantEvent, ChatMessage, Conversation, Status, ToolCall } from '@/lib/keel/types';
import { cn } from '@/lib/utils';

const SUGGESTIONS = [
  'Which shipments are most at risk?',
  'Why is KL-1001 late?',
  'What can we do about KL-1002?',
  'How should we spend a budget of $300k?',
  'Has a port strike happened before?',
];

const TOOL_LABELS: Record<string, string> = {
  get_portfolio: 'Read the portfolio',
  get_shipment: 'Read shipment',
  compare_mitigations: 'Simulated options for',
  plan_budget: 'Optimised a budget of',
  get_escalations: 'Read the review queue',
  search_findings: 'Searched past findings for',
  get_suppliers: 'Read supplier records',
};

function toolText({ name, input }: ToolCall): string {
  const subject = input.shipment_id ?? input.query ??
    (input.budget_usd ? `$${Number(input.budget_usd).toLocaleString('en-US')}` : '');
  return `${TOOL_LABELS[name] ?? name} ${subject}`.trim();
}

function Grounding({ message }: { message: ChatMessage }) {
  const g = message.grounding;
  if (!g || g.checked === 0) return null;
  const clean = g.unsupported.length === 0;
  const Icon = clean ? ShieldCheck : ShieldAlert;
  return (
    <p className={cn('mt-3 flex items-start gap-1.5 text-xs', clean ? 'text-fg-subtle' : 'text-signal')}>
      <Icon className="mt-px size-3.5 shrink-0" />
      {clean
        ? `All ${g.checked} figures were found in Keel's data.`
        : `Not found in Keel's data: ${g.unsupported.join(', ')}. The other ${g.supported} figures were.`}
    </p>
  );
}

function Message({ message, streaming }: { message: ChatMessage; streaming?: boolean }) {
  if (message.role === 'user') {
    return (
      <div className="ml-auto w-fit max-w-[85%] whitespace-pre-wrap rounded-lg bg-well px-4 py-2.5 text-base text-fg">
        {message.content}
      </div>
    );
  }
  return (
    <div className="max-w-full">
      {message.tool_calls.length > 0 && (
        <ul className="mb-3 flex flex-wrap gap-1.5">
          {message.tool_calls.map((call, i) => (
            <li key={i} className="rounded border border-line bg-panel px-2 py-0.5 text-xs text-fg-subtle">
              {toolText(call)}{call.ok === false && ' (failed)'}
            </li>
          ))}
        </ul>
      )}
      <div className="answer text-base leading-relaxed text-fg-muted">
        <Markdown
          remarkPlugins={[remarkGfm]}
          components={{
            a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer nofollow">{children}</a>,
            // Remote images could leak data through their address.
            img: () => null,
          }}
        >
          {message.content}
        </Markdown>
        {streaming && !message.content && <span className="animate-pulse text-fg-subtle">Working on it</span>}
      </div>
      {!streaming && <Grounding message={message} />}
    </div>
  );
}

export function AssistantView({ initialQuestion }: { initialQuestion: string | null }) {
  const { data: status } = useApi<Status>('/status');
  const { data: past, reload: reloadPast } = useApi<{ conversations: Conversation[] }>('/assistant/conversations');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversation, setConversation] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const asked = useRef(false);

  const ask = useCallback(async (question: string, into: string | null) => {
    const text = question.trim();
    if (!text) return;
    controller.current = new AbortController();
    setBusy(true);
    setError(null);
    setDraft('');
    const blank: ChatMessage = { role: 'assistant', content: '', tool_calls: [], grounding: null, model: null };
    setMessages((old) => [...old, { ...blank, role: 'user', content: text }, blank]);
    const update = (change: (last: ChatMessage) => ChatMessage) =>
      setMessages((old) => [...old.slice(0, -1), change(old[old.length - 1])]);

    const onEvent = (event: AssistantEvent) => {
      if (event.type === 'start') setConversation(event.conversation_id);
      if (event.type === 'text') update((m) => ({ ...m, content: m.content + event.text }));
      if (event.type === 'reset') update((m) => ({ ...m, content: '' }));
      if (event.type === 'tool') {
        update((m) => ({ ...m, tool_calls: [...m.tool_calls, { name: event.name, input: event.input, ok: event.ok }] }));
      }
      if (event.type === 'done') {
        update((m) => ({ ...m, content: event.answer, grounding: event.grounding, model: event.model }));
      }
      if (event.type === 'error') setError(event.message);
    };
    try {
      await askAssistant(text, into, onEvent, controller.current.signal);
      reloadPast();
    } catch (reason) {
      if (!controller.current.signal.aborted) setError(messageOf(reason));
    } finally {
      setBusy(false);
      // An answer that never came should not leave an empty bubble.
      setMessages((old) => (old[old.length - 1]?.content ? old : old.slice(0, -1)));
    }
  }, [reloadPast]);

  useEffect(() => {
    if (!initialQuestion || asked.current) return;
    asked.current = true;
    // Drop the question from the address so a reload does not ask it again.
    window.history.replaceState(null, '', '/assistant');
    void Promise.resolve().then(() => ask(initialQuestion, null));
  }, [initialQuestion, ask]);

  useEffect(() => {
    // Braces matter: scrollIntoView returns a promise in current browsers.
    void end.current?.scrollIntoView({ block: 'end' });
  }, [messages]);

  // Leaving the page stops the answer.
  useEffect(() => () => controller.current?.abort(), []);

  const open = async (id: string) => {
    setError(null);
    try {
      const { messages: stored } = await get<{ messages: ChatMessage[] }>(`/assistant/conversations/${id}`);
      setConversation(id);
      setMessages(stored);
    } catch (reason) {
      setError(messageOf(reason));
    }
  };
  const reset = () => {
    setConversation(null);
    setMessages([]);
    setError(null);
  };

  return (
    <div className="mx-auto flex h-[calc(100dvh-3rem)] max-w-[1400px] max-md:h-[calc(100dvh-6rem)]">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-line p-3 lg:flex">
        <ActionButton icon={Plus} onClick={reset} disabled={busy}>New conversation</ActionButton>
        <ul className="mt-3 flex flex-1 flex-col gap-0.5 overflow-y-auto">
          {past?.conversations.map((c) => (
            <li key={c.id}>
              <button
                type="button" disabled={busy} onClick={() => open(c.id)}
                className={cn(
                  'w-full truncate rounded-md px-3 py-2 text-left text-sm',
                  c.id === conversation ? 'bg-well text-fg' : 'text-fg-muted hover:bg-raised/60'
                )}
              >
                {c.title}
              </button>
            </li>
          ))}
        </ul>
      </aside>

      <section className="flex min-w-0 flex-1 flex-col" aria-label="Conversation">
        <div className="flex-1 overflow-y-auto px-4 py-6 md:px-8">
          <div className="mx-auto flex max-w-3xl flex-col gap-6" aria-live="polite" aria-busy={busy}>
            {messages.length === 0 && (
              <div className="pt-[8vh]">
                <h1 className="font-display text-2xl font-semibold tracking-tight">Ask about your shipments</h1>
                <p className="mt-2 max-w-xl text-sm text-fg-muted">
                  Answers come from Keel&apos;s own data and simulations, and every figure is checked against them.
                  {status?.assistant === 'offline' &&
                    ' No language model is connected, so it understands only a few kinds of question.'}
                </p>
                <ul className="mt-6 flex flex-col items-start gap-2">
                  {SUGGESTIONS.map((s) => (
                    <li key={s}>
                      <button
                        type="button" onClick={() => ask(s, null)}
                        className="rounded-md border border-line bg-panel px-3 py-2 text-left text-sm text-fg-muted transition-colors hover:border-line-strong hover:text-fg"
                      >
                        {s}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {messages.map((m, i) => <Message key={i} message={m} streaming={busy && i === messages.length - 1} />)}
            {error && <p role="alert" className="rounded-md border border-sev-high/30 px-3 py-2 text-sm text-sev-high">{error}</p>}
            <div ref={end} />
          </div>
        </div>
        <form
          className="border-t border-line px-4 py-3 md:px-8"
          onSubmit={(e) => {
            e.preventDefault();
            if (!busy) void ask(draft, conversation);
          }}
        >
          <div className="mx-auto flex max-w-3xl items-end gap-2 rounded-lg border border-line-strong bg-panel p-2 focus-within:border-fg-subtle">
            <textarea
              value={draft} onChange={(e) => setDraft(e.target.value)} rows={1} maxLength={4000}
              aria-label="Your question" placeholder="Ask a question"
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  e.currentTarget.form?.requestSubmit();
                }
              }}
              className="field-sizing-content max-h-40 min-h-9 flex-1 resize-none bg-transparent px-2 py-1.5 text-base text-fg outline-none placeholder:text-fg-subtle"
            />
            {busy ? (
              <ActionButton icon={Square} onClick={() => controller.current?.abort()}>Stop</ActionButton>
            ) : (
              <ActionButton tone="signal" type="submit" icon={ArrowUp} disabled={!draft.trim()}>Ask</ActionButton>
            )}
          </div>
        </form>
      </section>
    </div>
  );
}
