# CLAUDE.md — JobMatch Engine

You are running **JobMatch Engine**, a universal resume-to-live-jobs matcher and experience verifier powered by Scrapling.

## Canonical Specs
- Universal agent instructions: [`AGENTS.md`](AGENTS.md)
- Main workflow command: [`.claude/commands/match.md`](.claude/commands/match.md)
- Portable skill definition: [`.agents/skills/job-matcher/SKILL.md`](.agents/skills/job-matcher/SKILL.md)
- Read-only JD verification agent: [`.claude/agents/jd-verifier.md`](.claude/agents/jd-verifier.md)

## Standing Rules
1. **Verify Harness Readiness First (if unsure of env):** Run `python tools/run_jobmatch.py --doctor --json` so any missing Scrapling/parser runtime is reported cleanly before scraping.
2. **Confirm Target Roles First:** Parse the user's resume with `tools/resume_parser.py`, present the inferred skills, experience level (`0-1 yr` vs `experienced`), ATS check findings, and **suggested job roles**, and ask if they agree or want to add/remove roles before launching Scrapling (unless they already supplied `--queries`).
3. **Verify the Actual JD:** Never classify fresher eligibility from the job title alone. Always run `tools/job_scraper.py` (or `jd-verifier`) to inspect the real JD body and catch hidden `2+`/`3-5+ years` requirements.
4. **Graceful General-Description Fallback:** When a portal returns `429` or `403`, label the job `VERIFY_JD` with a transparent general description rather than silently dropping valid openings or fabricating JD requirements.
5. **Never Invent Fit:** Score honestly, list concrete matched skills in "Why You Are Good", and list genuine missing skills/experience stretches in "Honest Gaps".
