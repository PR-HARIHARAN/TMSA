import { describe, expect, it } from 'vitest'
import { applyRunEvent, createEmptyRunView, reduceEventsToRunView } from '../lib/runReducer'
import type { StreamEvent } from '../types/api'

const RUN_ID = '11111111-1111-1111-1111-111111111111'
const TS = '2026-12-12T10:15:03.412Z'

describe('runReducer', () => {
  it('folds steps, tool retries, batch progress, interrupt lock, stats, and brief without duplicate seq', () => {
    const events: StreamEvent[] = [
      { seq: 1, run_id: RUN_ID, ts: TS, type: 'run.status', data: { status: 'running' } },
      { seq: 2, run_id: RUN_ID, ts: TS, type: 'step.started', data: { node: 'fetch_postings', label: 'Fetching job postings', index: 4 } },
      {
        seq: 3,
        run_id: RUN_ID,
        ts: TS,
        type: 'tool.call.started',
        data: {
          tool_call_id: 'tc-1',
          name: 'search_jobs',
          label: 'Adzuna Job Search',
          args: { what: 'Data Analyst', app_key: '[REDACTED]' },
          node: 'fetch_postings',
        },
      },
      {
        seq: 4,
        run_id: RUN_ID,
        ts: TS,
        type: 'tool.call.progress',
        data: { tool_call_id: 'tc-1', kind: 'rate_limit_wait', detail: { wait_seconds: 0.5 } },
      },
      {
        seq: 5,
        run_id: RUN_ID,
        ts: TS,
        type: 'tool.call.completed',
        data: {
          tool_call_id: 'tc-1',
          duration_ms: 420,
          attempts: 2,
          result_summary: { returned: 50, total_count: 140 },
          artifact_ref: `/api/runs/${RUN_ID}/postings`,
        },
      },
      {
        seq: 6,
        run_id: RUN_ID,
        ts: TS,
        type: 'batch.progress',
        data: { stage: 'analyse_batch', done: 2, total: 3, failed: 0, item_label: 'Batch 2 of 3' },
      },
      {
        seq: 7,
        run_id: RUN_ID,
        ts: TS,
        type: 'interrupt.requested',
        data: {
          interrupt_id: 'int-1',
          kind: 'clarify',
          questions: ['Which city in Texas?'],
          plan: null,
          response_schema: {},
        },
      },
      { seq: 8, run_id: RUN_ID, ts: TS, type: 'interrupt.resolved', data: { interrupt_id: 'int-1' } },
      { seq: 9, run_id: RUN_ID, ts: TS, type: 'message.delta', data: { message_id: 'm1', channel: 'assistant', delta: 'Summary ' } },
      { seq: 10, run_id: RUN_ID, ts: TS, type: 'message.completed', data: { message_id: 'm1', channel: 'assistant', text: 'Summary complete.' } },
      { seq: 11, run_id: RUN_ID, ts: TS, type: 'run.completed', data: { status: 'completed', duration_ms: 1500 } },
    ]

    let view = reduceEventsToRunView(RUN_ID, events)
    // Re-applying duplicate seq should be ignored
    view = applyRunEvent(view, events[8])

    expect(view.lastSeq).toBe(11)
    expect(view.status).toBe('completed')
    expect(view.toolCalls[0].attempts).toBe(2)
    expect(view.toolCalls[0].progress[0].kind).toBe('rate_limit_wait')
    expect(view.batchProgress?.done).toBe(2)
    expect(view.activeInterrupt?.resolved).toBe(true)
    expect(view.assistantText).toBe('Summary complete.')
    expect(view.durationMs).toBe(1500)
  })

  it('creates an empty run view with expected defaults', () => {
    const empty = createEmptyRunView(RUN_ID)
    expect(empty.runId).toBe(RUN_ID)
    expect(empty.status).toBe('queued')
    expect(empty.lastSeq).toBe(0)
  })
})
