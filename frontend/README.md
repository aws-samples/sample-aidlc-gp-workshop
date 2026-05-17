# AI Innovation Grand Prix: Frontend

React 19 + TypeScript + Vite frontend for the GP AI Strategy Game. Players join teams, answer spec questions via a guided chat, then watch an AI Race Engineer build and test their strategy code in real-time.

## Tech Stack

- **React 19** with TypeScript
- **Vite 7** for dev server and build
- **Plain CSS** (no Tailwind) in `App.css`
- **aws4fetch** for SigV4-signed API calls
- **react-markdown** + **remark-gfm** for rendering agent responses

## Architecture

```
App.tsx (single-file SPA)
  |
  +-- Team Selection Grid (landing view)
  +-- Chat View (spec Q&A + build monitoring)
  |     +-- Hand-raise queue UI
  |     +-- PRD review panel
  |     +-- Build streaming (SSE via fetch + ReadableStream)
  |     +-- Build Complete Card
  |           +-- Stats bar (version, time, championship, tokens, approach)
  |           +-- Build Insights (auto-generated analysis + follow-up chat)
  |           +-- Spec Decisions panel (foldable)
  |           +-- Build Performance chart (SVG, version-over-version)
  |           +-- Race Results (foldable)
  |           +-- Championship Standings (foldable)
  |           +-- Generated Code + Build Output + Build Log (foldable)
  +-- Leaderboard overlay
```

## Auth

All API calls are signed with SigV4 via Cognito Identity Pool (unauthenticated):

- `frontend/src/aws-auth.ts`: credential management, auto-refresh 60s before expiry
- `signedFetch()`: drop-in replacement for `fetch()` that signs requests
- WebSocket uses presigned URL (`signQuery: true`)

Env vars (written by `deploy.sh`):
- `VITE_WS_URL`: WebSocket API endpoint
- `VITE_API_URL`: HTTP API endpoint
- `VITE_STREAM_BUILD_URL`: REST API streaming endpoint
- `VITE_IDENTITY_POOL_ID`: Cognito Identity Pool ID
- `VITE_AWS_REGION`: AWS region

## Key Features

### Build Insights (new)

Replaces the old "Build Q&A" section. When a build completes:
1. Auto-triggers `streamInsights(genSk, '__INSIGHTS__')`: the Build Insights agent analyzes spec decisions, race results, and build stats
2. Streams the analysis via SSE from `stream_build` Lambda in `build-insights` mode
3. Cached in DDB, so subsequent views return instantly
4. Follow-up chat input allows drilling into specific aspects
5. Messages are keyed per `gen_sk`, so switching build tabs preserves conversations

### Build Complete Card Layout

Ordered for quick comprehension:
1. **Stats bar**: Version, build time, championship time, tokens, approach
2. **Build Insights**: Auto-generated analysis with follow-up chat
3. **Spec Decisions**: Foldable panel showing all 6 choices
4. **Build Performance Chart**: SVG line chart (version-over-version championship time)
5. **Race Results**: Foldable per-race breakdown
6. **Championship Standings**: Foldable leaderboard with team colors
7. **Code & Build Output**: Foldable sections for generated code, full output, build log

### Polling Architecture

Frontend polls `GET /teams/{id}/messages?since=<last_sk>` at 1s interval. No persistent WebSocket for chat; WebSocket is only used for the initial join handshake.

## Development

```bash
cd frontend
npm install
npm run dev      # Vite dev server on :5173
npm run build    # Production build to dist/
npm run lint     # ESLint
```

## Deployment

```bash
# Full stack (CDK + Lambda + frontend)
./scripts/deploy.sh

# Frontend is built by deploy.sh step 5, synced to S3, CloudFront invalidated
```

## Tests

```bash
cd frontend
npx vitest run   # Unit tests (structural validation of App.tsx)
```

Tests in `src/__tests__/App.test.tsx` validate layout order, section presence, and that old removed features (Build Q&A, architecture diagram) are gone.
