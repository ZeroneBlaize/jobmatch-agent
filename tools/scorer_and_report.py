#!/usr/bin/env python3
"""
Experience Gatekeeper, Fit Scorer, Skills & Resume Upgrade Advisor,
Interactive HTML Dashboard (with local Application Tracker), and CSV/Markdown Exporter.
"""

import argparse
import csv
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote_plus, urlparse

_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from academic_work_profiler import evaluate_background_fit
from humanizer import audit_and_humanize, humanize_text

SENIOR_TITLE_RE = re.compile(
    r"\b(?:senior|sr\.?|lead|principal|manager|director|architect|staff|vp)\b",
    re.IGNORECASE,
)

INDUSTRY_SKILL_WATCH = (
    "python", "sql", "postgresql", "postgis", "docker", "kubernetes",
    "aws", "azure", "gcp", "terraform", "linux", "git", "ci/cd",
    "fastapi", "django", "flask", "react", "typescript", "node",
    "spark", "airflow", "power bi", "tableau", "excel", "r",
    "pytorch", "tensorflow", "scikit-learn", "llm", "nlp",
    "qgis", "arcgis", "gdal", "rasterio", "geopandas",
    "google earth engine", "lidar", "sar", "hec-ras", "xarray", "netcdf", "autocad",
)


def has_token(text: str, tok: str) -> bool:
    t = tok.strip().lower()
    if not t:
        return False
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", text.lower()))


def safe_http_url(url: str) -> str:
    """Allow only http(s) URLs to prevent javascript:/data: link injection."""
    p = urlparse((url or "").strip())
    if p.scheme.lower() in ("http", "https") and p.netloc:
        return url.strip()
    return "#"


def md_cell(val: object) -> str:
    """Escape pipe and control characters for safe Markdown table cells."""
    text = " ".join(str(val or "").split())
    return text.replace("|", "\\|").replace("[", "\\[").replace("]", "\\]")


def csv_cell(val: object) -> str:
    """Neutralize spreadsheet formula injection (=, +, -, @, tab, CR) cleanly."""
    text = " ".join(str(val or "").split())
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def build_startup_portal_links(profile: dict) -> list[dict]:
    """Generate safe, pre-filtered links for top-ranked startup & FMHY career portals."""
    queries = profile.get("suggested_queries") or []
    lead_q = str(queries[0] if queries else "software engineer").strip()
    enc = quote_plus(lead_q)
    return [
        {
            "name": "Wellfound (AngelList)",
            "focus": "Seed to unicorn startups, upfront equity & salary",
            "url": safe_http_url(f"https://wellfound.com/jobs?query={enc}"),
        },
        {
            "name": "YC Work at a Startup",
            "focus": "Y Combinator backed early-stage startups",
            "url": safe_http_url(f"https://www.workatastartup.com/jobs?query={enc}"),
        },
        {
            "name": "Himalayas",
            "focus": "Curated remote startups & public tech stacks",
            "url": safe_http_url(f"https://himalayas.app/jobs?q={enc}"),
        },
        {
            "name": "HiringCafe",
            "focus": "Direct ATS company career pages (FMHY pick)",
            "url": safe_http_url("https://hiring.cafe/"),
        },
    ]


def analyze_resume_skill_upgrades(profile: dict, jobs: list[dict]) -> dict:
    """Analyze verified JDs and candidate skills to produce grounded resume & skill recommendations."""
    cand_skills = {s.lower() for s in profile.get("skills_flat", [])}
    excluded = {e.lower() for e in profile.get("excluded_skills", [])}
    domains = list(profile.get("detected_domains", {}).keys())

    verified_pool = [j for j in jobs if j.get("jd_verified")]
    analysis_pool = verified_pool if verified_pool else list(jobs)
    total_jds = len(analysis_pool)

    missing_counts: dict[str, dict] = {}
    matched_counts: dict[str, int] = {}

    for j in analysis_pool:
        combo = f"{j.get('title', '')} {j.get('jd_text', '')}".lower()
        title = str(j.get("title") or "Role")
        for skill in INDUSTRY_SKILL_WATCH:
            if not has_token(combo, skill):
                continue
            if skill in cand_skills:
                matched_counts[skill] = matched_counts.get(skill, 0) + 1
            else:
                entry = missing_counts.setdefault(
                    skill,
                    {"count": 0, "roles": []},
                )
                entry["count"] += 1
                if title not in entry["roles"] and len(entry["roles"]) < 3:
                    entry["roles"].append(title)

    missing_ranked = []
    for skill, info in sorted(missing_counts.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        cnt = info["count"]
        pct = round((cnt / total_jds) * 100) if total_jds else 0
        was_excluded = skill in excluded
        priority = "High" if (cnt >= 2 or pct >= 40) else "Medium"
        if was_excluded:
            advice = (
                f"Appeared in {cnt}/{total_jds} JDs, currently marked excluded by you. "
                "Keep excluded unless you build hands-on project proof first."
            )
        else:
            advice = (
                f"Requested in {cnt}/{total_jds} JDs ({pct}%). "
                f"If you used {skill} in coursework or projects, add explicit evidence bullets; "
                f"otherwise build a focused 1-weekend sample before applying."
            )
        missing_ranked.append({
            "skill": skill,
            "demand_count": cnt,
            "total_jds": total_jds,
            "demand_pct": pct,
            "priority": priority,
            "was_excluded": was_excluded,
            "sample_roles": info["roles"],
            "advice": humanize_text(advice),
        })

    top_matched = [
        {"skill": skill, "matched_jds": cnt, "total_jds": total_jds}
        for skill, cnt in sorted(matched_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
    ]

    ats_fixes = list(profile.get("ats_check", {}).get("warnings", []))
    framing_tips: list[str] = []
    if top_matched:
        strong_names = ", ".join(m["skill"] for m in top_matched[:4])
        framing_tips.append(
            f"Lead your top summary and skills section with {strong_names}, since those tools matched the most verified JDs."
        )
    if missing_ranked:
        top_gaps = ", ".join(m["skill"] for m in missing_ranked[:3] if not m["was_excluded"])
        if top_gaps:
            framing_tips.append(
                f"Biggest skill gaps across target JDs: {top_gaps}. Add honest project details where true, or pick one for your next weekend build."
            )
    if domains:
        framing_tips.append(
            f"Ground your bullet points in concrete numbers (dataset size, accuracy, runtime speedup, and tools) for {', '.join(domains[:3])}."
        )
    if not ats_fixes:
        framing_tips.append("ATS text check passed cleanly with contact text extracted and standard ASCII date dashes.")

    framing_tips = [humanize_text(t) for t in framing_tips]
    tonality_audit = audit_and_humanize(" ".join(framing_tips))

    return {
        "analyzed_jds": total_jds,
        "using_verified_jds": bool(verified_pool),
        "top_matched_skills": top_matched,
        "missing_skills_ranked": missing_ranked[:10],
        "ats_fixes": ats_fixes,
        "bullet_framing_tips": framing_tips,
        "humanizer_verdict": tonality_audit["verdict"],
        "humanizer_score": tonality_audit["score"],
    }


def score_and_evaluate(profile: dict, jobs: list[dict]) -> list[dict]:
    cand_years = float(profile.get("experience_years", 0.5))
    cand_skills = [s.lower() for s in profile.get("skills_flat", [])]
    excluded = [e.lower() for e in profile.get("excluded_skills", [])]
    dealbreakers = [d.lower() for d in profile.get("dealbreakers", [])]
    cand_domains = [d.lower() for d in profile.get("detected_domains", {}).keys()]

    evaluated = []
    for j in jobs:
        title_l = str(j.get("title", "")).lower()
        jd_l = str(j.get("jd_text", "")).lower()
        combo_l = f"{title_l} {jd_l}"
        jd_verified = bool(j.get("jd_verified", False))
        min_yr = j.get("jd_min_years")

        # 1. Experience Gate & Dealbreaker Check ("Can You Apply?")
        has_senior_title = bool(SENIOR_TITLE_RE.search(title_l))
        title_yr_match = re.search(
            r"\b(\d{1,2})\s*(?:-|to|\+)?\s*\d{0,2}\s*\+?\s*(?:years?|yrs?)\b",
            title_l,
        )
        if min_yr is None and title_yr_match:
            min_yr = int(title_yr_match.group(1))

        hit_dealbreakers = [
            d for d in dealbreakers
            if has_token(f"{title_l} {str(j.get('company', '')).lower()}", d)
        ]

        if hit_dealbreakers:
            can_apply = "STRETCH"
            apply_reason = f"Matches dealbreaker filter: {', '.join(hit_dealbreakers)}"
        elif has_senior_title:
            can_apply = "STRETCH"
            apply_reason = "Title indicates Senior/Lead/Manager level"
        elif min_yr is not None and min_yr > cand_years + 1.0:
            can_apply = "STRETCH"
            apply_reason = j.get("exp_note") or f"Requires {min_yr}+ years"
            if apply_reason == "Years Not Explicitly Stated":
                apply_reason = f"Title specifies {min_yr}+ years"
        elif jd_verified and min_yr is not None:
            can_apply = "ELIGIBLE"
            apply_reason = j.get("exp_note") or "Matches your experience level"
        elif jd_verified:
            can_apply = "ELIGIBLE"
            apply_reason = "No multi-year gate found in verified JD"
        else:
            can_apply = "VERIFY_JD"
            apply_reason = j.get("exp_note") or "General description used - verify years on link"

        # 2. Skill Overlap ("Why You Are Good"), Background/Syllabus Fit & Honest Gaps
        matched_skills = [s for s in cand_skills if has_token(combo_l, s)]
        if not matched_skills:
            matched_skills = [
                d for d in cand_domains
                if any(has_token(combo_l, tok) for tok in d.split() if len(tok) > 3)
            ]

        fit_info = evaluate_background_fit(profile, j, matched_skills, can_apply)
        matched_syllabus = fit_info.get("matched_syllabus", [])
        matched_work = fit_info.get("matched_work_context", [])
        fit_verdict = fit_info.get("fit_verdict", "PARTIAL_FIT")
        fit_reason = fit_info.get("fit_reason", "")

        if fit_verdict == "NOT_A_FIT" and not hit_dealbreakers:
            can_apply = "NOT_A_FIT"
            apply_reason = fit_reason

        hit_excluded = [e for e in excluded if has_token(combo_l, e)]
        missing_in_jd = [
            t for t in INDUSTRY_SKILL_WATCH
            if has_token(jd_l, t) and t not in cand_skills
        ]

        # 3. Weighted Fit Score (0-100)
        bg_bonus = min(14, (len(matched_syllabus) + len(matched_work)) * 4)
        skill_score = min(98, 52 + len(matched_skills) * 10 + bg_bonus)
        if hit_excluded:
            skill_score = max(25, skill_score - 30)

        if can_apply == "NOT_A_FIT":
            exp_score = 20
        elif can_apply == "STRETCH":
            exp_score = 32
        elif can_apply == "ELIGIBLE":
            exp_score = 90 if "confirmed" in str(apply_reason).lower() else 80
        else:
            exp_score = 70

        query_words = [w for w in str(j.get("query", "")).lower().split() if len(w) > 2]
        domain_score = 90 if any(w in title_l for w in query_words) else 72
        loc_score = 85

        overall = round(0.40 * skill_score + 0.30 * exp_score + 0.20 * domain_score + 0.10 * loc_score)
        if hit_dealbreakers or can_apply == "NOT_A_FIT":
            overall = min(overall, 35)

        why_good = []
        if matched_skills:
            why_good.append(f"Matched skills/tools: {', '.join(matched_skills[:8])}")
        if matched_syllabus:
            why_good.append(f"Batch-syllabus fit: {', '.join(matched_syllabus[:5])}")
        if matched_work:
            why_good.append(f"Work/project context fit: {', '.join(matched_work[:5])}")
        if j.get("query"):
            why_good.append(f"Aligns directly with target role '{j['query']}' inferred from your resume")
        if can_apply == "ELIGIBLE":
            why_good.append(f"Experience check passed ({apply_reason})")
        if not jd_verified:
            why_good.append("Matched via general role profile (JD body rate-limited)")

        gaps = []
        if hit_dealbreakers:
            gaps.append(f"Flagged by your Grill-Me dealbreaker: {', '.join(hit_dealbreakers)}")
        if can_apply == "NOT_A_FIT":
            gaps.append(f"Background fit check: {fit_reason}")
        if can_apply == "STRETCH" and not hit_dealbreakers:
            gaps.append(f"Experience mismatch: {apply_reason}")
        if hit_excluded:
            gaps.append(f"Requires excluded skills: {', '.join(hit_excluded)}")
        if missing_in_jd:
            gaps.append(f"JD mentions tools absent on resume: {', '.join(missing_in_jd[:5])}")
        if not jd_verified:
            gaps.append("Full JD could not be parsed; check exact requirements before applying")
        if not gaps:
            gaps.append("No major blockers detected; tailor keywords before submitting")

        evaluated.append({
            **j,
            "url": safe_http_url(j.get("url", "")),
            "score": overall,
            "can_apply": can_apply,
            "fit_verdict": fit_verdict,
            "fit_reason": fit_reason,
            "apply_reason": apply_reason,
            "matched_skills": matched_skills,
            "matched_syllabus": matched_syllabus,
            "matched_work_context": matched_work,
            "missing_skills": missing_in_jd[:8],
            "why_good": why_good,
            "gaps": gaps,
        })

    order = {"ELIGIBLE": 0, "VERIFY_JD": 1, "STRETCH": 2, "NOT_A_FIT": 3}
    evaluated.sort(key=lambda x: (order.get(x["can_apply"], 4), -x["score"]))
    return evaluated


def render_outputs(profile: dict, ranked: list[dict], out_dir: Path) -> dict:
    """Render ranked JSON, Markdown, CSV tracker, Resume Upgrade Suggestions, and interactive HTML dashboard."""
    out_dir.mkdir(parents=True, exist_ok=True)
    sanitized_ranked = [{**r, "url": safe_http_url(r.get("url", ""))} for r in ranked]
    (out_dir / "ranked_jobs.json").write_text(
        json.dumps(sanitized_ranked, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    skill_upgrades = analyze_resume_skill_upgrades(profile, sanitized_ranked)
    eligible_cnt = sum(1 for r in sanitized_ranked if r["can_apply"] == "ELIGIBLE")
    verify_cnt = sum(1 for r in sanitized_ranked if r["can_apply"] == "VERIFY_JD")
    stretch_cnt = sum(1 for r in sanitized_ranked if r["can_apply"] == "STRETCH")
    not_fit_cnt = sum(1 for r in sanitized_ranked if r["can_apply"] == "NOT_A_FIT")
    bg_prof = profile.get("background_profile") or {}

    resume_name = Path(profile["resume_file"]).name
    domains_str = ", ".join(profile.get("detected_domains", {}).keys())

    # 1. CSV Application Tracker Export (formula-injection safe)
    csv_path = out_dir / "applications.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Score", "Can Apply", "Fit Verdict", "Source", "Role", "Company", "Location", "Matched Skills", "Syllabus & Work Fit", "Gaps", "Apply URL", "Status"])
        for r in sanitized_ranked:
            bg_hits = list(r.get("matched_syllabus", [])[:4]) + list(r.get("matched_work_context", [])[:4])
            writer.writerow([
                r["score"],
                csv_cell(r["can_apply"]),
                csv_cell(r.get("fit_verdict", "")),
                csv_cell(r.get("source", "linkedin")),
                csv_cell(r["title"]),
                csv_cell(r["company"]),
                csv_cell(r["location"]),
                csv_cell(", ".join(r.get("matched_skills", [])[:6])),
                csv_cell(", ".join(dict.fromkeys(bg_hits))[:140]),
                csv_cell("; ".join(r.get("gaps", [])[:2])),
                csv_cell(r["url"]),
                "Saved",
            ])

    # 2. Standalone Resume & Skill Suggestions Report
    sug_lines = [
        "# Skills & Resume Upgrade Suggestions",
        "",
        f"- **Resume:** `{md_cell(resume_name)}` ({profile['experience_years']} yrs)",
        f"- **JDs Analyzed:** {skill_upgrades['analyzed_jds']}",
        "",
        "## Strongest Overlapping Skills (Keep Near Top)",
    ]
    if skill_upgrades["top_matched_skills"]:
        for m in skill_upgrades["top_matched_skills"]:
            sug_lines.append(f"- **{md_cell(m['skill'])}**: matched in {m['matched_jds']}/{m['total_jds']} analyzed JDs")
    else:
        sug_lines.append("- Add explicit skill keywords from your target roles where you have real experience.")

    sug_lines.extend(["", "## Missing In-Demand Skills Across Target JDs"])
    if skill_upgrades["missing_skills_ranked"]:
        sug_lines.append("| Priority | Skill | Demand | Sample Roles | Honest Action |")
        sug_lines.append("| :--- | :--- | :--- | :--- | :--- |")
        for m in skill_upgrades["missing_skills_ranked"]:
            roles_txt = ", ".join(m["sample_roles"])
            sug_lines.append(
                f"| `{m['priority']}` | **{md_cell(m['skill'])}** | {m['demand_count']}/{m['total_jds']} ({m['demand_pct']}%) | "
                f"{md_cell(roles_txt)} | {md_cell(m['advice'])} |"
            )
    else:
        sug_lines.append("- No major missing catalog skills across the analyzed JDs.")

    sug_lines.extend(["", "## Resume Framing & ATS Fixes"])
    for fix in skill_upgrades["ats_fixes"]:
        sug_lines.append(f"- **ATS Fix:** {md_cell(fix)}")
    for tip in skill_upgrades["bullet_framing_tips"]:
        sug_lines.append(f"- {md_cell(tip)}")
    (out_dir / "resume_suggestions.md").write_text("\n".join(sug_lines), encoding="utf-8")

    # 3. Ranked Markdown Report
    md_lines = [
        "# JobMatch Engine - Ranked & Verified Results",
        "",
        f"- **Resume:** `{md_cell(resume_name)}` ({profile['experience_years']} yrs inferred)",
        f"- **Detected Domains:** {md_cell(domains_str)}",
        f"- **Results:** {len(sanitized_ranked)} live roles (`{eligible_cnt}` Eligible | `{verify_cnt}` Verify JD | `{stretch_cnt}` Senior Stretch | `{not_fit_cnt}` Not a Fit)",
        "",
        "| Score | Can Apply? | Fit Verdict | Role | Company | Location | Why You Are Good | Link |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in sanitized_ranked:
        why_str = "; ".join(r["why_good"][:3])
        link_url = r["url"]
        link_md = f"[Apply]({link_url})" if link_url != "#" else "Unavailable"
        md_lines.append(
            f"| **{r['score']}** | `{md_cell(r['can_apply'])}` | `{md_cell(r.get('fit_verdict', ''))}` | {md_cell(r['title'])} | "
            f"{md_cell(r['company'])} | {md_cell(r['location'])} | {md_cell(why_str)} | {link_md} |"
        )
    md_lines.extend(["", "## Skills & Resume Suggestions", ""])
    if skill_upgrades["missing_skills_ranked"]:
        for m in skill_upgrades["missing_skills_ranked"][:6]:
            md_lines.append(
                f"- **[{m['priority']}] {md_cell(m['skill'])}** ({m['demand_count']}/{m['total_jds']} JDs): {md_cell(m['advice'])}"
            )
    for tip in skill_upgrades["bullet_framing_tips"]:
        md_lines.append(f"- {md_cell(tip)}")
    portal_links = build_startup_portal_links(profile)
    md_lines.extend(["", "## Top Startup Portals (Direct Search)", ""])
    for portal in portal_links:
        md_lines.append(f"- [{md_cell(portal['name'])}]({portal['url']}) — {md_cell(portal['focus'])}")
    (out_dir / "ranked_jobs.md").write_text("\n".join(md_lines), encoding="utf-8")

    # 4. Interactive HTML Dashboard (XSS-safe + Skills Upgrade Panel + Local Tracker)
    jobs_json = (
        json.dumps(sanitized_ranked, ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    ats_warns = profile.get("ats_check", {}).get("warnings", [])
    ats_html = (
        "<div class='warn-box'><b>Resume ATS Notes:</b><ul>"
        + "".join(f"<li>{html.escape(str(w), quote=True)}</li>" for w in ats_warns)
        + "</ul></div>"
        if ats_warns else ""
    )

    missing_items_html = "".join(
        f"<li><span class='b {'b-bad' if m['priority'] == 'High' else 'b-warn'}'>{html.escape(m['priority'], quote=True)}</span> "
        f"<b>{html.escape(m['skill'], quote=True)}</b> ({m['demand_count']}/{m['total_jds']} JDs) &mdash; "
        f"<span style='color:var(--muted)'>{html.escape(m['advice'], quote=True)}</span></li>"
        for m in skill_upgrades["missing_skills_ranked"][:8]
    ) or "<li>No frequent missing skills detected across the analyzed job descriptions.</li>"

    tips_html = "".join(
        f"<li>{html.escape(tip, quote=True)}</li>"
        for tip in skill_upgrades["bullet_framing_tips"]
    )
    portals_html = "".join(
        f"<a class='portal-chip' href='{html.escape(p['url'], quote=True)}' target='_blank' rel='noopener noreferrer'>"
        f"<b>{html.escape(p['name'], quote=True)}</b><br><small style='color:var(--muted)'>{html.escape(p['focus'], quote=True)}</small></a>"
        for p in portal_links
    )

    esc_resume = html.escape(resume_name, quote=True)
    esc_exp = html.escape(str(profile.get("experience_years", "")), quote=True)
    esc_skills = html.escape(", ".join(profile.get("skills_flat", [])[:10]), quote=True)

    edu_items_html = "".join(
        f"<li><b>{html.escape(str(e.get('degree', '')), quote=True)} in {html.escape(str(e.get('branch', '')), quote=True)}</b> "
        f"({html.escape(str(e.get('batch', '')), quote=True)}) &mdash; {html.escape(str(e.get('institution', '')), quote=True)} "
        f"<br><small style='color:var(--muted)'>Syllabus era: {html.escape(str(e.get('syllabus_era', '')), quote=True)} | "
        f"Core: {html.escape(', '.join(e.get('core_subjects', [])[:5]), quote=True)}</small></li>"
        for e in bg_prof.get("education", [])
    ) or "<li>No degree/batch entries parsed from resume text.</li>"

    work_items_html = "".join(
        f"<li><b>{html.escape(str(w.get('organization', '')), quote=True)}</b> "
        f"({html.escape(str(w.get('tenure', '')), quote=True)}) &mdash; "
        f"{html.escape(str(w.get('sector_notes') or w.get('role_context') or ''), quote=True)}</li>"
        for w in bg_prof.get("employers", [])
    ) + "".join(
        f"<li><b>Work/Project Domain:</b> {html.escape(str(c.get('label', '')), quote=True)} "
        f"<small style='color:var(--muted)'>({html.escape(', '.join(c.get('evidence_hits', [])[:5]), quote=True)})</small></li>"
        for c in bg_prof.get("work_contexts", [])
    ) or "<li>No employer or domain work-context cues parsed.</li>"

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JobMatch Engine - Live Dashboard</title>
<style>
  :root {{
    --bg:#f8fafc; --card:#fff; --text:#0f172a; --muted:#475569; --border:#e2e8f0;
    --accent:#0f4c81; --good:#15803d; --good-bg:#dcfce7; --warn:#b45309; --warn-bg:#fef3c7;
    --bad:#b91c1c; --bad-bg:#fee2e2;
  }}
  body.dark {{
    --bg:#0f172a; --card:#1e293b; --text:#f1f5f9; --muted:#94a3b8; --border:#334155;
    --accent:#38bdf8; --good:#4ade80; --good-bg:#14532d; --warn:#fbbf24; --warn-bg:#451a03;
    --bad:#f87171; --bad-bg:#450a0a;
  }}
  * {{ box-sizing:border-box; }}
  body {{ font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); margin:0; padding:24px; line-height:1.5; }}
  .wrap {{ max-width:1280px; margin:0 auto; }}
  header {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; margin-bottom:16px; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:16px; margin-bottom:18px; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin-bottom:18px; }}
  .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px; }}
  .kpi .v {{ font-size:1.6rem; font-weight:700; color:var(--accent); }}
  .kpi .l {{ font-size:0.84rem; color:var(--muted); }}
  .warn-box {{ background:var(--warn-bg); color:var(--warn); border-radius:8px; padding:10px 14px; margin-bottom:18px; font-size:0.88rem; }}
  .filters {{ display:flex; flex-wrap:wrap; gap:10px; margin-bottom:14px; }}
  input, select, button {{ padding:8px 12px; border-radius:6px; border:1px solid var(--border); background:var(--bg); color:var(--text); font-size:0.9rem; }}
  input[type=search] {{ flex:1; min-width:240px; }}
  table {{ width:100%; border-collapse:collapse; font-size:0.88rem; }}
  th, td {{ text-align:left; padding:10px 8px; border-bottom:1px solid var(--border); vertical-align:top; }}
  .b {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:0.75rem; font-weight:600; }}
  .b-good {{ background:var(--good-bg); color:var(--good); }}
  .b-warn {{ background:var(--warn-bg); color:var(--warn); }}
  .b-bad {{ background:var(--bad-bg); color:var(--bad); }}
  .empty {{ text-align:center; padding:28px 12px; color:var(--muted); }}
  .sug-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:16px; }}
  .sug-grid ul {{ margin:8px 0 0; padding-left:18px; }}
  .sug-grid li {{ margin-bottom:6px; font-size:0.88rem; }}
  .portals-row {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:10px; margin-top:8px; }}
  .portal-chip {{ display:block; padding:10px 12px; border:1px solid var(--border); border-radius:8px; background:var(--bg); color:var(--text); text-decoration:none; }}
  .portal-chip:hover {{ border-color:var(--accent); text-decoration:none; }}
  a {{ color:var(--accent); font-weight:600; text-decoration:none; }}
  a:hover {{ text-decoration:underline; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1 style="margin:0;font-size:1.5rem;">JobMatch Engine - Personalized Job &amp; Eligibility Dashboard</h1>
      <div style="color:var(--muted);font-size:0.9rem;">Resume: <b>{esc_resume}</b> | Experience: <b>{esc_exp} yrs</b> | Skills: {esc_skills}</div>
    </div>
    <button onclick="document.body.classList.toggle('dark')">Toggle Dark / Light</button>
  </header>

  {ats_html}

  <div class="kpis">
    <div class="kpi"><div class="v">{len(sanitized_ranked)}</div><div class="l">Live Jobs Checked</div></div>
    <div class="kpi"><div class="v">{eligible_cnt}</div><div class="l">Can Apply (Fit + Eligible)</div></div>
    <div class="kpi"><div class="v">{verify_cnt}</div><div class="l">General Fallback (Verify JD)</div></div>
    <div class="kpi"><div class="v">{stretch_cnt}</div><div class="l">Experience Stretch</div></div>
    <div class="kpi"><div class="v">{not_fit_cnt}</div><div class="l">Not a Fit (Filtered)</div></div>
  </div>

  <div class="card">
    <h2 style="margin:0 0 8px;font-size:1.1rem;">Academic Background, Batch Syllabus &amp; Work-Context Profile</h2>
    <div class="sug-grid">
      <div>
        <b style="font-size:0.9rem;">College, Branch &amp; Batch-Era Curriculum</b>
        <ul>{edu_items_html}</ul>
      </div>
      <div>
        <b style="font-size:0.9rem;">Employer Domain &amp; Hands-On Work Context</b>
        <ul>{work_items_html}</ul>
      </div>
    </div>
  </div>

  <div class="card">
    <h2 style="margin:0 0 8px;font-size:1.1rem;">Skills &amp; Resume Upgrade Suggestions</h2>
    <div class="sug-grid">
      <div>
        <b style="font-size:0.9rem;">In-Demand Skills Missing From Resume</b>
        <ul>{missing_items_html}</ul>
      </div>
      <div>
        <b style="font-size:0.9rem;">Resume Framing &amp; Next-Step Coaching</b>
        <ul>{tips_html}</ul>
      </div>
    </div>
    <div style="margin-top:14px;">
      <b style="font-size:0.9rem;">Top Startup Boards (Pre-Filtered Direct Search)</b>
      <div class="portals-row">{portals_html}</div>
    </div>
  </div>

  <div class="card">
    <div class="filters">
      <input type="search" id="q" placeholder="Filter by title, company, skill, or reason..." oninput="render()">
      <select id="gate" onchange="render()">
        <option value="can_or_verify">Hide Stretch &amp; Not-a-Fit (Eligible + Verify JD)</option>
        <option value="ELIGIBLE">Can Apply Only (JD Verified &amp; Fit)</option>
        <option value="ALL">Show All (Including Stretch &amp; Not-a-Fit)</option>
      </select>
    </div>
    <table>
      <thead><tr><th>Score</th><th>Can Apply?</th><th>Role &amp; Company</th><th>JD Status</th><th>Why You Are Good &amp; Gaps</th><th>Link &amp; Track</th></tr></thead>
      <tbody id="tb"></tbody>
    </table>
  </div>
</div>
<script>
const JOBS = {jobs_json};
const TRACK_KEY = 'jobmatch_tracker_v1';
function loadTrack() {{
  try {{ return JSON.parse(localStorage.getItem(TRACK_KEY) || '{{}}'); }} catch {{ return {{}}; }}
}}
function setTrack(url, status) {{
  const map = loadTrack();
  map[url] = status;
  try {{ localStorage.setItem(TRACK_KEY, JSON.stringify(map)); }} catch {{}}
  render();
}}
function esc(s) {{ return String(s ?? '').replace(/[&<>"']/g, m => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[m])); }}
function safeUrl(u) {{
  try {{
    const p = new URL(String(u ?? ''));
    return (p.protocol === 'http:' || p.protocol === 'https:') ? p.href : '#';
  }} catch {{ return '#'; }}
}}
function jobSearchHaystack(j) {{
  return [
    j.title, j.company, j.location, j.query, j.posted,
    j.apply_reason, j.exp_note, j.jd_text,
    ...(j.matched_skills || []),
    ...(j.why_good || []),
    ...(j.gaps || []),
  ].join(' ').toLowerCase();
}}
function render() {{
  const q = document.getElementById('q').value.trim().toLowerCase();
  const g = document.getElementById('gate').value;
  const track = loadTrack();
  const rows = JOBS.filter(j => {{
    if (g === 'can_or_verify' && (j.can_apply === 'STRETCH' || j.can_apply === 'NOT_A_FIT')) return false;
    if (g === 'ELIGIBLE' && j.can_apply !== 'ELIGIBLE') return false;
    if (q && !jobSearchHaystack(j).includes(q)) return false;
    return true;
  }});
  if (rows.length === 0) {{
    document.getElementById('tb').innerHTML = '<tr><td colspan="6" class="empty">No matching jobs for the current filter. Try switching the gate dropdown to "Show All" or clearing the search box.</td></tr>';
    return;
  }}
  document.getElementById('tb').innerHTML = rows.map(j => {{
    const badge = j.can_apply === 'ELIGIBLE' ? 'b-good' : (j.can_apply === 'VERIFY_JD' ? 'b-warn' : 'b-bad');
    const jdTag = j.jd_verified ? '<span class="b b-good">JD Verified</span>' : '<span class="b b-warn">General Fallback</span>';
    const href = safeUrl(j.url);
    const curState = track[href] || 'Saved';
    const fitTag = j.fit_verdict ? `<br><span class="b ${{j.fit_verdict === 'STRONG_FIT' ? 'b-good' : (j.fit_verdict === 'CURRICULUM_FIT' ? 'b-warn' : 'b-bad')}}">${{esc(j.fit_verdict)}}</span>` : '';
    return `<tr>
      <td><b>${{Number(j.score) || 0}}</b></td>
      <td><span class="b ${{badge}}">${{esc(j.can_apply)}}</span>${{fitTag}}<br><small style="color:var(--muted)">${{esc(j.apply_reason)}}</small></td>
      <td><b>${{esc(j.title)}}</b><br>${{esc(j.company)}}<br><small style="color:var(--muted)">${{esc(j.location)}} · ${{esc(j.posted)}}</small></td>
      <td>${{jdTag}}</td>
      <td><small><b>Why Good:</b> ${{esc((j.why_good||[]).join(' | '))}}<br><b>Gaps:</b> ${{esc((j.gaps||[]).join(' | '))}}</small></td>
      <td>
        <a href="${{esc(href)}}" target="_blank" rel="noopener noreferrer">Open</a><br>
        <select data-url="${{esc(href)}}" style="margin-top:6px;padding:4px 6px;font-size:0.78rem" onchange="setTrack(this.dataset.url, this.value)">
          ${{['Saved','Applied','Interviewing','Skipped'].map(opt => `<option value="${{opt}}" ${{curState === opt ? 'selected' : ''}}>${{opt}}</option>`).join('')}}
        </select>
      </td>
    </tr>`;
  }}).join('');
}}
render();
</script>
</body>
</html>
"""
    (out_dir / "dashboard.html").write_text(html_doc, encoding="utf-8")
    print(f"[OK] Dashboard written: {out_dir / 'dashboard.html'} ({eligible_cnt} eligible, {verify_cnt} fallback, {stretch_cnt} stretch)")
    return skill_upgrades


def main():
    ap = argparse.ArgumentParser(description="Score jobs and build live HTML dashboard")
    ap.add_argument("--profile", type=Path, required=True)
    ap.add_argument("--jobs", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, default=Path("output"))
    args = ap.parse_args()

    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    jobs = json.loads(args.jobs.read_text(encoding="utf-8"))
    ranked = score_and_evaluate(profile, jobs)
    render_outputs(profile, ranked, args.out_dir)


if __name__ == "__main__":
    main()
