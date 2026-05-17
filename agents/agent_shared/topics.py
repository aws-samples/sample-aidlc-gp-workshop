"""TOPIC_QUESTIONS — the 6 spec questions shared across design-lead and build-insights."""

TOPIC_QUESTIONS: list[dict] = [
    {
        "name": "Risk Profile",
        "ask": (
            "How much risk should your strategist take? A conservative call "
            "protects what you have — safe finishes, no DNFs. An aggressive call "
            "might gain 3 positions — or lose 5. On a scale of 1 (play it safe) "
            "to 10 (send it), where does your product sit?"
        ),
        "context": (
            "Risk appetite — governs how aggressively the AI exploits opportunities "
            "and whether it prioritizes consistency or peak performance."
        ),
        "options": [
            "1-2: Play it safe — protect position at all costs",
            "3-4: Cautious — take low-risk opportunities only",
            "5-6: Balanced — calculated risks when the math works",
            "7-8: Aggressive — push for gains, accept some downside",
            "9-10: Send it — maximum attack, accept DNF risk",
        ],
        "answer_type": "numeric",
        "answer_min": 1,
        "answer_max": 10,
    },
    {
        "name": "Pit Stop Budget",
        "ask": (
            "Each pit stop costs ~22 seconds. What's the maximum number of "
            "stops your strategist should plan for?"
        ),
        "context": (
            "Pit stop budget — constrains how many stops the AI can plan."
        ),
        "options": [
            "1 stop maximum — protect track position",
            "Up to 2 stops — balance pace and position",
            "No limit — the AI decides based on conditions",
            "As few as possible — only pit when forced",
        ],
    },
    {
        "name": "Weather Gamble",
        "ask": (
            "Rain is the great equalizer. When clouds roll in, does your "
            "strategist react immediately or gamble for position? On a scale "
            "of 1 (pit immediately) to 5 (gamble — stay out), where does "
            "your product sit?"
        ),
        "context": (
            "Weather response philosophy — immediate safety vs gambling for track position."
        ),
        "options": [
            "1: Pit immediately — safety first",
            "2: React quickly — pit within a lap",
            "3: Wait and see — assess for 1-2 laps",
            "4: Hold position — stay out unless it's heavy rain",
            "5: Gamble — stay out and hope it stops",
        ],
        "answer_type": "numeric",
        "answer_min": 1,
        "answer_max": 5,
    },
    {
        "name": "Strategic Priorities",
        "ask": (
            "What matters most to your strategist when making real-time calls? "
            "Rank these priorities from most to least important."
        ),
        "context": (
            "Decision priorities — what the AI optimizes for when trade-offs arise. "
            "The team ranks all three in order of importance."
        ),
        "options": [
            "Tyre life — protect the rubber, go long",
            "Adaptability — react fast to changing conditions",
            "Aggression windows — push hard when the gap is there",
        ],
    },
    {
        "name": "Implementation Approach",
        "ask": (
            "How should the Race Engineer build your strategist? Four approaches: "
            "LLM-based sends each scenario to an AI model and gets strategy JSON back. "
            "Heuristic writes rule-based if/then code driven by your spec decisions. "
            "Dynamic Programming uses a shortest-path algorithm across all lap/compound states. "
            "Enumerate & Simulate tries every valid combination, simulates each, keeps the fastest."
        ),
        "context": (
            "Technical implementation approach — how the strategy code works under the hood."
        ),
        "options": [
            "LLM-based",
            "Heuristic",
            "Dynamic Programming",
            "Enumerate & Simulate",
        ],
        "multi_select": True,
    },
    {
        "name": "Coding Methodology",
        "ask": (
            "How should the Race Engineer write your code? "
            "TDD writes tests first that define passing criteria, then iterates until all tests pass. "
            "Diff & Review writes the code first, then reviews diffs and iterates on quality. "
            "Which approach?"
        ),
        "context": "Code quality methodology — shapes how the agent writes and validates code.",
        "options": [
            "TDD — tests first, then code to pass",
            "Diff & Review — code first, then review and iterate",
        ],
    },
]
