# Architecture

Technical design notes for the AI Innovation Grand Prix workshop. The
[README](../README.md) covers what the workshop is and how to deploy it;
this document covers how the system is built.

## 1. System Diagram

```
                        BROWSER
          React 19 + TypeScript + Vite
    Team Select > Spec Wizard > Build View
       SigV4 signing via aws4fetch
      Cognito Identity Pool (unauth)
      Cognito User Pool (admin auth)
          |              |              |
          | SigV4        | Presigned    | SigV4              CloudFront + S3
          |              | URL          |                    + WAFv2
          v              v              v                    Static assets
  +---------------+  +----------+  +-----------+
  | HTTP API v2   |  | WS API   |  | REST v1   |
  | (IAM auth)    |  | v2 (IAM) |  | (IAM)     |
  |               |  |          |  | SSE stream|
  | /teams        |  | join     |  | /stream   |
  | /messages     |  | send     |  +-----------+
  | /generate     |  | raise    |       |
  | /lock-prd     |  | release  |       |
  | /build-qa     |  +----------+       |
  | /build-summary|       |             |
  | /hand-raise   |       |             |
  | /buy-tokens   |       |             |
  | /quick-build  |       |             |
  | /admin/*      |       |             |
  | /reset  ...   |       |             |
  +---------------+       |             |
          |               |             |
          v               v             v
  +----------------------------------------------+
  |           LAMBDA FUNCTIONS                   |
  |                                              |
  |  Python 3.12            Node.js 20           |
  |  +-----------------+    +------------------+ |
  |  | message-validate|    | stream-build     | |
  |  | (+ Guardrail)   |    | (SSE streaming)  | |
  |  |     |           |    |                  | |
  |  |     v           |    | Modes:           | |
  |  | message-process |    |  chat (spec)     | |
  |  | (async invoke)  |    |  build (engineer)| |
  |  +-----------------+    |  build-qa        | |
  |  | poll            |    |  build-insights  | |
  |  | generate        |    |  translate-      | |
  |  | build-summary   |    |    insights      | |
  |  | build-qa        |    |                  | |
  |  | admin-game      |    | 100KB SSE pad    | |
  |  | + 10 more       |    +------------------+ |
  +--------+-----------+-----------+-------------+
           |                       |
           v                       v
  +------------------+   +----------------------------+
  | DynamoDB         |   | BEDROCK AGENTCORE          |
  | (single table)   |   |                            |
  |                  |   | 3 Independent Runtimes     |
  | pk: TEAM#id      |   | (Container, ARM64 each)    |
  |  sk: META        |   |                            |
  |    | MEMBER#     |   | +----------+ +----------+  |
  |    | MSG#        |   | | Design   | | Race     |  |
  |    | GEN#        |   | | Lead     | | Engineer |  |
  |                  |   | | Strands  | | Claude   |  |
  | pk: CONN#connId  |   | | Agent    | | Agent SDK|  |
  |  sk: CONN        |   | +----------+ +----------+  |
  |                  |   |                            |
  | pk: ALLTIME      |   | +----------+               |
  |  sk: RUN#        |   | | Build    |               |
  |                  |   | | Insights |               |
  | pk: GAME         |   | | Strands  |               |
  |  sk: CONFIG      |   | +----------+               |
  +------------------+   +----------------------------+
                                    |
                                    v
                         +----------------------------+
                         | AMAZON BEDROCK             |
                         |                            |
                         | Claude Sonnet 4.6 (CRIS)   |
                         | Claude Haiku 4.5 (classify)|
                         | Bedrock Guardrail          |
                         |                            |
                         | Simulation Engine          |
                         | (pre-baked, 24 GP, stdlib) |
                         +----------------------------+
```

## 2. Key Data Flows

**Spec phase.** User types custom input → `stream-build` (mode=chat) →
AgentCore Design Lead classifies via Haiku (QUESTION vs CUSTOM_INPUT) →
routes to a specialist agent: the **Question Agent** explains trade-offs
and appends an `<!-- INFO_ONLY -->` marker (so the frontend knows not to
advance the spec), while the **Custom Input Agent** confirms clear inputs
or pushes back on vague ones → SSE stream back to browser. Predefined
selections are handled client-side (no agent call).

**Build phase.** PRD locked → `stream-build` (mode=build) → AgentCore
Race Engineer → writes `smart_strategy.py` using Bash + Write tools →
runs test against 24 scenarios → early exit on 24/24 valid → SSE stream
with live file writes, test runs, and race results.

**Build Q&A.** User asks a question about a build → `stream-build`
(mode=build-qa) → AgentCore (Build Insights runtime, `build-qa` agent
type) → SSE response. Stateless per request (fresh session ID, no DDB
storage). The legacy `build-qa` HTTP Lambda (`POST
/teams/{team_id}/build-qa`, direct `invoke_model`) is still deployed
as a fallback but is no longer wired to the frontend.

**Build Insights.** After a build completes the player can open the
insights panel → `stream-build` (mode=build-insights, `__INSIGHTS__`
sentinel) → AgentCore Build Insights runtime → structured "What Worked
/ What to Change" analysis cached on the GEN# item. Follow-up
questions reuse the same mode and are scoped to that build's session.
Cached insights are served back without re-invoking AgentCore.

**Translate Insights.** Non-English locales translate the cached
English insights via `stream-build` (mode=translate-insights) →
Bedrock `invoke_model` (Sonnet 4.6) with a translation system prompt
→ SSE delta stream. AgentCore is not involved.

**Polling.** Browser polls `GET /messages?since=<sk>` at 1 s intervals to
receive messages from other team members and agent responses stored in
DynamoDB. The poll response includes a `build_insights_summary` field — a
lightweight version-sorted list of `{sk, version, build_insights}` for
all completed builds with cached insights, available regardless of PRD
lock state.

## 3. DynamoDB Schema

Single-table design. Access patterns are expressed through partition key
(`pk`) + sort key (`sk`) combinations.

| pk | sk | Purpose |
|----|----|---------|
| `TEAM#{id}` | `META` | Team record (best race result, token budget) |
| `TEAM#{id}` | `MEMBER#{nick}` | Team member |
| `TEAM#{id}` | `MSG#{ts}#{uid}` | Chat messages (user + agent) |
| `TEAM#{id}` | `GEN#{ts}` | Generation records (build runs) |
| `TEAM#{id}` | `LOCK` | Floor control lock (5 min TTL) |
| `TEAM#{id}` | `HAND#{ts}#{nick}` | Hand-raise queue, SK-sorted |
| `CONN#{connId}` | `CONN` | WebSocket connection → team mapping |
| `ALLTIME` | `RUN#{time}#{team}` | All-time records (perfect 24/24 runs) |
| `GAME` | `CONFIG` | Admin-controlled flags (game lock, leaderboard lock) |

**Solo player rule.** When only 1 member is in a team, hand-raise is
hidden and the player always has the floor (auto-acquired on join,
auto-renewed on poll, stream Lambda skips lock validation).

## 4. Bedrock AgentCore Agents

Three independent AgentCore runtimes, one container per agent:

| Agent | Framework | Purpose |
|-------|-----------|---------|
| **Design Lead** (`agents/design-lead/`) | Strands Agent + Haiku classifier | PRD spec validation, question answering |
| **Race Engineer** (`agents/race-engineer/`) | Claude Agent SDK (CLI subprocess, Node.js 20) | Autonomous code generation — writes `smart_strategy.py`, runs tests |
| **Build Insights** (`agents/build-insights/`) | Strands Agent + direct invoke_model | Post-build analysis + build Q&A |

Cross-agent shared code (config, prompts, helpers) lives in
`agents/agent_shared/` and is copied into each container at build time.
It is **not** a runtime — it is a local Python package.

**Runtime ARN resolution.** All three runtimes are managed by a single
`@aws/agentcore` project at `agents/.agentcore-project/gpworkshop/`. After
`agentcore deploy`, the deploy scripts call `agentcore status --json` to
read the runtime ARNs and inject them into Lambda environment variables
(`DESIGN_LEAD_RUNTIME_ARN`, `RACE_ENGINEER_RUNTIME_ARN`,
`BUILD_INSIGHTS_RUNTIME_ARN`) and update the IAM policies on the invoking
Lambdas.

`agentcore.json` (runtime definitions), `aws-targets.json` (deploy targets,
account written from active `--profile` at deploy time), and
`.cli/deployed-state.json` (last-deployed-target tracking) are committed.
Per-agent `.bedrock_agentcore.yaml` files are obsolete and have been
removed — they were artefacts of the deprecated
`bedrock-agentcore-starter-toolkit` Python CLI.

## 5. Streaming (SSE)

A single Node.js Lambda (`lambda/stream_build/index.mjs`) handles
multiple streaming modes via a `mode` query parameter:

| Mode | Trigger | Agent | Behaviour |
|------|---------|-------|-----------|
| `chat` | User sends spec message | design-lead | Validate lock → guardrail → store user msg → stream → store assistant msg + extract PRD |
| `build` (default) | Generate / Quick Build button | race-engineer | Read PRD → stream AgentCore → periodic DDB flush → store generation result |
| `build-qa` | User asks about a build | build-qa (on Build Insights runtime) | Guardrail → stream AgentCore → return answer (no DDB) |
| `build-insights` | Insights panel opens / follow-up question | build-insights | Cache hit returns immediately; otherwise build context → stream AgentCore → cache result on GEN# item |
| `translate-insights` | Non-English locale renders cached insights | — (direct Bedrock) | `invoke_model` (Sonnet 4.6) → translation delta stream |

Each mode routes to the correct AgentCore runtime via a per-agent ARN
lookup (`RUNTIME_ARNS` map in `index.mjs`, `_RUNTIME_ARNS` dict in
`shared/agentcore.py`).

**SSE comment padding.** Lambda response streaming has an undocumented
~100 KB internal buffer. To achieve true token-level streaming, each SSE
event is followed by a comment pad (100 KB for the first 3 events, 10 KB
thereafter). The browser ignores SSE comments per spec.

**Fallback.** If `VITE_STREAM_BUILD_URL` is not configured, spec messages
fall back to the WebSocket path (`sendMessage` → `message_validate` →
async `message_process` → poll).

## 6. Guardrails

A single Bedrock Guardrail (`GPGameInputGuardrail`) is shared by all
three agents (Design Lead, Race Engineer, Build Insights / Build Q&A)
and applied at two boundaries: **INPUT** (before the model sees a user
message) and **OUTPUT** (before a model reply reaches the user).

All enforcement points use a **fail-closed** policy — if the guardrail
service is unavailable, the message is rejected with HTTP 503 rather
than allowed through.

### Filter strengths

| Filter | Input | Output | Notes |
|---|---|---|---|
| HATE / VIOLENCE / SEXUAL / INSULTS / MISCONDUCT | LOW | LOW | Relaxed from HIGH because routine racing vocabulary ("attack the corner", "kill the lap") was over-flagged |
| PROMPT_ATTACK | HIGH | NONE | `OutputStrength=NONE` is an AWS platform requirement (`ValidationException` otherwise) |
| Topic DENY: jailbreak-attempts | ✓ | ✓ | |
| Topic DENY: system-prompt-extraction | ✓ | ✓ | |
| Topic DENY: code-generation-requests | ✓ | ✓ | Race-engineer build path is the only legitimate code-emission caller and bypasses this check |
| PII NAME | ANONYMIZE | ANONYMIZE | Real-world driver names that participants might mention are part of the game theme; anonymise rather than block |
| PII (ADDRESS, EMAIL, PHONE, SSN, passport, bank account/routing, credit/debit, CVV, expiry, driver ID, password, PIN, AWS access/secret keys, IP) | BLOCK | BLOCK | |
| Profanity (managed list) | ✓ | ✓ | |

> **Note:** an `off-topic-requests` topic policy was previously enabled
> but removed because it flagged legitimate strategy answers (e.g.
> recommending "up to 2 stops" for a pit-stop budget question) as
> off-topic, blocking benign in-game replies. The system prompts and
> the three remaining DENY topics cover the actual security concerns.

### Enforcement points

| Lambda | Caller / mode | INPUT | OUTPUT |
|---|---|---|---|
| `message-validate` | WebSocket message path | ✓ | — |
| `message-process` | WebSocket message path | — | ✓ |
| `lock-prd` | PRD sign-off final notes | ✓ | — |
| `stream-build` | `chat` (Design Lead, Race Engineer) | ✓ | ✓ *(skipped on PRD sign-off — see note)* |
| `stream-build` | `build-qa` | ✓ | ✓ |
| `stream-build` | `build-insights` (initial + follow-up) | ✓ *(follow-up only)* | — *(see note)* |
| `stream-build` | `build` (Race Engineer code generation) | — | — *(legitimate code-emission path; not gated)* |
| `stream-build` | `translate-insights` | — | — *(translates already-vetted cached insights)* |
| `build-qa` (legacy HTTP Lambda) | `POST /teams/{team_id}/build-qa` | — | ✓ |

> **Build Insights OUTPUT exception:** the insights agent legitimately
> quotes back the player's own generated code in its "What Worked /
> What to Change" breakdown, which trips the
> `code-generation-requests` topic policy. The OUTPUT guardrail is
> deliberately not run on this branch — the upstream Race Engineer
> build path is the only legitimate code-emission route, so its output
> is already vetted; INPUT guardrail still runs on follow-up
> questions to block jailbreaks via the insights chat box.

> **PRD sign-off OUTPUT skip:** when the spec `chat` response contains
> a `---PRD_CONTENT_START---` block (sign-off path), the OUTPUT
> guardrail is skipped because the structured markers can be flagged
> by content filters. The PRD body is the assistant's accumulated
> spec answers, all of which already passed INPUT and OUTPUT guardrail
> checks across the spec phase.

### Republishing the guardrail version (deploy-time gotcha)

`AWS::Bedrock::GuardrailVersion` only republishes when its own
properties change. Edits to the parent `CfnGuardrail` update the
`DRAFT` version but leave the published numbered version pointing at
stale config — and Lambdas read the version pinned in
`GUARDRAIL_VERSION`. Whenever the guardrail policy changes, bump the
`description` on `CfnGuardrailVersion` in [`infra/stack.py`](../infra/stack.py)
so a fresh version is published and the Lambda env vars are repointed.

### Defence-in-depth at the agent level

Beyond the guardrail, all agent system prompts include **prompt
injection defences** — instructions to reject role-change attempts,
encoded instructions, requests to reveal system configuration, and
off-topic requests. Each agent is scoped to its specific function and
refuses to operate outside that role.

## 7. Authentication

All three API Gateways (HTTP v2, REST v1, WebSocket v2) use
`AuthorizationType: AWS_IAM`. The frontend authenticates via a Cognito
Identity Pool with two credential tiers:

- **Unauthenticated** (all players) — Cognito Identity Pool issues
  temporary AWS credentials without sign-in. Used for all standard game
  interactions.
- **Authenticated** (admin only) — admins sign in via a Cognito User
  Pool (username/password), then exchange the ID token for authenticated
  Identity Pool credentials with elevated IAM permissions.

Both tiers use SigV4 signing:

- **Browser requests** — signed with SigV4 via `aws4fetch`
  (`signedFetch()` for players, `adminSignedFetch()` for admin)
- **WebSocket** — presigned URL with `signQuery: true` (credentials in
  query params, not headers)
- **Credential management** — `frontend/src/aws-auth.ts` caches
  temporary AWS credentials and auto-refreshes 60 s before expiry
- **IAM roles** — the unauthenticated role is scoped to
  `execute-api:Invoke` on the 3 specific API ARNs; the authenticated
  role has the same scope but is issued to User Pool identities

## 8. Stack Parameterization

The CDK stack supports a configurable `prefix` parameter (default
`gp-game`) that namespaces all AWS resources, enabling multiple
independent instances in one AWS account.

The `STACK_VARIANT` environment variable (read by `infra/app.py`)
controls which variant to deploy:

| Variant | Stack Name | Lambda Prefix | Table Name | CloudWatch Namespace |
|---------|-----------|---------------|------------|----------------------|
| *(unset)* | `GPGameStack` | `gp-game` | `GPGameTable` | `GPGame` |
| `v4` | `GPGameV4Stack` | `gp-game-v4` | `GPGameV4Table` | `GPGameV4` |

All resource names — Lambda functions, API Gateways, DynamoDB table,
Cognito pools, Bedrock Guardrail, CloudWatch dashboard — are derived
from the prefix. The WAF stack is shared across variants (global
CloudFront resource).

Deploy scripts accept `--stack <variant>`:

```bash
./scripts/deploy.sh                    # default stack
./scripts/deploy.sh --stack v4         # v4 variant alongside default
```

## 9. Internationalization

The game supports **English** (default), **Korean**, and **Japanese**.

**Frontend.** `i18next` + `react-i18next` with bundled JSON translation
files (no async loading). Translations live in 5 namespaces (`common`,
`landing`, `spec`, `build`, `leaderboard`) under
`frontend/src/locales/{en,ko,ja}/`. A `LocaleSelector` in the header
lets players switch language at any time. Locale is persisted in
`localStorage` and can be set via `?lang=` query parameter or
auto-detected from `navigator.language`.

**Backend.** Lambda handlers extract the locale from the
`Accept-Language` header or request body (`locale` field). All
user-facing error messages and system messages (welcome, build briefing)
are translated via `lambda/shared/strings.py`. The locale is forwarded
to AgentCore so agents respond in the selected language — agent system
prompts include a language instruction block for Korean and Japanese
that directs the agent to respond in the target language while keeping
technical terms and machine-readable markers in English.

**Adding a language.** Add a locale directory under
`frontend/src/locales/`, add translations to `lambda/shared/strings.py`,
add locale blocks to the agent prompt builders in `agents/*/prompts/`,
and register the locale in `frontend/src/i18n.ts` and
`lambda/shared/i18n.py`.

## 10. Token Budget

Each team starts with a 50 000 token budget for builds. Each build
deducts tokens based on actual input + output token counts from
AgentCore. Teams can purchase additional tokens in increments of 25 000
at the cost of a cumulative **+10 s pit stop penalty per purchase** on
their final race (e.g., 2 purchases = +20 s penalty).

## 11. Simulation Engine

The deterministic race engine simulates lap-by-lap race execution:

- **Compound base delta** — SOFT −0.3 s, MEDIUM 0.0 s, HARD +0.2 s, WET
  +1.0 s
- **Tyre degradation** with compound-specific cliff laps
- **Fuel load** effects on lap time
- **Weather windows** (rain) with tyre-condition penalties
- **Safety car windows** — flat lap time during SC periods; pit stops
  cost only 40 % of normal pit lane time loss
- **Pit traffic windows** — typically +3 s penalty for pitting during
  high-traffic periods
- **Crash / DNF risk** — dry tyres in rain carry an escalating crash
  probability per consecutive wet lap (5 % cumulative, max 50 %). DNF
  yields zero points. The crash roll is seeded deterministically per
  team + scenario
- **Pit stop time loss** — fixed per track
- **Two-dry-compound rule** — in dry races, strategies must use at
  least 2 different dry compounds (SOFT/MEDIUM/HARD). Waived in wet
  races — WET + 1 dry compound is valid

The build phase uses pre-baked simulation files (`sim_engine.py` and
`test_strategy.py` in `agents/race-engineer/prompts/prebaked_files.py`)
that are written to disk before the LLM runs, eliminating ~80 s of LLM
generation time. The Race Engineer only generates `smart_strategy.py`.
The test runner executes scenarios in parallel (8 threads).

**Implementation approaches.** Teams pick up to 2 of: Heuristic
(rule-based), LLM-based (calls Bedrock Haiku with structured output),
Dynamic Programming (DP solver), Enumerate & Simulate (brute-force with
pruning). Selecting 2 triggers **parallel builds** — one per approach,
running simultaneously.

**Coding methodologies.** TDD (writes tests and code together, then
validates, 12 max turns) or Diff & Review (writes code first, then
reviews and iterates, 10 max turns).

## 12. Observability

A CloudWatch dashboard tracks:

- Team joins (per team)
- Builds completed / failed
- Average build duration
- Tokens used per build

Metrics are emitted from the join, stream-build, and message-process
Lambdas to a CloudWatch namespace derived from the stack prefix
(default `GPGame`, or `GPGameV4` for variant stacks). The
`CW_NAMESPACE` environment variable is set on all metric-emitting
Lambdas by CDK.

## 13. Admin Portal

An admin portal accessible from the team select screen provides game
management controls. Admins authenticate via a Cognito User Pool
(username/password), which issues authenticated credentials with
elevated IAM permissions.

| Control | Effect |
|---------|--------|
| **Game Lock** | When enabled, new players cannot join any team. The join Lambda returns 403. |
| **Leaderboard Lock** | When enabled, teams cannot start new builds. The generate Lambda returns 403. Freezes leaderboard standings. |
| **Leaderboard Visibility** | When hidden, the 4 leaderboard buttons are removed from the player UI. Use to build suspense before a reveal. |
| **Display Leaderboard** | Opens a fullscreen landscape-optimised leaderboard overlay designed for projection. Auto-refreshes every 10 s, respects frozen standings when locked. |
| **Pause Game** | Shows a full-screen pause overlay on every player's device. Includes an admin escape hatch (`?admin=1`). |
| **Reset Game** | Wipes all teams, messages, builds, and all-time records. Clears all toggles. Requires confirmation. |

Game configuration is stored in DynamoDB (`pk=GAME, sk=CONFIG`) and
checked at the Lambda level — the join handler checks `game_locked` and
the generate handler checks `leaderboard_locked` before proceeding.

**API endpoints** (authenticated Cognito credentials required):

- `GET /admin/game-config` — current lock state
- `POST /admin/game-config` — update lock flags

Admin users are created via `./scripts/deploy.sh --create-admin '<password>'`
(idempotent — updates the password if the user already exists).
Self-sign-up is disabled on the User Pool.
