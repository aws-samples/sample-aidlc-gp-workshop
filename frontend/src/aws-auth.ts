import { CognitoIdentityClient, GetIdCommand, GetCredentialsForIdentityCommand } from '@aws-sdk/client-cognito-identity'
import { AwsClient } from 'aws4fetch'

const REGION = import.meta.env.VITE_AWS_REGION || 'us-west-2'
const IDENTITY_POOL_ID = import.meta.env.VITE_IDENTITY_POOL_ID || ''
const USER_POOL_ID = import.meta.env.VITE_USER_POOL_ID || ''
const USER_POOL_CLIENT_ID = import.meta.env.VITE_USER_POOL_CLIENT_ID || ''

const cognitoClient = new CognitoIdentityClient({ region: REGION })

let cachedClient: AwsClient | null = null
let cachedExpiration = 0
let identityId: string | null = null

// Admin auth state
let adminIdToken: string | null = null
let adminClient: AwsClient | null = null
let adminExpiration = 0
let adminIdentityId: string | null = null

async function getCredentials() {
  if (!identityId) {
    const { IdentityId } = await cognitoClient.send(
      new GetIdCommand({ IdentityPoolId: IDENTITY_POOL_ID })
    )
    identityId = IdentityId!
  }

  const { Credentials } = await cognitoClient.send(
    new GetCredentialsForIdentityCommand({ IdentityId: identityId })
  )

  return {
    accessKeyId: Credentials!.AccessKeyId!,
    secretAccessKey: Credentials!.SecretKey!,
    sessionToken: Credentials!.SessionToken!,
    expiration: Credentials!.Expiration!.getTime(),
  }
}

async function getAwsClient(): Promise<AwsClient> {
  if (cachedClient && cachedExpiration > Date.now() + 60_000) {
    return cachedClient
  }

  const creds = await getCredentials()
  cachedClient = new AwsClient({
    accessKeyId: creds.accessKeyId,
    secretAccessKey: creds.secretAccessKey,
    sessionToken: creds.sessionToken,
  })
  cachedExpiration = creds.expiration
  return cachedClient
}

export async function signedFetch(
  input: RequestInfo | URL,
  init?: RequestInit
): Promise<Response> {
  if (!IDENTITY_POOL_ID) return fetch(input, init)
  const client = await getAwsClient()
  return client.fetch(input, init)
}

export async function presignWebSocketUrl(url: string): Promise<string> {
  const client = await getAwsClient()
  const signed = await client.sign(url, { aws: { signQuery: true } })
  return signed.url
}

export async function warmCredentials(): Promise<void> {
  await getAwsClient()
}

export async function refreshCredentials(): Promise<void> {
  cachedClient = null
  cachedExpiration = 0
  await getAwsClient()
}

// -- Admin auth (Cognito User Pool) ------------------------------------------

export async function signInAdmin(username: string, password: string): Promise<void> {
  const endpoint = `https://cognito-idp.${REGION}.amazonaws.com/`
  const res = await fetch(endpoint, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/x-amz-json-1.1',
      'X-Amz-Target': 'AWSCognitoIdentityProviderService.InitiateAuth',
    },
    body: JSON.stringify({
      AuthFlow: 'USER_PASSWORD_AUTH',
      ClientId: USER_POOL_CLIENT_ID,
      AuthParameters: {
        USERNAME: username,
        PASSWORD: password,
      },
    }),
  })

  if (!res.ok) {
    const err = await res.json()
    if (err.__type?.includes('NewPasswordRequired') || err.ChallengeName === 'NEW_PASSWORD_REQUIRED') {
      throw new Error('NEW_PASSWORD_REQUIRED')
    }
    throw new Error(err.message || err.__type || 'Authentication failed')
  }

  const data = await res.json()

  if (data.ChallengeName === 'NEW_PASSWORD_REQUIRED') {
    throw new Error('NEW_PASSWORD_REQUIRED')
  }

  adminIdToken = data.AuthenticationResult.IdToken

  // Get authenticated credentials via Identity Pool
  const providerKey = `cognito-idp.${REGION}.amazonaws.com/${USER_POOL_ID}`

  const { IdentityId } = await cognitoClient.send(
    new GetIdCommand({
      IdentityPoolId: IDENTITY_POOL_ID,
      Logins: { [providerKey]: adminIdToken! },
    })
  )
  adminIdentityId = IdentityId!

  const { Credentials } = await cognitoClient.send(
    new GetCredentialsForIdentityCommand({
      IdentityId: adminIdentityId,
      Logins: { [providerKey]: adminIdToken! },
    })
  )

  adminClient = new AwsClient({
    accessKeyId: Credentials!.AccessKeyId!,
    secretAccessKey: Credentials!.SecretKey!,
    sessionToken: Credentials!.SessionToken!,
  })
  adminExpiration = Credentials!.Expiration!.getTime()
}

export async function respondToNewPasswordChallenge(
  username: string,
  newPassword: string,
  session: string
): Promise<void> {
  const endpoint = `https://cognito-idp.${REGION}.amazonaws.com/`
  const res = await fetch(endpoint, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/x-amz-json-1.1',
      'X-Amz-Target': 'AWSCognitoIdentityProviderService.RespondToAuthChallenge',
    },
    body: JSON.stringify({
      ChallengeName: 'NEW_PASSWORD_REQUIRED',
      ClientId: USER_POOL_CLIENT_ID,
      ChallengeResponses: {
        USERNAME: username,
        NEW_PASSWORD: newPassword,
      },
      Session: session,
    }),
  })

  if (!res.ok) {
    const err = await res.json()
    throw new Error(err.message || 'Failed to set new password')
  }
}

export function signOutAdmin(): void {
  adminIdToken = null
  adminClient = null
  adminExpiration = 0
  adminIdentityId = null
}

export function isAdminAuthenticated(): boolean {
  return adminClient !== null && adminExpiration > Date.now() + 60_000
}

async function getAdminClient(): Promise<AwsClient> {
  if (adminClient && adminExpiration > Date.now() + 60_000) {
    return adminClient
  }
  throw new Error('Admin not authenticated')
}

export async function adminSignedFetch(
  input: RequestInfo | URL,
  init?: RequestInit
): Promise<Response> {
  const client = await getAdminClient()
  return client.fetch(input, init)
}
