# /humanize — Wikipedia AI-Writing Cleanup & Natural Tonality

Audit and rewrite prose, resume bullets, READMEs, or suggestions using [`humanizer`](.agents/skills/humanizer/SKILL.md) and `tools/humanizer.py` (grounded in **Wikipedia:Signs of AI writing**, English article/preposition rules, and natural human tonality).

## Usage
```bash
python tools/humanizer.py --text "<PROSE>" --mode rewrite --json
python tools/humanizer.py --file output/resume_suggestions.md --mode audit --json
```

## Rules
1. Flag and strip Wikipedia `WP:AISIGNS` tells (AI buzzwords, copula avoidance, trailing `-ing` commentary, negative parallelisms, rule-of-three padding, em-dash crutches).
2. Fix article (`a` / `an` / `the`) and preposition (`in` / `on` / `to` / `for` / `with`) slips cleanly without changing technical nouns or metrics.
3. Preserve factual claims, numbers, URLs, and code blocks verbatim.
