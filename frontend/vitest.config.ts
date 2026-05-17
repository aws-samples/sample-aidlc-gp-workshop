/// <reference types="vitest" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['src/__tests__/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    coverage: {
      provider: 'v8',
      include: ['src/components/**', 'src/aws-auth.ts'],
      thresholds: {
        lines: 70,
      },
    },
    reporter: ['default', 'junit'],
    outputFile: {
      junit: '../report-frontend.xml',
    },
  },
})
