#!/usr/bin/env python3
"""
Unified End-to-End Entrypoint, Grill-Me Gate, Trace Logger, and Harness Runner for JobMatch Engine.
Usage:
  python tools/run_jobmatch.py --doctor --json
  python tools/run_jobmatch.py --eval --json
  python tools/run_jobmatch.py --resume resume_drop/cv.pdf --location "India"
  python tools/run_jobmatch.py --resume resume_drop/cv.pdf --skip-grill --json
"""

import os

os.environ.setdefault("SCRAPLING_INTERNAL_REQUESTS", "0")

import argparse
import asyncio
import contextlib
import importlib
import importlib.util
import json
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

from grill_me import apply_grill_answers, run_grill_me
from job_scraper import (
    SUPPORTED_ENGINES,
    SUPPORTED_SOURCES,
    load_jobs_from_html_dir,
    parse_remotive_jobs,
    scrape_and_verify,
)
from resume_parser import parse_resume
from scorer_and_report import render_outputs, score_and_evaluate
from skills_manager import ensure_skills, inspect_skills_state


def _append_trace(trace_path: Path, event: str, payload: dict) -> None:
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "event": event,
        **payload,
    }
    with trace_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_doctor(check_skill_updates: bool = False) -> dict:
    """Verify Python environment, Scrapling fetchers, parsers, skill backups, and security guards."""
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
                fetchers_mod = importlib.import_module("scrapling.fetchers")
                if not hasattr(fetchers_mod, "FetcherSession"):
                    raise ImportError("scrapling.fetchers.FetcherSession unavailable")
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

    skill_state = inspect_skills_state(TOOLS_DIR.parent, check_remote=check_skill_updates)
    checks["upstream_skills"] = {
        "ok": bool(skill_state["installed_count"] > 0 or skill_state["backup_ready"]),
        "installed_count": skill_state["installed_count"],
        "total_locked": skill_state["total_locked"],
        "backup_ready": skill_state["backup_ready"],
        "missing": skill_state["missing"],
        "using_backup": skill_state["using_backup"],
        "updates_available": skill_state["updates_available"],
        "update_prompt": skill_state["update_prompt"],
        "description": "Upstream skills via skills-lock.json with local offline backup fallback",
    }

    return {
        "schema_version": "1.2",
        "status": "ok" if not missing_required and internal_ip_guard else "error",
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "missing_required": missing_required,
        "checks": checks,
    }


def run_eval_harness() -> dict:
    """Run deterministic offline end-to-end eval assertions across parser, grill-me, Scrapling, and scorer."""
    t0 = time.monotonic()
    cases: list[dict] = []

    with tempfile.TemporaryDirectory(prefix="jobmatch-eval-") as tmp:
        tmp_path = Path(tmp)
        cv = tmp_path / "eval_candidate.docx"
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>M.Sc Geoinformatics 2024\u20132026 | Skills: Python, QGIS, ArcGIS</w:t></w:r></w:p></w:body></w:document>"
        )
        hdr_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:p><w:r><w:t>eval.person@example.org | +91 9876543210</w:t></w:r></w:p></w:hdr>"
        )
        with zipfile.ZipFile(cv, "w") as zf:
            zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
            zf.writestr("word/header1.xml", hdr_xml.encode("utf-8"))

        profile = parse_resume(cv)
        cases.append({
            "name": "resume_pii_and_header_ats",
            "ok": (
                profile["ats_check"]["has_email"] is True
                and profile["ats_check"]["has_phone"] is True
                and "eval.person@example.org" not in json.dumps(profile)
            ),
        })

        grilled, loc, queries, _ = apply_grill_answers(
            profile,
            "India",
            profile["suggested_queries"],
            {"experience_years": 0.5, "dealbreakers": "sales"},
        )
        cases.append({
            "name": "grill_me_confirmation",
            "ok": grilled["experience_source"] == "grill_confirmed" and loc == "India" and len(queries) > 0,
        })

        fixtures = tmp_path / "fixtures"
        fixtures.mkdir()
        (fixtures / "search_1.html").write_text(
            '<div class="base-card"><a class="base-card__full-link" href="https://example.com/j/1">a</a>'
            '<h3 class="base-search-card__title">Junior GIS Analyst</h3>'
            '<h4 class="base-search-card__subtitle">OpenMap</h4>'
            '<span class="job-search-card__location">Bengaluru</span></div>'
            '<div class="base-card"><a class="base-card__full-link" href="https://example.com/j/2">b</a>'
            '<h3 class="base-search-card__title">GIS Analyst</h3>'
            '<h4 class="base-search-card__subtitle">ExperiencedCo</h4>'
            '<span class="job-search-card__location">Bengaluru</span></div>',
            encoding="utf-8",
        )
        (fixtures / "job_1.html").write_text(
            '<div class="show-more-less-html__markup">0-1 year fresher GIS role using Python, QGIS, Docker, and SQL.</div>',
            encoding="utf-8",
        )
        (fixtures / "job_2.html").write_text(
            '<div class="show-more-less-html__markup">Requires 2+ years of backend GIS experience in PostGIS and Docker.</div>',
            encoding="utf-8",
        )

        jobs = load_jobs_from_html_dir(fixtures, grilled, queries, loc, 5)
        remotive_mock = json.dumps({
            "jobs": [{
                "title": "Remote GIS Python Analyst",
                "company_name": "ClimateOpen",
                "candidate_required_location": "Worldwide",
                "url": "https://example.com/r/3",
                "publication_date": "2026-12-10",
                "description": "<p>0-1 year entry level Python and PostgreSQL GIS opportunity.</p>",
            }]
        })
        jobs.extend(parse_remotive_jobs(remotive_mock, queries[0], loc, True, 3))

        ranked = score_and_evaluate(grilled, jobs)
        out_dir = tmp_path / "out"
        with contextlib.redirect_stdout(sys.stderr):
            upgrades = render_outputs(grilled, ranked, out_dir)

        by_co = {r["company"]: r for r in ranked}
        cases.append({
            "name": "experience_gate_fresher_vs_2yr",
            "ok": (
                by_co["OpenMap"]["can_apply"] == "ELIGIBLE"
                and by_co["ClimateOpen"]["can_apply"] == "ELIGIBLE"
                and by_co["ExperiencedCo"]["can_apply"] == "STRETCH"
            ),
        })
        missing_names = [m["skill"] for m in upgrades["missing_skills_ranked"]]
        cases.append({
            "name": "skill_upgrade_advisor_and_exports",
            "ok": (
                "docker" in missing_names
                and (out_dir / "dashboard.html").exists()
                and (out_dir / "resume_suggestions.md").exists()
                and (out_dir / "applications.csv").exists()
            ),
        })

    passed = sum(1 for c in cases if c["ok"])
    return {
        "schema_version": "1.2",
        "status": "ok" if passed == len(cases) else "error",
        "passed": passed,
        "total": len(cases),
        "cases": cases,
        "duration_ms": int((time.monotonic() - t0) * 1000),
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
    ap.add_argument("--check-skill-updates", action="store_true", help="Check upstream skills-lock.json for newer commits and prompt before updating")
    ap.add_argument("--eval", action="store_true", help="Run deterministic offline end-to-end harness evaluation suite")
    ap.add_argument("--resume", type=Path, default=None, help="Path to PDF or DOCX resume")
    ap.add_argument("--location", default="India", help="Target job location (default: India)")
    ap.add_argument("--queries", default="", help="Optional comma-separated role queries to override auto-suggestions")
    ap.add_argument("--exp-years", type=float, default=None, help="Override inferred experience years")
    ap.add_argument("--exclude", default="", help="Comma-separated skills to treat as absent/excluded")
    ap.add_argument("--max-per-query", type=int, default=8, help="Max postings scraped per query")
    ap.add_argument("--delay-ms", type=int, default=2200, help="Polite delay between page fetches (ms)")
    ap.add_argument("--max-retries", type=int, default=2, help="Max retries on 429/5xx responses")
    ap.add_argument("--engine", choices=SUPPORTED_ENGINES, default="auto", help="Scraper backend (default: auto)")
    ap.add_argument("--sources", choices=SUPPORTED_SOURCES, default="auto", help="Job sources (default: auto)")
    ap.add_argument("--from-html-dir", type=Path, default=None, help="Offline HTML directory for deterministic harness tests")
    ap.add_argument("--grill", action="store_true", help="Force interactive Grill-Me resume & criteria check before scraping")
    ap.add_argument("--skip-grill", action="store_true", help="Skip Grill-Me confirmation step and run directly")
    ap.add_argument("--grill-answers", default="", help="JSON string or file with pre-confirmed Grill-Me answers")
    ap.add_argument("--background-context", default="", help="Optional JSON string or file with researched college syllabus and employer domain details")
    ap.add_argument("--include-remote", action="store_true", help="Also include worldwide remote openings")
    ap.add_argument("--insecure", action="store_true", help="Disable TLS cert check (corporate proxies only)")
    ap.add_argument("--out-dir", type=Path, default=Path("output"), help="Output directory")
    ap.add_argument("--json", action="store_true", help="Print machine-readable JSON manifest summary to stdout")
    args = ap.parse_args()

    if args.doctor:
        report = run_doctor(check_skill_updates=args.check_skill_updates)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"[{'OK' if report['status'] == 'ok' else 'ERR'}] JobMatch Harness Doctor (Python {report['python']})")
            for name, item in report["checks"].items():
                print(f"  - {name}: {'ok' if item.get('ok') else 'missing/warning'} ({item.get('description')})")
            prompt = report["checks"].get("upstream_skills", {}).get("update_prompt")
            if prompt:
                print(f"  [Skills Notice] {prompt}")
        return 0 if report["status"] == "ok" else 1

    if args.check_skill_updates and args.resume is None and not args.eval:
        skill_report = ensure_skills(
            TOOLS_DIR.parent,
            check_remote=True,
            auto_update=False,
            interactive=not args.json,
        )
        if args.json:
            print(json.dumps(skill_report, indent=2))
        else:
            print(
                f"[Skills] Installed: {skill_report['installed_count']}/{skill_report['total_locked']} "
                f"| Backup Ready: {skill_report['backup_ready']}"
            )
            if skill_report.get("update_prompt"):
                print(f"[Notice] {skill_report['update_prompt']}")
        return 0

    if args.eval:
        eval_report = run_eval_harness()
        if args.json:
            print(json.dumps(eval_report, indent=2))
        else:
            print(f"[{'OK' if eval_report['status'] == 'ok' else 'ERR'}] Eval Harness: {eval_report['passed']}/{eval_report['total']} passed ({eval_report['duration_ms']}ms)")
            for c in eval_report["cases"]:
                print(f"  - {c['name']}: {'PASS' if c['ok'] else 'FAIL'}")
        return 0 if eval_report["status"] == "ok" else 1

    if args.resume is None:
        return _emit_error("--resume is required unless --doctor or --eval is set.", args.json)

    t0 = time.monotonic()
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    trace_path = out_dir / "trace.jsonl"
    trace_path.write_text("", encoding="utf-8")

    try:
        _append_trace(trace_path, "run_start", {"resume": args.resume.name, "location": args.location})

        parsed_bg_context = None
        if args.background_context:
            bg_cand = Path(args.background_context)
            raw_bg = bg_cand.read_text(encoding="utf-8") if bg_cand.exists() else args.background_context
            parsed_bg_context = json.loads(raw_bg)

        excl = [x.strip() for x in args.exclude.split(",") if x.strip()]
        profile = parse_resume(
            args.resume,
            explicit_years=args.exp_years,
            excluded_skills=excl,
            background_context=parsed_bg_context,
        )
        initial_queries = [q.strip() for q in args.queries.split(",") if q.strip()] if args.queries else profile["suggested_queries"]
        if not initial_queries:
            return _emit_error("No target search queries inferred or supplied. Pass --queries.", args.json)

        _append_trace(
            trace_path,
            "resume_parsed",
            {
                "experience_years": profile["experience_years"],
                "skills_count": len(profile["skills_flat"]),
                "queries": initial_queries,
                "ats_warnings": len(profile["ats_check"]["warnings"]),
            },
        )

        parsed_grill_answers = None
        if args.grill_answers:
            cand = Path(args.grill_answers)
            raw_ans = cand.read_text(encoding="utf-8") if cand.exists() else args.grill_answers
            parsed_grill_answers = json.loads(raw_ans)

        profile, active_location, active_queries, grill_summary = run_grill_me(
            profile,
            args.location,
            initial_queries,
            skip_grill=args.skip_grill,
            force_interactive=args.grill,
            grill_answers=parsed_grill_answers,
            include_remote=args.include_remote,
        )
        (out_dir / "profile.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
        (out_dir / "grill_summary.json").write_text(json.dumps(grill_summary, indent=2, ensure_ascii=False), encoding="utf-8")
        _append_trace(trace_path, "grill_me", {"status": grill_summary["status"], "queries": active_queries, "location": active_location})

        if not args.json:
            print(f"[OK] Profile ready ({profile['experience_years']} yrs, grill={grill_summary['status']}) -> Queries: {active_queries}")

        log_stream = contextlib.redirect_stdout(sys.stderr) if args.json else contextlib.nullcontext()
        with log_stream:
            if args.from_html_dir is not None:
                engine_used = "offline-html"
                jobs = load_jobs_from_html_dir(
                    args.from_html_dir,
                    profile,
                    active_queries,
                    active_location,
                    max(1, args.max_per_query),
                )
            else:
                engine_used = f"scrapling-{args.engine}" if args.engine != "playwright" else "playwright"
                jobs = asyncio.run(
                    scrape_and_verify(
                        profile,
                        active_queries,
                        active_location,
                        args.max_per_query,
                        insecure=args.insecure,
                        delay_ms=args.delay_ms,
                        max_retries=args.max_retries,
                        engine=args.engine,
                        sources=args.sources,
                    )
                )

            _append_trace(trace_path, "jobs_fetched", {"engine": engine_used, "sources": args.sources, "count": len(jobs)})
            (out_dir / "scraped_jobs.json").write_text(json.dumps(jobs, indent=2, ensure_ascii=False), encoding="utf-8")

            ranked = score_and_evaluate(profile, jobs)
            skill_upgrades = render_outputs(profile, ranked, out_dir)
            _append_trace(
                trace_path,
                "scored_and_reported",
                {
                    "ranked_count": len(ranked),
                    "missing_skills_count": len(skill_upgrades["missing_skills_ranked"]),
                },
            )

        counts = {
            "total_jobs": len(ranked),
            "jd_verified": sum(1 for r in ranked if r.get("jd_verified")),
            "eligible": sum(1 for r in ranked if r.get("can_apply") == "ELIGIBLE"),
            "verify_jd": sum(1 for r in ranked if r.get("can_apply") == "VERIFY_JD"),
            "stretch": sum(1 for r in ranked if r.get("can_apply") == "STRETCH"),
            "not_a_fit": sum(1 for r in ranked if r.get("can_apply") == "NOT_A_FIT"),
            "strong_fit": sum(1 for r in ranked if r.get("fit_verdict") == "STRONG_FIT"),
            "curriculum_fit": sum(1 for r in ranked if r.get("fit_verdict") == "CURRICULUM_FIT"),
        }
        manifest = {
            "schema_version": "1.3",
            "status": "ok",
            "engine": engine_used,
            "sources": args.sources,
            "location": active_location,
            "queries": active_queries,
            "experience_years": profile["experience_years"],
            "background_profile": profile.get("background_profile", {}),
            "grill_summary": grill_summary,
            "counts": counts,
            "skill_upgrades": skill_upgrades,
            "artifacts": {
                "profile": str(out_dir / "profile.json"),
                "grill_summary": str(out_dir / "grill_summary.json"),
                "scraped_jobs": str(out_dir / "scraped_jobs.json"),
                "ranked_jobs_json": str(out_dir / "ranked_jobs.json"),
                "ranked_jobs_md": str(out_dir / "ranked_jobs.md"),
                "resume_suggestions_md": str(out_dir / "resume_suggestions.md"),
                "applications_csv": str(out_dir / "applications.csv"),
                "dashboard_html": str(out_dir / "dashboard.html"),
                "trace_jsonl": str(trace_path),
                "run_manifest": str(out_dir / "run_manifest.json"),
            },
            "duration_ms": int((time.monotonic() - t0) * 1000),
        }
        (out_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        _append_trace(trace_path, "run_complete", {"duration_ms": manifest["duration_ms"], "counts": counts})
        if args.json:
            print(json.dumps(manifest, indent=2, ensure_ascii=False))
        return 0
    except Exception as exc:
        _append_trace(trace_path, "run_error", {"error": str(exc)})
        return _emit_error(str(exc), args.json)


if __name__ == "__main__":
    raise SystemExit(main())
