import { useState, useEffect, useCallback } from 'react'
import { signInAdmin, signOutAdmin, isAdminAuthenticated } from './aws-auth'
import { fetchGameConfig, updateGameConfig, resetGame } from './api'
import type { GameConfig } from './types'
import './AdminPortal.css'

interface Props {
  onBack: () => void
  onProjector: () => void
}

export default function AdminPortal({ onBack, onProjector }: Props) {
  const [authenticated, setAuthenticated] = useState(isAdminAuthenticated())
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [loginError, setLoginError] = useState('')
  const [loginLoading, setLoginLoading] = useState(false)

  const [config, setConfig] = useState<GameConfig | null>(null)
  const [configLoading, setConfigLoading] = useState(false)
  const [updating, setUpdating] = useState<string | null>(null)
  const [resetConfirm, setResetConfirm] = useState(false)
  const [resetting, setResetting] = useState(false)
  const [statusMsg, setStatusMsg] = useState('')

  const loadConfig = useCallback(async () => {
    setConfigLoading(true)
    try {
      const c = await fetchGameConfig()
      setConfig(c)
    } catch {
      setStatusMsg('Failed to load config')
    } finally {
      setConfigLoading(false)
    }
  }, [])

  useEffect(() => {
    if (authenticated) loadConfig()
  }, [authenticated, loadConfig])

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault()
    setLoginError('')
    setLoginLoading(true)
    try {
      await signInAdmin(username, password)
      setAuthenticated(true)
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Login failed'
      setLoginError(msg)
    } finally {
      setLoginLoading(false)
    }
  }

  const handleLogout = () => {
    signOutAdmin()
    setAuthenticated(false)
    setConfig(null)
  }

  const handleToggle = async (field: keyof GameConfig) => {
    if (!config) return
    setUpdating(field)
    try {
      const updated = await updateGameConfig({ [field]: !config[field] })
      setConfig(updated)
      setStatusMsg(`${field === 'game_locked' ? 'Game lock' : 'Leaderboard lock'} ${updated[field] ? 'enabled' : 'disabled'}`)
    } catch {
      setStatusMsg('Failed to update')
    } finally {
      setUpdating(null)
    }
  }

  const handleReset = async () => {
    setResetting(true)
    try {
      await resetGame()
      setStatusMsg('Game reset complete')
      setResetConfirm(false)
      await loadConfig()
    } catch {
      setStatusMsg('Reset failed')
    } finally {
      setResetting(false)
    }
  }

  // Clear status after 3s
  useEffect(() => {
    if (!statusMsg) return
    const t = setTimeout(() => setStatusMsg(''), 3000)
    return () => clearTimeout(t)
  }, [statusMsg])

  if (!authenticated) {
    return (
      <div className="admin-portal">
        <div className="admin-header">
          <button className="admin-back" onClick={onBack}>Back</button>
          <h1>Admin Portal</h1>
        </div>
        <form className="admin-login" onSubmit={handleLogin}>
          <input
            type="text"
            placeholder="Username"
            value={username}
            onChange={e => setUsername(e.target.value)}
            autoFocus
          />
          <input
            type="password"
            placeholder="Password"
            value={password}
            onChange={e => setPassword(e.target.value)}
          />
          <button type="submit" disabled={loginLoading || !username || !password}>
            {loginLoading ? 'Signing in...' : 'Sign In'}
          </button>
          {loginError && <div className="admin-error">{loginError}</div>}
        </form>
      </div>
    )
  }

  return (
    <div className="admin-portal">
      <div className="admin-header">
        <button className="admin-back" onClick={onBack}>Back</button>
        <h1>Admin Portal</h1>
        <button className="admin-logout" onClick={handleLogout}>Sign Out</button>
      </div>

      {statusMsg && <div className="admin-status">{statusMsg}</div>}

      {configLoading ? (
        <div className="admin-loading">Loading config...</div>
      ) : config ? (
        <div className="admin-dashboard">
          <div className="admin-card">
            <div className="admin-card-info">
              <h3>Projector View</h3>
              <p>Full-screen leaderboard optimised for projectors and large displays.</p>
            </div>
            <button
              className="admin-toggle projector"
              onClick={onProjector}
            >
              Open Projector View
            </button>
          </div>

          <div className="admin-card">
            <div className="admin-card-info">
              <h3>Game Lock</h3>
              <p>When enabled, game is on pause for existing and new players.</p>
            </div>
            <button
              className={`admin-toggle ${config.game_locked ? 'on' : 'off'}`}
              onClick={() => handleToggle('game_locked')}
              disabled={updating === 'game_locked'}
            >
              {config.game_locked ? 'LOCKED — Click to Unlock' : 'UNLOCKED — Click to Lock'}
            </button>
          </div>

          <div className="admin-card">
            <div className="admin-card-info">
              <h3>Leaderboard Lock</h3>
              <p>When enabled, teams cannot start new builds.</p>
            </div>
            <button
              className={`admin-toggle ${config.leaderboard_locked ? 'on' : 'off'}`}
              onClick={() => handleToggle('leaderboard_locked')}
              disabled={updating === 'leaderboard_locked'}
            >
              {config.leaderboard_locked ? 'LOCKED — Click to Unlock' : 'UNLOCKED — Click to Lock'}
            </button>
          </div>

          <div className="admin-section-label">Danger Zone</div>

          <div className="admin-card admin-card-danger">
            <div className="admin-card-info">
              <h3>Reset Game</h3>
              <p>Wipe all teams, messages, builds, and all-time records. This cannot be undone.</p>
            </div>
            {!resetConfirm ? (
              <button className="admin-reset-btn" onClick={() => setResetConfirm(true)}>
                Reset Game
              </button>
            ) : (
              <div className="admin-reset-confirm">
                <p>Are you sure? This deletes everything.</p>
                <div className="admin-reset-actions">
                  <button
                    className="admin-reset-confirm-btn"
                    onClick={handleReset}
                    disabled={resetting}
                  >
                    {resetting ? 'Resetting...' : 'Yes, Reset'}
                  </button>
                  <button
                    className="admin-reset-cancel-btn"
                    onClick={() => setResetConfirm(false)}
                  >
                    Cancel
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      ) : null}
    </div>
  )
}
