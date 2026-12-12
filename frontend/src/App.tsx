import { KeyRound, PanelLeft, ShieldAlert } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ApiKeysModal } from './components/ApiKeysModal'
import { ErrorBoundary } from './components/ErrorBoundary'
import { EvidenceModal } from './components/EvidenceModal'
import { RunCard } from './components/RunCard'
import { SearchComposer } from './components/SearchComposer'
import { Sidebar } from './components/Sidebar'
import { ToolsDrawer } from './components/ToolsDrawer'
import { api } from './lib/api'
import { getApiCredentials, hasAllApiCredentials, type ApiCredentials } from './lib/credentials'
import {
  applyRunEvent,
  createEmptyRunView,
  reduceEventsToRunView,
  type RunViewState,
} from './lib/runReducer'
import { streamRunEvents } from './lib/sse'
import type {
  ChatRunPayload,
  ConversationSummary,
  NodeMetadata,
  ReadyStatus,
  RunSummary,
  ToolMetadata,
  UserProfile,
} from './types/api'

function saveBlobDownload(content: string, filename: string, mimeType: string) {
  const blob = new Blob([content], { type: mimeType })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

export function App() {
  const [sidebarOpen, setSidebarOpen] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 1024 : true,
  )
  const [toolsOpen, setToolsOpen] = useState(false)
  const [credentials, setCredentials] = useState<ApiCredentials>(() => getApiCredentials())
  const [keysModalOpen, setKeysModalOpen] = useState(() => !hasAllApiCredentials())
  const [evidenceTarget, setEvidenceTarget] = useState<{
    runId: string
    postingId?: string
  } | null>(null)

  const [readyStatus, setReadyStatus] = useState<ReadyStatus | null>(null)
  const [profile, setProfile] = useState<UserProfile | null>(null)
  const [toolsList, setToolsList] = useState<ToolMetadata[]>([])
  const [nodesList, setNodesList] = useState<NodeMetadata[]>([])

  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [loadingMoreConvs, setLoadingMoreConvs] = useState(false)
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null)

  const [runsOrder, setRunsOrder] = useState<RunSummary[]>([])
  const [runViews, setRunViews] = useState<Record<string, RunViewState>>({})
  const [streamingRunIds, setStreamingRunIds] = useState<Record<string, boolean>>({})
  const [bannerError, setBannerError] = useState<string | null>(null)

  const streamAbortRef = useRef<Record<string, AbortController>>({})

  const toolRegistryMap = useMemo(() => {
    const map: Record<string, ToolMetadata> = {}
    for (const tool of toolsList) {
      map[tool.name] = tool
    }
    return map
  }, [toolsList])

  const stopAllStreams = useCallback(() => {
    for (const ctrl of Object.values(streamAbortRef.current)) {
      ctrl.abort()
    }
    streamAbortRef.current = {}
    setStreamingRunIds({})
  }, [])

  useEffect(() => {
    return () => {
      stopAllStreams()
    }
  }, [stopAllStreams])

  const startRunStream = useCallback((runId: string, afterSeq: number) => {
    streamAbortRef.current[runId]?.abort()
    const ctrl = new AbortController()
    streamAbortRef.current[runId] = ctrl
    setStreamingRunIds((prev) => ({ ...prev, [runId]: true }))

    void streamRunEvents({
      runId,
      afterSeq,
      signal: ctrl.signal,
      onEvent: (event) => {
        setRunViews((prev) => {
          const current = prev[runId] ?? createEmptyRunView(runId)
          return { ...prev, [runId]: applyRunEvent(current, event) }
        })
        if (event.type === 'brief.ready') {
          void api
            .getBriefJson(runId)
            .then(({ brief, stats }) => {
              setRunViews((prev) => {
                const cur = prev[runId]
                if (!cur || cur.brief) return prev
                return { ...prev, [runId]: { ...cur, brief, stats } }
              })
            })
            .catch(() => {
              // Brief already delivered via artifact.updated or fetched on demand
            })
        }
      },
      onError: (err) => {
        setBannerError(`Stream interrupted: ${err.message}`)
      },
    }).finally(() => {
      if (streamAbortRef.current[runId] === ctrl) {
        delete streamAbortRef.current[runId]
      }
      setStreamingRunIds((prev) => {
        const next = { ...prev }
        delete next[runId]
        return next
      })
      void api.getMe().then(setProfile).catch(() => {})
    })
  }, [])

  const selectConversation = useCallback(
    async (conversationId: string) => {
      stopAllStreams()
      setActiveConversationId(conversationId)
      const url = new URL(window.location.href)
      url.searchParams.set('c', conversationId)
      window.history.replaceState({}, '', url.toString())

      try {
        const detail = await api.getConversation(conversationId)
        setRunsOrder(detail.runs)

        const hydrated: Record<string, RunViewState> = {}
        const toStream: Array<{ runId: string; afterSeq: number }> = []

        await Promise.all(
          detail.runs.map(async (run) => {
            const [runDetail, eventsResp] = await Promise.all([
              api.getRun(run.id),
              api.listRunEvents(run.id, 0, 500),
            ])
            let view = reduceEventsToRunView(
              run.id,
              eventsResp.items,
              runDetail.status,
              runDetail.pending_interrupt,
            )
            if (runDetail.usage && !view.usage) {
              view = { ...view, usage: runDetail.usage }
            }
            const hasBriefEvent = eventsResp.items.some((e) => e.type === 'brief.ready')
            if (runDetail.status === 'completed' && !view.brief && hasBriefEvent) {
              try {
                const briefData = await api.getBriefJson(run.id)
                view = { ...view, brief: briefData.brief, stats: briefData.stats }
              } catch {
                // No brief generated (e.g., general chat turn or failed run)
              }
            }
            hydrated[run.id] = view
            if (runDetail.status === 'queued' || runDetail.status === 'running') {
              toStream.push({ runId: run.id, afterSeq: view.lastSeq })
            }
          }),
        )

        setRunViews(hydrated)
        for (const item of toStream) {
          startRunStream(item.runId, item.afterSeq)
        }
        setBannerError(null)
      } catch (err) {
        setBannerError(err instanceof Error ? err.message : 'Failed to load conversation')
      }
    },
    [startRunStream, stopAllStreams],
  )

  useEffect(() => {
    let active = true
    api
      .getReadyz()
      .then((res) => {
        if (active) setReadyStatus(res)
      })
      .catch(() => {
        if (active) setReadyStatus({ status: 'unavailable' })
      })

    Promise.all([api.getMe(), api.listConversations(), api.getToolsRegistry()])
      .then(async ([me, convs, registry]) => {
        if (!active) return
        setProfile(me)
        setConversations(convs.items)
        setNextCursor(convs.next_cursor)
        setToolsList(registry.tools)
        setNodesList(registry.nodes)
        setBannerError(null)
        const initialConvId = new URLSearchParams(window.location.search).get('c')
        if (initialConvId) {
          await selectConversation(initialConvId)
        }
      })
      .catch((err) => {
        if (active) {
          setBannerError(err instanceof Error ? err.message : 'Unable to connect to backend API')
        }
      })

    return () => {
      active = false
    }
  }, [selectConversation])

  const handleNewSearch = () => {
    stopAllStreams()
    setActiveConversationId(null)
    setRunsOrder([])
    setRunViews({})
    const url = new URL(window.location.href)
    url.searchParams.delete('c')
    window.history.replaceState({}, '', url.toString())
  }

  const handleCreateRun = async (payload: ChatRunPayload) => {
    if (!hasAllApiCredentials(credentials)) {
      setKeysModalOpen(true)
      throw new Error('Please configure your Groq and Adzuna API keys first.')
    }
    let convId = activeConversationId
    if (!convId) {
      const created = await api.createConversation({ message: payload.message })
      convId = created.id
      setConversations((prev) => [created, ...prev])
      setActiveConversationId(convId)
      const url = new URL(window.location.href)
      url.searchParams.set('c', convId)
      window.history.replaceState({}, '', url.toString())
    }

    const idempotencyKey =
      typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : `run-${Date.now()}-${Math.random().toString(16).slice(2)}`

    const createdRun = await api.createRun(
      convId,
      { message: payload.message, options: payload.options },
      idempotencyKey,
    )
    const runSummary: RunSummary = {
      id: createdRun.run_id,
      conversation_id: convId,
      status: 'queued',
      request: payload,
    }

    setRunsOrder((prev) => [...prev, runSummary])
    setRunViews((prev) => ({
      ...prev,
      [createdRun.run_id]: createEmptyRunView(createdRun.run_id, 'queued'),
    }))
    startRunStream(createdRun.run_id, 0)
  }

  const handleResumeRun = async (
    runId: string,
    interruptId: string,
    value: Record<string, unknown>,
  ) => {
    const afterSeq = runViews[runId]?.lastSeq ?? 0
    await api.resumeRun(runId, interruptId, value)
    setRunViews((prev) => {
      const current = prev[runId]
      if (!current) return prev
      return {
        ...prev,
        [runId]: {
          ...current,
          status: 'running',
          activeInterrupt: current.activeInterrupt
            ? { ...current.activeInterrupt, resolved: true }
            : null,
        },
      }
    })
    startRunStream(runId, afterSeq)
  }

  const handleCancelRun = async (runId: string) => {
    await api.cancelRun(runId)
  }

  const handleRetryRun = async (runId: string) => {
    const original = runsOrder.find((r) => r.id === runId)
    if (!original) return
    const key =
      typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : `retry-${Date.now()}`
    const retried = await api.retryRun(runId, key)
    const newRun: RunSummary = {
      id: retried.run_id,
      conversation_id: original.conversation_id,
      status: 'queued',
      request: original.request,
    }
    setRunsOrder((prev) => [...prev, newRun])
    setRunViews((prev) => ({
      ...prev,
      [retried.run_id]: createEmptyRunView(retried.run_id, 'queued'),
    }))
    startRunStream(retried.run_id, 0)
  }

  const handleDownloadJson = async (runId: string) => {
    const data = await api.getBriefJson(runId)
    saveBlobDownload(JSON.stringify(data, null, 2), `brief-${runId}.json`, 'application/json')
  }

  const handleDownloadMarkdown = async (runId: string) => {
    const md = await api.getBriefMarkdown(runId)
    saveBlobDownload(md, `brief-${runId}.md`, 'text/markdown;charset=utf-8')
  }

  const handleCopyMarkdown = async (runId: string) => {
    const md = await api.getBriefMarkdown(runId)
    await navigator.clipboard.writeText(md)
  }

  const handleRenameConversation = async (id: string, title: string) => {
    const updated = await api.patchConversation(id, { title })
    setConversations((prev) => prev.map((c) => (c.id === id ? updated : c)))
  }

  const handleArchiveConversation = async (id: string) => {
    await api.patchConversation(id, { archived: true })
    setConversations((prev) => prev.filter((c) => c.id !== id))
    if (activeConversationId === id) handleNewSearch()
  }

  const handleDeleteConversation = async (id: string) => {
    await api.deleteConversation(id)
    setConversations((prev) => prev.filter((c) => c.id !== id))
    if (activeConversationId === id) handleNewSearch()
  }

  const handleLoadMoreConversations = async () => {
    if (!nextCursor) return
    setLoadingMoreConvs(true)
    try {
      const res = await api.listConversations(nextCursor)
      setConversations((prev) => [...prev, ...res.items])
      setNextCursor(res.next_cursor)
    } finally {
      setLoadingMoreConvs(false)
    }
  }

  const isEmptyWorkspace = runsOrder.length === 0

  return (
    <div className="flex h-screen overflow-hidden bg-[hsl(var(--fg-invert))] text-[hsl(var(--fg-primary))]">
      <Sidebar
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        conversations={conversations}
        activeConversationId={activeConversationId}
        nextCursor={nextCursor}
        loadingMore={loadingMoreConvs}
        onNewSearch={handleNewSearch}
        onSelectConversation={(id) => void selectConversation(id)}
        onRenameConversation={handleRenameConversation}
        onArchiveConversation={handleArchiveConversation}
        onDeleteConversation={handleDeleteConversation}
        onLoadMore={handleLoadMoreConversations}
        onOpenTools={() => setToolsOpen(true)}
        profile={profile}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Minimal Grok top chrome */}
        <header className="flex h-13 shrink-0 items-center justify-between border-b rule-subtle px-4">
          <div className="flex items-center gap-2.5">
            {!sidebarOpen && (
              <button
                type="button"
                onClick={() => setSidebarOpen(true)}
                aria-label="Open sidebar"
                className="rounded-lg p-1.5 text-[hsl(var(--fg-secondary))] hover:bg-[hsl(var(--surface-l1))] hover:text-[hsl(var(--fg-primary))]"
              >
                <PanelLeft className="h-4 w-4" />
              </button>
            )}
            <span className="text-[14px] font-medium text-[hsl(var(--fg-primary))]">
              Talent Market Scout
            </span>
            {readyStatus?.agent_mode && (
              <span className="rounded-full border rule-hairline bg-[hsl(var(--surface-l1))] px-2 py-0.5 font-mono text-[11px] text-[hsl(var(--fg-secondary))]">
                {readyStatus.agent_mode}
              </span>
            )}
          </div>

          <button
            type="button"
            onClick={() => setKeysModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-full border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-1 text-[12px] font-medium text-[hsl(var(--fg-primary))] transition hover:bg-[hsl(var(--surface-l2))]"
          >
            <KeyRound className="h-3.5 w-3.5" />
            <span>{hasAllApiCredentials(credentials) ? 'API Keys' : 'Set API Keys'}</span>
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                hasAllApiCredentials(credentials)
                  ? 'bg-[hsl(var(--fg-success))]'
                  : 'bg-[hsl(var(--fg-warning))]'
              }`}
              aria-hidden="true"
            />
          </button>
        </header>

        {bannerError && (
          <div
            role="alert"
            className="flex items-center justify-between border-b rule-hairline bg-[var(--bg-warning)] px-4 py-2 text-[13px] text-[hsl(var(--fg-warning))]"
          >
            <span className="flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 shrink-0" />
              {bannerError}
            </span>
            <button
              type="button"
              onClick={() => setBannerError(null)}
              className="text-[12px] font-medium underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Main Workspace */}
        <main className="flex-1 overflow-y-auto">
          {isEmptyWorkspace ? (
            <div className="mx-auto flex min-h-full max-w-[1440px] flex-col items-center justify-center px-4 py-12">
              <div className="mb-8 text-center">
                <div className="mx-auto mb-4 flex h-11 w-11 items-center justify-center rounded-xl bg-[hsl(var(--surface-invert))] text-[16px] font-semibold text-[hsl(var(--fg-invert))]">
                  TS
                </div>
                <h1 className="text-[28px] font-semibold tracking-tight text-[hsl(var(--fg-primary))] sm:text-[34px]">
                  Talent Market Scout
                </h1>
                <p className="mt-2 text-[15px] text-[hsl(var(--fg-secondary))]">
                  Evidence-backed hiring demand, pay bands, skills, and outlook from live postings.
                </p>
              </div>

              <SearchComposer variant="hero" onSubmit={handleCreateRun} />

              <p className="mt-8 text-center text-[12px] text-[hsl(var(--fg-tertiary))]">
                All statistics are deterministically computed in Python from verified postings.
              </p>
            </div>
          ) : (
            <div className="mx-auto max-w-[880px] space-y-10 px-4 py-6 pb-10">
              {runsOrder.map((run) => (
                <ErrorBoundary key={run.id}>
                  <RunCard
                    request={run.request}
                    run={runViews[run.id] ?? createEmptyRunView(run.id, run.status)}
                    toolRegistry={toolRegistryMap}
                    isStreaming={Boolean(streamingRunIds[run.id])}
                    onCancel={handleCancelRun}
                    onRetry={handleRetryRun}
                    onResume={handleResumeRun}
                    onDownloadJson={handleDownloadJson}
                    onDownloadMarkdown={handleDownloadMarkdown}
                    onCopyMarkdown={handleCopyMarkdown}
                    onOpenEvidence={(runId, postingId) => setEvidenceTarget({ runId, postingId })}
                  />
                </ErrorBoundary>
              ))}
            </div>
          )}
        </main>

        {!isEmptyWorkspace && (
          <div className="border-t rule-subtle bg-[hsl(var(--fg-invert))] px-4 py-3">
            <SearchComposer variant="docked" onSubmit={handleCreateRun} />
          </div>
        )}
      </div>

      <EvidenceModal
        open={evidenceTarget !== null}
        runId={evidenceTarget?.runId ?? null}
        highlightPostingId={evidenceTarget?.postingId}
        onClose={() => setEvidenceTarget(null)}
      />

      <ToolsDrawer
        open={toolsOpen}
        tools={toolsList}
        nodes={nodesList}
        onClose={() => setToolsOpen(false)}
      />

      <ApiKeysModal
        key={keysModalOpen ? 'open' : 'closed'}
        open={keysModalOpen}
        initialCredentials={credentials}
        onSaved={(saved) => setCredentials(saved)}
        onClose={() => setKeysModalOpen(false)}
      />
    </div>
  )
}

export default App
