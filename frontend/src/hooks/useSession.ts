import { useCallback } from 'react'
import type { View, AppMode, Team } from '../types'
import { saveSession, saveAppMode, loadSession, clearSession } from '../utils'

interface SessionState {
  view: View
  selectedTeam: Team | null
  myNickname: string
  appMode: AppMode
}

export function initSessionState(): SessionState {
  const saved = loadSession()
  if (saved) {
    return {
      view: 'chat',
      selectedTeam: {
        team_id: saved.teamId,
        team_name: saved.teamName,
        phase: 'formation_lap',
        prd_sections_complete: 0,
        member_count: 0,
        members: [],
      },
      myNickname: saved.nick,
      appMode: (saved.mode === 'build' ? 'build' : 'spec') as AppMode,
    }
  }
  return { view: 'landing', selectedTeam: null, myNickname: '', appMode: 'spec' }
}

export function useSessionPersist() {
  const save = useCallback((teamId: string, teamName: string, nick: string, mode?: string) => {
    saveSession(teamId, teamName, nick, mode)
  }, [])

  const saveMode = useCallback((mode: string) => {
    saveAppMode(mode)
  }, [])

  const clear = useCallback(() => {
    clearSession()
  }, [])

  return { save, saveMode, clear }
}
