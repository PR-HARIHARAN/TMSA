import { ArrowUp, SlidersHorizontal } from 'lucide-react'
import { useState, type FormEvent, type KeyboardEvent } from 'react'
import type { ChatRunPayload, RemoteMode } from '../types/api'

interface SearchComposerProps {
  variant: 'hero' | 'docked'
  disabled?: boolean
  onSubmit: (payload: ChatRunPayload) => Promise<void>
}

const SAMPLE_PROMPTS: Array<{ label: string; payload: ChatRunPayload }> = [
  {
    label: 'What can Talent Scout do?',
    payload: { message: 'What can Talent Scout do and how are salary statistics computed?' },
  },
  {
    label: 'Data Analyst in Bangalore',
    payload: {
      message: 'Scout the hiring market for Data Analyst in Bangalore',
      options: { remote: 'hybrid', currency: 'INR' },
    },
  },
  {
    label: 'Engineer in Texas (HITL clarify)',
    payload: { message: 'Analyze hiring demand for Engineer in Texas' },
  },
  {
    label: 'Senior ML Engineer in London',
    payload: {
      message: 'Senior ML Engineer in London',
      options: { seniority: 'senior', remote: 'hybrid', currency: 'GBP' },
    },
  },
]

export function SearchComposer({ variant, disabled = false, onSubmit }: SearchComposerProps) {
  const [message, setMessage] = useState('')
  const [seniority, setSeniority] = useState('')
  const [remote, setRemote] = useState<RemoteMode>('any')
  const [currency, setCurrency] = useState('')
  const [notes, setNotes] = useState('')
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  const submitPayload = async (payload: ChatRunPayload) => {
    setFormError(null)
    setSubmitting(true)
    try {
      await onSubmit(payload)
      setMessage('')
      setNotes('')
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Unable to send message')
    } finally {
      setSubmitting(false)
    }
  }

  const handleSubmit = async (e?: FormEvent) => {
    e?.preventDefault()
    const trimmed = message.trim()
    if (!trimmed) {
      setFormError('Enter a message or hiring request.')
      return
    }
    const hasOptions = Boolean(seniority.trim() || remote !== 'any' || currency.trim() || notes.trim())
    await submitPayload({
      message: trimmed,
      options: hasOptions
        ? {
            seniority: seniority.trim() || null,
            remote,
            currency: currency.trim().toUpperCase() || null,
            notes: notes.trim() || null,
          }
        : undefined,
    })
  }

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if (message.trim() && !disabled && !submitting) {
        void handleSubmit()
      }
    }
  }

  const applySample = (payload: ChatRunPayload) => {
    setMessage(payload.message)
    setSeniority(payload.options?.seniority ?? '')
    setRemote(payload.options?.remote ?? 'any')
    setCurrency(payload.options?.currency ?? '')
    setNotes(payload.options?.notes ?? '')
    setFormError(null)
  }

  const canSend = Boolean(message.trim()) && !disabled && !submitting

  return (
    <div className={variant === 'hero' ? 'mx-auto w-full max-w-[740px]' : 'mx-auto w-full max-w-[840px]'}>
      <form
        onSubmit={(e) => void handleSubmit(e)}
        className={`border rule-strong bg-[hsl(var(--surface-elevated))] transition ${
          variant === 'hero'
            ? 'rounded-[24px] px-4 py-3 shadow-[0_8px_30px_rgba(0,0,0,0.04)]'
            : 'rounded-[20px] px-3.5 py-2.5 shadow-[0_2px_12px_rgba(0,0,0,0.04)]'
        }`}
      >
        <div className="flex items-end gap-2">
          <textarea
            aria-label="Chat message"
            rows={variant === 'hero' ? 2 : 1}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={
              variant === 'hero'
                ? 'Ask anything, or request a market brief (e.g. Data Analyst in Bangalore)...'
                : 'Ask a question or scout another role & market...'
            }
            disabled={disabled || submitting}
            className="max-h-40 min-h-[38px] flex-1 resize-none bg-transparent py-1.5 text-[15px] leading-relaxed text-[hsl(var(--fg-primary))] placeholder:text-[hsl(var(--fg-quaternary))] outline-none"
          />

          <div className="flex shrink-0 items-center gap-1.5 pb-0.5">
            <button
              type="button"
              onClick={() => setShowAdvanced((v) => !v)}
              aria-expanded={showAdvanced}
              title="Optional hiring filters"
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[13px] font-medium transition ${
                showAdvanced
                  ? 'rule-strong bg-[hsl(var(--surface-l2))] text-[hsl(var(--fg-primary))]'
                  : 'rule-hairline bg-[hsl(var(--surface-l1))] text-[hsl(var(--fg-secondary))] hover:bg-[hsl(var(--surface-l2))]'
              }`}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Filters</span>
            </button>
            <button
              type="submit"
              disabled={!canSend}
              aria-label="Send message"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[hsl(var(--surface-invert))] text-[hsl(var(--fg-invert))] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
            >
              <ArrowUp className="h-4 w-4" />
            </button>
          </div>
        </div>

        {showAdvanced && (
          <div className="mt-2.5 grid grid-cols-1 gap-2.5 border-t rule-subtle pt-3 sm:grid-cols-4">
            <label className="block">
              <span className="text-[11px] font-medium text-[hsl(var(--fg-tertiary))]">Seniority</span>
              <input
                type="text"
                value={seniority}
                onChange={(e) => setSeniority(e.target.value)}
                placeholder="mid, senior, staff"
                className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[13px] text-[hsl(var(--fg-primary))] outline-none focus:border-[hsl(var(--fg-primary))]"
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-[hsl(var(--fg-tertiary))]">Work Mode</span>
              <select
                value={remote}
                onChange={(e) => setRemote(e.target.value as RemoteMode)}
                className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[13px] text-[hsl(var(--fg-primary))] outline-none focus:border-[hsl(var(--fg-primary))]"
              >
                <option value="any">Any</option>
                <option value="remote">Remote</option>
                <option value="hybrid">Hybrid</option>
                <option value="onsite">On-site</option>
              </select>
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-[hsl(var(--fg-tertiary))]">Currency</span>
              <input
                type="text"
                value={currency}
                onChange={(e) => setCurrency(e.target.value)}
                placeholder="GBP, USD, INR"
                maxLength={8}
                className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[13px] uppercase text-[hsl(var(--fg-primary))] outline-none focus:border-[hsl(var(--fg-primary))]"
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-[hsl(var(--fg-tertiary))]">Notes</span>
              <input
                type="text"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Optional constraints"
                maxLength={500}
                className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[13px] text-[hsl(var(--fg-primary))] outline-none focus:border-[hsl(var(--fg-primary))]"
              />
            </label>
          </div>
        )}

        {formError && (
          <p role="alert" className="mt-2 text-[13px] text-[hsl(var(--fg-danger))]">
            {formError}
          </p>
        )}
      </form>

      {variant === 'hero' && (
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
          {SAMPLE_PROMPTS.map((sample) => (
            <button
              key={sample.label}
              type="button"
              onClick={() => applySample(sample.payload)}
              className="rounded-full border rule-hairline bg-[hsl(var(--surface-elevated))] px-3 py-1.5 text-[13px] text-[hsl(var(--fg-secondary))] transition hover:bg-[hsl(var(--surface-l2))] hover:text-[hsl(var(--fg-primary))]"
            >
              {sample.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
