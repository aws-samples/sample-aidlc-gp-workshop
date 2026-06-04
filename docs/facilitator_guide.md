# AI Innovation Grand Prix — Facilitator Guide

## What Is This Game?

The AI Innovation Grand Prix is a team-based activity where participants act as **Team Principals** of Grand Prix racing teams. Each team works with an AI assistant to design a race strategy, then watches their AI-built strategy compete across a full 24-race championship season.

The game teaches how AI collaboration works in practice — participants make high-level decisions, the AI handles the technical implementation, and the results play out in a simulated Grand Prix championship.

**Duration**: 45–90 minutes depending on group size and discussion depth.

**Team size**: 1–5 people per team. Up to 50 teams can play simultaneously. The deploy seeds 10 teams by default; pass `--num-teams N` (1-50) to `deploy_all.sh` (or `deploy.sh`) to size it to your expected attendance.

---

## Game Flow at a Glance

```
1. Join a Team (2 min)
2. Design Your Strategy — 6 decisions with AI guidance (15–30 min)
3. Review Your Specification (2–5 min)
4. AI Builds Your Code (3–5 min, automated)
5. Watch Your Championship Results (5–10 min)
```

---

## Step-by-Step

### 1. Join a Team

- Players open the game URL in their browser — no login or account needed.
- The home screen shows the seeded teams (10 by default, up to 50) with AI-themed names (e.g., Attention Head Racing, Latent Space Motors, Embeddings Engineering).
- Each player picks a team and enters a nickname to join.
- Multiple players can join the same team to collaborate.

**Facilitator tip**: Assign a team name to each table prior to the event so that people can join the team associated with their table.

### 2. Design Your Strategy (The Spec Phase)

This is the core of the game. The AI "Design Lead" walks the team through **6 decision topics**, one at a time. For each topic, the AI explains the options and trade-offs, then asks the team to choose.

Players type their answers in the chat. If multiple people are on a team, a **floor control** system ensures one person speaks at a time — players click **Raise Hand** in the app to request the floor. To make this more tangible, you can use a physical item (e.g., a small flag, a toy steering wheel) that gets passed to whoever has the floor. Note that even with a physical item, players still need to request the floor via the app to be able to type. Solo players skip this — they always have the floor.

The 6 decisions are:

---

#### Decision 1: Risk Profile

**What it means**: How much risk should your AI strategist take? On a scale of 1 (play it safe) to 10 (send it), where does your product sit?

| Option | What Happens |
|--------|-------------|
| 1–2: Play it safe | Protect position at all costs — consistent finishes, no DNFs |
| 3–4: Cautious | Take only low-risk opportunities |
| 5–6: Balanced | Calculated risks when the math works |
| 7–8: Aggressive | Push for gains, accept some downside |
| 9–10: Send it | Maximum attack, accept DNF risk |

**Trade-off**: Conservative strategies deliver reliable points every race. Aggressive strategies can win races but also crash out entirely. A DNF scores zero points. Over 24 races, consistency often beats occasional brilliance.

---

#### Decision 2: Pit Stop Budget

**What it means**: Each pit stop costs about 22 seconds. What's the maximum number of stops your strategist should plan for?

| Option | What Happens |
|--------|-------------|
| 1 stop maximum | Protects track position — fewer stops but tyres wear out and the car gets slower late in the race |
| Up to 2 stops | Balances pace and position — fresher tyres but 22 seconds lost per extra stop |
| No limit — AI decides | The AI chooses based on conditions — smarter but harder to build correctly |
| As few as possible | Only pit when forced (e.g., rain) — gambles on tyre life |

**Trade-off**: Fewer stops save time in the pit lane but mean longer stints on worn tyres. More stops give fresher tyres but cost track position. Letting the AI decide adds complexity to the build.

---

#### Decision 3: Weather Gamble

**What it means**: Rain is the great equaliser. When clouds roll in, does your strategist react immediately or gamble for position? On a scale of 1 (pit immediately) to 5 (gamble — stay out).

| Option | What Happens |
|--------|-------------|
| 1: Pit immediately | Switches to wet tyres as soon as rain starts — safest option |
| 2: React quickly | Pits within one lap of rain starting |
| 3: Wait and see | Assesses for 1–2 laps before deciding |
| 4: Hold position | Stays out unless it's heavy rain |
| 5: Gamble — stay out | Hopes the rain stops — high risk, high reward |

**Trade-off**: Staying on dry tyres in rain risks a **crash and DNF** (Did Not Finish — zero points). Pitting too early wastes time if the rain is brief. Several races in the championship feature rain, so this decision has a big impact on the season.

**Facilitator tip**: This is the highest-impact decision. Teams that gamble too hard on weather (4–5) often DNF in rain races. A score of 2–3 is a good balance for first-time groups.

---

#### Decision 4: Strategic Priorities

**What it means**: When the AI has to make a trade-off during the race, what matters most? Teams rank these three priorities from most to least important.

| Priority | What It Means |
|----------|--------------|
| Tyre life | Protect the rubber, extend stints, go long between stops |
| Adaptability | React fast to changing conditions (rain, safety car, incidents) |
| Aggression windows | Push hard when there's a gap to exploit |

**Trade-off**: The ranking tells the AI what to optimise for when it can't have everything. For example, if tyre life is #1, the AI pits early to keep tyres fresh even if it loses a place temporarily. If aggression windows is #1, the AI pushes hard when there's a gap — even at the cost of tyre wear.

**Facilitator tip**: Encourage teams to actually debate the order rather than just picking defaults. This is where team dynamics and strategy disagreements surface — which is the point.

---

#### Decision 5: Implementation Approach

**What it means**: How should the AI Race Engineer build the strategy code? This is the most technical decision — it determines how the code works under the hood.

| Option | What Happens |
|--------|-------------|
| Heuristic | Simple if/then rules driven by the spec decisions (e.g., "if lap > 20, pit"). Easy to get right. |
| LLM-based | Sends each race scenario to an AI model and gets strategy back. Creative but unpredictable. |
| Dynamic Programming | Uses a shortest-path algorithm to find the mathematically optimal pit/tyre plan. Powerful but complex. |
| Enumerate & Simulate | Tries every valid combination, simulates each, keeps the fastest. Thorough but slow to build. |

Teams can pick **more than one approach** — this triggers parallel builds, one per approach. The best result counts.

**Trade-off**: Simpler approaches (Heuristic) are more likely to produce working code on the first try. Complex approaches (DP, Enumerate) might produce faster strategies but risk bugs or build failures. **A failed build means no race results.** Multi-select hedges your bets but costs more tokens.

**Facilitator tip**: **Enumerate & Simulate** tends to produce the best race times — it brute-forces every option and picks the fastest, so it's hard to beat on raw performance. **Dynamic Programming** is a close second. **Heuristic** is the most reliable — it almost always builds successfully and produces solid (if not optimal) results. **LLM-based** is the weakest performer: it's unpredictable, consumes significantly more tokens (each of the 24 races requires a separate AI call), and can easily exhaust the token budget. For first-time groups, Heuristic is the safest choice. Adventurous teams can try combining Heuristic + one advanced approach (like Enumerate & Simulate) for a safety net.

---

#### Decision 6: Coding Methodology

**What it means**: How should the AI write and validate its code?

| Option | What Happens |
|--------|-------------|
| TDD (Tests First) | Writes tests that define what "correct" looks like, then writes code to pass those tests. Methodical. |
| Diff & Review | Writes the code first, then reviews and iterates on quality. Faster but less structured. |

**Trade-off**: TDD takes longer to build and uses more tokens (it writes tests first, then iterates until they pass). Diff & Review is faster and cheaper. However, TDD produces faster championship times in 3 out of 4 implementation approaches — in the best cases (DP and LLM), TDD shaves ~27 minutes off the total championship time across 24 races, which is significant for leaderboard positioning.

**Facilitator tip**: TDD is the quality play — slower build, better results. Diff & Review is the safe play — faster build, saves tokens. Teams with a tight token budget should lean toward Diff & Review. Teams chasing the leaderboard should consider TDD.

---

### 3. Review Your Specification

After all 6 decisions, the AI generates a **Specification document** — a summary of everything the team decided.

- The team reviews the spec in a dedicated review screen.
- They can request changes by chatting with the AI (e.g., "make us more aggressive on weather").
- When satisfied, they click **Lock & Build** to proceed.

**Facilitator tip**: Encourage teams to actually read the spec. This is where they can catch misunderstandings before code gets built.

### 4. AI Builds Your Code

Once the spec is locked, the AI "Race Engineer" writes the actual strategy code. This is fully automated — the team watches a live stream of the AI writing and testing code.

- The build takes 3–5 minutes.
- Teams can see the AI writing files, running tests, and fixing errors in real time.
- A **token budget** (starting at 50,000) represents compute resources. Each build costs tokens.
- If a build fails, the team can re-build (spending more tokens).
- If tokens run low, teams can **purchase more tokens** (25,000) but each purchase deducts **5 championship points** from the team's final total. The penalty is cumulative — two purchases costs 10 points.

**Facilitator tip**: The build stream is fun to watch but doesn't require interaction. Good time for team discussion and/or lightning talk.

### 5. Championship Results

After the build completes, the strategy is tested against all **24 Grand Prix races** in the championship calendar — from Bahrain to Abu Dhabi.

Results include:
- **Race-by-race breakdown**: Position, time, pit stops, and any incidents for each race
- **Championship standings**: Points scored using the championship scoring system (25 for 1st, 18 for 2nd, etc.)
- **Build Insights**: An AI analysis of the build — what worked, what didn't, and which spec decisions to change next iteration. Teams can ask follow-up questions about their results.
- **All-Time Records**: Best times across all teams that have ever played

When teams select multiple approaches (e.g., Heuristic + Enumerate & Simulate), each build appears as a separate tab labelled with its version and approach (e.g., "V1 Heuristic", "V2 Enum & Sim").

---

## Token Budget

| Item | Amount |
|------|--------|
| Starting budget | 50,000 tokens |
| Cost per build | Varies (typically 15,000–30,000) |
| Purchasable top-up | 25,000 tokens |
| Top-up penalty | −5 championship points per purchase (cumulative) |

Teams need to balance ambition with budget. A complex strategy might need multiple build attempts, burning through tokens. A simple strategy usually builds in one go.

---

## Championship Scoring

Standard championship points system, applied per race:

| Position | 1st | 2nd | 3rd | 4th | 5th | 6th | 7th | 8th | 9th | 10th |
|----------|-----|-----|-----|-----|-----|-----|-----|-----|-----|------|
| Points | 25 | 18 | 15 | 12 | 10 | 8 | 6 | 4 | 2 | 1 |

Teams that DNF (crash or fail to finish) score 0 for that race. The team with the most total points across all 24 races wins. Ties are broken using the **championship count-back rule**: the team with more highest-place finishes wins (most 1st places, then most 2nd places, etc.).

---

## Race Calendar Highlights

The 24-race season includes varied conditions:

- **Dry races**: Most races are dry — pure strategy execution
- **Rain races**: Several races feature rain starting mid-race (e.g., Britain, Brazil, Singapore) — tests weather response decisions
- **Street circuits**: Monaco, Singapore, Azerbaijan — shorter races with more safety car probability
- **High-degradation tracks**: Some tracks wear tyres faster, rewarding good tyre management

---

## Multiplayer & Floor Control

When multiple players are on the same team:

- Only one person can "have the floor" (type to the AI) at a time
- Players click **Raise Hand** to request the floor
- The current speaker sees a timer showing their remaining floor time
- **Decisions sync in real-time**: when the floor holder moves a slider, selects a card, or reorders priorities, all teammates see the widget update live on their screen (within ~1.5s)
- Other players see who has the floor and can follow along as decisions are made
- Solo players skip all of this — they always have the floor

**Facilitator tip**: Encourage teams to discuss decisions verbally before the speaker types the answer. The floor control prevents message chaos, not discussion. The real-time sync means the whole team can watch the decision being made on their own device — no need to crowd around one screen.

---

## Admin Portal

The Admin Portal lets facilitators control the game flow. Access it by clicking the **Admin** button on the team selection screen, then signing in with the admin credentials (created during deployment).

### Controls

| Control | What It Does |
|---------|-------------|
| **Projector View** | Opens a full-screen leaderboard optimised for projectors and large displays (see below) |
| **Game Lock** | When enabled, new players cannot join any team. Use this to lock the lobby after everyone has joined. |
| **Leaderboard Lock** | When enabled, teams cannot start new builds and the standings are frozen. Use this to freeze final results before announcing winners. |
| **Reset Game** | Wipes all teams, messages, builds, and all-time records. Requires confirmation. Use between events or groups. |

### Recommended Flow

1. Before the session: leave Game Lock and Leaderboard Lock **off**
2. Once all teams have joined: enable **Game Lock** to prevent stragglers from joining mid-game
3. When time is up or all teams have finished: enable **Leaderboard Lock** to freeze standings
4. Open **Projector View** to display the final leaderboard
5. After the event: **Reset Game** if reusing the same deployment for another group

---

## Projector Leaderboard

A dedicated full-screen view designed for projectors and large displays. Shows all teams ranked by championship points, with races completed and any token purchase penalties. Auto-refreshes every 10 seconds.

- Access it from the Admin Portal by clicking **Open Projector View**
- When the Leaderboard Lock is enabled, the projector view shows the frozen snapshot and displays "Final" in the title
- Works best on a separate screen or projector — the view is optimised for readability at a distance

**Facilitator tip**: Open the projector view on a second screen at the start of the session so teams can see the live leaderboard as they finish builds. Enable Leaderboard Lock before announcing winners to freeze the final state.

---

## Language Support

The game supports four languages: **English**, **Korean** (한), **Japanese** (日), and **Chinese** (中).

- A language selector appears in the top-right corner of the team selection screen and in the hamburger menu during gameplay
- The app auto-detects the browser's language on first load
- Language can also be forced via URL parameter: `?lang=en`, `?lang=ko`, `?lang=ja`, or `?lang=zh`
- The selected language is saved in the browser — it persists across page refreshes
- Build Insights are automatically translated into the selected language

**Facilitator tip**: For international audiences, share the URL with the appropriate `?lang=` parameter pre-set (e.g., `https://d1234.cloudfront.net?lang=ko`). All UI text, spec decisions, and build insights will display in the selected language.

---

## Resetting Between Events

If you're running multiple sessions on the same deployment, reset the game between groups:

- **From the Admin Portal**: Click **Reset Game** in the Danger Zone section (requires confirmation)
- **From the CLI**: `./scripts/reset_game.sh` — invokes the reset Lambda directly (pass `--profile <name>` to target a specific AWS profile)

Both methods wipe all teams, messages, builds, progress, and all-time records. After reset, re-seed teams with `./scripts/deploy.sh --seed` or `./scripts/deploy_all.sh --seed` (add `--num-teams N`, 1-50, to change the count from the default of 10).

For a completely fresh event URL (so previous attendees can't access the new event), deploy with `--new-cf-distribution` — this creates a new CloudFront distribution with a new URL.

---

## Tips for Facilitators

### Before the Session
- Open the game URL and verify it loads (team selection screen should appear)
- Sign into the Admin Portal and confirm Game Lock and Leaderboard Lock are off
- Open the Projector View on a second screen or projector
- Decide whether to pre-assign teams or let players choose
- Have the URL ready to share (projector, chat, QR code)
- For international audiences, test the `?lang=` parameter to confirm translations load

### During the Spec Phase
- Walk around and check that teams are progressing through decisions
- If a team is stuck, remind them there's no wrong answer — simpler is often better
- Highlight that weather response matters a lot (DNF risk)

### During the Build Phase
- This is a good moment for a brief group check-in or discussion
- If a build fails, reassure the team — they can rebuild
- Watch token budgets if teams are on their second or third build

### After Results
- Ask each team to share their strategy choices and how they performed
- Compare approaches: did the team that chose "Heuristic" beat the team that chose "Dynamic Programming"?
- Highlight any DNFs — what caused them? (Usually dry tyres in rain)
- Discuss: when is simple better than complex? How does this apply to real AI projects?

### Key Discussion Points
- **Simplicity vs. ambition**: Simpler strategies often outperform complex ones that fail to build correctly
- **Risk management**: The rain/DNF mechanic mirrors real AI deployments — edge cases matter
- **AI collaboration**: The spec phase shows how clear requirements lead to better AI output
- **Trade-offs**: Every decision has a cost — there's no free lunch in strategy or in AI

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Page won't load | Check internet connection; try refreshing |
| Stuck on a decision | Type "skip" or pick any option — you can modify during review |
| Build failed | Click rebuild; consider simplifying the strategy |
| No race results showing | Wait for the build to complete; check the build stream for errors |
| Player joined wrong team | Leave team (hamburger menu) and join the correct one |
| Floor control stuck | The floor auto-releases after the timer expires; wait it out |

---

## Appendix: Build Performance Benchmarks

The table below shows benchmark results from **39 builds** across all 8 approach × methodology combinations (5 runs each, 1 discarded due to data capture error). Use this to set expectations with participants and guide teams toward appropriate choices.

### Ranked by Race Performance (lower championship time = better)

| Rank | Approach | Methodology | Median Race Time | Avg Build Time | Consistency | Notes |
|------|----------|-------------|-----------------|----------------|-------------|-------|
| 1 | Enumerate & Simulate | Diff & Review | 34h 41m 52s | 3m 34s | Very high (±37s) | Best raw performance and most consistent |
| 2 | Enumerate & Simulate | TDD | 34h 42m 20s | 4m 33s | Very high (±46s) | Slightly slower build, same performance |
| 3 | Heuristic | TDD | 34h 43m 01s | 2m 50s | High (±63s) | Fast build + strong performance — best value |
| 4 | Dynamic Programming | Diff & Review | 34h 43m 29s | 3m 20s | Moderate (±703s) | Good performance but less predictable |
| 5 | Heuristic | Diff & Review | 34h 44m 26s | 2m 54s | High (±52s) | Most reliable — always builds, always works |
| 6 | Dynamic Programming | TDD | 34h 43m 33s | 3m 37s | Low (±13,551s) | One outlier run produced a 43h championship — risky |
| 7 | LLM-based | TDD | 34h 46m 04s | 3m 24s | Moderate (±800s) | Unpredictable; some runs excellent, some poor |
| 8 | LLM-based | Diff & Review | 35h 03m 23s | 2m 40s | Moderate (±670s) | Fastest build but worst race performance |

**Consistency** = standard deviation of total championship time across 5 runs. Lower = more predictable results.

### Key Takeaways for Facilitators

- **Best overall**: Enumerate & Simulate produces the fastest race times with the most consistency. Recommend this for competitive groups.
- **Safest choice**: Heuristic + Diff & Review has the fastest builds (~3 min) and always produces valid results. Best for first-time groups or tight schedules.
- **Best value**: Heuristic + TDD offers near-top-tier race performance with fast, reliable builds.
- **Avoid for beginners**: LLM-based approaches are the slowest in race time and unpredictable. Dynamic Programming + TDD had one catastrophic outlier.
- **Build time range**: All builds complete in 1.5–5 minutes. The difference between fastest and slowest approach is ~2 minutes — not a major factor.
- **Race time spread**: The gap between best (#1) and worst (#8) is ~20 minutes of championship time across 24 races — meaningful but not enormous. Strategy decisions (risk profile, weather response) have a bigger impact than implementation approach.
- **TDD vs Diff & Review**: TDD slightly improves race times for Heuristic and LLM-based but adds build time. For Enumerate & Simulate, results are nearly identical.
