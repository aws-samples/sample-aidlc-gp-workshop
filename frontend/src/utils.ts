import type { PrdDecision } from './types'
import { SHORT_APPROACH, SESSION_KEY } from './constants'

export function fmtTime(s: number) {
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = (s % 60).toFixed(0)
  if (h > 0) return `${h}h ${m}min ${sec}s`
  return m > 0 ? `${m}min ${sec}s` : `${sec}s`
}

export function formatTokens(n: number) {
  if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`
  if (n >= 1000) return `${(n / 1000).toFixed(0)}K`
  return `${n}`
}

export function shortApproach(a?: string) { return a ? (SHORT_APPROACH[a] || a) : '' }

export function parsePrdDecisions(content: string): PrdDecision[] | null {
  const match = content.match(/<!-- PRD_DECISIONS: (\[.*?\]) -->/)
  if (!match) return null
  try { return JSON.parse(match[1]) } catch { return null }
}

export function saveSession(teamId: string, teamName: string, nick: string, mode?: string) {
  const existing = loadSession()
  sessionStorage.setItem(SESSION_KEY, JSON.stringify({ teamId, teamName, nick, mode: mode ?? existing?.mode }))
}

export function saveAppMode(mode: string) {
  const existing = loadSession()
  if (existing) sessionStorage.setItem(SESSION_KEY, JSON.stringify({ ...existing, mode }))
}

export function loadSession(): { teamId: string; teamName: string; nick: string; mode?: string } | null {
  try {
    const raw = sessionStorage.getItem(SESSION_KEY)
    if (!raw) return null
    const data = JSON.parse(raw)
    if (data.teamId && data.teamName && data.nick) return data
    return null
  } catch {
    return null
  }
}

export function clearSession() {
  sessionStorage.removeItem(SESSION_KEY)
}
