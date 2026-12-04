#!/usr/bin/env python3
"""
Universal Resume Parser, ATS Verifier, and Target Role Suggester.
Supports .pdf (pypdf primary, pdftotext fallback) and .docx (python-docx).
"""

import argparse
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

NON_ASCII_DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"
_YEAR = r"(?<!\d)(?:19|20)\d{2}(?!\d)"
NON_ASCII_DATE_RANGE = re.compile(
    rf"{_YEAR}[^\S\n]*[{NON_ASCII_DASHES}]|[{NON_ASCII_DASHES}][^\S\n]*{_YEAR}"
)

# Multi-domain skill taxonomy -> maps canonical skill name to keywords
SKILL_TAXONOMY = {
    "Python": ["python", "numpy", "pandas", "scipy", "xarray", "matplotlib", "pyqgis"],
    "GIS & Spatial": ["gis", "arcgis", "arcmap", "qgis", "postgis", "gdal", "rasterio", "geopandas", "spatial analysis"],
    "Remote Sensing & EO": ["remote sensing", "google earth engine", "gee", "envi", "hyperspectral", "multispectral", "lidar", "sar", "imerg", "drone mapping", "photogrammetry"],
    "Climate & Atmospheric Science": ["climate", "atmospheric", "meteorology", "monsoon", "mjo", "bsiso", "era5", "netcdf", "grib", "wrf", "cmip6"],
    "Hydrology & Flood Hydraulics": ["hydrology", "hydraulic", "flood", "hec-ras", "tuflow", "infoworks", "stormwater", "catchment", "drainage", "watershed"],
    "Geology & Earth Exploration": ["geology", "stratigraphy", "mineral", "exploration", "bauxite", "borehole", "coring", "basin analysis", "geotechnical"],
    "Civil & Structural Engineering": ["civil engineering", "autocad", "revit", "boq", "structural", "bearing capacity", "site supervision"],
    "Machine Learning & AI": ["machine learning", "deep learning", "pytorch", "tensorflow", "scikit-learn", "neural network", "llm", "nlp"],
    "Data & SQL Analytics": ["sql", "postgresql", "excel", "power bi", "tableau", "r ", "stata", "statistics", "forecasting"],
    "Software & Web Engineering": ["javascript", "typescript", "react", "node", "java", "c++", "fortran", "docker", "aws", "azure", "git", "html", "css"],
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


def extract_resume_text(path: Path):
    """Extract text layer from PDF or DOCX cleanly."""
    suffix = path.suffix.lower()
    if suffix == ".docx":
        try:
            import docx
            doc = docx.Document(str(path))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for tbl in doc.tables:
                for row in tbl.rows:
                    parts.append(" | ".join(c.text.strip() for c in row.cells))
            return "\n".join(parts), 1, "python-docx"
        except ImportError:
            import zipfile
            import xml.etree.ElementTree as ET
            with zipfile.ZipFile(path) as zf:
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            paras = []
            for p_el in root.findall(".//w:p", ns):
                texts = [t.text for t in p_el.findall(".//w:t", ns) if t.text]
                if texts:
                    paras.append("".join(texts))
            return "\n".join(paras), 1, "stdlib-zipxml"

    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            txt = "\n".join((p.extract_text() or "") for p in reader.pages)
            if txt.strip():
                return txt, len(reader.pages), "pypdf"
        except Exception:
            pass
        txt = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
            check=True, capture_output=True, text=True, encoding="utf-8", errors="replace"
        ).stdout
        return txt, -1, "pdftotext"

    raise ValueError(f"Unsupported resume format '{suffix}'. Use .pdf or .docx.")


def run_ats_checks(raw_text: str, pages: int):
    """Inspect text layer for common ATS defects."""
    warnings = []
    emails = re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", raw_text)
    phones = re.findall(r"(?:\+?\d[\d\s\-]{8,14}\d)", raw_text)
    if not emails:
        warnings.append("No literal email extracted from text layer (check icon-only headers).")
    if not phones:
        warnings.append("No literal phone number extracted from text layer.")
    for match in NON_ASCII_DATE_RANGE.finditer(raw_text):
        dash = next(c for c in match.group(0) if c in NON_ASCII_DASHES)
        ls = raw_text.rfind("\n", 0, match.start()) + 1
        le = raw_text.find("\n", match.end())
        line = " ".join(raw_text[ls:(le if le != -1 else len(raw_text))].split())
        warnings.append(f"Non-ASCII date dash U+{ord(dash):04X} in '{line[:70]}' (replace with '-').")
    pua = sorted({ch for ch in raw_text if unicodedata.category(ch) == "Co"})
    if pua:
        warnings.append("Contains Private-Use glyph bullets (harmless visually, can look messy in plain ATS text).")
    if pages > 2:
        warnings.append(f"Resume is {pages} pages; most entry/mid roles prefer 1-2 pages.")
    return {"emails": emails[:2], "phones": phones[:2], "pages": pages, "warnings": warnings}


def detect_experience_years(raw_text: str, explicit_years: float | None = None):
    """Estimate post-degree paid years vs fresher/student status."""
    if explicit_years is not None:
        return explicit_years, "explicit_override"
    tl = raw_text.lower()
    m = re.search(r"(\d+)\+?\s+years?\s+of\s+(?:professional\s+|industry\s+|work\s+)?experience", tl)
    if m:
        return float(m.group(1)), "stated_in_summary"
    # Fresh graduate / currently enrolled indicators
    if any(k in tl for k in ["present", "2025-present", "2025 - present", "2026-present", "2026 - present", "m.sc", "m.tech", "candidate", "intern"]):
        return 0.5, "student_or_intern_inferred"
    return 1.0, "default_early_career"


def parse_resume(path: Path, explicit_years: float | None = None, excluded_skills: list[str] | None = None):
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

    # Rank domains by number of matched tools to suggest target job titles
    sorted_domains = sorted(detected_domains.items(), key=lambda kv: -len(kv[1]))
    suggested_queries = []
    seen_q = set()
    domain_lookup = dict(DOMAIN_SUGGESTIONS)
    for dom, _ in sorted_domains[:4]:
        for q in domain_lookup.get(dom, []):
            if q not in seen_q:
                seen_q.add(q)
                suggested_queries.append(q)

    # Extract concise degree hints
    degrees = re.findall(r"(?:M\.Tech|M\.Sc|B\.Tech|B\.Sc|M\.S\.|B\.E\.|MBA|Ph\.?D)[^\n]{0,65}", raw_text)

    return {
        "resume_file": str(path),
        "extractor": extractor,
        "experience_years": exp_years,
        "experience_source": exp_source,
        "is_fresher_or_junior": exp_years <= 1.5,
        "degrees": [d.strip() for d in degrees[:4]],
        "detected_domains": detected_domains,
        "skills_flat": sorted(set(matched_tokens)),
        "excluded_skills": sorted(excluded_set),
        "suggested_queries": suggested_queries[:6],
        "ats_check": ats,
        "raw_excerpt": raw_text[:2500],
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

    print(f"[✓] Parsed resume ({profile['extractor']}): {args.resume.name}")
    print(f"    Experience Level : {profile['experience_years']} yrs ({profile['experience_source']})")
    print(f"    Detected Skills  : {', '.join(profile['skills_flat'][:15])}")
    print(f"    Suggested Queries: {', '.join(profile['suggested_queries'])}")
    if profile["ats_check"]["warnings"]:
        print("    ATS Warnings:")
        for w in profile["ats_check"]["warnings"]:
            print(f"      - {w}")


if __name__ == "__main__":
    main()
