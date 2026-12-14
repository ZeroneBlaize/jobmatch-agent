import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS_DIR))

from job_scraper import (
    RETRYABLE_STATUSES,
    build_search_url,
    clean_url,
    compute_retry_delay_ms,
    extract_years_requirement,
    load_jobs_from_html_dir,
    parse_job_html,
    parse_search_cards,
)
from resume_parser import MAX_DOCX_XML_BYTES, parse_resume, run_ats_checks
from scorer_and_report import has_token, md_cell, render_outputs, safe_http_url, score_and_evaluate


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



