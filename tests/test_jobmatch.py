import json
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
    parse_job_html,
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



