import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import RaceReplay from './components/RaceReplay'
import BuildMetricsChart from './components/BuildMetricsChart'
import LandingScreen from './components/LandingScreen'
import HandRaiseStrip from './components/HandRaiseStrip'
import GamePausedScreen from './components/GamePausedScreen'
import AdminPortal from './AdminPortal'
import ProjectorLeaderboard from './ProjectorLeaderboard'
import { TOPIC_ICONS } from './data/raceData'
import { signedFetch, presignWebSocketUrl, warmCredentials, refreshCredentials } from './aws-auth'
import type { View, AppMode, Team, Message, Generation, BuildInsightsSummaryItem, AlltimeEntry, GameConfig, StandingsSnapshotEntry } from './types'
import { PHASE_LABELS, WS_URL, STREAM_URL, TEAM_THEMES, TEAM_COLORS } from './constants'
import { fmtTime, formatTokens, shortApproach, parsePrdDecisions, saveSession, saveAppMode, clearSession } from './utils'
import { useSyncedRef } from './hooks/useSyncedRef'
import { initSessionState } from './hooks/useSession'
import { parseSSEStream } from './hooks/useSSEStream'
import './components/BuildMode.css'
import './components/TeamSelectScreen.css'
import type { SSEEvent } from './hooks/useSSEStream'
import * as api from './api'
import { useTranslation } from 'react-i18next'
import LocaleSelector from './components/LocaleSelector'
import { getTranslatedDecisionPoints } from './i18n/decisions'
import './App.css'


const initState = initSessionState

export default function App() {
  const initial = initState()
  const [view, setView] = useState<View>(initial.view)
  const [teams, setTeams] = useState<Team[]>([])
  const [teamsLoading, setTeamsLoading] = useState(true)
  const [selectedTeam, setSelectedTeam] = useState<Team | null>(initial.selectedTeam)
  const [nickname, setNickname] = useState('')
  const [myNickname, setMyNickname] = useState(initial.myNickname)
  const [joinError, setJoinError] = useState<string | null>(null)
  const [joinLoading, setJoinLoading] = useState(false)

  const [messages, setMessages] = useState<Message[]>([])
  const [connected, setConnected] = useState(false)
  const [lockHolder, setLockHolder] = useState<string | null>(null)
  const [, setPhase] = useState('formation_lap')
  const [prdComplete, setPrdComplete] = useState(0)
  const [prdCurrentStep, setPrdCurrentStep] = useState(0)
  const [isProcessing, setIsProcessing] = useState(false)
  const [handPending, setHandPending] = useState(false)
  const [members, setMembers] = useState<string[]>([])
  const [showMembers, setShowMembers] = useState(false)
  const [specNavVisible, setSpecNavVisible] = useState(false)
  const [showLeaderboard, setShowLeaderboard] = useState(false)
  const [showAllTime, setShowAllTime] = useState(false)
  const [allTimeData, setAllTimeData] = useState<AlltimeEntry[]>([])
  const [allTimeLoading, setAllTimeLoading] = useState(false)
  const [timerSecondsLeft, setTimerSecondsLeft] = useState<number | null>(null)
  const [menuOpen, setMenuOpen] = useState(false)

  // Build mode state
  const [appMode, setAppMode] = useState<AppMode>(initial.appMode)
  const [prdLocked, setPrdLocked] = useState(initial.appMode === 'build')
  const [, setPrdReady] = useState(false)
  const [tokenBudget, setTokenBudget] = useState(50000)
  const [generations, setGenerations] = useState<Generation[]>([])
  const [generatePending, setGeneratePending] = useState(false)
  const [showModifyConfirm, setShowModifyConfirm] = useState(false)
  const [chosenMethodology, setChosenMethodology] = useState<'TDD' | 'Diff & Review'>('Diff & Review')

  const [buyPending, setBuyPending] = useState(false)
  const [gameConfig, setGameConfig] = useState<GameConfig>({ game_locked: false, leaderboard_locked: false })

  // PRD tab state
  const [showPrdReview, setShowPrdReview] = useState(false)
  const [previousDecisions, setPreviousDecisions] = useState<string[]>([])
  const [guardrailWarning, setGuardrailWarning] = useState<string | null>(null)


  const selectedTeamRef = useSyncedRef(selectedTeam?.team_id ?? null)
  const wsRef = useRef<WebSocket | null>(null)
  const messagesEndRef = useRef<HTMLDivElement | null>(null)
  const lastSkRef = useRef<string>('')
  const pollIntervalRef = useRef<number | null>(null)
  const lastMsgCountRef = useRef<number>(0)
  const resetEpochRef = useRef<number>(0)
  const messagesStateRef = useSyncedRef(messages)
  const handPendingRef = useSyncedRef(handPending)
  const myNicknameRef = useSyncedRef(myNickname)
  const intentionalCloseRef = useRef(false)
  const prdLockedRef = useRef(initial.appMode === 'build')
  const prdResetRef = useRef(false)
  const appModeRef = useRef<'spec' | 'build'>('spec')
  const unlockPollCountRef = useRef(0)
  const localPrdRef = useRef({ value: -1, ts: 0 })
  const localStepRef = useRef({ value: -1, ts: 0 })
  const narrationRef = useRef<HTMLDivElement | null>(null)
  const streamAbortRef = useRef<AbortController | null>(null)
  const chatStreamAbortRef = useRef<AbortController | null>(null)
  const streamingSkRef = useRef<string | null>(null)
  const [streamingSkState, setStreamingSkState] = useState<string | null>(null)
  const streamFinishedAtRef = useRef(0)
  const draftTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)


  const { t, i18n } = useTranslation(['common', 'build', 'leaderboard'])
  const translatedPoints = getTranslatedDecisionPoints()

  const isSoloPlayer = members.length <= 1
  const canSpeak = isSoloPlayer || lockHolder === myNickname

  // Keep appModeRef in sync for use in poll callback (avoids stale closure)
  useEffect(() => { appModeRef.current = appMode; saveAppMode(appMode) }, [appMode])

  // Pre-warm Cognito credentials on mount
  useEffect(() => { warmCredentials() }, [])

  // Auto-scroll chat
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, isProcessing])

  // Detect PRD_DECISIONS in last assistant message → show sign-off screen
  useEffect(() => {
    if (messages.length === 0 || prdLocked || prdResetRef.current) return
    const last = [...messages].reverse().find(m => m.role === 'assistant')
    if (last && parsePrdDecisions(last.content)) {
      setShowPrdReview(true)
    }
  }, [messages, prdLocked])

  // Auto-scroll narration — stops when user scrolls up, resumes when they scroll to bottom
  const narrationUserScrolledRef = useRef(false)
  useEffect(() => {
    if (narrationRef.current && !narrationUserScrolledRef.current) {
      narrationRef.current.scrollTop = narrationRef.current.scrollHeight
    }
  }, [generations])
  const handleNarrationScroll = useCallback(() => {
    const el = narrationRef.current
    if (!el) return
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 40
    narrationUserScrolledRef.current = !atBottom
  }, [])

  // Apply team color theme as CSS variables
  useEffect(() => {
    const root = document.documentElement
    const theme = selectedTeam ? TEAM_THEMES[selectedTeam.team_id] : null
    if (theme) {
      root.style.setProperty('--gp-red', theme.primary)
      root.style.setProperty('--gp-red-hover', theme.hover)
      root.style.setProperty('--gp-red-glow', theme.glow)
      root.style.setProperty('--accent', theme.primary)
      root.style.setProperty('--accent-hover', theme.hover)
      root.style.setProperty('--accent-glow', theme.glow)
      root.style.setProperty('--user-bubble', theme.bubble)
    }
    return () => {
      root.style.removeProperty('--gp-red')
      root.style.removeProperty('--gp-red-hover')
      root.style.removeProperty('--gp-red-glow')
      root.style.removeProperty('--accent')
      root.style.removeProperty('--accent-hover')
      root.style.removeProperty('--accent-glow')
      root.style.removeProperty('--user-bubble')
    }
  }, [selectedTeam?.team_id])

  // Build elapsed timer — ticks every second while any build is running
  const [buildElapsed, setBuildElapsed] = useState(0)
  const runningGens = generations.filter(g => g.status === 'running')
  const [activeBuildTab, setActiveBuildTab] = useState(0)
  // Reset tab index when running builds change
  useEffect(() => {
    setActiveBuildTab(0)
    narrationUserScrolledRef.current = false
  }, [runningGens.length])
  const activeRunningGen = runningGens[activeBuildTab] || runningGens[0]
  useEffect(() => {
    if (!activeRunningGen) { setBuildElapsed(0); return }
    const startMs = new Date(activeRunningGen.started_at + 'Z').getTime()
    const tick = () => setBuildElapsed(Math.floor((Date.now() - startMs) / 1000))
    tick()
    const id = window.setInterval(tick, 1000)
    return () => clearInterval(id)
  }, [activeRunningGen?.sk, activeRunningGen?.status])

  // PRD question timer — 5min from last assistant message timestamp (server-set, synced across clients)
  const timerEndRef = useRef<number | null>(null)
  useEffect(() => {
    if (messages.length === 0) return
    const last = messages[messages.length - 1]
    if (last.role === 'assistant' && last.timestamp) {
      const msgTime = new Date(last.timestamp + 'Z').getTime()
      timerEndRef.current = msgTime + 5 * 60 * 1000
      const remaining = Math.max(0, Math.round((timerEndRef.current - Date.now()) / 1000))
      setTimerSecondsLeft(remaining > 0 ? remaining : null)
    }
  }, [messages])

  useEffect(() => {
    if (timerSecondsLeft === null || timerSecondsLeft <= 0) return
    const id = window.setInterval(() => {
      const end = timerEndRef.current
      if (!end) { setTimerSecondsLeft(null); return }
      const remaining = Math.max(0, Math.round((end - Date.now()) / 1000))
      setTimerSecondsLeft(remaining)
      if (remaining <= 0) clearInterval(id)
    }, 1000)
    return () => clearInterval(id)
  }, [timerSecondsLeft])

  // Fetch teams
  const fetchTeams = useCallback(async () => {
    try {
      const data = await api.fetchTeams()
      setTeams(data)
    } catch {
      // silently retry
    } finally {
      setTeamsLoading(false)
    }
  }, [])

  const fetchAllTime = useCallback(async () => {
    setAllTimeLoading(true)
    try {
      setAllTimeData(await api.fetchAllTime())
    } catch { /* silently retry */ }
    setAllTimeLoading(false)
  }, [])


  useEffect(() => {
    if (view === 'team-select' || view === 'chat') {
      fetchTeams()
      if (view === 'team-select') {
        api.fetchGameConfigPublic().then(setGameConfig).catch(() => {})
        const interval = setInterval(() => {
          fetchTeams()
          api.fetchGameConfigPublic().then(setGameConfig).catch(() => {})
        }, 5000)
        return () => clearInterval(interval)
      }
    }
  }, [view, fetchTeams])

  const handleLeaveTeam = useCallback(() => {
    intentionalCloseRef.current = true
    wsRef.current?.close()
    streamAbortRef.current?.abort()
    clearSession()
    setView('team-select')
    setSelectedTeam(null)
    setMyNickname('')
    setMessages([])
    lastSkRef.current = ''
    lastMsgCountRef.current = 0
    resetEpochRef.current = 0

    setSpecNavVisible(false)
    setAppMode('spec')
    setPrdLocked(false)
    setPrdReady(false)
    setGenerations([])
    setTokenBudget(50000)
    setPreviousDecisions([])
    setPrdComplete(0)
    setIsProcessing(false)
    setLockHolder(null)
    setMembers([])
    setPhase('formation_lap')
    setTimerSecondsLeft(null)
    setInsightsMessages({})
    setInsightsInput('')
    setInsightsGenerated(new Set())
    setShowPrdReview(false)
    setGeneratePending(false)
  }, [])

  // WebSocket connection
  const connectWs = useCallback(async () => {
    if (!selectedTeam) return
    intentionalCloseRef.current = false
    const wsUrl = await presignWebSocketUrl(WS_URL)
    const ws = new WebSocket(wsUrl)

    ws.onopen = () => {
      setConnected(true)
      ws.send(JSON.stringify({
        action: 'join',
        team_id: selectedTeam.team_id,
        nickname: myNicknameRef.current,
      }))
    }

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        if (data.error) {
          setJoinError(data.error)
        } else if (data.action === 'joined' && data.nickname) {
          const serverNick = data.nickname
          if (serverNick !== myNicknameRef.current) {
            setMyNickname(serverNick)
            myNicknameRef.current = serverNick
            if (selectedTeam) saveSession(selectedTeam.team_id, selectedTeam.team_name, serverNick)
          }
        }
      } catch {
        // ignore
      }
    }

    ws.onclose = () => {
      setConnected(false)
      if (!intentionalCloseRef.current) {
        setTimeout(connectWs, 3000)
      }
    }

    ws.onerror = () => {
      ws.close()
    }

    wsRef.current = ws
  }, [selectedTeam])

  // Debounced draft decision persistence (for real-time sync to teammates)
  const handleDraftUpdate = useCallback((decisionIndex: number, draftValue: string) => {
    if (!selectedTeam) return
    if (draftTimerRef.current) clearTimeout(draftTimerRef.current)
    draftTimerRef.current = setTimeout(() => {
      api.lockPrd(selectedTeam.team_id, {
        action: 'update_progress',
        decision_index: decisionIndex,
        decision_value: draftValue,
      }).catch(() => {})
    }, 400)
  }, [selectedTeam])

  // Polling loop
  const poll = useCallback(async () => {
    if (!selectedTeam) return
    const pollTeamId = selectedTeam.team_id
    try {
      const data = await api.pollMessages(pollTeamId, lastSkRef.current)
      if (!data) return
      // Bail out if user switched teams while fetch was in-flight
      if (selectedTeamRef.current !== pollTeamId) return

      // Detect team reset by another user
      if (data.reset_epoch && resetEpochRef.current && data.reset_epoch !== resetEpochRef.current) {
        handleLeaveTeam()
        return
      }
      if (data.reset_epoch) {
        resetEpochRef.current = data.reset_epoch
      }

      if (data.messages.length > 0) {
        setMessages(prev => {
          const existingSks = new Set(prev.map(m => m.sk))
          // Filter out local optimistic/streaming SKs when deduplicating
          const localSks = new Set(
            prev.filter(m => m.sk.endsWith('#local_user') || m.sk.endsWith('#streaming')).map(m => m.sk)
          )
          const newMsgs = data.messages.filter(m => !existingSks.has(m.sk))

          if (newMsgs.length === 0 && localSks.size === 0) return prev

          // Replace local messages with real DDB messages IN-PLACE to preserve
          // React keys (_stableKey) and avoid unmount/remount flicker.
          if (localSks.size > 0) {
            const usedRealSks = new Set<string>()

            const merged = prev.map(m => {
              if (m.sk.endsWith('#local_user')) {
                const match = newMsgs.find(n => n.role === 'user' && !usedRealSks.has(n.sk))
                if (match) {
                  usedRealSks.add(match.sk)
                  return { ...match, _stableKey: m._stableKey }
                }
                // No real message yet — keep during streaming, drop when done
                return streamingSkRef.current ? m : null
              }
              if (m.sk.endsWith('#streaming')) {
                // Keep streaming placeholder while active
                return streamingSkRef.current ? m : null
              }
              return m
            }).filter((m): m is Message => m !== null)

            // Add remaining new messages that weren't used as replacements
            const mergedSks = new Set(merged.map(m => m.sk))
            const extra = newMsgs.filter(m => !mergedSks.has(m.sk) && !usedRealSks.has(m.sk))
            if (extra.length === 0 && merged.length === prev.length) {
              // Check if anything actually changed
              const changed = merged.some((m, i) => m.sk !== prev[i].sk)
              if (!changed) return prev
            }
            return [...merged, ...extra]
          }

          if (newMsgs.length === 0) return prev
          return [...prev, ...newMsgs]
        })
        lastSkRef.current = data.messages[data.messages.length - 1].sk
      }

      const newLockHolder = data.lock?.nickname ?? null
      setLockHolder(newLockHolder)
      setPhase(data.phase)
      // Accept backend value unless a local update just happened and backend is stale
      const backendPrd = data.prd_sections_complete
      const localPrd = localPrdRef.current
      if (prdResetRef.current) {
        // Modify-spec in progress — keep local prdComplete at 0 until backend confirms reset
        if (backendPrd === 0) {
          prdResetRef.current = false
          setPrdComplete(0)
        }
      } else if (Date.now() - localPrd.ts < 3000 && backendPrd !== localPrd.value) {
        // Stale poll — backend hasn't caught up to our local update yet
      } else {
        setPrdComplete(backendPrd)
      }

      // Cursor (spec_current_step) follows the floor-holder's live position —
      // drops on backward nav even when prd_sections_complete doesn't change.
      const backendStep = data.spec_current_step ?? backendPrd
      const localStep = localStepRef.current
      if (prdResetRef.current) {
        if (backendStep === 0) setPrdCurrentStep(0)
      } else if (Date.now() - localStep.ts < 3000 && backendStep !== localStep.value) {
        // stale — skip
      } else {
        setPrdCurrentStep(backendStep)
      }
      if (data.members) setMembers(data.members)
      if (data.spec_decisions?.length) setPreviousDecisions(data.spec_decisions)
      if (data.spec_started || data.prd_sections_complete > 0) setSpecNavVisible(true)

      // Build mode data
      setPrdLocked(data.prd_locked)
      setPrdReady(data.prd_ready)
      setTokenBudget(data.token_budget)
      if (data.generations) setGenerations(prev => {
        // DDB poll is the single source of truth for all build data.
        // Only preserve local-only entries (optimistic inserts not yet in DDB).
        const pollMap = new Map<string, Generation>(data.generations.map((g: Generation) => [g.sk, g]))
        const merged = new Map<string, Generation>()
        for (const g of data.generations as Generation[]) merged.set(g.sk, g)
        for (const g of prev) {
          if (!pollMap.has(g.sk)) merged.set(g.sk, g)
        }
        return Array.from(merged.values())
      })

      if (data.build_insights_summary) setBuildInsightsSummary(data.build_insights_summary)

      // Propagate admin game-lock state to in-game players so the pause overlay
      // flips on/off within one poll (~1s) without a separate config timer.
      setGameConfig(prev => {
        const next = data.game_locked ?? false
        return prev.game_locked === next ? prev : { ...prev, game_locked: next }
      })

      // Auto-switch to build mode when PRD locks (don't auto-trigger builds —
      // only the player who clicked "Ship to Engineering" creates builds)
      // Skip during modify-spec flow — backend may still report prd_locked before unlock propagates
      if (!prdResetRef.current && data.prd_locked && !prdLockedRef.current) {
        prdLockedRef.current = true
        // Sync methodology from spec_decisions for non-initiating users
        if (data.spec_decisions?.length > 5) {
          const methDecision = (data.spec_decisions[5] || '').toLowerCase()
          setChosenMethodology((methDecision.includes('tdd') || methDecision.includes('test driven')) ? 'TDD' : 'Diff & Review')
        }
        setAppMode('build')
      }
      // Auto-switch ALL team members to spec mode when PRD unlocks (modify-spec by any member)
      if (!prdResetRef.current && !data.prd_locked && prdLockedRef.current) {
        prdLockedRef.current = false
        setPrdLocked(false)
        setPrdComplete(0)
        setPrdCurrentStep(0)
        setShowPrdReview(false)
        setAppMode('spec')
        setSpecNavVisible(true)
        // Use localPrdRef guard (3s) to prevent stale poll data from overriding the
        // reset to 0. Don't use prdResetRef here — it waits for backendPrd===0 which
        // can be missed if the initiating user advances before this user's next poll.
        localPrdRef.current = { value: 0, ts: Date.now() }
        localStepRef.current = { value: 0, ts: Date.now() }
      }
      if (!prdResetRef.current) prdLockedRef.current = data.prd_locked

      // Fallback: if backend says unlocked but user is still in build mode,
      // force-switch after 2 consecutive polls (handles missed transitions)
      if (!data.prd_locked && appModeRef.current === 'build' && !prdResetRef.current) {
        unlockPollCountRef.current++
        if (unlockPollCountRef.current >= 2) {
          unlockPollCountRef.current = 0
          prdLockedRef.current = false
          setPrdLocked(false)
          setPrdComplete(0)
          setPrdCurrentStep(0)
          setShowPrdReview(false)
          setAppMode('spec')
          setSpecNavVisible(true)
          localPrdRef.current = { value: 0, ts: Date.now() }
          localStepRef.current = { value: 0, ts: Date.now() }
        }
      } else {
        unlockPollCountRef.current = 0
      }

      // Clear generatePending when no running generations + refresh leaderboard
      if (data.generations && !data.generations.some(g => g.status === 'running')) {
        setGeneratePending(false)
        generateLockRef.current = false
        if (data.generations.some(g => g.status === 'complete')) fetchTeams()
      }

      // Clear hand-raise pending once we see ourselves as lock holder
      const nick = myNicknameRef.current
      if (handPendingRef.current && newLockHolder === nick) {
        setHandPending(false)
      }

      // Detect if agent is processing (user msg without following assistant msg)
      // Skip when actively streaming or shortly after — DDB write lags behind the streamed response
      if (!streamingSkRef.current && Date.now() - streamFinishedAtRef.current > 3000) {
        const currentMsgs = messagesStateRef.current
        const allMsgs = [...currentMsgs, ...data.messages]
        const totalCount = allMsgs.length
        if (totalCount > lastMsgCountRef.current) {
          const lastMsg = data.messages.length > 0 ? data.messages[data.messages.length - 1] : allMsgs[allMsgs.length - 1]
          setIsProcessing(lastMsg?.role === 'user')
          lastMsgCountRef.current = totalCount
        }
      }
    } catch {
      // retry on next tick
    }
  }, [selectedTeam, handleLeaveTeam])

  useEffect(() => {
    if (view === 'chat' && selectedTeam) {
      connectWs()
      poll()
      pollIntervalRef.current = window.setInterval(poll, 1000)
      return () => {
        wsRef.current?.close()
        if (pollIntervalRef.current) clearInterval(pollIntervalRef.current)
      }
    }
  }, [view, selectedTeam, connectWs, poll])

  // Join handler
  function handleJoin(team: Team) {
    setSelectedTeam(team)
  }

  async function handleEnterPitLane(e: React.FormEvent) {
    e.preventDefault()
    let nick = nickname.trim()
    if (!nick || !selectedTeam) return

    // Deduplicate: if someone with this name is already in the team, append a number
    const taken = new Set(selectedTeam.members || [])
    if (taken.has(nick)) {
      for (let i = 2; i < 100; i++) {
        if (!taken.has(`${nick}${i}`)) { nick = `${nick}${i}`; break }
      }
    }

    setJoinLoading(true)
    setJoinError(null)
    setMyNickname(nick)
    saveSession(selectedTeam.team_id, selectedTeam.team_name, nick)
    if (selectedTeam.phase === 'build') {
      setAppMode('build')
      setPrdLocked(true)
      prdLockedRef.current = true
    }
    setView('chat')
    setJoinLoading(false)
  }

  // Build Insights state (replaces Build Q&A)
  const [insightsMessages, setInsightsMessages] = useState<Record<string, { role: 'assistant' | 'user' | 'guardrail'; content: string }[]>>({})
  const [buildInsightsSummary, setBuildInsightsSummary] = useState<BuildInsightsSummaryItem[]>([])
  const [insightsStreaming, setInsightsStreaming] = useState(false)
  const [insightsGenerated, setInsightsGenerated] = useState<Set<string>>(new Set())
  const [insightsInput, setInsightsInput] = useState('')
  const insightsAbortRef = useRef<AbortController | null>(null)
  const insightsLocaleRef = useRef<Record<string, string>>({})    // genSk → locale insights were rendered in
  const insightsEnglishRef = useRef<Record<string, string>>({})   // genSk → cached English text for re-translation

  // Translate English insights to the user's locale via a secondary LLM call
  async function translateInsights(genSk: string, englishText: string, controller: AbortController) {
    const updateLast = (role: 'assistant' | 'guardrail', content: string) => {
      setInsightsMessages(prev => {
        const msgs = [...(prev[genSk] || [])]
        msgs[msgs.length - 1] = { role, content }
        return { ...prev, [genSk]: msgs }
      })
    }

    updateLast('assistant', t('build:insights.translating'))

    try {
      await refreshCredentials()
      const res = await signedFetch(STREAM_URL, {
        method: 'POST',
        body: JSON.stringify({
          mode: 'translate-insights',
          team_id: selectedTeam!.team_id,
          message: englishText,
          locale: i18n.language,
        }),
        signal: controller.signal,
      })
      if (!res.body) { updateLast('assistant', englishText); return }

      let translated = ''
      await parseSSEStream(res.body, (evt: SSEEvent) => {
        if (evt.type === 'delta' && evt.content) {
          translated += evt.content
          updateLast('assistant', translated)
        } else if (evt.type === 'error' && evt.message) {
          // On translation failure, show the English version
          updateLast('assistant', englishText)
        }
      }, controller.signal)

      if (!translated) {
        updateLast('assistant', englishText)
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        updateLast('assistant', englishText)
      }
    }
  }

  // Stream insights from the build-insights agent (initial analysis or follow-up)
  async function streamInsights(genSk: string, message: string) {
    if (!selectedTeam || insightsStreaming) return

    const isInitial = message === '__INSIGHTS__'
    setInsightsStreaming(true)

    if (!isInitial) {
      setInsightsInput('')
      setInsightsMessages(prev => ({
        ...prev,
        [genSk]: [...(prev[genSk] || []), { role: 'user' as const, content: message }],
      }))
    }

    insightsAbortRef.current?.abort()
    const controller = new AbortController()
    insightsAbortRef.current = controller

    let accumulated = ''

    // Add streaming placeholder
    setInsightsMessages(prev => ({
      ...prev,
      [genSk]: [...(prev[genSk] || []), { role: 'assistant' as const, content: '' }],
    }))

    const updateLast = (role: 'assistant' | 'guardrail', content: string) => {
      setInsightsMessages(prev => {
        const msgs = [...(prev[genSk] || [])]
        msgs[msgs.length - 1] = { role, content }
        return { ...prev, [genSk]: msgs }
      })
    }

    try {
      await refreshCredentials()
      const needsTranslation = i18n.language !== 'en'

      // Show translating placeholder while streaming EN silently when translation needed
      if (needsTranslation) {
        updateLast('assistant', t('build:insights.translating'))
      }

      const res = await signedFetch(STREAM_URL, {
        method: 'POST',
        body: JSON.stringify({
          mode: 'build-insights',
          team_id: selectedTeam.team_id,
          gen_sk: genSk,
          message,
          nickname: myNickname,
          locale: i18n.language,
        }),
        signal: controller.signal,
      })
      if (!res.body) { setInsightsStreaming(false); return }

      await parseSSEStream(res.body, (evt: SSEEvent) => {
        if (evt.type === 'delta' && evt.content) {
          accumulated += evt.content
          // Only show live English text if no translation needed
          if (!needsTranslation) {
            updateLast('assistant', accumulated)
          }
        } else if (evt.type === 'guardrail') {
          updateLast('guardrail', (evt.message as string) || 'Message blocked by content policy.')
        } else if (evt.type === 'error' && evt.message) {
          accumulated = `Error: ${evt.message}`
          updateLast('assistant', accumulated)
        }
      }, controller.signal)

      if (!accumulated) {
        updateLast('assistant', 'No response received.')
      } else if (isInitial) {
        // Cache the English text for potential re-translation on locale switch
        insightsEnglishRef.current[genSk] = accumulated
        if (needsTranslation) {
          await translateInsights(genSk, accumulated, controller)
          insightsLocaleRef.current[genSk] = i18n.language
        } else {
          insightsLocaleRef.current[genSk] = 'en'
        }
      }

      if (isInitial) {
        setInsightsGenerated(prev => new Set(prev).add(genSk))
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        setInsightsMessages(prev => {
          const msgs = [...(prev[genSk] || [])]
          msgs[msgs.length - 1] = { role: 'assistant', content: accumulated || `Failed: ${(e as Error).message}` }
          return { ...prev, [genSk]: msgs }
        })
      }
    } finally {
      setInsightsStreaming(false)
    }
  }

  // Re-translate initial insights when user switches locale on the build page
  useEffect(() => {
    // Find the currently viewed genSk (the active completed build)
    const activeGenSk = generations.find(g => g.status === 'complete')?.sk
    if (!activeGenSk || insightsStreaming) return

    const currentLocale = i18n.language
    const renderedLocale = insightsLocaleRef.current[activeGenSk]
    const englishText = insightsEnglishRef.current[activeGenSk]

    // Only re-translate if insights exist, locale changed, and we have the English source
    if (!renderedLocale || !englishText || renderedLocale === currentLocale) return

    if (currentLocale === 'en') {
      // Switching back to English — just show cached English directly
      setInsightsMessages(prev => {
        const msgs = prev[activeGenSk] || []
        // Replace the first assistant message (the initial analysis)
        const updated = msgs.map((m, i) => (i === 0 && m.role === 'assistant') ? { ...m, content: englishText } : m)
        return { ...prev, [activeGenSk]: updated }
      })
      insightsLocaleRef.current[activeGenSk] = 'en'
    } else {
      // Translate to new locale
      const controller = new AbortController()
      insightsAbortRef.current = controller
      setInsightsStreaming(true)

      // Replace initial analysis with translating placeholder
      setInsightsMessages(prev => {
        const msgs = prev[activeGenSk] || []
        const updated = msgs.map((m, i) => (i === 0 && m.role === 'assistant') ? { ...m, content: t('build:insights.translating') } : m)
        return { ...prev, [activeGenSk]: updated }
      })

      translateInsights(activeGenSk, englishText, controller).then(() => {
        insightsLocaleRef.current[activeGenSk] = currentLocale
        setInsightsStreaming(false)
      })
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [i18n.language])

  // Stream spec agent responses via SSE
  function connectChatStream(message: string) {
    chatStreamAbortRef.current?.abort()
    const controller = new AbortController()
    chatStreamAbortRef.current = controller

    if (!selectedTeam) return

    // Optimistic user message
    const userTs = new Date().toISOString().replace('Z', '')
    const userSk = `MSG#${userTs}#local_user`
    const userStableKey = `local_${Date.now()}_user`
    setMessages(prev => [...prev, {
      sk: userSk,
      _stableKey: userStableKey,
      role: 'user',
      content: message,
      sender_nickname: myNickname,
      timestamp: userTs,
    }])

    // Streaming assistant placeholder
    const assistantSk = `MSG#${userTs}#streaming`
    const assistantStableKey = `local_${Date.now()}_assistant`
    streamingSkRef.current = assistantSk
    setStreamingSkState(assistantSk)
    setMessages(prev => [...prev, {
      sk: assistantSk,
      _stableKey: assistantStableKey,
      role: 'assistant',
      content: '',
      sender_nickname: '',
      timestamp: userTs,
    }])
    setIsProcessing(false) // We show the streaming bubble instead of "Thinking"

    let accumulated = ''
    let lastUIUpdate = 0
    let pendingUpdate: ReturnType<typeof setTimeout> | null = null

    const flushUI = () => {
      pendingUpdate = null
      lastUIUpdate = Date.now()
      const content = accumulated
      setMessages(prev => prev.map(m => m.sk === assistantSk ? { ...m, content } : m))
    }

    const scheduleUI = () => {
      if (pendingUpdate) return
      const elapsed = Date.now() - lastUIUpdate
      if (elapsed >= 150) { flushUI(); return }
      pendingUpdate = setTimeout(flushUI, 150 - elapsed)
    }

    ;(async () => {
      try {
        await refreshCredentials()
        const res = await signedFetch(STREAM_URL, {
          method: 'POST',
          body: JSON.stringify({
            mode: 'chat',
            team_id: selectedTeam.team_id,
            message,
            nickname: myNickname,
            topic_index: prdComplete,
            locale: i18n.language,
          }),
          signal: controller.signal,
        })
        if (!res.body) return

        await parseSSEStream(res.body, (event: SSEEvent) => {
          if (event.type === 'delta') {
            accumulated += (event.content as string) || ''
            scheduleUI()
          } else if (event.type === 'complete') {
            if (pendingUpdate) { clearTimeout(pendingUpdate); pendingUpdate = null }
            const finalContent = accumulated
            streamingSkRef.current = null
            setStreamingSkState(null)
            streamFinishedAtRef.current = Date.now()
            const realSk = event.assistant_sk as string
            setMessages(prev => {
              if (realSk) {
                if (prev.some(m => m.sk === realSk)) {
                  return prev.filter(m => m.sk !== assistantSk)
                }
                return prev.map(m => m.sk === assistantSk ? { ...m, sk: realSk, content: finalContent } : m)
              }
              return prev.map(m => m.sk === assistantSk ? { ...m, content: finalContent } : m)
            })
            if (event.prd_locked) {
              setAppMode('build')
              setGeneratePending(false)
              generateLockRef.current = false
              setTimeout(() => handleGenerate(), 500)
            }
            return 'stop'
          } else if (event.type === 'guardrail') {
            if (pendingUpdate) { clearTimeout(pendingUpdate); pendingUpdate = null }
            streamingSkRef.current = null
            setStreamingSkState(null)
            const msg = (event.message as string) || 'Message blocked by content policy.'
            if (event.replace) {
              // OUTPUT guardrail — replace assistant bubble content, keep user message
              setMessages(prev => prev.map(m => m.sk === assistantSk ? { ...m, content: msg } : m))
            } else {
              // INPUT guardrail — remove both user and assistant bubbles, show banner
              setMessages(prev => prev.filter(m => m.sk !== assistantSk && m.sk !== userSk))
              setGuardrailWarning(msg)
              setTimeout(() => setGuardrailWarning(null), 8000)
            }
            return 'stop'
          } else if (event.type === 'error') {
            if (pendingUpdate) { clearTimeout(pendingUpdate); pendingUpdate = null }
            streamingSkRef.current = null
            setStreamingSkState(null)
            const errMsg = (event.message as string) || 'Agent error'
            setMessages(prev => prev.map(m => m.sk === assistantSk ? { ...m, role: 'error', content: errMsg } : m))
            return 'stop'
          }
        }, controller.signal)
      } catch (err) {
        if ((err as Error).name === 'AbortError') return
        console.error('Chat stream error:', err)
        streamingSkRef.current = null
        setStreamingSkState(null)
        setMessages(prev => prev.map(m => m.sk === assistantSk ? { ...m, role: 'error', content: 'Connection error' } : m))
      }
    })()
  }

  function handleRaiseHand() {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN || handPending) return
    setHandPending(true)
    wsRef.current.send(JSON.stringify({ action: 'raiseHand' }))
  }

  function handleReleaseHand() {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return
    wsRef.current.send(JSON.stringify({ action: 'releaseHand' }))
  }


  // Connect to SSE stream for live build output
  function connectBuildStream(streamUrl: string, genSk: string, version: number, approach?: string, isParallel?: boolean) {
    // Abort prior streams only for single (non-parallel) builds
    if (!isParallel) {
      streamAbortRef.current?.abort()
    }
    const controller = new AbortController()
    if (!isParallel) {
      streamAbortRef.current = controller
    }

    // Optimistic running generation
    setGenerations(prev => {
      const exists = prev.some(g => g.sk === genSk)
      if (exists) return prev
      return [{
        sk: genSk, version, status: 'running' as const,
        tokens_used: 0, tokens_estimated: 0,
        started_at: new Date().toISOString().replace('Z', ''),
        completed_at: '', summary: '', error: '',
        current_output: '', build_events: [],
        approach,
      }, ...prev]
    })

    // SSE stream is only used to trigger the build and detect completion/error.
    // All build output (current_output, build_events, tokens) comes from DDB polling.
    ;(async () => {
      try {
        await refreshCredentials()
        const res = await signedFetch(streamUrl, { signal: controller.signal })
        if (!res.body) return

        await parseSSEStream(res.body, (event: SSEEvent) => {
          if (event.type === 'complete') {
            setGenerations(prev => {
              const updated = prev.map(g => g.sk === genSk ? {
                ...g, status: 'complete' as const,
                tokens_used: (event.tokens_used as number) || 0,
                total_cost_usd: (event.total_cost_usd as number) || undefined,
                num_turns: (event.num_turns as number) || undefined,
                completed_at: new Date().toISOString().replace('Z', ''),
                summary: (event.summary as string) || 'Build complete',
              } : g)
              if (!updated.some(g => g.status === 'running')) {
                setTimeout(() => { setGeneratePending(false); generateLockRef.current = false }, 0)
              }
              return updated
            })
            fetchTeams()
            return 'stop'
          } else if (event.type === 'error') {
            setGenerations(prev => {
              const updated = prev.map(g => g.sk === genSk ? {
                ...g, status: 'failed' as const,
                error: (event.message as string) || 'Build failed',
              } : g)
              if (!updated.some(g => g.status === 'running')) {
                setTimeout(() => { setGeneratePending(false); generateLockRef.current = false }, 0)
              }
              return updated
            })
            return 'stop'
          }
        }, controller.signal)
      } catch (err) {
        if ((err as Error).name === 'AbortError') return
        console.error('Stream error:', err)
      }
    })()
  }

  const generateLockRef = useRef(false)
  async function handleGenerate(approachOverride?: string, methodologyOverride?: string) {
    if (!selectedTeam || generatePending || generateLockRef.current) return
    generateLockRef.current = true
    setGeneratePending(true)
    try {
      const genBody: Record<string, string> = {}
      if (approachOverride) genBody.approaches = approachOverride
      const meth = methodologyOverride || chosenMethodology
      if (meth) genBody.methodology = meth
      const res = await api.generateBuild(selectedTeam.team_id, genBody)
      if (res.ok) {
        const data = await res.json()
        // Parallel builds — connect SSE stream for each
        if (data.parallel_builds && data.parallel_builds.length > 1) {
          // Abort any prior single stream
          streamAbortRef.current?.abort()
          for (const build of data.parallel_builds) {
            if (build.stream_url) {
              connectBuildStream(build.stream_url, build.gen_sk, build.version, build.approach, true)
            }
          }
        } else if (data.stream_url) {
          connectBuildStream(data.stream_url, data.gen_sk, data.version, data.approach)
        }
      } else {
        // 409 = build already running, let poll pick it up
        setGeneratePending(false)
        generateLockRef.current = false
      }
    } catch {
      setGeneratePending(false)
      generateLockRef.current = false
    }
  }

  async function handleBuyTokens() {
    if (!selectedTeam || buyPending) return
    setBuyPending(true)
    try {
      const res = await api.buyTokens(selectedTeam.team_id)
      if (res.ok) {
        const data = await res.json()
        setTokenBudget(data.token_budget)
      }
    } catch {
      // poll will pick it up
    } finally {
      setBuyPending(false)
    }
  }

  const previousBuildInsights = useMemo(() =>
    buildInsightsSummary.map(g => ({ version: g.version, sk: g.sk, insights: g.build_insights })),
    [buildInsightsSummary]
  )

  async function handleModifySpec() {
    if (!selectedTeam) return

    // previousDecisions already populated from poll's spec_decisions — no message scanning needed

    // Unlock PRD + reset progress on backend FIRST (prevents poll from snapping back to build mode)
    try {
      await api.lockPrd(selectedTeam.team_id, { action: 'unlock' })
    } catch { /* poll will catch up */ }

    // Reset spec state
    setPrdLocked(false)
    prdLockedRef.current = false
    prdResetRef.current = true
    setPrdComplete(0)
    setShowPrdReview(false)
    setAppMode('spec')

    setSpecNavVisible(true)
  }






  function renderHandRaiseStrip() {
    if (members.length <= 1) return null
    return (
      <HandRaiseStrip
        canSpeak={canSpeak}
        handPending={handPending}
        lockHolder={lockHolder}
        onRaiseHand={handleRaiseHand}
        onReleaseHand={handleReleaseHand}
      />
    )
  }

  // When leaderboard is locked, use the frozen snapshot for standings
  const leaderboardSource: Team[] = (() => {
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
      } catch { /* fall through to live data */ }
    }
    return teams
  })()

  const leaderboardTeams = [...leaderboardSource].sort((a, b) => {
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

  const budgetExhausted = tokenBudget <= 0

  // Sign Off PRD CTA — show after last assistant message when PRD is ready but not locked


  const leaderboardModal = showLeaderboard ? (
    <>
      <div className="leaderboard-overlay" onClick={() => setShowLeaderboard(false)} />
      <div className="leaderboard-panel">
        <div className="leaderboard-header">
          <h3><span className="gp-red">GP</span> Standings{gameConfig.leaderboard_locked ? ` ${t('common:frozen')}` : ''}</h3>
          <button className="leaderboard-close" onClick={() => setShowLeaderboard(false)}>✕</button>
        </div>
        <div className="leaderboard-rows">
          {(() => {
            let displayPos = 1
            return leaderboardTeams.map((team, i) => {
            const hasPoints = (team.championship_points ?? 0) > 0 || (team.races_completed ?? 0) > 0
            if (hasPoints && i > 0) {
              const prev = leaderboardTeams[i - 1]
              const prevHas = (prev.championship_points ?? 0) > 0 || (prev.races_completed ?? 0) > 0
              const samePoints = (team.championship_points ?? 0) === (prev.championship_points ?? 0)
              const sameCounts = JSON.stringify(team.position_counts ?? []) === JSON.stringify(prev.position_counts ?? [])
              if (!prevHas || !samePoints || !sameCounts) displayPos = i + 1
            }
            const teamColor = TEAM_COLORS[team.team_id] || '#666'
            const topClass = hasPoints && displayPos <= 3 ? ` top-${displayPos}` : ''
            return (
              <div key={team.team_id} className={`leaderboard-row ${hasPoints ? 'has-time' : ''}${topClass}`}>
                <div
                  className="leaderboard-pos"
                  style={hasPoints ? { background: teamColor, color: '#fff' } : undefined}
                >
                  {hasPoints ? displayPos : '-'}
                </div>
                <div className="leaderboard-color" style={{ background: teamColor }} />
                <div className="leaderboard-name">{team.team_name}</div>
                <div className="leaderboard-points">
                  {hasPoints ? `${team.championship_points ?? 0} ${t('common:pts')}` : '-'}
                  {(team.token_point_penalty ?? 0) > 0 && (
                    <span className="leaderboard-penalty"> (−{team.token_point_penalty})</span>
                  )}
                </div>
                <div className="leaderboard-races">
                  {hasPoints ? `${team.races_completed ?? 0}/24` : ''}
                </div>
              </div>
            )
          })
          })()}
        </div>
      </div>
    </>
  ) : null

  const allTimeModal = showAllTime ? (() => {
    const currentTeamId = selectedTeam?.team_id
    const top20 = allTimeData.slice(0, 20)
    const myEntryBeyond = currentTeamId
      ? allTimeData.find((e, i) => i >= 20 && e.team_id === currentTeamId)
      : undefined
    const renderRow = (entry: AlltimeEntry) => {
      const isMe = currentTeamId && entry.team_id === currentTeamId
      return (
        <div key={entry.completed_at} className={`leaderboard-row has-time${isMe ? ' alltime-highlight' : ''}`}>
          <div className="leaderboard-pos">{entry.rank}</div>
          <div className="leaderboard-color" style={{ background: TEAM_COLORS[entry.team_id] || '#666' }} />
          <div className="leaderboard-name">
            {entry.team_name}
            <span className="alltime-approach">{entry.approach}</span>
          </div>
          <div className="leaderboard-points alltime-time">
            {fmtTime(entry.total_time_s)}
            {entry.dnf_count > 0 && <span className="alltime-dnf">{entry.dnf_count} DNF</span>}
          </div>
          <div className="leaderboard-races alltime-date">
            {new Date(entry.completed_at).toLocaleDateString()}
          </div>
        </div>
      )
    }
    return (
      <>
        <div className="leaderboard-overlay" onClick={() => setShowAllTime(false)} />
        <div className="leaderboard-panel">
          <div className="leaderboard-header">
            <h3><span className="gp-red">{t('leaderboard:allTime.title')}</span> {t('leaderboard:allTime.subtitle')}</h3>
            <button className="leaderboard-close" onClick={() => setShowAllTime(false)}>✕</button>
          </div>
          <div className="leaderboard-rows">
            {allTimeLoading ? (
              <div className="alltime-empty"><span className="thinking-dots"><span /><span /><span /></span></div>
            ) : allTimeData.length === 0 ? (
              <div className="alltime-empty">{t('leaderboard:allTime.noRecords')}</div>
            ) : (
              <>
                {top20.map(renderRow)}
                {myEntryBeyond && (
                  <>
                    <div className="alltime-separator">···</div>
                    {renderRow(myEntryBeyond)}
                  </>
                )}
              </>
            )}
          </div>
        </div>
      </>
    )
  })() : null


  // ---- Loading state (prevents flicker on refresh) ----
  if (teamsLoading && view !== 'landing') {
    return (
      <div className="app-loading">
        <div className="build-qa-thinking"><span /><span /><span /></div>
      </div>
    )
  }

  // ---- Landing Screen ----
  if (view === 'landing') {
    return <LandingScreen onStart={() => setView('team-select')} />
  }

  // ---- Admin Portal ----
  if (view === 'admin') {
    return <AdminPortal onBack={() => setView('team-select')} onProjector={() => setView('projector')} />
  }

  // ---- Projector Leaderboard ----
  if (view === 'projector') {
    return <ProjectorLeaderboard onBack={() => setView('admin')} />
  }

  // ---- Game Paused Overlay (admin lock) ----
  // Covers team-select and in-game chat. Admin/projector views stay reachable
  // so the admin can unlock and so projected standings keep rendering.
  if (gameConfig.game_locked && (view === 'team-select' || view === 'chat')) {
    return <GamePausedScreen onAdmin={() => setView('admin')} />
  }

  // ---- Team Select Screen ----
  if (view === 'team-select') {
    return (
      <div className="select-screen">
        <div className="select-locale-selector">
          <LocaleSelector />
        </div>
        <div className="select-header">
          <h1><span className="gp-red">{t('common:gp')}</span> {t('leaderboard:teamSelect.title')}</h1>
          <p className="select-subtitle">{t('leaderboard:teamSelect.subtitle')}</p>
          <div className="select-header-actions">
            <button className="btn-leaderboard" onClick={() => { fetchTeams(); setShowLeaderboard(true) }}>{t('leaderboard:teamSelect.leaderboard')}</button>
            <button className="btn-leaderboard" onClick={() => { fetchAllTime(); setShowAllTime(true) }}>{t('leaderboard:teamSelect.allTimeRecords')}</button>
            <button className="btn-leaderboard" onClick={() => setView('admin')}>{t('leaderboard:teamSelect.admin')}</button>
          </div>
        </div>
        {leaderboardModal}
        {allTimeModal}

        {selectedTeam ? (
          <div className="nickname-modal">
            <div className="nickname-card" style={{ borderColor: TEAM_COLORS[selectedTeam.team_id] || '#666' }}>
              <h3 style={{ color: TEAM_COLORS[selectedTeam.team_id] || '#fff' }}>{selectedTeam.team_name}</h3>
              <p className="nickname-hint">{t('leaderboard:teamSelect.enterName')}</p>
              <form onSubmit={handleEnterPitLane}>
                <input
                  type="text"
                  value={nickname}
                  onChange={e => setNickname(e.target.value)}
                  placeholder={t('leaderboard:teamSelect.nicknamePlaceholder')}
                  maxLength={30}
                  autoFocus
                />
                <div className="nickname-actions">
                  <button type="button" className="btn-secondary" onClick={() => setSelectedTeam(null)}>
                    Back
                  </button>
                  <button type="submit" className="btn-primary" disabled={!nickname.trim() || joinLoading}>
                    {joinLoading ? t('leaderboard:teamSelect.joining') : t('leaderboard:teamSelect.enterRace')}
                  </button>
                </div>
              </form>
              {joinError && <div className="error-banner">{joinError}</div>}
            </div>
          </div>
        ) : (
          <div className="team-grid">
            {teamsLoading ? (
              <div className="loading-message">{t('leaderboard:teamSelect.loadingTeams')}</div>
            ) : (
              <div className="team-grid-inner">
                {teams.map(team => (
                  <button
                    key={team.team_id}
                    className="team-card"
                    onClick={() => handleJoin(team)}
                    style={{ '--team-color': TEAM_COLORS[team.team_id] || '#666' } as React.CSSProperties}
                  >
                    <div className="team-card-stripe" />
                    <div className="team-card-body">
                      <h3>{team.team_name}</h3>
                      <div className="team-card-meta">
                        <span className={`phase-badge ${team.phase.replace(/\s+/g, '_').toLowerCase()}`}>
                          {PHASE_LABELS[team.phase] ?? team.phase.replace(/_/g, ' ')}
                        </span>
                        <span className="member-count">({team.member_count})</span>
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    )
  }

  // ---- Chat Screen ----
  return (
    <div className="app">
      {/* Header */}
      <header className="app-header">
        <div className="header-left">
          <h1>
            <span className="header-title-gp">GP</span> {selectedTeam?.team_name}
          </h1>
          {prdLocked && (
            <div className="mode-tabs">
              <button className={`mode-tab ${appMode === 'spec' ? 'active' : ''}`} onClick={() => setAppMode('spec')}>{t('build:mode.spec')}</button>
              <button className={`mode-tab ${appMode === 'build' ? 'active' : ''}`} onClick={() => setAppMode('build')}>{t('build:mode.build')}</button>
            </div>
          )}
        </div>
        <div className="header-right">
          <span className="nickname-label">{myNickname}</span>
          {!connected && <span className="reconnecting-label">{t('common:reconnecting')}</span>}
          <div className="kebab-wrapper">
            <button className="btn-kebab" onClick={() => setMenuOpen(!menuOpen)}>☰</button>
            {menuOpen && (
              <>
                <div className="kebab-overlay" onClick={() => setMenuOpen(false)} />
                <div className="kebab-menu">
                  <button onClick={() => { fetchTeams(); setShowLeaderboard(true); setMenuOpen(false) }}>
                    {'\uD83C\uDFC6'} {t('leaderboard:kebab.leaderboard')}
                  </button>
                  <button onClick={() => { fetchAllTime(); setShowAllTime(true); setMenuOpen(false) }}>
                    {'\uD83C\uDFC5'} {t('leaderboard:kebab.allTimeRecords')}
                  </button>
                  <button onClick={() => { setShowMembers(true); setMenuOpen(false) }}>
                    {'\uD83D\uDC65'} {t('leaderboard:kebab.members', { count: members.length })}
                  </button>
                  <button onClick={() => { handleLeaveTeam(); setMenuOpen(false) }}>
                    {'\u21A9'} {t('leaderboard:kebab.leaveTeam')}
                  </button>
                  <div className="kebab-locale">
                    <LocaleSelector />
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      </header>
      {leaderboardModal}
      {allTimeModal}

      {/* Main area */}
      <main className="app-main">
        {/* Members panel */}
        {showMembers && (
          <div className="members-overlay" onClick={() => setShowMembers(false)} />
        )}
        <div className={`members-panel ${showMembers ? 'open' : ''}`}>
          <div className="members-panel-header">
            <h3>{t('leaderboard:membersPanel.title')}</h3>
            <button className="members-close" onClick={() => setShowMembers(false)}>✕</button>
          </div>
          <ul className="members-list">
            {members.map(name => (
              <li key={name} className={`member-item ${name === lockHolder ? 'speaking' : ''} ${name === myNickname ? 'is-me' : ''}`}>
                <span className="member-dot" />
                <span className="member-name">{name}</span>
                {name === myNickname && <span className="member-badge">{t('common:you')}</span>}
                {name === lockHolder && <span className="member-badge speaking-badge">{t('common:speaking')}</span>}
              </li>
            ))}
            {members.length === 0 && (
              <li className="member-item empty">{t('leaderboard:membersPanel.noMembers')}</li>
            )}
          </ul>
        </div>

        {/* Spec mode */}
        {appMode === 'spec' && (
          <div className="spec-container">
            {/* Race Replay mode */}
            {(
              <RaceReplay
                key={selectedTeam?.team_id ?? ''}
                teamColor={TEAM_COLORS[selectedTeam?.team_id ?? ''] || '#e10600'}
                messages={messages}
                prdComplete={prdComplete}
                prdCurrentStep={prdCurrentStep}
                onSendMessage={(text: string) => {
                  if (STREAM_URL && appMode === 'spec') {
                    connectChatStream(text)
                  } else if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
                    wsRef.current.send(JSON.stringify({ action: 'sendMessage', message: text }))
                    setIsProcessing(true)
                  }
                }}
                canSpeak={canSpeak}
                isProcessing={isProcessing}
                streamingSk={streamingSkState}
                onShowPrdReview={() => setShowPrdReview(true)}
                prdLocked={prdLocked}
                previousDecisions={previousDecisions}
                onDraftUpdate={handleDraftUpdate}
                guardrailWarning={guardrailWarning}
                onDismissGuardrail={() => setGuardrailWarning(null)}
                skipIntro={specNavVisible}
                specAlreadyStarted={specNavVisible}
                previousBuildInsights={previousBuildInsights}
                onStartSpec={async () => {
                  if (!selectedTeam) return
                  await api.postMessage(selectedTeam.team_id)
                  setSpecNavVisible(true)
                }}
                onProgressUpdate={(completedCount, decisionIndex, decisionValue, currentStep) => {
                  if (!selectedTeam) return
                  const step = currentStep ?? completedCount
                  localPrdRef.current = { value: completedCount, ts: Date.now() }
                  localStepRef.current = { value: step, ts: Date.now() }
                  setPrdComplete(completedCount)
                  setPrdCurrentStep(step)
                  const payload: Record<string, unknown> = {
                    action: 'update_progress',
                    prd_sections_complete: completedCount,
                    spec_current_step: step,
                  }
                  if (decisionIndex !== undefined && decisionValue !== undefined) {
                    payload.decision_index = decisionIndex
                    payload.decision_value = decisionValue
                  }
                  api.lockPrd(selectedTeam.team_id, payload).catch(() => {})
                }}
                onFrontendComplete={async (specDecisions) => {
                  if (!selectedTeam) return
                  const approach = specDecisions?.[4] || ''
                  const methDecision = (specDecisions?.[5] || '').toLowerCase()
                  const meth = (methDecision.includes('tdd') || methDecision.includes('test driven')) ? 'TDD' as const : 'Diff & Review' as const
                  const finalNotes = specDecisions?.[6] || ''
                  setChosenMethodology(meth)
                  setAppMode('build')
                  try {
                    if (finalNotes) {
                      await api.lockPrd(selectedTeam.team_id, { action: 'update_progress', final_notes: finalNotes })
                    }
                    const res = await api.lockPrd(selectedTeam.team_id, { skip_build: true })
                    if (res.ok) {
                      prdLockedRef.current = true
                      setPrdLocked(true)
                      setTimeout(() => handleGenerate(approach, meth), 500)
                    }
                  } catch (err) {
                    console.error('Failed to lock PRD:', err)
                  }
                }}
              />
            )}

            {/* Hand-raise strip in spec mode */}
            {specNavVisible && renderHandRaiseStrip()}


            {/* PRD Sign-Off Screen */}
            {showPrdReview && (() => {
              const lastAssistant = [...messages].reverse().find(m => m.role === 'assistant')
              const decisions = lastAssistant ? parsePrdDecisions(lastAssistant.content) : null
              if (!decisions) return null
              return (
                <div className="prd-review-overlay">
                  <div className="prd-review-card">
                    <h2>{selectedTeam?.team_name} {t('build:header.productSpec')}</h2>
                    <div className="prd-decision-list">
                      {decisions.map((d, i) => (
                        <div key={i} className="prd-decision-item">
                          <span className="prd-decision-icon">{TOPIC_ICONS[d.topic] || '📌'}</span>
                          <div className="prd-decision-body">
                            <span className="prd-decision-topic">{d.topic}</span>
                            <span className="prd-decision-text">{d.decision}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                    <div className="prd-review-actions">
                      <button className="btn-modify" onClick={() => setShowPrdReview(false)}>{t('build:header.modify')}</button>
                      <button className="btn-ship" disabled={!canSpeak} title={!canSpeak ? 'You need the floor to ship' : undefined} onClick={() => {
                        setShowPrdReview(false)
                        // Immediately switch to build mode — don't wait for poll
                        setPrdLocked(true)
                        prdLockedRef.current = true
                        setAppMode('build')
                        // Extract methodology from Coding Methodology decision (topic 7, index 6)
                        const methD = decisions?.find(d => d.topic === 'Coding Methodology')?.decision || ''
                        const methLower = methD.toLowerCase()
                        setChosenMethodology((methLower.includes('tdd') || methLower.includes('test driven')) ? 'TDD' : 'Diff & Review')
                        if (STREAM_URL && appMode === 'spec') {
                          connectChatStream('Ship it!')
                        } else if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
                          wsRef.current.send(JSON.stringify({ action: 'sendMessage', message: 'Ship it!' }))
                          setIsProcessing(true)
                        }
                      }}>Ship to Engineering</button>
                    </div>
                  </div>
                </div>
              )
            })()}
          </div>
        )}

        {/* Build mode */}
        {appMode === 'build' && (
          <div className="build-container">
            {/* Build tabs + content — separated so tabs never disappear */}
            {(() => {
              const displayGens = [...generations].sort((a, b) => b.version - a.version)
              const tabIdx = activeBuildTab < displayGens.length ? activeBuildTab : 0
              const activeGen = displayGens[tabIdx]
              if (!activeGen) return null
              return (
                <>
                  {/* Tab bar — rendered independently from content */}
                  <div className="build-tabs">
                    {displayGens.map((g, i) => (
                      <button
                        key={g.sk}
                        className={`build-tab ${i === tabIdx ? 'active' : ''} ${g.status === 'complete' ? 'complete' : ''} ${g.status === 'failed' ? 'failed' : ''}`}
                        onClick={() => setActiveBuildTab(i)}
                      >
                        {g.status === 'running' && <div className="btn-spinner" />}
                        {g.status === 'complete' && <span className="tab-check">{'\u2713'}</span>}
                        {g.status === 'failed' && <span className="tab-check">{'\u2717'}</span>}
                        {`V${g.version}${g.approach ? ` ${shortApproach(g.approach)}` : ''}`}
                      </button>
                    ))}
                  </div>

                  {/* Active tab content */}
                  {activeGen.status === 'running' && (
                    <div className="build-live">
                      <div className="build-live-header">
                        <div className="build-live-status">
                          <div className="btn-spinner" />
                          <span>
                            {activeGen.approach
                              ? t('build:header.buildingV', { version: `${activeGen.version} ${shortApproach(activeGen.approach)}` })
                              : t('build:header.raceEngineerBuilding', { version: activeGen.version })}
                          </span>
                        </div>
                        <div className="build-live-stats">
                          <div className="build-stat">
                            <span className="build-stat-label">{t('build:header.elapsed')}</span>
                            <span className="build-stat-value">{fmtTime(buildElapsed)}</span>
                          </div>
                          <div className="build-stat">
                            <span className="build-stat-label">{t('build:header.tools')}</span>
                            <span className="build-stat-value">{activeGen.build_events?.filter(e => ['file_write', 'code_exec', 'code_result'].includes(e.event_type)).length || 0}</span>
                          </div>
                        </div>
                      </div>
                      <div className="build-narration-area" ref={narrationRef} onScroll={handleNarrationScroll}>
                        <pre className="build-narration">
                          {activeGen.current_output
                            && !activeGen.current_output.startsWith('Race Engineer is working')
                            && !activeGen.current_output.startsWith('Invoking Race Engineer')
                            && !activeGen.current_output.startsWith('Starting build')
                            ? activeGen.current_output
                            : `${t('build:loading.title')}\n\n` +
                              (buildElapsed < 15 ? t('build:loading.line1') :
                               buildElapsed < 40 ? t('build:loading.line2') :
                               buildElapsed < 70 ? t('build:loading.line3') :
                               buildElapsed < 100 ? t('build:loading.line4') :
                               t('build:loading.line5')) +
                              `\n\n${t('build:loading.autonomous')}`}
                        </pre>
                      </div>
                    </div>
                  )}

                  {activeGen.status === 'complete' && (() => {
                    const latest = activeGen
                    const startMs = new Date(latest.started_at + 'Z').getTime()
                    const endMs = new Date(latest.completed_at + 'Z').getTime()
                    const elapsed = Math.floor((endMs - startMs) / 1000)
                    const genMessages = insightsMessages[latest.sk] || []

                    // Auto-trigger insights generation when viewing a completed build
                    if (!insightsGenerated.has(latest.sk) && !insightsStreaming) {
                      setTimeout(() => streamInsights(latest.sk, '__INSIGHTS__'), 0)
                    }

                    return (
                      <div className="build-complete-card">
                      {/* 1. Build Data Points */}
                      <div className="build-complete-stats">
                        <div className="build-stat">
                          <span className="build-stat-label">{t('build:stats.version')}</span>
                          <span className="build-stat-value">V{latest.version}</span>
                        </div>
                        <div className="build-stat">
                          <span className="build-stat-label">{t('build:stats.time')}</span>
                          <span className="build-stat-value">{fmtTime(elapsed)}</span>
                        </div>
                        {latest.total_race_time_s != null && (
                          <div className="build-stat">
                            <span className="build-stat-label">{t('build:stats.championship')}</span>
                            <span className="build-stat-value">{fmtTime(latest.total_race_time_s)}</span>
                          </div>
                        )}
                        <div className="build-stat">
                          <span className="build-stat-label">{t('build:stats.tokensUsed')}</span>
                          <span className="build-stat-value">{formatTokens(latest.tokens_used)}</span>
                        </div>
                        <div className="build-stat">
                          <span className="build-stat-label">{t('build:stats.budgetLeft')}</span>
                          <span className="build-stat-value">{formatTokens(tokenBudget)}</span>
                        </div>
                        <div className="build-stat">
                          <span className="build-stat-label">{t('build:stats.buildSuccess')}</span>
                          <span className={`build-stat-value ${latest.status === 'complete' ? 'stat-success' : 'stat-failed'}`}>{latest.status === 'complete' ? t('common:yes') : t('common:no')}</span>
                        </div>
                        {(() => {
                          const rankings = teams.find(tm => tm.team_id === selectedTeam?.team_id)?.race_rankings
                          const podiums = rankings?.filter(r => r.position >= 1 && r.position <= 3).length ?? 0
                          return (
                            <div className="build-stat">
                              <span className="build-stat-label">{t('build:stats.podiums')}</span>
                              <span className={`build-stat-value ${podiums > 0 ? 'stat-success' : ''}`}>{podiums}</span>
                            </div>
                          )
                        })()}
                        {latest.total_cost_usd != null && (
                          <div className="build-stat">
                            <span className="build-stat-label">{t('build:stats.cost')}</span>
                            <span className="build-stat-value">${latest.total_cost_usd.toFixed(2)}</span>
                          </div>
                        )}
                      </div>

                      {/* 2. Insights — auto-generated analysis + follow-up chat */}
                      <div className="build-insights-section">
                        <h4 className="build-section-title">{t('build:insights.title')}</h4>
                        {genMessages.length > 0 && (
                          <div className="build-insights-messages">
                            {genMessages.filter((msg, i, arr) =>
                              msg.role !== 'assistant' || msg.content || i === arr.length - 1
                            ).map((msg, i) => (
                              <div key={i} className={`build-qa-msg ${msg.role}`}>
                                {msg.role === 'user' && <span className="build-qa-role">{t('build:insights.roleYou')}</span>}
                                {msg.role === 'guardrail' && <span className="build-qa-role">{t('build:insights.roleGuardrail')}</span>}
                                {msg.role === 'assistant'
                                  ? (msg.content
                                    ? <Markdown remarkPlugins={[remarkGfm]}>{msg.content.replace(/^#{1,2}\s+Build Analysis\b[^\n]*\n*/m, '')}</Markdown>
                                    : <div className="build-qa-thinking"><span /><span /><span /></div>)
                                  : msg.role === 'guardrail'
                                    ? <p className="guardrail-inline">{'\u26A0'} {msg.content}</p>
                                    : <p>{msg.content}</p>}
                              </div>
                            ))}
                          </div>
                        )}
                        {genMessages.length === 0 && (
                          <div className="build-complete-summary">
                            <p className="build-summary-loading"><span className="decision-spinner" /> {t('build:insights.generating')}</p>
                          </div>
                        )}
                        <div className="build-qa-input-row">
                          <input
                            type="text"
                            className="build-qa-input"
                            placeholder={t('build:insights.inputPlaceholder')}
                            value={insightsInput}
                            onChange={e => setInsightsInput(e.target.value)}
                            onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); streamInsights(latest.sk, insightsInput.trim()) } }}
                            disabled={insightsStreaming}
                          />
                          <button
                            className="build-qa-send"
                            disabled={insightsStreaming || !insightsInput.trim()}
                            onClick={() => streamInsights(latest.sk, insightsInput.trim())}
                          >
                            {insightsStreaming ? <div className="btn-spinner" /> : t('build:insights.ask')}
                          </button>
                        </div>
                      </div>

                      {/* 3. Spec Panel (folded) */}
                      {previousDecisions.length > 0 && (
                        <details className="build-race-results">
                          <summary>{t('build:sections.specDecisions')}</summary>
                          <div className="build-section-body">
                            <div className="spec-decisions-list">
                              {translatedPoints.slice(0, 6).map((dp, i) => (
                                <div key={dp.topic} className="spec-decision-row">
                                  <span className="spec-decision-label">{TOPIC_ICONS[dp.topic] || ''} {dp.topic}</span>
                                  <span className="spec-decision-value">{previousDecisions[i] || t('common:na')}</span>
                                </div>
                              ))}
                            </div>
                          </div>
                        </details>
                      )}

                      {/* 4. Build Performance chart */}
                      <BuildMetricsChart
                        generations={generations}
                        teamColor={TEAM_COLORS[selectedTeam?.team_id ?? ''] || '#e10600'}
                      />

                      {/* 5. Race Results (folded) */}
                      {(() => {
                        const myTeamData = teams.find(t => t.team_id === selectedTeam?.team_id)
                        const rankings = myTeamData?.race_rankings
                        if (!rankings || rankings.length === 0) return null
                        return (
                          <details className="build-race-results">
                            <summary>{t('build:sections.raceResults')}</summary>
                            <div className="race-results-grid">
                              {rankings.map(r => (
                                <div key={r.round} className={`race-result-item ${r.position === 0 ? 'dnf' : r.position <= 3 ? 'podium' : ''}`} title={r.position === 0 ? t('build:sections.dnfTooltip') : undefined}>
                                  <span className="race-result-round">R{r.round}</span>
                                  <span className="race-result-name">{r.name.replace(' GP', '')}</span>
                                  <span className="race-result-icon">
                                    {r.position === 1 ? '\uD83C\uDFC6' : r.position === 2 ? '\uD83E\uDD48' : r.position === 3 ? '\uD83E\uDD49' : r.position === 0 ? '\uD83D\uDFE5' : ''}
                                  </span>
                                  <span className="race-result-pos">
                                    {r.position === 0 ? t('build:sections.dnf') : `P${r.position}`}
                                    {r.of > 0 && r.position > 0 ? `/${r.of}` : ''}
                                  </span>
                                  <span className="race-result-pts">{r.points > 0 ? `+${r.points}` : '-'}</span>
                                  <span className="race-result-stops">{r.pit_stops != null ? `${r.pit_stops}s` : ''}</span>
                                  <span className="race-result-fuel">{r.fuel_start ? `${r.fuel_start}kg` : ''}</span>
                                </div>
                              ))}
                            </div>
                          </details>
                        )
                      })()}

                      {/* 6. Championship Standings (folded) */}
                      <details className="build-race-results build-leaderboard">
                        <summary>{t('build:sections.standings')}</summary>
                        <div className="leaderboard-rows">
                          {(() => {
                            let displayPos = 1
                            return leaderboardTeams.map((team, i) => {
                              const hasPoints = (team.championship_points ?? 0) > 0 || (team.races_completed ?? 0) > 0
                              if (hasPoints && i > 0) {
                                const prev = leaderboardTeams[i - 1]
                                const prevHas = (prev.championship_points ?? 0) > 0 || (prev.races_completed ?? 0) > 0
                                const samePoints = (team.championship_points ?? 0) === (prev.championship_points ?? 0)
                                const sameCounts = JSON.stringify(team.position_counts ?? []) === JSON.stringify(prev.position_counts ?? [])
                                if (!prevHas || !samePoints || !sameCounts) displayPos = i + 1
                              }
                              return (
                                <div key={team.team_id} className={`leaderboard-row ${hasPoints ? 'has-time' : ''} ${team.team_id === selectedTeam?.team_id ? 'is-mine' : ''}`}>
                                  <div className="leaderboard-pos">{hasPoints ? displayPos : '-'}</div>
                                  <div className="leaderboard-color" style={{ background: TEAM_COLORS[team.team_id] || '#666' }} />
                                  <div className="leaderboard-name">{team.team_name}</div>
                                  <div className="leaderboard-points">
                                    {hasPoints ? `${team.championship_points ?? 0} ${t('common:pts')}` : '-'}
                                    {(team.token_point_penalty ?? 0) > 0 && (
                                      <span className="leaderboard-penalty"> (−{team.token_point_penalty})</span>
                                    )}
                                  </div>
                                  <div className="leaderboard-races">
                                    {hasPoints ? `${team.races_completed ?? 0}/24` : ''}
                                  </div>
                                </div>
                              )
                            })
                          })()}
                        </div>
                      </details>

                      {/* 7. Code & Build Output (folded) */}
                      <div className="build-foldable-sections">
                        {latest.code_files && latest.code_files.length > 0 && (
                          <details className="build-race-results">
                            <summary>{t('build:sections.generatedCode')}</summary>
                            <div className="build-section-body">
                              <div className="code-files">
                                {latest.code_files.map((file, i) => (
                                  <details key={i} className="code-file">
                                    <summary className="code-file-header">
                                      <span className="code-file-path">{file.path}</span>
                                      <span className="code-file-lines">{file.line_count} {t('common:lines')}</span>
                                    </summary>
                                    <pre className="code-file-content"><code>{file.content}</code></pre>
                                  </details>
                                ))}
                              </div>
                            </div>
                          </details>
                        )}
                        {latest.response && (
                          <details className="build-race-results">
                            <summary>{t('build:sections.fullOutput')}</summary>
                            <div className="build-section-body">
                              <div className="gen-response">
                                <Markdown remarkPlugins={[remarkGfm]}>{latest.response}</Markdown>
                              </div>
                            </div>
                          </details>
                        )}
                        {latest.current_output && (
                          <details className="build-race-results">
                            <summary>{t('build:sections.buildLog')}</summary>
                            <div className="build-section-body">
                              <pre className="build-narration">{latest.current_output}</pre>
                            </div>
                          </details>
                        )}
                      </div>

                    </div>
                  )
                })()}

                {/* Failed build */}
                {generations.length > 0 && generations[0].status === 'failed' && (
                  <div className="build-failed-card">
                    <span className="build-failed-badge">{t('build:sections.buildFailed', { version: generations[0].version })}</span>
                    <div className="gen-error">{generations[0].error}</div>
                  </div>
                )}

                {/* Token budget bar + rebuild */}
                <div className="token-budget-section">
                  <div className="token-budget-header">
                    <span>{t('build:tokens.tokenBudget')}</span>
                    <span className="token-budget-value">{formatTokens(tokenBudget)} {t('build:tokens.remaining')}</span>
                  </div>
                  <div className="token-budget-bar">
                    <div className="token-budget-fill" style={{ width: `${Math.min(100, (tokenBudget / 50000) * 100)}%` }} />
                  </div>
                  <div className="token-buy-row">
                    <button
                      className="btn-buy-tokens"
                      disabled={buyPending}
                      onClick={handleBuyTokens}
                    >
                      {buyPending ? t('build:tokens.purchasing') : t('build:tokens.buyTokens')}
                    </button>
                    <span className="token-buy-terms">
                      {t('build:tokens.penalty')}
                    </span>
                  </div>
                </div>

                <div className="build-actions">
                  {!showModifyConfirm ? (
                    <button
                      className="btn-generate"
                      disabled={budgetExhausted || generatePending || runningGens.length > 0}
                      onClick={() => setShowModifyConfirm(true)}
                      title={budgetExhausted ? 'Purchase more tokens to modify your spec' : undefined}
                    >
                      {t('build:actions.modifySpecRerun')}
                    </button>
                  ) : (
                    <div className="start-confirm">
                      <p className="start-confirm-text">{t('common:confirm.checkTeamReady')}</p>
                      <div className="start-confirm-buttons">
                        <button
                          className="decision-confirm-btn"
                          onClick={() => {
                            setShowModifyConfirm(false)
                            handleModifySpec()
                          }}
                        >
                          {t('common:confirm.yesLetsGo')}
                        </button>
                        <button
                          className="start-confirm-cancel"
                          onClick={() => setShowModifyConfirm(false)}
                        >
                          {t('common:confirm.notYet')}
                        </button>
                      </div>
                    </div>
                  )}
                </div>

                {generations.length === 0 && (
                  <div className="build-empty">
                    <p>{t('build:actions.buildStarting')}</p>
                  </div>
                )}
              </>
            )
          })()}
          </div>
        )}
      </main>
    </div>
  )
}
