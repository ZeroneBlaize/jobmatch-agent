#!/usr/bin/env python3
"""
Wikipedia Signs of AI Writing (WP:AISIGNS) Auditor, Article/Preposition Fixer, and Natural Tonality Rewriter.
- Audits & humanizes prose without fabricating claims or metrics.
- Catches AI vocabulary, copula avoidance, trailing -ing fluff, negative parallelisms,
  repeated articles/prepositions ('the the', 'to to'), phonetic 'a'/'an' slips ('a hour', 'an university'),
  and preposition misuse ('discuss about', 'cope up with', 'in a daily basis').
"""

import argparse
import json
import re
import statistics
from pathlib import Path

WP_AI_VOCAB = (
    "delve", "tapestry", "pivotal", "transformative", "showcase", "testament",
    "intricate", "underscore", "foster", "seamless", "robust", "vibrant",
    "multifaceted", "landscape", "realm", "paradigm", "embark", "elevate",
    "harness", "synergy", "comprehensive", "unparalleled", "moreover",
    "furthermore", "additionally",
)

_AN_EXCEPTIONS = frozenset({
    "hour", "hours", "honest", "honestly", "honor", "honors", "honour", "heir", "heirs",
    "mba", "msc", "sql", "html", "http", "https", "llm", "llms", "ssh", "nlp", "xml", "mvp",
    "r", "f", "s", "x",
})
_A_CONSONANT_U_O = frozenset({
    "user", "users", "unique", "unified", "unit", "units", "universe", "university",
    "universities", "useful", "usual", "usually", "european", "url", "urls", "ui", "ux",
    "one", "one-time", "once",
})

_REPEATED_PREP_ART = re.compile(
    r"\b(the|a|an|to|in|on|for|of|with|by|from|at)\s+\1\b",
    re.IGNORECASE,
)

_PREPOSITION_FIXES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\bdiscuss\s+about\b", re.IGNORECASE), "discuss", "Drop 'about' after 'discuss'"),
    (re.compile(r"\bemphasi[sz]e\s+on\b", re.IGNORECASE), "emphasize", "Drop 'on' after 'emphasize'"),
    (re.compile(r"\bcomprise\s+of\b", re.IGNORECASE), "comprise", "Use 'comprise' (not 'comprise of')"),
    (re.compile(r"\bcope\s+up\s+with\b", re.IGNORECASE), "cope with", "Use 'cope with' (not 'cope up with')"),
    (re.compile(r"\bdifferent\s+than\b", re.IGNORECASE), "different from", "Use 'different from' instead of 'different than'"),
    (re.compile(r"\bin\s+a\s+daily\s+basis\b", re.IGNORECASE), "on a daily basis", "Use 'on a daily basis'"),
    (re.compile(r"\bdepends\s+of\b", re.IGNORECASE), "depends on", "Use 'depends on' instead of 'depends of'"),
    (re.compile(r"\bgood\s+in\s+(python|sql|qgis|arcgis|docker|java|react)\b", re.IGNORECASE), r"good at \1", "Use 'good at' with tools/skills"),
    (re.compile(r"\bapply\s+on\s+(a|the|this)\s+(job|role|position|opening)\b", re.IGNORECASE), r"apply for \1 \2", "Use 'apply for' a role/job"),
]

_COPULA_AND_STIFF_FIXES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\b(?:serves|stands|acts|functions)\s+as\s+(a|an|the)\b", re.IGNORECASE), r"is \1", "Replace copula avoidance with 'is'"),
    (re.compile(r"\butilize([sd]?)\b", re.IGNORECASE), r"use\1", "Replace stiff 'utilize' with 'use'"),
    (re.compile(r"\butilizing\b", re.IGNORECASE), "using", "Replace stiff 'utilizing' with 'using'"),
    (re.compile(r"\bleverage([sd]?)\b", re.IGNORECASE), r"use\1", "Replace buzzword 'leverage' with 'use'"),
    (re.compile(r"\bleveraging\b", re.IGNORECASE), "using", "Replace buzzword 'leveraging' with 'using'"),
    (re.compile(r"\bcommence([sd]?)\b", re.IGNORECASE), r"start\1", "Replace 'commence' with 'start'"),
    (re.compile(r"\bin\s+order\s+to\b", re.IGNORECASE), "to", "Shorten 'in order to' to 'to'"),
    (re.compile(r"\bprior\s+to\b", re.IGNORECASE), "before", "Replace 'prior to' with 'before'"),
    (re.compile(r"\bsubsequently\b", re.IGNORECASE), "then", "Replace 'subsequently' with 'then'"),
]

_WP_STRUCTURAL_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bnot\s+only\b.{1,80}\bbut\s+also\b", re.IGNORECASE), "Negative parallelism ('not only ... but also')"),
    (re.compile(r"\bit(?:'s|\s+is)\s+not\s+(?:just|merely)\b.{1,60},\s*it(?:'s|\s+is)\b", re.IGNORECASE), "Balanced antithesis ('it is not just X, it is Y')"),
    (re.compile(r",\s*(?:highlighting|showcasing|underscoring|reflecting|ensuring|solidifying|fostering)\s+[a-z]", re.IGNORECASE), "Superficial trailing '-ing' participle analysis"),
    (re.compile(r"\b(?:marking\s+a\s+pivotal|stands\s+as\s+a\s+testament|rich\s+cultural\s+heritage|broader\s+implications|ever-evolving)\b", re.IGNORECASE), "Wikipedia significance/legacy puffery"),
    (re.compile(r"^\s*(?:In conclusion|Overall|Ultimately),?\s+", re.IGNORECASE | re.MULTILINE), "Formulaic AI transition/conclusion opener"),
]


def _match_case(template: str, replacement: str) -> str:
    if template and template[0].isupper():
        return replacement[0].upper() + replacement[1:]
    return replacement


def _fix_articles(text: str) -> tuple[str, list[str]]:
    issues: list[str] = []

    def _replace_article(match: re.Match[str]) -> str:
        art = match.group(1)
        nxt = match.group(2)
        low_art = art.lower()
        low_nxt = nxt.lower().strip(".,;:!?\"'()")
        if not low_nxt:
            return match.group(0)

        needs_an: bool | None = None
        if low_nxt in _AN_EXCEPTIONS:
            needs_an = True
        elif low_nxt in _A_CONSONANT_U_O or any(low_nxt.startswith(pref) for pref in ("uni", "user", "europ")):
            # "unidentified", "unusual", "under..." take 'an'
            if low_nxt in _A_CONSONANT_U_O or low_nxt.startswith(("univ", "unif", "uniq", "user", "europ")):
                needs_an = False
            else:
                needs_an = True
        elif low_nxt[0] in "aeiou":
            needs_an = True
        elif low_nxt[0].isalpha():
            needs_an = False

        if needs_an is True and low_art == "a":
            fixed = _match_case(art, "an")
            issues.append(f"Article fix: '{art} {nxt}' -> '{fixed} {nxt}'")
            return f"{fixed} {nxt}"
        if needs_an is False and low_art == "an":
            fixed = _match_case(art, "a")
            issues.append(f"Article fix: '{art} {nxt}' -> '{fixed} {nxt}'")
            return f"{fixed} {nxt}"
        return match.group(0)

    out = re.sub(r"\b(a|an)\s+([A-Za-z][A-Za-z0-9.-]*)\b", _replace_article, text, flags=re.IGNORECASE)
    return out, issues


def audit_and_humanize(text: str) -> dict:
    """Audit prose for Wikipedia WP:AISIGNS tells, article/preposition errors, and natural tonality."""
    raw = text or ""
    if not raw.strip():
        return {
            "score": 100,
            "verdict": "natural",
            "ai_tells": [],
            "grammar_issues": [],
            "sentence_burstiness": 0.0,
            "suggestions": ["Provide non-empty prose to audit."],
            "rewritten": raw,
        }

    ai_tells: list[str] = []
    grammar_issues: list[str] = []

    lower = raw.lower()
    flagged_vocab = [w for w in WP_AI_VOCAB if re.search(rf"\b{re.escape(w)}\b", lower)]
    if flagged_vocab:
        ai_tells.append(f"WP:AISIGNS vocabulary: {', '.join(flagged_vocab)}")

    for pat, label in _WP_STRUCTURAL_PATTERNS:
        if pat.search(raw):
            ai_tells.append(label)

    if "\u2014" in raw:
        ai_tells.append("Em-dash overuse (replace heavy dashes with commas or periods)")

    # Apply conservative grammar + plain-word fixes cleanly
    rewritten = raw
    for m in _REPEATED_PREP_ART.finditer(rewritten):
        grammar_issues.append(f"Duplicate word '{m.group(0)}' -> '{m.group(1)}'")
    rewritten = _REPEATED_PREP_ART.sub(lambda m: m.group(1), rewritten)

    rewritten, art_issues = _fix_articles(rewritten)
    grammar_issues.extend(art_issues)

    for pat, repl, desc in _PREPOSITION_FIXES:
        if pat.search(rewritten):
            grammar_issues.append(desc)
            rewritten = pat.sub(lambda m, r=repl: _match_case(m.group(0), m.expand(r)), rewritten)

    for pat, repl, desc in _COPULA_AND_STIFF_FIXES:
        if pat.search(rewritten):
            ai_tells.append(desc)
            rewritten = pat.sub(lambda m, r=repl: _match_case(m.group(0), m.expand(r)), rewritten)

    if "\u2014" in rewritten:
        rewritten = re.sub(r"\s*\u2014\s*", ", ", rewritten)
    rewritten = re.sub(r"^\s*(?:Moreover|Furthermore|Additionally|In conclusion|Overall),?\s+", "", rewritten, flags=re.IGNORECASE | re.MULTILINE)
    rewritten = re.sub(r"[ \t]{2,}", " ", rewritten).strip()

    sentences = [s.strip() for s in re.split(r"[.!?]+", raw) if s.strip()]
    lengths = [len(s.split()) for s in sentences]
    burstiness = round(statistics.pstdev(lengths), 2) if len(lengths) >= 2 else 0.0

    score = 92
    score -= len(flagged_vocab) * 10
    score -= sum(1 for pat, _ in _WP_STRUCTURAL_PATTERNS if pat.search(raw)) * 10
    score -= len(grammar_issues) * 7
    if "\u2014" in raw:
        score -= 6
    if len(sentences) >= 3 and burstiness < 2.2:
        score -= 8
        ai_tells.append("Uniform sentence length (low burstiness; vary short and longer lines)")

    score = max(10, min(98, score))
    verdict = "natural" if score >= 80 else ("needs-polish" if score >= 55 else "ai-heavy")

    suggestions = []
    suggestions.extend(grammar_issues)
    suggestions.extend(ai_tells)
    if not suggestions:
        suggestions.append("Natural human tonality with clean article and preposition flow.")

    return {
        "score": score,
        "verdict": verdict,
        "ai_tells": ai_tells,
        "grammar_issues": grammar_issues,
        "sentence_burstiness": burstiness,
        "suggestions": suggestions,
        "rewritten": rewritten,
    }


def humanize_text(text: str) -> str:
    """Return rewritten prose with AI tells and article/preposition slips cleaned up."""
    return audit_and_humanize(text)["rewritten"]


def main() -> int:
    ap = argparse.ArgumentParser(description="Wikipedia WP:AISIGNS + Article/Preposition Humanizer")
    ap.add_argument("--text", default="", help="Inline text to audit or rewrite")
    ap.add_argument("--file", type=Path, default=None, help="Markdown/text file to audit or rewrite")
    ap.add_argument("--mode", choices=("audit", "rewrite", "edit"), default="rewrite", help="Operation mode")
    ap.add_argument("--json", action="store_true", help="Output structured JSON report")
    args = ap.parse_args()

    if not args.text and args.file is None:
        raise SystemExit("Supply either --text or --file.")

    source = args.text if args.text else args.file.read_text(encoding="utf-8")
    result = audit_and_humanize(source)
    if args.mode == "edit" and args.file is not None:
        args.file.write_text(result["rewritten"], encoding="utf-8")

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif args.mode == "audit":
        print(f"Score: {result['score']}/100 ({result['verdict']})")
        for item in result["suggestions"]:
            print(f" - {item}")
    else:
        print(result["rewritten"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
