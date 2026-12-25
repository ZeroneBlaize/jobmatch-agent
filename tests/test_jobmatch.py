import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS_DIR))

from academic_work_profiler import build_background_profile, evaluate_background_fit
from grill_me import apply_grill_answers, build_grill_plan, run_grill_me
from humanizer import audit_and_humanize, humanize_text
from job_scraper import (
    RETRYABLE_STATUSES,
    build_search_url,
    clean_url,
    compute_retry_delay_ms,
    extract_years_requirement,
    load_jobs_from_html_dir,
    parse_arbeitnow_jobs,
    parse_himalayas_jobs,
    parse_job_html,
    parse_remoteok_jobs,
    parse_remotive_jobs,
    parse_search_cards,
)
from resume_parser import MAX_DOCX_XML_BYTES, parse_resume, run_ats_checks
from scorer_and_report import (
    analyze_resume_skill_upgrades,
    build_startup_portal_links,
    csv_cell,
    has_token,
    md_cell,
    render_outputs,
    safe_http_url,
    score_and_evaluate,
)
from skills_manager import ensure_skills, inspect_skills_state, install_offline_backups


def _make_minimal_docx(path: Path, text: str) -> None:
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml.encode("utf-8"))


def test_pii_redaction_in_profile(tmp_path: Path):
    cv = tmp_path / "candidate.docx"
    _make_minimal_docx(
        cv,
        "Jane Doe | Email: jane.secret@example.com | Phone: +1-555-010-9999 | "
        "M.Sc 2024\u20132026 | Skills: Python, QGIS, ArcGIS, PostGIS",
    )
    profile = parse_resume(cv)

    assert profile["resume_file"] == "candidate.docx"
    assert "raw_excerpt" not in profile
    serialized = json.dumps(profile)
    assert "jane.secret@example.com" not in serialized
    assert "555-010-9999" not in serialized
    assert str(tmp_path) not in serialized
    assert profile["ats_check"]["has_email"] is True
    assert profile["ats_check"]["has_phone"] is True
    assert "GIS & Spatial" in profile["detected_domains"]


def test_word_boundary_matching_prevents_false_positives():
    assert has_token("experience with sar imagery and qgis", "sar") is True
    assert has_token("strong analytical and necessary skills", "sar") is False
    assert has_token("programming in r and python", "r") is True
    assert has_token("work on data engineering", "r") is False
    assert has_token("built backend in c++", "c++") is True


def test_url_and_query_encoding_security():
    url = build_search_url("C# / .NET Engineer", "São Paulo & Remote", is_entry=True)
    assert "C%23+%2F+.NET+Engineer" in url or "C%23%20%2F%20.NET%20Engineer" in url
    assert "f_E=1%2C2" in url

    assert clean_url("https://www.linkedin.com/jobs/view/12345/?trackingId=abc") == "https://www.linkedin.com/jobs/view/12345/"
    assert clean_url("javascript:alert(1)") == ""
    assert clean_url("data:text/html,<script>alert(1)</script>") == ""
    assert safe_http_url("javascript:alert(1)") == "#"


def test_extract_years_and_eligibility_gate():
    note, lo, hi = extract_years_requirement("Looking for 0-1 year / fresher candidates in GIS")
    assert (lo, hi) == (0, 1)
    assert "Fresher" in note

    note2, lo2, hi2 = extract_years_requirement("Minimum 4+ years of relevant experience in ArcGIS")
    assert lo2 == 4

    profile = {
        "resume_file": "cv.docx",
        "experience_years": 0.5,
        "skills_flat": ["python", "qgis", "arcgis"],
        "excluded_skills": ["pytorch"],
        "detected_domains": {"GIS & Spatial": ["qgis", "arcgis"]},
        "ats_check": {"warnings": []},
    }
    jobs = [
        {
            "query": "GIS Specialist",
            "title": "Junior GIS Specialist",
            "company": "GeoCorp",
            "location": "Remote",
            "posted": "1 day ago",
            "url": "https://example.com/jobs/1",
            "jd_verified": True,
            "exp_note": note,
            "jd_min_years": 0,
            "jd_text": "Entry role using Python, QGIS, and ArcGIS.",
        },
        {
            "query": "GIS Specialist",
            "title": "Senior GIS Lead",
            "company": "OldCorp",
            "location": "Remote",
            "posted": "2 days ago",
            "url": "https://example.com/jobs/2",
            "jd_verified": True,
            "exp_note": note2,
            "jd_min_years": 4,
            "jd_text": "Requires 4+ years experience and PyTorch.",
        },
    ]
    ranked = score_and_evaluate(profile, jobs)
    assert ranked[0]["can_apply"] == "ELIGIBLE"
    assert ranked[1]["can_apply"] == "STRETCH"
    assert ranked[0]["score"] > ranked[1]["score"]


def test_html_and_markdown_xss_escaping(tmp_path: Path):
    profile = {
        "resume_file": 'cv"<script>alert(1)</script>.pdf',
        "experience_years": 0.5,
        "skills_flat": ['python<img src=x onerror=alert(1)>'],
        "detected_domains": {"Python": ["python"]},
        "ats_check": {"warnings": ['Bad dash <script>evil()</script>']},
    }
    ranked = [
        {
            "title": 'Engineer | <script>alert(2)</script>',
            "company": "Acme & Co",
            "location": "Remote\nCity",
            "posted": "Today",
            "url": "javascript:alert(3)",
            "score": 80,
            "can_apply": "VERIFY_JD",
            "apply_reason": "Verify",
            "jd_verified": False,
            "why_good": ["Python"],
            "gaps": ["None"],
        }
    ]
    render_outputs(profile, ranked, tmp_path)
    html_text = (tmp_path / "dashboard.html").read_text(encoding="utf-8")
    md_text = (tmp_path / "ranked_jobs.md").read_text(encoding="utf-8")

    assert "<script>alert(1)</script>" not in html_text
    assert "<script>evil()</script>" not in html_text
    assert "<script>alert(2)</script>" not in html_text
    assert "javascript:alert(3)" not in html_text
    assert 'rel="noopener noreferrer"' in html_text
    assert md_cell("a | b [c]") == r"a \| b \[c\]"
    assert "javascript:alert(3)" not in md_text


def test_ats_check_redacts_emails_from_date_warning():
    ats = run_ats_checks("Contact: test@example.com +1-555-010-9999 2024\u20132026", pages=1)
    assert ats["warnings"]
    assert "test@example.com" not in ats["warnings"][0]
    assert "555-010-9999" not in ats["warnings"][0]
    assert "[email]" in ats["warnings"][0]


def test_docx_zip_bomb_guard(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    cv = tmp_path / "bomb.docx"
    _make_minimal_docx(cv, "Python GIS")
    monkeypatch.setattr("resume_parser.MAX_DOCX_XML_BYTES", 10)
    with pytest.raises(ValueError, match="exceeds"):
        parse_resume(cv)
    assert MAX_DOCX_XML_BYTES > 10


def test_parse_job_html_extracts_jd_and_strips_scripts():
    raw_html = (
        "<html><body><script>evil();</script><div>Header Nav</div>"
        '<div class="description__text show-more-less-html__markup">'
        "<p>Hiring GIS Specialist with 0-1 year experience in QGIS &amp; Python.</p>"
        "</div><footer>Footer</footer></body></html>"
    )
    body_txt, jd_txt = parse_job_html(raw_html)
    assert "evil()" not in body_txt
    assert "QGIS & Python" in jd_txt
    assert "Footer" not in jd_txt


def test_retry_after_and_backoff_classification():
    assert 429 in RETRYABLE_STATUSES
    assert 503 in RETRYABLE_STATUSES
    assert 404 not in RETRYABLE_STATUSES
    assert compute_retry_delay_ms({"Retry-After": "12"}, attempt=0) == 12000
    d = compute_retry_delay_ms({}, attempt=2, base_delay_ms=1000, max_delay_ms=5000)
    assert 2000 <= d <= 5000


def test_title_years_exp_shorthand_flagged_as_stretch():
    note, lo, hi = extract_years_requirement("GIS Analyst II (5-8 Years of exp with Python/ FME/ ArcGIS)")
    assert (lo, hi) == (5, 8)
    assert "5-8 Years" in note

    profile = {
        "resume_file": "cv.pdf",
        "experience_years": 0.5,
        "skills_flat": ["python", "arcgis"],
        "detected_domains": {"GIS & Spatial": ["arcgis"]},
    }
    ranked = score_and_evaluate(profile, [{
        "query": "GIS Analyst",
        "title": "GIS Analyst II (5-8 Years of exp with Python)",
        "company": "TestCo",
        "location": "India",
        "url": "https://example.com/1",
        "jd_verified": True,
        "exp_note": "Years Not Explicitly Stated",
        "jd_min_years": None,
        "jd_text": "Python GIS work",
    }])
    assert ranked[0]["can_apply"] == "STRETCH"


def test_ssrf_internal_ip_blocked_in_clean_url():
    assert clean_url("http://127.0.0.1:8080/jobs/1") == ""
    assert clean_url("http://localhost:4000/api") == ""
    assert clean_url("http://169.254.169.254/latest/meta-data/") == ""
    assert clean_url("http://10.0.0.5/internal") == ""
    assert clean_url("http://[::1]:8000/secret") == ""
    assert clean_url("https://www.linkedin.com/jobs/view/987654/?trackingId=xyz") == "https://www.linkedin.com/jobs/view/987654/"


def test_extract_years_bugfixes():
    note_refresher, lo, hi = extract_years_requirement(
        "Includes an onboarding Python refresher module. Requires 4-6 years of backend experience."
    )
    assert (lo, hi) == (4, 6)
    assert "4-6 Years" in note_refresher

    note_multi, lo2, hi2 = extract_years_requirement(
        "Team A expects 5-8 years of relevant experience; role B asks for 2-3 years of relevant experience."
    )
    assert (lo2, hi2) == (2, 3)
    assert "2-3 Years" in note_multi

    note_zero_two, lo3, hi3 = extract_years_requirement("Open to junior graduates with 0-2 yrs of Python work.")
    assert (lo3, hi3) == (0, 2)
    assert "0-2" in note_zero_two


def test_scorer_two_year_gap_and_senior_word_boundaries():
    profile = {
        "resume_file": "cv.docx",
        "experience_years": 0.5,
        "skills_flat": ["python", "qgis"],
        "excluded_skills": ["pytorch"],
        "detected_domains": {"GIS & Spatial": ["qgis"]},
    }
    ranked = score_and_evaluate(
        profile,
        [
            {
                "query": "GIS Analyst",
                "title": "CSR Geospatial Specialist",
                "company": "MapCo",
                "location": "Bengaluru",
                "url": "https://example.com/1",
                "jd_verified": True,
                "exp_note": "0-1 Yr / Fresher Confirmed",
                "jd_min_years": 0,
                "jd_text": "Entry Python and QGIS work.",
            },
            {
                "query": "GIS Analyst",
                "title": "GIS Analyst",
                "company": "TwoYearCo",
                "location": "Bengaluru",
                "url": "https://example.com/2",
                "jd_verified": True,
                "exp_note": "JD States 2+ Years",
                "jd_min_years": 2,
                "jd_text": "Requires 2+ years experience in Python.",
            },
            {
                "query": "GIS Analyst",
                "title": "PyTorch GIS Associate",
                "company": "MLCo",
                "location": "Remote",
                "url": "https://example.com/3",
                "jd_verified": False,
                "exp_note": "General Description Fallback (HTTP 429)",
                "jd_min_years": None,
                "jd_text": "General summary fallback.",
            },
        ],
    )
    by_company = {r["company"]: r for r in ranked}
    assert by_company["MapCo"]["can_apply"] == "ELIGIBLE"
    assert by_company["TwoYearCo"]["can_apply"] == "STRETCH"
    assert any("pytorch" in g.lower() for g in by_company["MLCo"]["gaps"])


def test_docx_header_contact_extraction(tmp_path: Path):
    cv = tmp_path / "header_cv.docx"
    body_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>M.Sc Geoinformatics | Skills: Python, QGIS</w:t></w:r></w:p></w:body></w:document>"
    )
    hdr_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:p><w:r><w:t>header.person@example.org | +91 9876543210</w:t></w:r></w:p></w:hdr>"
    )
    with zipfile.ZipFile(cv, "w") as zf:
        zf.writestr("word/document.xml", body_xml.encode("utf-8"))
        zf.writestr("word/header1.xml", hdr_xml.encode("utf-8"))

    profile = parse_resume(cv)
    assert profile["ats_check"]["has_email"] is True
    assert profile["ats_check"]["has_phone"] is True
    assert "header.person@example.org" not in json.dumps(profile)


def test_parse_search_cards_and_offline_html_dir(tmp_path: Path):
    search_html = """
    <html><body><ul>
      <li><div class="base-card">
        <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/101/?trk=foo">View</a>
        <h3 class="base-search-card__title">Junior GIS Analyst</h3>
        <h4 class="base-search-card__subtitle">EarthLabs</h4>
        <span class="job-search-card__location">Bengaluru</span>
        <time>2 days ago</time>
      </div></li>
      <li><div class="base-card">
        <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/102/?trk=bar">View</a>
        <h3 class="base-search-card__title">Senior GIS Lead</h3>
        <h4 class="base-search-card__subtitle">ClosedCorp</h4>
        <span class="job-search-card__location">Pune</span>
        <time>1 week ago</time>
      </div></li>
    </ul></body></html>
    """
    cards = parse_search_cards(search_html, "GIS Analyst", "India", is_entry=True, max_per_query=5)
    assert len(cards) == 2
    assert cards[0]["url"] == "https://www.linkedin.com/jobs/view/101/"

    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    (fixtures / "search_1.html").write_text(search_html, encoding="utf-8")
    (fixtures / "job_1.html").write_text(
        '<div class="show-more-less-html__markup">Looking for 0-1 year fresher in Python and QGIS.</div>',
        encoding="utf-8",
    )
    (fixtures / "job_2.html").write_text(
        "<div class='banner'>This job is no longer accepting applications.</div>",
        encoding="utf-8",
    )
    results = load_jobs_from_html_dir(fixtures, {"is_fresher_or_junior": True}, ["GIS Analyst"], "India", 5)
    assert len(results) == 1
    assert results[0]["company"] == "EarthLabs"
    assert results[0]["jd_verified"] is True
    assert results[0]["jd_min_years"] == 0


def test_cli_doctor_and_offline_harness_json(tmp_path: Path):
    runner = TOOLS_DIR / "run_jobmatch.py"
    doc_proc = subprocess.run(
        [sys.executable, str(runner), "--doctor", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert doc_proc.returncode == 0
    doc_payload = json.loads(doc_proc.stdout)
    assert doc_payload["status"] == "ok"
    assert doc_payload["checks"]["scrapling"]["ok"] is True
    assert doc_payload["checks"]["ssrf_internal_ip_guard"]["ok"] is True

    cv = tmp_path / "candidate.docx"
    _make_minimal_docx(cv, "M.Sc GIS | candidate@example.com | +91 9876543210 | Skills: Python, QGIS, ArcGIS")
    fixtures = tmp_path / "html_fixtures"
    fixtures.mkdir()
    (fixtures / "search_1.html").write_text(
        '<div class="base-card"><a class="base-card__full-link" href="https://example.com/jobs/77">link</a>'
        '<h3 class="base-search-card__title">Junior GIS Analyst</h3>'
        '<h4 class="base-search-card__subtitle">GeoWorks</h4>'
        '<span class="job-search-card__location">Bengaluru</span></div>',
        encoding="utf-8",
    )
    (fixtures / "job_1.html").write_text(
        '<div class="show-more-less-html__markup">0-1 year fresher GIS Analyst with Python and QGIS.</div>',
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    run_proc = subprocess.run(
        [
            sys.executable,
            str(runner),
            "--resume",
            str(cv),
            "--from-html-dir",
            str(fixtures),
            "--out-dir",
            str(out_dir),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run_proc.returncode == 0
    manifest = json.loads(run_proc.stdout)
    assert manifest["status"] == "ok"
    assert manifest["engine"] == "offline-html"
    assert manifest["counts"]["total_jobs"] == 1
    assert manifest["counts"]["eligible"] == 1
    assert (out_dir / "dashboard.html").exists()
    assert (out_dir / "run_manifest.json").exists()


def test_grill_me_confirm_skip_and_real_facts(tmp_path: Path):
    cv = tmp_path / "facts.docx"
    _make_minimal_docx(
        cv,
        "M.Sc Geoinformatics 2024-2026 | candidate@example.com | +91 9876543210 | Skills: Python, QGIS, TensorFlow",
    )
    profile = parse_resume(cv)
    assert "2024-2026" in profile["verification_facts"]["date_ranges"]
    assert "tensorflow" in profile["verification_facts"]["single_mention_skills"]

    plan = build_grill_plan(profile, "Bengaluru", profile["suggested_queries"])
    assert any(q["id"] == "experience_years" for q in plan["questions"])

    # Option to skip directly
    p_skip, loc_s, q_s, sum_s = run_grill_me(profile, "India", ["GIS Analyst"], skip_grill=True)
    assert sum_s["status"] == "skipped"
    assert loc_s == "India"
    assert q_s == ["GIS Analyst"]
    assert p_skip["grill_summary"]["status"] == "skipped"

    # Interactive user presses 's' at prompt to skip
    _, _, _, sum_user_skip = run_grill_me(
        profile,
        "India",
        ["GIS Analyst"],
        force_interactive=True,
        input_fn=lambda _: "s",
        output_fn=lambda *_: None,
    )
    assert sum_user_skip["status"] == "skipped"

    # Interactive answers / scriptable answers update real confirmed values
    answers = {
        "experience_years": 2.0,
        "excluded_skills": "tensorflow",
        "queries": ["GIS Developer", "Python Engineer"],
        "location": "Bengaluru",
        "include_remote": True,
        "dealbreakers": "sales, unpaid",
    }
    updated, next_loc, next_q, summary = apply_grill_answers(profile, "India", ["GIS Analyst"], answers)
    assert summary["status"] == "confirmed"
    assert updated["experience_years"] == 2.0
    assert updated["is_fresher_or_junior"] is False
    assert "tensorflow" in updated["excluded_skills"]
    assert "tensorflow" not in updated["skills_flat"]
    assert next_loc == "Bengaluru"
    assert next_q == ["GIS Developer", "Python Engineer"]
    assert updated["dealbreakers"] == ["sales", "unpaid"]


def test_startup_sources_parsers_and_portal_links():
    rem_json = json.dumps({
        "jobs": [
            {
                "title": "Python Data Analyst",
                "company_name": "RemoteWorld",
                "candidate_required_location": "Worldwide",
                "url": "https://remotive.com/jobs/1",
                "description": "<p>0-1 year Python and SQL role.</p>",
            },
            {
                "title": "Python Engineer US",
                "company_name": "USOnly",
                "candidate_required_location": "USA only",
                "url": "https://remotive.com/jobs/2",
                "description": "<p>Python role.</p>",
            },
        ]
    })
    rem_jobs = parse_remotive_jobs(rem_json, "Python Analyst", "India", True, 5)
    assert len(rem_jobs) == 1
    assert rem_jobs[0]["source"] == "remotive"
    assert rem_jobs[0]["jd_min_years"] == 0

    him_json = json.dumps({
        "jobs": [{
            "title": "Founding GIS Engineer",
            "companyName": "GeoStartup",
            "locationRestrictions": ["Worldwide"],
            "applicationLink": "https://himalayas.app/jobs/geo",
            "description": "<p>Python, PostGIS, and Docker experience.</p>",
        }]
    })
    him_jobs = parse_himalayas_jobs(him_json, "GIS Engineer", "India", True, 5)
    assert len(him_jobs) == 1
    assert him_jobs[0]["source"] == "himalayas"

    rok_json = json.dumps([
        {"legal": "notice"},
        {
            "position": "Backend Python Developer",
            "company": "DistributedCo",
            "location": "Worldwide",
            "apply_url": "https://remoteok.com/remote-jobs/123",
            "description": "<p>Build FastAPI microservices with Docker.</p>",
        },
    ])
    rok_jobs = parse_remoteok_jobs(rok_json, "Python Developer", "India", True, 5)
    assert len(rok_jobs) == 1
    assert rok_jobs[0]["source"] == "remoteok"

    arb_json = json.dumps({
        "data": [{
            "title": "Junior Python Developer",
            "company_name": "BerlinStart",
            "remote": True,
            "location": "Berlin",
            "url": "https://www.arbeitnow.com/jobs/py",
            "description": "<p>0-2 years Python and SQL experience.</p>",
        }]
    })
    arb_jobs = parse_arbeitnow_jobs(arb_json, "Python Developer", "India", True, 5)
    assert len(arb_jobs) == 1
    assert arb_jobs[0]["source"] == "arbeitnow"

    portals = build_startup_portal_links({"suggested_queries": ["GIS Analyst"]})
    assert len(portals) >= 4
    assert all(p["url"].startswith("https://") for p in portals)


def test_skill_upgrade_advisor_csv_guard_and_eval_cli(tmp_path: Path):
    assert csv_cell("=cmd|'/C calc'!A0") == "'=cmd|'/C calc'!A0"
    assert csv_cell("+SUM(A1)") == "'+SUM(A1)"

    profile = {
        "resume_file": "cv.docx",
        "experience_years": 0.5,
        "skills_flat": ["python", "qgis"],
        "excluded_skills": ["kubernetes"],
        "detected_domains": {"GIS & Spatial": ["qgis"]},
        "ats_check": {"warnings": []},
        "suggested_queries": ["GIS Analyst"],
    }
    jobs = [
        {
            "query": "GIS Analyst",
            "title": "GIS Analyst",
            "company": "MapCo",
            "location": "Bengaluru",
            "url": "https://example.com/1",
            "jd_verified": True,
            "exp_note": "0-1 Yr / Fresher Confirmed",
            "jd_min_years": 0,
            "jd_text": "Python, QGIS, Docker, SQL, and PostgreSQL required.",
        },
        {
            "query": "GIS Analyst",
            "title": "Junior Geo Developer",
            "company": "SpatialCo",
            "location": "Remote",
            "url": "https://example.com/2",
            "jd_verified": True,
            "exp_note": "0-1 Yr / Fresher Confirmed",
            "jd_min_years": 0,
            "jd_text": "Python, Docker, SQL, and Kubernetes familiarity.",
        },
    ]
    upgrades = analyze_resume_skill_upgrades(profile, jobs)
    missing_skills = {m["skill"]: m for m in upgrades["missing_skills_ranked"]}
    assert "docker" in missing_skills
    assert missing_skills["docker"]["demand_count"] == 2
    assert missing_skills["kubernetes"]["was_excluded"] is True

    out_dir = tmp_path / "out"
    render_outputs(profile, score_and_evaluate(profile, jobs), out_dir)
    assert (out_dir / "resume_suggestions.md").exists()
    assert (out_dir / "applications.csv").exists()
    assert "Skills &amp; Resume Upgrade Suggestions" in (out_dir / "dashboard.html").read_text(encoding="utf-8")

    runner = TOOLS_DIR / "run_jobmatch.py"
    eval_proc = subprocess.run(
        [sys.executable, str(runner), "--eval", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert eval_proc.returncode == 0
    eval_payload = json.loads(eval_proc.stdout)
    assert eval_payload["status"] == "ok"
    assert eval_payload["passed"] == eval_payload["total"]

    cv = tmp_path / "eval.docx"
    _make_minimal_docx(cv, "M.Sc GIS | user@example.com | +91 9876543210 | Skills: Python, QGIS")
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    (fixtures / "search_1.html").write_text(
        '<div class="base-card"><a class="base-card__full-link" href="https://example.com/j/9">a</a>'
        '<h3 class="base-search-card__title">GIS Analyst</h3>'
        '<h4 class="base-search-card__subtitle">GeoCorp</h4>'
        '<span class="job-search-card__location">India</span></div>',
        encoding="utf-8",
    )
    (fixtures / "job_1.html").write_text(
        '<div class="show-more-less-html__markup">0-1 year fresher GIS Analyst with Python and Docker.</div>',
        encoding="utf-8",
    )
    cli_out = tmp_path / "cli_out"
    answers_file = tmp_path / "answers.json"
    answers_file.write_text(json.dumps({"experience_years": 0.5, "dealbreakers": "crypto"}), encoding="utf-8")
    proc = subprocess.run(
        [
            sys.executable,
            str(runner),
            "--resume",
            str(cv),
            "--from-html-dir",
            str(fixtures),
            "--grill-answers",
            str(answers_file),
            "--out-dir",
            str(cli_out),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    cli_manifest = json.loads(proc.stdout)
    assert cli_manifest["grill_summary"]["status"] == "confirmed"
    assert (cli_out / "trace.jsonl").exists()
    assert (cli_out / "grill_summary.json").exists()
    assert (cli_out / "applications.csv").exists()
    assert (cli_out / "resume_suggestions.md").exists()


def test_wikipedia_humanizer_articles_prepositions_and_tonality():
    sample = (
        "Moreover, this comprehensive project serves as a pivotal hub on the the edge, "
        "highlighting real outcomes after a hour of setup with an university team. "
        "We discuss about how engineers cope up with it in a daily basis."
    )
    audit = audit_and_humanize(sample)
    assert audit["verdict"] in ("needs-polish", "ai-heavy")
    assert any("WP:AISIGNS vocabulary" in t for t in audit["ai_tells"])
    assert any("Negative" in t or "copula" in t.lower() for t in audit["ai_tells"])
    assert any("-ing" in t for t in audit["ai_tells"])
    assert any("Duplicate word" in g for g in audit["grammar_issues"])
    assert any("Article fix" in g for g in audit["grammar_issues"])
    assert "serves as" not in audit["rewritten"]
    assert "the the" not in audit["rewritten"]
    assert "an hour" in audit["rewritten"]
    assert "a university" in audit["rewritten"]
    assert "discuss how" in audit["rewritten"]
    assert "cope with" in audit["rewritten"]
    assert "on a daily basis" in audit["rewritten"]

    clean_line = humanize_text("Use an SQL database for an user working a honest shift.")
    assert "an SQL" in clean_line
    assert "a user" in clean_line
    assert "an honest" in clean_line


def test_skills_manager_backup_and_update_prompt(tmp_path: Path):
    lock_payload = {
        "version": 2,
        "skills": {
            "humanizer": {
                "source": "blader/humanizer",
                "commit": "1111111111111111111111111111111111111111",
                "skillPath": "SKILL.md",
                "sourceType": "github",
            },
            "grill-me": {
                "source": "mattpocock/skills",
                "commit": "2222222222222222222222222222222222222222",
                "skillPath": "skills/productivity/grill-me/SKILL.md",
                "sourceType": "github",
            },
        },
    }
    (tmp_path / "skills-lock.json").write_text(json.dumps(lock_payload), encoding="utf-8")

    # 1. When npx is unavailable/offline, ensure_skills installs offline backups safely
    state_offline = ensure_skills(
        tmp_path,
        check_remote=False,
        interactive=False,
        cli_runner=lambda _root, _args: (False, "offline"),
    )
    assert state_offline["installed_count"] == 2
    assert set(state_offline["using_backup"]) == {"humanizer", "grill-me"}
    assert (tmp_path / ".agents" / "skills" / "humanizer" / "SKILL.md").is_file()
    assert (tmp_path / ".agents" / "skills" / "grill-me" / "SKILL.md").is_file()

    # 2. When upstream advances, ensure_skills asks before running update
    seen_prompts: list[str] = []
    cli_calls: list[list[str]] = []

    def fake_remote(source: str) -> str:
        return (
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
            if source == "mattpocock/skills"
            else "1111111111111111111111111111111111111111"
        )

    def fake_cli(_root: Path, subargs: list[str]) -> tuple[bool, str]:
        cli_calls.append(subargs)
        return True, "updated"

    declined = ensure_skills(
        tmp_path,
        check_remote=True,
        interactive=True,
        remote_fetcher=fake_remote,
        cli_runner=fake_cli,
        prompt_fn=lambda q: seen_prompts.append(q) or "n",
    )
    assert len(seen_prompts) == 1
    assert "grill-me" in seen_prompts[0]
    assert len(declined["updates_available"]) == 1
    assert cli_calls == []
    assert "update_available_awaiting_user_confirmation" in declined["actions"]

    accepted = ensure_skills(
        tmp_path,
        check_remote=True,
        interactive=True,
        remote_fetcher=fake_remote,
        cli_runner=fake_cli,
        prompt_fn=lambda _q: "y",
    )
    assert cli_calls == [["update", "-y"]]
    assert "updated_upstream_skills" in accepted["actions"]

    # Explicit backup helper respects existing files unless force=True
    assert install_offline_backups(tmp_path, skill_names=["humanizer"], force=False) == []
    assert inspect_skills_state(tmp_path, check_remote=False)["backup_ready"] is True


def test_academic_batch_syllabus_work_context_and_fit_gate(tmp_path: Path):
    cv_2025 = tmp_path / "cand_2025.docx"
    _make_minimal_docx(
        cv_2025,
        "M.Tech in Climate Science and Technology 2025-2027\n"
        "Indian Institute of Technology (IIT) Bhubaneswar\n"
        "B.Tech in Civil Engineering 2021-2025\n"
        "Autonomous College of Engineering\n"
        "Skills: Python, Fortran, QGIS, SQL, AutoCAD\n"
        "Apex Infrastructure Pvt. Ltd. Jan 2025 - Apr 2025\n"
        "Project Engineering Intern: Audited BOQs, rate analyses, and on-site QA/QC for highway roads and culverts.\n",
    )
    prof_2025 = parse_resume(cv_2025)
    bg_2025 = prof_2025["background_profile"]

    assert len(bg_2025["education"]) == 2
    assert any("2025+" in e["syllabus_era"] for e in bg_2025["education"])
    assert any("2020-2025" in e["syllabus_era"] for e in bg_2025["education"])
    assert "Weather Analysis and Forecasting Lab" in bg_2025["core_subjects"]
    assert "Hydrology and Water Resources Engineering" in bg_2025["core_subjects"]
    assert any("Apex Infrastructure" in emp["organization"] for emp in bg_2025["employers"])
    assert "Water Resources Engineer" in bg_2025["background_suggested_queries"]

    # Earlier batch (2016-2018) resolves to the pre-2025 syllabus era
    bg_older = build_background_profile(
        "M.Tech in Climate Science & Technology 2016-2018\nState University\n"
        "B.Tech in Civil Engineering 2012-2016\nRegional College of Engineering\n"
    )
    assert any("Pre-2025" in e["syllabus_era"] for e in bg_older["education"])
    assert any("Pre-2020" in e["syllabus_era"] for e in bg_older["education"])

    # Fit gate catches CS-only degree restriction & unrelated copywriter role as NOT_A_FIT,
    # while surfacing syllabus + work-context fit for Water Resources / Highway roles
    jobs = [
        {
            "query": "Water Resources Engineer",
            "title": "Junior Water Resources & Drainage Modeller",
            "company": "HydroWorks",
            "location": "Bengaluru",
            "url": "https://example.com/hydro",
            "jd_verified": True,
            "jd_min_years": 0,
            "jd_text": "0-1 year role in hydrology, hydraulics, stormwater drainage, and QGIS with Python.",
        },
        {
            "query": "Data Analyst",
            "title": "Freelance Copywriter",
            "company": "MarketingCo",
            "location": "Remote",
            "url": "https://example.com/copy",
            "jd_verified": True,
            "jd_min_years": 0,
            "jd_text": "Write marketing blog copy and track deliverables in Excel.",
        },
        {
            "query": "Software Engineer",
            "title": "Backend Engineer (Computer Science or AI Only)",
            "company": "StrictCS",
            "location": "Hyderabad",
            "url": "https://example.com/cs",
            "jd_verified": True,
            "jd_min_years": 0,
            "jd_text": "Strictly Computer Science or AI Only graduates with Python and SQL.",
        },
    ]
    ranked = score_and_evaluate(prof_2025, jobs)
    by_title = {r["title"]: r for r in ranked}
    assert by_title["Junior Water Resources & Drainage Modeller"]["can_apply"] == "ELIGIBLE"
    assert by_title["Junior Water Resources & Drainage Modeller"]["fit_verdict"] == "STRONG_FIT"
    assert "hydrology" in by_title["Junior Water Resources & Drainage Modeller"]["matched_syllabus"]
    assert by_title["Freelance Copywriter"]["can_apply"] == "NOT_A_FIT"
    assert by_title["Freelance Copywriter"]["score"] <= 35
    assert by_title["Backend Engineer (Computer Science or AI Only)"]["can_apply"] == "NOT_A_FIT"
    assert by_title["Backend Engineer (Computer Science or AI Only)"]["score"] <= 35

    # Grill-Me plan surfaces the new background_and_electives confirmation step
    plan = build_grill_plan(prof_2025, "India", ["Flood Modeller"])
    assert any(q["id"] == "background_and_electives" for q in plan["questions"])
    updated, _, _, summary = apply_grill_answers(
        prof_2025,
        "India",
        ["Flood Modeller"],
        {"confirmed_electives": ["Mesoscale Atmospheric Modeling (WRF)"]},
    )
    assert "Mesoscale Atmospheric Modeling (WRF)" in updated["background_profile"]["confirmed_electives"]
    assert summary["status"] == "confirmed"




