import { DECISION_POINTS } from '../data/raceData'
import { getTranslatedPitLaneLabels } from '../i18n/decisions'

interface PitLaneProps {
  progress: number
  paused: boolean
  teamColor: string
  currentDecision: number
  onNavigate?: (index: number) => void
  maxReached?: number
}

const LANE_LEFT = 50
const LANE_RIGHT = 750
const LANE_Y = 45
const LANE_WIDTH = LANE_RIGHT - LANE_LEFT

function getMarkerX(index: number): number {
  const count = DECISION_POINTS.length
  return LANE_LEFT + (index / (count - 1)) * LANE_WIDTH
}

export default function PitLane({ progress, teamColor, currentDecision, onNavigate, maxReached }: PitLaneProps) {
  const pitStopLabels = getTranslatedPitLaneLabels()

  return (
    <svg viewBox="0 0 800 120" className="pit-lane-svg">
      {/* Track surface */}
      <rect x={LANE_LEFT - 10} y={LANE_Y - 16} width={LANE_WIDTH + 20} height={32} rx="6" fill="#1a1a25" stroke="#2a2a3a" strokeWidth="1" />

      {/* Dashed racing line */}
      <line x1={LANE_LEFT} y1={LANE_Y} x2={LANE_RIGHT} y2={LANE_Y} stroke="#404050" strokeWidth="1.5" strokeDasharray="8 6" />

      {/* Progress fill up to current stop */}
      {currentDecision > 0 && (
        <line x1={LANE_LEFT} y1={LANE_Y} x2={getMarkerX(Math.min(currentDecision, DECISION_POINTS.length - 1))} y2={LANE_Y} stroke={teamColor} strokeWidth="3" opacity="0.3" />
      )}

      {/* Pit stop markers */}
      {DECISION_POINTS.map((_, i) => {
        const mx = getMarkerX(i)
        const effectiveMax = maxReached ?? currentDecision
        const done = i < effectiveMax || (i === currentDecision && progress >= DECISION_POINTS[i].pauseAt + 5)
        const current = i === currentDecision && !done
        const clickable = onNavigate && (done || current)

        return (
          <g
            key={i}
            style={clickable ? { cursor: 'pointer' } : undefined}
            onClick={clickable ? () => onNavigate(i) : undefined}
          >
            {/* Marker diamond */}
            <g transform={`translate(${mx}, ${LANE_Y})`}>
              {current && (
                <circle cx="0" cy="0" r="16" fill="none" stroke={teamColor} strokeWidth="1.5" className="pit-stop-pulse" />
              )}
              <polygon
                points="0,-10 10,0 0,10 -10,0"
                fill={done ? teamColor : current ? '#2a2a3a' : '#1a1a25'}
                stroke={done ? teamColor : current ? teamColor : '#404050'}
                strokeWidth="1.5"
              />
              {done && (
                <text x="0" y="4" textAnchor="middle" fill="#0a0a0f" fontSize="10" fontWeight="700">&#x2713;</text>
              )}
            </g>

            {/* Label below */}
            <text
              x={mx}
              y={LANE_Y + 38}
              textAnchor="middle"
              fill={done ? teamColor : current ? '#f0f0f5' : '#a0a0b8'}
              fontSize="22"
              fontWeight={current ? '700' : '400'}
            >
              {pitStopLabels[i]}
            </text>
          </g>
        )
      })}

      {/* Car emoji at current stop — flipped to face right */}
      <g transform={`translate(${getMarkerX(Math.min(currentDecision, DECISION_POINTS.length - 1))}, ${LANE_Y}) scale(-1, 1)`}>
        <text x="0" y="8" textAnchor="middle" fontSize="55">🏎️</text>
      </g>
    </svg>
  )
}
