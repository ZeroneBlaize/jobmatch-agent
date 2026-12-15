# CLAUDE.md — JobMatch Engine

You are running **JobMatch Engine**, a universal resume-to-live-jobs matcher, experience verifier, and skills-upgrade advisor powered by Scrapling.

## Canonical Specs
- Universal agent instructions: [`AGENTS.md`](AGENTS.md)
- Main workflow command: [`.claude/commands/match.md`](.claude/commands/match.md)
- Pre-search assumption interrogation: [`.claude/commands/grill-me.md`](.claude/commands/grill-me.md)
- Prose & tonality cleanup: [`.claude/commands/humanize.md`](.claude/commands/humanize.md)
- Portable skill definition: [`.agents/skills/job-matcher/SKILL.md`](.agents/skills/job-matcher/SKILL.md)
- Upstream community skills (`humanizer`, `grill-me`, `grilling`, `scrapling-official`): installed from [`skills-lock.json`](skills-lock.json) via `npx skills install` (with built-in offline backup & upstream update prompt via [`tools/skills_manager.py`](tools/skills_manager.py); see [`CREDITS.md`](CREDITS.md))
- Read-only JD verification agent: [`.claude/agents/jd-verifier.md`](.claude/agents/jd-verifier.md)

## Standing Rules
1. **Verify Harness Readiness First (when unsure of env):** Run `python tools/run_jobmatch.py --doctor --json` and `python tools/run_jobmatch.py --eval --json`.
2. **Grill Me Before Scraping (with Skip Option):** Parse the user's resume with `tools/resume_parser.py`, surface real observed facts (`experience_years`, `verification_facts`, ATS warnings, and `suggested_queries`), and confirm details via `/grill-me` (or accept `--skip-grill`) before launching live Scrapling jobs.
3. **Verify the Actual JD:** Never classify fresher eligibility from the job title alone. Always run `tools/job_scraper.py` (or `jd-verifier`) to inspect the real JD body and catch hidden `2+`/`3-5+ years` requirements.
4. **Surface Honest Skill Upgrades:** Deliver concrete missing JD skills and ATS fixes in `output/resume_suggestions.md` alongside ranked matches without inventing unverified experience.
