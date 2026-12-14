#!/usr/bin/env python3
"""
Unified End-to-End Entrypoint & Harness Runner for JobMatch Engine.
Usage:
  python tools/run_jobmatch.py --doctor --json
  python tools/run_jobmatch.py --resume resume_drop/cv.pdf --location "India"
  python tools/run_jobmatch.py --resume resume_drop/cv.docx --from-html-dir tests/fixtures --json
"""

import os

os.environ.setdefault("SCRAPLING_INTERNAL_REQUESTS", "0")

import argparse
import asyncio
import contextlib
import importlib.util
import json
import sys
import time
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

from job_scraper import SUPPORTED_ENGINES, load_jobs_from_html_dir, scrape_and_verify
from resume_parser import parse_resume
from scorer_and_report import render_outputs, score_and_evaluate


def run_doctor() -> dict:
    """Verify Python environment, Scrapling fetchers, parsers, and security guards for agent harnesses."""
    checks: dict[str, dict] = {}
    required_modules = (
        ("scrapling", "Core adaptive parser (Selector)"),
        ("scrapling.fetchers", "Scrapling HTTP/Stealth fetchers"),
        ("curl_cffi", "Chrome TLS fingerprint impersonation"),
        ("pypdf", "Pure-Python PDF text extractor"),
        ("docx", "DOCX resume reader (python-docx)"),
        ("defusedxml", "XML-bomb-safe DOCX fallback"),
        ("certifi", "Verified TLS CA bundle"),
    )
    missing_required: list[str] = []
    for mod, desc in required_modules:
        ok = importlib.util.find_spec(mod) is not None
        if ok and mod == "scrapling.fetchers":
            try:
                from scrapling.fetchers import FetcherSession  # noqa: F401
            except Exception as exc:
                ok = False
                checks[mod] = {"ok": False, "description": desc, "error": str(exc)}
                missing_required.append(mod)
                continue
        checks[mod] = {"ok": ok, "description": desc}
        if not ok:
            missing_required.append(mod)

    optional_playwright = importlib.util.find_spec("playwright") is not None
    optional_patchright = importlib.util.find_spec("patchright") is not None
    browser_ready = False
    if optional_playwright:
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as pw:
                browser_ready = Path(pw.chromium.executable_path).exists()
        except Exception:
            browser_ready = False

    checks["stealth_browser"] = {
        "ok": browser_ready,
        "playwright_installed": optional_playwright,
        "patchright_installed": optional_patchright,
        "description": "Optional headless Chromium/Patchright binary for --engine stealth or Playwright fallback",
    }

    internal_ip_guard = os.environ.get("SCRAPLING_INTERNAL_REQUESTS") == "0"
    checks["ssrf_internal_ip_guard"] = {
        "ok": internal_ip_guard,
        "value": os.environ.get("SCRAPLING_INTERNAL_REQUESTS", ""),
        "description": "Blocks SSRF requests to private/loopback IP addresses",
    }

    return {
        "schema_version": "1.1",
        "status": "ok" if not missing_required and internal_ip_guard else "error",
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "missing_required": missing_required,
        "checks": checks,
    }


def _emit_error(message: str, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"status": "error", "error": message}, indent=2))
    else:
        print(f"[ERR] {message}", file=sys.stderr)
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description="JobMatch Engine - Resume to Live Ranked HTML")
    ap.add_argument("--doctor", action="store_true", help="Verify runtime dependencies, Scrapling, and harness readiness")
    ap.add_argument("--resume", type=Path, default=None, help="Path to PDF or DOCX resume")
    ap.add_argument("--location", default="India", help="Target job location (default: India)")
    ap.add_argument("--queries", default="", help="Optional comma-separated role queries to override auto-suggestions")
    ap.add_argument("--exp-years", type=float, default=None, help="Override inferred experience years")
    ap.add_argument("--exclude", default="", help="Comma-separated skills to treat as absent/excluded")
    ap.add_argument("--max-per-query", type=int, default=8, help="Max postings scraped per query")
    ap.add_argument("--delay-ms", type=int, default=2200, help="Polite delay between page fetches (ms)")
    ap.add_argument("--max-retries", type=int, default=2, help="Max retries on 429/5xx responses")
    ap.add_argument("--engine", choices=SUPPORTED_ENGINES, default="auto", help="Scraper backend (default: auto)")
    ap.add_argument("--from-html-dir", type=Path, default=None, help="Offline HTML directory for deterministic harness tests")
    ap.add_argument("--insecure", action="store_true", help="Disable TLS cert check (corporate proxies only)")
    ap.add_argument("--out-dir", type=Path, default=Path("output"), help="Output directory")
    ap.add_argument("--json", action="store_true", help="Print machine-readable JSON manifest summary to stdout")
    args = ap.parse_args()

    if args.doctor:
        report = run_doctor()
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"[{'OK' if report['status'] == 'ok' else 'ERR'}] JobMatch Harness Doctor (Python {report['python']})")
            for name, item in report["checks"].items():
                print(f"  - {name}: {'ok' if item.get('ok') else 'missing/warning'} ({item.get('description')})")
        return 0 if report["status"] == "ok" else 1

    if args.resume is None:
        return _emit_error("--resume is required unless --doctor is set.", args.json)

    t0 = time.monotonic()
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        excl = [x.strip() for x in args.exclude.split(",") if x.strip()]
        profile = parse_resume(args.resume, explicit_years=args.exp_years, excluded_skills=excl)
        (out_dir / "profile.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")

        queries = [q.strip() for q in args.queries.split(",") if q.strip()] if args.queries else profile["suggested_queries"]
        if not queries:
            return _emit_error("No target search queries inferred or supplied. Pass --queries.", args.json)

        if not args.json:
            print(f"[OK] Profile loaded ({profile['experience_years']} yrs) -> Target Queries: {queries}")

        log_stream = contextlib.redirect_stdout(sys.stderr) if args.json else contextlib.nullcontext()
        with log_stream:
            if args.from_html_dir is not None:
                engine_used = "offline-html"
                jobs = load_jobs_from_html_dir(
                    args.from_html_dir,
                    profile,
                    queries,
                    args.location,
                    max(1, args.max_per_query),
                )
            else:
                engine_used = f"scrapling-{args.engine}" if args.engine != "playwright" else "playwright"
                jobs = asyncio.run(
                    scrape_and_verify(
                        profile,
                        queries,
                        args.location,
                        args.max_per_query,
                        insecure=args.insecure,
                        delay_ms=args.delay_ms,
                        max_retries=args.max_retries,
                        engine=args.engine,
                    )
                )

            (out_dir / "scraped_jobs.json").write_text(json.dumps(jobs, indent=2, ensure_ascii=False), encoding="utf-8")

            ranked = score_and_evaluate(profile, jobs)
            render_outputs(profile, ranked, out_dir)

        counts = {
            "total_jobs": len(ranked),
            "jd_verified": sum(1 for r in ranked if r.get("jd_verified")),
            "eligible": sum(1 for r in ranked if r.get("can_apply") == "ELIGIBLE"),
            "verify_jd": sum(1 for r in ranked if r.get("can_apply") == "VERIFY_JD"),
            "stretch": sum(1 for r in ranked if r.get("can_apply") == "STRETCH"),
        }
        manifest = {
            "schema_version": "1.1",
            "status": "ok",
            "engine": engine_used,
            "location": args.location,
            "queries": queries,
            "experience_years": profile["experience_years"],
            "counts": counts,
            "artifacts": {
                "profile": str(out_dir / "profile.json"),
                "scraped_jobs": str(out_dir / "scraped_jobs.json"),
                "ranked_jobs_json": str(out_dir / "ranked_jobs.json"),
                "ranked_jobs_md": str(out_dir / "ranked_jobs.md"),
                "dashboard_html": str(out_dir / "dashboard.html"),
                "run_manifest": str(out_dir / "run_manifest.json"),
            },
            "duration_ms": int((time.monotonic() - t0) * 1000),
        }
        (out_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        if args.json:
            print(json.dumps(manifest, indent=2, ensure_ascii=False))
        return 0
    except Exception as exc:
        return _emit_error(str(exc), args.json)


if __name__ == "__main__":
    raise SystemExit(main())
