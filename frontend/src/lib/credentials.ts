const API_KEYS_STORAGE_KEY = 'talent_scout_api_keys'

export interface ApiCredentials {
  groqApiKey: string
  adzunaAppId: string
  adzunaAppKey: string
}

const EMPTY_CREDS: ApiCredentials = {
  groqApiKey: '',
  adzunaAppId: '',
  adzunaAppKey: '',
}

let memoryCreds: ApiCredentials = { ...EMPTY_CREDS }

export function getApiCredentials(): ApiCredentials {
  try {
    const raw = localStorage.getItem(API_KEYS_STORAGE_KEY)
    if (!raw) return memoryCreds
    const parsed = JSON.parse(raw) as Partial<ApiCredentials>
    return {
      groqApiKey: typeof parsed.groqApiKey === 'string' ? parsed.groqApiKey.trim() : '',
      adzunaAppId: typeof parsed.adzunaAppId === 'string' ? parsed.adzunaAppId.trim() : '',
      adzunaAppKey: typeof parsed.adzunaAppKey === 'string' ? parsed.adzunaAppKey.trim() : '',
    }
  } catch {
    return memoryCreds
  }
}

export function setApiCredentials(creds: ApiCredentials): ApiCredentials {
  const normalized: ApiCredentials = {
    groqApiKey: creds.groqApiKey.trim(),
    adzunaAppId: creds.adzunaAppId.trim(),
    adzunaAppKey: creds.adzunaAppKey.trim(),
  }
  memoryCreds = normalized
  try {
    localStorage.setItem(API_KEYS_STORAGE_KEY, JSON.stringify(normalized))
  } catch {
    // Ignore storage unavailability
  }
  return normalized
}

export function clearApiCredentials(): void {
  memoryCreds = { ...EMPTY_CREDS }
  try {
    localStorage.removeItem(API_KEYS_STORAGE_KEY)
  } catch {
    // Ignore storage unavailability
  }
}

export function hasAllApiCredentials(creds: ApiCredentials = getApiCredentials()): boolean {
  return Boolean(
    creds.groqApiKey.trim() && creds.adzunaAppId.trim() && creds.adzunaAppKey.trim(),
  )
}
