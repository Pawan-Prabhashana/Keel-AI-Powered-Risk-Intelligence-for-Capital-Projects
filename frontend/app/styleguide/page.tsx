'use client';

import { Inbox, Check, X, Ban, RefreshCw } from 'lucide-react';
import {
  PageContainer,
  PageHeader,
  SectionCard,
  SeverityBadge,
  RiskPill,
  SeverityBar,
  SeverityLegend,
  ConfidenceMeter,
  StatCard,
  StageChip,
  ReasonCodeTag,
  TrendArrow,
  CorrelationCard,
  ReasoningChain,
  DetailPanel,
  EmptyState,
  Skeleton,
  TableSkeleton,
  StatSkeleton,
  DataTable,
  type Column,
  DomainTag,
  ShipmentStatus,
  VarianceValue,
  ActionButton,
  MonoValue,
} from '@/components/keel';
import type { Stage, ReasonCode } from '@/lib/keel/tokens';
import {
  CORRELATION_GROUPS,
  SAMPLE_REASONING,
  SHIPMENTS,
  type Shipment,
} from '@/lib/keel/placeholder';

/* ---- local helpers -------------------------------------------------- */

function Block({
  title,
  desc,
  children,
}: {
  title: string;
  desc?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="mb-10">
      <div className="mb-4">
        <h2 className="font-display text-lg font-semibold tracking-tight text-fg">{title}</h2>
        {desc && <p className="mt-1 text-sm text-fg-muted">{desc}</p>}
      </div>
      {children}
    </section>
  );
}

function Swatch({ name, varName }: { name: string; varName: string }) {
  return (
    <div className="overflow-hidden rounded-md border border-line bg-panel">
      <div className="h-14 w-full" style={{ background: `var(${varName})` }} />
      <div className="px-2.5 py-2">
        <p className="text-xs font-medium text-fg">{name}</p>
        <p className="font-mono text-[0.625rem] text-fg-subtle">{varName}</p>
      </div>
    </div>
  );
}

const STAGES: Stage[] = [
  'triage',
  'tool_selected',
  'evidence',
  'trend_read',
  'feedback',
  'materiality',
  'decision',
  'correlation',
];

const REASON_SAMPLES: { code: ReasonCode; action: 'escalate' | 'inform' | 'auto_resolve' }[] = [
  { code: 'RECURRING_ACCELERATING', action: 'escalate' },
  { code: 'HIGH_STAKES_LOW_CONFIDENCE', action: 'escalate' },
  { code: 'NEW_EVIDENCE_AFTER_OVERRIDE', action: 'escalate' },
  { code: 'HEURISTIC_UNCERTAIN', action: 'escalate' },
  { code: 'FEEDBACK_DOWNWEIGHTED', action: 'inform' },
  { code: 'STABLE_KNOWN_RISK', action: 'inform' },
  { code: 'CONFIDENT_LOW_RISK', action: 'auto_resolve' },
  { code: 'FEEDBACK_SUPPRESSED', action: 'auto_resolve' },
  { code: 'HUMAN_ALREADY_DECIDED', action: 'auto_resolve' },
];

export default function StyleguidePage() {
  const miniColumns: Column<Shipment>[] = [
    {
      key: 'id',
      header: 'Code',
      width: '80px',
      sortValue: (r) => r.id,
      cell: (r) => <span className="font-mono font-semibold text-fg">{r.id}</span>,
    },
    {
      key: 'route',
      header: 'Route',
      cell: (r) => (
        <span className="font-mono text-xs text-fg-muted">
          {r.originPort} → {r.destinationPort}
        </span>
      ),
    },
    {
      key: 'variance',
      header: 'Variance',
      numeric: true,
      sortValue: (r) => r.varianceDays,
      cell: (r) => <VarianceValue days={r.varianceDays} />,
    },
    {
      key: 'peak',
      header: 'Peak',
      numeric: true,
      sortValue: (r) => r.peakSeverity,
      cell: (r) => <RiskPill severity={r.peakSeverity} />,
    },
  ];

  return (
    <PageContainer>
      <PageHeader
        eyebrow="Design system · Phase 8"
        title="Keel Style Guide"
        description="Every token and component in the instrument, in all states. Phase 9 wires real data into these same pieces."
      />

      {/* PALETTE ------------------------------------------------------- */}
      <Block title="Surfaces" desc="Deep navy-black, layered by elevation. The console is dark by design.">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Swatch name="Canvas" varName="--bg" />
          <Swatch name="Surface" varName="--surface" />
          <Swatch name="Panel" varName="--panel" />
          <Swatch name="Raised" varName="--raised" />
          <Swatch name="Well" varName="--well" />
          <Swatch name="Line" varName="--line-strong" />
        </div>
      </Block>

      <Block title="Text tiers" desc="Off-white, cool. Four levels of emphasis on the dark base.">
        <div className="space-y-2 rounded-lg border border-line bg-panel p-5">
          <p className="text-fg">Primary — the reading text and headline figures</p>
          <p className="text-fg-muted">Secondary — supporting copy, verdicts, sublabels</p>
          <p className="text-fg-subtle">Subtle — meta, captions, inactive rows</p>
          <p className="text-fg-faint">Faint — disabled and structural scaffolding</p>
        </div>
      </Block>

      <Block title="Signal" desc="The one accent. Amber, reserved strictly for risk and attention — never decoration.">
        <div className="grid grid-cols-3 gap-3 sm:grid-cols-3">
          <Swatch name="Signal" varName="--signal" />
          <Swatch name="Signal bright" varName="--signal-bright" />
          <Swatch name="Signal dim" varName="--signal-dim" />
        </div>
      </Block>

      <Block title="Severity scale" desc="Calm → alarm. One color language, reused for every severity in the product.">
        <div className="mb-4 grid grid-cols-5 gap-3">
          <Swatch name="Nominal 0–24" varName="--sev-nominal" />
          <Swatch name="Low 25–44" varName="--sev-low" />
          <Swatch name="Elevated 45–59" varName="--sev-elevated" />
          <Swatch name="High 60–79" varName="--sev-high" />
          <Swatch name="Critical 80–100" varName="--sev-critical" />
        </div>
        <SeverityLegend />
      </Block>

      <Block title="Reasoning stage hues" desc="Low-chroma, distinct per stage, so a reasoning chain is scannable by color.">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
          {STAGES.map((s) => (
            <Swatch key={s} name={s} varName={`--stage-${s === 'tool_selected' ? 'tool' : s === 'trend_read' ? 'trend' : s}`} />
          ))}
        </div>
      </Block>

      {/* TYPOGRAPHY ---------------------------------------------------- */}
      <Block title="Typography" desc="Space Grotesk for display, Inter for UI, JetBrains Mono for every number and ID.">
        <div className="grid gap-3 lg:grid-cols-3">
          <div className="rounded-lg border border-line bg-panel p-5">
            <p className="label-micro mb-3">Display · Space Grotesk</p>
            <p className="font-display text-3xl font-bold tracking-tight text-fg">Keel</p>
            <p className="font-display text-xl font-semibold text-fg-muted">Delivery Risk</p>
          </div>
          <div className="rounded-lg border border-line bg-panel p-5">
            <p className="label-micro mb-3">Sans · Inter</p>
            <p className="text-base text-fg">The quick brown fox judges risk.</p>
            <p className="mt-1 text-sm text-fg-muted">Dense, legible body copy for tables.</p>
          </div>
          <div className="rounded-lg border border-line bg-panel p-5">
            <p className="label-micro mb-3">Mono · JetBrains Mono</p>
            <p className="font-mono text-2xl font-semibold text-fg tabular-nums">123456 · 81</p>
            <p className="mt-1 font-mono text-sm text-fg-muted">+28d · conf 87 · sev 100</p>
          </div>
        </div>
        <div className="mt-3 rounded-lg border border-line bg-panel p-5">
          <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2">
            <span className="font-display text-4xl font-bold text-fg">44</span>
            <span className="font-display text-3xl font-semibold text-fg">32</span>
            <span className="text-2xl text-fg">24</span>
            <span className="text-xl text-fg">19</span>
            <span className="text-lg text-fg">16</span>
            <span className="text-base text-fg">14</span>
            <span className="text-sm text-fg-muted">13</span>
            <span className="text-xs text-fg-subtle">12</span>
            <span className="label-micro">Label 11</span>
          </div>
        </div>
      </Block>

      {/* SEVERITY COMPONENTS ------------------------------------------ */}
      <Block title="SeverityBadge · RiskPill · SeverityBar" desc="The most-repeated atoms. Every band, plus the compact and meter variants.">
        <div className="grid gap-4 lg:grid-cols-3">
          <SectionCard title="SeverityBadge" eyebrow="labelled">
            <div className="flex flex-wrap gap-2">
              {[12, 34, 52, 70, 92].map((v) => (
                <SeverityBadge key={v} severity={v} />
              ))}
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              {[12, 52, 92].map((v) => (
                <SeverityBadge key={v} severity={v} size="sm" showLabel={false} />
              ))}
            </div>
          </SectionCard>
          <SectionCard title="RiskPill" eyebrow="compact">
            <div className="flex flex-wrap gap-4">
              {[12, 34, 52, 70, 92].map((v) => (
                <RiskPill key={v} severity={v} />
              ))}
            </div>
          </SectionCard>
          <SectionCard title="SeverityBar" eyebrow="meter">
            <div className="space-y-3">
              {[18, 55, 81].map((v) => (
                <SeverityBar key={v} severity={v} />
              ))}
            </div>
          </SectionCard>
        </div>
      </Block>

      {/* CONFIDENCE --------------------------------------------------- */}
      <Block title="ConfidenceMeter" desc="How sure the agent is. Neutral and segmented so it never reads as severity — low confidence dims, it does not alarm.">
        <SectionCard>
          <div className="flex flex-wrap items-center gap-x-8 gap-y-4">
            {[22, 45, 62, 78, 95].map((v) => (
              <div key={v} className="flex flex-col items-center gap-2">
                <ConfidenceMeter value={v} />
                <span className="text-xs text-fg-subtle">value {v}</span>
              </div>
            ))}
            <div className="flex flex-col items-center gap-2">
              <ConfidenceMeter value={78} size="sm" />
              <span className="text-xs text-fg-subtle">small</span>
            </div>
          </div>
        </SectionCard>
      </Block>

      {/* STATCARD ----------------------------------------------------- */}
      <Block title="StatCard" desc="Headline readouts. The attention variant uses the signal accent for the one number that should pull the eye.">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatCard label="Shipments" value={3} hint="Active in portfolio" trend="flat" />
          <StatCard label="Open escalations" value={6} hint="+2 since last run" trend="rising" trendIntent="risk" attention />
          <StatCard label="Correlated" value={2} hint="1 shared-cause cluster" trend="rising" />
          <StatCard label="Auto-resolved" value={5} hint="Closed without a human" trend="rising" />
        </div>
      </Block>

      {/* STAGE CHIPS -------------------------------------------------- */}
      <Block title="StageChip" desc="Labels a step in a reasoning chain. Origin suffix distinguishes agent-reported from system-derived — never confuse the two.">
        <SectionCard>
          <div className="flex flex-wrap gap-2">
            {STAGES.map((s) => (
              <StageChip key={s} stage={s} origin={s === 'tool_selected' || s === 'evidence' ? 'agent' : 'system'} />
            ))}
          </div>
        </SectionCard>
      </Block>

      {/* REASON CODES ------------------------------------------------- */}
      <Block title="ReasonCodeTag" desc="Escalation-policy reason codes. Tone follows the action: escalate reads amber, inform muted, auto-resolve calm.">
        <SectionCard>
          <div className="flex flex-wrap gap-2">
            {REASON_SAMPLES.map((r) => (
              <ReasonCodeTag key={r.code} code={r.code} action={r.action} />
            ))}
          </div>
          <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-4">
            <span className="label-micro mr-2 self-center">raw codes</span>
            {REASON_SAMPLES.slice(0, 3).map((r) => (
              <ReasonCodeTag key={r.code} code={r.code} action={r.action} variant="raw" />
            ))}
          </div>
        </SectionCard>
      </Block>

      {/* MISC ATOMS --------------------------------------------------- */}
      <Block title="Atoms" desc="TrendArrow, DomainTag, VarianceValue, ShipmentStatus, ActionButton.">
        <div className="grid gap-4 lg:grid-cols-2">
          <SectionCard title="Trend · Domain · Variance · Status">
            <div className="flex flex-wrap items-center gap-6">
              <div className="flex items-center gap-3">
                <TrendArrow direction="rising" intent="risk" label="+18" />
                <TrendArrow direction="falling" intent="risk" label="−12" />
                <TrendArrow direction="flat" label="0" />
              </div>
              <div className="flex gap-2">
                <DomainTag domain="political" />
                <DomainTag domain="tariff" />
                <DomainTag domain="logistics" />
                <DomainTag domain="schedule" />
              </div>
            </div>
            <div className="mt-4 flex flex-wrap items-center gap-6 border-t border-line pt-4">
              <div className="flex gap-4">
                <VarianceValue days={-1} />
                <VarianceValue days={3} />
                <VarianceValue days={14} />
                <VarianceValue days={28} />
              </div>
              <div className="flex gap-4">
                <ShipmentStatus status="on_track" />
                <ShipmentStatus status="watch" />
                <ShipmentStatus status="at_risk" />
                <ShipmentStatus status="breached" />
              </div>
            </div>
          </SectionCard>
          <SectionCard title="ActionButton">
            <div className="flex flex-wrap items-center gap-2">
              <ActionButton tone="signal" icon={Check}>
                Approve
              </ActionButton>
              <ActionButton tone="neutral" icon={X}>
                Override
              </ActionButton>
              <ActionButton tone="ghost" icon={Ban}>
                Dismiss
              </ActionButton>
              <ActionButton tone="neutral" icon={RefreshCw}>
                Re-run
              </ActionButton>
              <ActionButton tone="neutral" disabled>
                Disabled
              </ActionButton>
            </div>
            <p className="mt-4 border-t border-line pt-4 text-xs text-fg-subtle">
              Keyboard: every interactive element takes a{' '}
              <span className="text-signal">signal-amber</span> focus ring. Try tabbing through.
            </p>
          </SectionCard>
        </div>
      </Block>

      {/* DATATABLE ---------------------------------------------------- */}
      <Block title="DataTable" desc="Dense, sortable, mono numeric columns right-aligned. Click a header to sort.">
        <DataTable
          columns={miniColumns}
          rows={SHIPMENTS}
          getRowKey={(r) => r.id}
          initialSort={{ key: 'peak', dir: 'desc' }}
        />
      </Block>

      {/* CORRELATION -------------------------------------------------- */}
      <Block title="CorrelationCard" desc="The shared-cause signal, with member shipment chips and a severity edge.">
        <div className="max-w-xl">
          {CORRELATION_GROUPS.map((g) => (
            <CorrelationCard key={g.id} group={g} href="/escalations" />
          ))}
        </div>
      </Block>

      {/* DETAIL PANEL + REASONING ------------------------------------- */}
      <Block title="DetailPanel · ReasoningChain" desc="The slide-over that holds a finding's full reasoning chain. Opens right, dismiss with Esc or the overlay.">
        <SectionCard>
          <DetailPanel
            headerAccent="var(--sev-critical)"
            eyebrow="Finding #16 · 2026-07-20"
            title={
              <span className="flex items-center gap-2">
                <span className="font-mono">123456</span>
                <span className="text-fg-subtle">/</span>
                <span>schedule</span>
              </span>
            }
            subtitle={
              <div className="flex items-center gap-2">
                <SeverityBadge severity={81} size="sm" />
                <ReasonCodeTag code="RECURRING_ACCELERATING" action="escalate" />
              </div>
            }
            trigger={<ActionButton tone="signal">Open example panel</ActionButton>}
          >
            <p className="label-micro mb-3">Reasoning chain</p>
            <ReasoningChain steps={SAMPLE_REASONING} />
          </DetailPanel>
          <div className="mt-4">
            <p className="label-micro mb-3">Inline chain</p>
            <ReasoningChain steps={SAMPLE_REASONING.slice(0, 4)} />
          </div>
        </SectionCard>
      </Block>

      {/* EMPTY + LOADING ---------------------------------------------- */}
      <Block title="EmptyState" desc="The honest 'nothing here'. An empty queue is good news — it reads calm, not error.">
        <EmptyState
          icon={Inbox}
          title="No escalations awaiting review"
          description="Keel handled every finding this pass on its own. You'll be pulled in only when human judgment changes the outcome."
          action={<ActionButton tone="neutral">View all findings</ActionButton>}
        />
      </Block>

      <Block title="Loading skeletons" desc="The shapes Phase 9 shows while data streams in.">
        <div className="grid gap-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatSkeleton />
            <StatSkeleton />
            <StatSkeleton />
            <StatSkeleton />
          </div>
          <TableSkeleton rows={4} cols={5} />
          <div className="flex items-center gap-3">
            <Skeleton className="size-10 rounded-full" />
            <div className="flex-1 space-y-2">
              <Skeleton className="h-3 w-1/3" />
              <Skeleton className="h-3 w-1/2" />
            </div>
            <MonoValue className="text-fg-subtle">loading…</MonoValue>
          </div>
        </div>
      </Block>
    </PageContainer>
  );
}
