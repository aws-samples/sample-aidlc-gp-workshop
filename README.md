# AI Innovation Grand Prix: AWS Sample Workshop

A multiplayer, gamified workshop that teaches **AI-DLC (AI Development Life
Cycle) practices**: spec-driven development, mob programming, and
Test-Driven Development, through a racing theme. Up to 50 teams
(1–5 people each) collaborate with AI agents to design and build a
product that generates race strategies to compete in a simulated
24-race Grand Prix championship.

Built on Amazon Bedrock AgentCore, it is intended as a hands-on workshop
that AWS customers and partners can clone, deploy into their own AWS
account, and run with their teams in ~2 hours.

## What Participants Learn

- **Spec-driven development**: guided PRD authoring with an AI Design Lead
  that validates choices and pushes back on ambiguity
- **Mob programming**: real-time floor control across team members, with
  live-syncing spec widgets so one person drives while the others observe
  and discuss
- **Test-Driven Development**: teams pick TDD or Diff & Review as their
  coding methodology; the Race Engineer agent follows Red/Green/Refactor
  when TDD is selected
- **AI agent observability**: a build timeline shows every file write,
  test run, tool call, and token cost; champions debrief on what worked

## How the Game Works

1. **Join a team**: up to 50 pre-created teams with AI-themed names
   (Hallucination Racing, Prompt Injection Racing, RAG Motorsport…)
2. **Write the spec**: 6 guided decisions define your strategy (risk
   profile, pit stop budget, weather handling, priorities, implementation
   approach, coding methodology). An AI Design Lead validates custom inputs
3. **Ship it**: lock the PRD and the Race Engineer agent autonomously
   writes `smart_strategy.py`, tests it against 24 championship scenarios,
   and publishes results
4. **Compete**: a live leaderboard ranks teams by championship points
   across all completed races

## Prerequisites

- AWS account with **Bedrock model access** for Claude Sonnet 4.6 and
  Claude Haiku 4.5 in `us-west-2`, and **Bedrock AgentCore** enabled
- Python 3.12+, Node.js 20+, `uv`, AWS CLI, AWS CDK CLI (`npm i -g aws-cdk`),
  Docker (AgentCore builds containers)
- **AgentCore CLI** (>= 0.13.0): `npm install -g @aws/agentcore`. This
  replaces the deprecated `bedrock-agentcore-starter-toolkit` Python package;
  if that toolkit is installed it must be uninstalled first
  (`pip uninstall bedrock-agentcore-starter-toolkit`); both ship the
  `agentcore` binary and conflict on PATH.
- Budget: expect a few dollars per multi-hour workshop session, driven
  mostly by Bedrock token cost per team build

## Quick Start

```bash
# 1. Bootstrap CDK in both regions (first deploy only).
#    Main stack lives in us-west-2, WAF stack in us-east-1.
cdk bootstrap --profile my-profile aws://ACCOUNT_ID/us-west-2
cdk bootstrap --profile my-profile aws://ACCOUNT_ID/us-east-1

# 2. One-shot deploy: agents + CDK infra + Lambdas + frontend, seed teams,
#    create the admin user (used to control the game during a session)
./scripts/deploy_all.sh --profile my-profile --seed --num-teams 10 --create-admin 'YourSecurePassword!'
```

`--seed` seeds 10 teams by default. Pass `--num-teams N` (1-50) to seed a
different number, sized to your expected attendance.

`deploy_all.sh` will also run `cdk bootstrap` itself on first deploy if
you skipped step 1, but bootstrapping up-front makes the failure modes
easier to reason about.

If you have `AWS_PROFILE` exported (or are using the default credential
chain), you can omit `--profile` from every command.

The final output prints the **frontend URL** (a CloudFront distribution).
That's the workshop URL to share with participants.

## Running a Workshop Session

1. Share the frontend URL with participants (mobile-friendly, 390×844
   viewport target)
2. Participants pick a team and nickname (no sign-in required)
3. Facilitator signs in at `/admin` with the Cognito admin user to control
   game state (lock joins, pause builds, reveal leaderboard, reset)
4. Follow [`docs/facilitator_guide.md`](docs/facilitator_guide.md) for the
   session flow, decision talking points, and debrief prompts
5. Between sessions: `./scripts/reset_game.sh` wipes all teams, messages,
   builds, and leaderboard records

Before a real session, confirm the deployed instance can handle the number of
teams building at once with `./scripts/load_test.sh <N>`. It spreads `N`
parallel builds over a 1-minute window across the seeded teams (max 2 per team,
mirroring real usage) and reports a PASS/FAIL verdict with success rate and
build-latency stats (p50/p95/max). It only touches normal build state; run
`./scripts/reset_game.sh` afterwards to restore a clean slate.

## Updating After a Deploy

```bash
# Redeploy everything (infra + lambdas + frontend)
./scripts/deploy.sh

# Agents only (rebuilds all 3 AgentCore runtimes, syncs ARNs to Lambdas + IAM)
./scripts/deploy_agent.sh --profile my-profile
```

Both scripts accept `--profile <name>` to target a specific AWS profile.

## Uninstalling

```bash
# Destroy AgentCore runtimes + CDK stacks + S3 frontend bucket
./scripts/teardown.sh
```

This is the reverse of `deploy_all.sh`. It empties the S3 frontend bucket,
destroys the CDK stacks (main in `us-west-2`, WAF in `us-east-1`), and
destroys the three AgentCore runtimes + their ECR repositories. All
teams, messages, builds, and leaderboard records are permanently lost.
Pass `--force` to skip the confirmation prompt.

## Repository Structure

```
agents/       3 Amazon Bedrock AgentCore runtimes (design lead, race
              engineer, build insights) plus shared helpers
simulation/   Pure-Python deterministic race engine (24 scenarios, no deps)
lambda/       Python + Node.js Lambda handlers for WebSocket + HTTP APIs
infra/        AWS CDK (Python): DynamoDB, API Gateway, Lambda, CloudFront,
              S3, WAF, Cognito
frontend/     React 19 + TypeScript + Vite: team select, spec wizard,
              build view, admin portal, i18n (en/ko/ja)
scripts/      Deploy, seed, and reset scripts
tests/        Unit, integration, browser, WebSocket, and perf tests
docs/         Facilitator guide and architecture documentation
```

## Architecture

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full technical
design: data flows, agent topology, DynamoDB schema, SSE streaming,
guardrails, i18n, observability, and simulation internals.

## Facilitator Guide

See [`docs/facilitator_guide.md`](docs/facilitator_guide.md) for a
step-by-step guide to running a workshop session.

## License

This library is licensed under the MIT-0 License. See the [LICENSE](LICENSE) file.
