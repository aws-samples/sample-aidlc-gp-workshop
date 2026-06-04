import { describe, it, expect } from 'vitest'
import { TEAM_IDS, TEAM_THEMES, TEAM_COLORS } from '../constants'

describe('team themes', () => {
  it('defines 50 team ids', () => {
    expect(TEAM_IDS).toHaveLength(50)
    expect(new Set(TEAM_IDS).size).toBe(50)
  })

  it('has a theme for every team id', () => {
    expect(Object.keys(TEAM_THEMES)).toHaveLength(50)
    for (const id of TEAM_IDS) {
      expect(TEAM_THEMES[id]).toBeDefined()
    }
  })

  it('gives every team a distinct primary color', () => {
    const primaries = TEAM_IDS.map((id) => TEAM_COLORS[id])
    expect(new Set(primaries).size).toBe(50)
  })

  it('produces valid hex colors', () => {
    for (const id of TEAM_IDS) {
      expect(TEAM_THEMES[id].primary).toMatch(/^#[0-9a-f]{6}$/)
      expect(TEAM_THEMES[id].hover).toMatch(/^#[0-9a-f]{6}$/)
      expect(TEAM_THEMES[id].bubble).toMatch(/^#[0-9a-f]{6}$/)
      expect(TEAM_THEMES[id].glow).toMatch(/^rgba\(\d+,\d+,\d+,0\.3\)$/)
    }
  })
})
