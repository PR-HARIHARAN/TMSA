import { ExternalLink, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { PostingEvidenceRow } from '../types/api'

interface EvidenceModalProps {
  open: boolean
  runId: string | null
  highlightPostingId?: string
  onClose: () => void
}

export function EvidenceModal({
  open,
  runId,
  highlightPostingId,
  onClose,
}: EvidenceModalProps) {
  const [filter, setFilter] = useState<'all' | 'relevant' | 'irrelevant'>('all')
  const [items, setItems] = useState<PostingEvidenceRow[]>([])
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [loadedKey, setLoadedKey] = useState<string>('')
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const currentKey = open && runId ? `${runId}:${filter}` : ''
  const loading = Boolean(currentKey) && (loadedKey !== currentKey || loadingMore)

  useEffect(() => {
    if (!open || !runId) {
      return
    }
    let cancelled = false
    const relevantParam = filter === 'all' ? null : filter === 'relevant'
    const fetchKey = `${runId}:${filter}`

    api
      .listPostings(runId, { relevant: relevantParam, limit: 30 })
      .then((res) => {
        if (!cancelled) {
          setError(null)
          setItems(res.items)
          setNextCursor(res.next_cursor)
          setLoadedKey(fetchKey)
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Failed to load postings')
          setLoadedKey(fetchKey)
        }
      })

    return () => {
      cancelled = true
    }
  }, [open, runId, filter])

  const loadMore = async () => {
    if (!runId || !nextCursor) {
      return
    }
    setLoadingMore(true)
    try {
      const relevantParam = filter === 'all' ? null : filter === 'relevant'
      const res = await api.listPostings(runId, {
        relevant: relevantParam,
        cursor: nextCursor,
        limit: 30,
      })
      setItems((prev) => [...prev, ...res.items])
      setNextCursor(res.next_cursor)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load more postings')
    } finally {
      setLoadingMore(false)
    }
  }

  if (!open) {
    return null
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Posting Evidence Index"
      className="fixed inset-0 z-50 flex justify-end bg-black/25 backdrop-blur-[1px]"
    >
      <div className="flex h-full w-full max-w-[720px] flex-col border-l rule-strong bg-[hsl(var(--surface-elevated))] shadow-xl">
        <div className="flex items-center justify-between border-b rule-subtle px-5 py-4">
          <div>
            <h2 className="text-[17px] font-semibold text-[hsl(var(--fg-primary))]">
              Evidence Index
            </h2>
            <p className="text-[12px] text-[hsl(var(--fg-tertiary))]">
              Untrusted posting text is rendered strictly as plain text.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close evidence index"
            className="rounded-lg p-1.5 text-[hsl(var(--fg-secondary))] hover:bg-[hsl(var(--surface-l2))]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex items-center justify-between border-b rule-subtle px-5 py-2.5">
          <div className="flex gap-1.5">
            {(['all', 'relevant', 'irrelevant'] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setFilter(tab)}
                className={`rounded-md px-3 py-1 text-[13px] font-medium capitalize transition ${
                  filter === tab
                    ? 'bg-[hsl(var(--surface-invert))] text-[hsl(var(--fg-invert))]'
                    : 'bg-[hsl(var(--surface-l1))] text-[hsl(var(--fg-secondary))] hover:bg-[hsl(var(--surface-l2))]'
                }`}
              >
                {tab === 'irrelevant' ? 'Filtered Out' : tab}
              </button>
            ))}
          </div>
          <span className="font-mono text-[12px] tabular-nums text-[hsl(var(--fg-tertiary))]">
            {items.length} loaded
          </span>
        </div>

        <div className="flex-1 overflow-y-auto p-5">
          {error && (
            <p role="alert" className="mb-3 rounded-lg border rule-hairline p-3 text-[13px] text-[hsl(var(--fg-danger))]">
              {error}
            </p>
          )}

          {items.length === 0 && !loading ? (
            <p className="py-10 text-center text-[14px] text-[hsl(var(--fg-tertiary))]">
              No postings available for this filter.
            </p>
          ) : (
            <ul className="space-y-3">
              {items.map((p) => {
                const isHighlighted = highlightPostingId === p.posting_id
                const salaryLabel =
                  p.salary_min !== null || p.salary_max !== null
                    ? `${p.currency ?? ''} ${p.salary_min?.toLocaleString() ?? '?'} – ${p.salary_max?.toLocaleString() ?? '?'}${p.salary_is_predicted ? ' (Predicted)' : ''}`
                    : 'No pay disclosed'
                return (
                  <li
                    key={p.posting_id}
                    className={`rounded-lg border p-3.5 ${
                      isHighlighted
                        ? 'border-[hsl(var(--fg-link))] bg-[var(--bg-electric-blue)]'
                        : 'rule-hairline bg-[hsl(var(--surface-l1))]'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-[14px] font-semibold text-[hsl(var(--fg-primary))]">{p.title}</p>
                        <p className="text-[13px] text-[hsl(var(--fg-secondary))]">
                          {p.company} · {p.location}
                        </p>
                      </div>
                      <span
                        className={`shrink-0 rounded px-2 py-0.5 text-[11px] font-medium ${
                          p.relevant
                            ? 'bg-[hsl(var(--surface-elevated))] text-[hsl(var(--fg-positive))]'
                            : 'bg-[hsl(var(--surface-l2))] text-[hsl(var(--fg-tertiary))]'
                        }`}
                      >
                        {p.relevant ? 'Relevant' : 'Excluded'}
                      </span>
                    </div>

                    <div className="mt-2 flex flex-wrap items-center gap-3 font-mono text-[12px] tabular-nums text-[hsl(var(--fg-secondary))]">
                      <span>ID: {p.posting_id}</span>
                      <span>{salaryLabel}</span>
                      {p.posted_at && <span>{p.posted_at.slice(0, 10)}</span>}
                    </div>

                    {p.snippet && (
                      <p className="mt-2 line-clamp-3 text-[13px] text-[hsl(var(--fg-secondary))]">
                        {p.snippet}
                      </p>
                    )}

                    {p.url && (
                      <a
                        href={p.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="mt-2 inline-flex items-center gap-1 text-[12px] font-medium text-[hsl(var(--fg-link))] hover:underline"
                      >
                        Open source listing <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </li>
                )
              })}
            </ul>
          )}

          {nextCursor && (
            <button
              type="button"
              disabled={loading}
              onClick={() => void loadMore()}
              className="mt-4 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] py-2 text-[13px] font-medium text-[hsl(var(--fg-primary))] hover:bg-[hsl(var(--surface-l2))] disabled:opacity-50"
            >
              {loading ? 'Loading…' : 'Load more postings'}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
