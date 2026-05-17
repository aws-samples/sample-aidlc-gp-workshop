import type { TeamTheme } from './types'

export const PHASE_LABELS: Record<string, string> = {
  product_discovery: 'Specifications',
}

export const WS_URL = import.meta.env.VITE_WS_URL || 'wss://localhost'
export const API_URL = import.meta.env.VITE_API_URL || 'http://localhost'
export const STREAM_URL = import.meta.env.VITE_STREAM_BUILD_URL || ''

export const USER_POOL_ID = import.meta.env.VITE_USER_POOL_ID || ''
export const USER_POOL_CLIENT_ID = import.meta.env.VITE_USER_POOL_CLIENT_ID || ''

export const SESSION_KEY = 'gpgame_session'

export const TEAM_THEMES: Record<string, TeamTheme> = {
  'hallucination':    { primary: '#dc2626', hover: '#ef4444', glow: 'rgba(220,38,38,0.3)',   bubble: '#7c1d1d' },
  'context-window':   { primary: '#2563eb', hover: '#3b82f6', glow: 'rgba(37,99,235,0.3)',   bubble: '#1e3a5f' },
  'token-limit':      { primary: '#c2410c', hover: '#ea580c', glow: 'rgba(194,65,12,0.3)',   bubble: '#7c2d12' },
  'guardrails':       { primary: '#0f766e', hover: '#14b8a6', glow: 'rgba(15,118,110,0.3)',  bubble: '#134e4a' },
  'fine-tuned':       { primary: '#047857', hover: '#10b981', glow: 'rgba(4,120,87,0.3)',    bubble: '#064e3b' },
  'zero-shot':        { primary: '#0069cc', hover: '#0090ff', glow: 'rgba(0,105,204,0.3)',   bubble: '#0c4a6e' },
  'chain-of-thought': { primary: '#2563eb', hover: '#60a5fa', glow: 'rgba(37,99,235,0.3)',   bubble: '#1e3a5f' },
  'temperature':      { primary: '#4f46e5', hover: '#6366f1', glow: 'rgba(79,70,229,0.3)',   bubble: '#312e81' },
  'prompt-injection': { primary: '#15803d', hover: '#22c55e', glow: 'rgba(21,128,61,0.3)',   bubble: '#14532d' },
  'rag':              { primary: '#737373', hover: '#a3a3a3', glow: 'rgba(115,115,115,0.25)', bubble: '#404040' },
  'embeddings':       { primary: '#a855f7', hover: '#c084fc', glow: 'rgba(168,85,247,0.3)',  bubble: '#581c87' },
  'attention':        { primary: '#e11d48', hover: '#fb7185', glow: 'rgba(225,29,72,0.3)',   bubble: '#881337' },
  'latent-space':     { primary: '#0891b2', hover: '#22d3ee', glow: 'rgba(8,145,178,0.3)',   bubble: '#164e63' },
}

export const TEAM_COLORS: Record<string, string> = Object.fromEntries(
  Object.entries(TEAM_THEMES).map(([k, v]) => [k, v.primary])
)

export const SHORT_APPROACH: Record<string, string> = {
  'Dynamic Programming': 'DP Solver',
  'Enumerate & Simulate': 'Enum & Sim',
}
