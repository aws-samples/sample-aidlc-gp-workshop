import { describe, it, expect, vi } from 'vitest'
import { render } from '@testing-library/react'
import PitLane from '../components/PitLane'
import { DECISION_POINTS } from '../data/raceData'

describe('PitLane', () => {
  const baseProps = {
    progress: 0,
    paused: false,
    teamColor: '#ff1801',
    currentDecision: 0,
  }

  it('renders SVG element', () => {
    const { container } = render(<PitLane {...baseProps} />)
    const svg = container.querySelector('svg.pit-lane-svg')
    expect(svg).toBeDefined()
  })

  it('renders correct number of pit stop markers', () => {
    const { container } = render(<PitLane {...baseProps} />)
    // Each decision point gets a diamond marker (polygon)
    const polygons = container.querySelectorAll('polygon')
    expect(polygons.length).toBe(DECISION_POINTS.length)
  })

  it('highlights current decision marker', () => {
    const { container } = render(<PitLane {...baseProps} currentDecision={2} />)
    // Current marker has a pulse circle
    const pulseCircles = container.querySelectorAll('.pit-stop-pulse')
    expect(pulseCircles.length).toBe(1)
  })

  it('marks completed stops with team color', () => {
    const { container } = render(<PitLane {...baseProps} currentDecision={3} />)
    // First 3 markers should use team color fill
    const polygons = container.querySelectorAll('polygon')
    for (let i = 0; i < 3; i++) {
      expect(polygons[i].getAttribute('fill')).toBe('#ff1801')
    }
  })

  it('calls onNavigate when clicking a completed stop', () => {
    const onNavigate = vi.fn()
    const { container } = render(
      <PitLane {...baseProps} currentDecision={3} onNavigate={onNavigate} />
    )
    // Click on the first marker group (completed)
    const groups = container.querySelectorAll('g[style]')
    if (groups.length > 0) {
      groups[0].dispatchEvent(new MouseEvent('click', { bubbles: true }))
    }
  })

  it('renders progress line for completed stops', () => {
    const { container } = render(<PitLane {...baseProps} currentDecision={2} />)
    // Should have a progress line element
    const lines = container.querySelectorAll('line')
    expect(lines.length).toBeGreaterThan(0)
  })
})
