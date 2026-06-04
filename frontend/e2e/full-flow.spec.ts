/**
 * GP Strategy Game — End-to-end UI test
 *
 * Covers the complete user journey:
 *   1. Landing page
 *   2. Team selection
 *   3. Join with nickname
 *   4. Welcome + Start Spec
 *   5. All 6 decision points (sliders, cards, rank, multi-select)
 *   6. Auto-build trigger
 *   7. Modify Spec flow
 *   8. Menu interactions
 *
 * Usage:
 *   npx playwright test e2e/full-flow.spec.ts
 *   npx playwright test e2e/full-flow.spec.ts --headed   # watch in browser
 *
 * Env vars:
 *   BASE_URL  — frontend URL (default: CloudFront)
 *   API_URL   — HTTP API URL (default: API Gateway)
 *   TEST_TEAM — team ID to use (default: "zero-shot")
 */

import { test, expect } from '@playwright/test'
import {
  resetTeam,
  goToTeamSelect,
  joinTeam,
  startSpec,
  getQuestionNumber,
  waitForQuestion,
  confirmChoice,
  waitForDesignLeadResponse,
  selectCard,
  selectMultipleCards,
  signedFetch,
  API_URL,
} from './helpers'

const TEAM_ID = process.env.TEST_TEAM || 'zero-shot'
const TEAM_NAME = 'Zero Shot Racing'
const NICKNAME = `e2e_${Date.now().toString(36)}`

test.describe.serial('Full game flow', () => {
  test.beforeAll(async () => {
    await resetTeam(TEAM_ID)
  })

  // -------------------------------------------------------
  // Screen 1: Landing page
  // -------------------------------------------------------
  test('1 — Landing page renders correctly', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByRole('heading', { name: /GP.*Strategy Game/i })).toBeVisible()
    await expect(page.locator('.landing-brief-label')).toHaveText('Brief:')
    await expect(page.locator('.landing-description')).toHaveCSS('text-align', 'justify')
    // Step numbers are visible and large
    const stepNums = page.locator('.landing-step-num')
    await expect(stepNums).toHaveCount(3)
    await expect(page.getByRole('button', { name: 'Start' })).toBeVisible()
  })

  // -------------------------------------------------------
  // Screen 2: Team selection
  // -------------------------------------------------------
  test('2 — Team selection shows 10 real teams, no loadtest', async ({ page }) => {
    await goToTeamSelect(page)
    const cards = page.locator('.team-card')
    await expect(cards).toHaveCount(10)
    // No loadtest teams
    for (const card of await cards.all()) {
      const text = await card.textContent()
      expect(text).not.toContain('loadtest')
    }
    // Each card has a name and phase
    for (const card of await cards.all()) {
      const name = card.locator('h3')
      await expect(name).not.toBeEmpty()
    }
  })

  // -------------------------------------------------------
  // Screen 3: Nickname entry + join
  // -------------------------------------------------------
  test('3 — Join team with nickname', async ({ page }) => {
    await goToTeamSelect(page)

    // Click the test team
    await page.getByRole('button', { name: new RegExp(TEAM_NAME) }).click()

    // Nickname screen
    await expect(page.getByPlaceholder('Your nickname...')).toBeVisible()
    const enterBtn = page.getByRole('button', { name: 'Enter Pit Lane' })
    await expect(enterBtn).toBeDisabled()

    // Type nickname — button should enable
    await page.getByPlaceholder('Your nickname...').fill(NICKNAME)
    await expect(enterBtn).toBeEnabled()

    // Back button works
    await page.getByRole('button', { name: 'Back' }).click()
    await expect(page.locator('.team-card')).toHaveCount(10)

    // Re-select and join
    await joinTeam(page, TEAM_NAME, NICKNAME)
  })

  // -------------------------------------------------------
  // Screen 4: Chat + Welcome + Start Spec
  // -------------------------------------------------------
  test('4 — Welcome message and spec gate', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)

    // Welcome message appears
    await expect(page.getByRole('button', { name: /Start Specification Gathering/ })).toBeVisible({ timeout: 30_000 })

    // Start spec gathering
    await startSpec(page)

    // Should see spec nav tabs
    await expect(page.getByRole('button', { name: 'Overview' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Func Specs' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Tech Specs' })).toBeVisible()
  })

  // -------------------------------------------------------
  // Decision 1: Risk Profile (slider, 1-10)
  // -------------------------------------------------------
  test('5 — Q1: Risk Profile slider', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)
    await startSpec(page)

    await waitForQuestion(page, 1)
    const narrative = page.locator('.decision-narrative')
    await expect(narrative).toContainText('risk')

    // Slider is visible
    const slider = page.locator('.decision-slider-input')
    await expect(slider).toBeVisible()

    // Slider labels are visible and readable
    const labels = page.locator('.decision-slider-anchor')
    await expect(labels.first()).toBeVisible()

    // Confirm with default slider value
    await confirmChoice(page)

    // Should show "Waiting for Spec Lead..."
    await expect(page.getByRole('button', { name: /Waiting for Spec Lead/ })).toBeVisible()
  })

  // -------------------------------------------------------
  // Decision 2: Pit Stop Budget (cards)
  // -------------------------------------------------------
  test('6 — Q2: Pit Stop Budget cards', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)
    await startSpec(page)

    await waitForQuestion(page, 2)
    const narrative = page.locator('.decision-narrative')
    await expect(narrative).toContainText('pit stop')

    // Cards are visible
    const cards = page.locator('.decision-card')
    const count = await cards.count()
    expect(count).toBeGreaterThanOrEqual(3)

    // Select an option
    await selectCard(page, 'No limit')
    await confirmChoice(page)
    await expect(page.getByRole('button', { name: /Waiting for Spec Lead/ })).toBeVisible()
  })

  // -------------------------------------------------------
  // Decision 3: Weather Gamble (slider, 1-5)
  // -------------------------------------------------------
  test('7 — Q3: Weather Gamble slider', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)
    await startSpec(page)

    await waitForQuestion(page, 3)
    const narrative = page.locator('.decision-narrative')
    await expect(narrative).toContainText(/rain|weather/i)

    const slider = page.locator('.decision-slider-input')
    await expect(slider).toBeVisible()

    // Labels should not be clipped
    const labels = page.locator('.decision-slider-anchor')
    for (const label of await labels.all()) {
      await expect(label).toBeVisible()
    }

    await confirmChoice(page)
    await expect(page.getByRole('button', { name: /Waiting for Spec Lead/ })).toBeVisible()
  })

  // -------------------------------------------------------
  // Decision 4: Strategic Priorities (rank widget)
  // -------------------------------------------------------
  test('8 — Q4: Strategic Priorities rank widget', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)
    await startSpec(page)

    await waitForQuestion(page, 4)
    const narrative = page.locator('.decision-narrative')
    await expect(narrative).toContainText(/rank|matters most/i)

    // Rank widget has move-up/move-down buttons
    const upButtons = page.getByRole('button', { name: 'Move up' })
    await expect(upButtons.first()).toBeVisible()

    // First item's up button should be disabled
    await expect(upButtons.first()).toBeDisabled()

    // Confirm with default rank order
    await confirmChoice(page)
    await expect(page.getByRole('button', { name: /Waiting for Spec Lead/ })).toBeVisible()
  })

  // -------------------------------------------------------
  // Decision 5: Implementation Approach (multi-select cards, frontend-routed via Design Lead)
  // -------------------------------------------------------
  test('9 — Q5: Approach multi-select', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)
    await startSpec(page)

    await waitForQuestion(page, 5)
    const narrative = page.locator('.decision-narrative')
    await expect(narrative).toContainText(/Race Engineer builds/i)

    // Multi-select note visible
    await expect(page.locator('.decision-multiselect-note')).toContainText('multiple selections')

    // Select DP + Enumerate
    await selectMultipleCards(page, ['Dynamic Programming', 'Enumerate & Simulate'])

    // Verify both are selected
    const selected = page.locator('.decision-card.selected')
    await expect(selected).toHaveCount(2)

    await confirmChoice(page)
    // This goes to Design Lead, so wait for response
    await expect(page.getByRole('button', { name: /Waiting for Spec Lead/ })).toBeVisible()
  })

  // -------------------------------------------------------
  // Decision 6: Coding Methodology (frontend-only, 2 cards)
  // -------------------------------------------------------
  test('10 — Q6: Methodology (frontend-only)', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)
    await startSpec(page)

    await waitForQuestion(page, 6)
    const narrative = page.locator('.decision-narrative')
    await expect(narrative).toContainText(/methodology/i)

    // Two options
    const cards = page.locator('.decision-card')
    await expect(cards).toHaveCount(2)

    // Select TDD
    await selectCard(page, 'TDD')
    await confirmChoice(page)

    // Should transition to build mode (no "Waiting for Spec Lead" — this is frontend-only)
    await expect(page.locator('.build-actions, .build-tabs, .build-stream-container')).toBeVisible({ timeout: 15_000 })
  })

  // -------------------------------------------------------
  // Build mode
  // -------------------------------------------------------
  test('11 — Build mode shows build tabs and actions', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)

    // Poll should detect prd_locked and switch to build mode
    await expect(page.getByRole('button', { name: 'BUILD' })).toBeVisible({ timeout: 15_000 })
    await page.getByRole('button', { name: 'BUILD' }).click()

    // Build tabs should show the selected approaches
    const tabs = page.locator('.build-tab')
    const tabCount = await tabs.count()
    expect(tabCount).toBeGreaterThanOrEqual(1)

    // Wait for build to complete or show progress
    await expect(page.locator('.build-stream-container, .build-actions, .build-tabs')).toBeVisible()
  })

  // -------------------------------------------------------
  // Modify Spec
  // -------------------------------------------------------
  test('12 — Modify Spec returns to spec questions', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)

    // Wait for build mode
    await expect(page.getByRole('button', { name: 'BUILD' })).toBeVisible({ timeout: 15_000 })
    await page.getByRole('button', { name: 'BUILD' }).click()

    // Wait for Modify Spec button (appears after build completes)
    const modifyBtn = page.locator('.btn-modify-spec')
    // If build is still running, we may not see Modify Spec yet — skip gracefully
    const modifyVisible = await modifyBtn.isVisible().catch(() => false)
    if (!modifyVisible) {
      test.skip(true, 'Build still running — Modify Spec not available yet')
      return
    }

    await modifyBtn.click()

    // Should switch to spec mode
    await expect(page.getByRole('button', { name: 'Func Specs' })).toBeVisible({ timeout: 10_000 })
  })

  // -------------------------------------------------------
  // Previous Build Insights in spec wizard
  // -------------------------------------------------------
  test('12b — Previous Build Insights visible after Modify Spec', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)

    // Wait for build mode
    await expect(page.getByRole('button', { name: 'BUILD' })).toBeVisible({ timeout: 15_000 })
    await page.getByRole('button', { name: 'BUILD' }).click()

    // Wait for build to complete (build insights auto-generate on complete)
    const modifyBtn = page.locator('.btn-modify-spec')
    const modifyVisible = await modifyBtn.isVisible().catch(() => false)
    if (!modifyVisible) {
      test.skip(true, 'Build not complete — cannot test modify spec insights')
      return
    }

    // Wait for build insights to load (the assistant message in build-insights-section)
    await expect(page.locator('.build-insights-messages .build-qa-msg.assistant')).toBeVisible({ timeout: 30_000 })

    // Click Modify Spec
    await modifyBtn.click()

    // Confirm modification
    const confirmBtn = page.getByRole('button', { name: /Yes, let/ })
    if (await confirmBtn.isVisible().catch(() => false)) {
      await confirmBtn.click()
    }

    // Should be in spec mode
    await expect(page.getByRole('button', { name: 'Func Specs' })).toBeVisible({ timeout: 10_000 })

    // Wait for first question
    await waitForQuestion(page, 1)

    // "Previous Build Insights" details section should exist
    const insightsPanel = page.locator('details.spec-progress-panel >> text=Previous Build Insights')
    await expect(insightsPanel).toBeVisible({ timeout: 5_000 })

    // Take screenshot for visual verification
    await page.screenshot({ path: 'screenshots/e2e_previous_insights.png' })

    // Expand the section and verify it has markdown content
    await insightsPanel.click()
    const insightsContent = page.locator('.spec-insights-content')
    await expect(insightsContent).toBeVisible()
    await expect(insightsContent).not.toBeEmpty()

    // Take screenshot of expanded insights
    await page.screenshot({ path: 'screenshots/e2e_previous_insights_expanded.png' })
  })

  // -------------------------------------------------------
  // Menu interactions
  // -------------------------------------------------------
  test('13 — Hamburger menu opens and shows options', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)

    // Open hamburger menu
    const menuBtn = page.getByRole('button', { name: /☰/ })
    await expect(menuBtn).toBeVisible()
    await menuBtn.click()

    // Menu panel should be visible
    await expect(page.locator('.menu-panel, .hamburger-menu')).toBeVisible()
  })

  // -------------------------------------------------------
  // Custom input field
  // -------------------------------------------------------
  test('14 — Custom text input works on decision panel', async ({ page }) => {
    // Reset for a clean run
    await resetTeam(TEAM_ID)
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)
    await startSpec(page)

    await waitForQuestion(page, 1)

    // Type a custom strategy
    const customInput = page.getByPlaceholder('Ask a question or enter a custom input...')
    await expect(customInput).toBeVisible()
    await customInput.fill('Custom test strategy')

    // Confirm button should be enabled
    const confirmBtn = page.getByRole('button', { name: 'Confirm Choice' })
    await expect(confirmBtn).toBeEnabled()
  })

  // -------------------------------------------------------
  // Input cleared between questions
  // -------------------------------------------------------
  test('15 — Custom input clears when question changes', async ({ page }) => {
    await goToTeamSelect(page)
    await joinTeam(page, TEAM_NAME, NICKNAME)
    await startSpec(page)

    await waitForQuestion(page, 1)

    // Type something in custom input
    const customInput = page.getByPlaceholder('Ask a question or enter a custom input...')
    await customInput.fill('Should be cleared')

    // Confirm the slider (default value)
    await confirmChoice(page)

    // Wait for next question
    await waitForQuestion(page, 2)

    // Custom input should be cleared
    const newInput = page.getByPlaceholder('Ask a question or enter a custom input...')
    await expect(newInput).toHaveValue('')
  })
})

// -------------------------------------------------------
// Standalone tests (no serial dependency)
// -------------------------------------------------------

test.describe('Team selection edge cases', () => {
  test('Leaderboard button works', async ({ page }) => {
    await goToTeamSelect(page)
    const leaderboardBtn = page.getByRole('button', { name: 'Leaderboard' })
    await expect(leaderboardBtn).toBeVisible()
  })

  test('Team cards show member count and phase', async ({ page }) => {
    await goToTeamSelect(page)
    const cards = page.locator('.team-card')
    const first = cards.first()
    await expect(first.locator('.phase-badge')).toBeVisible()
    await expect(first.locator('.member-count')).toBeVisible()
  })
})

test.describe('Hand-raise / floor control', () => {
  test('Solo player does not see hand-raise strip', async ({ page }) => {
    const soloTeam = 'rag'
    await resetTeam(soloTeam)
    await goToTeamSelect(page)
    await joinTeam(page, 'RAG Motorsport', `solo_${Date.now().toString(36)}`)
    await startSpec(page)

    await waitForQuestion(page, 1)
    // Hand-raise strip should NOT be visible for solo player
    const strip = page.locator('.hand-raise-strip')
    await expect(strip).toHaveCount(0)
  })
})

test.describe('API smoke tests', () => {
  test('/teams returns the seeded teams with expected fields', async () => {
    const res = await signedFetch(`${API_URL}/teams`)
    expect(res.ok).toBe(true)
    const teams = await res.json()
    // The seeded count is configurable (--num-teams, 1-50, default 10).
    expect(teams.length).toBeGreaterThanOrEqual(1)
    expect(teams.length).toBeLessThanOrEqual(50)
    for (const team of teams) {
      expect(team).toHaveProperty('team_id')
      expect(team).toHaveProperty('team_name')
      expect(team).toHaveProperty('phase')
      expect(team).toHaveProperty('member_count')
      expect(team.team_id).not.toMatch(/^loadtest/)
    }
  })

  test('/teams/{id}/messages returns poll data', async () => {
    const res = await signedFetch(`${API_URL}/teams/hallucination/messages?since=`)
    expect(res.ok).toBe(true)
    const data = await res.json()
    expect(data).toHaveProperty('messages')
    expect(data).toHaveProperty('prd_sections_complete')
    expect(data).toHaveProperty('prd_locked')
    expect(data).toHaveProperty('members')
  })
})
