#!/usr/bin/env python3
"""
Academic Background, Batch-Specific Syllabus, Work-Context & True-Fit Profiler.
- Extracts degrees, branches, colleges, and batch years from resume text (PII-free).
- Maps each degree + branch + batch era to its core curriculum subjects and electives
  (accounting for syllabus changes across batches, e.g., pre-2020 vs 2020-2024 CBCS vs 2025+ NEP/updated schemes).
- Accepts optional externally researched syllabus/employer context JSON (--background-context)
  so live institution syllabi and company operational profiles enrich matching cleanly.
- Extracts employer names, roles, project types, and operational work domains.
- Evaluates whether a candidate is genuinely a FIT or NOT A FIT for a given job
  (catching degree restrictions, unrelated clerical/marketing roles, and surfacing
  syllabus-backed or work-context matches beyond literal resume keywords).
"""

from __future__ import annotations

import re
from typing import Any

NON_ASCII_DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"
_DASH_CLASS = f"-{NON_ASCII_DASHES}"

# Batch-aware curriculum catalog keyed by canonical branch -> era rules.
# Each era defines mandatory core subjects (high confidence), selectable electives
# (confirmed via Grill-Me), curriculum-backed skill tokens, and unlocked job titles.
BRANCH_SYLLABUS_CATALOG: dict[str, dict[str, Any]] = {
    "climate_atmospheric": {
        "label": "Climate Science & Atmospheric Technology",
        "branch_patterns": (
            "climate science",
            "atmospheric science",
            "meteorology",
            "oceanography",
            "earth, ocean",
            "earth and climate",
        ),
        "eras": [
            {
                "name": "2025+ Updated Computational Climate Curriculum",
                "min_start_year": 2025,
                "core_subjects": [
                    "Physics of Weather and Climate Systems",
                    "Science of Climate Change",
                    "Dynamics of Atmosphere and Ocean",
                    "Simulation of Atmosphere and Ocean Processes",
                    "Instrumentation and Observation Systems",
                    "Weather Analysis and Forecasting Lab",
                    "Programming and Computational Lab",
                    "Modelling and Visualization Lab",
                ],
                "elective_subjects": [
                    "Mesoscale Atmospheric Modeling (WRF)",
                    "Satellite Oceanography and Meteorology",
                    "Tropical Climate Dynamics and Variability",
                    "Weather and Climate Extremes",
                    "Urban Weather and Climate",
                    "Planetary Boundary Layer",
                    "Atmospheric Aerosols and Climate",
                    "Ocean Circulation and Wave Modeling",
                    "Data Assimilation",
                    "Sea Level Science",
                ],
                "curriculum_tokens": [
                    "weather forecasting",
                    "climate modeling",
                    "atmospheric dynamics",
                    "oceanography",
                    "synoptic",
                    "numerical weather prediction",
                    "nwp",
                    "satellite meteorology",
                    "climate risk",
                    "meteorology",
                    "extreme weather",
                    "data visualization",
                    "time series",
                    "instrumentation",
                ],
            },
            {
                "name": "Pre-2025 Atmospheric & Climate Curriculum",
                "min_start_year": 1990,
                "core_subjects": [
                    "Atmospheric Physics and Thermodynamics",
                    "Dynamic Meteorology",
                    "Physical Oceanography",
                    "Synoptic Meteorology",
                    "Climate Variability and Change",
                    "Statistical Methods in Meteorology",
                ],
                "elective_subjects": [
                    "Remote Sensing in Meteorology",
                    "Monsoon Dynamics",
                    "Air Pollution Meteorology",
                    "Numerical Weather Prediction",
                ],
                "curriculum_tokens": [
                    "meteorology",
                    "atmospheric dynamics",
                    "climate risk",
                    "synoptic",
                    "oceanography",
                    "time series",
                ],
            },
        ],
        "unlocked_queries": [
            "Climate Risk Analyst",
            "Atmospheric Research Scientist",
            "Meteorologist",
            "Weather Forecasting Analyst",
            "Catastrophe Modeling Analyst",
            "Air Quality Consultant",
            "Renewable Energy Resource Assessment Analyst",
        ],
    },
    "civil_engineering": {
        "label": "Civil Engineering",
        "branch_patterns": (
            "civil engineering",
            "civil & environmental",
            "structural engineering",
            "water resources engineering",
        ),
        "eras": [
            {
                "name": "2020-2025 Autonomous CBCS / Outcome-Based Civil Curriculum",
                "min_start_year": 2020,
                "core_subjects": [
                    "Fluid Mechanics and Open-Channel Hydraulics",
                    "Hydrology and Water Resources Engineering",
                    "Geotechnical Engineering (Soil Mechanics and Foundations)",
                    "Surveying and Geomatics",
                    "Transportation Engineering (Highway and Traffic Engineering)",
                    "Environmental Engineering (Water Supply and Wastewater)",
                    "Structural Analysis, RCC and Steel Design",
                    "Construction Management, Estimating, Costing and BOQ",
                    "Computer-Aided Civil Design (CAD)",
                ],
                "elective_subjects": [
                    "Urban Drainage and Stormwater Management",
                    "Remote Sensing and GIS in Civil Engineering",
                    "Disaster Management and Climate Resilience",
                    "Pavement Design and Highway Safety",
                    "Ground Improvement Techniques",
                    "Irrigation and Hydraulic Structures",
                ],
                "curriculum_tokens": [
                    "hydrology",
                    "hydraulics",
                    "water resources",
                    "stormwater",
                    "drainage",
                    "flood",
                    "geotechnical",
                    "soil mechanics",
                    "foundation",
                    "surveying",
                    "geomatics",
                    "transportation",
                    "highway",
                    "traffic",
                    "environmental engineering",
                    "boq",
                    "estimation",
                    "costing",
                    "qa/qc",
                    "construction",
                    "structural",
                    "cad",
                ],
            },
            {
                "name": "Pre-2020 Traditional Civil Engineering Curriculum",
                "min_start_year": 1980,
                "core_subjects": [
                    "Fluid Mechanics",
                    "Hydrology and Irrigation",
                    "Soil Mechanics and Foundation Engineering",
                    "Surveying",
                    "Highway Engineering",
                    "Environmental Engineering",
                    "Structural Analysis and Design",
                    "Estimating and Costing",
                ],
                "elective_subjects": [
                    "Water Resources Planning",
                    "Bridge Engineering",
                    "Town Planning",
                ],
                "curriculum_tokens": [
                    "hydrology",
                    "hydraulics",
                    "geotechnical",
                    "surveying",
                    "highway",
                    "boq",
                    "structural",
                    "construction",
                ],
            },
        ],
        "unlocked_queries": [
            "Flood Modeller",
            "Water Resources Engineer",
            "Hydraulic Modeller",
            "GIS Analyst",
            "Transportation Analyst",
            "Traffic Engineer",
            "Geotechnical Engineer",
            "Civil Project Engineer",
            "Quantity Surveyor",
        ],
    },
    "geology_geophysics": {
        "label": "Geology / Geophysics / Earth Sciences",
        "branch_patterns": (
            "geology",
            "geophysics",
            "earth sciences",
            "geoinformatics",
            "remote sensing",
        ),
        "eras": [
            {
                "name": "Modern Quantitative Earth Sciences Curriculum",
                "min_start_year": 2015,
                "core_subjects": [
                    "Stratigraphy and Structural Geology",
                    "Remote Sensing and GIS",
                    "Hydrogeology",
                    "Geophysical Inversion and Borehole Logging",
                ],
                "elective_subjects": [
                    "Engineering Geology",
                    "Basin Analysis",
                    "Geostatistics",
                ],
                "curriculum_tokens": [
                    "geology",
                    "stratigraphy",
                    "borehole",
                    "hydrogeology",
                    "gis",
                    "remote sensing",
                    "geostatistics",
                ],
            },
        ],
        "unlocked_queries": [
            "Geoscience Analyst",
            "GIS Analyst",
            "Hydrogeologist",
            "Remote Sensing Analyst",
        ],
    },
    "computer_science_data": {
        "label": "Computer Science / Data Science / IT",
        "branch_patterns": (
            "computer science",
            "information technology",
            "software engineering",
            "data science",
            "artificial intelligence",
        ),
        "eras": [
            {
                "name": "2020+ CS & Data Engineering Curriculum",
                "min_start_year": 2020,
                "core_subjects": [
                    "Data Structures and Algorithms",
                    "Database Management Systems (SQL)",
                    "Operating Systems and Computer Networks",
                    "Software Engineering and Testing",
                ],
                "elective_subjects": [
                    "Distributed Systems",
                    "Cloud Computing",
                    "Data Mining and Warehousing",
                ],
                "curriculum_tokens": [
                    "algorithms",
                    "data structures",
                    "sql",
                    "dbms",
                    "operating systems",
                    "distributed systems",
                    "rest apis",
                ],
            },
        ],
        "unlocked_queries": [
            "Software Engineer",
            "Python Developer",
            "Data Engineer",
            "Backend Developer",
            "Data Analyst",
        ],
    },
    "mechanical_electrical": {
        "label": "Mechanical / Electrical Engineering",
        "branch_patterns": (
            "mechanical engineering",
            "electrical engineering",
            "electronics engineering",
        ),
        "eras": [
            {
                "name": "Core Mechanical / Electrical Curriculum",
                "min_start_year": 1990,
                "core_subjects": [
                    "Thermodynamics and Heat Transfer",
                    "Fluid Mechanics / Control Systems",
                    "CAD / Simulation Modeling",
                ],
                "elective_subjects": [
                    "Renewable Energy Systems",
                    "CFD / Finite Element Analysis",
                ],
                "curriculum_tokens": [
                    "thermodynamics",
                    "cfd",
                    "cad",
                    "renewable energy",
                    "simulation",
                ],
            },
        ],
        "unlocked_queries": [
            "Simulation Engineer",
            "Energy Analyst",
            "Graduate Engineer Trainee",
        ],
    },
}

# Work-activity and project-context cues extracted from employer descriptions & projects.
WORK_CONTEXT_SIGNALS: dict[str, dict[str, Any]] = {
    "civil_highway_infrastructure": {
        "label": "Highway, Road & Civil Infrastructure Execution",
        "triggers": (
            "infrastructure",
            "boq",
            "bills of quantities",
            "rate analyses",
            "contractor measurement",
            "construction",
            "qa/qc",
            "road",
            "highway",
            "culvert",
            "bridge",
            "pipeline",
            "earthwork",
            "utility shifting",
        ),
        "work_tokens": [
            "boq",
            "cost control",
            "qa/qc",
            "construction",
            "infrastructure",
            "civil engineering",
            "site supervision",
            "highway",
            "project controls",
            "geo-tagged reporting",
        ],
        "unlocked_queries": [
            "Civil Project Engineer",
            "Highway Engineer",
            "Infrastructure Engineer",
            "Project Controls Engineer",
        ],
    },
    "traffic_transportation_modeling": {
        "label": "Urban Traffic Simulation & Transportation Analytics",
        "triggers": (
            "traffic simulation",
            "vehicular flow",
            "signal timings",
            "queue lengths",
            "arterial corridors",
            "congestion",
            "traffic management",
        ),
        "work_tokens": [
            "traffic modeling",
            "transportation",
            "simulation",
            "optimization",
            "scenario analysis",
            "data analytics",
        ],
        "unlocked_queries": [
            "Traffic Engineer",
            "Transportation Analyst",
            "Mobility Data Analyst",
        ],
    },
    "subsurface_geotechnical_gis": {
        "label": "Subsurface Geospatial & Geotechnical Modeling",
        "triggers": (
            "borehole",
            "bearing capacity",
            "subsurface",
            "digital elevation model",
            "dem",
            "reduced level",
            "drilling profile",
            "spatial interpolation",
            "coordinate correction",
        ),
        "work_tokens": [
            "geotechnical",
            "borehole",
            "bearing capacity",
            "dem",
            "qgis",
            "gis",
            "spatial interpolation",
            "3d geological modeling",
            "geospatial",
        ],
        "unlocked_queries": [
            "Geospatial Analyst",
            "GIS Analyst",
            "Geotechnical Engineer",
            "Geoscience Analyst",
        ],
    },
    "climate_geophysical_pipelines": {
        "label": "Large-Scale Climate & Geophysical Data Pipelines",
        "triggers": (
            "era5",
            "imerg",
            "olr",
            "netcdf",
            "reanalysis",
            "butterworth",
            "mssa",
            "bsiso",
            "intraseasonal",
            "fortran",
            "precipitation",
            "spatiotemporal",
        ),
        "work_tokens": [
            "era5",
            "imerg",
            "netcdf",
            "fortran",
            "climate",
            "atmospheric",
            "precipitation",
            "time series",
            "signal processing",
            "data quality",
            "scientific computing",
        ],
        "unlocked_queries": [
            "Climate Risk Analyst",
            "Atmospheric Research Scientist",
            "Flood Modeller",
            "Catastrophe Modeling Analyst",
            "Scientific Python Developer",
        ],
    },
}

# Hard degree-gate patterns in job titles/descriptions that disqualify mismatched branches.
DEGREE_RESTRICTION_RULES: list[tuple[re.Pattern[str], set[str], str]] = [
    (
        re.compile(
            r"(?:computer\s+science\s+(?:or\s+ai|only)|cs\s*/\s*it\s+only|b\.?tech\s+in\s+(?:cse|cs|it)\s+only)",
            re.IGNORECASE,
        ),
        {"computer_science_data"},
        "JD restricts degree to Computer Science / IT / AI only",
    ),
    (
        re.compile(
            r"\b(?:chartered\s+accountant|ca\s+qualified|mbbs|b\.?pharm|ll\.?b|company\s+secretary)\b",
            re.IGNORECASE,
        ),
        set(),
        "JD requires a non-engineering licensed degree (CA/MBBS/Law/Pharmacy)",
    ),
]

# Non-technical / clerical / marketing role titles that should not pass as ELIGIBLE
# for a technical engineering/scientific candidate unless explicitly targeted.
UNRELATED_ROLE_TITLE_RE = re.compile(
    r"\b(?:copywriter|office\s+assistant|executive\s+assistant|virtual\s+assistant|"
    r"product\s+marketing|social\s+media|content\s+writer|cold\s+call|telecaller|"
    r"recruiter|talent\s+acquisition|people\s+lead|hr\s+generalist|account\s+executive|"
    r"business\s+development\s+representative|sdr\b|bdr\b|communications\s+manager|"
    r"customer\s+support\s+representative)\b",
    re.IGNORECASE,
)


def _has_token(text: str, token: str) -> bool:
    t = token.strip().lower()
    if not t:
        return False
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", text))


def _select_era(branch_key: str, batch_start: int | None) -> dict[str, Any]:
    spec = BRANCH_SYLLABUS_CATALOG[branch_key]
    eras = sorted(spec["eras"], key=lambda e: -int(e["min_start_year"]))
    if batch_start is None:
        return eras[0]
    for era in eras:
        if batch_start >= int(era["min_start_year"]):
            return era
    return eras[-1]


def extract_education_entries(raw_text: str) -> list[dict[str, Any]]:
    """Parse degree, branch, institution, and batch years from resume text (PII-free)."""
    lines = [" ".join(ln.split()) for ln in raw_text.splitlines() if ln.strip()]
    deg_re = re.compile(
        r"\b(M\.?Tech|M\.?Sc|B\.?Tech|B\.?Sc|B\.?E\.?|M\.?S\.?|B\.?S\.?|MBA|MCA|Ph\.?D)\b",
        re.IGNORECASE,
    )
    batch_re = re.compile(rf"\b((?:19|20)\d{{2}})\s*[{_DASH_CLASS}]\s*((?:19|20)\d{{2}}|present|current)\b", re.IGNORECASE)
    inst_re = re.compile(
        r"\b(IIT|NIT|IIIT|IISc|Institute\s+of\s+Technology|College\s+of\s+Engineering|University|School\s+of)\b",
        re.IGNORECASE,
    )

    entries: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    for idx, line in enumerate(lines):
        dm = deg_re.search(line)
        if not dm:
            continue
        # Skip thesis/project subtitle lines if they just say "M.Tech Thesis |"
        if re.search(r"\bthesis\b|\bproject\b", line, re.IGNORECASE) and not batch_re.search(line):
            continue

        degree_raw = dm.group(1)
        bm = batch_re.search(line)
        if not bm and idx + 1 < len(lines):
            bm = batch_re.search(lines[idx + 1])

        batch_start = int(bm.group(1)) if bm else None
        batch_end_raw = bm.group(2) if bm else None
        batch_label = f"{bm.group(1)}-{bm.group(2)}" if bm else "unspecified"

        # Look for institution name on the same or immediate next line
        institution = ""
        if inst_re.search(line):
            institution = line
        elif idx + 1 < len(lines) and inst_re.search(lines[idx + 1]):
            institution = re.sub(r"\b(?:CGPA|GPA|Score|Percentage)\b.*$", "", lines[idx + 1], flags=re.IGNORECASE).strip(" |-")

        # Identify canonical branch from line + next line
        window = f"{line} {lines[idx + 1] if idx + 1 < len(lines) else ''}".lower()
        branch_key = None
        branch_label = ""
        for bkey, bspec in BRANCH_SYLLABUS_CATALOG.items():
            if any(pat in window for pat in bspec["branch_patterns"]):
                branch_key = bkey
                branch_label = bspec["label"]
                break

        # Extract human branch phrase after "in ..." if present
        in_m = re.search(rf"\bin\s+([A-Za-z&/, ]{{3,60}}?)(?:\s+(?:19|20)\d{{2}}|\s*[{_DASH_CLASS}]|$)", line, re.IGNORECASE)
        branch_text = in_m.group(1).strip() if in_m else (branch_label or "General Engineering / Science")

        dedup = (degree_raw.lower().replace(".", ""), branch_text.lower())
        if dedup in seen_keys:
            continue
        seen_keys.add(dedup)

        era = _select_era(branch_key, batch_start) if branch_key else None
        entries.append({
            "degree": degree_raw,
            "branch": branch_text,
            "branch_key": branch_key,
            "institution": institution[:120],
            "batch_start": batch_start,
            "batch_end": batch_end_raw,
            "batch": batch_label,
            "syllabus_era": era["name"] if era else "Unmapped syllabus",
            "core_subjects": list(era["core_subjects"]) if era else [],
            "elective_subjects": list(era["elective_subjects"]) if era else [],
            "curriculum_tokens": list(era["curriculum_tokens"]) if era else [],
        })

    return entries


def extract_work_and_project_context(raw_text: str) -> dict[str, Any]:
    """Extract employers, role titles, and operational work/project domains from resume text."""
    lines = [" ".join(ln.split()) for ln in raw_text.splitlines() if ln.strip()]
    tl = raw_text.lower()

    employers: list[dict[str, Any]] = []
    org_re = re.compile(
        r"\b([A-Z][A-Za-z0-9&.,' -]{2,60}?(?:Pvt\.?\s*Ltd\.?|Private\s+Limited|Limited|Ltd\.?|Inc\.?|LLC|LLP|Corp\.?|Corporation|Solutions|Technologies|Infrastructures?|Consulting|Labs))\b"
    )
    month_range_re = re.compile(
        rf"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(?:19|20)\d{{2}}\s*[{_DASH_CLASS}]\s*(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(?:19|20)\d{{2}}|Present|Current)\b",
        re.IGNORECASE,
    )

    seen_orgs: set[str] = set()
    for idx, line in enumerate(lines):
        om = org_re.search(line)
        if not om:
            continue
        org_name = " ".join(om.group(1).split()).strip(" ,|-")
        # Ignore header lines like "Candidate for: ..."
        if re.search(r"\bcandidate\s+for\b", line, re.IGNORECASE):
            continue
        if org_name.lower() in seen_orgs:
            continue
        seen_orgs.add(org_name.lower())

        tm = month_range_re.search(line)
        role_title = ""
        if idx + 1 < len(lines) and len(lines[idx + 1]) < 95:
            role_title = lines[idx + 1]
        employers.append({
            "organization": org_name,
            "role_context": role_title[:90],
            "tenure": tm.group(0) if tm else "",
            "sector_notes": "",
        })

    matched_contexts: list[dict[str, Any]] = []
    work_tokens: set[str] = set()
    unlocked_queries: list[str] = []

    for ckey, cspec in WORK_CONTEXT_SIGNALS.items():
        hits = [t for t in cspec["triggers"] if _has_token(tl, t)]
        if len(hits) >= 2:
            matched_contexts.append({
                "id": ckey,
                "label": cspec["label"],
                "evidence_hits": hits[:8],
                "tokens": list(cspec["work_tokens"]),
            })
            work_tokens.update(cspec["work_tokens"])
            for q in cspec["unlocked_queries"]:
                if q not in unlocked_queries:
                    unlocked_queries.append(q)

    return {
        "employers": employers[:6],
        "work_contexts": matched_contexts,
        "work_tokens": sorted(work_tokens),
        "unlocked_queries": unlocked_queries,
    }


def merge_external_background_context(
    background: dict[str, Any],
    external_context: dict[str, Any] | None,
) -> dict[str, Any]:
    """Merge optional user- or web-researched syllabus & employer context JSON."""
    if not external_context:
        return background

    merged = {
        **background,
        "education": [dict(e) for e in background.get("education", [])],
        "employers": [dict(e) for e in background.get("employers", [])],
        "core_subjects": list(background.get("core_subjects", [])),
        "confirmed_electives": list(background.get("confirmed_electives", [])),
        "curriculum_tokens": list(background.get("curriculum_tokens", [])),
        "work_tokens": list(background.get("work_tokens", [])),
        "background_suggested_queries": list(background.get("background_suggested_queries", [])),
        "external_research_notes": list(background.get("external_research_notes", [])),
    }

    for sub in external_context.get("extra_core_subjects", []):
        s = str(sub).strip()
        if s and s not in merged["core_subjects"]:
            merged["core_subjects"].append(s)

    for elec in external_context.get("confirmed_electives", []):
        s = str(elec).strip()
        if s and s not in merged["confirmed_electives"]:
            merged["confirmed_electives"].append(s)

    for tok in external_context.get("extra_curriculum_tokens", []):
        t = str(tok).strip().lower()
        if t and t not in merged["curriculum_tokens"]:
            merged["curriculum_tokens"].append(t)

    for tok in external_context.get("extra_work_tokens", []):
        t = str(tok).strip().lower()
        if t and t not in merged["work_tokens"]:
            merged["work_tokens"].append(t)

    for emp_note in external_context.get("employer_profiles", []):
        if not isinstance(emp_note, dict):
            continue
        org = str(emp_note.get("organization") or "").strip()
        sector = str(emp_note.get("sector_notes") or "").strip()
        matched_emp = False
        for existing in merged["employers"]:
            if org and org.lower() in existing.get("organization", "").lower():
                existing["sector_notes"] = sector
                matched_emp = True
                break
        if not matched_emp and org:
            merged["employers"].append({
                "organization": org,
                "role_context": str(emp_note.get("role_context") or ""),
                "tenure": str(emp_note.get("tenure") or ""),
                "sector_notes": sector,
            })

    for q in external_context.get("extra_queries", []):
        qs = str(q).strip()
        if qs and qs not in merged["background_suggested_queries"]:
            merged["background_suggested_queries"].append(qs)

    for note in external_context.get("research_notes", []):
        ns = str(note).strip()
        if ns and ns not in merged["external_research_notes"]:
            merged["external_research_notes"].append(ns)

    merged["curriculum_tokens"] = sorted(set(merged["curriculum_tokens"]))
    merged["work_tokens"] = sorted(set(merged["work_tokens"]))
    return merged


def build_background_profile(
    raw_text: str,
    excluded_skills: list[str] | None = None,
    external_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build complete college + batch-syllabus + employer/work profile from resume text."""
    excluded_set = {e.strip().lower() for e in (excluded_skills or []) if e.strip()}
    education = extract_education_entries(raw_text)
    work = extract_work_and_project_context(raw_text)

    core_subjects: list[str] = []
    elective_candidates: list[str] = []
    curriculum_tokens: set[str] = set()
    branch_keys: list[str] = []
    unlocked_queries: list[str] = []

    for ed in education:
        bkey = ed.get("branch_key")
        if bkey and bkey not in branch_keys:
            branch_keys.append(bkey)
            for q in BRANCH_SYLLABUS_CATALOG[bkey]["unlocked_queries"]:
                if q not in unlocked_queries:
                    unlocked_queries.append(q)
        for s in ed.get("core_subjects", []):
            if s not in core_subjects:
                core_subjects.append(s)
        for e in ed.get("elective_subjects", []):
            if e not in elective_candidates:
                elective_candidates.append(e)
        for tok in ed.get("curriculum_tokens", []):
            if tok.lower() not in excluded_set:
                curriculum_tokens.add(tok.lower())

    for q in work.get("unlocked_queries", []):
        if q not in unlocked_queries:
            unlocked_queries.append(q)

    work_tokens = sorted(t for t in work.get("work_tokens", []) if t.lower() not in excluded_set)

    profile = {
        "education": education,
        "branch_keys": branch_keys,
        "core_subjects": core_subjects,
        "elective_candidates": elective_candidates,
        "confirmed_electives": [],
        "curriculum_tokens": sorted(curriculum_tokens),
        "employers": work.get("employers", []),
        "work_contexts": work.get("work_contexts", []),
        "work_tokens": work_tokens,
        "background_suggested_queries": unlocked_queries,
        "external_research_notes": [],
    }
    return merge_external_background_context(profile, external_context)


def evaluate_background_fit(
    profile: dict[str, Any],
    job: dict[str, Any],
    direct_skill_hits: list[str],
    can_apply_base: str,
) -> dict[str, Any]:
    """Determine true candidate fit using resume skills, degree/batch syllabus, and work context."""
    bg = profile.get("background_profile") or {}
    branch_keys = set(bg.get("branch_keys", []))
    curriculum_tokens = [t.lower() for t in bg.get("curriculum_tokens", [])]
    work_tokens = [t.lower() for t in bg.get("work_tokens", [])]
    excluded = {e.strip().lower() for e in profile.get("excluded_skills", [])}

    title = str(job.get("title") or "")
    jd_text = str(job.get("jd_text") or "")
    title_l = title.lower()
    combo_l = f"{title_l} {jd_text.lower()}"

    # 1. Hard degree restriction check (e.g., "Computer Science or AI Only")
    for pat, allowed_branches, reason in DEGREE_RESTRICTION_RULES:
        if pat.search(combo_l):
            if branch_keys and not (branch_keys & allowed_branches):
                return {
                    "fit_verdict": "NOT_A_FIT",
                    "fit_reason": reason,
                    "degree_mismatch": True,
                    "matched_syllabus": [],
                    "matched_work_context": [],
                }

    # 2. Unrelated non-technical role title check (e.g., Office Assistant, Copywriter)
    active_queries_l = [str(q).lower() for q in profile.get("suggested_queries", [])]
    if UNRELATED_ROLE_TITLE_RE.search(title_l):
        title_explicitly_requested = any(
            tok in title_l for q in active_queries_l for tok in q.split() if len(tok) > 4
        )
        if not title_explicitly_requested:
            return {
                "fit_verdict": "NOT_A_FIT",
                "fit_reason": "Role function is outside candidate's engineering/scientific background",
                "degree_mismatch": False,
                "matched_syllabus": [],
                "matched_work_context": [],
            }

    direct_set = {s.lower() for s in direct_skill_hits}
    matched_syllabus = [
        t for t in curriculum_tokens
        if t not in excluded and t not in direct_set and _has_token(combo_l, t)
    ]
    matched_work = [
        t for t in work_tokens
        if t not in excluded and t not in direct_set and _has_token(combo_l, t)
    ]

    if can_apply_base == "STRETCH":
        verdict = "STRETCH"
        if matched_syllabus or matched_work:
            reason = "Strong degree/work background alignment, but seniority/years exceed current level"
        else:
            reason = "Seniority or experience requirement exceeds current level"
    elif len(direct_skill_hits) >= 2:
        verdict = "STRONG_FIT"
        reason = "Direct resume skills + matching academic/work background"
    elif matched_syllabus or matched_work:
        verdict = "CURRICULUM_FIT"
        reason = "Fits batch-syllabus coursework and/or employer domain context (confirm depth before applying)"
    elif len(direct_skill_hits) == 1:
        verdict = "PARTIAL_FIT"
        reason = "Single skill overlap; review full JD requirements carefully"
    else:
        verdict = "NOT_A_FIT"
        reason = "No direct skill, batch-syllabus, or work-domain overlap found in JD"

    return {
        "fit_verdict": verdict,
        "fit_reason": reason,
        "degree_mismatch": False,
        "matched_syllabus": matched_syllabus[:6],
        "matched_work_context": matched_work[:6],
    }
