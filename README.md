# JobMatch Engine (Claude Code & Antigravity Edition)

**Load your resume (`PDF` or `DOCX`) -> Discover matching job roles -> Scrape live openings with Playwright -> Verify the actual JD & experience eligibility ("Can you apply?") -> Score every opening with honest "Why you fit" & gaps -> Generate a live offline HTML dashboard with clickable apply links.**

Designed around a clean **thin-pointer architecture** compatible with both **Claude Code** (`/match`) and **Google Antigravity** (`job-matcher` skill + `AGENTS.md`).

---

## Features

1. **Universal Resume Loader & ATS Checker (`tools/resume_parser.py`)**
   - Supports `.pdf` (`pypdf` primary, `pdftotext` fallback) and `.docx` (`python-docx`).
   - Checks literal email/phone extractability and Workday-breaking non-ASCII date dashes (`--ascii-dates`).
   - Automatically detects education level, internships vs. full-time experience years, technical tools/skills, and suggests **target job titles** matched to your background.
2. **Playwright Live Scraper + JD Verifier (`tools/job_scraper.py`)**
   - Automatically adds LinkedIn's entry-level filter (`f_E=1,2`) when the candidate is a fresher or has `0-1` years of experience, and filters to recent postings (`f_TPR=r2592000`).
   - Visits each posting URL to **read and verify the actual Job Description (JD)**.
   - Filters out removed (`404`) and closed (`"No longer accepting applications"`) postings.
   - **Graceful Fallback:** If a portal temporarily blocks or rate-limits (`429`/`403`) the JD detail page, it retains the listing with a clear **`VERIFY_JD` / General Role Description** fallback instead of crashing or fabricating JD claims.
3. **Experience Gatekeeper & Honest Scorer (`tools/scorer_and_report.py`)**
   - **Can Apply? Gate:**
     - `ELIGIBLE`: Experience stated in the JD fits the candidate (`fresher`, `0-1 yr`, `0-2 yrs`, `trainee`).
     - `STRETCH`: The actual JD demands multi-year post-degree experience (`3-5+ yrs`, `5+ yrs`, `Senior`, `Lead`), clearly flagged with the exact experience quote from the JD.
     - `VERIFY_JD`: Detail fetch was rate-limited; relies on title/general role profile.
   - **Honest "Why You Are Good" & "Gaps" Breakdown:** Matches candidate skills, degrees, and projects directly against JD terms (and honors `--exclude` negative constraints like excluding deep-learning roles if the user has no ML coursework).
4. **Live Interactive HTML Dashboard (`output/dashboard.html`)**
   - Self-contained offline web dashboard with links, Fit Score (`0-100`), Experience Eligibility badges (`Can Apply` vs `Stretch`), JD Verification badge (`JD Verified` vs `General Fallback`), dark/light mode, search bar, and category filters.

---

## Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. Run One Command on Any Resume
Drop your resume in `resume_drop/` (or pass its path directly):
```bash
python tools/run_jobmatch.py --resume resume_drop/my_cv.pdf --location "India"
```
Optional flags:
* `--queries "GIS Specialist,GIS Analyst,Remote Sensing"` — override auto-suggested job titles
* `--exp-years 0` — explicitly set post-degree paid years (`0` for freshers, `1`, `2`, etc.)
* `--exclude "pytorch,tensorflow,deep learning"` — penalize roles requiring skills you don't have
* `--max-per-query 10` — cap scraped postings per title

### 3. Use Inside Claude Code or Antigravity
* **Claude Code:** Run `/match` or `/match resume_drop/my_cv.pdf`
* **Antigravity:** Ask the agent to run `@job-matcher` on your resume (auto-discovered via `.agents/skills/job-matcher/SKILL.md` and `AGENTS.md`).

---

## Project Layout

```text
JobMatch_Engine/
├── AGENTS.md                        # Antigravity / Codex entrypoint (single source of truth)
├── CLAUDE.md                        # Claude Code entrypoint
├── requirements.txt                 # Clean Python dependencies
├── requirements_freeze.txt          # Pinned reference versions
├── .agents/skills/job-matcher/
│   └── SKILL.md                     # Portable Agent Skill specification
├── .claude/
│   ├── commands/match.md            # /match workflow for Claude Code
│   └── agents/jd-verifier.md        # Read-only subagent prompt for JD verification
├── tools/
│   ├── resume_parser.py             # Parse PDF/DOCX + ATS checks + infer queries
│   ├── job_scraper.py               # Playwright scraper + live JD verification + general fallback
│   ├── scorer_and_report.py         # Experience gatekeeper + 0-100 scorer + HTML dashboard
│   └── run_jobmatch.py              # Unified CLI runner
├── resume_drop/                     # Put candidate resumes here
└── output/                          # Generated JSON, ranked MD, and live dashboard.html
```
