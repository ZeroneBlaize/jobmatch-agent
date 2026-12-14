# JobMatch Engine (Claude Code & Antigravity Edition)

**Load your resume (`PDF` or `DOCX`) -> Discover matching job roles -> Scrape live openings with Scrapling -> Verify the actual JD & experience eligibility ("Can you apply?") -> Score every opening with honest "Why you fit" & gaps -> Generate a live offline HTML dashboard and JSON harness manifest.**

Designed around a clean **thin-pointer harness architecture** compatible with **Claude Code** (`/match`), **Google Antigravity** (`job-matcher` skill + `AGENTS.md`), **Codex**, and automated CI runners.

---

## Security & Privacy Guarantees

- **Zero Credential / API Key Exposure:** Runs 100% locally with zero API keys, tokens, or external LLM/telemetry calls.
- **PII Redaction by Default:** `tools/resume_parser.py` evaluates emails and phones (including `.docx` headers and footers) strictly in memory for ATS diagnostics (`has_email`, `has_phone`), masks PII inside warning snippets, and never writes raw emails, phone numbers, local host directory paths, or resume excerpts to `output/profile.json`.
- **SSRF, TLS & Input Boundaries:** `tools/job_scraper.py` sets `SCRAPLING_INTERNAL_REQUESTS=0`, verifies TLS certificates by default (`verify=True`, `follow_redirects="safe"`), rejects internal/loopback IPs and non-`http(s)` schemes in `clean_url()`, treats scraped HTML strictly as untrusted data, and enforces `defusedxml` + 10 MB cumulative XML decompression limits on `.docx` archives.
- **XSS & Link Injection Hardening:** `tools/scorer_and_report.py` HTML-escapes all candidate/ATS values, escapes `<`/`>`/`&` inside inline `<script>` JSON, enforces `http(s)` link checks (`rel="noopener noreferrer"`), and escapes Markdown table delimiters.

See [`SECURITY.md`](SECURITY.md) for details.

---

## Features

1. **Universal Resume Loader & ATS Checker (`tools/resume_parser.py`)**
   - Supports `.pdf` (pure-Python `pypdf`, zero shell subprocess execution) and `.docx` (`python-docx` with header/footer extraction, plus size-guarded `defusedxml` ZIP fallback).
   - Checks email/phone extractability and Workday-breaking non-ASCII date dashes without saving raw PII.
   - Detects education level, inferred experience years, technical tools/skills (with strict word-boundary token matching), and suggests **target job titles**.
2. **Scrapling Dual-Tier Live Scraper + JD Verifier (`tools/job_scraper.py`)**
   - **`--engine auto` (default):** Starts with Scrapling `FetcherSession(impersonate="chrome", stealthy_headers=True)` for fast low-overhead HTTP fetching, tries LinkedIn's public search and guest job endpoints, and automatically escalates to `AsyncStealthySession` if JS/anti-bot challenges appear (with `--engine http|stealth|playwright` overrides).
   - **Scrapling `Selector` JD Extraction:** Inspects `.show-more-less-html__markup` and fallback JD containers, drops `404`/closed listings, and parses real minimum experience requirements (`0-1 yr`, `0-2 yr`, `2+ yrs`, `3-5+ yrs`).
   - **Graceful Fallback:** Marks rate-limited (`429`/`403`) pages as `VERIFY_JD` with a clear General Role Description fallback instead of silently dropping roles or guessing requirements.
3. **Experience Gatekeeper & Honest Scorer (`tools/scorer_and_report.py`)**
   - **Can Apply? Gate:** `ELIGIBLE` (experience fits), `STRETCH` (multi-year/senior requirement flagged with quote), or `VERIFY_JD` (rate-limited fallback).
   - **Honest "Why You Are Good" & "Gaps" Breakdown:** Supports `--exclude` constraints across both titles and JD bodies.
4. **Harness-Ready CLI & Live HTML Dashboard (`tools/run_jobmatch.py`, `output/dashboard.html`)**
   - `--doctor --json` health check for Python dependencies, Scrapling fetchers, stealth browser availability, and SSRF guard status.
   - `--json` mode keeps `stdout` pure JSON (`output/run_manifest.json`) while routing human progress logs cleanly to `stderr`.
   - `--from-html-dir <dir>` deterministic offline HTML fixture runner for CI and agent harness smoke tests.

---

## Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
# Optional for --engine stealth browser escalation / Playwright fallback:
scrapling install
```

### 2. Verify Harness Readiness
```bash
python tools/run_jobmatch.py --doctor --json
```

### 3. Run One Command on Any Resume
Drop your resume in `resume_drop/` (git-ignored) or pass a path directly:
```bash
python tools/run_jobmatch.py --resume resume_drop/my_cv.pdf --location "India"
```
Optional flags:
- `--queries "GIS Specialist,GIS Analyst,Remote Sensing"` — override auto-suggested job titles
- `--exp-years 0` — explicitly set post-degree paid years (`0` for freshers, `1`, `2`, etc.)
- `--exclude "pytorch,tensorflow,deep learning"` — penalize roles requiring skills you do not have
- `--engine auto|http|stealth|playwright` — choose Scrapling HTTP+stealth auto-escalation (default) or pin an engine
- `--max-per-query 10` — cap scraped postings per title
- `--delay-ms 2200` — polite pause with jitter between page loads (`ms`)
- `--max-retries 2` — bounded `Retry-After` / backoff retries on `429`/`5xx`
- `--from-html-dir <dir>` — run deterministically against offline saved HTML fixtures
- `--json` — output pure machine-readable manifest JSON (`output/run_manifest.json`) to stdout

### 4. Run Automated Tests
```bash
PYTHONDONTWRITEBYTECODE=1 pytest -v -p no:cacheprovider
```

### 5. Use Inside Claude Code or Antigravity
- **Claude Code:** Run `/match` or `/match resume_drop/my_cv.pdf`
- **Antigravity:** Trigger `@job-matcher` via `.agents/skills/job-matcher/SKILL.md` and `AGENTS.md`

---

## Project Layout

```text
jobmatch-agent/
├── AGENTS.md                        # Antigravity / Codex entrypoint
├── CLAUDE.md                        # Claude Code entrypoint
├── SECURITY.md                      # Privacy-by-design, SSRF & TLS policy
├── LICENSE                          # MIT License
├── requirements.txt                 # Core dependencies (scrapling[fetchers], pypdf, python-docx, defusedxml)
├── requirements_freeze.txt          # Reference tested dependency snapshot
├── .github/workflows/ci.yml         # Least-privilege GitHub Actions doctor, pytest & leak-check CI
├── .agents/skills/job-matcher/
│   └── SKILL.md                     # Portable Agent Skill specification
├── .claude/
│   ├── commands/match.md            # /match workflow for Claude Code
│   └── agents/jd-verifier.md        # Read-only subagent prompt for JD verification
├── tools/
│   ├── resume_parser.py             # Resume parser + PII-safe ATS checker + role suggester
│   ├── job_scraper.py               # Scrapling scraper + live JD verifier + offline fixture loader
│   ├── scorer_and_report.py         # Experience gatekeeper + XSS-safe HTML dashboard
│   └── run_jobmatch.py              # Unified harness CLI + --doctor + run_manifest.json
├── tests/
│   └── test_jobmatch.py             # Offline pytest suite (16 tests: PII, SSRF, regex bugs, harness JSON)
├── resume_drop/                     # Drop candidate resumes here (git-ignored)
└── output/                          # Generated JSON, MD, HTML, and run_manifest.json (git-ignored)
```

## Contact

Questions, feedback, or collaboration: [sahildeshpande1098+jobmatch@gmail.com](mailto:sahildeshpande1098+jobmatch@gmail.com).
