import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

const REQUIRED_ENV_VARS = [
  'VITE_WS_URL',
  'VITE_API_URL',
  'VITE_STREAM_BUILD_URL',
  'VITE_IDENTITY_POOL_ID',
  'VITE_USER_POOL_ID',
  'VITE_USER_POOL_CLIENT_ID',
  'VITE_AWS_REGION',
]

export default defineConfig(({ command, mode }) => {
  if (command === 'build') {
    const env = loadEnv(mode, process.cwd(), 'VITE_')
    const missing = REQUIRED_ENV_VARS.filter(v => !env[v])
    if (missing.length > 0) {
      throw new Error(
        `Missing required env vars for production build:\n  ${missing.join('\n  ')}\n` +
        'Ensure frontend/.env is written before building (see deploy scripts).'
      )
    }
  }

  return {
    plugins: [react()],
    server: {
      proxy: {
        '/api': 'http://localhost:8000',
        '/ws': {
          target: 'http://localhost:8000',
          ws: true,
          changeOrigin: true,
        },
      },
    },
  }
})
