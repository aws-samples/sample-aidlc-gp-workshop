import { useTranslation } from 'react-i18next'
import { DECISION_POINTS, type DecisionPoint } from '../data/raceData'

interface TelemetryBarProps {
  currentDecision: number
  decisionPoint: DecisionPoint
  decisions: string[]
  teamColor: string
}

export default function TelemetryBar({ currentDecision, teamColor }: TelemetryBarProps) {
  const { t } = useTranslation('common')
  const isFuncSpec = currentDecision < 5
  const progressPct = Math.round(((currentDecision) / DECISION_POINTS.length) * 100)

  return (
    <div className="telemetry-bar">
      <div className="telemetry-item">
        <span className="telemetry-label">{t('telemetry.question')}</span>
        <span className="telemetry-value">{currentDecision + 1} {t('telemetry.of')} {DECISION_POINTS.length}</span>
      </div>

      <div className="telemetry-item">
        <span className="telemetry-label">{t('telemetry.phase')}</span>
        <span className="telemetry-value">{isFuncSpec ? t('telemetry.funcSpecs') : t('telemetry.techSpecs')}</span>
      </div>

      <div className="telemetry-item telemetry-progress-item">
        <span className="telemetry-label">{t('telemetry.progress')}</span>
        <div className="telemetry-progress-bar">
          <div className="telemetry-progress-fill" style={{ width: `${progressPct}%`, background: teamColor }} />
        </div>
        <span className="telemetry-value">{progressPct}%</span>
      </div>
    </div>
  )
}
