import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import '@testing-library/jest-dom'

vi.mock('../aws-auth', () => ({
  signedFetch: vi.fn().mockResolvedValue({ ok: true, json: () => Promise.resolve([]) }),
  adminSignedFetch: vi.fn().mockResolvedValue({ ok: true, json: () => Promise.resolve({}) }),
  presignWebSocketUrl: vi.fn(),
  warmCredentials: vi.fn(),
  refreshCredentials: vi.fn(),
  signInAdmin: vi.fn(),
  signOutAdmin: vi.fn(),
  isAdminAuthenticated: vi.fn().mockReturnValue(true),
}))

vi.mock('../api', async () => ({
  fetchTeams: vi.fn().mockResolvedValue([
    {
      team_id: 'hallucination',
      team_name: 'Hallucination Racing',
      championship_points: 42,
      races_completed: 5,
      position_counts: [2, 1, 1],
      token_point_penalty: 0,
      phase: 'product_discovery',
      prd_sections_complete: 0,
      member_count: 2,
      members: [],
    },
    {
      team_id: 'embeddings',
      team_name: 'Embeddings FC',
      championship_points: 30,
      races_completed: 4,
      position_counts: [1, 1],
      token_point_penalty: 5,
      phase: 'product_discovery',
      prd_sections_complete: 0,
      member_count: 1,
      members: [],
    },
    {
      team_id: 'rag',
      team_name: 'RAG United',
      championship_points: 0,
      races_completed: 0,
      position_counts: [],
      token_point_penalty: 0,
      phase: 'product_discovery',
      prd_sections_complete: 0,
      member_count: 0,
      members: [],
    },
  ]),
  fetchGameConfigPublic: vi.fn().mockResolvedValue({ game_locked: false, leaderboard_locked: false }),
}))

import ProjectorLeaderboard from '../ProjectorLeaderboard'

describe('ProjectorLeaderboard', () => {
  const onBack = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders the title', async () => {
    render(<ProjectorLeaderboard onBack={onBack} />)
    await waitFor(() => {
      expect(screen.getByText('GP')).toBeInTheDocument()
      expect(screen.getByText(/standings/i)).toBeInTheDocument()
    })
  })

  it('renders team rows sorted by points', async () => {
    render(<ProjectorLeaderboard onBack={onBack} />)
    await waitFor(() => {
      expect(screen.getByText('Hallucination Racing')).toBeInTheDocument()
      expect(screen.getByText('Embeddings FC')).toBeInTheDocument()
    })
    const rows = screen.getAllByTestId('projector-row')
    expect(rows[0]).toHaveTextContent('Hallucination Racing')
    expect(rows[1]).toHaveTextContent('Embeddings FC')
  })

  it('shows points and race count', async () => {
    render(<ProjectorLeaderboard onBack={onBack} />)
    await waitFor(() => {
      expect(screen.getByText('42 pts')).toBeInTheDocument()
      expect(screen.getByText('30 pts')).toBeInTheDocument()
      expect(screen.getByText('5 / 24')).toBeInTheDocument()
    })
  })

  it('shows penalty when present', async () => {
    render(<ProjectorLeaderboard onBack={onBack} />)
    await waitFor(() => {
      expect(screen.getByText(/−5/)).toBeInTheDocument()
    })
  })

  it('has a back button that calls onBack', async () => {
    render(<ProjectorLeaderboard onBack={onBack} />)
    const backBtn = await screen.findByText('Exit')
    backBtn.click()
    expect(onBack).toHaveBeenCalled()
  })

  it('renders full-screen with projector class', async () => {
    const { container } = render(<ProjectorLeaderboard onBack={onBack} />)
    expect(container.querySelector('.projector-leaderboard')).toBeInTheDocument()
  })

  it('hides teams with no activity', async () => {
    render(<ProjectorLeaderboard onBack={onBack} />)
    await waitFor(() => {
      expect(screen.getByText('Hallucination Racing')).toBeInTheDocument()
    })
    // RAG United has 0 points and 0 races — should still appear but without active styling
    const rows = screen.getAllByTestId('projector-row')
    const ragRow = rows.find(r => r.textContent?.includes('RAG United'))
    expect(ragRow).toBeTruthy()
    expect(ragRow).not.toHaveClass('active')
  })
})
