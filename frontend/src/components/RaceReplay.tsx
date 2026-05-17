import { useState, useEffect, useRef, useCallback } from 'react'
import { useTranslation, Trans } from 'react-i18next'
import { getTranslatedDecisionPoints } from '../i18n/decisions'
import './RaceReplay.css'
import PitLane from './PitLane'
import TelemetryBar from './TelemetryBar'
import DecisionPanel from './DecisionPanel'
import { DECISION_POINTS } from '../data/raceData'
import type { Message } from '../types'
import { parsePrdDecisions } from '../utils'

interface RaceReplayProps {
  teamColor: string
  messages: Message[]
  prdComplete: number
  prdCurrentStep?: number
  onSendMessage: (text: string) => void
  canSpeak: boolean
  isProcessing: boolean
  streamingSk: string | null
  onShowPrdReview: () => void
  prdLocked: boolean
  previousDecisions?: string[]
  onFrontendComplete?: (decisions: string[]) => void
  onProgressUpdate?: (completedCount: number, decisionIndex: number, decisionValue: string, currentStep?: number) => void
  onDraftUpdate?: (decisionIndex: number, draftValue: string) => void
  guardrailWarning?: string | null
  onDismissGuardrail?: () => void
  onStartSpec: () => Promise<void>
  skipIntro?: boolean
  specAlreadyStarted?: boolean
  previousBuildInsights?: { version: number; sk: string; insights: string }[]
}

const TOPIC_CONFIRMED_RE = /\n?---\n\n.*Topic (\d) of 6 confirmed.*\n\n---\n?/

function stripHtmlComments(content: string): string {
  return content.replace(/<!--.*?-->/gs, '').trim()
}

const CUSTOM_PREFIX = 'CUSTOM:'
function stripCustomPrefix(val: string): string {
  return val.startsWith(CUSTOM_PREFIX) ? val.slice(CUSTOM_PREFIX.length) : val
}

type Phase = 'animating' | 'deciding' | 'waiting'

export default function RaceReplay({
  teamColor,
  messages,
  prdComplete,
  prdCurrentStep,
  onSendMessage,
  canSpeak,
  isProcessing,
  streamingSk,
  onShowPrdReview,
  prdLocked,
  previousDecisions = [],
  onFrontendComplete,
  onProgressUpdate,
  onDraftUpdate,
  guardrailWarning,
  onDismissGuardrail,
  onStartSpec,
  skipIntro = false,
  specAlreadyStarted = false,
  previousBuildInsights,
}: RaceReplayProps) {
  const effectiveCurrentStep = prdCurrentStep ?? prdComplete
  const { t } = useTranslation('spec')
  const [wizardScreen, setWizardScreen] = useState(skipIntro ? 1 : 0)
  const [currentDecision, setCurrentDecision] = useState(0)
  const [phase, setPhase] = useState<Phase>('animating')
  const [decisions, setDecisions] = useState<string[]>(new Array(DECISION_POINTS.length).fill(''))
  const [pushbackText, setPushbackText] = useState<string | null>(null)
  const [customValidated, setCustomValidated] = useState<string | null>(null)
  const [trackProgress, setTrackProgress] = useState(0)
  const [allComplete, setAllComplete] = useState(false)
  const [startPending, setStartPending] = useState(false)
  const [showStartConfirm, setShowStartConfirm] = useState(false)
  const [showShipConfirm, setShowShipConfirm] = useState(false)
  const [finalNotes, setFinalNotes] = useState('')
  const [carouselIdx, setCarouselIdx] = useState(0)

  const decisionsRef = useRef<string[]>(new Array(DECISION_POINTS.length).fill(''))
  const touchStartX = useRef(0)
  const pendingCustomRef = useRef('')
  // Seed refs to latest assistant message SK on mount so old messages from previous
  // build phases are not processed as pushback (e.g. after modify-spec remount)
  const initialLastAstSk = (() => {
    if (messages.length === 0) return ''
    const last = [...messages].reverse().find(m => m.role === 'assistant')
    return last?.sk ?? ''
  })()
  const lastProcessedMsgRef = useRef<string>(initialLastAstSk)
  const lastNonFloorProcessedRef = useRef<string>(initialLastAstSk)
  const prevCanSpeakRef = useRef(canSpeak)
  const initialSyncDone = useRef(false)
  const prevPrdComplete = useRef(prdComplete)
  const maxStepReached = useRef(prdComplete)

  // Auto-advance past intro if spec already in progress (rejoin scenario).
  // Only trigger on prdComplete > 0 (actual spec progress), NOT on skipIntro
  // prop changes — skipIntro comes from specNavVisible which is set by the first
  // poll response when spec_started=true, which would skip the intro for new
  // users joining a team where another member already started the spec.
  const hasAutoAdvanced = useRef(false)
  useEffect(() => {
    if (!hasAutoAdvanced.current && wizardScreen === 0 && prdComplete > 0) {
      hasAutoAdvanced.current = true
      setWizardScreen(1)
    }
  }, [wizardScreen, prdComplete])

  // Reset state when prdComplete drops (modify spec flow)
  useEffect(() => {
    if (prdComplete === 0 && prevPrdComplete.current > 0) {
      setWizardScreen(1)
      setCurrentDecision(0)
      setPhase('animating')
      setDecisions(new Array(DECISION_POINTS.length).fill(''))
      decisionsRef.current = new Array(DECISION_POINTS.length).fill('')
      setPushbackText(null)
      setCustomValidated(null)
      setTrackProgress(0)
      setAllComplete(false)
      setFinalNotes('')
      maxStepReached.current = 0
      // Seed refs to latest assistant msg so old messages aren't re-processed as pushback
      const lastAst = [...messages].reverse().find(m => m.role === 'assistant')
      const sk = lastAst?.sk ?? ''
      lastProcessedMsgRef.current = sk
      lastNonFloorProcessedRef.current = sk
      initialSyncDone.current = false
    }
    prevPrdComplete.current = prdComplete
    if (prdComplete > maxStepReached.current) maxStepReached.current = prdComplete
  }, [prdComplete])

  // Sync previousDecisions (from poll) into local decisions state
  useEffect(() => {
    if (!previousDecisions.length) return
    const next = [...decisionsRef.current]
    let changed = false
    for (let i = 0; i < previousDecisions.length; i++) {
      if (!previousDecisions[i]) continue
      // Always sync for non-floor users; only fill empty for floor holder
      if (!canSpeak || !next[i]) {
        if (next[i] !== previousDecisions[i]) {
          next[i] = previousDecisions[i]
          changed = true
        }
      }
    }
    if (changed) {
      decisionsRef.current = next
      setDecisions(next)
    }
  }, [previousDecisions, canSpeak])

  // Sync customValidated when previousDecision has CUSTOM: prefix
  useEffect(() => {
    const prev = previousDecisions[currentDecision]
    if (prev?.startsWith(CUSTOM_PREFIX)) {
      setCustomValidated(prev.slice(CUSTOM_PREFIX.length))
    } else if (!canSpeak) {
      setCustomValidated(null)
    }
  }, [previousDecisions, currentDecision, canSpeak])

  // Sync state from prdComplete on mount (picks up from backend progress).
  // High-water mark (prdComplete) drives "show summary" + maxStepReached;
  // cursor (effectiveCurrentStep) drives currentDecision so a non-floor user
  // who joins mid-spec lands on the step the team is actively discussing.
  useEffect(() => {
    if (initialSyncDone.current) return
    if (prdComplete > 0 && prdComplete <= 6) {
      const cursor = Math.min(effectiveCurrentStep, 5)
      const dp = DECISION_POINTS[cursor]
      setCurrentDecision(cursor)
      setTrackProgress(prdComplete >= 6 ? 100 : dp.pauseAt)
      maxStepReached.current = Math.max(maxStepReached.current, prdComplete)
      if (prdComplete >= 6) {
        setAllComplete(true)
        setWizardScreen(7)
      } else {
        setPhase('deciding')
      }
      initialSyncDone.current = true
    } else if (messages.length > 0) {
      initialSyncDone.current = true
      const firstPause = DECISION_POINTS[0].pauseAt
      setTimeout(() => {
        setTrackProgress(firstPause)
        setTimeout(() => setPhase('deciding'), 600)
      }, 300)
    }
  }, [prdComplete, effectiveCurrentStep, messages.length])

  // Advance to next question (shared by predefined selections + agent confirmations)
  const autoAdvance = useCallback(() => {
    const nextIdx = currentDecision + 1
    onProgressUpdate?.(nextIdx, currentDecision, stripCustomPrefix(decisionsRef.current[currentDecision] || ''), nextIdx)
    if (nextIdx > maxStepReached.current) maxStepReached.current = nextIdx
    if (nextIdx >= DECISION_POINTS.length) {
      setTrackProgress(100)
      setWizardScreen(7)
      return
    }
    setCurrentDecision(nextIdx)
    setTrackProgress(DECISION_POINTS[nextIdx].pauseAt)
    setPhase('deciding')
  }, [currentDecision, onProgressUpdate])

  // Process incoming messages to detect confirmations and pushback
  useEffect(() => {
    if (messages.length === 0 || phase !== 'waiting') return

    const lastUser = [...messages].reverse().find(m => m.role === 'user')
    const lastAssistant = [...messages].reverse().find(
      m => m.role === 'assistant' && m.sk !== streamingSk
    )
    // Only process assistant messages that arrived AFTER the last user message
    if (!lastAssistant || lastAssistant.sk === lastProcessedMsgRef.current) return
    if (lastUser && lastAssistant.sk < lastUser.sk) return
    lastProcessedMsgRef.current = lastAssistant.sk

    const content = lastAssistant.content

    // Topic confirmation marker from Design Lead
    if (TOPIC_CONFIRMED_RE.test(content)) {
      setPushbackText(null)
      autoAdvance()
      return
    }

    // PRD decisions marker (all complete, sign-off)
    if (parsePrdDecisions(content)) {
      setAllComplete(true)
      setTrackProgress(100)
      onShowPrdReview()
      return
    }

    // No markers — distinguish pushback/info from confirmation
    const isInfoOnly = content.includes('<!-- INFO_ONLY -->')
    const stripped = stripHtmlComments(content)
    if (stripped.trimEnd().endsWith('?') || isInfoOnly) {
      // Pushback or informational answer — agent wants clarification or answered a question
      setPushbackText(stripped)
      setCustomValidated(null)
      setPhase('deciding')
    } else {
      // Agent confirmed — show feedback and enable Confirm
      setPushbackText(stripped)
      const validated = pendingCustomRef.current
      setCustomValidated(validated)
      setPhase('deciding')
      // Sync custom validated text to other users via draft update (prefix so receiver knows it's custom)
      if (validated) {
        const markedValue = `${CUSTOM_PREFIX}${validated}`
        decisionsRef.current[currentDecision] = markedValue
        setDecisions([...decisionsRef.current])
        onDraftUpdate?.(currentDecision, markedValue)
      }
    }
  }, [messages, streamingSk, phase, onShowPrdReview])

  // When losing the floor, seed the non-floor ref so stale messages don't appear
  useEffect(() => {
    if (prevCanSpeakRef.current && !canSpeak) {
      const lastAst = [...messages].reverse().find(m => m.role === 'assistant')
      if (lastAst) lastNonFloorProcessedRef.current = lastAst.sk
      setPushbackText(null)
    }
    prevCanSpeakRef.current = canSpeak
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canSpeak])

  // Surface agent pushback text for non-floor-holders (they never enter 'waiting' phase)
  useEffect(() => {
    if (canSpeak || messages.length === 0) return

    // Anchor: last topic confirmation SK — messages after it belong to the current topic
    let anchorSk = ''
    for (const m of messages) {
      if (m.role === 'assistant' && TOPIC_CONFIRMED_RE.test(m.content)) {
        anchorSk = m.sk
      }
    }

    // Find last user message after the anchor — if none, nobody has spoken yet
    const lastUser = [...messages].reverse().find(m => m.role === 'user' && m.sk > anchorSk)
    if (!lastUser) return

    // Find last non-streaming assistant message after the anchor
    const lastAssistant = [...messages].reverse().find(
      m => m.role === 'assistant' && m.sk !== streamingSk && m.sk > anchorSk
    )
    // Only show if assistant message came AFTER the last user message (it's a response, not stale)
    if (!lastAssistant || lastAssistant.sk < lastUser.sk) return
    if (lastAssistant.sk === lastNonFloorProcessedRef.current) return
    lastNonFloorProcessedRef.current = lastAssistant.sk

    const content = lastAssistant.content

    // Skip topic confirmations and PRD sign-offs (handled by prdComplete sync)
    if (TOPIC_CONFIRMED_RE.test(content)) { setPushbackText(null); return }
    if (parsePrdDecisions(content)) return

    // Surface the agent's response as pushback text
    setPushbackText(stripHtmlComments(content))
  }, [messages, streamingSk, canSpeak, currentDecision])

  // Sync cursor changes from external source (e.g., other player navigated).
  // Uses `effectiveCurrentStep` (spec_current_step) so backward nav propagates —
  // prd_sections_complete is the high-water mark and only moves up.
  useEffect(() => {
    if (!initialSyncDone.current) return
    const target = effectiveCurrentStep
    if (target !== currentDecision && target >= 0 && target <= 6) {
      if (target >= 6) {
        setCurrentDecision(5)
        setTrackProgress(100)
        setAllComplete(true)
        setWizardScreen(7)
      } else {
        setCurrentDecision(target)
        setTrackProgress(DECISION_POINTS[target].pauseAt)
        setPhase('deciding')
        setAllComplete(false)
        if (wizardScreen === 7) setWizardScreen(1)
      }
      setPushbackText(null)
      setCustomValidated(null)
    }
  }, [effectiveCurrentStep])

  // Send custom text to spec agent (chat, not confirm)
  const handleSendCustom = useCallback((text: string) => {
    pendingCustomRef.current = text
    // Snapshot current last assistant SK so the effect ignores pre-existing messages
    const lastAssistant = [...messages].reverse().find(m => m.role === 'assistant')
    if (lastAssistant) lastProcessedMsgRef.current = lastAssistant.sk
    onSendMessage(text)
    setPhase('waiting')
  }, [onSendMessage, messages])

  // Reset from waiting state when guardrail blocks a message
  useEffect(() => {
    if (guardrailWarning && phase === 'waiting') {
      setPhase('deciding')
    }
  }, [guardrailWarning, phase])

  const handleClearCustom = useCallback(() => setCustomValidated(null), [])

  const handleSelect = useCallback((choice: string) => {
    if (!canSpeak) return
    setPushbackText(null)
    setCustomValidated(null)
    decisionsRef.current = [...decisionsRef.current]
    decisionsRef.current[currentDecision] = choice
    setDecisions([...decisionsRef.current])
    autoAdvance()
  }, [canSpeak, currentDecision, autoAdvance])

  const decisionPoint = DECISION_POINTS[Math.min(currentDecision, DECISION_POINTS.length - 1)]
  const translatedPoints = getTranslatedDecisionPoints()
  const translatedDecisionPoint = translatedPoints[Math.min(currentDecision, translatedPoints.length - 1)]
  const isPaused = phase === 'deciding' || phase === 'waiting'

  if (allComplete && prdLocked) {
    return (
      <div className="race-replay">
        <div className="race-replay-complete">
          <PitLane progress={100} paused={false} teamColor={teamColor} currentDecision={DECISION_POINTS.length} />
          <div className="replay-finish-banner">
            <span className="finish-flag">{'\uD83C\uDFC1'}</span>
            <span>{t('specComplete')}</span>
          </div>
        </div>
      </div>
    )
  }

  // Screen 0: Intro carousel — 3 swipeable cards
  const CAROUSEL_TOTAL = 4

  const handleCarouselSwipe = (startX: number, endX: number) => {
    const dx = endX - startX
    if (Math.abs(dx) < 40) return
    if (dx < 0 && carouselIdx < CAROUSEL_TOTAL - 1) setCarouselIdx(carouselIdx + 1)
    if (dx > 0 && carouselIdx > 0) setCarouselIdx(carouselIdx - 1)
  }

  if (wizardScreen === 0) {
    const isLastCard = carouselIdx === CAROUSEL_TOTAL - 1
    return (
      <div className="carousel-fullscreen">
        <div
          className="carousel-viewport"
          onTouchStart={e => { touchStartX.current = e.touches[0].clientX }}
          onTouchEnd={e => { handleCarouselSwipe(touchStartX.current, e.changedTouches[0].clientX) }}
          onMouseDown={e => { touchStartX.current = e.clientX }}
          onMouseUp={e => { handleCarouselSwipe(touchStartX.current, e.clientX) }}
        >
          <div className="carousel-track" style={{ transform: `translateX(-${carouselIdx * 100}%)` }}>
            {/* Card 1: Objective + Steps */}
            <div className="carousel-card">
              <div className="carousel-card-inner">
                <div className="wizard-intro-body">
                  <p className="wizard-intro-sdd-title">{t('carousel.objectiveTitle')}</p>
                  <p>{t('carousel.objectiveP1')}</p>
                  <p>{t('carousel.objectiveP2')}</p>
                  <p className="wizard-intro-highlight">{t('carousel.objectiveHighlight')}</p>
                </div>
                <p className="wizard-intro-sdd-title" style={{ marginTop: '1rem' }}>{t('carousel.stepsTitle')}</p>
                <div className="wizard-intro-steps">
                  <div className="wizard-intro-step">
                    <span className="wizard-intro-step-label">{t('carousel.stepSpec')}</span>
                    <span>{t('carousel.stepSpecDesc')}</span>
                  </div>
                  <div className="wizard-intro-step">
                    <span className="wizard-intro-step-label">{t('carousel.stepBuild')}</span>
                    <span>{t('carousel.stepBuildDesc')}</span>
                  </div>
                  <div className="wizard-intro-step">
                    <span className="wizard-intro-step-label">{t('carousel.stepIterate')}</span>
                    <span>{t('carousel.stepIterateDesc')}</span>
                  </div>
                </div>
                <div className="carousel-swipe-hint">{t('carousel.swipeHint')}</div>
              </div>
            </div>

            {/* Card 2: Race Strategy 101 */}
            <div className="carousel-card">
              <div className="carousel-card-inner">
                <div className="wizard-intro-body">
                  <p className="wizard-intro-sdd-title">{t('carousel.strategy101Title')}</p>
                  <p>{t('carousel.strategy101Intro')}</p>
                  <div className="wizard-intro-steps">
                    <div className="wizard-intro-step">
                      <span className="wizard-intro-step-label">{t('carousel.tyresLabel')}</span>
                      <span>{t('carousel.tyresDesc')}</span>
                    </div>
                    <div className="wizard-intro-step">
                      <span className="wizard-intro-step-label">{t('carousel.pitStopsLabel')}</span>
                      <span><Trans i18nKey="carousel.pitStopsDesc" ns="spec" components={{ strong: <strong /> }} /></span>
                    </div>
                    <div className="wizard-intro-step">
                      <span className="wizard-intro-step-label">{t('carousel.weatherLabel')}</span>
                      <span>{t('carousel.weatherDesc')}</span>
                    </div>
                    <div className="wizard-intro-step">
                      <span className="wizard-intro-step-label">{t('carousel.safetyCarLabel')}</span>
                      <span>{t('carousel.safetyCarDesc')}</span>
                    </div>
                    <div className="wizard-intro-step">
                      <span className="wizard-intro-step-label">{t('carousel.fuelLabel')}</span>
                      <span>{t('carousel.fuelDesc')}</span>
                    </div>
                  </div>
                </div>
                <details className="wizard-intro-details">
                  <summary>{t('carousel.jsonInputSummary')}</summary>
                  <pre className="carousel-code-block">{`{
  "total_laps": 57,
  "base_lap_time": 78.5,
  "pit_lane_time_loss": 22.0,
  "available_compounds": [
    { "name": "SOFT", "base_delta": -0.8,
      "degradation_per_lap": 0.12, "cliff_lap": 18 },
    { "name": "MEDIUM", ... },
    { "name": "HARD", ... },
    { "name": "WET", ... }
  ],
  "fuel_kg_per_lap": 1.5,
  "fuel_effect_per_kg": 0.035,
  "weather_windows": [
    { "start_lap": 20, "end_lap": 35, "probability": 0.6 }
  ],
  "safety_car_windows": [ ... ],
  "pit_traffic_windows": [ ... ]
}`}</pre>
                </details>
              </div>
            </div>

            {/* Card 3: Strategy Output */}
            <div className="carousel-card">
              <div className="carousel-card-inner">
                <div className="wizard-intro-body">
                  <p className="wizard-intro-sdd-title">{t('carousel.outputTitle')}</p>
                  <p>{t('carousel.outputIntro')}</p>
                  <div className="wizard-intro-steps">
                    <div className="wizard-intro-step">
                      <span className="wizard-intro-step-label">{t('carousel.stintsLabel')}</span>
                      <span>{t('carousel.stintsDesc')}</span>
                    </div>
                    <div className="wizard-intro-step">
                      <span className="wizard-intro-step-label">{t('carousel.fuelOutputLabel')}</span>
                      <span>{t('carousel.fuelOutputDesc')}</span>
                    </div>
                  </div>
                  <p style={{ marginTop: '0.5rem' }}>{t('carousel.dnfNote')}</p>
                </div>
                <details className="wizard-intro-details">
                  <summary>{t('carousel.jsonOutputSummary')}</summary>
                  <pre className="carousel-code-block">{`{
  "strategy": [
    { "compound": "MEDIUM", "start_lap": 1, "end_lap": 20 },
    { "compound": "HARD",   "start_lap": 21, "end_lap": 42 },
    { "compound": "SOFT",   "start_lap": 43, "end_lap": 57 }
  ],
  "starting_fuel_kg": 95.0
}`}</pre>
                </details>
              </div>
            </div>

            {/* Card 4: Spec-Driven Development */}
            <div className="carousel-card">
              <div className="carousel-card-inner">
                <div className="wizard-intro-body">
                  <p className="wizard-intro-sdd-title">{t('carousel.sddTitle')}</p>
                  <p>{t('carousel.sddP1')}</p>
                  <p>{t('carousel.sddP2')}</p>
                  <p>{t('carousel.sddP3')}</p>
                  <p className="wizard-intro-highlight">{t('carousel.sddHighlight')}</p>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="carousel-footer">
          <div className="carousel-dots">
            {Array.from({ length: CAROUSEL_TOTAL }, (_, i) => (
              <button
                key={i}
                className={`carousel-dot ${carouselIdx === i ? 'active' : ''}`}
                onClick={() => setCarouselIdx(i)}
              />
            ))}
          </div>

          {isLastCard && (
            <div className="carousel-start-wrapper">
              {specAlreadyStarted ? (
                <button
                  className="decision-confirm-btn"
                  disabled={startPending}
                  onClick={async () => {
                    setStartPending(true)
                    try {
                      await onStartSpec()
                      initialSyncDone.current = true
                      setTrackProgress(DECISION_POINTS[0].pauseAt)
                      setPhase('deciding')
                      setWizardScreen(1)
                    } catch { /* poll will pick it up */ }
                    setStartPending(false)
                  }}
                >
                  {startPending ? t('common:loading') : t('buttons.joinSession')}
                </button>
              ) : !showStartConfirm ? (
                <button
                  className="decision-confirm-btn"
                  onClick={() => setShowStartConfirm(true)}
                >
                  {t('buttons.startSpec')}
                </button>
              ) : (
                <div className="start-confirm">
                  <p className="start-confirm-text">{t('common:confirm.checkTeamReady')}</p>
                  <div className="start-confirm-buttons">
                    <button
                      className="decision-confirm-btn"
                      disabled={startPending}
                      onClick={async () => {
                        setStartPending(true)
                        try {
                          await onStartSpec()
                          initialSyncDone.current = true
                          setTrackProgress(DECISION_POINTS[0].pauseAt)
                          setPhase('deciding')
                          setWizardScreen(1)
                        } catch { /* poll will pick it up */ }
                        setStartPending(false)
                      }}
                    >
                      {startPending ? t('common:loading') : t('common:confirm.yesLetsGo')}
                    </button>
                    <button
                      className="start-confirm-cancel"
                      onClick={() => setShowStartConfirm(false)}
                    >
                      {t('common:confirm.notYet')}
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    )
  }

  // Screen 7: Final notes + summary — uses same layout as decision screens
  if (wizardScreen === 7) {
    return (
      <div className="race-replay">
        <TelemetryBar
          currentDecision={DECISION_POINTS.length - 1}
          decisionPoint={DECISION_POINTS[DECISION_POINTS.length - 1]}
          decisions={decisions}
          teamColor={teamColor}
        />

        <div className="race-replay-track-area">
          <PitLane
            progress={100}
            paused={true}
            teamColor={teamColor}
            currentDecision={DECISION_POINTS.length}
            maxReached={Math.max(maxStepReached.current, prdComplete)}
            onNavigate={canSpeak ? (idx) => {
              if (idx < DECISION_POINTS.length) {
                const prev = decisionsRef.current[idx]
                setCurrentDecision(idx)
                setTrackProgress(DECISION_POINTS[idx].pauseAt)
                setPhase('deciding')
                setPushbackText(null)
                setCustomValidated(prev?.startsWith(CUSTOM_PREFIX) ? prev.slice(CUSTOM_PREFIX.length) : null)
                setWizardScreen(1)
                onProgressUpdate?.(Math.max(idx, prdComplete), idx, stripCustomPrefix(decisionsRef.current[idx] || ''), idx)
              }
            } : undefined}
          />

          <div className="race-replay-decision-overlay">
            <div className="decision-panel">
              <div className="decision-narrative">{t('reviewChoices')}</div>
              <div className="wizard-final-summary">
                {translatedPoints.map((dp, i) => (
                  <div key={i} className="wizard-final-item">
                    <span className="wizard-final-topic">{dp.topic}</span>
                    <span className="wizard-final-choice">{stripCustomPrefix(decisionsRef.current[i] || decisions[i] || '\u2014')}</span>
                  </div>
                ))}
              </div>
              <div className="wizard-final-notes">
                <label htmlFor="final-notes">{t('finalNotesLabel')}</label>
                <textarea
                  id="final-notes"
                  value={finalNotes}
                  onChange={e => setFinalNotes(e.target.value)}
                  placeholder={t('finalNotesPlaceholder')}
                  rows={3}
                  disabled={!canSpeak}
                />
              </div>
              {!showShipConfirm ? (
                <button
                  className="decision-confirm-btn"
                  disabled={!canSpeak}
                  title={!canSpeak ? t('needFloorToShip') : undefined}
                  onClick={() => setShowShipConfirm(true)}
                >
                  {t('buttons.shipToEngineering')}
                </button>
              ) : (
                <div className="start-confirm">
                  <p className="start-confirm-text">{t('common:confirm.checkTeamReady')}</p>
                  <div className="start-confirm-buttons">
                    <button
                      className="decision-confirm-btn"
                      onClick={() => {
                        setAllComplete(true)
                        const finalDecisions = decisionsRef.current.map(stripCustomPrefix)
                        if (finalNotes.trim()) {
                          finalDecisions.push(finalNotes.trim())
                        }
                        onFrontendComplete?.(finalDecisions)
                      }}
                    >
                      {t('common:confirm.yesLetsGo')}
                    </button>
                    <button
                      className="start-confirm-cancel"
                      onClick={() => setShowShipConfirm(false)}
                    >
                      {t('common:confirm.notYet')}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    )
  }

  // Screens 1-6: existing decision wizard
  return (
    <div className="race-replay">
      <TelemetryBar
        currentDecision={currentDecision}
        decisionPoint={decisionPoint}
        decisions={decisions}
        teamColor={teamColor}
      />

      <div className="race-replay-track-area">
        <PitLane
          progress={trackProgress}
          paused={isPaused}
          teamColor={teamColor}
          currentDecision={currentDecision}
          maxReached={Math.max(maxStepReached.current, prdComplete)}
          onNavigate={canSpeak ? (idx) => {
            if (idx < DECISION_POINTS.length) {
              const prev = decisionsRef.current[idx]
              setCurrentDecision(idx)
              setTrackProgress(DECISION_POINTS[idx].pauseAt)
              setPhase('deciding')
              setPushbackText(null)
              setCustomValidated(prev?.startsWith(CUSTOM_PREFIX) ? prev.slice(CUSTOM_PREFIX.length) : null)
              onProgressUpdate?.(Math.max(idx, prdComplete), idx, stripCustomPrefix(decisionsRef.current[idx] || ''), idx)
            }
          } : undefined}
        />

        {(phase === 'deciding' || phase === 'waiting') && (
          <div className="race-replay-decision-overlay">
            <DecisionPanel
              narrative={translatedDecisionPoint.narrative}
              options={translatedDecisionPoint.options}
              optionDescriptions={translatedDecisionPoint.optionDescriptions}
              multiSelect={decisionPoint.multiSelect}
              multiSelectMax={decisionPoint.multiSelectMax}
              multiSelectNote={translatedDecisionPoint.multiSelectNote}
              pushbackText={pushbackText}
              customValidated={customValidated}
              canSpeak={canSpeak}
              onSelect={handleSelect}
              onSendCustom={handleSendCustom}
              onClearCustom={handleClearCustom}
              allDecisions={decisions}
              decisionLabels={translatedPoints}
              currentDecisionIndex={currentDecision}
              onDraftChange={(value) => {
                decisionsRef.current[currentDecision] = value
                setDecisions([...decisionsRef.current])
                onDraftUpdate?.(currentDecision, value)
              }}
              waiting={phase === 'waiting' || isProcessing || !!streamingSk}
              previousDecision={previousDecisions[currentDecision]?.startsWith(CUSTOM_PREFIX) ? undefined : previousDecisions[currentDecision]}
              widgetType={decisionPoint.widgetType}
              sliderMin={decisionPoint.sliderMin}
              sliderMax={decisionPoint.sliderMax}
              sliderLabels={translatedDecisionPoint.sliderLabels}
              guardrailWarning={guardrailWarning}
              onDismissGuardrail={onDismissGuardrail}
              previousBuildInsights={previousBuildInsights}
            />
          </div>
        )}

        {phase === 'animating' && (
          <div className="race-replay-animating-hint">
            <span className="animating-dot" />
            {t('racingToNext')}
          </div>
        )}
      </div>
    </div>
  )
}
