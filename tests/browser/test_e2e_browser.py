"""
E2E Browser Test — AI-driven UI test using AgentCore Browser + Strands Agent.

Uses a Claude agent with the AgentCore Browser tool to navigate the full
GP Game flow end-to-end:

  Landing → Team Select → Nickname → Spec Gathering → Answer 5 topics
  → Sign Off PRD → Build starts → Verify build view

Prerequisites:
  - pip install -r tests/browser/requirements.txt
  - AWS credentials with AgentCore Browser permissions
  - The GP game stack deployed (frontend + backend)
  - GP_FRONTEND_URL and GP_API_URL env vars set to your deployment (or pass
    --url / --api-url). These are emitted by scripts/deploy.sh as
    FrontendUrl and HttpUrl stack outputs.

Usage:
  GP_FRONTEND_URL=https://... GP_API_URL=https://... python tests/browser/test_e2e_browser.py
  python tests/browser/test_e2e_browser.py --team zero-shot --nickname BrowserBot
  python tests/browser/test_e2e_browser.py --url https://your-cloudfront-url.net --api-url https://...
"""

import argparse
import os
import sys
import time
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

FRONTEND_URL = os.environ.get("GP_FRONTEND_URL", "")
API_URL = os.environ.get("GP_API_URL", "")
REGION = os.environ.get("AWS_REGION", "us-west-2")
DEFAULT_TEAM = "zero-shot"
DEFAULT_NICKNAME = "BrowserBot"


def reset_team(team_id: str) -> None:
    """Reset a team via the HTTP API before testing."""
    print(f"Resetting team '{team_id}'...")
    resp = requests.post(f"{API_URL}/teams/{team_id}/reset", timeout=10)
    resp.raise_for_status()
    data = resp.json()
    assert data.get("status") == "reset", f"Unexpected reset response: {data}"
    print(f"  Team '{team_id}' reset successfully.")
    # Give DDB a moment to propagate
    time.sleep(1)


def wait_for_build_start(team_id: str, timeout: int = 30) -> bool:
    """Poll until a running generation appears."""
    print(f"Waiting for build to start (up to {timeout}s)...")
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = requests.get(f"{API_URL}/teams/{team_id}/messages", timeout=10)
        if resp.ok:
            data = resp.json()
            if data.get("prd_locked"):
                gens = data.get("generations", [])
                if any(g.get("status") == "running" for g in gens):
                    print("  Build is running.")
                    return True
                if any(g.get("status") == "complete" for g in gens):
                    print("  Build already completed.")
                    return True
        time.sleep(2)
    return False


def build_prompt(team_id: str, team_name: str, nickname: str) -> str:
    """Build the step-by-step prompt for the browser agent."""
    return f"""\
You are a QA tester for the GP AI Innovation Grand Prix web app.
Navigate the full game flow. Report each step as PASS/FAIL.

Rules:
- Wait for elements to load. After buttons, wait 2s.
- If a step fails, continue with remaining steps.
- CRITICAL: The AI agent takes 10-20 seconds to respond to each message. You MUST wait.

URL: {FRONTEND_URL}

STEP 1: Go to {FRONTEND_URL}. Verify "GP" in title + "Start" button. Click Start.

STEP 2: Verify team grid. Click "{team_name}".

STEP 3: Modal appears. Type "{nickname}" in input. Click "Enter Pit Lane".

STEP 4: Wait for "Welcome to the AI Innovation Grand Prix" message. Click "Start Specification Gathering".

STEP 5: Verify PRD tabs appear (Overview, Objectives, Constraints, Features, Release). Click Overview — verify "AI Race Strategist" content. Click Constraints — verify "JSON schema". Click Features tab to return to chat.

STEP 6: Answer 5 topics from the Spec Lead agent. Use this exact pattern for EVERY message you send:

  SEND PATTERN:
  1. Look for "Raise Hand" or "Raise Hand to Speak" button — click it
  2. Wait for "You have the floor" text to appear
  3. Find the chat textarea — if it is disabled, wait 2 seconds and try again
  4. Click the textarea, type your message, press Enter
  5. CRITICAL: Wait 20 seconds, then take a screenshot. Look for a NEW assistant message.
     If none appeared, wait 10 more seconds and screenshot again. Repeat up to 3 times.
  6. Only proceed after confirming a new agent message appeared.

  NEVER navigate away from the page. NEVER refresh. Stay on the Features tab.

The agent asks about 5 topics in order. For each topic, you send an answer, then a confirmation.

Topic 1 (Risk/philosophy — conservative vs aggressive):
  Answer: "Conservative. Consistent finishes, protect points, minimise DNFs."
  Confirmation: "Looks good"

Topic 2 (Pit stops — one-stop vs multi-stop):
  Answer: "One stop by default. Two stops only if the race is over 60 laps."
  Confirmation: "Good"

Topic 3 (Tyres — compounds and cliff):
  Answer: "Start on MEDIUM, switch to HARD. Pit 3 laps before the tyre cliff."
  Confirmation: "Yes"

Topic 4 (Fuel — full tank vs light start):
  Answer: "Full tank always. No refuelling stops."
  Confirmation: "Confirmed"

Topic 5 (Weather — rain response):
  Answer: "Switch to wets immediately when rain starts. Zero tolerance for crash risk."
  Confirmation: "Perfect"

If the agent offers A/B/C/D choices instead of open questions, pick the most conservative option. If the agent asks to clarify, repeat your answer.

STEP 7: After all 5 topics, the agent presents a full summary. Send "Build it!" using the SEND PATTERN.

STEP 8: Wait 30s. The app should switch to Build view. Verify build progress or status visible.

FINAL: Report each step (1-8) as PASS/FAIL with brief reason.
"""


def run_browser_test(team_id: str, nickname: str) -> str:
    """Run the E2E browser test using Strands Agent + AgentCore Browser."""
    from strands import Agent
    from strands_tools.browser import AgentCoreBrowser

    # Resolve team name from team_id
    team_names = {
        "hallucination": "Hallucination Racing",
        "context-window": "Context Window GP",
        "token-limit": "Token Limit Motorsport",
        "guardrails": "Guardrails Racing",
        "fine-tuned": "Fine-Tuned Motors",
        "zero-shot": "Zero Shot Racing",
        "chain-of-thought": "Chain of Thought GP",
        "temperature": "High Temperature Racing",
        "prompt-injection": "Prompt Injection Racing",
        "rag": "RAG Motorsport",
    }
    team_name = team_names.get(team_id, team_id)

    # Reset team before test
    reset_team(team_id)

    # Initialize browser tool
    print(f"\nInitializing AgentCore Browser (region={REGION})...")
    browser_tool = AgentCoreBrowser(region=REGION)

    # Monkey-patch BrowserClient.start to print live view URL when session begins
    from bedrock_agentcore.tools.browser_client import BrowserClient
    _original_start = BrowserClient.start

    def _start_with_live_view(self, *args, **kwargs):
        session_id = _original_start(self, *args, **kwargs)
        try:
            url = self.generate_live_view_url()
            print("\n" + "=" * 60)
            print("LIVE VIEW URL (open in your browser to watch the test):")
            print(url)
            print("=" * 60 + "\n", flush=True)
        except Exception as e:
            print(f"Could not generate live view URL: {e}")
        return session_id

    BrowserClient.start = _start_with_live_view

    # Create agent with browser
    agent = Agent(
        tools=[browser_tool.browser],
        system_prompt=(
            "You are a meticulous QA automation agent. "
            "Follow instructions precisely, step by step. "
            "Wait for elements to load. Report results clearly. "
            "When interacting with web forms, click on the input field first, "
            "then type. Always verify the page state before proceeding."
        ),
    )

    # Build and run the prompt
    prompt = build_prompt(team_id, team_name, nickname)
    print(f"\nStarting browser test for team '{team_name}' as '{nickname}'...")
    print(f"Frontend: {FRONTEND_URL}")
    print("-" * 60)

    response = agent(prompt)

    # Extract text from response — handle various content shapes
    result_text = ""
    try:
        content = response.message.get("content", [])
        for block in content:
            if isinstance(block, dict) and block.get("text"):
                result_text += block["text"]
            elif isinstance(block, str):
                result_text += block
    except Exception as e:
        result_text = f"(Could not parse agent response: {e})"

    print("\n" + "=" * 60)
    print("BROWSER TEST RESULTS")
    print("=" * 60)
    print(result_text or "(Agent produced no text output — check tool call logs above)")

    # Also verify build started via API
    print("\n" + "-" * 60)
    print("API Verification:")
    build_ok = wait_for_build_start(team_id, timeout=60)
    if build_ok:
        print("  API PASS: Build detected via polling API.")
    else:
        print("  API FAIL: No build detected within timeout.")

    return result_text


def main():
    parser = argparse.ArgumentParser(description="E2E Browser Test for GP Game")
    parser.add_argument("--team", default=DEFAULT_TEAM, help=f"Team ID to test (default: {DEFAULT_TEAM})")
    parser.add_argument("--nickname", default=DEFAULT_NICKNAME, help=f"Nickname to use (default: {DEFAULT_NICKNAME})")
    parser.add_argument("--url", default=None, help="Frontend URL override")
    parser.add_argument("--api-url", default=None, help="API URL override")
    parser.add_argument("--region", default=None, help="AWS region override")
    args = parser.parse_args()

    global FRONTEND_URL, API_URL, REGION
    if args.url:
        FRONTEND_URL = args.url
    if args.api_url:
        API_URL = args.api_url
    if args.region:
        REGION = args.region

    if not FRONTEND_URL or not API_URL:
        parser.error(
            "GP_FRONTEND_URL and GP_API_URL must be set (via env var or "
            "--url / --api-url). These are printed by scripts/deploy.sh."
        )

    run_browser_test(args.team, args.nickname)


if __name__ == "__main__":
    main()
