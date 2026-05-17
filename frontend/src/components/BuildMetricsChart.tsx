import { useTranslation } from 'react-i18next'
import type { Generation } from '../types'
import { fmtTime } from '../utils'

export default function BuildMetricsChart({ generations, teamColor }: { generations: Generation[]; teamColor: string }) {
  const { t } = useTranslation('build')
  const completed = generations
    .filter(g => g.status === 'complete' && g.total_race_time_s != null)
    .sort((a, b) => a.version - b.version)

  if (completed.length < 2) return null

  const W = 400, H = 200, PAD = { top: 20, right: 20, bottom: 30, left: 50 }
  const plotW = W - PAD.left - PAD.right
  const plotH = H - PAD.top - PAD.bottom

  const times = completed.map(g => g.total_race_time_s!)
  const tokens = completed.map(g => g.tokens_used)
  const versions = completed.map(g => g.version)

  const minT = Math.min(...times) * 0.995
  const maxT = Math.max(...times) * 1.005
  const minTk = 0
  const maxTk = Math.max(...tokens) * 1.1

  const xScale = (i: number) => PAD.left + (i / (completed.length - 1)) * plotW
  const yTime = (v: number) => PAD.top + plotH - ((v - minT) / (maxT - minT || 1)) * plotH
  const yToken = (v: number) => PAD.top + plotH - ((v - minTk) / (maxTk - minTk || 1)) * plotH

  const timePath = completed.map((_, i) => `${i === 0 ? 'M' : 'L'}${xScale(i)},${yTime(times[i])}`).join(' ')
  const tokenPath = completed.map((_, i) => `${i === 0 ? 'M' : 'L'}${xScale(i)},${yToken(tokens[i])}`).join(' ')

  return (
    <div className="build-metrics-chart">
      <h4>{t('chart.title')}</h4>
      <svg viewBox={`0 0 ${W} ${H}`} className="metrics-svg">
        {[0, 0.25, 0.5, 0.75, 1].map(f => {
          const y = PAD.top + plotH * (1 - f)
          return <line key={f} x1={PAD.left} y1={y} x2={W - PAD.right} y2={y} stroke="#2a2a3a" strokeWidth="0.5" />
        })}

        <path d={timePath} fill="none" stroke={teamColor} strokeWidth="2" />
        {completed.map((g, i) => (
          <g key={`t-${g.version}`}>
            <circle
              cx={xScale(i)} cy={yTime(times[i])} r={3.5}
              fill={teamColor} stroke="#0a0a0f" strokeWidth="1"
            />
            <text
              x={xScale(i)} y={yTime(times[i]) - 8}
              textAnchor="middle" fill={teamColor} fontSize="14" fontWeight="600"
            >
              {fmtTime(times[i])}{g.dnf_count ? ` (${g.dnf_count} ${t('chart.dnfSuffix')})` : ''}
            </text>
          </g>
        ))}

        <path d={tokenPath} fill="none" stroke="#9090a0" strokeWidth="1.5" strokeDasharray="4 2" />
        {completed.map((g, i) => (
          <g key={`tk-${g.version}`}>
            <circle
              cx={xScale(i)} cy={yToken(tokens[i])} r={2.5}
              fill="#9090a0" stroke="#0a0a0f" strokeWidth="1"
            />
            <text
              x={xScale(i)} y={yToken(tokens[i]) + 14}
              textAnchor="middle" fill="#9090a0" fontSize="14"
            >
              {(tokens[i] / 1000).toFixed(0)}k
            </text>
          </g>
        ))}

        {completed.map((_, i) => (
          <text key={`x-${i}`} x={xScale(i)} y={H - 5} textAnchor="middle" fill="#9090a0" fontSize="16" fontWeight="600">
            v{versions[i]}
          </text>
        ))}
      </svg>
      <div className="metrics-legend">
        <span className="metrics-legend-item"><span className="metrics-legend-dot" style={{ background: teamColor }} />{t('chart.raceTime')}</span>
        <span className="metrics-legend-item"><span className="metrics-legend-dot metrics-legend-dot-dashed" />{t('chart.tokensUsed')}</span>
      </div>
    </div>
  )
}
