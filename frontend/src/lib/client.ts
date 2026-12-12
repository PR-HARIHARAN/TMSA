const CLIENT_ID_KEY = 'talent_scout_client_id'
let memoryClientId: string | null = null

function generateUuid(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return crypto.randomUUID()
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0
    const v = c === 'x' ? r : (r & 0x3) | 0x8
    return v.toString(16)
  })
}

export function getClientId(): string {
  try {
    const existing = localStorage.getItem(CLIENT_ID_KEY)
    if (existing && existing.trim()) {
      return existing.trim()
    }
    const created = generateUuid()
    localStorage.setItem(CLIENT_ID_KEY, created)
    return created
  } catch {
    if (!memoryClientId) {
      memoryClientId = generateUuid()
    }
    return memoryClientId
  }
}
