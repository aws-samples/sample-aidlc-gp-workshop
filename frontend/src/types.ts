export type View = 'landing' | 'team-select' | 'chat' | 'admin' | 'projector'
export type AppMode = 'spec' | 'build'

export interface Team {
  team_id: string
  team_name: string
  phase: string
  prd_sections_complete: number
  member_count: number
  members: string[]
  championship_points?: number
  token_point_penalty?: number
  races_completed?: number
  race_rankings?: RaceRanking[]
  position_counts?: number[]
}

export interface RaceRanking {
  round: number
  name: string
  position: number
  of: number
  points: number
  time: number
  pit_stops?: number
  fuel_start?: number
}

export interface Message {
  sk: string
  role: string
  content: string
  sender_nickname: string
  timestamp: string
  _stableKey?: string
}

export interface BuildEvent {
  event_type: string
  path?: string
  line_count?: number
  snippet?: string
  success?: boolean
  stdout?: string
  files?: string[]
  content?: string
  summary?: string
  valid_count?: number
  total_count?: number
  error?: string
}

export interface CodeFile {
  path: string
  content: string
  line_count: number
}

export interface Generation {
  sk: string
  version: number
  status: 'running' | 'complete' | 'failed'
  tokens_used: number
  tokens_estimated?: number
  total_cost_usd?: number
  num_turns?: number
  total_race_time_s?: number
  dnf_count?: number
  started_at: string
  completed_at: string
  summary: string
  response?: string
  error: string
  build_events?: BuildEvent[]
  current_output?: string
  code_files?: CodeFile[]
  approach?: string
  build_insights?: string
}

export interface BuildInsightsSummaryItem {
  sk: string
  version: number
  build_insights: string
}

export interface AlltimeEntry {
  rank: number
  team_id: string
  team_name: string
  total_time_s: number
  dnf_count: number
  approach: string
  completed_at: string
}

export interface PollData {
  messages: Message[]
  lock: { nickname: string; expires_at: number } | null
  phase: string
  prd_sections_complete: number
  spec_current_step: number
  spec_decisions: string[]
  members: string[]
  reset_epoch: number
  spec_started: boolean
  prd_locked: boolean
  prd_ready: boolean
  token_budget: number
  generations: Generation[]
  build_insights_summary: BuildInsightsSummaryItem[]
  game_locked?: boolean
}

export interface PrdDecision { topic: string; decision: string }

export interface TeamTheme {
  primary: string
  hover: string
  glow: string
  bubble: string
}

export interface GameConfig {
  game_locked: boolean
  leaderboard_locked: boolean
  leaderboard_locked_at?: string
  standings_snapshot?: string
}

export interface StandingsSnapshotEntry {
  team_id: string
  team_name: string
  championship_points: number
  races_completed: number
  position_counts: number[]
  token_point_penalty: number
}
