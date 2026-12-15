# /grill-me — Stress-Test Parsed Resume Facts Before Scraping

> Upstream inspiration: [`grill-me`](https://github.com/mattpocock/skills) by Matt Pocock (installable locally via `npx skills install`; see [`CREDITS.md`](CREDITS.md)).

Run `python tools/grill_me.py --profile output/profile.json --plan-json` (or `python tools/resume_parser.py --resume "<RESUME_PATH>" --out output/profile.json` first) to inspect every real fact extracted from the resume before querying live job boards.

## Goal
Resolve ambiguities and confirm real values up front so the scraper never chases the wrong seniority tier, weak coursework keywords, or unwanted roles — while offering a single-command **skip** option (`--skip-grill`).

## Step 1: Present Observed Real Facts & Offer Skip
Show the user:
- **Inferred Experience:** exact years, source (`stated_in_summary`, `student_or_intern_inferred`), date ranges, and degree signals.
- **Skills & Single-Mention Risks:** list `skills_flat` and highlight any `verification_facts.single_mention_skills` or `borderline_domains` seen only once on the resume.
- **ATS Findings:** email/phone presence, page count, and any non-ASCII dash warnings.
- **Target Queries & Location:** `suggested_queries` and target location.

Always give an immediate escape hatch: *"Want to confirm/tune these values quickly, or say 'skip' to run scraping directly?"*

## Step 2: Confirm One Batch of Real Values (Unless Skipped)
1. **Paid Experience:** Confirm exact post-degree paid years vs internships/projects.
2. **Skill Exclusions:** Ask which `single_mention_skills` should be excluded (`excluded_skills`) because they aren't interview-ready yet.
3. **Target Queries & Remote Toggle:** Confirm/edit role titles and whether to include `Worldwide Remote` startup boards (`--sources startups` / `--include-remote`).
4. **Dealbreakers:** Any title/company keywords to flag or avoid (`sales`, `unpaid`, etc.).

## Step 3: Save Confirmed Answers & Run
Pass the confirmed JSON to `run_jobmatch.py`:
```bash
python tools/run_jobmatch.py --resume "<RESUME_PATH>" --grill-answers '<JSON>' --json
```
Or skip straight ahead:
```bash
python tools/run_jobmatch.py --resume "<RESUME_PATH>" --skip-grill --json
```
