import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import TelemetryBar from '../components/TelemetryBar'
import { DECISION_POINTS } from '../data/raceData'

describe('TelemetryBar', () => {
  const baseProps = {
    currentDecision: 0,
    decisionPoint: DECISION_POINTS[0],
    decisions: new Array(DECISION_POINTS.length).fill(''),
    teamColor: '#ff1801',
  }

  it('renders question counter', () => {
    render(<TelemetryBar {...baseProps} />)
    expect(screen.getByText(`1 of ${DECISION_POINTS.length}`)).toBeDefined()
  })

  it('renders correct phase for functional spec topic', () => {
    render(<TelemetryBar {...baseProps} currentDecision={2} />)
    expect(screen.getByText('Func Specs')).toBeDefined()
  })

  it('renders correct phase for tech spec topic', () => {
    render(<TelemetryBar {...baseProps} currentDecision={5} />)
    expect(screen.getByText('Tech Specs')).toBeDefined()
  })

  it('calculates progress percentage', () => {
    render(<TelemetryBar {...baseProps} currentDecision={3} />)
    const expected = Math.round((3 / DECISION_POINTS.length) * 100)
    expect(screen.getByText(`${expected}%`)).toBeDefined()
  })

  it('shows 0% at start', () => {
    render(<TelemetryBar {...baseProps} currentDecision={0} />)
    expect(screen.getByText('0%')).toBeDefined()
  })

  it('renders progress bar with team color', () => {
    const { container } = render(<TelemetryBar {...baseProps} currentDecision={2} />)
    const fill = container.querySelector('.telemetry-progress-fill') as HTMLElement
    expect(fill).toBeDefined()
    if (fill) {
      expect(fill.style.background).toBe('rgb(255, 24, 1)')
    }
  })
})
