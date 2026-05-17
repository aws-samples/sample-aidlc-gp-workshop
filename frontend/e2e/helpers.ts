import { Page, expect } from '@playwright/test'
import { CognitoIdentityClient, GetIdCommand, GetCredentialsForIdentityCommand } from '@aws-sdk/client-cognito-identity'
import { AwsClient } from 'aws4fetch'
import { readFileSync } from 'fs'
import { resolve, dirname } from 'path'
import { fileURLToPath } from 'url'

// Load Identity Pool ID from .env for SigV4 signing
function loadEnvVar(key: string): string {
  const envPath = resolve(dirname(fileURLToPath(import.meta.url)), '../.env')
  try {
    const content = readFileSync(envPath, 'utf-8')
    for (const line of content.split('\n')) {
      const [k, ...rest] = line.split('=')
      if (k?.trim() === key) return rest.join('=').trim()
    }
  } catch { /* .env may not exist */ }
  return ''
}

const API_URL = process.env.API_URL || loadEnvVar('VITE_API_URL')
const IDENTITY_POOL_ID = process.env.VITE_IDENTITY_POOL_ID || loadEnvVar('VITE_IDENTITY_POOL_ID')
const REGION = process.env.VITE_AWS_REGION || loadEnvVar('VITE_AWS_REGION') || 'us-west-2'

let _awsClient: AwsClient | null = null
let _identityId: string | null = null

async function getAwsClient(): Promise<AwsClient> {
  if (_awsClient) return _awsClient
  const cognito = new CognitoIdentityClient({ region: REGION })
  if (!_identityId) {
    const { IdentityId } = await cognito.send(new GetIdCommand({ IdentityPoolId: IDENTITY_POOL_ID }))
    _identityId = IdentityId!
  }
  const { Credentials } = await cognito.send(
    new GetCredentialsForIdentityCommand({ IdentityId: _identityId })
  )
  _awsClient = new AwsClient({
    accessKeyId: Credentials!.AccessKeyId!,
    secretAccessKey: Credentials!.SecretKey!,
    sessionToken: Credentials!.SessionToken!,
  })
  return _awsClient
}

/** SigV4-signed fetch for E2E test API calls. Falls back to plain fetch if no Identity Pool. */
export async function signedFetch(url: string, init?: RequestInit): Promise<Response> {
  if (!IDENTITY_POOL_ID) return fetch(url, init)
  const client = await getAwsClient()
  return client.fetch(url, init)
}

/** Reset a team's state via the reset endpoint so tests start clean. */
export async function resetTeam(teamId: string) {
  const res = await signedFetch(`${API_URL}/teams/${teamId}/reset`, { method: 'POST' })
  if (!res.ok && res.status !== 404) {
    throw new Error(`Failed to reset team ${teamId}: ${res.status}`)
  }
}

/** Poll the /teams API until the team shows expected member count. */
export async function waitForMember(teamId: string, expectedCount: number, timeoutMs = 10_000) {
  const start = Date.now()
  while (Date.now() - start < timeoutMs) {
    const res = await signedFetch(`${API_URL}/teams`)
    if (res.ok) {
      const teams = await res.json()
      const team = teams.find((t: { team_id: string }) => t.team_id === teamId)
      if (team && team.member_count >= expectedCount) return team
    }
    await new Promise(r => setTimeout(r, 1000))
  }
  throw new Error(`Timeout waiting for ${expectedCount} members on team ${teamId}`)
}

/** Navigate to the app and land on the team selection page. */
export async function goToTeamSelect(page: Page) {
  await page.goto('/')
  await page.getByRole('button', { name: 'Start' }).click()
  await expect(page.getByRole('heading', { name: 'GP Strategy Grand Prix' })).toBeVisible()
}

/** Join a team with the given nickname. */
export async function joinTeam(page: Page, teamName: string, nickname: string) {
  await page.getByRole('button', { name: new RegExp(teamName) }).click()
  await page.getByPlaceholder('Your nickname...').fill(nickname)
  await page.getByRole('button', { name: 'Enter Pit Lane' }).click()
  await expect(page.getByRole('heading', { name: new RegExp(`GP.*${teamName}`, 'i') })).toBeVisible()
}

/** Wait for the welcome message and start spec gathering. */
export async function startSpec(page: Page) {
  await expect(page.getByRole('button', { name: /Start Specification Gathering/ })).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: /Start Specification Gathering/ }).click()
  // Wait for spec nav to appear
  await expect(page.getByRole('button', { name: 'Func Specs' })).toBeVisible({ timeout: 10_000 })
}

/** Get the current question number from the telemetry bar. */
export async function getQuestionNumber(page: Page): Promise<number> {
  const text = await page.locator('.telemetry-bar').textContent() || ''
  const match = text.match(/QUESTION\s*(\d+)/)
  return match ? parseInt(match[1], 10) : 0
}

/** Wait for the decision panel to show a specific question number. */
export async function waitForQuestion(page: Page, num: number) {
  await expect(async () => {
    const current = await getQuestionNumber(page)
    expect(current).toBe(num)
  }).toPass({ timeout: 30_000 })
}

/** Confirm the current decision with the Confirm Choice button. */
export async function confirmChoice(page: Page) {
  await page.getByRole('button', { name: 'Confirm Choice' }).click()
}

/**
 * Wait for the Design Lead to respond (question advances or pushback appears).
 * Returns the new question number.
 */
export async function waitForDesignLeadResponse(page: Page, currentQuestion: number): Promise<number> {
  // Wait for either: next question, or pushback text, or confirmed badge
  await expect(async () => {
    const newQ = await getQuestionNumber(page)
    const pushback = await page.locator('.decision-pushback').count()
    const waiting = await page.getByRole('button', { name: /Waiting for Spec Lead/ }).count()
    // Either moved to next question, got pushback, or still has confirm button
    expect(newQ > currentQuestion || pushback > 0 || waiting === 0).toBeTruthy()
  }).toPass({ timeout: 45_000 })
  return getQuestionNumber(page)
}

/** Select a card option by partial text match. */
export async function selectCard(page: Page, text: string) {
  await page.locator('.decision-card').filter({ hasText: text }).click()
}

/** Select multiple card options (for multi-select decisions). */
export async function selectMultipleCards(page: Page, texts: string[]) {
  for (const text of texts) {
    await page.locator('.decision-card').filter({ hasText: text }).click()
  }
}

/** Confirm a slider decision with the current value. */
export async function confirmSlider(page: Page) {
  await confirmChoice(page)
}

/** Confirm a rank decision with the default order. */
export async function confirmRank(page: Page) {
  await confirmChoice(page)
}

export { API_URL }
