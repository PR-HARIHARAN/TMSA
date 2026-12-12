import { Archive, Check, PanelLeftClose, Pencil, Plus, Trash2, Wrench, X } from 'lucide-react'
import { useState } from 'react'
import type { ConversationSummary, UserProfile } from '../types/api'

interface SidebarProps {
  open: boolean
  onClose: () => void
  conversations: ConversationSummary[]
  activeConversationId: string | null
  nextCursor: string | null
  loadingMore: boolean
  onNewSearch: () => void
  onSelectConversation: (id: string) => void
  onRenameConversation: (id: string, title: string) => Promise<void>
  onArchiveConversation: (id: string) => Promise<void>
  onDeleteConversation: (id: string) => Promise<void>
  onLoadMore: () => Promise<void>
  onOpenTools: () => void
  profile: UserProfile | null
}

export function Sidebar({
  open,
  onClose,
  conversations,
  activeConversationId,
  nextCursor,
  loadingMore,
  onNewSearch,
  onSelectConversation,
  onRenameConversation,
  onArchiveConversation,
  onDeleteConversation,
  onLoadMore,
  onOpenTools,
  profile,
}: SidebarProps) {
  const [editingId, setEditingId] = useState<string | null>(null)
  const [draftTitle, setDraftTitle] = useState('')

  const startEdit = (conv: ConversationSummary) => {
    setEditingId(conv.id)
    setDraftTitle(conv.title)
  }

  const commitEdit = async (id: string) => {
    const trimmed = draftTitle.trim()
    setEditingId(null)
    if (trimmed) {
      await onRenameConversation(id, trimmed)
    }
  }

  if (!open) {
    return null
  }

  const quotaUsed = profile?.daily_runs_used ?? 0
  const quotaLimit = profile?.daily_run_limit ?? 0
  const quotaPct = quotaLimit > 0 ? Math.min(100, Math.round((quotaUsed / quotaLimit) * 100)) : 0

  return (
    <aside
      aria-label="Conversation history"
      className="fixed inset-y-0 left-0 z-30 flex w-[272px] shrink-0 flex-col border-r rule-hairline bg-[hsl(var(--surface-l1))] lg:static"
    >
      <div className="flex items-center justify-between border-b rule-subtle px-4 py-3">
        <div className="flex items-center gap-2">
          <span
            className="flex h-6 w-6 items-center justify-center rounded-md bg-[hsl(var(--surface-invert))] text-[12px] font-semibold text-[hsl(var(--fg-invert))]"
            aria-hidden="true"
          >
            TS
          </span>
          <span className="text-[14px] font-medium tracking-tight text-[hsl(var(--fg-primary))]">
            Talent Scout
          </span>
        </div>
        <button
          type="button"
          onClick={onClose}
          title="Collapse sidebar"
          className="rounded-md p-1.5 text-[hsl(var(--fg-secondary))] transition hover:bg-[hsl(var(--surface-l2))] hover:text-[hsl(var(--fg-primary))]"
        >
          <PanelLeftClose className="h-4 w-4" />
        </button>
      </div>

      <div className="space-y-1.5 p-3">
        <button
          type="button"
          onClick={onNewSearch}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-[hsl(var(--surface-invert))] px-3 py-2 text-[14px] font-medium text-[hsl(var(--fg-invert))] transition hover:opacity-90"
        >
          <Plus className="h-4 w-4" />
          New market search
        </button>
        <button
          type="button"
          onClick={onOpenTools}
          className="flex w-full items-center gap-2 rounded-lg border rule-hairline bg-[hsl(var(--surface-elevated))] px-3 py-1.5 text-[13px] font-medium text-[hsl(var(--fg-secondary))] transition hover:bg-[hsl(var(--surface-l1-hover))] hover:text-[hsl(var(--fg-primary))]"
        >
          <Wrench className="h-3.5 w-3.5" />
          Tools &amp; Pipeline Registry
        </button>
      </div>

      <div className="flex-1 overflow-y-auto px-2 pb-3">
        <p className="px-2 pb-1.5 text-[11px] font-medium uppercase tracking-wider text-[hsl(var(--fg-tertiary))]">
          Recent Searches
        </p>

        {conversations.length === 0 ? (
          <p className="px-2 py-4 text-[13px] text-[hsl(var(--fg-tertiary))]">
            No searches yet. Start with a role and location.
          </p>
        ) : (
          <ul className="space-y-0.5">
            {conversations.map((conv) => {
              const isActive = conv.id === activeConversationId
              const isEditing = editingId === conv.id
              return (
                <li key={conv.id} className="group relative">
                  {isEditing ? (
                    <div className="flex items-center gap-1 rounded-lg border rule-strong bg-[hsl(var(--surface-elevated))] px-2 py-1.5">
                      <input
                        aria-label="Conversation title"
                        value={draftTitle}
                        onChange={(e) => setDraftTitle(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            void commitEdit(conv.id)
                          } else if (e.key === 'Escape') {
                            setEditingId(null)
                          }
                        }}
                        autoFocus
                        className="w-full bg-transparent text-[13px] text-[hsl(var(--fg-primary))] outline-none"
                      />
                      <button
                        type="button"
                        onClick={() => void commitEdit(conv.id)}
                        title="Save title"
                        className="rounded p-1 text-[hsl(var(--fg-positive))] hover:bg-[hsl(var(--surface-l2))]"
                      >
                        <Check className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingId(null)}
                        title="Cancel"
                        className="rounded p-1 text-[hsl(var(--fg-tertiary))] hover:bg-[hsl(var(--surface-l2))]"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ) : (
                    <div
                      className={`flex items-center justify-between rounded-lg px-2.5 py-2 transition ${
                        isActive
                          ? 'bg-[hsl(var(--surface-l2-active))] text-[hsl(var(--fg-primary))]'
                          : 'text-[hsl(var(--fg-secondary))] hover:bg-[hsl(var(--surface-l1-hover))] hover:text-[hsl(var(--fg-primary))]'
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => onSelectConversation(conv.id)}
                        className="min-w-0 flex-1 text-left"
                      >
                        <span className="block truncate text-[13px] font-medium">{conv.title}</span>
                      </button>
                      <div className="ml-1 flex shrink-0 items-center gap-0.5 opacity-0 transition group-hover:opacity-100 focus-within:opacity-100">
                        <button
                          type="button"
                          onClick={() => startEdit(conv)}
                          title="Rename"
                          aria-label={`Rename ${conv.title}`}
                          className="rounded p-1 text-[hsl(var(--fg-tertiary))] hover:bg-[hsl(var(--surface-l3))] hover:text-[hsl(var(--fg-primary))]"
                        >
                          <Pencil className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => void onArchiveConversation(conv.id)}
                          title="Archive"
                          aria-label={`Archive ${conv.title}`}
                          className="rounded p-1 text-[hsl(var(--fg-tertiary))] hover:bg-[hsl(var(--surface-l3))] hover:text-[hsl(var(--fg-primary))]"
                        >
                          <Archive className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => void onDeleteConversation(conv.id)}
                          title="Delete"
                          aria-label={`Delete ${conv.title}`}
                          className="rounded p-1 text-[hsl(var(--fg-tertiary))] hover:bg-[hsl(var(--surface-l3))] hover:text-[hsl(var(--fg-danger))]"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        )}

        {nextCursor && (
          <button
            type="button"
            disabled={loadingMore}
            onClick={() => void onLoadMore()}
            className="mt-2 w-full rounded-lg border rule-hairline py-1.5 text-[12px] font-medium text-[hsl(var(--fg-secondary))] transition hover:bg-[hsl(var(--surface-l2))] disabled:opacity-50"
          >
            {loadingMore ? 'Loading…' : 'Load more'}
          </button>
        )}
      </div>

      {profile && (
        <div className="border-t rule-subtle p-3">
          <div className="rounded-lg border rule-hairline bg-[hsl(var(--surface-elevated))] p-2.5">
            <div className="flex items-center justify-between text-[12px]">
              <span className="text-[hsl(var(--fg-secondary))]">Daily run quota</span>
              <span className="font-mono tabular-nums text-[hsl(var(--fg-primary))]">
                {profile.daily_runs_remaining}/{profile.daily_run_limit} left
              </span>
            </div>
            <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-[hsl(var(--surface-l3))]">
              <div
                className="h-full bg-[hsl(var(--fg-primary))] transition-all"
                style={{ width: `${quotaPct}%` }}
              />
            </div>
          </div>
        </div>
      )}
    </aside>
  )
}
