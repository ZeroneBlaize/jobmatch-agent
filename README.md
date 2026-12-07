# JobMatch Engine (Claude Code & Antigravity Edition)

**Load your resume (`PDF` or `DOCX`) -> Discover matching job roles -> Scrape live openings with Playwright -> Verify the actual JD & experience eligibility ("Can you apply?") -> Score every opening with honest "Why you fit" & gaps -> Generate a live offline HTML dashboard with clickable apply links.**

Designed around a clean **thin-pointer architecture** compatible with both **Claude Code** (`/match`) and **Google Antigravity** (`job-matcher` skill + `AGENTS.md`).

---

## Security & Privacy Guarantees

- **Zero Credential / API Key Exposure:** Runs 100% locally with zero API keys, tokens, or external LLM/telemetry calls.
- **PII Redaction by Default:** `tools/resume_parser.py` evaluates emails and phones in memory for ATS diagnostics (`has_email`, `has_phone`), masks PII inside warning snippets, and never writes raw emails, phone numbers, local host directory paths, or resume excerpts to `output/profile.json`.
- **XSS & Link Injection Hardening:** `tools/scorer_and_report.py` HTML-escapes all candidate/ATS values, escapes `<`/`>`/`&` inside inline `<script>` JSON, enforces strict `http(s)` scheme checks on links (`rel="noopener noreferrer"`), and escapes Markdown table delimiters.
- **Strict TLS & Input Boundaries:** `tools/job_scraper.py` enables TLS verification by default (`ignore_https_errors=False`), uses percent-encoded `urlencode` parameters, and treats every scraped posting strictly as untrusted data. `.docx` XML parsing uses `defusedxml` with a 10 MB decompression guard.

See [`SECURITY.md`](SECURITY.md) for details.

---

## Features

1. **Universal Resume Loader & ATS Checker (`tools/resume_parser.py`)**
   - Supports `.pdf` (pure-Python `pypdf`, zero shell subprocess execution) and `.docx` (`python-docx` primary, size-guarded `defusedxml` ZIP fallback).
   - Checks email/phone extractability and Workday-breaking non-ASCII date dashes without saving raw PII.
   - Detects education level, inferred experience years, technical tools/skills (with strict word-boundary token matching), and suggests **target job titles**.
2. **Playwright Live Scraper + JD Verifier (`tools/job_scraper.py`)**
   - Automatically adds LinkedIn's entry-level filter (`f_E=1,2`) when the candidate has `<= 1.5` years experience, and filters recent postings (`f_TPR=r2592000`).
   - Inspects each live posting URL to verify the **actual Job Description (JD)**, dropping `404`/closed listings.
   - **Graceful Fallback:** Marks rate-limited (`429`/`403`) pages as `VERIFY_JD` with a clear General Role Description fallback instead of silently dropping roles or guessing requirements.
3. **Experience Gatekeeper & Honest Scorer (`tools/scorer_and_report.py`)**
   - **Can Apply? Gate:** `ELIGIBLE` (experience fits), `STRETCH` (multi-year/senior requirement flagged with quote), or `VERIFY_JD` (rate-limited fallback).
   - **Honest "Why You Are Good" & "Gaps" Breakdown:** Supports `--exclude` constraints for missing skills.
4. **Live Interactive HTML Dashboard (`output/dashboard.html`)**
   - Self-contained offline dashboard with Fit Score (`0-100`), Eligibility badges, JD verification status, search bar, filters, and Dark/Light mode.

---

## Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. Run One Command on Any Resume
Drop your resume in `resume_drop/` (git-ignored) or pass a path directly:
```bash
python tools/run_jobmatch.py --resume resume_drop/my_cv.pdf --location "India"
```
Optional flags:
* `--queries "GIS Specialist,GIS Analyst,Remote Sensing"` Ã¢â‚¬â€ override auto-suggested job titles
* `--exp-years 0` Ã¢â‚¬â€ explicitly set post-degree paid years (`0` for freshers, `1`, `2`, etc.)
* `--exclude "pytorch,tensorflow,deep learning"` Ã¢â‚¬â€ penalize roles requiring skills you don't have
* `--max-per-query 10` Ã¢â‚¬â€ cap scraped postings per title
* `--delay-ms 2200` Ã¢â‚¬â€ polite pause with jitter between page loads (`ms`)
* `--max-retries 2` Ã¢â‚¬â€ bounded `Retry-After` / backoff retries on `429`/`5xx`

### 3. Run Automated Tests
```bash
PYTHONDONTWRITEBYTECODE=1 pytest -q
```

### 4. Use Inside Claude Code or Antigravity
* **Claude Code:** Run `/match` or `/match resume_drop/my_cv.pdf`
* **Antigravity:** Trigger `@job-matcher` via `.agents/skills/job-matcher/SKILL.md` and `AGENTS.md`.

---

## Project Layout

```text
JobMatch_Engine/
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ AGENTS.md                        # Antigravity / Codex entrypoint
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ CLAUDE.md                        # Claude Code entrypoint
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ SECURITY.md                      # Privacy-by-design & vulnerability policy
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ LICENSE                          # MIT License
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ requirements.txt                 # Exact pinned dependencies
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ requirements_freeze.txt          # Pinned reference lockfile
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ .github/workflows/ci.yml         # Least-privilege GitHub Actions test & leak-check CI
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ .agents/skills/job-matcher/
Ã¢â€â€š   Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ SKILL.md                     # Portable Agent Skill specification
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ .claude/
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ commands/match.md            # /match workflow for Claude Code
Ã¢â€â€š   Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ agents/jd-verifier.md        # Read-only subagent prompt for JD verification
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ tools/
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ resume_parser.py             # Resume parser + PII-safe ATS checker + role suggester
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ job_scraper.py               # Playwright scraper + live JD verifier + fallback
Ã¢â€â€š   Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ scorer_and_report.py         # Experience gatekeeper + XSS-safe HTML dashboard
Ã¢â€â€š   Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ run_jobmatch.py              # Unified CLI runner
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ tests/
Ã¢â€â€š   Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ test_jobmatch.py             # Offline pytest suite (PII redaction, XSS, gating)
Ã¢â€Å“Ã¢â€â‚¬Ã¢â€â‚¬ resume_drop/                     # Drop candidate resumes here (git-ignored)
Ã¢â€â€Ã¢â€â‚¬Ã¢â€â‚¬ output/                          # Generated JSON, MD, and HTML (git-ignored)
```

## Contact

Questions, feedback, or collaboration: [sahildeshpande1098+jobmatch@gmail.com](mailto:sahildeshpande1098+jobmatch@gmail.com).
