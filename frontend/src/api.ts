import { signedFetch, adminSignedFetch } from './aws-auth'
import { API_URL } from './constants'
import type { Team, PollData, GameConfig } from './types'
import { getLocale } from './i18n'

function withLocaleHeaders(init?: RequestInit): RequestInit {
  const locale = getLocale()
  const headers = new Headers(init?.headers)
  headers.set('Accept-Language', locale)
  return { ...init, headers }
}

export async function fetchTeams(): Promise<Team[]> {
  const res = await signedFetch(`${API_URL}/teams`, withLocaleHeaders())
  if (!res.ok) return []
  const data = await res.json()
  return data.filter((t: Team) => !t.team_id.startsWith('loadtest'))
}

export async function fetchAllTime() {
  const res = await signedFetch(`${API_URL}/alltime-leaderboard`, withLocaleHeaders())
  if (!res.ok) return []
  return res.json()
}

export async function pollMessages(teamId: string, since: string): Promise<PollData | null> {
  const sinceParam = since ? `?since=${encodeURIComponent(since)}` : ''
  const res = await signedFetch(`${API_URL}/teams/${teamId}/messages${sinceParam}`, withLocaleHeaders())
  if (!res.ok) return null
  return res.json()
}

export async function lockPrd(teamId: string, body: Record<string, unknown>) {
  return signedFetch(`${API_URL}/teams/${teamId}/lock-prd`, withLocaleHeaders({
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }))
}

export async function generateBuild(teamId: string, body?: Record<string, string>) {
  const fetchOpts: RequestInit = { method: 'POST' }
  if (body && Object.keys(body).length > 0) {
    fetchOpts.headers = { 'Content-Type': 'application/json' }
    fetchOpts.body = JSON.stringify(body)
  }
  return signedFetch(`${API_URL}/teams/${teamId}/generate`, withLocaleHeaders(fetchOpts))
}

export async function buyTokens(teamId: string) {
  return signedFetch(`${API_URL}/teams/${teamId}/buy-tokens`, withLocaleHeaders({ method: 'POST' }))
}

export async function postMessage(teamId: string) {
  return signedFetch(`${API_URL}/teams/${teamId}/messages`, withLocaleHeaders({ method: 'POST' }))
}

// -- Game Config (public read) -----------------------------------------------

export async function fetchGameConfigPublic(): Promise<GameConfig> {
  const res = await signedFetch(`${API_URL}/admin/game-config`, withLocaleHeaders())
  if (!res.ok) return { game_locked: false, leaderboard_locked: false }
  return res.json()
}

// -- Admin API ---------------------------------------------------------------

export async function fetchGameConfig(): Promise<GameConfig> {
  const res = await adminSignedFetch(`${API_URL}/admin/game-config`)
  if (!res.ok) throw new Error('Failed to fetch game config')
  return res.json()
}

export async function updateGameConfig(config: Partial<GameConfig>): Promise<GameConfig> {
  const res = await adminSignedFetch(`${API_URL}/admin/game-config`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(config),
  })
  if (!res.ok) throw new Error('Failed to update game config')
  return res.json()
}

export async function resetGame(): Promise<void> {
  const res = await adminSignedFetch(`${API_URL}/reset-game`, { method: 'POST' })
  if (!res.ok) throw new Error('Failed to reset game')
}
