#!/usr/bin/env python3
"""
Experience Gatekeeper, Fit Scorer, 'Why You Are Good' Explainer, and Live HTML Dashboard Generator.
"""

import argparse
import html
import json
import re
from pathlib import Path
from urllib.parse import urlparse

SENIOR_TITLE_RE = re.compile(
    r"\b(?:senior|sr\.?|lead|principal|manager|director|architect|staff|vp)\b",
    re.IGNORECASE,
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


def score_and_evaluate(profile: dict, jobs: list[dict]) -> list[dict]:
    cand_years = float(profile.get("experience_years", 0.5))
    cand_skills = [s.lower() for s in profile.get("skills_flat", [])]
    excluded = [e.lower() for e in profile.get("excluded_skills", [])]
    cand_domains = [d.lower() for d in profile.get("detected_domains", {}).keys()]

    evaluated = []
    for j in jobs:
        title_l = str(j.get("title", "")).lower()
        jd_l = str(j.get("jd_text", "")).lower()
        combo_l = f"{title_l} {jd_l}"
        jd_verified = bool(j.get("jd_verified", False))
        min_yr = j.get("jd_min_years")

        # 1. Experience Gate ("Can You Apply?")
        has_senior_title = bool(SENIOR_TITLE_RE.search(title_l))
        title_yr_match = re.search(
            r"\b(\d{1,2})\s*(?:-|to|\+)?\s*\d{0,2}\s*\+?\s*(?:years?|yrs?)\b",
            title_l,
        )
        if min_yr is None and title_yr_match:
            min_yr = int(title_yr_match.group(1))

        if has_senior_title:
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

        # 2. Skill Overlap ("Why You Are Good") & Honest Gaps
        matched_skills = [s for s in cand_skills if has_token(combo_l, s)]
        if not matched_skills:
            matched_skills = [
                d for d in cand_domains
                if any(has_token(combo_l, tok) for tok in d.split() if len(tok) > 3)
            ]

        hit_excluded = [e for e in excluded if has_token(combo_l, e)]
        common_tech_watch = [
            "sql", "python", "aws", "azure", "docker", "kubernetes",
            "react", "java", "arcgis", "qgis", "pytorch", "tensorflow",
        ]
        missing_in_jd = [
            t for t in common_tech_watch
            if has_token(jd_l, t) and t not in cand_skills
        ]

        # 3. Weighted Fit Score (0-100)
        skill_score = min(98, 52 + len(matched_skills) * 10)
        if hit_excluded:
            skill_score = max(25, skill_score - 30)

        if can_apply == "STRETCH":
            exp_score = 32
        elif can_apply == "ELIGIBLE":
            exp_score = 90 if "confirmed" in str(apply_reason).lower() else 80
        else:
            exp_score = 70

        query_words = [w for w in str(j.get("query", "")).lower().split() if len(w) > 2]
        domain_score = 90 if any(w in title_l for w in query_words) else 72
        loc_score = 85

        overall = round(0.40 * skill_score + 0.30 * exp_score + 0.20 * domain_score + 0.10 * loc_score)

        why_good = []
        if matched_skills:
            why_good.append(f"Matched skills/tools: {', '.join(matched_skills[:8])}")
        if j.get("query"):
            why_good.append(f"Aligns directly with target role '{j['query']}' inferred from your resume")
        if can_apply == "ELIGIBLE":
            why_good.append(f"Experience check passed ({apply_reason})")
        if not jd_verified:
            why_good.append("Matched via general role profile (JD body rate-limited)")

        gaps = []
        if can_apply == "STRETCH":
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
            "apply_reason": apply_reason,
            "matched_skills": matched_skills,
            "why_good": why_good,
            "gaps": gaps,
        })

    order = {"ELIGIBLE": 0, "VERIFY_JD": 1, "STRETCH": 2}
    evaluated.sort(key=lambda x: (order.get(x["can_apply"], 3), -x["score"]))
    return evaluated


def render_outputs(profile: dict, ranked: list[dict], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    sanitized_ranked = [{**r, "url": safe_http_url(r.get("url", ""))} for r in ranked]
    (out_dir / "ranked_jobs.json").write_text(
        json.dumps(sanitized_ranked, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    eligible_cnt = sum(1 for r in sanitized_ranked if r["can_apply"] == "ELIGIBLE")
    verify_cnt = sum(1 for r in sanitized_ranked if r["can_apply"] == "VERIFY_JD")
    stretch_cnt = sum(1 for r in sanitized_ranked if r["can_apply"] == "STRETCH")

    resume_name = Path(profile["resume_file"]).name
    domains_str = ", ".join(profile.get("detected_domains", {}).keys())

    md_lines = [
        "# JobMatch Engine - Ranked & Verified Results",
        "",
        f"- **Resume:** `{md_cell(resume_name)}` ({profile['experience_years']} yrs inferred)",
        f"- **Detected Domains:** {md_cell(domains_str)}",
        f"- **Results:** {len(sanitized_ranked)} live roles (`{eligible_cnt}` Eligible | `{verify_cnt}` Verify JD / General Fallback | `{stretch_cnt}` Senior Stretch)",
        "",
        "| Score | Can Apply? | Role | Company | Location | Why You Are Good | Link |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in sanitized_ranked:
        why_str = "; ".join(r["why_good"][:2])
        link_url = r["url"]
        link_md = f"[Apply]({link_url})" if link_url != "#" else "Unavailable"
        md_lines.append(
            f"| **{r['score']}** | `{md_cell(r['can_apply'])}` | {md_cell(r['title'])} | "
            f"{md_cell(r['company'])} | {md_cell(r['location'])} | {md_cell(why_str)} | {link_md} |"
        )
    (out_dir / "ranked_jobs.md").write_text("\n".join(md_lines), encoding="utf-8")

    # Escape JSON safely for inline <script> context (no </script>, <!--, or U+2028/U+2029)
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
    esc_resume = html.escape(resume_name, quote=True)
    esc_exp = html.escape(str(profile.get("experience_years", "")), quote=True)
    esc_skills = html.escape(", ".join(profile.get("skills_flat", [])[:10]), quote=True)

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
    <div class="kpi"><div class="v">{eligible_cnt}</div><div class="l">Can Apply (JD Verified Eligible)</div></div>
    <div class="kpi"><div class="v">{verify_cnt}</div><div class="l">General Fallback (Verify JD)</div></div>
    <div class="kpi"><div class="v">{stretch_cnt}</div><div class="l">Experience Stretch (Flagged)</div></div>
  </div>

  <div class="card">
    <div class="filters">
      <input type="search" id="q" placeholder="Filter by title, company, skill, or reason..." oninput="render()">
      <select id="gate" onchange="render()">
        <option value="can_or_verify">Hide Senior Stretch (Eligible + Verify JD)</option>
        <option value="ELIGIBLE">Can Apply Only (JD Verified)</option>
        <option value="ALL">Show All (Including Stretch)</option>
      </select>
    </div>
    <table>
      <thead><tr><th>Score</th><th>Can Apply?</th><th>Role &amp; Company</th><th>JD Status</th><th>Why You Are Good &amp; Gaps</th><th>Link</th></tr></thead>
      <tbody id="tb"></tbody>
    </table>
  </div>
</div>
<script>
const JOBS = {jobs_json};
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
  const rows = JOBS.filter(j => {{
    if (g === 'can_or_verify' && j.can_apply === 'STRETCH') return false;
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
    return `<tr>
      <td><b>${{Number(j.score) || 0}}</b></td>
      <td><span class="b ${{badge}}">${{esc(j.can_apply)}}</span><br><small style="color:var(--muted)">${{esc(j.apply_reason)}}</small></td>
      <td><b>${{esc(j.title)}}</b><br>${{esc(j.company)}}<br><small style="color:var(--muted)">${{esc(j.location)}} · ${{esc(j.posted)}}</small></td>
      <td>${{jdTag}}</td>
      <td><small><b>Why Good:</b> ${{esc((j.why_good||[]).join(' | '))}}<br><b>Gaps:</b> ${{esc((j.gaps||[]).join(' | '))}}</small></td>
      <td><a href="${{esc(href)}}" target="_blank" rel="noopener noreferrer">Open</a></td>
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
