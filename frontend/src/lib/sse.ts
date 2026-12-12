import type { StreamEvent } from '../types/api'
import { buildApiUrl } from './api'
import { getClientId } from './client'

export interface StreamRunOptions {
  runId: string
  afterSeq: number
  signal: AbortSignal
  onEvent: (event: StreamEvent) => void
  onOpen?: () => void
  onError?: (err: Error) => void
}

function parseSseBlock(rawBlock: string): StreamEvent | null {
  const lines = rawBlock.split(/\r?\n/)
  const dataLines: string[] = []
  let isCommentOnly = true

  for (const line of lines) {
    if (!line) {
      continue
    }
    if (line.startsWith(':')) {
      continue
    }
    isCommentOnly = false
    if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).trimStart())
    }
  }

  if (isCommentOnly || dataLines.length === 0) {
    return null
  }

  const payloadText = dataLines.join('\n')
  return JSON.parse(payloadText) as StreamEvent
}

export async function streamRunEvents({
  runId,
  afterSeq,
  signal,
  onEvent,
  onOpen,
  onError,
}: StreamRunOptions): Promise<void> {
  let cursorSeq = Math.max(0, afterSeq)
  let reconnectAttempts = 0
  const maxReconnects = 4

  while (!signal.aborted) {
    try {
      const headers = new Headers({
        Accept: 'text/event-stream',
        'X-Client-ID': getClientId(),
      })
      if (cursorSeq > 0) {
        headers.set('Last-Event-ID', String(cursorSeq))
      }

      const url = buildApiUrl(`/api/runs/${runId}/stream?after_seq=${cursorSeq}`)
      const response = await fetch(url, { headers, signal })
      if (!response.ok) {
        throw new Error(`Stream request failed (${response.status})`)
      }
      if (!response.body) {
        throw new Error('SSE stream body missing')
      }

      reconnectAttempts = 0
      onOpen?.()

      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let sawStopEvent = false

      while (!signal.aborted) {
        const { done, value } = await reader.read()
        if (done) {
          break
        }
        buffer += decoder.decode(value, { stream: true })
        const parts = buffer.split(/\r?\n\r?\n/)
        buffer = parts.pop() ?? ''

        for (const block of parts) {
          const parsed = parseSseBlock(block)
          if (!parsed) {
            continue
          }
          if (parsed.seq <= cursorSeq) {
            continue
          }
          cursorSeq = parsed.seq
          onEvent(parsed)

          if (
            parsed.type === 'run.completed' ||
            parsed.type === 'interrupt.requested' ||
            (parsed.type === 'run.status' &&
              ['awaiting_input', 'completed', 'failed', 'cancelled', 'interrupted'].includes(
                parsed.data.status,
              ))
          ) {
            sawStopEvent = true
          }
        }
      }

      if (buffer.trim()) {
        const parsed = parseSseBlock(buffer)
        if (parsed && parsed.seq > cursorSeq) {
          cursorSeq = parsed.seq
          onEvent(parsed)
          if (parsed.type === 'run.completed' || parsed.type === 'interrupt.requested') {
            sawStopEvent = true
          }
        }
      }

      if (sawStopEvent || signal.aborted) {
        return
      }
      // Server closed cleanly without terminal event; allow bounded reconnect
      reconnectAttempts += 1
      if (reconnectAttempts > maxReconnects) {
        return
      }
      await new Promise((resolve) => setTimeout(resolve, Math.min(1000 * reconnectAttempts, 3000)))
    } catch (err) {
      if (signal.aborted) {
        return
      }
      reconnectAttempts += 1
      if (reconnectAttempts > maxReconnects) {
        onError?.(err instanceof Error ? err : new Error(String(err)))
        return
      }
      await new Promise((resolve) => setTimeout(resolve, Math.min(1000 * reconnectAttempts, 3000)))
    }
  }
}
