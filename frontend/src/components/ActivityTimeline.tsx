import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Layers,
  Loader2,
  Search,
  Wrench,
  XCircle,
} from 'lucide-react'
import { useState } from 'react'
import type { RunViewState, ToolCallView } from '../lib/runReducer'
import type { ToolMetadata } from '../types/api'

interface ActivityTimelineProps {
  run: RunViewState
  toolRegistry: Record<string, ToolMetadata>
  onOpenEvidence?: () => void
}

function ToolCallCard({
  tool,
  meta,
  onOpenEvidence,
}: {
  tool: ToolCallView
  meta?: ToolMetadata
  onOpenEvidence?: () => void
}) {
  const [expanded, setExpanded] = useState(tool.status !== 'completed')

  const statusBadge =
    tool.status === 'running' ? (
      <span className="inline-flex items-center gap-1 text-[12px] text-[hsl(var(--fg-electric-blue))]">
        <Loader2 className="h-3 w-3 animate-spin" />
        Running
      </span>
    ) : tool.status === 'completed' ? (
      <span className="inline-flex items-center gap-1 font-mono text-[12px] tabular-nums text-[hsl(var(--fg-positive))]">
        <CheckCircle2 className="h-3 w-3" />
        {tool.duration_ms !== undefined ? `${Math.round(tool.duration_ms)} ms` : 'Done'}
      </span>
    ) : (
      <span className="inline-flex items-center gap-1 text-[12px] text-[hsl(var(--fg-danger))]">
        <XCircle className="h-3 w-3" />
        Failed
      </span>
    )

  return (
    <div className="rounded-lg border rule-hairline bg-[hsl(var(--surface-elevated))] p-3">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between gap-2 text-left"
      >
        <div className="flex min-w-0 items-center gap-2">
          <Wrench className="h-3.5 w-3.5 shrink-0 text-[hsl(var(--fg-secondary))]" />
          <span className="truncate text-[13px] font-medium text-[hsl(var(--fg-primary))]">
            {meta?.label ?? tool.label ?? tool.name}
          </span>
          <span className="rounded bg-[hsl(var(--surface-l2))] px-1.5 py-0.5 font-mono text-[11px] text-[hsl(var(--fg-secondary))]">
            {tool.node}
          </span>
          {tool.attempts > 1 && (
            <span className="rounded bg-[var(--bg-warning)] px-1.5 py-0.5 font-mono text-[11px] tabular-nums text-[hsl(var(--fg-warning))]">
              {tool.attempts} attempts
            </span>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {statusBadge}
          {expanded ? (
            <ChevronDown className="h-3.5 w-3.5 text-[hsl(var(--fg-tertiary))]" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 text-[hsl(var(--fg-tertiary))]" />
          )}
        </div>
      </button>

      {expanded && (
        <div className="mt-2.5 space-y-2 border-t rule-subtle pt-2.5 text-[12px]">
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(tool.args).map(([k, v]) => (
              <span
                key={k}
                className="rounded border rule-hairline bg-[hsl(var(--surface-l1))] px-2 py-0.5 font-mono text-[11px] text-[hsl(var(--fg-secondary))]"
              >
                {k}: {typeof v === 'string' ? v : JSON.stringify(v)}
              </span>
            ))}
          </div>

          {tool.progress.length > 0 && (
            <ul className="space-y-1">
              {tool.progress.map((p, idx) => (
                <li
                  key={`${p.kind}-${idx}`}
                  className="flex items-center gap-1.5 font-mono text-[11px] text-[hsl(var(--fg-secondary))]"
                >
                  <Clock className="h-3 w-3 text-[hsl(var(--fg-tertiary))]" />
                  <span>{p.kind}</span>
                  <span className="text-[hsl(var(--fg-tertiary))]">{JSON.stringify(p.detail)}</span>
                </li>
              ))}
            </ul>
          )}

          {tool.result_summary && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-[hsl(var(--surface-l1))] px-2.5 py-1.5">
              <div className="flex flex-wrap gap-3 font-mono text-[11px] tabular-nums text-[hsl(var(--fg-secondary))]">
                {Object.entries(tool.result_summary).map(([k, v]) => (
                  <span key={k}>
                    <strong className="font-medium text-[hsl(var(--fg-primary))]">{k}:</strong>{' '}
                    {typeof v === 'string' ? v : JSON.stringify(v)}
                  </span>
                ))}
              </div>
              {tool.artifact_ref && onOpenEvidence && (
                <button
                  type="button"
                  onClick={onOpenEvidence}
                  className="text-[12px] font-medium text-[hsl(var(--fg-link))] hover:underline"
                >
                  Inspect postings →
                </button>
              )}
            </div>
          )}

          {tool.error_message && (
            <div className="rounded-md border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[hsl(var(--fg-danger))]">
              <span className="font-mono font-medium">[{tool.error_code}]</span> {tool.error_message}{' '}
              {tool.retryable ? '(retryable)' : ''}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export function ActivityTimeline({ run, toolRegistry, onOpenEvidence }: ActivityTimelineProps) {
  const [collapsed, setCollapsed] = useState(false)

  const hasContent =
    run.steps.length > 0 ||
    run.toolCalls.length > 0 ||
    run.statusLines.length > 0 ||
    run.batchProgress !== null ||
    run.broadenSteps.length > 0 ||
    run.warnings.length > 0 ||
    run.errors.length > 0

  if (!hasContent) {
    return null
  }

  const latestStatusText = run.statusLines.at(-1)?.text
  const activeStep = [...run.steps].reverse().find((s) => s.status === 'running')

  return (
    <section
      aria-label="Execution activity"
      className="rounded-xl border rule-hairline bg-[hsl(var(--surface-l1))] p-3.5"
    >
      <button
        type="button"
        onClick={() => setCollapsed((v) => !v)}
        className="flex w-full items-center justify-between gap-2 text-left"
      >
        <div className="flex min-w-0 items-center gap-2">
          <Layers className="h-4 w-4 shrink-0 text-[hsl(var(--fg-secondary))]" />
          <span className="truncate text-[13px] font-medium text-[hsl(var(--fg-primary))]">
            {activeStep
              ? activeStep.label
              : run.status === 'completed'
                ? `Pipeline completed (${run.steps.length} steps)`
                : 'Agent activity'}
          </span>
          {latestStatusText && (
            <span className="hidden truncate text-[12px] text-[hsl(var(--fg-tertiary))] sm:inline">
              · {latestStatusText}
            </span>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2 text-[12px] text-[hsl(var(--fg-tertiary))]">
          {run.durationMs !== null && (
            <span className="font-mono tabular-nums">{(run.durationMs / 1000).toFixed(2)}s</span>
          )}
          {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
        </div>
      </button>

      {!collapsed && (
        <div className="mt-3 space-y-3 border-t rule-subtle pt-3">
          {run.steps.length > 0 && (
            <ol className="space-y-1.5">
              {run.steps.map((step, i) => (
                <li key={`${step.node}-${i}`} className="flex items-start justify-between gap-3 text-[13px]">
                  <div className="flex items-start gap-2">
                    {step.status === 'running' ? (
                      <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin text-[hsl(var(--fg-electric-blue))]" />
                    ) : (
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[hsl(var(--fg-positive))]" />
                    )}
                    <div>
                      <span className="font-medium text-[hsl(var(--fg-primary))]">{step.label}</span>
                      {step.summary && (
                        <span className="ml-2 text-[12px] text-[hsl(var(--fg-secondary))]">
                          — {step.summary}
                        </span>
                      )}
                    </div>
                  </div>
                  {step.duration_ms !== undefined && step.duration_ms !== null && (
                    <span className="shrink-0 font-mono text-[12px] tabular-nums text-[hsl(var(--fg-tertiary))]">
                      {Math.round(step.duration_ms)} ms
                    </span>
                  )}
                </li>
              ))}
            </ol>
          )}

          {run.broadenSteps.length > 0 && (
            <div className="space-y-1.5">
              {run.broadenSteps.map((b) => (
                <div
                  key={b.retry_number}
                  className="flex items-center gap-2 rounded-lg border rule-hairline bg-[hsl(var(--surface-elevated))] px-3 py-2 text-[12px]"
                >
                  <Search className="h-3.5 w-3.5 shrink-0 text-[hsl(var(--fg-warning))]" />
                  <span className="font-medium text-[hsl(var(--fg-primary))]">
                    Search broadened (step {b.retry_number}):
                  </span>
                  <span className="text-[hsl(var(--fg-secondary))]">{b.change}</span>
                </div>
              ))}
            </div>
          )}

          {run.batchProgress && (
            <div className="rounded-lg border rule-hairline bg-[hsl(var(--surface-elevated))] p-3">
              <div className="flex items-center justify-between text-[12px]">
                <span className="font-medium text-[hsl(var(--fg-primary))]">
                  {run.batchProgress.item_label || run.batchProgress.stage}
                </span>
                <span className="font-mono tabular-nums text-[hsl(var(--fg-secondary))]">
                  {run.batchProgress.done}/{run.batchProgress.total}
                  {run.batchProgress.failed > 0 ? ` · ${run.batchProgress.failed} failed` : ''}
                </span>
              </div>
              <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[hsl(var(--surface-l3))]">
                <div
                  className="h-full bg-[hsl(var(--fg-primary))] transition-all"
                  style={{
                    width: `${
                      run.batchProgress.total > 0
                        ? Math.min(100, Math.round((run.batchProgress.done / run.batchProgress.total) * 100))
                        : 0
                    }%`,
                  }}
                />
              </div>
            </div>
          )}

          {run.toolCalls.length > 0 && (
            <div className="space-y-2">
              {run.toolCalls.map((tool) => (
                <ToolCallCard
                  key={tool.tool_call_id}
                  tool={tool}
                  meta={toolRegistry[tool.name]}
                  onOpenEvidence={onOpenEvidence}
                />
              ))}
            </div>
          )}

          {run.warnings.map((w, idx) =>
            w.code === 'rate_limit_recovered' ? (
              <div
                key={`${w.code}-${idx}`}
                className="flex items-start gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-[13px] text-[hsl(var(--fg-positive))]"
              >
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                <div>
                  <span className="font-mono text-[11px] font-medium">[{w.code}]</span> {w.message}
                </div>
              </div>
            ) : (
              <div
                key={`${w.code}-${idx}`}
                className="flex items-start gap-2 rounded-lg border rule-hairline bg-[var(--bg-warning)] px-3 py-2 text-[13px] text-[hsl(var(--fg-warning))]"
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <div>
                  <span className="font-mono text-[11px] font-medium">[{w.code}]</span> {w.message}
                </div>
              </div>
            ),
          )}

          {run.errors.map((err, idx) => (
            <div
              key={`${err.code}-${idx}`}
              role="alert"
              className="flex items-start gap-2 rounded-lg border rule-strong bg-[hsl(var(--surface-elevated))] px-3 py-2 text-[13px] text-[hsl(var(--fg-danger))]"
            >
              <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <div>
                <span className="font-mono text-[11px] font-medium">[{err.code}]</span>{' '}
                {err.user_message}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
