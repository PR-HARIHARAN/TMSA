import type { ConfidenceLevel, HiringOutlook, RunStatus } from '../types/api'

const RUN_STATUS_STYLES: Record<RunStatus, { label: string; dot: string; bg: string; fg: string }> = {
  queued: {
    label: 'Queued',
    dot: 'bg-[hsl(var(--fg-tertiary))]',
    bg: 'bg-[hsl(var(--surface-l2))]',
    fg: 'text-[hsl(var(--fg-secondary))]',
  },
  running: {
    label: 'Running',
    dot: 'bg-[hsl(var(--fg-electric-blue))] animate-pulse',
    bg: 'bg-[var(--bg-electric-blue)]',
    fg: 'text-[hsl(var(--fg-electric-blue))]',
  },
  awaiting_input: {
    label: 'Waiting for you',
    dot: 'bg-[hsl(var(--fg-warning))] animate-pulse',
    bg: 'bg-[var(--bg-warning)]',
    fg: 'text-[hsl(var(--fg-warning))]',
  },
  completed: {
    label: 'Completed',
    dot: 'bg-[hsl(var(--fg-success))]',
    bg: 'bg-[hsl(var(--surface-l1))]',
    fg: 'text-[hsl(var(--fg-positive))]',
  },
  failed: {
    label: 'Failed',
    dot: 'bg-[hsl(var(--fg-danger))]',
    bg: 'bg-[hsl(var(--surface-l1))]',
    fg: 'text-[hsl(var(--fg-danger))]',
  },
  cancelled: {
    label: 'Cancelled',
    dot: 'bg-[hsl(var(--fg-tertiary))]',
    bg: 'bg-[hsl(var(--surface-l2))]',
    fg: 'text-[hsl(var(--fg-secondary))]',
  },
  interrupted: {
    label: 'Interrupted',
    dot: 'bg-[hsl(var(--fg-warning))]',
    bg: 'bg-[var(--bg-warning)]',
    fg: 'text-[hsl(var(--fg-warning))]',
  },
}

export function RunStatusPill({ status }: { status: RunStatus }) {
  const style = RUN_STATUS_STYLES[status] ?? RUN_STATUS_STYLES.queued
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border rule-hairline px-2.5 py-0.5 text-[12px] font-medium ${style.bg} ${style.fg}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${style.dot}`} aria-hidden="true" />
      {style.label}
    </span>
  )
}

export function ConfidencePill({ level }: { level: ConfidenceLevel }) {
  const cls =
    level === 'High'
      ? 'text-[hsl(var(--fg-positive))] bg-[hsl(var(--surface-l1))]'
      : level === 'Medium'
        ? 'text-[hsl(var(--fg-warning))] bg-[var(--bg-warning)]'
        : 'text-[hsl(var(--fg-secondary))] bg-[hsl(var(--surface-l2))]'
  return (
    <span className={`inline-flex items-center rounded-md border rule-hairline px-2 py-0.5 text-[12px] font-medium ${cls}`}>
      {level} confidence
    </span>
  )
}

export function OutlookPill({ outlook }: { outlook: HiringOutlook }) {
  const cls =
    outlook === 'Favourable'
      ? 'text-[hsl(var(--fg-positive))] bg-[hsl(var(--surface-l1))]'
      : outlook === 'Competitive'
        ? 'text-[hsl(var(--fg-warning))] bg-[var(--bg-warning)]'
        : 'text-[hsl(var(--fg-danger))] bg-[hsl(var(--surface-l1))]'
  return (
    <span className={`inline-flex items-center rounded-md border rule-hairline px-2.5 py-1 text-[13px] font-medium ${cls}`}>
      Outlook: {outlook}
    </span>
  )
}
