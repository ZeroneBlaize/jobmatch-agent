#!/usr/bin/env python3
"""
Unified End-to-End Entrypoint for JobMatch Engine.
Usage:
  python tools/run_jobmatch.py --resume resume_drop/cv.pdf --location "India"
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

from resume_parser import parse_resume
from job_scraper import scrape_and_verify
from scorer_and_report import score_and_evaluate, render_outputs


def main():
    ap = argparse.ArgumentParser(description="JobMatch Engine — Resume to Live Ranked HTML")
    ap.add_argument("--resume", type=Path, required=True, help="Path to PDF or DOCX resume")
    ap.add_argument("--location", default="India", help="Target job location (default: India)")
    ap.add_argument("--queries", default="", help="Optional comma-separated role queries to override auto-suggestions")
    ap.add_argument("--exp-years", type=float, default=None, help="Override inferred experience years")
    ap.add_argument("--exclude", default="", help="Comma-separated skills to treat as absent/excluded")
    ap.add_argument("--max-per-query", type=int, default=8, help="Max postings scraped per query")
    ap.add_argument("--delay-ms", type=int, default=2200, help="Polite delay between page fetches (ms)")
    ap.add_argument("--max-retries", type=int, default=2, help="Max retries on 429/5xx responses")
    ap.add_argument("--insecure", action="store_true", help="Disable TLS cert check (corporate proxies only)")
    ap.add_argument("--out-dir", type=Path, default=Path("output"), help="Output directory")
    args = ap.parse_args()

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    excl = [x.strip() for x in args.exclude.split(",") if x.strip()]
    profile = parse_resume(args.resume, explicit_years=args.exp_years, excluded_skills=excl)
    (out_dir / "profile.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")

    queries = [q.strip() for q in args.queries.split(",") if q.strip()] if args.queries else profile["suggested_queries"]
    print(f"[✓] Profile loaded ({profile['experience_years']} yrs) -> Target Queries: {queries}")

    jobs = asyncio.run(
        scrape_and_verify(
            profile,
            queries,
            args.location,
            args.max_per_query,
            insecure=args.insecure,
            delay_ms=args.delay_ms,
            max_retries=args.max_retries,
        )
    )
    (out_dir / "scraped_jobs.json").write_text(json.dumps(jobs, indent=2, ensure_ascii=False), encoding="utf-8")

    ranked = score_and_evaluate(profile, jobs)
    render_outputs(profile, ranked, out_dir)


if __name__ == "__main__":
    main()
