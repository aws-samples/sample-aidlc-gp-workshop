import { describe, it, expect, vi } from 'vitest'
import { PHASE_LABELS } from '../constants'

// Mock the modules App.tsx imports (still needed if we ever render App)
vi.mock('react-markdown', () => ({
  default: ({ children }: { children: string }) => <div data-testid="markdown">{children}</div>,
}))
vi.mock('remark-gfm', () => ({ default: () => {} }))
vi.mock('../components/RaceReplay', () => ({
  default: () => <div data-testid="race-replay" />,
}))
vi.mock('../aws-auth', () => ({
  signedFetch: vi.fn().mockResolvedValue({ ok: true, json: () => Promise.resolve([]) }),
  presignWebSocketUrl: vi.fn(),
  warmCredentials: vi.fn(),
  refreshCredentials: vi.fn(),
}))

// Scan all .tsx source files under src/ to verify structural invariants.
// This replaces the old single-file App.tsx string matching and survives
// component extraction (Phase 3f onward).
function readAllSources(): string {
  const fs = require('fs')
  const path = require('path')
  const srcDir = path.join(__dirname, '..')
  const files: string[] = []

  function walk(dir: string) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name)
      if (entry.isDirectory() && entry.name !== 'node_modules' && entry.name !== '__tests__') {
        walk(full)
      } else if (entry.isFile() && /\.(tsx?)$/.test(entry.name)) {
        files.push(fs.readFileSync(full, 'utf-8'))
      }
    }
  }

  walk(srcDir)
  return files.join('\n')
}

describe('Build Complete Card', () => {
  it('stats bar labels include Version and Championship', () => {
    const allSource = readAllSources()
    expect(allSource).toContain("build-stat-label\">{t('build:stats.version')}")
    expect(allSource).toContain("build-stat-label\">{t('build:stats.championship')}")
    expect(allSource).toContain("V{latest.version}")
    expect(allSource).toContain("fmtTime(latest.total_race_time_s)")
  })

  it('spec panel is present with correct labels', () => {
    const allSource = readAllSources()
    expect(allSource).toContain("t('build:sections.specDecisions')")
    expect(allSource).toContain("spec-decisions-list")
    expect(allSource).toContain("spec-decision-label")
    expect(allSource).toContain("spec-decision-value")
  })

  it('insights section replaces build Q&A', () => {
    const allSource = readAllSources()
    expect(allSource).toContain("build-insights-section")
    expect(allSource).toContain("t('build:insights.title')")
    expect(allSource).toContain("streamInsights")
    // Old Q&A should be gone
    expect(allSource).not.toContain("handleBuildQA")
    expect(allSource).not.toContain("build-qa-section")
    expect(allSource).not.toContain("buildQAMessages")
  })

  it('layout order is correct', () => {
    const allSource = readAllSources()
    // Scope to the build-complete-card JSX block
    const cardStart = allSource.indexOf('build-complete-card')
    expect(cardStart).toBeGreaterThan(0)
    const cardSection = allSource.slice(cardStart)

    const statsPos = cardSection.indexOf('build-complete-stats')
    const insightsPos = cardSection.indexOf('build-insights-section')
    const specPos = cardSection.indexOf('spec-decisions-list')
    const chartPos = cardSection.indexOf('BuildMetricsChart')
    const raceResultsPos = cardSection.indexOf('build-race-results')
    const standingsPos = cardSection.indexOf('build-leaderboard')
    const codePos = cardSection.indexOf('build-foldable-sections')

    expect(statsPos).toBeLessThan(insightsPos)
    expect(insightsPos).toBeLessThan(raceResultsPos)
    expect(raceResultsPos).toBeLessThan(specPos)
    expect(specPos).toBeLessThan(chartPos)
    expect(chartPos).toBeLessThan(standingsPos)
    expect(standingsPos).toBeLessThan(codePos)
  })

  it('phase badge displays "Specifications" for product_discovery phase', () => {
    // Directly test the PHASE_LABELS constant
    expect(PHASE_LABELS['product_discovery']).toBe('Specifications')

    // Verify App.tsx uses PHASE_LABELS (import check)
    const allSource = readAllSources()
    expect(allSource).toContain("PHASE_LABELS")
  })

  it('stats bar includes Podiums label', () => {
    const allSource = readAllSources()
    expect(allSource).toContain("build-stat-label\">{t('build:stats.podiums')}")
  })

  it('race results show trophy icons for podiums and DNF indicator', () => {
    const allSource = readAllSources()
    expect(allSource).toContain('race-result-icon')
    expect(allSource).toContain("position === 1")
    expect(allSource).toContain("position === 2")
    expect(allSource).toContain("position === 3")
  })

  it('Application Architecture section is removed', () => {
    const allSource = readAllSources()
    expect(allSource).not.toContain("Application Architecture")
    expect(allSource).not.toContain("generateArchitectureDiagram")
  })
})
