---
name: job-matcher
description: Parse any user's PDF or DOCX resume, suggest matching job titles, scrape live jobs with Scrapling (HTTP TLS-stealth + stealth browser fallback), verify actual Job Descriptions for experience eligibility ("can they apply or not?"), score fit with "why you fit" explanations, and output an interactive HTML dashboard with clickable apply links.
---

# Job Matcher Skill

## When to Use
Use whenever a user provides or points to a resume (`.pdf` or `.docx`) and asks what jobs match their profile, whether they meet the experience requirements, and wants a ranked HTML list with links.

## Workflow Steps

0. **HarnessPreflight (optional when setting up a fresh machine):**
   ```bash
   python tools/run_jobmatch.py --doctor --json
   ```

1. **Parse Resume & Check ATS Health:**
   Run:
   ```bash
   python tools/resume_parser.py --resume "<path-to-resume>" --out output/profile.json
   ```
   Review the extracted skills, degrees, inferred post-degree experience years, ATS warnings (e.g., non-ASCII dashes in date ranges or missing literal tool keywords), and suggested job search queries.

2. **Confirm Suggested Roles (Interactive Check):**
   Present to the user:
   - Detected experience level (`Fresher / 0-1 Yr` vs `1-3 Yrs` vs `3+ Yrs`)
   - Detected skills & domain strengths
   - **Proposed target job titles** (e.g., *"Based on your resume, you are a strong fit for X, Y, Z. Should I search for these or change any?"*)
   - Ask if any skill should be marked as excluded/missing (e.g., `"no formal ML"`).

3. **Run Scrapling Live Scrape + JD Verification:**
   Run:
   ```bash
   python tools/job_scraper.py --profile output/profile.json --location "India" --engine auto --out output/scraped_jobs.json
   ```
   This:
   - Uses recent-only filters (`f_TPR=r2592000`) and automatically applies entry-level filters (`f_E=1,2`) when the candidate has `<= 1.5` years experience.
   - Enforces `SCRAPLING_INTERNAL_REQUESTS=0` SSRF protection and starts with fast TLS-impersonated `FetcherSession`, automatically escalating to `AsyncStealthySession` if JS/anti-bot walls appear (or falling back cleanly if browser binaries are absent).
   - Uses Scrapling's `Selector` to inspect each live posting's actual **Job Description**, dropping `404`/closed listings and extracting stated minimum experience (`0-1 yr`, `fresher`, `2+ yrs`, `3-5+ yrs`, etc.).
   - Falls back cleanly to `VERIFY_JD` with a clear general role description if a portal blocks/rate-limits the detail fetch.

4. **Score, Gate & Render Live HTML Dashboard:**
   Run:
   ```bash
   python tools/scorer_and_report.py --profile output/profile.json --jobs output/scraped_jobs.json --out-dir output/
   ```
   Or execute Steps 1, 3, and 4 together (with machine-readable `--json` output and `output/run_manifest.json`):
   ```bash
   python tools/run_jobmatch.py --resume "<path-to-resume>" --location "India" --json
   ```

5. **Deliver Results:**
   - Share `output/dashboard.html`, `output/ranked_jobs.md`, and `output/run_manifest.json`.
   - Clearly distinguish:
     - **`ELIGIBLE` (Can Apply):** Matches experience & skills cleanly.
     - **`STRETCH` (Check Before Applying):** Title or actual JD requires more years (e.g., `2+ years`, `3-4 years`).
     - **`VERIFY_JD` (General Fallback):** JD detail page could not be fetched; review requirements at the link.
