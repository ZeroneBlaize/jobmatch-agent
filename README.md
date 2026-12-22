![jobmatch-agent banner](docs/social-preview.png)

# JobMatch Engine (Claude Code & Antigravity Edition)

**Load your resume (`PDF` or `DOCX`) -> Confirm real parsed values via Grill-Me (or `--skip-grill`) -> Scrape LinkedIn & Startup Boards with Scrapling -> Verify actual JDs & experience eligibility -> Generate ranked matches, Skills & Resume Upgrade Suggestions, CSV tracker, and a live HTML dashboard.**

Designed around a clean **thin-pointer agent harness** compatible with **Claude Code** (`/match`, `/grill-me`), **Google Antigravity** (`job-matcher` skill + `AGENTS.md`), **Codex**, and automated CI runners.

---

## Security & Privacy Guarantees

- **Zero Credential / API Key Exposure:** Runs 100% locally with zero API keys, tokens, or external LLM/telemetry calls.
- **PII Redaction by Default:** `tools/resume_parser.py` evaluates emails and phones (including `.docx` headers/footers) strictly in memory for ATS diagnostics (`has_email`, `has_phone`), masks PII inside warnings and verification facts, and never writes raw emails, phone numbers, local host directory paths, or raw resume excerpts to `output/profile.json`.
- **SSRF, TLS & Input Boundaries:** `tools/job_scraper.py` sets `SCRAPLING_INTERNAL_REQUESTS=0`, verifies TLS certificates by default (`verify=True`, `follow_redirects="safe"`), rejects internal/loopback IPs and non-`http(s)` schemes in `clean_url()`, treats scraped HTML strictly as untrusted data, and enforces `defusedxml` + 10 MB cumulative XML decompression limits on `.docx` archives.
- **XSS & Spreadsheet Guardrails:** `tools/scorer_and_report.py` HTML-escapes all fields, uses `data-url` attributes rather than string interpolation in JS handlers, escapes inline `<script>` JSON, validates `http(s)` links, and neutralizes spreadsheet formula injection (`=`, `+`, `-`, `@`) in `output/applications.csv`.

See [`SECURITY.md`](SECURITY.md) for security boundaries and [`CREDITS.md`](CREDITS.md) for upstream skill & library attributions.

---

## Features

1. **Universal Resume Loader & Real-Fact Extractor (`tools/resume_parser.py`)**
   - Supports `.pdf` (pure-Python `pypdf`) and `.docx` (`python-docx` with header/footer extraction, plus size-guarded `defusedxml` ZIP fallback).
   - Extracts `verification_facts` (`date_ranges`, redacted `experience_signals`, `single_mention_skills`, `borderline_domains`) alongside ATS checks.
2. **Grill-Me Pre-Search Verification Gate (`tools/grill_me.py`)**
   - Reviews real parsed facts **before** live scraping starts: confirms post-degree paid years vs internships, flags single-mention coursework tools for optional exclusion, surfaces ATS date/contact issues, refines target titles, toggles remote startup boards, and records dealbreakers.
   - Supports an immediate **`--skip-grill`** flag (or pressing `s` interactively) and **`--grill-answers <json>`** for non-blocking agent/script orchestration.
3. **Scrapling Multi-Source Live Scraper (`tools/job_scraper.py`)**
   - **LinkedIn (`--engine auto|http|stealth|playwright`):** Uses Scrapling `FetcherSession(impersonate="chrome")` and escalates cleanly to `AsyncStealthySession` on JS/anti-bot challenges, dropping `404`/closed jobs and verifying `0-1`, `0-2`, `2+`, and `3-5+` yr JD gates with `VERIFY_JD` fallback on rate limits.
   - **Top Startup & Remote Boards (`--sources auto|linkedin|startups|remotive|remoteok|himalayas|arbeitnow|all`):** Queries live public JSON feeds from **Himalayas**, **Remote OK**, **Remotive**, and **Arbeitnow** (and pairs with direct search links to **Wellfound**, **YC Work at a Startup**, and **HiringCafe** inside the dashboard).
4. **Skills & Resume Upgrade Advisor (`output/resume_suggestions.md`, `dashboard.html`)**
   - Ranks the highest-demand missing skills across verified JDs (`High` / `Medium` priority), shows your strongest overlapping tools, flags excluded skills, and prints grounded ATS & bullet-framing guidance.
5. **Harness Observability, Evals & Application Tracker (`tools/run_jobmatch.py`)**
   - `--doctor --json` environment & SSRF self-check.
   - `--eval --json` built-in deterministic offline end-to-end regression suite.
   - Writes structured **`output/trace.jsonl`**, **`output/run_manifest.json`**, **`output/applications.csv`**, and an interactive **`output/dashboard.html`** with `localStorage` Saved/Applied/Interviewing/Skipped tracking.
6. **Wikipedia Signs-of-AI Humanizer & Grammar Polish (`tools/humanizer.py`)**
   - Strips Wikipedia `WP:AISIGNS` AI tells (copula avoidance, buzzword padding, negative parallelisms, trailing `-ing` commentary, em-dash crutches), fixes article (`a` / `an` / `the`) and preposition (`in` / `on` / `to` / `for` / `with`) slips cleanly, and keeps generated coaching natural.

---

## Quick Start

### 1. Install Python Dependencies
```bash
pip install -r requirements.txt
# Optional for --engine stealth browser escalation / Playwright fallback:
scrapling install
```

### 2. Install, Check Updates & Offline Backup for Agent Skills
Third-party skills (`blader/humanizer`, `mattpocock/skills`, `D4Vinci/Scrapling`) are **not** bundled verbatim in this repository. Install them from [`skills-lock.json`](skills-lock.json), check for upstream updates with confirmation, or restore the built-in offline backup stubs automatically if offline/without Node.js:
```bash
# Preferred (live from upstream GitHub sources):
npx skills install

# Check for newer upstream commits and ask before updating:
python tools/skills_manager.py --ensure

# Offline / no-npx fallback backup (writes gitignored stubs backed by tools/*.py):
python tools/skills_manager.py --backup
```

### 3. Run Harness Preflight & Evals
```bash
python tools/run_jobmatch.py --doctor --json
python tools/run_jobmatch.py --eval --json
```

### 4. Run End-to-End on Any Resume
```bash
# Interactive terminal with Grill-Me gate (press 's' anytime to skip):
python tools/run_jobmatch.py --resume resume_drop/my_cv.pdf --location "India"

# Skip Grill-Me directly & query LinkedIn + Startup boards:
python tools/run_jobmatch.py --resume resume_drop/my_cv.pdf --sources all --skip-grill --json
```
Additional flags:
- `--grill` / `--skip-grill` / `--grill-answers <json>` — force, skip, or supply pre-confirmed Grill-Me answers
- `--sources auto|linkedin|startups|remotive|remoteok|himalayas|arbeitnow|all` — select live job sources
- `--engine auto|http|stealth|playwright` — choose Scrapling transport
- `--queries "GIS Specialist,Python Developer"` — override suggested titles
- `--exp-years 0` — explicitly set post-degree paid years
- `--exclude "pytorch,tensorflow"` — penalize roles requiring skills you want excluded
- `--from-html-dir <dir>` — run deterministically against offline HTML fixtures

### 5. Run Automated Tests
```bash
PYTHONDONTWRITEBYTECODE=1 pytest -v -p no:cacheprovider
```

### 6. Use Inside Claude Code or Antigravity
- **Claude Code:** Run `/grill-me`, `/match`, `/humanize`, or `/match resume_drop/my_cv.pdf`
- **Antigravity / Universal Skills:** Install upstream skills via `npx skills install`, then trigger `@job-matcher`, `@grill-me`, `@humanizer`, or `@scrapling-official`

---

## Project Layout

```text
jobmatch-agent/
├── AGENTS.md                        # Antigravity / Codex entrypoint
├── CLAUDE.md                        # Claude Code entrypoint
├── CREDITS.md                       # Upstream skills & third-party library attributions
├── SECURITY.md                      # Privacy-by-design, SSRF & TLS policy
├── LICENSE                          # MIT License
├── skills-lock.json                 # Upstream skill sources (blader/humanizer, mattpocock/skills, D4Vinci/Scrapling)
├── requirements.txt                 # Core dependencies (scrapling[fetchers], pypdf, python-docx, defusedxml)
├── requirements_freeze.txt          # Reference tested dependency snapshot
├── .github/workflows/ci.yml         # Least-privilege GitHub Actions doctor, eval, pytest & leak-check CI
├── .agents/skills/
│   └── job-matcher/SKILL.md         # This repository's native Job Matcher skill (upstream skills are gitignored & installed via npx skills)
├── .claude/
│   ├── commands/
│   │   ├── grill-me.md              # Thin wrapper invoking tools/grill_me.py (inspired by mattpocock/skills)
│   │   ├── humanize.md              # Thin wrapper invoking tools/humanizer.py + upstream blader/humanizer
│   │   └── match.md                 # /match workflow for Claude Code
│   └── agents/jd-verifier.md        # Read-only subagent prompt for JD verification
├── tools/
│   ├── resume_parser.py             # Resume parser + verification_facts + PII-safe ATS checker
│   ├── grill_me.py                  # Interactive & scriptable Grill-Me gate (with skip option)
│   ├── humanizer.py                 # Wikipedia WP:AISIGNS + article/preposition/tonality rewriter
│   ├── job_scraper.py               # Scrapling LinkedIn + startup APIs (Himalayas, RemoteOK, Remotive, Arbeitnow)
│   ├── scorer_and_report.py         # Eligibility gatekeeper + Skill Upgrade Advisor + HTML/CSV/MD exporter
│   ├── skills_manager.py            # Upstream lockfile update checker (asks before updating) + offline skill backup
│   └── run_jobmatch.py              # Unified harness CLI + --doctor + --eval + trace.jsonl + run_manifest.json
├── tests/
│   └── test_jobmatch.py             # Offline pytest suite (21 tests)
├── resume_drop/                     # Drop candidate resumes here (git-ignored)
└── output/                          # Generated JSON, CSV, MD, trace.jsonl, and dashboard.html (git-ignored)
```

## Credits & Upstream Sources

- [`blader/humanizer`](https://github.com/blader/humanizer) by Siqi Chen (MIT) + [Wikipedia `WP:AISIGNS`](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing)
- [`mattpocock/skills`](https://github.com/mattpocock/skills) (`grill-me` / `grilling`) by Matt Pocock
- [`D4Vinci/Scrapling`](https://github.com/D4Vinci/Scrapling) (`scrapling` & `scrapling-official`, BSD-3-Clause) by Karim Shoair
- [`vercel-labs/skills`](https://github.com/vercel-labs/skills) (`npx skills install` / `npx skills update`)

Full attributions and licenses live in [`CREDITS.md`](CREDITS.md).

## Contact

Questions, feedback, or collaboration: [zeroneblaize+github@gmail.com](mailto:zeroneblaize+github@gmail.com).
