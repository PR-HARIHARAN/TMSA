import type {
  MarketBrief,
  MarketStats,
  PendingInterrupt,
  RunStatus,
  RunUsage,
  SearchPlan,
  StreamEvent,
} from '../types/api'

export interface StepItem {
  node: string
  label: string
  index: number
  status: 'running' | 'completed'
  summary?: string | null
  duration_ms?: number | null
}

export interface ToolProgressNote {
  kind: 'page_fetched' | 'retry' | 'rate_limit_wait' | 'cache_hit' | 'circuit_open'
  detail: Record<string, unknown>
}

export interface ToolCallView {
  tool_call_id: string
  name: string
  label: string
  node: string
  args: Record<string, unknown>
  status: 'running' | 'completed' | 'failed'
  attempts: number
  duration_ms?: number
  result_summary?: Record<string, unknown>
  artifact_ref?: string | null
  error_code?: string
  error_message?: string
  retryable?: boolean
  progress: ToolProgressNote[]
}

export interface BatchProgressView {
  stage: string
  done: number
  total: number
  failed: number
  item_label?: string | null
}

export interface InterruptView {
  interrupt_id: string
  kind: 'clarify' | 'approve_plan'
  questions: string[]
  plan: Record<string, unknown> | null
  response_schema: Record<string, unknown>
  resolved: boolean
}

export interface RunViewState {
  runId: string
  status: RunStatus
  statusReason: string | null
  lastSeq: number
  steps: StepItem[]
  statusLines: Array<{ node: string; text: string; seq: number }>
  toolCalls: ToolCallView[]
  batchProgress: BatchProgressView | null
  broadenSteps: Array<{ retry_number: number; change: string }>
  assistantText: string
  isStreamingText: boolean
  activeInterrupt: InterruptView | null
  resolvedInterruptIds: string[]
  plan: SearchPlan | null
  stats: MarketStats | null
  brief: MarketBrief | null
  briefUrl: string | null
  briefSummary: string | null
  warnings: Array<{ code: string; message: string; node: string }>
  errors: Array<{ code: string; user_message: string; retryable: boolean }>
  usage: RunUsage | null
  durationMs: number | null
}

export function createEmptyRunView(runId: string, initialStatus: RunStatus = 'queued'): RunViewState {
  return {
    runId,
    status: initialStatus,
    statusReason: null,
    lastSeq: 0,
    steps: [],
    statusLines: [],
    toolCalls: [],
    batchProgress: null,
    broadenSteps: [],
    assistantText: '',
    isStreamingText: false,
    activeInterrupt: null,
    resolvedInterruptIds: [],
    plan: null,
    stats: null,
    brief: null,
    briefUrl: null,
    briefSummary: null,
    warnings: [],
    errors: [],
    usage: null,
    durationMs: null,
  }
}

export function applyRunEvent(prev: RunViewState, event: StreamEvent): RunViewState {
  if (event.seq <= prev.lastSeq) {
    return prev
  }

  const next: RunViewState = {
    ...prev,
    lastSeq: event.seq,
  }

  switch (event.type) {
    case 'run.status': {
      next.status = event.data.status
      next.statusReason = event.data.reason ?? null
      return next
    }
    case 'step.started': {
      const existing = prev.steps.findIndex((s) => s.node === event.data.node && s.status === 'running')
      const item: StepItem = {
        node: event.data.node,
        label: event.data.label,
        index: event.data.index,
        status: 'running',
      }
      if (existing >= 0) {
        const steps = [...prev.steps]
        steps[existing] = item
        next.steps = steps
      } else {
        next.steps = [...prev.steps, item]
      }
      return next
    }
    case 'step.completed': {
      const idx = prev.steps.findLastIndex((s) => s.node === event.data.node)
      const completedItem: StepItem = {
        node: event.data.node,
        label: event.data.label,
        index: event.data.index,
        status: 'completed',
        summary: event.data.summary,
        duration_ms: event.data.duration_ms,
      }
      if (idx >= 0) {
        const steps = [...prev.steps]
        steps[idx] = completedItem
        next.steps = steps
      } else {
        next.steps = [...prev.steps, completedItem]
      }
      return next
    }
    case 'status.text': {
      next.statusLines = [...prev.statusLines.slice(-19), { node: event.data.node, text: event.data.text, seq: event.seq }]
      return next
    }
    case 'message.started': {
      next.isStreamingText = true
      return next
    }
    case 'message.delta': {
      next.isStreamingText = true
      next.assistantText = prev.assistantText + event.data.delta
      return next
    }
    case 'message.completed': {
      next.isStreamingText = false
      next.assistantText = event.data.text
      return next
    }
    case 'tool.call.started': {
      const existingIdx = prev.toolCalls.findIndex((tc) => tc.tool_call_id === event.data.tool_call_id)
      const startedCard: ToolCallView = {
        tool_call_id: event.data.tool_call_id,
        name: event.data.name,
        label: event.data.label,
        node: event.data.node,
        args: event.data.args,
        status: 'running',
        attempts: 1,
        progress: [],
      }
      if (existingIdx >= 0) {
        const list = [...prev.toolCalls]
        list[existingIdx] = startedCard
        next.toolCalls = list
      } else {
        next.toolCalls = [...prev.toolCalls, startedCard]
      }
      return next
    }
    case 'tool.call.progress': {
      next.toolCalls = prev.toolCalls.map((tc) =>
        tc.tool_call_id === event.data.tool_call_id
          ? {
              ...tc,
              progress: [...tc.progress, { kind: event.data.kind, detail: event.data.detail }],
            }
          : tc,
      )
      return next
    }
    case 'tool.call.completed': {
      next.toolCalls = prev.toolCalls.map((tc) =>
        tc.tool_call_id === event.data.tool_call_id
          ? {
              ...tc,
              status: 'completed',
              duration_ms: event.data.duration_ms,
              attempts: event.data.attempts,
              result_summary: event.data.result_summary,
              artifact_ref: event.data.artifact_ref,
            }
          : tc,
      )
      return next
    }
    case 'tool.call.failed': {
      next.toolCalls = prev.toolCalls.map((tc) =>
        tc.tool_call_id === event.data.tool_call_id
          ? {
              ...tc,
              status: 'failed',
              attempts: event.data.attempts,
              error_code: event.data.error_code,
              error_message: event.data.message,
              retryable: event.data.retryable,
            }
          : tc,
      )
      return next
    }
    case 'batch.progress': {
      next.batchProgress = {
        stage: event.data.stage,
        done: event.data.done,
        total: event.data.total,
        failed: event.data.failed,
        item_label: event.data.item_label,
      }
      return next
    }
    case 'search.broadened': {
      next.broadenSteps = [
        ...prev.broadenSteps,
        { retry_number: event.data.retry_number, change: event.data.change },
      ]
      return next
    }
    case 'interrupt.requested': {
      next.status = 'awaiting_input'
      next.activeInterrupt = {
        interrupt_id: event.data.interrupt_id,
        kind: event.data.kind,
        questions: event.data.questions ?? [],
        plan: event.data.plan ?? null,
        response_schema: event.data.response_schema ?? {},
        resolved: prev.resolvedInterruptIds.includes(event.data.interrupt_id),
      }
      return next
    }
    case 'interrupt.resolved': {
      const resolvedIds = prev.resolvedInterruptIds.includes(event.data.interrupt_id)
        ? prev.resolvedInterruptIds
        : [...prev.resolvedInterruptIds, event.data.interrupt_id]
      next.resolvedInterruptIds = resolvedIds
      if (prev.activeInterrupt?.interrupt_id === event.data.interrupt_id) {
        next.activeInterrupt = { ...prev.activeInterrupt, resolved: true }
      }
      return next
    }
    case 'artifact.updated': {
      if (event.data.artifact === 'plan') {
        next.plan = event.data.data as unknown as SearchPlan
      } else if (event.data.artifact === 'stats') {
        next.stats = event.data.data as unknown as MarketStats
      } else if (event.data.artifact === 'brief') {
        next.brief = event.data.data as unknown as MarketBrief
      }
      return next
    }
    case 'brief.ready': {
      next.briefUrl = event.data.brief_url
      next.briefSummary = event.data.summary
      return next
    }
    case 'warning': {
      next.warnings = [...prev.warnings, event.data]
      return next
    }
    case 'error': {
      next.errors = [...prev.errors, event.data]
      return next
    }
    case 'usage': {
      next.usage = event.data
      return next
    }
    case 'run.completed': {
      next.status = event.data.status
      next.durationMs = event.data.duration_ms
      next.isStreamingText = false
      return next
    }
    default:
      return next
  }
}

export function reduceEventsToRunView(
  runId: string,
  events: StreamEvent[],
  initialStatus: RunStatus = 'queued',
  pendingInterrupt?: PendingInterrupt | null,
): RunViewState {
  let state = createEmptyRunView(runId, initialStatus)
  for (const ev of events) {
    state = applyRunEvent(state, ev)
  }
  if (pendingInterrupt && pendingInterrupt.status === 'pending' && !state.activeInterrupt) {
    const payload = pendingInterrupt.payload ?? {}
    state.activeInterrupt = {
      interrupt_id: pendingInterrupt.id,
      kind: pendingInterrupt.node === 'approve_plan' ? 'approve_plan' : 'clarify',
      questions: Array.isArray(payload.questions) ? (payload.questions as string[]) : [],
      plan: (payload.plan as Record<string, unknown> | undefined) ?? null,
      response_schema: pendingInterrupt.response_schema ?? {},
      resolved: false,
    }
    state.status = 'awaiting_input'
  }
  return state
}
