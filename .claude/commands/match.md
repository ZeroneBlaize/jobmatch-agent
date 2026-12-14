# /match — Universal Resume-to-Jobs Matcher, Grill-Me Gate & JD Verifier

Run the JobMatch Engine on `$ARGUMENTS` (a resume path like `resume_drop/cv.pdf`, optional `--location`, `--queries`, `--sources auto|linkedin|startups|all`, `--skip-grill`).

## Step 1: Parse Resume & Run Grill-Me Confirmation (or Skip)
Run:
```bash
python tools/resume_parser.py --resume "<RESUME_PATH>" --out output/profile.json
python tools/grill_me.py --profile output/profile.json --plan-json
```
Unless the user asked to skip (`--skip-grill`), briefly walk through the observed facts with them:
1. Detected degrees, date ranges, and **post-degree paid experience** (`0-1 yr` fresher vs exact years).
2. Detected skills + any `single_mention_skills` to confirm or exclude (`excluded_skills`).
3. ATS warnings (`has_email`, `has_phone`, non-ASCII dashes).
4. Target role titles (`suggested_queries`), location, remote startup preference (`--sources startups`/`all`), and optional dealbreakers.

*(Or ask: "Confirm/adjust these values first, or say skip to scrape immediately?")*

## Step 2: Scrape & Verify Live JDs via Scrapling
Once confirmed or skipped, run:
```bash
python tools/job_scraper.py --profile output/profile.json --engine auto --sources auto --out output/scraped_jobs.json
```
Or run the unified harness command (writing `output/run_manifest.json`, `output/trace.jsonl`, `output/resume_suggestions.md`, `output/applications.csv`, and `output/dashboard.html`):
```bash
python tools/run_jobmatch.py --resume "<RESUME_PATH>" --skip-grill --json
```

## Step 3: Deliver Matches + Skills & Resume Upgrade Suggestions
Share the top `ELIGIBLE` matches, `output/dashboard.html`, `output/applications.csv`, and highlight the **Skills & Resume Upgrade Suggestions** (`output/resume_suggestions.md`) showing the highest-demand JD skills missing from the resume and ATS fixes.
