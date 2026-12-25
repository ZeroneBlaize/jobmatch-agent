#!/usr/bin/env python3
"""
Scrapling Live Job Scraper & Real JD Verifier.
- Enforces SCRAPLING_INTERNAL_REQUESTS=0 (SSRF guard) and strict http(s) public URL checks.
- Dual-tier Scrapling engine (--engine auto|http|stealth|playwright):
  1) Fast TLS-impersonated HTTP stealth (FetcherSession) with safe redirects and TLS verification.
  2) Automatic escalation to browser stealth (AsyncStealthySession) on JS/anti-bot walls when available.
- Visits each posting URL to inspect the actual Job Description text (never guessing from title).
- Drops removed (HTTP 404/410) and closed ('No longer accepting applications') posts.
- If a detail fetch is rate-limited (429/403/999), marks jd_verified=False and stores a transparent
  General Role Description fallback instead of fabricating JD claims.
"""

import os

os.environ.setdefault("SCRAPLING_INTERNAL_REQUESTS", "0")

import argparse
import asyncio
import ipaddress
import json
import logging
import random
import re
import time
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode, urlparse, urlunparse

logger = logging.getLogger(__name__)

RETRYABLE_STATUSES = frozenset({408, 429, 500, 502, 503, 504})
CHALLENGE_STATUSES = frozenset({403, 429, 999})
SUPPORTED_ENGINES = ("auto", "http", "stealth", "playwright")
SUPPORTED_SOURCES = ("auto", "linkedin", "startups", "remotive", "remoteok", "himalayas", "arbeitnow", "all")
_JD_SELECTORS = (
    ".show-more-less-html__markup",
    ".description__text .show-more-less-html__markup",
    ".decorated-job-posting__details",
    "[data-testid='expandable-text-box']",
    ".job-description",
    "[class*='job-description']",
)
_NOISE_TAGS = ("script", "style", "noscript", "svg", "nav", "footer", "aside")


def compute_retry_delay_ms(
    headers: dict[str, str] | None,
    attempt: int,
    base_delay_ms: int = 3000,
    max_delay_ms: int = 30000,
) -> int:
    """Honor upstream Retry-After header when present; else capped exponential backoff with jitter."""
    norm = {k.lower(): v for k, v in (headers or {}).items()}
    retry_after = norm.get("retry-after", "").strip()
    if retry_after:
        try:
            sec = float(retry_after)
            if sec >= 0:
                return min(int(sec * 1000), max(max_delay_ms, int(sec * 1000)))
        except ValueError:
            try:
                target_ts = parsedate_to_datetime(retry_after).timestamp()
                return max(0, min(int((target_ts - time.time()) * 1000), max_delay_ms))
            except (TypeError, ValueError, OverflowError, OSError) as exc:
                logger.debug("Unparseable Retry-After HTTP-date %r: %s", retry_after, exc)
    cap = min(base_delay_ms * (2 ** attempt), max_delay_ms)
    return random.randint(max(500, cap // 2), max(500, cap))


class _JobPageParser(HTMLParser):
    """Zero-dependency fallback HTML parser when lxml/Selector cannot parse malformed input."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._jd_depth = 0
        self.body_chunks: list[str] = []
        self.jd_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._skip_depth += 1
            return
        if self._jd_depth > 0:
            self._jd_depth += 1
        else:
            attr_dict = dict(attrs)
            classes = (attr_dict.get("class") or "").split()
            if "show-more-less-html__markup" in classes:
                self._jd_depth = 1

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if self._jd_depth > 0:
            self._jd_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        self.body_chunks.append(cleaned)
        if self._jd_depth > 0:
            self.jd_chunks.append(cleaned)


def parse_job_html(raw_html: str) -> tuple[str, str]:
    """Extract normalized body text and dedicated JD container text via Scrapling Selector."""
    if not raw_html or not raw_html.strip():
        return "", ""
    try:
        from scrapling.parser import Selector

        doc = Selector(raw_html)
        jd_text = ""
        for sel in _JD_SELECTORS:
            nodes = doc.css(sel)
            if nodes:
                candidate = " ".join(
                    nodes[0].get_all_text(separator=" ", strip=True, ignore_tags=("script", "style", "noscript")).split()
                )
                if candidate:
                    jd_text = candidate
                    break

        body_root = doc.css("body")
        target = body_root[0] if body_root else doc
        body_text = " ".join(
            target.get_all_text(separator=" ", strip=True, ignore_tags=_NOISE_TAGS).split()
        )
        if body_text or jd_text:
            return body_text, jd_text
    except (ImportError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
        logger.debug("Scrapling Selector failed; falling back to stdlib HTMLParser: %s", exc)

    parser = _JobPageParser()
    parser.feed(raw_html)
    parser.close()
    return " ".join(parser.body_chunks), " ".join(parser.jd_chunks)


def _is_blocked_internal_host(hostname: str) -> bool:
    host = (hostname or "").strip().lower().rstrip(".")
    if not host:
        return True
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local") or host.endswith(".internal"):
        return True
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified
    except ValueError:
        return False


def clean_url(url: str) -> str:
    """Validate public http(s) scheme and strip query/tracking parameters safely."""
    if not url:
        return ""
    p = urlparse(url.strip())
    if p.scheme.lower() not in ("http", "https") or not p.netloc:
        return ""
    if _is_blocked_internal_host(p.hostname or ""):
        return ""
    return urlunparse((p.scheme.lower(), p.netloc, p.path, "", "", ""))


def build_search_url(query: str, location: str, is_entry: bool, guest_api: bool = False) -> str:
    """Construct properly percent-encoded public job search URL."""
    params = {
        "keywords": query,
        "location": location,
        "f_TPR": "r2592000",
    }
    if is_entry:
        params["f_E"] = "1,2"
    base = (
        "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
        if guest_api
        else "https://www.linkedin.com/jobs/search"
    )
    return f"{base}?{urlencode(params)}"


def parse_search_cards(
    raw_html: str,
    query: str,
    default_location: str,
    is_entry: bool,
    max_per_query: int = 8,
    seen: set[tuple[str, str]] | None = None,
) -> list[dict]:
    """Extract normalized job cards from search HTML using Scrapling Selector."""
    if not raw_html or not raw_html.strip():
        return []
    from scrapling.parser import Selector

    doc = Selector(raw_html)
    cards = doc.css(".base-card")
    if not cards:
        cards = doc.css("li > div.base-search-card")

    local_seen = seen if seen is not None else set()
    candidates: list[dict] = []

    for card in cards:
        if len(candidates) >= max_per_query:
            break
        t_el = card.css(".base-search-card__title")
        c_el = card.css(".base-search-card__subtitle")
        l_el = card.css(".job-search-card__location")
        tm_el = card.css("time")
        lk_el = card.css("a.base-card__full-link")

        title = " ".join(t_el[0].get_all_text(separator=" ", strip=True).split()) if t_el else ""
        company = " ".join(c_el[0].get_all_text(separator=" ", strip=True).split()) if c_el else ""
        loc = " ".join(l_el[0].get_all_text(separator=" ", strip=True).split()) if l_el else default_location
        posted = " ".join(tm_el[0].get_all_text(separator=" ", strip=True).split()) if tm_el else "Recent"
        raw_href = (lk_el[0].attrib.get("href") or "") if lk_el else ""
        href = clean_url(raw_href)

        if not title or not company or not href:
            continue
        key = (title.lower(), company.lower())
        if key in local_seen:
            continue
        local_seen.add(key)

        candidates.append({
            "query": query,
            "title": title,
            "company": company,
            "location": loc or default_location,
            "posted": posted or "Recent",
            "url": href,
            "entry_filter_used": is_entry,
        })

    return candidates


def extract_years_requirement(jd_text: str) -> tuple[str, int | None, int | None]:
    """Inspect actual JD text for stated years of experience requirements."""
    tl = (jd_text or "").lower()

    range_0_2 = re.search(r"\b0\s*(?:-|to)\s*2\s*\+?\s*(?:years?|yrs?)\b", tl)
    range_0_1 = re.search(r"\b0\s*(?:-|to)\s*1\s*\+?\s*(?:years?|yrs?)\b", tl)
    fresher_kw = re.search(r"\b(?:fresher|freshers|immediate\s+joiners?|no\s+prior\s+experience)\b", tl)

    if range_0_1:
        return "0-1 Yr / Fresher Confirmed", 0, 1
    if range_0_2:
        return "0-2 Yr / Junior Confirmed", 0, 2

    pairs: list[tuple[int, int]] = []
    patterns = [
        r"(?:minimum\s+|at\s+least\s+)?(\d{1,2})\s*(?:-|to|\+)?\s*(\d{1,2})?\s*\+?\s*(?:years?|yrs?)\s+"
        r"(?:of\s+)?(?:[a-z0-9/+#.-]+\s+){0,3}(?:experience|exp\b)",
        r"ideal\s+candidate\s+has\s+(\d{1,2})\s*(?:to|-)\s*(\d{1,2})?\s*(?:years?|yrs?)",
        r"(?:experience|exp)\s+(?:of|:)?\s*(\d{1,2})\s*(?:-|to|\+)?\s*(\d{1,2})?\s*\+?\s*(?:years?|yrs?)",
    ]
    for pat in patterns:
        for lo_s, hi_s in re.findall(pat, tl):
            if not lo_s.isdigit():
                continue
            lo = int(lo_s)
            hi = int(hi_s) if hi_s and hi_s.isdigit() and int(hi_s) >= lo else lo
            pairs.append((lo, hi))

    if pairs:
        min_yr, max_yr = min(pairs, key=lambda pair: (pair[0], pair[1]))
        if fresher_kw and min_yr == 0:
            return f"0-{max(1, max_yr)} Yr / Fresher Confirmed", 0, max(1, max_yr)
        return f"JD States {min_yr}{'-' + str(max_yr) if max_yr > min_yr else '+'} Years", min_yr, max_yr

    if fresher_kw:
        return "0-1 Yr / Fresher Confirmed", 0, 1

    return "Years Not Explicitly Stated", None, None


def _inspect_jd_html(job: dict, code: int, raw_html: str) -> tuple[dict | None, bool]:
    """Parse one posting HTML response into ((verified/fallback dict | None), is_removed)."""
    body_txt, jd_markup_txt = parse_job_html(raw_html)
    body_l = body_txt.lower()

    if code in (404, 410) or "was not found" in body_l or "page not found" in body_l:
        return None, True
    if "no longer accepting applications" in body_l or "this job is no longer available" in body_l:
        return None, True

    jd_verified = False
    jd_text = ""
    req_note = (
        f"General Description Fallback (HTTP {code} blocked JD fetch)"
        if code
        else "General role profile (JD page unavailable)"
    )
    min_yr, max_yr = None, None

    if jd_markup_txt:
        jd_text = jd_markup_txt
        jd_verified = True
        req_note, min_yr, max_yr = extract_years_requirement(f"{job['title']}\n{jd_text}")
    elif code == 200 and len(body_txt) > 500:
        jd_text = body_txt[:3000]
        jd_verified = True
        req_note, min_yr, max_yr = extract_years_requirement(f"{job['title']}\n{jd_text}")

    if not jd_verified:
        jd_text = (
            f"General role summary for '{job['title']}' at {job['company']} ({job['location']}). "
            f"Found via search query '{job['query']}'. Direct JD text was unavailable during automated fetch; "
            f"verify exact minimum years and tool stack on the posting link before submitting."
        )

    return {
        **job,
        "jd_verified": jd_verified,
        "exp_note": req_note,
        "jd_min_years": min_yr,
        "jd_max_years": max_yr,
        "jd_text": jd_text[:4000],
    }, False


def _evaluate_jd_response(job: dict, code: int, raw_html: str) -> dict | None:
    record, _ = _inspect_jd_html(job, code, raw_html)
    return record


async def _fetch_http_with_retries(
    session,
    url: str,
    max_retries: int = 2,
    max_retry_wait_ms: int = 25000,
) -> tuple[int, str, str | None]:
    """Fetch a public URL via Scrapling FetcherSession with bounded Retry-After backoff."""
    code = 0
    raw_html = ""
    last_err: str | None = None

    for attempt in range(max_retries + 1):
        try:
            resp = await session.get(url, timeout=25)
            code = int(getattr(resp, "status", 0) or 0)
            body_bytes = getattr(resp, "body", None)
            if isinstance(body_bytes, (bytes, bytearray)) and body_bytes:
                enc = str(getattr(resp, "encoding", None) or "utf-8")
                try:
                    raw_html = bytes(body_bytes).decode(enc, errors="replace")
                except LookupError:
                    raw_html = bytes(body_bytes).decode("utf-8", errors="replace")
            else:
                raw_html = str(getattr(resp, "html_content", "") or "")
            if code in RETRYABLE_STATUSES:
                if attempt == max_retries:
                    break
                headers = {str(k): str(v) for k, v in dict(getattr(resp, "headers", {}) or {}).items()}
                delay_ms = compute_retry_delay_ms(headers, attempt)
                if delay_ms > max_retry_wait_ms:
                    print(f"  [RateLimit HTTP {code}] Requested wait {delay_ms / 1000:.1f}s exceeds budget; using fallback.")
                    break
                print(f"  [RateLimit HTTP {code}] Waiting {delay_ms / 1000:.1f}s before retry ({attempt + 1}/{max_retries})...")
                await asyncio.sleep(delay_ms / 1000.0)
                continue
            last_err = None
            break
        except Exception as exc:
            last_err = str(exc)
            if attempt == max_retries:
                break
            delay_ms = compute_retry_delay_ms(None, attempt)
            await asyncio.sleep(min(delay_ms, max_retry_wait_ms) / 1000.0)

    return code, raw_html, last_err


async def _fetch_stealth_once(
    stealth_session,
    url: str,
    wait_selector: str | None = None,
) -> tuple[int, str, str | None]:
    """Fetch a page via Scrapling AsyncStealthySession."""
    try:
        kwargs: dict = {"disable_resources": True, "google_search": False, "timeout": 25000}
        if wait_selector:
            kwargs["wait_selector"] = wait_selector
        resp = await stealth_session.fetch(url, **kwargs)
        code = int(getattr(resp, "status", 0) or 0)
        raw_html = str(getattr(resp, "html_content", "") or "")
        return code, raw_html, None
    except Exception as exc:
        return 0, "", str(exc)


async def _goto_playwright_with_retries(
    page,
    url: str,
    wait_selector: str | None,
    timeout_ms: int = 25000,
    wait_selector_ms: int = 8000,
    max_retries: int = 2,
    max_retry_wait_ms: int = 25000,
) -> tuple[int, str]:
    """Legacy Playwright navigation fallback when --engine playwright is requested."""
    code = 0
    for attempt in range(max_retries + 1):
        resp = await page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
        code = resp.status if resp else 0
        if code in RETRYABLE_STATUSES:
            if attempt == max_retries:
                break
            headers = await resp.all_headers() if resp else {}
            delay_ms = compute_retry_delay_ms(headers, attempt)
            if delay_ms > max_retry_wait_ms:
                break
            await asyncio.sleep(delay_ms / 1000.0)
            continue
        break

    if code == 200:
        wait_errors: tuple[type[BaseException], ...] = (TimeoutError, RuntimeError)
        try:
            from playwright.async_api import (
                Error as PlaywrightError,
                TimeoutError as PlaywrightTimeoutError,
            )

            wait_errors = (PlaywrightTimeoutError, PlaywrightError, TimeoutError, RuntimeError)
        except ImportError:
            logger.debug("Playwright error types unavailable; using stdlib timeout fallback")
        if wait_selector:
            try:
                await page.wait_for_selector(wait_selector, timeout=wait_selector_ms)
            except wait_errors as exc:
                logger.debug("Selector %s not ready before timeout: %s", wait_selector, exc)
        try:
            await page.wait_for_load_state("networkidle", timeout=3500)
        except wait_errors as exc:
            logger.debug("Network idle wait timed out: %s", exc)
    return code, await page.content()


def _remotive_location_matches(req_loc: str, target_location: str) -> bool:
    rl = (req_loc or "").strip().lower()
    tl = (target_location or "").strip().lower()
    if not tl or tl in ("remote", "worldwide", "anywhere", "global"):
        return not rl or any(w in rl for w in ("worldwide", "anywhere", "global")) or tl in rl
    if any(w in rl for w in ("worldwide", "anywhere", "global")):
        return True
    if any(t in rl for t in tl.split() if len(t) > 2):
        return True
    if tl == "india" and any(w in rl for w in ("asia", "apac", "ist")):
        return True
    return False


def _build_verified_api_job(
    source: str,
    query: str,
    title: str,
    company: str,
    location_label: str,
    posted: str,
    url: str,
    desc_html: str,
    fallback_tags: list | str,
    is_entry: bool,
    seen: set[tuple[str, str]],
) -> dict | None:
    """Shared JD-verification builder for startup/remote JSON job APIs."""
    clean_href = clean_url(url)
    title_c = " ".join(str(title or "").split())
    company_c = " ".join(str(company or "").split())
    if not title_c or not company_c or not clean_href:
        return None

    body_txt, _ = parse_job_html(desc_html)
    tags_str = " ".join(str(t) for t in fallback_tags) if isinstance(fallback_tags, list) else str(fallback_tags or "")
    jd_text = body_txt or tags_str
    query_tokens = [w for w in query.lower().split() if len(w) > 2]
    combo = f"{title_c} {tags_str} {jd_text}".lower()
    if query_tokens and not any(tok in combo for tok in query_tokens):
        return None

    key = (title_c.lower(), company_c.lower())
    if key in seen:
        return None
    seen.add(key)

    if jd_text.strip():
        req_note, min_yr, max_yr = extract_years_requirement(f"{title_c}\n{jd_text}")
        jd_verified = True
    else:
        req_note = "General role profile (JD description empty)"
        min_yr, max_yr = None, None
        jd_verified = False

    return {
        "query": query,
        "source": source,
        "title": title_c,
        "company": company_c,
        "location": location_label,
        "posted": str(posted or "Recent")[:10],
        "url": clean_href,
        "entry_filter_used": is_entry,
        "jd_verified": jd_verified,
        "exp_note": req_note,
        "jd_min_years": min_yr,
        "jd_max_years": max_yr,
        "jd_text": jd_text[:4000],
    }


def parse_remotive_jobs(
    raw_json: str,
    query: str,
    target_location: str,
    is_entry: bool,
    max_per_query: int = 8,
    seen: set[tuple[str, str]] | None = None,
) -> list[dict]:
    """Parse Remotive public remote-jobs API payload with Scrapling HTML JD cleanup."""
    if not raw_json or not raw_json.strip():
        return []
    payload = json.loads(raw_json)
    items = payload.get("jobs", []) if isinstance(payload, dict) else []
    local_seen = seen if seen is not None else set()
    results: list[dict] = []

    for item in items:
        if len(results) >= max_per_query:
            break
        req_loc = " ".join(str(item.get("candidate_required_location") or "Worldwide").split())
        if not _remotive_location_matches(req_loc, target_location):
            continue
        title = str(item.get("title") or "")
        desc_html = str(item.get("description") or "")
        tags = item.get("tags") or []
        if not _matches_query_relevance(query, title, desc_html, tags):
            continue
        rec = _build_verified_api_job(
            source="remotive",
            query=query,
            title=title,
            company=str(item.get("company_name") or ""),
            location_label=f"Remote ({req_loc})",
            posted=str(item.get("publication_date") or "Recent"),
            url=str(item.get("url") or ""),
            desc_html=desc_html,
            fallback_tags=tags,
            is_entry=is_entry,
            seen=local_seen,
        )
        if rec is not None:
            results.append(rec)
    return results


def parse_himalayas_jobs(
    raw_json: str,
    query: str,
    target_location: str,
    is_entry: bool,
    max_per_query: int = 8,
    seen: set[tuple[str, str]] | None = None,
) -> list[dict]:
    """Parse Himalayas startup/remote jobs JSON API payload."""
    if not raw_json or not raw_json.strip():
        return []
    payload = json.loads(raw_json)
    items = payload.get("jobs", []) if isinstance(payload, dict) else []
    local_seen = seen if seen is not None else set()
    results: list[dict] = []

    for item in items:
        if len(results) >= max_per_query:
            break
        loc_list = item.get("locationRestrictions") or []
        req_loc = ", ".join(str(x) for x in loc_list) if loc_list else "Worldwide"
        if not _remotive_location_matches(req_loc, target_location):
            continue
        rec = _build_verified_api_job(
            source="himalayas",
            query=query,
            title=str(item.get("title") or ""),
            company=str(item.get("companyName") or ""),
            location_label=f"Remote ({req_loc})",
            posted=str(item.get("pubDate") or "Recent"),
            url=str(item.get("applicationLink") or item.get("guid") or ""),
            desc_html=str(item.get("description") or item.get("excerpt") or ""),
            fallback_tags=item.get("categories") or [],
            is_entry=is_entry,
            seen=local_seen,
        )
        if rec is not None:
            results.append(rec)
    return results


_QUERY_STOPWORDS = frozenset({"engineer", "developer", "analyst", "specialist", "associate", "senior", "junior", "trainee", "remote", "lead", "manager", "data"})


def _matches_query_relevance(query: str, title: str, desc_html: str, tags: list | None = None) -> bool:
    """Require at least one meaningful query token in title, tags, or opening description."""
    q_tokens = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if len(t) >= 2]
    if not q_tokens:
        return True
    core_tokens = [t for t in q_tokens if t not in _QUERY_STOPWORDS] or q_tokens
    title_l = title.lower()
    tags_l = " ".join(str(t).lower() for t in (tags or []))
    desc_l = re.sub(r"<[^>]+>", " ", desc_html[:1500]).lower()
    haystack = f"{title_l} {tags_l} {desc_l}"
    if any(re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", haystack) for tok in core_tokens):
        return True
    return all(re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", haystack) for tok in q_tokens)


def parse_remoteok_jobs(
    raw_json: str,
    query: str,
    target_location: str,
    is_entry: bool,
    max_per_query: int = 8,
    seen: set[tuple[str, str]] | None = None,
) -> list[dict]:
    """Parse Remote OK public JSON feed with client-side query relevance filtering."""
    if not raw_json or not raw_json.strip():
        return []
    payload = json.loads(raw_json)
    items = [x for x in payload if isinstance(x, dict) and x.get("position")] if isinstance(payload, list) else []
    local_seen = seen if seen is not None else set()
    results: list[dict] = []

    for item in items:
        if len(results) >= max_per_query:
            break
        req_loc = " ".join(str(item.get("location") or "Worldwide").split())
        if not _remotive_location_matches(req_loc, target_location):
            continue
        title = str(item.get("position") or "")
        desc_html = str(item.get("description") or "")
        tags = item.get("tags") or []
        if not _matches_query_relevance(query, title, desc_html, tags):
            continue
        rec = _build_verified_api_job(
            source="remoteok",
            query=query,
            title=title,
            company=str(item.get("company") or ""),
            location_label=f"Remote ({req_loc})",
            posted=str(item.get("date") or "Recent"),
            url=str(item.get("apply_url") or item.get("url") or ""),
            desc_html=desc_html,
            fallback_tags=tags,
            is_entry=is_entry,
            seen=local_seen,
        )
        if rec is not None:
            results.append(rec)
    return results


def parse_arbeitnow_jobs(
    raw_json: str,
    query: str,
    target_location: str,
    is_entry: bool,
    max_per_query: int = 8,
    seen: set[tuple[str, str]] | None = None,
) -> list[dict]:
    """Parse Arbeitnow open startup/ATS JSON job board API with query relevance filtering."""
    if not raw_json or not raw_json.strip():
        return []
    payload = json.loads(raw_json)
    items = payload.get("data", []) if isinstance(payload, dict) else []
    local_seen = seen if seen is not None else set()
    results: list[dict] = []

    for item in items:
        if len(results) >= max_per_query:
            break
        req_loc = "Worldwide" if item.get("remote") else str(item.get("location") or "")
        if not _remotive_location_matches(req_loc, target_location):
            continue
        title = str(item.get("title") or "")
        desc_html = str(item.get("description") or "")
        tags = item.get("tags") or []
        if not _matches_query_relevance(query, title, desc_html, tags):
            continue
        rec = _build_verified_api_job(
            source="arbeitnow",
            query=query,
            title=title,
            company=str(item.get("company_name") or ""),
            location_label=("Remote / " if item.get("remote") else "") + str(item.get("location") or "Remote"),
            posted=str(item.get("created_at") or "Recent"),
            url=str(item.get("url") or ""),
            desc_html=desc_html,
            fallback_tags=tags,
            is_entry=is_entry,
            seen=local_seen,
        )
        if rec is not None:
            results.append(rec)
    return results


def load_jobs_from_html_dir(
    html_dir: Path,
    profile: dict,
    queries: list[str],
    location: str,
    max_per_query: int,
) -> list[dict]:
    """Run search + JD verification deterministically against offline HTML fixtures."""
    resolved_dir = html_dir.resolve(strict=True)
    is_entry = profile.get("is_fresher_or_junior", True)
    seen: set[tuple[str, str]] = set()
    candidates: list[dict] = []

    search_files = sorted(resolved_dir.glob("search*.html"))
    for idx, search_file in enumerate(search_files):
        q = queries[idx] if idx < len(queries) else (queries[0] if queries else "Target Role")
        raw_html = search_file.read_text(encoding="utf-8")
        candidates.extend(
            parse_search_cards(
                raw_html,
                query=q,
                default_location=location,
                is_entry=is_entry,
                max_per_query=max_per_query,
                seen=seen,
            )
        )

    manifest_path = resolved_dir / "jobs_html_map.json"
    url_to_file: dict[str, str] = {}
    if manifest_path.exists():
        url_to_file = json.loads(manifest_path.read_text(encoding="utf-8"))

    verified_results: list[dict] = []
    for idx, job in enumerate(candidates):
        rel = url_to_file.get(job["url"]) or f"job_{idx + 1}.html"
        detail_path = resolved_dir / rel
        if detail_path.exists():
            parsed = _evaluate_jd_response(job, 200, detail_path.read_text(encoding="utf-8"))
        else:
            parsed = _evaluate_jd_response(job, 429, "")
        if parsed is not None:
            verified_results.append(parsed)
    return verified_results


async def scrape_and_verify(
    profile: dict,
    queries: list[str],
    location: str,
    max_per_query: int,
    insecure: bool = False,
    delay_ms: int = 2200,
    max_retries: int = 2,
    engine: str = "auto",
    sources: str = "auto",
) -> list[dict]:
    """Scrape live openings and inspect real JDs using Scrapling (with automatic stealth escalation)."""
    if engine not in SUPPORTED_ENGINES:
        raise ValueError(f"Unsupported engine '{engine}'. Choose from: {', '.join(SUPPORTED_ENGINES)}")
    if sources not in SUPPORTED_SOURCES:
        raise ValueError(f"Unsupported sources '{sources}'. Choose from: {', '.join(SUPPORTED_SOURCES)}")

    max_per_query = max(1, int(max_per_query))
    delay_ms = max(0, int(delay_ms))
    max_retries = max(0, int(max_retries))
    deduped_queries = list(dict.fromkeys(q.strip() for q in queries if q.strip()))
    is_entry = profile.get("is_fresher_or_junior", True)
    include_remote = bool(profile.get("include_remote")) or any(
        k in location.lower() for k in ("remote", "worldwide", "anywhere")
    )
    candidates: list[dict] = []
    seen: set[tuple[str, str]] = set()
    verified_results: list[dict] = []

    if engine == "playwright":
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=["--disable-http2"])
            context = await browser.new_context(
                ignore_https_errors=bool(insecure),
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            )
            page = await context.new_page()
            for idx, q in enumerate(deduped_queries):
                if idx > 0 and delay_ms > 0:
                    await asyncio.sleep((delay_ms + random.randint(0, 800)) / 1000.0)
                try:
                    code, raw_html = await _goto_playwright_with_retries(
                        page,
                        build_search_url(q, location, is_entry),
                        wait_selector=".base-card",
                        max_retries=max_retries,
                    )
                    if code == 200:
                        await page.mouse.wheel(0, 1200)
                        await page.wait_for_timeout(1000)
                        raw_html = await page.content()
                    batch = parse_search_cards(raw_html, q, location, is_entry, max_per_query, seen)
                    candidates.extend(batch)
                    print(f"[Scrape HTTP {code} (playwright)] '{q}': +{len(batch)} postings")
                except Exception as exc:
                    print(f"[Scrape ERR] '{q}': {exc}")

            print(f"\n[*] Verifying actual Job Descriptions for {len(candidates)} candidates...")
            for j_idx, job in enumerate(candidates):
                if j_idx > 0 and delay_ms > 0:
                    await asyncio.sleep((delay_ms + random.randint(0, 900)) / 1000.0)
                try:
                    code, raw_html = await _goto_playwright_with_retries(
                        page,
                        job["url"],
                        wait_selector=".show-more-less-html__markup",
                        max_retries=max_retries,
                    )
                    parsed = _evaluate_jd_response(job, code, raw_html)
                except Exception as exc:
                    parsed = {
                        **job,
                        "jd_verified": False,
                        "exp_note": f"General Description Fallback ({str(exc)[:60]})",
                        "jd_min_years": None,
                        "jd_max_years": None,
                        "jd_text": (
                            f"General role summary for '{job['title']}' at {job['company']} ({job['location']}). "
                            f"Direct JD fetch failed; check exact requirements on the posting link."
                        ),
                    }
                if parsed is None:
                    print(f"  [DROPPED 404/CLOSED] {job['title']} @ {job['company']}")
                    continue
                verified_results.append(parsed)
                print(f"  [{'JD_OK' if parsed['jd_verified'] else 'FALLBACK'}] {job['title']} @ {job['company']} -> {parsed['exp_note']}")

            await browser.close()
        return verified_results

    from scrapling.fetchers import AsyncStealthySession, FetcherSession

    stealth_session = None
    stealth_unavailable = False
    feed_cache: dict[str, tuple[int, str]] = {}

    async def _ensure_stealth():
        nonlocal stealth_session, stealth_unavailable
        if stealth_unavailable:
            return None
        if stealth_session is None:
            try:
                stealth_session = AsyncStealthySession(
                    headless=True,
                    disable_resources=True,
                    block_ads=True,
                    solve_cloudflare=True,
                    google_search=False,
                    max_pages=2,
                )
                await stealth_session.__aenter__()
            except Exception as exc:
                print(f"[Warn] Stealth browser unavailable ({str(exc)[:80]}); continuing with HTTP fallback.")
                stealth_session = None
                stealth_unavailable = True
        return stealth_session

    try:
        async with FetcherSession(
            impersonate="chrome",
            stealthy_headers=True,
            verify=not insecure,
            follow_redirects="safe",
            retries=0,
            timeout=25,
        ) as http_session:
            for idx, q in enumerate(deduped_queries):
                if idx > 0 and delay_ms > 0:
                    await asyncio.sleep((delay_ms + random.randint(0, 800)) / 1000.0)

                batch: list[dict] = []
                code = 0
                err: str | None = None
                if sources in ("auto", "linkedin", "all"):
                    if engine in ("auto", "http"):
                        for guest_mode in (False, True):
                            code, raw_html, err = await _fetch_http_with_retries(
                                http_session,
                                build_search_url(q, location, is_entry, guest_api=guest_mode),
                                max_retries=max_retries,
                            )
                            if code == 200 and raw_html:
                                batch = parse_search_cards(raw_html, q, location, is_entry, max_per_query, seen)
                            if batch or code in CHALLENGE_STATUSES:
                                break
                        if err and not batch:
                            print(f"[Scrape WARN] HTTP fetch '{q}': {err}")

                    if not batch and engine in ("auto", "stealth"):
                        st = await _ensure_stealth()
                        if st is not None:
                            s_code, s_html, s_err = await _fetch_stealth_once(
                                st,
                                build_search_url(q, location, is_entry, guest_api=False),
                                wait_selector=".base-card",
                            )
                            if s_code:
                                code = s_code
                            if s_html:
                                batch = parse_search_cards(s_html, q, location, is_entry, max_per_query, seen)
                            if s_err:
                                print(f"[Scrape ERR (stealth)] '{q}': {s_err}")

                    candidates.extend(batch)
                    print(f"[Scrape HTTP {code} (scrapling-{engine})] '{q}': +{len(batch)} postings")

                startup_targets: list[tuple[str, str, object]] = []
                active_startup_set = set()
                if sources in ("startups", "all"):
                    active_startup_set.update(("remotive", "himalayas", "remoteok", "arbeitnow"))
                elif sources in ("remotive", "remoteok", "himalayas", "arbeitnow"):
                    active_startup_set.add(sources)
                elif sources == "auto" and (include_remote or not batch):
                    active_startup_set.update(("remotive", "himalayas", "remoteok"))

                if "remotive" in active_startup_set:
                    startup_targets.append((
                        "remotive",
                        f"https://remotive.com/api/remote-jobs?{urlencode({'search': q, 'limit': max_per_query * 2})}",
                        parse_remotive_jobs,
                    ))
                if "himalayas" in active_startup_set:
                    startup_targets.append((
                        "himalayas",
                        f"https://himalayas.app/jobs/api/search?{urlencode({'q': q, 'limit': max_per_query * 2})}",
                        parse_himalayas_jobs,
                    ))
                if "remoteok" in active_startup_set:
                    startup_targets.append((
                        "remoteok",
                        "https://remoteok.com/api",
                        parse_remoteok_jobs,
                    ))
                if "arbeitnow" in active_startup_set:
                    startup_targets.append((
                        "arbeitnow",
                        "https://www.arbeitnow.com/api/job-board-api?page=1",
                        parse_arbeitnow_jobs,
                    ))

                for src_name, src_url, parser_fn in startup_targets:
                    if src_url in feed_cache:
                        r_code, r_body = feed_cache[src_url]
                    else:
                        r_code, r_body, _ = await _fetch_http_with_retries(
                            http_session,
                            src_url,
                            max_retries=max_retries,
                        )
                        if src_name in ("remoteok", "arbeitnow"):
                            feed_cache[src_url] = (r_code, r_body)
                    if r_code == 200 and r_body:
                        try:
                            src_jobs = parser_fn(r_body, q, location, is_entry, max_per_query, seen)
                            verified_results.extend(src_jobs)
                            print(f"[Scrape HTTP {r_code} ({src_name})] '{q}': +{len(src_jobs)} verified startup/remote postings")
                        except Exception as exc:
                            print(f"[Scrape WARN] {src_name} parse '{q}': {exc}")

            print(f"\n[*] Verifying actual Job Descriptions for {len(candidates)} candidates...")
            for j_idx, job in enumerate(candidates):
                if j_idx > 0 and delay_ms > 0:
                    await asyncio.sleep((delay_ms + random.randint(0, 900)) / 1000.0)

                code = 0
                raw_html = ""
                parsed: dict | None = None
                removed = False

                if engine in ("auto", "http"):
                    code, raw_html, _ = await _fetch_http_with_retries(
                        http_session,
                        job["url"],
                        max_retries=max_retries,
                    )
                    if code in (200, 404, 410) and (raw_html or code in (404, 410)):
                        parsed, removed = _inspect_jd_html(job, code, raw_html)

                should_escalate = (
                    not removed
                    and engine in ("auto", "stealth")
                    and (engine == "stealth" or parsed is None or not parsed["jd_verified"])
                )
                if should_escalate:
                    st = await _ensure_stealth()
                    if st is not None:
                        s_code, s_html, _ = await _fetch_stealth_once(
                            st,
                            job["url"],
                            wait_selector=".show-more-less-html__markup",
                        )
                        if s_code in (404, 410) or s_html:
                            parsed, removed = _inspect_jd_html(job, s_code or code, s_html)

                if removed:
                    print(f"  [DROPPED 404/CLOSED] {job['title']} @ {job['company']}")
                    continue

                if parsed is None:
                    parsed, _ = _inspect_jd_html(job, code, raw_html)
                    assert parsed is not None

                verified_results.append(parsed)
                status_tag = "JD_OK" if parsed["jd_verified"] else "FALLBACK"
                print(f"  [{status_tag}] {job['title']} @ {job['company']} -> {parsed['exp_note']}")
    finally:
        if stealth_session is not None:
            try:
                await stealth_session.__aexit__(None, None, None)
            except (OSError, RuntimeError, TimeoutError, AttributeError) as exc:
                logger.debug("Stealth session cleanup warning: %s", exc)

    return verified_results


def main():
    ap = argparse.ArgumentParser(description="Scrape live jobs with Scrapling and verify real JDs")
    ap.add_argument("--profile", type=Path, required=True, help="Path to output/profile.json")
    ap.add_argument("--queries", default="", help="Comma-separated override queries")
    ap.add_argument("--location", default="India", help="Job search location")
    ap.add_argument("--max-per-query", type=int, default=8, help="Max jobs per query")
    ap.add_argument("--delay-ms", type=int, default=2200, help="Polite delay between page fetches (ms)")
    ap.add_argument("--max-retries", type=int, default=2, help="Max retries on 429/5xx responses")
    ap.add_argument("--engine", choices=SUPPORTED_ENGINES, default="auto", help="Scraper engine (default: auto)")
    ap.add_argument("--sources", choices=SUPPORTED_SOURCES, default="auto", help="Job sources (default: auto)")
    ap.add_argument("--from-html-dir", type=Path, default=None, help="Load offline HTML fixtures for harness tests")
    ap.add_argument("--insecure", action="store_true", help="Disable TLS cert check (corporate proxies only)")
    ap.add_argument("--out", type=Path, default=Path("output/scraped_jobs.json"))
    args = ap.parse_args()

    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    queries = [q.strip() for q in args.queries.split(",") if q.strip()] if args.queries else profile.get("suggested_queries", [])
    if not queries:
        raise SystemExit("No search queries inferred or supplied. Pass --queries.")

    if args.from_html_dir is not None:
        results = load_jobs_from_html_dir(
            args.from_html_dir,
            profile,
            queries,
            args.location,
            max(1, args.max_per_query),
        )
    else:
        results = asyncio.run(
            scrape_and_verify(
                profile,
                queries,
                args.location,
                args.max_per_query,
                insecure=args.insecure,
                delay_ms=args.delay_ms,
                max_retries=args.max_retries,
                engine=args.engine,
                sources=args.sources,
            )
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[OK] Saved {len(results)} active verified/fallback jobs to {args.out}")


if __name__ == "__main__":
    main()
