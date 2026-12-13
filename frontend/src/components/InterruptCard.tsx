import { Check, HelpCircle, Lock, Send } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import type { InterruptView } from '../lib/runReducer'
import type { RemoteMode } from '../types/api'

interface InterruptCardProps {
  interrupt: InterruptView
  onResume: (interruptId: string, value: Record<string, unknown>) => Promise<void>
}

export function InterruptCard({ interrupt, onResume }: InterruptCardProps) {
  const questionList = interrupt.questions.length > 0 ? interrupt.questions : ['Please clarify your target role or location.']
  const initialVariants = Array.isArray(interrupt.plan?.title_variants)
    ? (interrupt.plan?.title_variants as string[])
    : []
  const initialRole =
    typeof interrupt.plan?.role === 'string' && interrupt.plan.role.trim()
      ? interrupt.plan.role
      : (initialVariants[0] ?? '')

  const [answers, setAnswers] = useState<string[]>(() => questionList.map(() => ''))
  const [roleOverride, setRoleOverride] = useState('')
  const [locationOverride, setLocationOverride] = useState('')
  const [remoteOverride, setRemoteOverride] = useState<RemoteMode | ''>('')
  const [planRole, setPlanRole] = useState(initialRole)
  const [planSeniority, setPlanSeniority] = useState(() =>
    typeof interrupt.plan?.seniority === 'string' ? interrupt.plan.seniority : '',
  )
  const [planRemote, setPlanRemote] = useState<RemoteMode>(() => {
    const r = interrupt.plan?.remote
    return r === 'remote' || r === 'hybrid' || r === 'onsite' || r === 'any' ? r : 'any'
  })
  const [planVariantsText, setPlanVariantsText] = useState(() => initialVariants.join(', '))
  const [planLocation, setPlanLocation] = useState(() =>
    typeof interrupt.plan?.location === 'string' ? interrupt.plan.location : '',
  )
  const [planDays, setPlanDays] = useState(() =>
    typeof interrupt.plan?.max_days_old === 'number' ? String(interrupt.plan.max_days_old) : '30',
  )
  const [planInstructions, setPlanInstructions] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const initialSeniority =
    typeof interrupt.plan?.seniority === 'string' ? interrupt.plan.seniority : ''
  const initialLocation =
    typeof interrupt.plan?.location === 'string' ? interrupt.plan.location : ''
  const initialRemote: RemoteMode =
    interrupt.plan?.remote === 'remote' ||
    interrupt.plan?.remote === 'hybrid' ||
    interrupt.plan?.remote === 'onsite' ||
    interrupt.plan?.remote === 'any'
      ? interrupt.plan.remote
      : 'any'
  const initialDays =
    typeof interrupt.plan?.max_days_old === 'number' ? String(interrupt.plan.max_days_old) : '30'

  useEffect(() => {
    setAnswers(questionList.map(() => ''))
    setPlanRole(initialRole)
    setPlanSeniority(initialSeniority)
    setPlanRemote(initialRemote)
    setPlanVariantsText(initialVariants.join(', '))
    setPlanLocation(initialLocation)
    setPlanDays(initialDays)
    setPlanInstructions('')
    setErrorMsg(null)
  }, [interrupt.interrupt_id, interrupt.plan])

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
      const trimmedRole = planRole.trim()
      if (trimmedRole) payload.role = trimmedRole
      if (planSeniority.trim()) payload.seniority = planSeniority.trim()
      if (planRemote) payload.remote = planRemote
      if (planLocation.trim()) payload.location = planLocation.trim()
      const parsedDays = Number.parseInt(planDays, 10)
      if (!Number.isNaN(parsedDays) && parsedDays > 0) payload.max_days_old = parsedDays

      const editedVariants = planVariantsText
        .split(',')
        .map((v) => v.trim())
        .filter(Boolean)
      const variantsChanged = editedVariants.join(', ') !== initialVariants.join(', ')
      if (variantsChanged && editedVariants.length > 0) {
        payload.title_variants = editedVariants
      }
      if (planInstructions.trim()) {
        payload.instructions = planInstructions.trim()
      }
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
    const previewVariants = planVariantsText
      .split(',')
      .map((v) => v.trim())
      .filter(Boolean)
    const planCountry =
      typeof interrupt.plan?.country === 'string' ? interrupt.plan.country.toUpperCase() : ''

    return (
      <form
        onSubmit={(e) => void handlePlanApprove(e)}
        className="rounded-xl border rule-strong bg-[hsl(var(--surface-elevated))] p-4 shadow-xs"
      >
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <HelpCircle className="h-4 w-4 text-[hsl(var(--fg-warning))]" />
            <h3 className="text-[15px] font-medium text-[hsl(var(--fg-primary))]">
              Review or Edit Search Plan Before Fetching
            </h3>
          </div>
          {planCountry && (
            <span className="rounded-md border rule-hairline bg-[hsl(var(--surface-l1))] px-2 py-0.5 font-mono text-[11px] text-[hsl(var(--fg-secondary))]">
              Country: {planCountry}
            </span>
          )}
        </div>

        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="text-[12px] font-medium text-[hsl(var(--fg-secondary))]">
              Target Role
            </span>
            <input
              type="text"
              value={planRole}
              onChange={(e) => setPlanRole(e.target.value)}
              placeholder={initialRole || 'e.g. Backend Engineer'}
              disabled={submitting}
              className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-1.5 text-[14px] outline-none focus:border-[hsl(var(--fg-primary))]"
            />
          </label>
          <label className="block">
            <span className="text-[12px] font-medium text-[hsl(var(--fg-secondary))]">
              Experience / Seniority
            </span>
            <input
              type="text"
              value={planSeniority}
              onChange={(e) => setPlanSeniority(e.target.value)}
              placeholder={initialSeniority || 'e.g. 5 years / Senior'}
              disabled={submitting}
              className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-1.5 text-[14px] outline-none focus:border-[hsl(var(--fg-primary))]"
            />
          </label>
          <label className="block">
            <span className="text-[12px] font-medium text-[hsl(var(--fg-secondary))]">
              City / Location
            </span>
            <input
              type="text"
              value={planLocation}
              onChange={(e) => setPlanLocation(e.target.value)}
              placeholder={initialLocation || 'e.g. Bangalore'}
              disabled={submitting}
              className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-1.5 text-[14px] outline-none focus:border-[hsl(var(--fg-primary))]"
            />
          </label>
          <div className="grid grid-cols-2 gap-2.5">
            <label className="block">
              <span className="text-[12px] font-medium text-[hsl(var(--fg-secondary))]">
                Work Mode
              </span>
              <select
                value={planRemote}
                onChange={(e) => setPlanRemote(e.target.value as RemoteMode)}
                disabled={submitting}
                className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[14px] outline-none focus:border-[hsl(var(--fg-primary))]"
              >
                <option value="any">Any</option>
                <option value="onsite">On-site</option>
                <option value="hybrid">Hybrid</option>
                <option value="remote">Remote</option>
              </select>
            </label>
            <label className="block">
              <span className="text-[12px] font-medium text-[hsl(var(--fg-secondary))]">
                Lookback (days)
              </span>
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
        </div>

        <label className="mt-3 block">
          <span className="text-[12px] font-medium text-[hsl(var(--fg-secondary))]">
            Search Title Variants (comma-separated)
          </span>
          <input
            type="text"
            value={planVariantsText}
            onChange={(e) => setPlanVariantsText(e.target.value)}
            placeholder={initialVariants.join(', ') || 'Backend Engineer, Python Backend Developer'}
            disabled={submitting}
            className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-1.5 text-[13px] outline-none focus:border-[hsl(var(--fg-primary))]"
          />
          {previewVariants.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {previewVariants.map((v) => (
                <span
                  key={v}
                  className="rounded-md border rule-hairline bg-[hsl(var(--surface-l1))] px-2 py-0.5 text-[12px] text-[hsl(var(--fg-primary))]"
                >
                  {v}
                </span>
              ))}
            </div>
          )}
        </label>

        <label className="mt-3 block">
          <span className="text-[12px] font-medium text-[hsl(var(--fg-secondary))]">
            Or edit via chat instructions (optional)
          </span>
          <input
            type="text"
            value={planInstructions}
            onChange={(e) => setPlanInstructions(e.target.value)}
            placeholder="e.g. change role to Staff Python Engineer, 6+ years, Chennai, 14 days"
            disabled={submitting}
            className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-1.5 text-[13px] outline-none focus:border-[hsl(var(--fg-primary))]"
          />
        </label>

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
