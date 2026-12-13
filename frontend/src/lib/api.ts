import type {
  ApiErrorEnvelope,
  ConversationDetail,
  ConversationSummary,
  HiringRequest,
  MarketBrief,
  MarketStats,
  PostingEvidenceRow,
  ReadyStatus,
  RunSummary,
  StreamEvent,
  ToolsRegistryResponse,
  UserProfile,
} from '../types/api'
import { getClientId } from './client'
import { getApiCredentials } from './credentials'

const RAW_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim() ?? ''
export const API_BASE_URL = RAW_BASE.replace(/\/+$/, '')

export class BackendApiError extends Error {
  status: number
  code: string
  retryable: boolean
  requestId: string

  constructor(status: number, code: string, message: string, retryable = false, requestId = '') {
    super(message)
    this.name = 'BackendApiError'
    this.status = status
    this.code = code
    this.retryable = retryable
    this.requestId = requestId
  }
}

export function buildApiUrl(path: string): string {
  if (path.startsWith('http://') || path.startsWith('https://')) {
    return path
  }
  const normalized = path.startsWith('/') ? path : `/${path}`
  return `${API_BASE_URL}${normalized}`
}

async function parseErrorResponse(res: Response): Promise<BackendApiError> {
  try {
    const body = (await res.json()) as Partial<ApiErrorEnvelope>
    if (body?.error) {
      return new BackendApiError(
        res.status,
        body.error.code ?? 'http_error',
        body.error.message ?? res.statusText,
        Boolean(body.error.retryable),
        body.error.request_id ?? '',
      )
    }
  } catch {
    // Non-JSON error body
  }
  return new BackendApiError(res.status, 'http_error', res.statusText || `HTTP ${res.status}`, res.status >= 500)
}

function buildCredentialHeaders(): Record<string, string> {
  const creds = getApiCredentials()
  const headers: Record<string, string> = {}
  if (creds.groqApiKey) headers['X-Groq-API-Key'] = creds.groqApiKey
  if (creds.extraGroqApiKeys) headers['X-Groq-API-Keys'] = creds.extraGroqApiKeys
  if (creds.adzunaAppId) headers['X-Adzuna-App-ID'] = creds.adzunaAppId
  if (creds.adzunaAppKey) headers['X-Adzuna-App-Key'] = creds.adzunaAppKey
  return headers
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('X-Client-ID', getClientId())
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch(buildApiUrl(path), { ...init, headers })
  if (!res.ok) {
    throw await parseErrorResponse(res)
  }
  if (res.status === 204) {
    return undefined as T
  }
  return (await res.json()) as T
}

export const api = {
  getReadyz(): Promise<ReadyStatus> {
    return requestJson<ReadyStatus>('/readyz')
  },

  getMe(): Promise<UserProfile> {
    return requestJson<UserProfile>('/api/me')
  },

  listConversations(
    cursor?: string | null,
    limit = 20,
  ): Promise<{ items: ConversationSummary[]; next_cursor: string | null }> {
    const params = new URLSearchParams({ limit: String(limit) })
    if (cursor) {
      params.set('cursor', cursor)
    }
    return requestJson(`/api/conversations?${params.toString()}`)
  },

  createConversation(payload: {
    role?: string
    location?: string
    message?: string
    title?: string
  }): Promise<ConversationSummary> {
    return requestJson<ConversationSummary>('/api/conversations', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  getConversation(conversationId: string): Promise<ConversationDetail> {
    return requestJson<ConversationDetail>(`/api/conversations/${conversationId}`)
  },

  patchConversation(
    conversationId: string,
    payload: { title?: string; archived?: boolean },
  ): Promise<ConversationSummary> {
    return requestJson<ConversationSummary>(`/api/conversations/${conversationId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  deleteConversation(conversationId: string): Promise<void> {
    return requestJson<void>(`/api/conversations/${conversationId}`, {
      method: 'DELETE',
    })
  },

  createRun(
    conversationId: string,
    payload: { message?: string; options?: Record<string, unknown>; request?: HiringRequest },
    idempotencyKey: string,
  ): Promise<{ run_id: string; status: string; stream_url: string }> {
    return requestJson(`/api/conversations/${conversationId}/runs`, {
      method: 'POST',
      headers: buildCredentialHeaders(),
      body: JSON.stringify({ ...payload, idempotency_key: idempotencyKey }),
    })
  },

  getRun(runId: string): Promise<RunSummary> {
    return requestJson<RunSummary>(`/api/runs/${runId}`)
  },

  listRunEvents(
    runId: string,
    afterSeq = 0,
    limit = 200,
  ): Promise<{ run_id: string; items: StreamEvent[] }> {
    return requestJson(`/api/runs/${runId}/events?after_seq=${afterSeq}&limit=${limit}`)
  },

  resumeRun(
    runId: string,
    interruptId: string,
    value: Record<string, unknown>,
  ): Promise<Record<string, unknown>> {
    return requestJson(`/api/runs/${runId}/resume`, {
      method: 'POST',
      headers: buildCredentialHeaders(),
      body: JSON.stringify({ interrupt_id: interruptId, value }),
    })
  },

  cancelRun(runId: string): Promise<{ run_id: string; status: string }> {
    return requestJson(`/api/runs/${runId}/cancel`, { method: 'POST' })
  },

  retryRun(
    runId: string,
    idempotencyKey: string,
  ): Promise<{ run_id: string; status: string; parent_run_id: string; stream_url: string }> {
    return requestJson(`/api/runs/${runId}/retry`, {
      method: 'POST',
      headers: buildCredentialHeaders(),
      body: JSON.stringify({ idempotency_key: idempotencyKey }),
    })
  },

  getBriefJson(runId: string): Promise<{ brief: MarketBrief; stats: MarketStats }> {
    return requestJson(`/api/runs/${runId}/brief?format=json`)
  },

  async getBriefMarkdown(runId: string): Promise<string> {
    const res = await fetch(buildApiUrl(`/api/runs/${runId}/brief?format=md`), {
      headers: { 'X-Client-ID': getClientId() },
    })
    if (!res.ok) {
      throw await parseErrorResponse(res)
    }
    return res.text()
  },

  listPostings(
    runId: string,
    options: { relevant?: boolean | null; cursor?: string | null; limit?: number } = {},
  ): Promise<{ run_id: string; items: PostingEvidenceRow[]; next_cursor: string | null }> {
    const params = new URLSearchParams({ limit: String(options.limit ?? 50) })
    if (typeof options.relevant === 'boolean') {
      params.set('relevant', String(options.relevant))
    }
    if (options.cursor) {
      params.set('cursor', options.cursor)
    }
    return requestJson(`/api/runs/${runId}/postings?${params.toString()}`)
  },

  getToolsRegistry(): Promise<ToolsRegistryResponse> {
    return requestJson<ToolsRegistryResponse>('/api/tools')
  },
}
