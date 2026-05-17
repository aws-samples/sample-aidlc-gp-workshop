import { useState, useEffect, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { fetchTeams, fetchGameConfigPublic } from './api'
import type { Team, GameConfig, StandingsSnapshotEntry } from './types'
import { TEAM_COLORS } from './constants'
import './ProjectorLeaderboard.css'

interface Props {
  onBack: () => void
}

export default function ProjectorLeaderboard({ onBack }: Props) {
  const { t } = useTranslation('leaderboard')
  const [teams, setTeams] = useState<Team[]>([])
  const [gameConfig, setGameConfig] = useState<GameConfig>({ game_locked: false, leaderboard_locked: false })

  const load = useCallback(async () => {
    const [fetchedTeams, c] = await Promise.all([fetchTeams(), fetchGameConfigPublic()])
    setTeams(fetchedTeams)
    setGameConfig(c)
  }, [])

  useEffect(() => {
    load()
    const interval = setInterval(load, 10_000)
    return () => clearInterval(interval)
  }, [load])

  const source: Team[] = (() => {
    if (gameConfig.leaderboard_locked && gameConfig.standings_snapshot) {
      try {
        const snap: StandingsSnapshotEntry[] = JSON.parse(gameConfig.standings_snapshot)
        return snap.map(s => ({
          team_id: s.team_id,
          team_name: s.team_name,
          championship_points: s.championship_points,
          races_completed: s.races_completed,
          position_counts: s.position_counts,
          token_point_penalty: s.token_point_penalty,
          phase: '',
          prd_sections_complete: 0,
          member_count: 0,
          members: [],
        }))
      } catch { /* fall through */ }
    }
    return teams
  })()

  const sorted = [...source].sort((a, b) => {
    const aHas = (a.championship_points ?? 0) > 0 || (a.races_completed ?? 0) > 0
    const bHas = (b.championship_points ?? 0) > 0 || (b.races_completed ?? 0) > 0
    if (aHas !== bHas) return bHas ? 1 : -1
    const aPts = a.championship_points ?? 0
    const bPts = b.championship_points ?? 0
    if (aPts !== bPts) return bPts - aPts
    const aCounts = a.position_counts ?? []
    const bCounts = b.position_counts ?? []
    for (let i = 0; i < Math.max(aCounts.length, bCounts.length); i++) {
      const diff = (bCounts[i] ?? 0) - (aCounts[i] ?? 0)
      if (diff !== 0) return diff
    }
    return 0
  })

  let displayPos = 1
  const rows = sorted.map((team, i) => {
    const active = (team.championship_points ?? 0) > 0 || (team.races_completed ?? 0) > 0
    if (active && i > 0) {
      const prev = sorted[i - 1]
      const prevActive = (prev.championship_points ?? 0) > 0 || (prev.races_completed ?? 0) > 0
      const samePoints = (team.championship_points ?? 0) === (prev.championship_points ?? 0)
      const sameCounts = JSON.stringify(team.position_counts ?? []) === JSON.stringify(prev.position_counts ?? [])
      if (!prevActive || !samePoints || !sameCounts) displayPos = i + 1
    }
    const pts = team.championship_points ?? 0
    const penalty = team.token_point_penalty ?? 0
    const races = team.races_completed ?? 0

    return (
      <div key={team.team_id} data-testid="projector-row" className={`projector-row ${active ? 'active' : ''}`}>
        <div className="projector-pos">{active ? displayPos : '-'}</div>
        <div className="projector-color" style={{ background: TEAM_COLORS[team.team_id] || '#666' }} />
        <div className="projector-name">{team.team_name}</div>
        <div className="projector-points">
          {active ? `${pts} ${t('common:pts')}` : '-'}
          {penalty > 0 && <span className="projector-penalty"> ({'\u2212'}{penalty})</span>}
        </div>
        <div className="projector-races">{active ? `${races} / 24` : ''}</div>
      </div>
    )
  })

  return (
    <div className="projector-leaderboard">
      <div className="projector-header">
        <h1><><span className="gp-red">{t('common:gp')}</span> {t('projector.title')}{gameConfig.leaderboard_locked ? ` ${t('common:final')}` : ''}</></h1>
        <button className="projector-exit" onClick={onBack}>{t('common:exit')}</button>
      </div>
      <div className="projector-table">
        <div className="projector-table-header">
          <div className="projector-pos">{t('projector.pos')}</div>
          <div className="projector-color" />
          <div className="projector-name">{t('projector.team')}</div>
          <div className="projector-points">{t('projector.points')}</div>
          <div className="projector-races">{t('projector.races')}</div>
        </div>
        {rows}
      </div>
    </div>
  )
}
