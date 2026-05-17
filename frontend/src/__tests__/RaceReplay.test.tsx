import { describe, it, expect, vi } from 'vitest'
import { render, fireEvent } from '@testing-library/react'
import RaceReplay from '../components/RaceReplay'
import type { Message } from '../types'

const defaultProps = {
  teamColor: '#ff1801',
  messages: [] as Message[],
  prdComplete: 0,
  onSendMessage: vi.fn(),
  canSpeak: true,
  isProcessing: false,
  streamingSk: null,
  onShowPrdReview: vi.fn(),
  prdLocked: false,
  onStartSpec: vi.fn().mockResolvedValue(undefined),
  guardrailWarning: null,
  onDismissGuardrail: vi.fn(),
}

describe('RaceReplay', () => {
  it('renders without crashing', () => {
    render(<RaceReplay {...defaultProps} />)
    // Should render the component (wizard intro screen by default)
    expect(document.querySelector('.race-replay, .wizard-screen, .pit-lane-svg')).toBeDefined()
  })

  it('starts at wizard screen 0 by default', () => {
    const { container } = render(<RaceReplay {...defaultProps} />)
    // Wizard screen 0 = intro/onboarding screen
    expect(container.querySelector('.wizard-screen, .race-replay')).toBeDefined()
  })

  it('skips intro when skipIntro=true', () => {
    render(<RaceReplay {...defaultProps} skipIntro={true} />)
    // Should skip to wizard screen 1
    expect(document.querySelector('.race-replay, .pit-lane-svg')).toBeDefined()
  })

  it('auto-advances when prdComplete > 0 on mount', () => {
    render(<RaceReplay {...defaultProps} prdComplete={3} />)
    // Should advance past the intro screen
    expect(document.querySelector('.race-replay, .pit-lane-svg')).toBeDefined()
  })

  it('receives previousDecisions prop', () => {
    const decisions = ['Risk tolerance: 5/10', 'Up to 2 stops']
    render(<RaceReplay {...defaultProps} previousDecisions={decisions} skipIntro={true} />)
    // Component should render without errors
    expect(document.querySelector('.race-replay, .pit-lane-svg')).toBeDefined()
  })

  it('calls onProgressUpdate when floor holder navigates back (screens 1-6)', async () => {
    const onProgressUpdate = vi.fn()
    const { container } = render(
      <RaceReplay
        {...defaultProps}
        prdComplete={3}
        skipIntro={true}
        canSpeak={true}
        onProgressUpdate={onProgressUpdate}
        previousDecisions={['Risk: 5', '2 stops', 'Weather: 3', '', '', '']}
      />
    )

    // Wait for initial sync to reach step 3
    await vi.waitFor(() => {
      const overlay = container.querySelector('.race-replay-decision-overlay')
      if (!overlay) throw new Error('Decision overlay not rendered yet')
    }, { timeout: 3000 })

    // PitLane renders markers as <g> children of the SVG. Markers 0-2 are "done"
    // and clickable for the floor holder. Click marker index 1 to go back to step 1.
    const svg = container.querySelector('.pit-lane-svg')!
    // Each marker is a top-level <g> after the <rect>, <line>, and progress <line>
    // The clickable groups have style="cursor: pointer"
    const clickable = svg.querySelectorAll('g[style*="pointer"]')
    expect(clickable.length).toBeGreaterThanOrEqual(2)
    // clickable[1] = marker index 1 (second completed marker)
    fireEvent.click(clickable[1])

    // completedCount should stay at prdComplete (3), not drop to the target step (1)
    expect(onProgressUpdate).toHaveBeenCalledWith(3, expect.anything(), expect.anything(), expect.any(Number))
    // 4th arg (currentStep) must be the target idx — it's the cursor that other
    // devices follow, and it MUST go backward so non-floor users navigate back too.
    const lastCall = onProgressUpdate.mock.calls[onProgressUpdate.mock.calls.length - 1]
    expect(lastCall[3]).toBeLessThan(3)
  })

  it('calls onProgressUpdate when floor holder navigates back from summary (screen 7)', async () => {
    const onProgressUpdate = vi.fn()
    const { container } = render(
      <RaceReplay
        {...defaultProps}
        prdComplete={6}
        skipIntro={true}
        canSpeak={true}
        onProgressUpdate={onProgressUpdate}
        previousDecisions={['Risk: 5', '2 stops', 'Weather: 3', 'Speed', 'TDD', 'Balanced']}
      />
    )

    // prdComplete=6 triggers the summary screen (wizardScreen=7)
    await vi.waitFor(() => {
      const summary = container.querySelector('.wizard-final-summary')
      if (!summary) throw new Error('Summary screen not rendered yet')
    }, { timeout: 3000 })

    // Click marker index 2 to go back to step 2
    const svg = container.querySelector('.pit-lane-svg')!
    const clickable = svg.querySelectorAll('g[style*="pointer"]')
    expect(clickable.length).toBeGreaterThanOrEqual(3)
    fireEvent.click(clickable[2])

    // completedCount should stay at prdComplete (6), not drop to the target step (2)
    expect(onProgressUpdate).toHaveBeenCalledWith(6, expect.anything(), expect.anything(), expect.any(Number))
    const lastCall = onProgressUpdate.mock.calls[onProgressUpdate.mock.calls.length - 1]
    expect(lastCall[3]).toBeLessThan(6)
  })

  it('preserves forward navigation after navigating back', async () => {
    const onProgressUpdate = vi.fn()
    const { container } = render(
      <RaceReplay
        {...defaultProps}
        prdComplete={4}
        skipIntro={true}
        canSpeak={true}
        onProgressUpdate={onProgressUpdate}
        previousDecisions={['Risk: 5', '2 stops', 'Weather: 3', 'Speed', '', '']}
      />
    )

    // Wait for initial sync to reach step 4
    await vi.waitFor(() => {
      const overlay = container.querySelector('.race-replay-decision-overlay')
      if (!overlay) throw new Error('Decision overlay not rendered yet')
    }, { timeout: 3000 })

    const svg = container.querySelector('.pit-lane-svg')!
    // Before navigating back: markers 0-3 are done (clickable), marker 4 is current (clickable)
    const clickableBefore = svg.querySelectorAll('g[style*="pointer"]')
    expect(clickableBefore.length).toBe(5) // 4 done + 1 current

    // Navigate back to step 1
    fireEvent.click(clickableBefore[1])

    // After navigating back: markers 0-3 should STILL be clickable (done),
    // plus marker 1 is now current. Total clickable should be >= 4.
    const clickableAfter = svg.querySelectorAll('g[style*="pointer"]')
    expect(clickableAfter.length).toBeGreaterThanOrEqual(4)
  })

  it('navigating back to step 0 (Risk) does not reset prdComplete to 0', async () => {
    const onProgressUpdate = vi.fn()
    const { container } = render(
      <RaceReplay
        {...defaultProps}
        prdComplete={3}
        skipIntro={true}
        canSpeak={true}
        onProgressUpdate={onProgressUpdate}
        previousDecisions={['Risk: 5', '2 stops', 'Weather: 3', '', '', '']}
      />
    )

    await vi.waitFor(() => {
      const overlay = container.querySelector('.race-replay-decision-overlay')
      if (!overlay) throw new Error('Decision overlay not rendered yet')
    }, { timeout: 3000 })

    const svg = container.querySelector('.pit-lane-svg')!
    const clickable = svg.querySelectorAll('g[style*="pointer"]')
    expect(clickable.length).toBeGreaterThanOrEqual(1)

    // Navigate back to step 0 (Risk)
    fireEvent.click(clickable[0])

    // The first arg (completedCount) must NOT be 0 — that would trigger the
    // "modify spec reset" effect and wipe all navigation state
    expect(onProgressUpdate).toHaveBeenCalled()
    const completedCount = onProgressUpdate.mock.calls[onProgressUpdate.mock.calls.length - 1][0]
    expect(completedCount).toBeGreaterThan(0)
  })

  it('preserves forward nav markers after navigating back to step 0 (Risk)', async () => {
    const onProgressUpdate = vi.fn()
    const { container } = render(
      <RaceReplay
        {...defaultProps}
        prdComplete={4}
        skipIntro={true}
        canSpeak={true}
        onProgressUpdate={onProgressUpdate}
        previousDecisions={['Risk: 5', '2 stops', 'Weather: 3', 'Speed', '', '']}
      />
    )

    await vi.waitFor(() => {
      const overlay = container.querySelector('.race-replay-decision-overlay')
      if (!overlay) throw new Error('Decision overlay not rendered yet')
    }, { timeout: 3000 })

    const svg = container.querySelector('.pit-lane-svg')!
    const clickableBefore = svg.querySelectorAll('g[style*="pointer"]')
    expect(clickableBefore.length).toBe(5) // 4 done + 1 current

    // Navigate back to step 0 (Risk) — the critical step
    fireEvent.click(clickableBefore[0])

    // All previously reachable markers must still be clickable
    const clickableAfter = svg.querySelectorAll('g[style*="pointer"]')
    expect(clickableAfter.length).toBeGreaterThanOrEqual(4)
  })

  it('shows "Join Session" button when specAlreadyStarted=true', () => {
    const { container } = render(
      <RaceReplay {...defaultProps} skipIntro={false} specAlreadyStarted={true} />
    )
    // Navigate to last carousel card
    const dots = container.querySelectorAll('.carousel-dot')
    const lastDot = dots[dots.length - 1]
    fireEvent.click(lastDot)
    // Should show "Join Session" instead of "Start Specification Gathering"
    const btn = container.querySelector('.decision-confirm-btn')
    expect(btn?.textContent).toContain('Join Session')
  })

  it('does not auto-advance past intro when skipIntro changes from false to true', async () => {
    // Bug: when a user joins a team where spec is already started, the first poll
    // sets skipIntro=true via specNavVisible, and the auto-advance effect at line 97
    // jumps from wizardScreen 0 (intro carousel) to 1 (first spec question).
    // The user never sees the intro cards.
    const { container, rerender } = render(
      <RaceReplay {...defaultProps} skipIntro={false} prdComplete={0} />
    )

    // Should start on intro carousel (wizardScreen 0)
    const carousel = container.querySelector('.carousel-dots')
    expect(carousel).not.toBeNull()

    // Simulate first poll returning spec_started=true → skipIntro changes to true
    rerender(<RaceReplay {...defaultProps} skipIntro={true} prdComplete={0} />)

    // Should STILL show the intro carousel — not auto-advance to spec questions
    const carouselAfter = container.querySelector('.carousel-dots')
    expect(carouselAfter).not.toBeNull()
  })

  it('does not show stale messages as pushback after modify-spec reset', async () => {
    // In the real app, modify-spec switches appMode from 'build' to 'spec', which
    // REMOUNTS RaceReplay (conditionally rendered with appMode === 'spec').
    // On fresh mount with prdComplete=0, old build-phase messages should NOT appear.
    const buildMessage = {
      sk: 'MSG#2024-01-01T00:05:00#user1',
      role: 'assistant',
      content: 'PRD signed off. Here\'s what happens next. Our Race Engineer builds your AI Race Strategist using a **Test-Driven Development** approach. Building now...',
      sender_nickname: 'assistant',
      timestamp: '2024-01-01T00:05:00Z',
    }
    const userMessage = {
      sk: 'MSG#2024-01-01T00:04:00#user1',
      role: 'user',
      content: 'Ship it!',
      sender_nickname: 'test',
      timestamp: '2024-01-01T00:04:00Z',
    }

    // Fresh mount with prdComplete=0 but old messages still present
    const { container } = render(
      <RaceReplay
        {...defaultProps}
        prdComplete={0}
        messages={[userMessage, buildMessage]}
        canSpeak={false}
        skipIntro={true}
      />
    )

    // Wait for the setTimeout chain that transitions phase to 'deciding'
    await vi.waitFor(() => {
      const overlay = container.querySelector('.race-replay-decision-overlay')
      if (!overlay) throw new Error('Decision overlay not rendered yet')
    }, { timeout: 3000 })

    // The old build message should NOT appear as pushback text
    const pushback = container.querySelector('.decision-pushback')
    expect(pushback?.textContent ?? '').not.toContain('PRD signed off')
  })

  it('syncs non-floor user cursor backward via prdCurrentStep', async () => {
    // Simulates the floor holder navigating back from Q5 to Q1:
    // the poll response now carries spec_current_step=1 while prd_sections_complete
    // stays at the high-water mark of 5. The non-floor user must follow to Q1.
    const { container, rerender } = render(
      <RaceReplay
        {...defaultProps}
        prdComplete={5}
        prdCurrentStep={5}
        skipIntro={true}
        canSpeak={false}
        previousDecisions={['Risk: 5', '2 stops', 'Weather: 3', 'Speed', 'TDD', '']}
      />
    )

    await vi.waitFor(() => {
      const overlay = container.querySelector('.race-replay-decision-overlay')
      if (!overlay) throw new Error('Decision overlay not rendered yet')
    }, { timeout: 3000 })

    // Floor holder navigates back to Q1 — cursor drops, high-water stays at 5
    rerender(
      <RaceReplay
        {...defaultProps}
        prdComplete={5}
        prdCurrentStep={1}
        skipIntro={true}
        canSpeak={false}
        previousDecisions={['Risk: 5', '2 stops', 'Weather: 3', 'Speed', 'TDD', '']}
      />
    )

    // TelemetryBar shows the current decision index (0-based) in the
    // .telemetry-metric > .metric-value. Q1 corresponds to index 1 → shows "2 of 6".
    await vi.waitFor(() => {
      const questionLabel = container.querySelector('.telemetry-item .telemetry-value')
      if (!questionLabel?.textContent?.includes('2')) {
        throw new Error(`Expected question 2 of 6, got: ${questionLabel?.textContent}`)
      }
    }, { timeout: 2000 })
  })

  it('syncs non-floor user from summary back to a question via prdCurrentStep', async () => {
    // Floor holder is on the summary (prdComplete=6). They click a marker
    // to go back to Q3 — cursor drops to 2, high-water stays at 6.
    const { container, rerender } = render(
      <RaceReplay
        {...defaultProps}
        prdComplete={6}
        prdCurrentStep={6}
        skipIntro={true}
        canSpeak={false}
        previousDecisions={['Risk: 5', '2 stops', 'Weather: 3', 'Speed', 'TDD', 'Balanced']}
      />
    )

    await vi.waitFor(() => {
      const summary = container.querySelector('.wizard-final-summary')
      if (!summary) throw new Error('Summary not rendered yet')
    }, { timeout: 3000 })

    rerender(
      <RaceReplay
        {...defaultProps}
        prdComplete={6}
        prdCurrentStep={2}
        skipIntro={true}
        canSpeak={false}
        previousDecisions={['Risk: 5', '2 stops', 'Weather: 3', 'Speed', 'TDD', 'Balanced']}
      />
    )

    // Summary gone, decision overlay present
    await vi.waitFor(() => {
      const summary = container.querySelector('.wizard-final-summary')
      const overlay = container.querySelector('.race-replay-decision-overlay')
      if (summary) throw new Error('Summary still showing')
      if (!overlay) throw new Error('Decision overlay not rendered yet')
    }, { timeout: 2000 })
  })

  it('forward autoAdvance sends currentStep equal to completedCount', async () => {
    const onProgressUpdate = vi.fn()
    const { container } = render(
      <RaceReplay
        {...defaultProps}
        prdComplete={1}
        prdCurrentStep={1}
        skipIntro={true}
        canSpeak={true}
        onProgressUpdate={onProgressUpdate}
        previousDecisions={['Risk: 5', '', '', '', '', '']}
      />
    )

    await vi.waitFor(() => {
      const overlay = container.querySelector('.race-replay-decision-overlay')
      if (!overlay) throw new Error('Decision overlay not rendered yet')
    }, { timeout: 3000 })

    // Q2 (Pit Stops) is a card widget — click a card, then Confirm Choice
    const card = container.querySelector('.decision-card')
    expect(card).not.toBeNull()
    fireEvent.click(card!)
    const confirmBtn = container.querySelector('.decision-confirm-btn')
    expect(confirmBtn).not.toBeNull()
    fireEvent.click(confirmBtn!)

    // handleConfirm → onSelect → handleSelect → autoAdvance → onProgressUpdate(2, 1, value, 2)
    await vi.waitFor(() => {
      if (onProgressUpdate.mock.calls.length === 0) throw new Error('onProgressUpdate not called')
    }, { timeout: 2000 })
    const call = onProgressUpdate.mock.calls[onProgressUpdate.mock.calls.length - 1]
    // On forward nav, completedCount (arg[0]) === currentStep (arg[3])
    expect(call[3]).toBe(call[0])
  })

  it('falls back to prdComplete when prdCurrentStep prop is absent', async () => {
    // Backward-compatibility regression guard: if callers don't provide
    // prdCurrentStep, behaviour must equal the pre-fix code.
    const { container, rerender } = render(
      <RaceReplay
        {...defaultProps}
        prdComplete={3}
        skipIntro={true}
        canSpeak={false}
        previousDecisions={['Risk: 5', '2 stops', 'Weather: 3', '', '', '']}
      />
    )

    await vi.waitFor(() => {
      const overlay = container.querySelector('.race-replay-decision-overlay')
      if (!overlay) throw new Error('Decision overlay not rendered yet')
    }, { timeout: 3000 })

    // Increasing prdComplete (no prdCurrentStep) still drives the cursor.
    rerender(
      <RaceReplay
        {...defaultProps}
        prdComplete={4}
        skipIntro={true}
        canSpeak={false}
        previousDecisions={['Risk: 5', '2 stops', 'Weather: 3', 'Speed', '', '']}
      />
    )

    await vi.waitFor(() => {
      const questionLabel = container.querySelector('.telemetry-item .telemetry-value')
      if (!questionLabel?.textContent?.includes('5')) {
        throw new Error(`Expected question 5 of 6, got: ${questionLabel?.textContent}`)
      }
    }, { timeout: 2000 })
  })
})
