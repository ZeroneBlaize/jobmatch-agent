#!/usr/bin/env python3
"""
Grill-Me Pre-Search Verification Gate for JobMatch Engine.
Confirms real parsed values from the candidate's resume (experience years, borderline/single-mention
skills, ATS warnings, target job queries, location/remote preference, and dealbreakers) before
launching live scraping — with an explicit --skip-grill option and non-blocking headless support.
"""

import argparse
import json
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from academic_work_profiler import merge_external_background_context


def build_grill_plan(
    profile: dict,
    location: str,
    queries: list[str],
    include_remote: bool = False,
) -> dict:
    """Build structured confirmation questions grounded in actual parsed resume facts."""
    facts = profile.get("verification_facts", {})
    ats = profile.get("ats_check", {})
    skills = list(profile.get("skills_flat", []))
    single_mentions = list(facts.get("single_mention_skills", []))
    borderline = list(facts.get("borderline_domains", {}).keys())

    questions = [
        {
            "id": "experience_years",
            "topic": "Verify post-degree paid experience years",
            "observed": {
                "experience_years": profile.get("experience_years", 0.5),
                "experience_source": profile.get("experience_source", "unknown"),
                "degrees": profile.get("degrees", []),
                "date_ranges": facts.get("date_ranges", []),
                "experience_signals": facts.get("experience_signals", []),
            },
            "prompt": (
                f"Parser inferred {profile.get('experience_years', 0.5)} yrs "
                f"({profile.get('experience_source', 'inferred')}). "
                "Enter exact post-degree paid years to confirm/correct, or keep default:"
            ),
            "default": profile.get("experience_years", 0.5),
        },
        {
            "id": "excluded_skills",
            "topic": "Confirm active skills vs weak/coursework mentions to exclude",
            "observed": {
                "skills_flat": skills,
                "single_mention_skills": single_mentions,
                "borderline_domains": borderline,
                "excluded_skills": profile.get("excluded_skills", []),
            },
            "prompt": (
                "Comma-separated skills from your resume that you only touched briefly "
                "and do NOT want to be scored/matched on (blank keeps all):"
            ),
            "default": profile.get("excluded_skills", []),
        },
        {
            "id": "ats_warnings",
            "topic": "Inspect ATS & text-layer warnings on resume",
            "observed": {
                "has_email": ats.get("has_email", False),
                "has_phone": ats.get("has_phone", False),
                "pages": ats.get("pages", 1),
                "warnings": ats.get("warnings", []),
            },
            "prompt": "Confirm you reviewed the ATS warnings above before applying (yes/no):",
            "default": True,
        },
        {
            "id": "queries",
            "topic": "Confirm target job titles to scrape",
            "observed": {"suggested_queries": queries},
            "prompt": "Comma-separated job titles to search (Enter keeps suggested queries):",
            "default": queries,
        },
        {
            "id": "location_and_remote",
            "topic": "Confirm location & remote jobs preference",
            "observed": {"location": location, "include_remote": include_remote},
            "prompt": "Target location and whether to include worldwide remote openings:",
            "default": {"location": location, "include_remote": include_remote},
        },
        {
            "id": "dealbreakers",
            "topic": "Optional role/title keywords to flag as dealbreakers",
            "observed": {"dealbreakers": profile.get("dealbreakers", [])},
            "prompt": "Comma-separated keywords/titles to avoid (for example: sales,support,unpaid):",
            "default": profile.get("dealbreakers", []),
        },
        {
            "id": "background_and_electives",
            "topic": "Verify college/batch syllabus electives and work-domain context",
            "observed": {
                "education": (profile.get("background_profile") or {}).get("education", []),
                "elective_candidates": (profile.get("background_profile") or {}).get("elective_candidates", []),
                "employers": (profile.get("background_profile") or {}).get("employers", []),
                "background_suggested_queries": (profile.get("background_profile") or {}).get("background_suggested_queries", []),
            },
            "prompt": (
                "Comma-separated syllabus electives you actually completed (Enter keeps core batch subjects only):"
            ),
            "default": (profile.get("background_profile") or {}).get("confirmed_electives", []),
        },
    ]

    return {
        "resume_file": profile.get("resume_file", "resume"),
        "questions": questions,
    }


def apply_grill_answers(
    profile: dict,
    location: str,
    queries: list[str],
    answers: dict,
) -> tuple[dict, str, list[str], dict]:
    """Apply confirmed or edited Grill-Me answers cleanly to profile, location, and queries."""
    updated = json.loads(json.dumps(profile))
    next_location = location
    next_queries = list(queries)
    notes: list[str] = []

    if "experience_years" in answers and answers["experience_years"] is not None:
        exp = max(0.0, float(answers["experience_years"]))
        updated["experience_years"] = exp
        updated["experience_source"] = "grill_confirmed"
        updated["is_fresher_or_junior"] = exp <= 1.5
        notes.append(f"Confirmed experience_years={exp}")

    if "excluded_skills" in answers and answers["excluded_skills"] is not None:
        raw_excl = answers["excluded_skills"]
        if isinstance(raw_excl, str):
            excl_items = [x.strip().lower() for x in raw_excl.split(",") if x.strip()]
        else:
            excl_items = [str(x).strip().lower() for x in raw_excl if str(x).strip()]
        merged_excl = sorted(set(updated.get("excluded_skills", [])) | set(excl_items))
        updated["excluded_skills"] = merged_excl
        excl_set = set(merged_excl)
        updated["skills_flat"] = [s for s in updated.get("skills_flat", []) if s.lower() not in excl_set]
        next_domains = {}
        for dom, hits in updated.get("detected_domains", {}).items():
            kept = [h for h in hits if h.lower() not in excl_set]
            if kept:
                next_domains[dom] = kept
        updated["detected_domains"] = next_domains
        if merged_excl:
            notes.append(f"Excluded skills={merged_excl}")

    if "queries" in answers and answers["queries"]:
        raw_q = answers["queries"]
        if isinstance(raw_q, str):
            parsed_q = [q.strip() for q in raw_q.split(",") if q.strip()]
        else:
            parsed_q = [str(q).strip() for q in raw_q if str(q).strip()]
        if parsed_q:
            next_queries = list(dict.fromkeys(parsed_q))
            updated["suggested_queries"] = next_queries[:6]
            notes.append(f"Confirmed queries={next_queries}")

    if "location" in answers and str(answers["location"]).strip():
        next_location = str(answers["location"]).strip()
        notes.append(f"Confirmed location={next_location}")

    if "include_remote" in answers:
        updated["include_remote"] = bool(answers["include_remote"])
        notes.append(f"include_remote={updated['include_remote']}")

    if "dealbreakers" in answers and answers["dealbreakers"] is not None:
        raw_db = answers["dealbreakers"]
        if isinstance(raw_db, str):
            db_items = [d.strip().lower() for d in raw_db.split(",") if d.strip()]
        else:
            db_items = [str(d).strip().lower() for d in raw_db if str(d).strip()]
        updated["dealbreakers"] = list(dict.fromkeys(db_items))
        if db_items:
            notes.append(f"Dealbreakers={db_items}")

    if "confirmed_electives" in answers and answers["confirmed_electives"] is not None:
        raw_el = answers["confirmed_electives"]
        if isinstance(raw_el, str):
            el_items = [x.strip() for x in raw_el.split(",") if x.strip()]
        else:
            el_items = [str(x).strip() for x in raw_el if str(x).strip()]
        if el_items:
            updated["background_profile"] = merge_external_background_context(
                updated.get("background_profile") or {},
                {"confirmed_electives": el_items},
            )
            notes.append(f"Confirmed electives={el_items}")

    if isinstance(answers.get("background_context"), dict):
        updated["background_profile"] = merge_external_background_context(
            updated.get("background_profile") or {},
            answers["background_context"],
        )
        notes.append("Applied researched college/employer background context")

    summary = {
        "status": "confirmed",
        "changes": notes,
        "ats_acknowledged": bool(answers.get("ats_acknowledged", True)),
    }
    updated["grill_summary"] = summary
    return updated, next_location, next_queries, summary


def run_grill_me(
    profile: dict,
    location: str,
    queries: list[str],
    skip_grill: bool = False,
    force_interactive: bool = False,
    grill_answers: dict | None = None,
    include_remote: bool = False,
    input_fn=input,
    output_fn=print,
) -> tuple[dict, str, list[str], dict]:
    """Execute or cleanly skip the Grill-Me resume & criteria interrogation gate."""
    if skip_grill:
        summary = {"status": "skipped", "changes": [], "reason": "skip_flag"}
        out_profile = {**profile, "include_remote": include_remote, "grill_summary": summary}
        return out_profile, location, queries, summary

    if grill_answers is not None:
        return apply_grill_answers(profile, location, queries, grill_answers)

    is_tty = sys.stdin.isatty() and sys.stdout.isatty()
    if not force_interactive and not is_tty:
        summary = {"status": "auto-skipped-non-tty", "changes": [], "reason": "non_interactive_harness"}
        out_profile = {**profile, "include_remote": include_remote, "grill_summary": summary}
        return out_profile, location, queries, summary

    plan = build_grill_plan(profile, location, queries, include_remote=include_remote)
    facts = profile.get("verification_facts", {})
    ats = profile.get("ats_check", {})

    output_fn("\n=== JobMatch Grill-Me Check (Confirm Real Resume Facts Before Scraping) ===")
    output_fn(f"Resume           : {profile.get('resume_file')} ({profile.get('extractor')})")
    output_fn(f"Inferred Exp     : {profile.get('experience_years')} yrs ({profile.get('experience_source')})")
    if profile.get("degrees"):
        output_fn(f"Degrees          : {', '.join(profile['degrees'])}")
    if facts.get("date_ranges"):
        output_fn(f"Date Ranges      : {', '.join(facts['date_ranges'])}")
    if facts.get("experience_signals"):
        output_fn(f"Exp Evidence     : {facts['experience_signals'][0]}")
    output_fn(f"Active Skills    : {', '.join(profile.get('skills_flat', [])) or 'None detected'}")
    if facts.get("single_mention_skills"):
        output_fn(f"Single Mentions  : {', '.join(facts['single_mention_skills'])} (verify you know these!)")
    if ats.get("warnings"):
        output_fn("ATS Warnings     :")
        for w in ats["warnings"]:
            output_fn(f"  - {w}")
    output_fn(f"Target Queries   : {', '.join(queries)}")
    output_fn(f"Location         : {location}")

    choice = input_fn("\nPress [Enter] to review & confirm details, or type 's' to skip straight to scraping: ").strip().lower()
    if choice in ("s", "skip"):
        summary = {"status": "skipped", "changes": [], "reason": "user_skipped"}
        out_profile = {**profile, "include_remote": include_remote, "grill_summary": summary}
        return out_profile, location, queries, summary

    collected: dict = {"ats_acknowledged": True}
    exp_in = input_fn(f"1) Confirm post-degree paid years [{profile.get('experience_years')}]: ").strip()
    if exp_in:
        try:
            collected["experience_years"] = float(exp_in)
        except ValueError:
            output_fn("   [Warn] Invalid number; keeping inferred experience.")

    excl_in = input_fn("2) Any skills above you only briefly touched and want EXCLUDED? (comma-separated, Enter=none): ").strip()
    if excl_in:
        collected["excluded_skills"] = excl_in

    q_in = input_fn(f"3) Confirm target job titles [{', '.join(queries)}]: ").strip()
    if q_in:
        collected["queries"] = q_in

    loc_in = input_fn(f"4) Confirm location [{location}]: ").strip()
    if loc_in:
        collected["location"] = loc_in

    rem_in = input_fn(f"5) Also include live remote/worldwide openings? [{'Y/n' if include_remote else 'y/N'}]: ").strip().lower()
    if rem_in in ("y", "yes"):
        collected["include_remote"] = True
    elif rem_in in ("n", "no"):
        collected["include_remote"] = False
    else:
        collected["include_remote"] = include_remote

    db_in = input_fn("6) Optional dealbreaker words in job titles to flag/avoid (comma-separated, Enter=none): ").strip()
    if db_in:
        collected["dealbreakers"] = db_in

    return apply_grill_answers(profile, location, queries, collected)


def main() -> int:
    ap = argparse.ArgumentParser(description="Interactive or JSON Grill-Me confirmation gate")
    ap.add_argument("--profile", type=Path, required=True, help="Path to output/profile.json")
    ap.add_argument("--location", default="India", help="Target job location")
    ap.add_argument("--queries", default="", help="Optional comma-separated target queries")
    ap.add_argument("--skip-grill", action="store_true", help="Skip Grill-Me confirmation")
    ap.add_argument("--plan-json", action="store_true", help="Print structured Grill-Me plan JSON and exit")
    ap.add_argument("--answers-json", default="", help="JSON string or path containing confirmed answers")
    ap.add_argument("--out", type=Path, default=None, help="Where to save confirmed profile JSON (default: overwrite --profile)")
    args = ap.parse_args()

    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    queries = [q.strip() for q in args.queries.split(",") if q.strip()] if args.queries else profile.get("suggested_queries", [])

    if args.plan_json:
        print(json.dumps(build_grill_plan(profile, args.location, queries), indent=2, ensure_ascii=False))
        return 0

    parsed_answers = None
    if args.answers_json:
        cand = Path(args.answers_json)
        raw = cand.read_text(encoding="utf-8") if cand.exists() else args.answers_json
        parsed_answers = json.loads(raw)

    updated, next_loc, next_q, summary = run_grill_me(
        profile,
        args.location,
        queries,
        skip_grill=args.skip_grill,
        force_interactive=parsed_answers is None and not args.skip_grill,
        grill_answers=parsed_answers,
    )
    out_path = args.out or args.profile
    out_path.write_text(json.dumps(updated, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"grill_summary": summary, "location": next_loc, "queries": next_q}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
