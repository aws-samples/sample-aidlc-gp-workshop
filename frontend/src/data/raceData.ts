export interface DecisionPoint {
  id: number
  lap: number
  totalLaps: number
  narrative: string
  topic: string
  options: string[]
  /** Percentage along the pit lane where the car pauses (0-100) */
  pauseAt: number
  /** Per-option description lines (shown below option text in tech spec topics) */
  optionDescriptions?: string[]
  /** Allow selecting multiple options */
  multiSelect?: boolean
  /** Note shown below cards in multi-select mode */
  multiSelectNote?: string
  /** Maximum number of selections in multi-select mode */
  multiSelectMax?: number
  /** Widget type for this decision point */
  widgetType?: 'cards' | 'slider' | 'rank'
  /** Slider minimum value */
  sliderMin?: number
  /** Slider maximum value */
  sliderMax?: number
  /** Labels for slider positions: { value: label } */
  sliderLabels?: Record<number, string>
}

export const TOTAL_LAPS = 56

export const DECISION_POINTS: DecisionPoint[] = [
  {
    id: 0,
    lap: 1,
    totalLaps: TOTAL_LAPS,
    narrative: "How much risk should your strategist take? A conservative call protects what you have — safe finishes, no DNFs. An aggressive call might gain 3 positions — or lose 5.",
    topic: 'Risk Profile',
    widgetType: 'slider',
    options: [],
    sliderMin: 1,
    sliderMax: 10,
    sliderLabels: { 1: 'Play it safe', 5: 'Balanced', 10: 'Aggressive' },
    pauseAt: 5,
  },
  {
    id: 1,
    lap: 20,
    totalLaps: TOTAL_LAPS,
    narrative: "Each pit stop costs ~22 seconds. What's the maximum number of stops your strategist should plan for?",
    topic: 'Pit Stop Budget',
    options: [
      '1 stop maximum — protect track position',
      'Up to 2 stops — balance pace and position',
      'No limit — the AI decides based on conditions',
      'As few as possible — only pit when forced',
    ],
    pauseAt: 25,
  },
  {
    id: 2,
    lap: 30,
    totalLaps: TOTAL_LAPS,
    narrative: "Rain is the great equalizer. When clouds roll in, does your strategist react immediately or gamble for position?",
    topic: 'Weather Gamble',
    widgetType: 'slider',
    options: [],
    sliderMin: 1,
    sliderMax: 5,
    sliderLabels: { 1: 'Pit immediately', 3: 'Wait and see', 5: 'Gamble — stay out' },
    pauseAt: 48,
  },
  {
    id: 3,
    lap: 40,
    totalLaps: TOTAL_LAPS,
    narrative: "Drag to rank what matters most to your strategist when making real-time calls.",
    topic: 'Strategic Priorities',
    widgetType: 'rank',
    options: [
      'Tyre life — protect the rubber, go long',
      'Adaptability — react fast to changing conditions',
      'Aggression windows — push hard when the gap is there',
    ],
    pauseAt: 68,
  },
  {
    id: 4,
    lap: 50,
    totalLaps: TOTAL_LAPS,
    narrative: 'Choose how your Race Engineer builds the strategy code.',
    topic: 'Implementation Approach',
    options: [
      'LLM-based',
      'Heuristic',
      'Dynamic Programming',
      'Enumerate & Simulate',
    ],
    optionDescriptions: [
      'Sends each scenario data to an AI LLM model and generate the strategy',
      'Writes rule-based if/then code driven by your spec decisions',
      'Uses a shortest-path algorithm across all lap/compound states',
      'Tries every valid combination, simulates each, keeps the fastest',
    ],
    multiSelect: true,
    multiSelectMax: 2,
    multiSelectNote: 'Select up to 2 — multiple selections trigger parallel builds',
    pauseAt: 88,
  },
  {
    id: 5,
    lap: 56,
    totalLaps: TOTAL_LAPS,
    narrative: 'Choose the coding methodology for your Race Engineer.',
    topic: 'Coding Methodology',
    options: [
      'Test Driven Development — tests first, then code to pass',
      'Diff & Review — code first, then review and iterate',
    ],
    optionDescriptions: [
      'Writes tests first as passing criteria, then iterates until all pass. Predictable, audit-ready.',
      'Writes code first, then reviews diffs and iterates on quality. Faster to first draft, exploratory.',
    ],
    pauseAt: 99,
  },
]

export const TOPIC_ICONS: Record<string, string> = {
  'Risk Profile': '🎲',
  'Pit Stop Budget': '🔧',
  'Weather Gamble': '🌧️',
  'Strategic Priorities': '🎯',
  'Implementation Approach': '⚙️',
  'Coding Methodology': '📋',
}

/** Short labels for pit lane markers */
export const PIT_STOP_LABELS = [
  'Risk',
  'Pit Stops',
  'Weather',
  'Priorities',
  'Approach',
  'Method',
]
