import { Eye, EyeOff, KeyRound, Trash2, X } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import {
  clearApiCredentials,
  hasAllApiCredentials,
  setApiCredentials,
  type ApiCredentials,
} from '../lib/credentials'

interface ApiKeysModalProps {
  open: boolean
  initialCredentials: ApiCredentials
  onSaved: (creds: ApiCredentials) => void
  onClose: () => void
}

export function ApiKeysModal({
  open,
  initialCredentials,
  onSaved,
  onClose,
}: ApiKeysModalProps) {
  const [groqApiKey, setGroqApiKey] = useState(initialCredentials.groqApiKey)
  const [extraGroqApiKeys, setExtraGroqApiKeys] = useState(
    initialCredentials.extraGroqApiKeys ?? '',
  )
  const [adzunaAppId, setAdzunaAppId] = useState(initialCredentials.adzunaAppId)
  const [adzunaAppKey, setAdzunaAppKey] = useState(initialCredentials.adzunaAppKey)
  const [showSecrets, setShowSecrets] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (!open) {
    return null
  }

  const alreadyConfigured = hasAllApiCredentials(initialCredentials)

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (!groqApiKey.trim() || !adzunaAppId.trim() || !adzunaAppKey.trim()) {
      setError('Please enter Groq API Key, Adzuna App ID, and Adzuna App Key.')
      return
    }
    setError(null)
    const saved = setApiCredentials({
      groqApiKey,
      extraGroqApiKeys,
      adzunaAppId,
      adzunaAppKey,
    })
    onSaved(saved)
    onClose()
  }

  const handleClear = () => {
    clearApiCredentials()
    setGroqApiKey('')
    setExtraGroqApiKeys('')
    setAdzunaAppId('')
    setAdzunaAppKey('')
    onSaved({ groqApiKey: '', extraGroqApiKeys: '', adzunaAppId: '', adzunaAppKey: '' })
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="API Credentials Setup"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4 backdrop-blur-[1px]"
    >
      <div className="w-full max-w-[460px] rounded-xl border rule-strong bg-[hsl(var(--surface-elevated))] p-5 shadow-xl">
        <div className="flex items-center justify-between border-b rule-subtle pb-3">
          <div className="flex items-center gap-2">
            <KeyRound className="h-4 w-4 text-[hsl(var(--fg-primary))]" />
            <h2 className="text-[16px] font-semibold text-[hsl(var(--fg-primary))]">
              Configure API Keys
            </h2>
          </div>
          {alreadyConfigured && (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close API keys dialog"
              className="rounded-lg p-1 text-[hsl(var(--fg-secondary))] hover:bg-[hsl(var(--surface-l2))]"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        <p className="mt-3 text-[13px] leading-relaxed text-[hsl(var(--fg-secondary))]">
          Enter your Groq and Adzuna credentials to run live market intelligence. Keys are stored only
          in your browser and sent per-run via HTTPS headers — never saved to the database.
        </p>

        <form onSubmit={handleSubmit} className="mt-4 space-y-3">
          <label className="block">
            <span className="text-[12px] font-medium text-[hsl(var(--fg-primary))]">
              Groq API Key
            </span>
            <input
              type={showSecrets ? 'text' : 'password'}
              required
              autoComplete="off"
              value={groqApiKey}
              onChange={(e) => setGroqApiKey(e.target.value)}
              placeholder="gsk_..."
              className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-2 font-mono text-[13px] text-[hsl(var(--fg-primary))] outline-none focus:border-[hsl(var(--fg-primary))]"
            />
          </label>

          <label className="block">
            <span className="text-[12px] font-medium text-[hsl(var(--fg-primary))]">
              Extra Groq API Keys (optional, for parallel batches)
            </span>
            <input
              type={showSecrets ? 'text' : 'password'}
              autoComplete="off"
              value={extraGroqApiKeys}
              onChange={(e) => setExtraGroqApiKeys(e.target.value)}
              placeholder="gsk_key2, gsk_key3..."
              className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-2 font-mono text-[13px] text-[hsl(var(--fg-primary))] outline-none focus:border-[hsl(var(--fg-primary))]"
            />
          </label>

          <label className="block">
            <span className="text-[12px] font-medium text-[hsl(var(--fg-primary))]">
              Adzuna App ID
            </span>
            <input
              type="text"
              required
              autoComplete="off"
              value={adzunaAppId}
              onChange={(e) => setAdzunaAppId(e.target.value)}
              placeholder="e.g. 7debe44e"
              className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-2 font-mono text-[13px] text-[hsl(var(--fg-primary))] outline-none focus:border-[hsl(var(--fg-primary))]"
            />
          </label>

          <label className="block">
            <span className="text-[12px] font-medium text-[hsl(var(--fg-primary))]">
              Adzuna App Key
            </span>
            <input
              type={showSecrets ? 'text' : 'password'}
              required
              autoComplete="off"
              value={adzunaAppKey}
              onChange={(e) => setAdzunaAppKey(e.target.value)}
              placeholder="32-char Adzuna API key"
              className="mt-1 w-full rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-2 font-mono text-[13px] text-[hsl(var(--fg-primary))] outline-none focus:border-[hsl(var(--fg-primary))]"
            />
          </label>

          <div className="flex items-center justify-between pt-1 text-[12px]">
            <button
              type="button"
              onClick={() => setShowSecrets((v) => !v)}
              className="inline-flex items-center gap-1.5 text-[hsl(var(--fg-secondary))] hover:text-[hsl(var(--fg-primary))]"
            >
              {showSecrets ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
              {showSecrets ? 'Hide keys' : 'Show keys'}
            </button>

            {alreadyConfigured && (
              <button
                type="button"
                onClick={handleClear}
                className="inline-flex items-center gap-1 text-[hsl(var(--fg-danger))] hover:underline"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Clear saved keys
              </button>
            )}
          </div>

          {error && (
            <p role="alert" className="text-[13px] text-[hsl(var(--fg-danger))]">
              {error}
            </p>
          )}

          <div className="pt-2">
            <button
              type="submit"
              className="w-full rounded-lg bg-[hsl(var(--surface-invert))] py-2.5 text-[14px] font-medium text-[hsl(var(--fg-invert))] transition hover:opacity-90"
            >
              Save &amp; Continue
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
