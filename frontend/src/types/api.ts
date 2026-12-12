export type RemoteMode = 'any' | 'remote' | 'hybrid' | 'onsite'

export type RunStatus =
  | 'queued'
  | 'running'
  | 'awaiting_input'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'interrupted'

export interface HiringRequest {
  role: string
  location: string
  seniority?: string | null
  remote: RemoteMode
  currency?: string | null
  notes?: string | null
}

export interface ChatRunPayload {
  message: string
  options?: {
    seniority?: string | null
    remote?: RemoteMode
    currency?: string | null
    notes?: string | null
  }
}

export type RunInputPayload = HiringRequest | ChatRunPayload

export interface ApiErrorEnvelope {
  error: {
    code: string
    message: string
    retryable: boolean
    request_id: string
  }
}

export interface ReadyStatus {
  status: string
  database?: string
  agent_mode?: string
  allow_client_keys?: boolean
}

export interface UserProfile {
  user_id: string
  is_anonymous: boolean
  role: string
  daily_run_limit: number
  daily_runs_used: number
  daily_runs_remaining: number
}

export interface ConversationSummary {
  id: string
  user_id: string
  title: string
  archived: boolean
  created_at: string
  updated_at: string
}

export interface MessagePart {
  type: string
  text?: string
  request?: HiringRequest
  interrupt_id?: string
  kind?: string
  payload?: Record<string, unknown>
  summary?: string
  brief_url?: string
  [key: string]: unknown
}

export interface MessageRecord {
  id: string
  conversation_id: string
  run_id: string | null
  role: 'user' | 'assistant'
  parts: MessagePart[]
  position: number
  created_at: string
}

export interface PendingInterrupt {
  id: string
  run_id: string
  node: string
  payload: Record<string, unknown>
  response_schema: Record<string, unknown>
  status: 'pending' | 'resolved' | 'expired'
  created_at: string
  resolved_at?: string | null
}

export interface RunUsage {
  tokens_in?: number
  tokens_out?: number
  api_calls?: number
  cost_estimate?: number | null
}

export interface RunSummary {
  id: string
  conversation_id: string
  status: RunStatus
  request: RunInputPayload
  usage?: RunUsage
  error?: { code?: string; message?: string } | null
  pending_interrupt?: PendingInterrupt | null
  created_at?: string
  started_at?: string | null
  finished_at?: string | null
}

export interface ConversationDetail {
  conversation: ConversationSummary
  messages: MessageRecord[]
  runs: RunSummary[]
}

export interface MarketStats {
  total_fetched: number
  total_relevant: number
  disclosed_salary_count: number
  disclosure_share: number
  salary_median: number | null
  salary_q1: number | null
  salary_q3: number | null
  currency: string
  top_skills: Array<[string, number]>
  top_employers: Array<[string, number]>
  top_titles: Array<[string, number]>
  median_age_days: number | null
  batches_total: number
  batches_succeeded: number
  batches_failed: number
  outliers_trimmed: number
  salary_converted_share: number
  salary_assumptions: string[]
  relevant_ids: string[]
  salary_evidence_ids: string[]
  skill_evidence_ids: Record<string, string[]>
}

export type ConfidenceLevel = 'High' | 'Medium' | 'Low'
export type HiringOutlook = 'Favourable' | 'Competitive' | 'Hard to fill'

export interface Insight {
  topic: string
  claim: string
  confidence: ConfidenceLevel
  n_postings: number
  evidence_ids: string[]
}

export interface Recommendation {
  target_title: string
  salary_band: string
  top_skills: string[]
}

export interface EvidenceItem {
  id: string
  title: string
  company: string
  location: string
  url: string
}

export interface MarketBrief {
  summary: string
  insights: Insight[]
  recommendations: Recommendation[]
  outlook: HiringOutlook
  outlook_reason: string
  run_notes: string[]
  evidence_index: Record<string, EvidenceItem>
  attribution: string
}

export interface PostingEvidenceRow {
  run_id: string
  posting_id: string
  title: string
  company: string
  location: string
  salary_min: number | null
  salary_max: number | null
  currency: string | null
  salary_is_predicted: boolean
  posted_at: string | null
  url: string
  snippet: string
  fingerprint: string
  relevant: boolean
  relevance_score: number
  extraction?: Record<string, unknown>
}

export interface ToolMetadata {
  name: string
  label: string
  icon: string
  description: string
  arg_schema: Record<string, unknown>
}

export interface NodeMetadata {
  node: string
  label: string
  index: number
  user_visible: boolean
}

export interface ToolsRegistryResponse {
  tools: ToolMetadata[]
  nodes: NodeMetadata[]
}

export interface SearchPlan {
  title_variants: string[]
  secondary_variants: string[]
  broad_variants: string[]
  country: string
  location: string
  max_days_old: number
  target_count: number
  approved: boolean
}

export interface StreamEventBase<T extends string, D> {
  seq: number
  run_id: string
  ts: string
  type: T
  data: D
}

export type StreamEvent =
  | StreamEventBase<'run.status', { status: RunStatus; reason?: string | null }>
  | StreamEventBase<'step.started', { node: string; label: string; index: number }>
  | StreamEventBase<
      'step.completed',
      { node: string; label: string; index: number; summary?: string | null; duration_ms?: number | null }
    >
  | StreamEventBase<'status.text', { text: string; node: string }>
  | StreamEventBase<'message.started', { message_id: string; channel: string }>
  | StreamEventBase<'message.delta', { message_id: string; channel: string; delta: string }>
  | StreamEventBase<'message.completed', { message_id: string; channel: string; text: string }>
  | StreamEventBase<
      'tool.call.started',
      { tool_call_id: string; name: string; label: string; args: Record<string, unknown>; node: string }
    >
  | StreamEventBase<
      'tool.call.progress',
      {
        tool_call_id: string
        kind: 'page_fetched' | 'retry' | 'rate_limit_wait' | 'cache_hit' | 'circuit_open'
        detail: Record<string, unknown>
      }
    >
  | StreamEventBase<
      'tool.call.completed',
      {
        tool_call_id: string
        duration_ms: number
        attempts: number
        result_summary: Record<string, unknown>
        artifact_ref?: string | null
      }
    >
  | StreamEventBase<
      'tool.call.failed',
      {
        tool_call_id: string
        error_code: string
        message: string
        retryable: boolean
        attempts: number
      }
    >
  | StreamEventBase<
      'batch.progress',
      { stage: string; done: number; total: number; failed: number; item_label?: string | null }
    >
  | StreamEventBase<'search.broadened', { retry_number: number; change: string }>
  | StreamEventBase<
      'interrupt.requested',
      {
        interrupt_id: string
        kind: 'clarify' | 'approve_plan'
        questions: string[]
        plan: Record<string, unknown> | null
        response_schema: Record<string, unknown>
      }
    >
  | StreamEventBase<'interrupt.resolved', { interrupt_id: string }>
  | StreamEventBase<
      'artifact.updated',
      { artifact: 'stats' | 'brief' | 'plan'; version: number; data: Record<string, unknown> }
    >
  | StreamEventBase<'brief.ready', { brief_url: string; summary: string }>
  | StreamEventBase<'warning', { code: string; message: string; node: string }>
  | StreamEventBase<'error', { code: string; user_message: string; retryable: boolean }>
  | StreamEventBase<'usage', { tokens_in: number; tokens_out: number; api_calls: number; cost_estimate?: number | null }>
  | StreamEventBase<'run.completed', { status: RunStatus; duration_ms: number }>
