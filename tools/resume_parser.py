#!/usr/bin/env python3
"""
Universal Resume Parser, ATS Verifier, and Target Role Suggester.
Supports .pdf (pure-Python pypdf) and .docx (python-docx primary,
size-bounded defusedxml zipfile fallback). Redacts PII before persisting JSON.
"""

import argparse
import json
import re
import sys
import unicodedata
import zipfile
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from academic_work_profiler import build_background_profile

try:
    import defusedxml.ElementTree as ET
except ImportError:  # stdlib fallback when defusedxml is absent
    import xml.etree.ElementTree as ET

MAX_DOCX_XML_BYTES = 10 * 1024 * 1024  # 10 MB guard against zip bombs
NON_ASCII_DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"
_YEAR = r"(?<!\d)(?:19|20)\d{2}(?!\d)"
NON_ASCII_DATE_RANGE = re.compile(
    rf"{_YEAR}[^\S\n]*[{NON_ASCII_DASHES}]|[{NON_ASCII_DASHES}][^\S\n]*{_YEAR}"
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-]{8,14}\d)")

# Multi-domain skill taxonomy -> maps canonical domain names to matching tool keywords
SKILL_TAXONOMY = {
    "Python": ["python", "numpy", "pandas", "scipy", "xarray", "matplotlib", "pyqgis"],
    "GIS & Spatial": ["gis", "arcgis", "arcmap", "qgis", "postgis", "gdal", "rasterio", "geopandas", "spatial analysis"],
    "Remote Sensing & EO": ["remote sensing", "google earth engine", "gee", "envi", "hyperspectral", "multispectral", "lidar", "sar", "insar", "sentinel", "landsat", "drone mapping", "photogrammetry"],
    "Climate & Atmospheric Science": ["climate", "atmospheric", "meteorology", "era5", "netcdf", "grib", "wrf", "cmip6", "precipitation"],
    "Hydrology & Flood Hydraulics": ["hydrology", "hydraulic", "flood", "hec-ras", "tuflow", "infoworks", "stormwater", "catchment", "drainage", "watershed"],
    "Geology & Earth Exploration": ["geology", "stratigraphy", "mineral", "exploration", "borehole", "core logging", "basin analysis", "geotechnical", "structural geology"],
    "Civil & Structural Engineering": ["civil engineering", "autocad", "revit", "boq", "structural", "bearing capacity", "site supervision"],
    "Machine Learning & AI": ["machine learning", "deep learning", "pytorch", "tensorflow", "scikit-learn", "neural network", "llm", "nlp", "rag", "prompt engineering", "structured outputs", "multi-agent"],
    "Data & SQL Analytics": ["sql", "postgresql", "excel", "power bi", "tableau", "r", "stata", "statistics", "forecasting"],
    "Software & Web Engineering": ["javascript", "typescript", "react", "node", "java", "c++", "fortran", "docker", "aws", "azure", "git", "linux", "bash", "ci/cd", "rest api", "rest apis", "html", "css"],
}

# Domain tracks -> suggested search queries if resume matches those skills
DOMAIN_SUGGESTIONS = [
    ("GIS & Spatial", ["GIS Specialist", "GIS Analyst", "GIS Trainee", "Geospatial Analyst"]),
    ("Remote Sensing & EO", ["Remote Sensing Analyst", "Earth Observation Analyst", "Lidar Analyst"]),
    ("Climate & Atmospheric Science", ["Climate Risk Analyst", "Meteorologist", "Weather Forecasting Analyst"]),
    ("Hydrology & Flood Hydraulics", ["Flood Modeller", "Hydraulic Modeller", "Water Resources Engineer", "Catastrophe Analyst"]),
    ("Geology & Earth Exploration", ["Geologist", "Geology GIS Analyst", "Exploration Geologist"]),
    ("Civil & Structural Engineering", ["Graduate Engineer Trainee Civil", "Civil Design Engineer"]),
    ("Machine Learning & AI", ["Machine Learning Engineer", "Data Scientist", "AI Engineer"]),
    ("Data & SQL Analytics", ["Data Analyst", "Quantitative Analyst", "Research Analyst"]),
    ("Software & Web Engineering", ["Software Engineer", "Python Developer", "Backend Developer"]),
]


def _redact_pii(text: str) -> str:
    """Mask emails and phone numbers before surfacing any ATS diagnostic snippet."""
    masked = EMAIL_RE.sub("[email]", text)
    return PHONE_RE.sub("[phone]", masked)


def _extract_docx_header_footer_parts(doc) -> list[str]:
    parts: list[str] = []
    for section in getattr(doc, "sections", []):
        for region in (getattr(section, "header", None), getattr(section, "footer", None)):
            if region is None:
                continue
            for p in getattr(region, "paragraphs", []):
                if p.text.strip():
                    parts.append(p.text)
            for tbl in getattr(region, "tables", []):
                for row in tbl.rows:
                    row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                    if row_txt:
                        parts.append(row_txt)
    return parts


def _extract_docx_text(resolved: Path) -> tuple[str, int, str]:
    total_xml_bytes = 0
    xml_payloads: list[bytes] = []
    with zipfile.ZipFile(resolved) as zf:
        doc_info = zf.getinfo("word/document.xml")
        total_xml_bytes += doc_info.file_size
        if total_xml_bytes > MAX_DOCX_XML_BYTES:
            raise ValueError(f"DOCX XML payload exceeds {MAX_DOCX_XML_BYTES} bytes limit.")
        xml_payloads.append(zf.read(doc_info))

        for name in sorted(zf.namelist()):
            if re.fullmatch(r"word/(?:header|footer)\d*\.xml", name):
                info = zf.getinfo(name)
                total_xml_bytes += info.file_size
                if total_xml_bytes > MAX_DOCX_XML_BYTES:
                    raise ValueError(f"DOCX XML payload exceeds {MAX_DOCX_XML_BYTES} bytes limit.")
                xml_payloads.append(zf.read(info))

    try:
        import docx

        doc = docx.Document(str(resolved))
        parts = _extract_docx_header_footer_parts(doc)
        parts.extend(p.text for p in doc.paragraphs if p.text.strip())
        for tbl in doc.tables:
            for row in tbl.rows:
                row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                if row_txt:
                    parts.append(row_txt)
        return "\n".join(parts), 1, "python-docx"
    except (ImportError, KeyError, ValueError):
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        paras: list[str] = []
        for xml_bytes in xml_payloads:
            root = ET.fromstring(xml_bytes)
            for p_el in root.findall(".//w:p", ns):
                texts = [t.text for t in p_el.findall(".//w:t", ns) if t.text]
                if texts:
                    paras.append("".join(texts))
        return "\n".join(paras), 1, "defused-zipxml"


def extract_resume_text(path: Path) -> tuple[str, int, str]:
    """Extract text layer from PDF or DOCX cleanly and safely."""
    resolved = path.resolve(strict=True)
    if not resolved.is_file():
        raise ValueError(f"Resume path is not a regular file: {resolved.name}")

    suffix = resolved.suffix.lower()
    if suffix == ".docx":
        return _extract_docx_text(resolved)

    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(resolved))
        txt = "\n".join((p.extract_text() or "") for p in reader.pages)
        if not txt.strip():
            raise ValueError(f"Could not extract text layer from PDF '{resolved.name}' (image-only PDF?).")
        return txt, len(reader.pages), "pypdf"

    raise ValueError(f"Unsupported resume format '{suffix}'. Use .pdf or .docx.")


def run_ats_checks(raw_text: str, pages: int) -> dict:
    """Inspect text layer for common ATS defects without persisting raw PII."""
    warnings = []
    emails = EMAIL_RE.findall(raw_text)
    phones = PHONE_RE.findall(raw_text)
    if not emails:
        warnings.append("No literal email extracted from text layer (check icon-only headers).")
    if not phones:
        warnings.append("No literal phone number extracted from text layer.")
    for match in NON_ASCII_DATE_RANGE.finditer(raw_text):
        dash = next(c for c in match.group(0) if c in NON_ASCII_DASHES)
        ls = raw_text.rfind("\n", 0, match.start()) + 1
        le = raw_text.find("\n", match.end())
        line = " ".join(raw_text[ls:(le if le != -1 else len(raw_text))].split())
        warnings.append(f"Non-ASCII date dash U+{ord(dash):04X} in '{_redact_pii(line[:70])}' (replace with '-').")
    if any(unicodedata.category(ch) == "Co" for ch in raw_text):
        warnings.append("Contains Private-Use glyph bullets (harmless visually, can look messy in plain ATS text).")
    if pages > 2:
        warnings.append(f"Resume is {pages} pages; most entry/mid roles prefer 1-2 pages.")
    return {
        "has_email": bool(emails),
        "email_count": len(emails),
        "has_phone": bool(phones),
        "phone_count": len(phones),
        "pages": pages,
        "warnings": warnings,
    }


def detect_experience_years(raw_text: str, explicit_years: float | None = None) -> tuple[float, str]:
    """Estimate post-degree paid years vs fresher/student status."""
    if explicit_years is not None:
        return max(0.0, float(explicit_years)), "explicit_override"
    tl = raw_text.lower()
    m = re.search(
        r"(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:professional\s+|industry\s+|relevant\s+|work\s+)?(?:experience|exp\b)",
        tl,
    )
    if m:
        return float(m.group(1)), "stated_in_summary"
    if any(re.search(rf"\b{re.escape(k)}\b", tl) for k in ["present", "m.sc", "m.tech", "candidate", "intern", "fresher"]):
        return 0.5, "student_or_intern_inferred"
    return 1.0, "default_early_career"


def extract_verification_facts(
    raw_text: str,
    detected_domains: dict[str, list[str]],
    matched_tokens: list[str],
) -> dict:
    """Extract PII-redacted factual signals from resume text for Grill-Me confirmation."""
    redacted_lines = [
        " ".join(_redact_pii(line).split())
        for line in raw_text.splitlines()
        if line.strip()
    ]
    date_ranges: list[str] = []
    exp_signals: list[str] = []
    date_pat = re.compile(
        rf"\b(?:19|20)\d{{2}}\s*[-{NON_ASCII_DASHES}]\s*(?:(?:19|20)\d{{2}}|present|current)\b",
        re.IGNORECASE,
    )
    exp_pat = re.compile(
        r"\b(?:\d+(?:\.\d+)?\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:[a-z]+\s+){0,2}(?:experience|exp)|intern(?:ship)?|fresher|m\.?sc|m\.?tech|b\.?tech|ph\.?d)\b",
        re.IGNORECASE,
    )
    for line in redacted_lines:
        for dm in date_pat.findall(line):
            norm_dm = " ".join(dm.split())
            if norm_dm not in date_ranges:
                date_ranges.append(norm_dm)
        if exp_pat.search(line):
            snippet = line[:140]
            if snippet not in exp_signals:
                exp_signals.append(snippet)

    borderline_domains = {
        dom: hits for dom, hits in detected_domains.items() if len(hits) == 1
    }
    single_mention_skills = [
        tok for tok in sorted(set(matched_tokens))
        if len(re.findall(rf"(?<![a-z0-9]){re.escape(tok.lower())}(?![a-z0-9])", raw_text.lower())) == 1
    ]
    return {
        "date_ranges": date_ranges[:8],
        "experience_signals": exp_signals[:5],
        "borderline_domains": borderline_domains,
        "single_mention_skills": single_mention_skills[:12],
    }


def parse_resume(
    path: Path,
    explicit_years: float | None = None,
    excluded_skills: list[str] | None = None,
    background_context: dict | None = None,
) -> dict:
    """Parse resume text into an anonymized skill, syllabus, work-context & eligibility profile."""
    raw_text, pages, extractor = extract_resume_text(path)
    tl = raw_text.lower()
    ats = run_ats_checks(raw_text, pages)

    detected_domains = {}
    matched_tokens = []
    excluded_set = {e.strip().lower() for e in (excluded_skills or []) if e.strip()}

    for domain, keywords in SKILL_TAXONOMY.items():
        hits = [
            kw.strip() for kw in keywords
            if kw.strip().lower() not in excluded_set
            and re.search(rf"(?<![a-z0-9]){re.escape(kw.strip().lower())}(?![a-z0-9])", tl)
        ]
        if hits:
            detected_domains[domain] = hits
            matched_tokens.extend(hits)

    exp_years, exp_source = detect_experience_years(raw_text, explicit_years)

    sorted_domains = sorted(detected_domains.items(), key=lambda kv: -len(kv[1]))
    suggested_queries = []
    seen_q = set()
    domain_lookup = dict(DOMAIN_SUGGESTIONS)
    for dom, _ in sorted_domains[:4]:
        for q in domain_lookup.get(dom, []):
            if q not in seen_q:
                seen_q.add(q)
                suggested_queries.append(q)

    degrees = re.findall(
        r"(?:M\.Tech|M\.Sc|B\.Tech|B\.Sc|M\.S\.?|B\.S\.?|B\.E\.|B\.A\.|M\.A\.|MCA|BCA|MBA|Ph\.?D)\b",
        raw_text,
    )
    verification_facts = extract_verification_facts(raw_text, detected_domains, matched_tokens)
    background_profile = build_background_profile(
        raw_text,
        excluded_skills=sorted(excluded_set),
        external_context=background_context,
    )

    return {
        "resume_file": path.name,
        "extractor": extractor,
        "experience_years": exp_years,
        "experience_source": exp_source,
        "is_fresher_or_junior": exp_years <= 1.5,
        "degrees": sorted(set(degrees))[:4],
        "detected_domains": detected_domains,
        "skills_flat": sorted(set(matched_tokens)),
        "excluded_skills": sorted(excluded_set),
        "suggested_queries": suggested_queries[:6],
        "ats_check": ats,
        "verification_facts": verification_facts,
        "background_profile": background_profile,
    }


def main():
    ap = argparse.ArgumentParser(description="Parse resume and suggest matching job search queries")
    ap.add_argument("--resume", type=Path, required=True, help="Path to PDF or DOCX resume")
    ap.add_argument("--exp-years", type=float, default=None, help="Override post-degree work experience years")
    ap.add_argument("--exclude", default="", help="Comma-separated skills you do NOT have / want excluded")
    ap.add_argument("--out", type=Path, default=Path("output/profile.json"), help="Output JSON profile path")
    args = ap.parse_args()

    excl = [x.strip() for x in args.exclude.split(",") if x.strip()]
    profile = parse_resume(args.resume, explicit_years=args.exp_years, excluded_skills=excl)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"[OK] Parsed resume ({profile['extractor']}): {args.resume.name}")
    print(f"     Experience Level : {profile['experience_years']} yrs ({profile['experience_source']})")
    print(f"     Detected Skills  : {', '.join(profile['skills_flat'][:15])}")
    print(f"     Suggested Queries: {', '.join(profile['suggested_queries'])}")
    if profile["ats_check"]["warnings"]:
        print("     ATS Warnings:")
        for w in profile["ats_check"]["warnings"]:
            print(f"       - {w}")


if __name__ == "__main__":
    main()
