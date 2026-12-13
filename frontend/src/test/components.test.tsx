import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { ApiKeysModal } from '../components/ApiKeysModal'
import { BriefReport } from '../components/BriefReport'
import { InterruptCard } from '../components/InterruptCard'
import { MarkdownText } from '../components/MarkdownText'
import { SearchComposer } from '../components/SearchComposer'
import { getApiCredentials } from '../lib/credentials'
import type { MarketBrief, MarketStats } from '../types/api'

const SAMPLE_STATS: MarketStats = {
  total_fetched: 120,
  total_relevant: 95,
  disclosed_salary_count: 57,
  disclosure_share: 0.6,
  salary_median: 1200000,
  salary_q1: 900000,
  salary_q3: 1500000,
  currency: 'INR',
  top_skills: [
    ['SQL', 82],
    ['Python', 71],
  ],
  top_employers: [['Acme Corp', 14]],
  top_titles: [['Data Analyst', 55]],
  median_age_days: 7,
  batches_total: 2,
  batches_succeeded: 2,
  batches_failed: 0,
  outliers_trimmed: 1,
  salary_converted_share: 0,
  salary_assumptions: ['Annualized monthly pay ranges x12'],
  relevant_ids: ['p-1'],
  salary_evidence_ids: ['p-1'],
  skill_evidence_ids: { SQL: ['p-1'] },
}

const SAMPLE_BRIEF: MarketBrief = {
  summary: 'Strong hiring demand for Data Analysts with SQL and Python.',
  insights: [
    {
      topic: 'Core skills',
      claim: 'SQL appears in 86% of relevant postings.',
      confidence: 'High',
      n_postings: 82,
      evidence_ids: ['p-1'],
    },
  ],
  recommendations: [
    {
      target_title: 'Data Analyst',
      salary_band: 'INR 900,000 – 1,500,000',
      top_skills: ['SQL', 'Python'],
    },
  ],
  outlook: 'Competitive',
  outlook_reason: 'Moderate posting volume with tight skill clustering.',
  run_notes: ['Adzuna GB/IN sample run'],
  evidence_index: {
    'p-1': {
      id: 'p-1',
      title: 'Senior Data Analyst <script>alert(1)</script>',
      company: 'Acme Corp',
      location: 'Bangalore',
      url: 'https://example.com/job/p-1',
    },
  },
  attribution: 'Job postings and salary data powered by The Adzuna API.',
}

describe('BriefReport and InterruptCard', () => {
  it('renders deterministic stats, bars, insights, and forwards evidence clicks', async () => {
    const user = userEvent.setup()
    const onOpenEvidence = vi.fn()

    render(
      <BriefReport
        runId="run-12345678"
        brief={SAMPLE_BRIEF}
        stats={SAMPLE_STATS}
        onDownloadJson={async () => {}}
        onDownloadMarkdown={async () => {}}
        onCopyMarkdown={async () => {}}
        onOpenEvidence={onOpenEvidence}
      />,
    )

    expect(screen.getByText('120')).toBeInTheDocument()
    expect(screen.getByText('95')).toBeInTheDocument()
    expect(screen.getByText('60%')).toBeInTheDocument()
    expect(screen.getByText('Outlook: Competitive')).toBeInTheDocument()
    expect(screen.getAllByText('SQL').length).toBeGreaterThanOrEqual(2)
    expect(screen.getByText('82')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'p-1' }))
    expect(onOpenEvidence).toHaveBeenCalledWith('p-1')
  })

  it('submits clarification answers through InterruptCard and renders locked state when resolved', async () => {
    const user = userEvent.setup()
    const onResume = vi.fn().mockResolvedValue(undefined)

    const { rerender } = render(
      <InterruptCard
        interrupt={{
          interrupt_id: 'int-1',
          kind: 'clarify',
          questions: ['Which city in Texas?'],
          plan: null,
          response_schema: {},
          resolved: false,
        }}
        onResume={onResume}
      />,
    )

    await user.type(screen.getByPlaceholderText('Type your clarification...'), 'Austin, TX')
    await user.click(screen.getByRole('button', { name: /Submit & Continue/i }))
    expect(onResume).toHaveBeenCalledWith('int-1', { answers: ['Austin, TX'] })

    rerender(
      <InterruptCard
        interrupt={{
          interrupt_id: 'int-1',
          kind: 'clarify',
          questions: ['Which city in Texas?'],
          plan: null,
          response_schema: {},
          resolved: true,
        }}
        onResume={onResume}
      />,
    )
    expect(screen.getByText(/Clarification submitted/i)).toBeInTheDocument()
  })

  it('submits a unified single-box chat message via SearchComposer', async () => {
    const user = userEvent.setup()
    const onSubmit = vi.fn().mockResolvedValue(undefined)

    render(<SearchComposer variant="hero" onSubmit={onSubmit} />)

    const box = screen.getByLabelText('Chat message')
    await user.type(box, 'Scout Data Analyst roles in Bangalore')
    await user.click(screen.getByRole('button', { name: /Send message/i }))

    expect(onSubmit).toHaveBeenCalledWith({
      message: 'Scout Data Analyst roles in Bangalore',
      options: undefined,
    })
  })

  it('safely renders BriefReport when evidence_index or optional arrays are omitted', () => {
    const partialBrief = {
      ...SAMPLE_BRIEF,
      evidence_index: undefined,
      recommendations: undefined,
      run_notes: undefined,
    } as unknown as MarketBrief

    render(
      <BriefReport
        runId="run-partial"
        brief={partialBrief}
        stats={SAMPLE_STATS}
        onDownloadJson={async () => {}}
        onDownloadMarkdown={async () => {}}
        onCopyMarkdown={async () => {}}
        onOpenEvidence={() => {}}
      />,
    )

    expect(screen.getByText('Market Intelligence Brief')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'p-1' })).toBeInTheDocument()
  })

  it('saves Groq and Adzuna keys via ApiKeysModal and closes immediately once submitted', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    const onClose = vi.fn()

    render(
      <ApiKeysModal
        open={true}
        initialCredentials={{ groqApiKey: '', adzunaAppId: '', adzunaAppKey: '' }}
        onSaved={onSaved}
        onClose={onClose}
      />,
    )

    await user.type(screen.getByPlaceholderText('gsk_...'), 'gsk_user_key_123456')
    await user.type(screen.getByPlaceholderText('e.g. 7debe44e'), 'adzuna_user_id')
    await user.type(screen.getByPlaceholderText('32-char Adzuna API key'), 'adzuna_user_secret')
    await user.click(screen.getByRole('button', { name: /Save & Continue/i }))

    expect(onSaved).toHaveBeenCalledWith({
      groqApiKey: 'gsk_user_key_123456',
      adzunaAppId: 'adzuna_user_id',
      adzunaAppKey: 'adzuna_user_secret',
    })
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(getApiCredentials()).toEqual({
      groqApiKey: 'gsk_user_key_123456',
      adzunaAppId: 'adzuna_user_id',
      adzunaAppKey: 'adzuna_user_secret',
    })
  })

  it('renders Markdown headings, bold text, and lists safely in chat responses', () => {
    render(
      <MarkdownText
        content={'### How salary stats work\n\n1. **Median** — middle value\n* Clean outliers'}
      />,
    )

    expect(screen.getByRole('heading', { level: 3, name: 'How salary stats work' })).toBeInTheDocument()
    expect(screen.getByText('Median').tagName).toBe('STRONG')
    expect(screen.getByText('Clean outliers').closest('li')).toBeInTheDocument()
  })

  it('displays and edits role, experience, city, variants, and chat instructions in approve_plan', async () => {
    const user = userEvent.setup()
    const onResume = vi.fn().mockResolvedValue(undefined)

    render(
      <InterruptCard
        interrupt={{
          interrupt_id: 'int-plan-1',
          kind: 'approve_plan',
          questions: [],
          plan: {
            role: 'Backend Engineer',
            seniority: '5 years',
            remote: 'onsite',
            location: 'Bangalore',
            country: 'in',
            max_days_old: 30,
            title_variants: ['Backend Engineer', 'Python Backend Developer'],
          },
          response_schema: {},
          resolved: false,
        }}
        onResume={onResume}
      />,
    )

    const roleInput = screen.getByLabelText(/Target Role/i) as HTMLInputElement
    const expInput = screen.getByLabelText(/Experience \/ Seniority/i) as HTMLInputElement
    const cityInput = screen.getByLabelText(/City \/ Location/i) as HTMLInputElement
    expect(roleInput.value).toBe('Backend Engineer')
    expect(expInput.value).toBe('5 years')
    expect(cityInput.value).toBe('Bangalore')

    await user.clear(roleInput)
    await user.type(roleInput, 'Staff Backend Engineer')
    await user.type(
      screen.getByLabelText(/Or edit via chat instructions/i),
      'change city to Pune, 14 days',
    )
    await user.click(screen.getByRole('button', { name: /Approve & Fetch/i }))

    expect(onResume).toHaveBeenCalledWith('int-plan-1', {
      approved: true,
      role: 'Staff Backend Engineer',
      seniority: '5 years',
      remote: 'onsite',
      location: 'Bangalore',
      max_days_old: 30,
      instructions: 'change city to Pune, 14 days',
    })
  })

  it('syncs approve_plan inputs and placeholders when transitioning from clarify interrupt', () => {
    const onResume = vi.fn().mockResolvedValue(undefined)
    const { rerender } = render(
      <InterruptCard
        interrupt={{
          interrupt_id: 'int-clarify-1',
          kind: 'clarify',
          questions: ['What specialization?'],
          plan: null,
          response_schema: {},
          resolved: false,
        }}
        onResume={onResume}
      />,
    )

    rerender(
      <InterruptCard
        interrupt={{
          interrupt_id: 'int-plan-2',
          kind: 'approve_plan',
          questions: [],
          plan: {
            role: 'Backend Engineer',
            seniority: '5 years',
            remote: 'onsite',
            location: 'Bangalore',
            country: 'in',
            max_days_old: 30,
            title_variants: ['Backend Engineer', 'Node.js Developer'],
          },
          response_schema: {},
          resolved: false,
        }}
        onResume={onResume}
      />,
    )

    const roleInput = screen.getByLabelText(/Target Role/i) as HTMLInputElement
    const expInput = screen.getByLabelText(/Experience \/ Seniority/i) as HTMLInputElement
    const cityInput = screen.getByLabelText(/City \/ Location/i) as HTMLInputElement
    expect(roleInput.value).toBe('Backend Engineer')
    expect(roleInput.placeholder).toBe('Backend Engineer')
    expect(expInput.value).toBe('5 years')
    expect(expInput.placeholder).toBe('5 years')
    expect(cityInput.value).toBe('Bangalore')
    expect(cityInput.placeholder).toBe('Bangalore')
  })
})
