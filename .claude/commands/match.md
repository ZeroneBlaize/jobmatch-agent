# /match — Universal Resume-to-Jobs Matcher & JD Verifier

Run the JobMatch Engine on `$ARGUMENTS` (a resume path like `resume_drop/cv.pdf`, optional `--location`, optional `--queries`, optional `--engine auto|http|stealth|playwright`).

## Step 1: Parse Resume & Propose Job Roles
Run:
```bash
python tools/resume_parser.py --resume "<RESUME_PATH>" --out output/profile.json
```
Inspect `output/profile.json` and show the user:
1. Summary of their inferred degrees, skills, and **detected experience level** (`Fresher / 0-1 Yr`, etc.).
2. Any ATS/typo warnings on their resume PDF/DOCX.
3. The **Suggested Job Roles** list (`suggested_queries`), asking: *"Will you be good with these target job types, or should we tweak them?"*

## Step 2: Scrape & Verify Live JDs via Scrapling
Once confirmed (or immediately if `--queries` was supplied), run:
```bash
python tools/job_scraper.py --profile output/profile.json --engine auto --out output/scraped_jobs.json
```
Ensure each posting's real JD text is checked with Scrapling `Selector` (not just title), closed/404 posts are dropped, and any rate-limited/blocked detail page gets an explicit `VERIFY_JD` general-description fallback rather than guessing.

## Step 3: Score, Verify Eligibility ("Can Apply?") & Render Live HTML
Run:
```bash
python tools/scorer_and_report.py --profile output/profile.json --jobs output/scraped_jobs.json --out-dir output/
```
Report the top `ELIGIBLE` matches with **Score (0-100)**, **Why You Are Good**, **Honest Gaps**, and links, and point the user to `output/dashboard.html` (or use `python tools/run_jobmatch.py --resume "<RESUME_PATH>" --json` for a single structured harness summary).
