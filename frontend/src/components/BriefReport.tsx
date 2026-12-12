import { Check, Copy, Database, Download, ExternalLink } from 'lucide-react'
import { useState } from 'react'
import type { MarketBrief, MarketStats } from '../types/api'
import { ConfidencePill, OutlookPill } from './StatusPill'

interface BriefReportProps {
  runId: string
  brief: MarketBrief | null
  stats: MarketStats | null
  onDownloadJson: () => Promise<void>
  onDownloadMarkdown: () => Promise<void>
  onCopyMarkdown: () => Promise<void>
  onOpenEvidence: (postingId?: string) => void
}

function formatCompactMoney(amount: number | null | undefined, currency: string): string {
  if (amount === null || amount === undefined || Number.isNaN(amount)) {
    return 'N/A'
  }
  const code = currency ? `${currency} ` : ''
  if (Math.abs(amount) >= 1000000) {
    return `${code}${(amount / 1000000).toFixed(2)}M`
  }
  if (Math.abs(amount) >= 1000) {
    return `${code}${Math.round(amount).toLocaleString()}`
  }
  return `${code}${Math.round(amount)}`
}

/* Adapted from Inspo StatBarChart archetype: horizontal pure-CSS bars with tabular-nums counts */
function HorizontalBarSection({
  title,
  subtitle,
  items,
}: {
  title: string
  subtitle: string
  items: Array<[string, number]>
}) {
  if (!items || items.length === 0) {
    return null
  }
  const top = items.slice(0, 6)
  const maxVal = Math.max(...top.map(([, count]) => count), 1)

  return (
    <div className="rounded-lg border rule-hairline bg-[hsl(var(--surface-elevated))] p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-[12px] font-medium uppercase tracking-wider text-[hsl(var(--fg-tertiary))]">
          {title}
        </p>
        <p className="text-[12px] text-[hsl(var(--fg-tertiary))]">{subtitle}</p>
      </div>
      <ul className="mt-4 space-y-3">
        {top.map(([label, count]) => (
          <li key={label}>
            <p className="flex items-baseline justify-between text-[13px]">
              <span className="truncate pr-2 font-medium text-[hsl(var(--fg-primary))]">{label}</span>
              <span className="font-mono tabular-nums text-[hsl(var(--fg-secondary))]">{count}</span>
            </p>
            <div className="mt-1 h-1 w-full bg-[hsl(var(--surface-l3))]">
              <div
                className="h-full bg-[hsl(var(--fg-primary))] transition-all"
                style={{ width: `${(count / maxVal) * 100}%` }}
                aria-hidden="true"
              />
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function BriefReport({
  runId,
  brief,
  stats,
  onDownloadJson,
  onDownloadMarkdown,
  onCopyMarkdown,
  onOpenEvidence,
}: BriefReportProps) {
  const [copied, setCopied] = useState(false)

  if (!brief && !stats) {
    return null
  }

  const handleCopy = async () => {
    await onCopyMarkdown()
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  const salaryDisclosurePct =
    stats && typeof stats.disclosure_share === 'number'
      ? `${Math.round(stats.disclosure_share * 100)}%`
      : 'N/A'
  const salaryBandText =
    stats && stats.salary_q1 !== null && stats.salary_q3 !== null && stats.salary_q1 !== undefined && stats.salary_q3 !== undefined
      ? `IQR ${formatCompactMoney(stats.salary_q1, stats.currency ?? '')} – ${formatCompactMoney(stats.salary_q3, stats.currency ?? '')}`
      : 'Insufficient disclosed pay'
  const insights = brief?.insights ?? []
  const recommendations = brief?.recommendations ?? []
  const runNotes = brief?.run_notes ?? []
  const evidenceIndex = brief?.evidence_index ?? {}
  const topSkills = stats?.top_skills ?? []
  const topEmployers = stats?.top_employers ?? []

  return (
    <article
      aria-label="Market Intelligence Brief"
      className="space-y-5 rounded-xl border rule-strong bg-[hsl(var(--surface-elevated))] p-5"
    >
      {/* Header + export actions */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b rule-subtle pb-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="text-[19px] font-semibold tracking-tight text-[hsl(var(--fg-primary))]">
            Market Intelligence Brief
          </h2>
          {brief && <OutlookPill outlook={brief.outlook} />}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => onOpenEvidence()}
            className="inline-flex items-center gap-1.5 rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[12px] font-medium text-[hsl(var(--fg-primary))] transition hover:bg-[hsl(var(--surface-l2))]"
          >
            <Database className="h-3.5 w-3.5" />
            Evidence Index
          </button>
          {brief && (
            <>
              <button
                type="button"
                onClick={() => void handleCopy()}
                className="inline-flex items-center gap-1.5 rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[12px] font-medium text-[hsl(var(--fg-secondary))] transition hover:bg-[hsl(var(--surface-l2))] hover:text-[hsl(var(--fg-primary))]"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-[hsl(var(--fg-positive))]" /> : <Copy className="h-3.5 w-3.5" />}
                {copied ? 'Copied' : 'Copy MD'}
              </button>
              <button
                type="button"
                onClick={() => void onDownloadMarkdown()}
                className="inline-flex items-center gap-1.5 rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[12px] font-medium text-[hsl(var(--fg-secondary))] transition hover:bg-[hsl(var(--surface-l2))] hover:text-[hsl(var(--fg-primary))]"
              >
                <Download className="h-3.5 w-3.5" />
                .md
              </button>
              <button
                type="button"
                onClick={() => void onDownloadJson()}
                className="inline-flex items-center gap-1.5 rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-2.5 py-1.5 text-[12px] font-medium text-[hsl(var(--fg-secondary))] transition hover:bg-[hsl(var(--surface-l2))] hover:text-[hsl(var(--fg-primary))]"
              >
                <Download className="h-3.5 w-3.5" />
                .json
              </button>
            </>
          )}
        </div>
      </div>

      {/* Inspo StatRow archetype: hairline-separated 4 tabular-nums KPI strip */}
      {stats && (
        <section aria-label="Deterministic Market Stats" className="border-y rule-hairline py-5">
          <ul className="grid grid-cols-2 gap-x-6 gap-y-6 sm:grid-cols-4">
            <li>
              <p className="text-[28px] font-semibold leading-none tracking-tight tabular-nums text-[hsl(var(--fg-primary))]">
                {stats.total_fetched}
              </p>
              <p className="mt-2 text-[12px] text-[hsl(var(--fg-tertiary))]">Postings fetched</p>
            </li>
            <li>
              <p className="text-[28px] font-semibold leading-none tracking-tight tabular-nums text-[hsl(var(--fg-primary))]">
                {stats.total_relevant}
              </p>
              <p className="mt-2 text-[12px] text-[hsl(var(--fg-tertiary))]">Relevant verified</p>
            </li>
            <li>
              <p className="text-[28px] font-semibold leading-none tracking-tight tabular-nums text-[hsl(var(--fg-primary))]">
                {salaryDisclosurePct}
              </p>
              <p className="mt-2 text-[12px] text-[hsl(var(--fg-tertiary))]">
                Pay disclosed ({stats.disclosed_salary_count})
              </p>
            </li>
            <li>
              <p className="text-[28px] font-semibold leading-none tracking-tight tabular-nums text-[hsl(var(--fg-primary))]">
                {formatCompactMoney(stats.salary_median, stats.currency)}
              </p>
              <p className="mt-2 text-[12px] tabular-nums text-[hsl(var(--fg-tertiary))]">{salaryBandText}</p>
            </li>
          </ul>
        </section>
      )}

      {/* Executive Summary & Outlook reason */}
      {brief && (
        <div className="space-y-2">
          <p className="text-[15px] leading-relaxed text-[hsl(var(--fg-primary))]">{brief.summary}</p>
          <p className="text-[13px] text-[hsl(var(--fg-secondary))]">
            <span className="font-medium text-[hsl(var(--fg-primary))]">Outlook rationale:</span>{' '}
            {brief.outlook_reason}
          </p>
        </div>
      )}

      {/* Inspo StatBarChart grids */}
      {stats && (topSkills.length > 0 || topEmployers.length > 0) && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <HorizontalBarSection
            title="Top In-Demand Skills"
            subtitle={`Across ${stats.total_relevant} postings`}
            items={topSkills}
          />
          <HorizontalBarSection
            title="Active Hiring Employers"
            subtitle="Verified posting counts"
            items={topEmployers}
          />
        </div>
      )}

      {/* Insights with traceable evidence_ids */}
      {brief && insights.length > 0 && (
        <section className="space-y-2.5">
          <h3 className="text-[12px] font-medium uppercase tracking-wider text-[hsl(var(--fg-tertiary))]">
            Evidence-Backed Insights
          </h3>
          <div className="grid grid-cols-1 gap-3">
            {insights.map((ins, idx) => {
              const evIds = ins.evidence_ids ?? []
              return (
                <div
                  key={`${ins.topic}-${idx}`}
                  className="rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] p-3.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[14px] font-medium text-[hsl(var(--fg-primary))]">{ins.topic}</span>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11px] tabular-nums text-[hsl(var(--fg-tertiary))]">
                        n={ins.n_postings}
                      </span>
                      <ConfidencePill level={ins.confidence} />
                    </div>
                  </div>
                  <p className="mt-1.5 text-[14px] text-[hsl(var(--fg-secondary))]">{ins.claim}</p>
                  {evIds.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                      <span className="text-[11px] text-[hsl(var(--fg-tertiary))]">Evidence:</span>
                      {evIds.slice(0, 6).map((eid) => {
                        const evItem = evidenceIndex[eid]
                        return (
                          <button
                            key={eid}
                            type="button"
                            onClick={() => onOpenEvidence(eid)}
                            title={evItem ? `${evItem.title} — ${evItem.company}` : eid}
                            className="inline-flex items-center gap-1 rounded border rule-hairline bg-[hsl(var(--surface-elevated))] px-1.5 py-0.5 font-mono text-[11px] text-[hsl(var(--fg-link))] transition hover:bg-[hsl(var(--surface-l2))]"
                          >
                            {eid}
                            <ExternalLink className="h-2.5 w-2.5" />
                          </button>
                        )
                      })}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </section>
      )}

      {/* Recommendations */}
      {brief && recommendations.length > 0 && (
        <section className="space-y-2.5">
          <h3 className="text-[12px] font-medium uppercase tracking-wider text-[hsl(var(--fg-tertiary))]">
            Hiring Recommendations
          </h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {recommendations.map((rec, idx) => {
              const recSkills = rec.top_skills ?? []
              return (
                <div
                  key={`${rec.target_title}-${idx}`}
                  className="rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] p-3.5"
                >
                  <p className="text-[14px] font-semibold text-[hsl(var(--fg-primary))]">{rec.target_title}</p>
                  <p className="mt-1 font-mono text-[13px] tabular-nums text-[hsl(var(--fg-positive))]">
                    {rec.salary_band}
                  </p>
                  {recSkills.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {recSkills.map((skill) => (
                        <span
                          key={skill}
                          className="rounded bg-[hsl(var(--surface-elevated))] px-2 py-0.5 text-[11px] text-[hsl(var(--fg-secondary))]"
                        >
                          {skill}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </section>
      )}

      {/* Run notes & Adzuna attribution */}
      {brief && (
        <footer className="space-y-2 border-t rule-subtle pt-3 text-[12px] text-[hsl(var(--fg-tertiary))]">
          {runNotes.length > 0 && (
            <ul className="list-disc space-y-0.5 pl-4">
              {runNotes.map((note, idx) => (
                <li key={idx}>{note}</li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <span>{brief.attribution}</span>
            <span className="font-mono text-[11px]">Run {runId.slice(0, 8)}</span>
          </div>
        </footer>
      )}
    </article>
  )
}
