import { useState, useEffect, useRef, useCallback } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { TOPIC_ICONS, type DecisionPoint } from '../data/raceData'
import { useTranslation } from 'react-i18next'

interface DecisionPanelProps {
  narrative: string
  options: string[]
  optionDescriptions?: string[]
  multiSelect?: boolean
  multiSelectNote?: string
  multiSelectMax?: number
  pushbackText: string | null
  customValidated: string | null
  onSelect: (choice: string) => void
  onSendCustom: (text: string) => void
  onClearCustom: () => void
  onDraftChange?: (value: string) => void
  canSpeak?: boolean
  waiting: boolean
  previousDecision?: string
  widgetType?: 'cards' | 'slider' | 'rank'
  sliderMin?: number
  sliderMax?: number
  sliderLabels?: Record<number, string>
  guardrailWarning?: string | null
  onDismissGuardrail?: () => void
  allDecisions?: string[]
  decisionLabels?: DecisionPoint[]
  currentDecisionIndex?: number
  previousBuildInsights?: { version: number; sk: string; insights: string }[]
}

/** Find the option whose keywords best overlap with the given text */
function bestMatch(text: string, options: string[]): string | null {
  if (!text || options.length === 0) return null
  // Exact match first
  const exact = options.find(o => o === text)
  if (exact) return exact
  // Keyword overlap scoring
  const words = new Set(text.toLowerCase().replace(/[^a-z0-9\s]/g, '').split(/\s+/).filter(w => w.length > 2))
  let best: string | null = null
  let bestScore = 0
  for (const opt of options) {
    const optWords = opt.toLowerCase().replace(/[^a-z0-9\s]/g, '').split(/\s+/).filter(w => w.length > 2)
    const score = optWords.filter(w => words.has(w)).length
    if (score > bestScore) {
      bestScore = score
      best = opt
    }
  }
  return bestScore >= 2 ? best : null
}

function stripPrefix(val: string): string {
  return val.startsWith('CUSTOM:') ? val.slice(7) : val
}

const OPTION_ICONS = [
  '\uD83C\uDFCE\uFE0F', // racing car
  '\u26A1',              // lightning
  '\uD83C\uDFAF',       // target
  '\uD83D\uDD27',       // wrench
  '\uD83D\uDCA1',       // light bulb
]

export default function DecisionPanel({ narrative, options, optionDescriptions, multiSelect, multiSelectMax, multiSelectNote, pushbackText, customValidated, onSelect, onSendCustom, onClearCustom, onDraftChange, canSpeak, waiting, previousDecision, widgetType, sliderMin, sliderMax, sliderLabels, guardrailWarning, onDismissGuardrail, allDecisions, decisionLabels, currentDecisionIndex, previousBuildInsights }: DecisionPanelProps) {
  const { t } = useTranslation('spec')
  // Spec answer controls (cards, slider, rank, confirm) locked when waiting OR not floor holder
  const specLocked = waiting || (canSpeak === false)
  // Text input: locked only when waiting for a response
  const chatLocked = waiting
  const [selected, setSelected] = useState<string | null>(null)
  const [multiSelected, setMultiSelected] = useState<Set<string>>(new Set())
  const [customText, setCustomText] = useState('')
  const [sliderValue, setSliderValue] = useState<number>(
    sliderMin && sliderMax ? Math.ceil((sliderMin + sliderMax) / 2) : 5
  )
  const [rankOrder, setRankOrder] = useState<string[]>([])
  const [dragIdx, setDragIdx] = useState<number | null>(null)
  const [dragOverIdx, setDragOverIdx] = useState<number | null>(null)
  const [insightsTab, setInsightsTab] = useState(0)
  const touchStartY = useRef<number>(0)
  const touchIdx = useRef<number | null>(null)

  // Default to most recent build tab when insights array changes
  useEffect(() => {
    if (previousBuildInsights && previousBuildInsights.length > 0) {
      setInsightsTab(previousBuildInsights.length - 1)
    }
  }, [previousBuildInsights?.length])

  // Pre-populate custom input when returning to a question with a previous custom decision
  useEffect(() => {
    if (customValidated) setCustomText(customValidated)
  }, [customValidated])

  // Reset state when the question changes — pre-select from previous decision if available
  useEffect(() => {
    setSelected(null)
    setMultiSelected(new Set())
    setCustomText(customValidated ?? '')
    setDragIdx(null)
    setDragOverIdx(null)

    if (sliderMin && sliderMax) {
      setSliderValue(Math.ceil((sliderMin + sliderMax) / 2))
    }
    setRankOrder([...options])

    if (!previousDecision) return

    if (widgetType === 'slider' && sliderMin != null && sliderMax != null) {
      // Parse "Risk tolerance: 7/10 (aggressive)" or "Weather gamble: 3/5"
      const numMatch = previousDecision.match(/(\d+)\/\d+/)
      if (numMatch) {
        const val = parseInt(numMatch[1], 10)
        if (val >= sliderMin && val <= sliderMax) setSliderValue(val)
      }
    } else if (widgetType === 'rank') {
      // Parse "Priority ranking: 1. Track position... | 2. Tyre life..."
      const rankMatch = previousDecision.match(/\d+\.\s+[^|]+/g)
      if (rankMatch) {
        const ranked = rankMatch.map(r => r.replace(/^\d+\.\s+/, '').trim())
        // Match each ranked item to an option by keyword overlap
        const reordered = ranked
          .map(r => bestMatch(r, options))
          .filter((o): o is string => o !== null)
        // Append any unmatched options at the end
        const remaining = options.filter(o => !reordered.includes(o))
        if (reordered.length > 0) setRankOrder([...reordered, ...remaining])
      }
    } else if (multiSelect) {
      // Match " + " separated choices
      const parts = previousDecision.split(/\s*\+\s*/)
      const matched = new Set<string>()
      for (const part of parts) {
        const m = bestMatch(part.trim(), options)
        if (m) matched.add(m)
      }
      if (matched.size > 0) setMultiSelected(matched)
    } else {
      // Single card — find best matching option
      const match = bestMatch(previousDecision, options)
      if (match) setSelected(match)
    }
  }, [narrative])

  // Live-sync widget state from remote draft when user doesn't have the floor
  useEffect(() => {
    if (canSpeak || !previousDecision) return
    if (widgetType === 'slider' && sliderMin != null && sliderMax != null) {
      const numMatch = previousDecision.match(/(\d+)\/\d+/)
      if (numMatch) {
        const val = parseInt(numMatch[1], 10)
        if (val >= sliderMin && val <= sliderMax) setSliderValue(val)
      }
    } else if (widgetType === 'rank') {
      const rankMatch = previousDecision.match(/\d+\.\s+[^|]+/g)
      if (rankMatch) {
        const ranked = rankMatch.map(r => r.replace(/^\d+\.\s+/, '').trim())
        const reordered = ranked
          .map(r => bestMatch(r, options))
          .filter((o): o is string => o !== null)
        const remaining = options.filter(o => !reordered.includes(o))
        if (reordered.length > 0) setRankOrder([...reordered, ...remaining])
      }
    } else if (multiSelect) {
      const parts = previousDecision.split(/\s*\+\s*/)
      const matched = new Set<string>()
      for (const part of parts) {
        const m = bestMatch(part.trim(), options)
        if (m) matched.add(m)
      }
      if (matched.size > 0) setMultiSelected(matched)
    } else {
      const match = bestMatch(previousDecision, options)
      if (match) setSelected(match)
    }
  }, [previousDecision, canSpeak])

  const handleCardClick = (opt: string) => {
    if (specLocked) return
    onClearCustom()
    if (multiSelect) {
      setMultiSelected(prev => {
        const next = new Set(prev)
        if (next.has(opt)) next.delete(opt)
        else if (!multiSelectMax || next.size < multiSelectMax) next.add(opt)
        if (onDraftChange && next.size > 0) {
          onDraftChange(options.filter(o => next.has(o)).join(' + '))
        }
        return next
      })
      setCustomText('')
    } else {
      setSelected(opt)
      onDraftChange?.(opt)
    }
  }

  const handleConfirm = () => {
    if (specLocked) return
    // Agent-validated custom input takes priority — prefix so decisionsRef preserves custom marker
    if (customValidated) {
      onSelect(`CUSTOM:${customValidated}`)
      return
    }
    if (widgetType === 'slider') {
      const label = sliderLabels?.[sliderValue] || ''
      const topic = narrative.includes('risk') || narrative.includes('Risk') ? 'Risk tolerance' : 'Weather gamble'
      const suffix = label ? ` (${label.toLowerCase()})` : ''
      onSelect(`${topic}: ${sliderValue}/${sliderMax}${suffix}`)
      return
    }
    if (widgetType === 'rank' && rankOrder.length > 0) {
      const ranked = rankOrder.map((opt, i) => `${i + 1}. ${opt}`).join(' | ')
      onSelect(`Priority ranking: ${ranked}`)
      return
    }
    if (multiSelect && multiSelected.size > 0) {
      const ordered = options.filter(o => multiSelected.has(o))
      onSelect(ordered.join(' + '))
      return
    }
    if (selected) {
      onSelect(selected)
    }
  }

  const handleSend = () => {
    if (!customText.trim() || chatLocked || canSpeak === false) return
    // Slider widget: if the input is a number in range, treat as slider selection
    if (widgetType === 'slider' && sliderMin != null && sliderMax != null) {
      const num = Number(customText.trim())
      if (Number.isInteger(num) && num >= sliderMin && num <= sliderMax) {
        setSliderValue(num)
        setCustomText('')
        const label = sliderLabels?.[num] || ''
        const topic = narrative.includes('risk') || narrative.includes('Risk') ? 'Risk tolerance' : 'Weather gamble'
        const suffix = label ? ` (${label.toLowerCase()})` : ''
        onSelect(`${topic}: ${num}/${sliderMax}${suffix}`)
        return
      }
    }
    onClearCustom()
    onSendCustom(customText.trim())
    setCustomText('')
  }

  const hasSelection = !!customValidated || selected || (multiSelect && multiSelected.size > 0) || widgetType === 'slider' || widgetType === 'rank'

  const handleCustomKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if (customText.trim()) handleSend()
      else if (canSpeak !== false) handleConfirm()
    }
  }

  // Drag-and-drop handlers
  const handleDragStart = useCallback((idx: number) => {
    if (specLocked) return
    setDragIdx(idx)
  }, [specLocked])

  const handleDragOver = useCallback((e: React.DragEvent, idx: number) => {
    e.preventDefault()
    setDragOverIdx(idx)
  }, [])

  const handleDrop = useCallback((idx: number) => {
    if (dragIdx === null || dragIdx === idx) {
      setDragIdx(null)
      setDragOverIdx(null)
      return
    }
    setRankOrder(prev => {
      const next = [...prev]
      const [moved] = next.splice(dragIdx, 1)
      next.splice(idx, 0, moved)
      if (onDraftChange) {
        onDraftChange(`Priority ranking: ${next.map((o, i) => `${i + 1}. ${o}`).join(' | ')}`)
      }
      return next
    })
    setDragIdx(null)
    setDragOverIdx(null)
  }, [dragIdx, onDraftChange])

  const handleDragEnd = useCallback(() => {
    setDragIdx(null)
    setDragOverIdx(null)
  }, [])

  // Touch handlers for mobile drag
  const handleTouchStart = useCallback((e: React.TouchEvent, idx: number) => {
    if (specLocked) return
    touchStartY.current = e.touches[0].clientY
    touchIdx.current = idx
    setDragIdx(idx)
  }, [specLocked])

  const handleTouchMove = useCallback((e: React.TouchEvent) => {
    if (touchIdx.current === null) return
    const touch = e.touches[0]
    const elements = document.querySelectorAll('.rank-item')
    for (let i = 0; i < elements.length; i++) {
      const rect = elements[i].getBoundingClientRect()
      if (touch.clientY >= rect.top && touch.clientY <= rect.bottom) {
        setDragOverIdx(i)
        break
      }
    }
  }, [])

  const handleTouchEnd = useCallback(() => {
    if (touchIdx.current !== null && dragOverIdx !== null && touchIdx.current !== dragOverIdx) {
      const from = touchIdx.current
      const to = dragOverIdx
      setRankOrder(prev => {
        const next = [...prev]
        const [moved] = next.splice(from, 1)
        next.splice(to, 0, moved)
        if (onDraftChange) {
          onDraftChange(`Priority ranking: ${next.map((o, i) => `${i + 1}. ${o}`).join(' | ')}`)
        }
        return next
      })
    }
    touchIdx.current = null
    setDragIdx(null)
    setDragOverIdx(null)
  }, [dragOverIdx, onDraftChange])

  // Button-based reorder (accessibility fallback)
  const moveItem = useCallback((idx: number, direction: -1 | 1) => {
    if (specLocked) return
    const target = idx + direction
    if (target < 0 || target >= rankOrder.length) return
    setRankOrder(prev => {
      const next = [...prev]
      ;[next[idx], next[target]] = [next[target], next[idx]]
      if (onDraftChange) {
        onDraftChange(`Priority ranking: ${next.map((o, i) => `${i + 1}. ${o}`).join(' | ')}`)
      }
      return next
    })
  }, [specLocked, rankOrder.length, onDraftChange])

  const renderRankWidget = () => (
    <div className="decision-rank-container">
      <div className="decision-rank-hint">{t('decision.rankHint')}</div>
      <div className="decision-rank-list">
        {rankOrder.map((opt, i) => {
          const originalIdx = options.indexOf(opt)
          const isDragging = dragIdx === i
          const isDragOver = dragOverIdx === i && dragIdx !== i
          return (
            <div
              key={opt}
              className={`rank-item ${isDragging ? 'dragging' : ''} ${isDragOver ? 'drag-over' : ''} ${specLocked ? 'disabled' : ''}`}
              draggable={!specLocked}
              onDragStart={() => handleDragStart(i)}
              onDragOver={e => handleDragOver(e, i)}
              onDrop={() => handleDrop(i)}
              onDragEnd={handleDragEnd}
              onTouchStart={e => handleTouchStart(e, i)}
              onTouchMove={handleTouchMove}
              onTouchEnd={handleTouchEnd}
            >
              <span className="rank-position">{i + 1}</span>
              <span className="rank-grip">{'\u2630'}</span>
              <span className="rank-icon">{OPTION_ICONS[originalIdx % OPTION_ICONS.length]}</span>
              <span className="rank-text">{opt}</span>
              <span className="rank-arrows">
                <button
                  className="rank-arrow-btn"
                  onClick={() => moveItem(i, -1)}
                  disabled={i === 0 || specLocked}
                  aria-label={t('decision.moveUp')}
                >{'\u25B2'}</button>
                <button
                  className="rank-arrow-btn"
                  onClick={() => moveItem(i, 1)}
                  disabled={i === rankOrder.length - 1 || specLocked}
                  aria-label={t('decision.moveDown')}
                >{'\u25BC'}</button>
              </span>
            </div>
          )
        })}
      </div>
    </div>
  )

  return (
    <div className="decision-panel">
      <div className="decision-narrative">{narrative}</div>

      {widgetType === 'rank' ? renderRankWidget() :
       widgetType === 'slider' && sliderMin != null && sliderMax != null ? (
        <div className="decision-slider-container">
          <div className="decision-slider-labels">
            {Object.entries(sliderLabels || {}).map(([val, label]) => (
              <span key={val} className="decision-slider-anchor" style={{
                left: `${((Number(val) - sliderMin) / (sliderMax - sliderMin)) * 100}%`
              }}>
                {label}
              </span>
            ))}
          </div>
          <div className="decision-slider-track">
            <input
              type="range"
              min={sliderMin}
              max={sliderMax}
              step={1}
              value={sliderValue}
              onChange={e => {
                const val = Number(e.target.value)
                setSliderValue(val)
                onClearCustom()
                if (onDraftChange && sliderMax != null) {
                  const label = sliderLabels?.[val] || ''
                  const topic = narrative.includes('risk') || narrative.includes('Risk') ? 'Risk tolerance' : 'Weather gamble'
                  const suffix = label ? ` (${label.toLowerCase()})` : ''
                  onDraftChange(`${topic}: ${val}/${sliderMax}${suffix}`)
                }
              }}
              disabled={specLocked}
              className="decision-slider-input"
            />
          </div>
          <div className="decision-slider-value">{sliderValue}</div>
          <div className="decision-slider-ticks">
            {Array.from({ length: sliderMax - sliderMin + 1 }, (_, i) => (
              <span key={i} className={`decision-slider-tick ${sliderValue === sliderMin + i ? 'active' : ''}`} />
            ))}
          </div>
        </div>
      ) : (
        <div className="decision-cards">
          {options.map((opt, i) => {
            const isSelected = multiSelect ? multiSelected.has(opt) : selected === opt
            const atMax = multiSelect && !!multiSelectMax && multiSelected.size >= multiSelectMax && !isSelected
            return (
              <button
                key={i}
                className={`decision-card ${isSelected ? 'selected' : ''} ${specLocked || atMax ? 'disabled' : ''}`}
                onClick={() => handleCardClick(opt)}
                disabled={specLocked || atMax}
              >
                <span className="decision-card-icon">{OPTION_ICONS[i % OPTION_ICONS.length]}</span>
                <span className="decision-card-text">{opt}</span>
                {optionDescriptions?.[i] && (
                  <span className="decision-card-desc">{optionDescriptions[i]}</span>
                )}
              </button>
            )
          })}
        </div>
      )}

      {multiSelect && multiSelectNote && (
        <div className="decision-multiselect-note">{multiSelectNote}</div>
      )}

      {pushbackText && (
        <div className="decision-pushback">
          <span className="pushback-icon">{'\uD83D\uDCCB'}</span>
          <span className="pushback-text">{pushbackText}</span>
        </div>
      )}

      {customValidated && (
        <div className="decision-validated">
          <span className="validated-icon">{'\u2705'}</span>
          <span className="validated-text">{customValidated}</span>
        </div>
      )}

      {guardrailWarning && (
        <div className="guardrail-warning">
          <span className="guardrail-icon">&#x26A0;</span>
          <span className="guardrail-text">{guardrailWarning}</span>
          <button className="guardrail-dismiss" onClick={onDismissGuardrail} aria-label={t('decision.dismiss')}>&times;</button>
        </div>
      )}

      {canSpeak !== false && <div className="decision-custom">
        <input
          type="text"
          value={customText}
          onChange={e => { setCustomText(e.target.value); setSelected(null); setMultiSelected(new Set()) }}
          onKeyDown={handleCustomKeyDown}
          placeholder={t('decision.inputPlaceholder')}
          disabled={chatLocked}
        />
        <button
          className="decision-send-btn"
          onClick={handleSend}
          disabled={!customText.trim() || chatLocked}
          aria-label={t('decision.sendToSpecLead')}
        >{'\u27A4'}</button>
      </div>}

      <button
        className="decision-confirm-btn"
        disabled={!hasSelection || specLocked}
        onClick={handleConfirm}
      >
        {waiting ? (
          <><span className="decision-spinner" /> {t('decision.waitingForSpecLead')}</>
        ) : (
          t('decision.confirmChoice')
        )}
      </button>

      {allDecisions && decisionLabels && (
        <details className="spec-progress-panel">
          <summary>{t('decision.specifications')}</summary>
          <div className="spec-decisions-list">
            {decisionLabels.map((dp, i) => (
              <div key={i} className={`spec-decision-row${i === currentDecisionIndex ? ' current' : ''}`}>
                <span className="spec-decision-label">{TOPIC_ICONS[dp.topic] || ''} {dp.topic}</span>
                <span className="spec-decision-value">{allDecisions[i] ? stripPrefix(allDecisions[i]) : '\u2014'}</span>
              </div>
            ))}
          </div>
        </details>
      )}

      {previousBuildInsights && previousBuildInsights.length > 0 && (
        <details className="spec-progress-panel">
          <summary>{t('decision.previousBuildInsights')}</summary>
          {previousBuildInsights.length > 1 && (
            <div className="insights-tab-bar">
              {previousBuildInsights.map((b, i) => (
                <button
                  key={b.sk}
                  className={`insights-tab-btn ${insightsTab === i ? 'active' : ''}`}
                  onClick={() => setInsightsTab(i)}
                >
                  {t('decision.buildVersion', { version: b.version })}
                </button>
              ))}
            </div>
          )}
          <div className="spec-insights-content">
            <Markdown remarkPlugins={[remarkGfm]}>
              {previousBuildInsights[insightsTab]?.insights ?? ''}
            </Markdown>
          </div>
        </details>
      )}
    </div>
  )
}
