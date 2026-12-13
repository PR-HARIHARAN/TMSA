import { RefreshCw, Square } from 'lucide-react'
import type { RunViewState } from '../lib/runReducer'
import type { ChatRunPayload, HiringRequest, RunInputPayload, ToolMetadata } from '../types/api'
import { ActivityTimeline } from './ActivityTimeline'
import { BriefReport } from './BriefReport'
import { InterruptCard } from './InterruptCard'
import { MarkdownText } from './MarkdownText'
import { RunStatusPill } from './StatusPill'

interface RunCardProps {
  request: RunInputPayload
  run: RunViewState
  toolRegistry: Record<string, ToolMetadata>
  isStreaming: boolean
  onCancel: (runId: string) => Promise<void>
  onRetry: (runId: string) => Promise<void>
  onResume: (runId: string, interruptId: string, value: Record<string, unknown>) => Promise<void>
  onDownloadJson: (runId: string) => Promise<void>
  onDownloadMarkdown: (runId: string) => Promise<void>
  onCopyMarkdown: (runId: string) => Promise<void>
  onOpenEvidence: (runId: string, postingId?: string) => void
}

function isChatPayload(input: RunInputPayload): input is ChatRunPayload {
  return 'message' in input && typeof input.message === 'string'
}

export function RunCard({
  request,
  run,
  toolRegistry,
  isStreaming,
  onCancel,
  onRetry,
  onResume,
  onDownloadJson,
  onDownloadMarkdown,
  onCopyMarkdown,
  onOpenEvidence,
}: RunCardProps) {
  const canCancel = run.status === 'queued' || run.status === 'running' || run.status === 'awaiting_input'
  const canRetry = ['failed', 'cancelled', 'interrupted', 'completed'].includes(run.status)

  const structuredReq = isChatPayload(request) ? null : (request as HiringRequest)
  const chatOptions = isChatPayload(request) ? request.options : undefined

  return (
    <div className="space-y-4">
      {/* User Prompt Bubble */}
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl border rule-hairline bg-[hsl(var(--surface-l1))] px-4 py-3">
          {isChatPayload(request) ? (
            <>
              <p className="whitespace-pre-wrap text-[15px] text-[hsl(var(--fg-primary))]">
                {request.message}
              </p>
              {chatOptions && (chatOptions.seniority || chatOptions.remote || chatOptions.currency) && (
                <div className="mt-1.5 flex flex-wrap gap-1.5 text-[12px] text-[hsl(var(--fg-secondary))]">
                  {chatOptions.seniority && (
                    <span className="rounded bg-[hsl(var(--surface-elevated))] px-2 py-0.5">
                      Seniority: {chatOptions.seniority}
                    </span>
                  )}
                  {chatOptions.remote && chatOptions.remote !== 'any' && (
                    <span className="rounded bg-[hsl(var(--surface-elevated))] px-2 py-0.5 capitalize">
                      Mode: {chatOptions.remote}
                    </span>
                  )}
                  {chatOptions.currency && (
                    <span className="rounded bg-[hsl(var(--surface-elevated))] px-2 py-0.5">
                      Currency: {chatOptions.currency}
                    </span>
                  )}
                </div>
              )}
            </>
          ) : (
            <>
              <div className="flex flex-wrap items-baseline gap-2">
                <span className="text-[15px] font-semibold text-[hsl(var(--fg-primary))]">
                  {structuredReq?.role}
                </span>
                <span className="text-[14px] text-[hsl(var(--fg-secondary))]">
                  in {structuredReq?.location}
                </span>
              </div>
              <div className="mt-1.5 flex flex-wrap gap-1.5 text-[12px] text-[hsl(var(--fg-secondary))]">
                {structuredReq?.seniority && (
                  <span className="rounded bg-[hsl(var(--surface-elevated))] px-2 py-0.5">
                    Seniority: {structuredReq.seniority}
                  </span>
                )}
                <span className="rounded bg-[hsl(var(--surface-elevated))] px-2 py-0.5 capitalize">
                  Mode: {structuredReq?.remote}
                </span>
                {structuredReq?.currency && (
                  <span className="rounded bg-[hsl(var(--surface-elevated))] px-2 py-0.5">
                    Currency: {structuredReq.currency}
                  </span>
                )}
              </div>
              {structuredReq?.notes && (
                <p className="mt-1.5 text-[13px] text-[hsl(var(--fg-secondary))]">
                  {structuredReq.notes}
                </p>
              )}
            </>
          )}
        </div>
      </div>

      {/* Assistant Execution Surface */}
      <div className="space-y-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <RunStatusPill status={run.status} />
            {isStreaming && (
              <span className="font-mono text-[11px] tabular-nums text-[hsl(var(--fg-tertiary))]">
                live · seq {run.lastSeq}
              </span>
            )}
            {run.statusReason && (
              <span className="text-[12px] text-[hsl(var(--fg-secondary))]">{run.statusReason}</span>
            )}
          </div>

          <div className="flex items-center gap-1.5">
            {canCancel && (
              <button
                type="button"
                onClick={() => void onCancel(run.runId)}
                className="inline-flex items-center gap-1 rounded-lg border rule-hairline bg-[hsl(var(--surface-elevated))] px-2.5 py-1 text-[12px] font-medium text-[hsl(var(--fg-danger))] transition hover:bg-[hsl(var(--surface-l1))]"
              >
                <Square className="h-3 w-3 fill-current" />
                Stop
              </button>
            )}
            {canRetry && (
              <button
                type="button"
                onClick={() => void onRetry(run.runId)}
                className="inline-flex items-center gap-1 rounded-lg border rule-hairline bg-[hsl(var(--surface-elevated))] px-2.5 py-1 text-[12px] font-medium text-[hsl(var(--fg-secondary))] transition hover:bg-[hsl(var(--surface-l1))] hover:text-[hsl(var(--fg-primary))]"
              >
                <RefreshCw className="h-3 w-3" />
                Retry
              </button>
            )}
          </div>
        </div>

        <ActivityTimeline
          run={run}
          toolRegistry={toolRegistry}
          onOpenEvidence={() => onOpenEvidence(run.runId)}
        />

        {run.assistantText && (
          <div className="animate-text-swap rounded-xl border rule-subtle bg-[hsl(var(--surface-elevated))] px-4 py-3 text-[15px] leading-relaxed text-[hsl(var(--fg-primary))]">
            <MarkdownText content={run.assistantText} />
            {run.isStreamingText && (
              <span
                className="ml-1 inline-block h-3.5 w-1.5 animate-pulse bg-[hsl(var(--fg-primary))]"
                aria-hidden="true"
              />
            )}
          </div>
        )}

        {run.activeInterrupt && (
          <InterruptCard
            key={run.activeInterrupt.interrupt_id}
            interrupt={run.activeInterrupt}
            onResume={(interruptId, value) => onResume(run.runId, interruptId, value)}
          />
        )}

        {(run.brief || run.stats) && (
          <BriefReport
            runId={run.runId}
            brief={run.brief}
            stats={run.stats}
            onDownloadJson={() => onDownloadJson(run.runId)}
            onDownloadMarkdown={() => onDownloadMarkdown(run.runId)}
            onCopyMarkdown={() => onCopyMarkdown(run.runId)}
            onOpenEvidence={(postingId) => onOpenEvidence(run.runId, postingId)}
          />
        )}

        {run.usage && (
          <div className="flex flex-wrap items-center gap-4 px-1 font-mono text-[11px] tabular-nums text-[hsl(var(--fg-tertiary))]">
            <span>Tokens in: {(run.usage.tokens_in ?? 0).toLocaleString()}</span>
            <span>Tokens out: {(run.usage.tokens_out ?? 0).toLocaleString()}</span>
            <span>API calls: {run.usage.api_calls ?? 0}</span>
            {run.usage.cost_estimate !== undefined && run.usage.cost_estimate !== null && (
              <span>Est. cost: ${run.usage.cost_estimate.toFixed(4)}</span>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
