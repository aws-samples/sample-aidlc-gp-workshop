import { describe, it, expect, vi, beforeEach } from 'vitest'

// Mock the AWS SDK before importing the module
const mockSend = vi.fn()
vi.mock('@aws-sdk/client-cognito-identity', () => ({
  CognitoIdentityClient: vi.fn(() => ({ send: mockSend })),
  GetIdCommand: vi.fn((params: Record<string, string>) => ({ ...params, _type: 'GetId' })),
  GetCredentialsForIdentityCommand: vi.fn((params: Record<string, string>) => ({ ...params, _type: 'GetCreds' })),
}))

vi.mock('aws4fetch', () => ({
  AwsClient: vi.fn().mockImplementation(() => ({
    fetch: vi.fn().mockResolvedValue(new Response('ok')),
    sign: vi.fn().mockResolvedValue({ url: 'wss://signed.example.com' }),
  })),
}))

// Stub import.meta.env
vi.stubEnv('VITE_AWS_REGION', 'us-west-2')
vi.stubEnv('VITE_IDENTITY_POOL_ID', 'us-west-2:test-pool-id')

describe('aws-auth', () => {
  beforeEach(() => {
    vi.resetModules()
    mockSend.mockReset()
    mockSend
      .mockResolvedValueOnce({ IdentityId: 'us-west-2:test-identity' })
      .mockResolvedValueOnce({
        Credentials: {
          AccessKeyId: 'AKIATEST',
          SecretKey: 'secrettest',
          SessionToken: 'tokentest',
          Expiration: new Date(Date.now() + 3600_000),
        },
      })
  })

  it('signedFetch returns a response', async () => {
    const { signedFetch } = await import('../aws-auth')
    const resp = await signedFetch('https://api.example.com/test')
    expect(resp).toBeDefined()
  })

  it('presignWebSocketUrl returns a signed URL', async () => {
    const { presignWebSocketUrl } = await import('../aws-auth')
    const url = await presignWebSocketUrl('wss://ws.example.com')
    expect(url).toContain('wss://')
  })

  it('warmCredentials does not throw', async () => {
    const { warmCredentials } = await import('../aws-auth')
    await expect(warmCredentials()).resolves.not.toThrow()
  })

  it('refreshCredentials forces new credentials', async () => {
    const { refreshCredentials } = await import('../aws-auth')
    // Reset mocks for fresh calls
    mockSend.mockReset()
    mockSend
      .mockResolvedValueOnce({ IdentityId: 'us-west-2:test-identity' })
      .mockResolvedValueOnce({
        Credentials: {
          AccessKeyId: 'AKIANEW',
          SecretKey: 'secretnew',
          SessionToken: 'tokennew',
          Expiration: new Date(Date.now() + 3600_000),
        },
      })
    await expect(refreshCredentials()).resolves.not.toThrow()
  })

  it('caches credentials on subsequent calls', async () => {
    const mod = await import('../aws-auth')
    // First call
    await mod.signedFetch('https://api.example.com/test1')
    const callCount1 = mockSend.mock.calls.length

    // Second call should use cache (no additional send calls for GetId/GetCreds)
    await mod.signedFetch('https://api.example.com/test2')
    const callCount2 = mockSend.mock.calls.length
    // Should not have made more CognitoIdentity calls
    expect(callCount2).toBe(callCount1)
  })
})
