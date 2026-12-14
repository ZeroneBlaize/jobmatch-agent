---
name: job-matcher
description: Parse any user's PDF or DOCX resume, stress-test real extracted values via an optional Grill-Me gate (--skip-grill supported), scrape live jobs + startup boards with Scrapling, verify real JDs for experience eligibility, generate an interactive HTML + CSV dashboard, and report missing in-demand skill upgrades.
---

# Job Matcher Skill

## When to Use
Use whenever a user provides or points to a resume (`.pdf` or `.docx`) and asks what jobs match their profile, whether they meet experience requirements, which skills/resume edits would boost callbacks, and wants a ranked HTML/CSV tracker.

## Workflow Steps

0. **Harness Preflight (optional when setting up a fresh machine):**
   ```bash
   python tools/run_jobmatch.py --doctor --json
   python tools/run_jobmatch.py --eval --json
   ```

1. **Parse Resume & Extract Real Verification Facts:**
   Run:
   ```bash
   python tools/resume_parser.py --resume "<path-to-resume>" --out output/profile.json
   ```
   Inspect `output/profile.json` (`experience_years`, `verification_facts.date_ranges`, `verification_facts.single_mention_skills`, `ats_check.warnings`, and `suggested_queries`).

2. **Grill Me Confirmation Gate (with Skip Option):**
   Unless the user passed `--skip-grill`, stress-test real extracted values before scraping (via `python tools/grill_me.py --profile output/profile.json` or interactively in chat using `/grill-me`):
   - Confirm real post-degree paid years vs student/internship spans.
   - Confirm weak/single-mention skills to exclude (`excluded_skills`).
   - Review ATS warnings and date dashes.
   - Confirm target roles, location, remote startup inclusion (`--sources startups` / `--sources all`), and dealbreakers.
   - Always offer an explicit **Skip** shortcut (`--skip-grill` or `[S]`).

3. **Run Scrapling Multi-Source Scrape + JD Verification:**
   Run:
   ```bash
   python tools/job_scraper.py --profile output/profile.json --location "India" --engine auto --sources auto --out output/scraped_jobs.json
   ```
   - Scrapes LinkedIn (with Scrapling TLS-stealth HTTP -> automatic stealth browser escalation) and startup/remote boards (**Himalayas**, **RemoteOK**, **Remotive**, **Arbeitnow**) cleanly.
   - Verifies real **Job Descriptions** via Scrapling `Selector`, dropping `404`/closed listings and accurately gating `2+`/`3+` yr requirements.

4. **Score, Upgrade Advisor & Dashboard Export:**
   Run:
   ```bash
   python tools/scorer_and_report.py --profile output/profile.json --jobs output/scraped_jobs.json --out-dir output/
   ```
   Or execute Steps 1–4 together cleanly:
   ```bash
   python tools/run_jobmatch.py --resume "<path-to-resume>" --location "India" --json
   ```

5. **Deliver Matches & Resume Upgrade Report:**
   - Share `output/dashboard.html`, `output/ranked_jobs.md`, `output/applications.csv`, and **`output/resume_suggestions.md`**.
   - Highlight:
     - **`ELIGIBLE`**, **`STRETCH`**, and **`VERIFY_JD`** breakdown.
     - **Skills & Resume Upgrade Suggestions**: top missing skills requested across verified JDs + grounded ATS/framing fixes + direct links to **Wellfound**, **YC Work at a Startup**, **Himalayas**, and **HiringCafe**.
