import { Check, HelpCircle, Lock, Send } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import type { InterruptView } from '../lib/runReducer'
import type { RemoteMode } from '../types/api'

interface InterruptCardProps {
  interrupt: InterruptView
  onResume: (interruptId: string, value: Record<string, unknown>) => Promise<void>
}

export function InterruptCard({ interrupt, onResume }: InterruptCardProps) {
  const questionList = interrupt.questions.length > 0 ? interrupt.questions : ['Please clarify your target role or location.']
  const [answers, setAnswers] = useState<string[]>(() => questionList.map(() => ''))
  const [roleOverride, setRoleOverride] = useState('')
  const [locationOverride, setLocationOverride] = useState('')
  const [remoteOverride, setRemoteOverride] = useState<RemoteMode | ''>('')
  const [planLocation, setPlanLocation] = useState(() =>
    typeof interrupt.plan?.location === 'string' ? interrupt.plan.location : '',
  )
  const [planDays, setPlanDays] = useState(() =>
    typeof interrupt.plan?.max_days_old === 'number' ? String(interrupt.plan.max_days_old) : '30',
  )
  const [submitting, setSubmitting] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const handleClarifySubmit = async (e: FormEvent) => {
    e.preventDefault()
    const cleaned = answers.map((a) => a.trim()).filter(Boolean)
    if (cleaned.length === 0) {
      setErrorMsg('Please provide at least one answer before resuming.')
      return
    }
    setErrorMsg(null)
    setSubmitting(true)
    try {
      const payload: Record<string, unknown> = { answers: cleaned }
      if (roleOverride.trim()) payload.role = roleOverride.trim()
      if (locationOverride.trim()) payload.location = locationOverride.trim()
      if (remoteOverride) payload.remote = remoteOverride
      await onResume(interrupt.interrupt_id, payload)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to submit answer')
    } finally {
      setSubmitting(false)
    }
  }

  const handlePlanApprove = async (e: FormEvent) => {
    e.preventDefault()
    setErrorMsg(null)
    setSubmitting(true)
    try {
      const payload: Record<string, unknown> = { approved: true }
      if (planLocation.trim()) payload.location = planLocation.trim()
      const parsedDays = Number.parseInt(planDays, 10)
      if (!Number.isNaN(parsedDays) && parsedDays > 0) payload.max_days_old = parsedDays
      await onResume(interrupt.interrupt_id, payload)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to approve search plan')
    } finally {
      setSubmitting(false)
    }
  }

  if (interrupt.resolved) {
    return (
      <div className="flex items-center gap-2 rounded-xl border rule-hairline bg-[hsl(var(--surface-l1))] px-4 py-3 text-[13px] text-[hsl(var(--fg-secondary))]">
        <Lock className="h-4 w-4 text-[hsl(var(--fg-positive))]" />
        <span>
          Input received ({interrupt.kind === 'approve_plan' ? 'Search plan approved' : 'Clarification submitted'}) — continuing execution.
        </span>
      </div>
    )
  }

  if (interrupt.kind === 'approve_plan') {
    const variants = Array.isArray(interrupt.plan?.title_variants)
      ? (interrupt.plan?.title_variants as string[])
      : []

    return (
      <form
        onSubmit={(e) => void handlePlanApprove(e)}
        className="rounded-xl border rule-strong bg-[hsl(var(--surface-elevated))] p-4 shadow-xs"
      >
        <div className="flex items-center gap-2">
          <HelpCircle className="h-4 w-4 text-[hsl(var(--fg-warning))]" />
          <h3 className="text-[15px] font-medium text-[hsl(var(--fg-primary))]">
            Review Search Plan Before Fetching
          </h3>
        </div>

        {variants.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {variants.map((v) => (
              <span
                key={v}
                className="rounded-md border rule-hairline bg-[hsl(var(--surface-l1))] px-2 py-0.5 text-[12px] text-[hsl(var(--fg-primary))]"
              >
                {v}
              </span>
            ))}
          </div>
        )}

        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="text-[12px] text-[hsl(var(--fg-secondary))]">Location</span>
            <input
              type="text"
              value={planLocation}
              onChange={(e) => setPlanLocation(e.target.value)}
              disabled={submitting}
              className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-1.5 text-[14px] outline-none focus:border-[hsl(var(--fg-primary))]"
            />
          </label>
          <label className="block">
            <span className="text-[12px] text-[hsl(var(--fg-secondary))]">Lookback window (days)</span>
            <input
              type="number"
              min={1}
              max={180}
              value={planDays}
              onChange={(e) => setPlanDays(e.target.value)}
              disabled={submitting}
              className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-1.5 text-[14px] tabular-nums outline-none focus:border-[hsl(var(--fg-primary))]"
            />
          </label>
        </div>

        {errorMsg && (
          <p role="alert" className="mt-2.5 text-[13px] text-[hsl(var(--fg-danger))]">
            {errorMsg}
          </p>
        )}

        <div className="mt-4 flex justify-end">
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[hsl(var(--surface-invert))] px-4 py-2 text-[14px] font-medium text-[hsl(var(--fg-invert))] transition hover:opacity-90 disabled:opacity-50"
          >
            <Check className="h-4 w-4" />
            {submitting ? 'Approving…' : 'Approve & Fetch'}
          </button>
        </div>
      </form>
    )
  }

  return (
    <form
      onSubmit={(e) => void handleClarifySubmit(e)}
      className="rounded-xl border rule-strong bg-[hsl(var(--surface-elevated))] p-4 shadow-xs"
    >
      <div className="flex items-center gap-2">
        <HelpCircle className="h-4 w-4 text-[hsl(var(--fg-warning))]" />
        <h3 className="text-[15px] font-medium text-[hsl(var(--fg-primary))]">
          Clarification needed to target the market accurately
        </h3>
      </div>

      <div className="mt-3 space-y-3">
        {questionList.map((q, idx) => (
          <label key={`${idx}-${q}`} className="block">
            <span className="block text-[14px] font-medium text-[hsl(var(--fg-primary))]">
              {idx + 1}. {q}
            </span>
            <input
              type="text"
              value={answers[idx] ?? ''}
              onChange={(e) => {
                const next = [...answers]
                next[idx] = e.target.value
                setAnswers(next)
              }}
              placeholder="Type your clarification..."
              disabled={submitting}
              className="mt-1.5 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-2 text-[14px] text-[hsl(var(--fg-primary))] placeholder:text-[hsl(var(--fg-quaternary))] outline-none focus:border-[hsl(var(--fg-primary))]"
            />
          </label>
        ))}
      </div>

      <details className="mt-3 text-[13px]">
        <summary className="cursor-pointer select-none text-[hsl(var(--fg-secondary))] hover:text-[hsl(var(--fg-primary))]">
          Optional structured overrides (role, location, work mode)
        </summary>
        <div className="mt-2.5 grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          <input
            type="text"
            value={roleOverride}
            onChange={(e) => setRoleOverride(e.target.value)}
            placeholder="Exact role title"
            disabled={submitting}
            className="rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[13px] outline-none focus:border-[hsl(var(--fg-primary))]"
          />
          <input
            type="text"
            value={locationOverride}
            onChange={(e) => setLocationOverride(e.target.value)}
            placeholder="Target city / metro"
            disabled={submitting}
            className="rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[13px] outline-none focus:border-[hsl(var(--fg-primary))]"
          />
          <select
            value={remoteOverride}
            onChange={(e) => setRemoteOverride(e.target.value as RemoteMode | '')}
            disabled={submitting}
            className="rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[13px] outline-none focus:border-[hsl(var(--fg-primary))]"
          >
            <option value="">Keep work mode</option>
            <option value="any">Any</option>
            <option value="remote">Remote</option>
            <option value="hybrid">Hybrid</option>
            <option value="onsite">On-site</option>
          </select>
        </div>
      </details>

      {errorMsg && (
        <p role="alert" className="mt-2.5 text-[13px] text-[hsl(var(--fg-danger))]">
          {errorMsg}
        </p>
      )}

      <div className="mt-4 flex justify-end">
        <button
          type="submit"
          disabled={submitting}
          className="inline-flex items-center gap-1.5 rounded-lg bg-[hsl(var(--surface-invert))] px-4 py-2 text-[14px] font-medium text-[hsl(var(--fg-invert))] transition hover:opacity-90 disabled:opacity-50"
        >
          <Send className="h-3.5 w-3.5" />
          {submitting ? 'Resuming…' : 'Submit & Continue'}
        </button>
      </div>
    </form>
  )
}
