# Agents

3 independent AgentCore runtimes, each with its own container, deployment, and scaling.

| Agent | Directory | Framework | Needs Node.js |
|-------|-----------|-----------|---------------|
| Design Lead | `design-lead/` | Strands Agent + Haiku classifier | No |
| Race Engineer | `race-engineer/` | Claude Agent SDK (CLI subprocess) | Yes (Node 20) |
| Build Insights | `build-insights/` | Strands Agent + direct invoke_model | No |

## Shared code

`agent_shared/` contains cross-agent utilities (config, Strands helpers, topic questions). It's NOT a runtime; it's copied into each agent's Docker context at build time via `COPY agent_shared/ /app/agent_shared/`.

## Project layout

All three runtimes live in a single `@aws/agentcore` project at
`agents/.agentcore-project/gpworkshop/`. The committed source of truth is
`agentcore/agentcore.json` (runtime definitions) plus `agentcore/aws-targets.json`
(deploy targets; account is rewritten at deploy time from the active
`--profile`). The CLI's `.cli/deployed-state.json` tracks which target each
runtime was last deployed to and is also committed.

## Adding a new agent

1. Create `agents/<name>/` with `main.py`, `Dockerfile`, `requirements.txt`
2. Add `prompts/` subdirectory if the agent uses system prompts
3. Import shared utilities: `from agent_shared.config import BEDROCK_MODEL_ID`
4. Add the runtime to `agents/.agentcore-project/gpworkshop/agentcore/agentcore.json`
   (or run `agentcore add agent --type byo --name <name_with_underscores>
   --code-location ../../../<dir-name> --entrypoint main.py --build Container`
   from inside the project dir)
5. Add the agent to `scripts/deploy_agent.sh` (ALL_AGENTS list)
6. Add `<NAME>_RUNTIME_ARN` env var to `infra/stack.py` common_env and IAM policies
7. Add routing in `lambda/shared/agentcore.py` `_RUNTIME_ARNS` dict
8. Add routing in `lambda/stream_build/index.mjs` `RUNTIME_ARNS` object

## Deploying

```bash
# Deploys all 3 runtimes (the new CLI has no per-agent selectivity)
./scripts/deploy_agent.sh --profile my-profile

# Full stack (agents + CDK + lambdas + frontend)
./scripts/deploy_all.sh --profile my-profile
```

`deploy_agent.sh` wraps `agentcore deploy` + `agentcore status --json` and
keeps the resulting runtime ARNs in sync across Lambda env vars and IAM
policies. Always use it instead of raw `agentcore deploy`.

## Docker build context

Each Dockerfile uses `agents/` as the build context (not the individual agent dir), so it can COPY `agent_shared/`:

```dockerfile
COPY agent_shared/ /app/agent_shared/
COPY <agent-dir>/ /app/
```
