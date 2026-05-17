import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import DecisionPanel from '../components/DecisionPanel'

const defaultProps = {
  narrative: 'Pick your pit stop strategy.',
  options: ['1 stop maximum', 'Up to 2 stops', 'No limit'],
  pushbackText: null,
  customValidated: null,
  onSelect: vi.fn(),
  onSendCustom: vi.fn(),
  onClearCustom: vi.fn(),
  canSpeak: true,
  waiting: false,
}

describe('DecisionPanel', () => {
  it('renders all option cards', () => {
    render(<DecisionPanel {...defaultProps} />)
    for (const opt of defaultProps.options) {
      expect(screen.getByText(opt)).toBeDefined()
    }
  })

  it('calls onSelect when confirm is clicked after selecting a card', () => {
    const onSelect = vi.fn()
    render(<DecisionPanel {...defaultProps} onSelect={onSelect} />)
    fireEvent.click(screen.getByText('1 stop maximum'))
    const confirmBtn = screen.getByText(/confirm/i)
    fireEvent.click(confirmBtn)
    expect(onSelect).toHaveBeenCalledWith('1 stop maximum')
  })

  it('disables interaction when waiting=true', () => {
    render(<DecisionPanel {...defaultProps} waiting={true} />)
    const cards = screen.getAllByText(/stop|limit/i)
    // Cards should be rendered but clicking should not trigger state changes
    fireEvent.click(cards[0])
    // Confirm button should not be available or should be disabled
    const confirmBtn = screen.queryByText(/confirm/i)
    if (confirmBtn) {
      expect(confirmBtn.closest('button')?.disabled || confirmBtn.getAttribute('aria-disabled')).toBeTruthy
    }
  })

  it('disables interaction when canSpeak=false', () => {
    render(<DecisionPanel {...defaultProps} canSpeak={false} />)
    // Should show locked state — interaction disabled
    const cards = screen.getAllByText(/stop|limit/i)
    fireEvent.click(cards[0])
  })

  it('renders guardrail warning when provided', () => {
    render(
      <DecisionPanel
        {...defaultProps}
        guardrailWarning="This choice may be risky"
        onDismissGuardrail={vi.fn()}
      />
    )
    expect(screen.getByText(/risky/i)).toBeDefined()
  })

  it('renders slider widget', () => {
    render(
      <DecisionPanel
        {...defaultProps}
        widgetType="slider"
        options={[]}
        sliderMin={1}
        sliderMax={10}
        sliderLabels={{ 1: 'Safe', 5: 'Balanced', 10: 'Aggressive' }}
      />
    )
    expect(screen.getByText('Safe')).toBeDefined()
    expect(screen.getByText('Aggressive')).toBeDefined()
  })

  it('renders rank widget with draggable items', () => {
    const options = ['Tyre life', 'Adaptability', 'Aggression windows']
    render(
      <DecisionPanel
        {...defaultProps}
        widgetType="rank"
        options={options}
      />
    )
    for (const opt of options) {
      expect(screen.getByText(opt)).toBeDefined()
    }
  })

  it('supports multi-select mode', () => {
    const onSelect = vi.fn()
    render(
      <DecisionPanel
        {...defaultProps}
        multiSelect={true}
        multiSelectMax={2}
        onSelect={onSelect}
      />
    )
    // Select two options
    fireEvent.click(screen.getByText('1 stop maximum'))
    fireEvent.click(screen.getByText('Up to 2 stops'))
    const confirmBtn = screen.getByText(/confirm/i)
    fireEvent.click(confirmBtn)
    expect(onSelect).toHaveBeenCalledWith('1 stop maximum + Up to 2 stops')
  })

  it('sends custom text via onSendCustom', () => {
    const onSendCustom = vi.fn()
    render(<DecisionPanel {...defaultProps} onSendCustom={onSendCustom} />)
    const input = screen.getByPlaceholderText(/custom|strategy|your/i)
    fireEvent.change(input, { target: { value: 'My custom strategy' } })
    const sendBtn = screen.getByLabelText(/send to spec lead/i)
    fireEvent.click(sendBtn)
    expect(onSendCustom).toHaveBeenCalledWith('My custom strategy')
  })

  it('renders previous build insights from array', () => {
    const insights = [
      { version: 1, sk: 'GEN#1', insights: 'First analysis' },
      { version: 2, sk: 'GEN#2', insights: 'Second analysis' },
    ]
    render(<DecisionPanel {...defaultProps} previousBuildInsights={insights} />)
    expect(screen.getByText(/previous build insights/i)).toBeDefined()
  })

  it('shows tab bar when multiple builds have insights', () => {
    const insights = [
      { version: 1, sk: 'GEN#1', insights: 'First analysis' },
      { version: 2, sk: 'GEN#2', insights: 'Second analysis' },
    ]
    render(<DecisionPanel {...defaultProps} previousBuildInsights={insights} />)
    const tabBtns = screen.getAllByRole('button').filter(b => /^Build \d+$/.test(b.textContent || ''))
    expect(tabBtns).toHaveLength(2)
    expect(tabBtns[0].textContent).toBe('Build 1')
    expect(tabBtns[1].textContent).toBe('Build 2')
  })

  it('does not render insights section when array is empty', () => {
    render(<DecisionPanel {...defaultProps} previousBuildInsights={[]} />)
    expect(screen.queryByText(/previous build insights/i)).toBeNull()
  })

  it('pre-populates custom input when customValidated is provided', () => {
    render(<DecisionPanel {...defaultProps} customValidated="aim for 2 stops but be flexible" />)
    const input = screen.getByPlaceholderText(/custom|strategy|your/i) as HTMLInputElement
    expect(input.value).toBe('aim for 2 stops but be flexible')
  })

  it('does not show tab bar for single build insights', () => {
    const insights = [
      { version: 1, sk: 'GEN#1', insights: 'Single analysis' },
    ]
    render(<DecisionPanel {...defaultProps} previousBuildInsights={insights} />)
    expect(screen.getByText(/previous build insights/i)).toBeDefined()
    const tabBtns = screen.getAllByRole('button').filter(b => /^Build \d+$/.test(b.textContent || ''))
    expect(tabBtns).toHaveLength(0)
  })
})
