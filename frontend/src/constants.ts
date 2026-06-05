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

// The 50 seeded team IDs, in the same order as scripts/seed_teams.py TEAMS.
// Colors are generated per index (see makeTheme below), so this order also
// determines each team's hue. Keep it in sync with the Python seed list.
export const TEAM_IDS: string[] = [
  'hallucination', 'context-window', 'token-limit', 'guardrails', 'fine-tuned',
  'zero-shot', 'chain-of-thought', 'temperature', 'prompt-injection', 'rag',
  'embeddings', 'attention', 'latent-space', 'backprop', 'softmax',
  'dropout', 'batch-norm', 'relu', 'transformer', 'diffusion',
  'reinforcement', 'convolutional', 'overfitting', 'regularization', 'gradient',
  'tokenizer', 'few-shot', 'vector-store', 'beam-search', 'multimodal',
  'encoder', 'decoder', 'cross-entropy', 'inference', 'quantization',
  'pruning', 'distillation', 'hyperparameter', 'epoch', 'loss-function',
  'neural-net', 'perceptron', 'activation', 'weight-init', 'data-augment',
  'semantic-search', 'vector-embed', 'llm-ops', 'context-cache', 'agentic',
]

// HSL -> #rrggbb. Pure math; runs once at module init.
function hslToHex(h: number, s: number, l: number): string {
  s /= 100
  l /= 100
  const k = (n: number) => (n + h / 30) % 12
  const a = s * Math.min(l, 1 - l)
  const f = (n: number) =>
    l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)))
  const toHex = (x: number) =>
    Math.round(255 * x).toString(16).padStart(2, '0')
  return `#${toHex(f(0))}${toHex(f(8))}${toHex(f(4))}`
}

// Build a team theme from a single hue. Distinct hues -> distinct colors.
function makeTheme(hue: number): TeamTheme {
  const primary = hslToHex(hue, 70, 48)
  const hover = hslToHex(hue, 75, 62)
  const bubble = hslToHex(hue, 60, 22)
  // glow is the primary as an rgba; reuse the rgb channels from the hex.
  const r = parseInt(primary.slice(1, 3), 16)
  const g = parseInt(primary.slice(3, 5), 16)
  const b = parseInt(primary.slice(5, 7), 16)
  return { primary, hover, glow: `rgba(${r},${g},${b},0.3)`, bubble }
}

// 50 teams, hues evenly spaced 360/50 = 7.2 degrees apart -> all distinct.
export const TEAM_THEMES: Record<string, TeamTheme> = Object.fromEntries(
  TEAM_IDS.map((id, i) => [id, makeTheme((i * 360) / TEAM_IDS.length)])
)

export const TEAM_COLORS: Record<string, string> = Object.fromEntries(
  Object.entries(TEAM_THEMES).map(([k, v]) => [k, v.primary])
)

export const SHORT_APPROACH: Record<string, string> = {
  'Dynamic Programming': 'DP Solver',
  'Enumerate & Simulate': 'Enum & Sim',
}
