#!/usr/bin/env python3
"""
Playwright Live Job Scraper & Real JD Verifier.
- Searches recent postings matching the candidate profile (adding entry-level filter f_E=1,2 for freshers).
- Verifies HTTPS certificates by default (no silent TLS bypass).
- Visits each posting URL to inspect the actual Job Description text (never guessing from title).
- Drops removed (HTTP 404/410) and closed ('No longer accepting applications') posts.
- If a detail fetch is rate-limited (429/403), gracefully marks jd_verified=False and stores
  a transparent General Role Description fallback instead of hallucinating JD claims.
"""

import argparse
import asyncio
import json
import random
import re
import time
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode, urlparse, urlunparse

RETRYABLE_STATUSES = frozenset({408, 429, 500, 502, 503, 504})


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
                return int(sec * 1000)
        except ValueError:
            try:
                target_ts = parsedate_to_datetime(retry_after).timestamp()
                return max(0, int((target_ts - time.time()) * 1000))
            except Exception:
                pass
    cap = min(base_delay_ms * (2 ** attempt), max_delay_ms)
    return random.randint(max(500, cap // 2), cap)


async def _goto_and_wait(
    page,
    url: str,
    wait_selector: str | None,
    timeout_ms: int = 25000,
    wait_selector_ms: int = 8000,
    max_retries: int = 2,
    max_retry_wait_ms: int = 25000,
) -> tuple[int, str]:
    """Navigate politely, wait for dynamic selector + load settle, and respect Retry-After on 429/5xx."""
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
                print(f"  [RateLimit HTTP {code}] Requested wait {delay_ms/1000:.1f}s exceeds budget; using fallback.")
                break
            print(f"  [RateLimit HTTP {code}] Waiting {delay_ms/1000:.1f}s before retry ({attempt + 1}/{max_retries})...")
            await asyncio.sleep(delay_ms / 1000.0)
            continue
        break

    if code == 200:
        if wait_selector:
            try:
                await page.wait_for_selector(wait_selector, timeout=wait_selector_ms)
            except Exception:
                pass
        try:
            await page.wait_for_load_state("networkidle", timeout=3500)
        except Exception:
            pass
    return code, await page.content()


class _JobPageParser(HTMLParser):
    """Zero-dependency HTML parser to extract page body text and JD markup cleanly."""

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
    """Extract normalized body text and dedicated JD container text via stdlib HTMLParser."""
    parser = _JobPageParser()
    parser.feed(raw_html)
    parser.close()
    return " ".join(parser.body_chunks), " ".join(parser.jd_chunks)


def clean_url(url: str) -> str:
    """Validate http(s) scheme and strip query/tracking parameters safely."""
    if not url:
        return ""
    p = urlparse(url.strip())
    if p.scheme.lower() not in ("http", "https") or not p.netloc:
        return ""
    return urlunparse((p.scheme.lower(), p.netloc, p.path, "", "", ""))


def build_search_url(query: str, location: str, is_entry: bool) -> str:
    """Construct properly percent-encoded public job search URL."""
    params = {
        "keywords": query,
        "location": location,
        "f_TPR": "r2592000",
    }
    if is_entry:
        params["f_E"] = "1,2"
    return f"https://www.linkedin.com/jobs/search?{urlencode(params)}"


def extract_years_requirement(jd_text: str) -> tuple[str, int | None, int | None]:
    """Inspect actual JD text for stated years of experience requirements."""
    tl = jd_text.lower()
    if any(k in tl for k in [
        "0-1 year", "0 - 1 year", "0 to 1 year",
        "0-2 year", "0 - 2 year",
        "fresher", "freshers", "immediate joiners", "no prior experience",
    ]):
        return "0-1 Yr / Fresher Confirmed", 0, 1

    matches = re.findall(
        r"(?:minimum\s+|at\s+least\s+)?(\d{1,2})\s*(?:-|to|\+)?\s*(\d{1,2})?\s*\+?\s*years?\s+"
        r"(?:of\s+)?(?:relevant\s+|hands-on\s+|work\s+|industry\s+|professional\s+)?(?:experience|exp\b)",
        tl,
    )
    if not matches:
        matches = re.findall(r"ideal candidate has\s+(\d{1,2})\s*(?:to|-)\s*(\d{1,2})?\s*years?", tl)
    if matches:
        lows = [int(m[0]) for m in matches if m[0].isdigit()]
        if lows:
            min_yr = min(lows)
            max_yr = int(matches[0][1]) if matches[0][1].isdigit() else min_yr
            return f"JD States {min_yr}{'-' + str(max_yr) if max_yr > min_yr else '+'} Years", min_yr, max_yr

    return "Years Not Explicitly Stated", None, None


async def scrape_and_verify(
    profile: dict,
    queries: list[str],
    location: str,
    max_per_query: int,
    insecure: bool = False,
    delay_ms: int = 2200,
    max_retries: int = 2,
) -> list[dict]:
    from playwright.async_api import async_playwright

    is_entry = profile.get("is_fresher_or_junior", True)
    candidates = []
    seen = set()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--disable-http2"])
        context = await browser.new_context(
            ignore_https_errors=insecure,
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        )
        page = await context.new_page()

        for idx, q in enumerate(queries):
            if idx > 0 and delay_ms > 0:
                await asyncio.sleep((delay_ms + random.randint(0, 800)) / 1000.0)
            url = build_search_url(q, location, is_entry)
            try:
                code, _ = await _goto_and_wait(
                    page,
                    url,
                    wait_selector=".base-card",
                    timeout_ms=25000,
                    wait_selector_ms=9000,
                    max_retries=max_retries,
                )
                if code == 200:
                    await page.mouse.wheel(0, 1200)
                    await page.wait_for_timeout(1200)

                cards = await page.locator(".base-card").all()
                added = 0
                for card in cards:
                    if added >= max_per_query:
                        break
                    t_el = card.locator(".base-search-card__title")
                    c_el = card.locator(".base-search-card__subtitle")
                    l_el = card.locator(".job-search-card__location")
                    tm_el = card.locator("time")
                    lk_el = card.locator("a.base-card__full-link")

                    title = (await t_el.text_content()).strip() if await t_el.count() > 0 else ""
                    company = (await c_el.text_content()).strip() if await c_el.count() > 0 else ""
                    loc = (await l_el.text_content()).strip() if await l_el.count() > 0 else location
                    posted = (await tm_el.text_content()).strip() if await tm_el.count() > 0 else "Recent"
                    href = clean_url(await lk_el.get_attribute("href") if await lk_el.count() > 0 else "")

                    if not title or not company or not href:
                        continue
                    key = (title.lower(), company.lower())
                    if key in seen:
                        continue
                    seen.add(key)

                    candidates.append({
                        "query": q,
                        "title": title,
                        "company": company,
                        "location": loc,
                        "posted": posted,
                        "url": href,
                        "entry_filter_used": is_entry,
                    })
                    added += 1
                print(f"[Scrape HTTP {code}] '{q}': +{added} postings")
            except Exception as e:
                print(f"[Scrape ERR] '{q}': {e}")

        verified_results = []
        print(f"\n[*] Verifying actual Job Descriptions for {len(candidates)} candidates...")
        for j_idx, job in enumerate(candidates):
            if j_idx > 0 and delay_ms > 0:
                await asyncio.sleep((delay_ms + random.randint(0, 900)) / 1000.0)
            jd_verified = False
            jd_text = ""
            removed = False
            req_note = "General role profile (JD page unavailable)"
            min_yr, max_yr = None, None

            try:
                code, raw_html = await _goto_and_wait(
                    page,
                    job["url"],
                    wait_selector=".show-more-less-html__markup",
                    timeout_ms=20000,
                    wait_selector_ms=7500,
                    max_retries=max_retries,
                )
                body_txt, jd_markup_txt = parse_job_html(raw_html)
                body_l = body_txt.lower()

                if code in (404, 410) or "was not found" in body_l or "page not found" in body_l:
                    removed = True
                elif "no longer accepting applications" in body_l or "this job is no longer available" in body_l:
                    removed = True
                else:
                    if jd_markup_txt:
                        jd_text = jd_markup_txt
                        jd_verified = True
                        req_note, min_yr, max_yr = extract_years_requirement(f"{job['title']}\n{jd_text}")
                    elif code == 200 and len(body_txt) > 500:
                        jd_text = body_txt[:3000]
                        jd_verified = True
                        req_note, min_yr, max_yr = extract_years_requirement(f"{job['title']}\n{jd_text}")
                    else:
                        req_note = f"General Description Fallback (HTTP {code} blocked JD fetch)"
            except Exception as e:
                req_note = f"General Description Fallback ({str(e)[:60]})"

            if removed:
                print(f"  [DROPPED 404/CLOSED] {job['title']} @ {job['company']}")
                continue

            if not jd_verified:
                jd_text = (
                    f"General role summary for '{job['title']}' at {job['company']} ({job['location']}). "
                    f"Found via search query '{job['query']}'. Direct JD text was unavailable during automated fetch; "
                    f"verify exact minimum years and tool stack on the posting link before submitting."
                )

            verified_results.append({
                **job,
                "jd_verified": jd_verified,
                "exp_note": req_note,
                "jd_min_years": min_yr,
                "jd_max_years": max_yr,
                "jd_text": jd_text[:4000],
            })
            status_tag = "JD_OK" if jd_verified else "FALLBACK"
            print(f"  [{status_tag}] {job['title']} @ {job['company']} -> {req_note}")

        await browser.close()
    return verified_results


def main():
    ap = argparse.ArgumentParser(description="Scrape live jobs and verify real JDs with general fallback")
    ap.add_argument("--profile", type=Path, required=True, help="Path to output/profile.json")
    ap.add_argument("--queries", default="", help="Comma-separated override queries")
    ap.add_argument("--location", default="India", help="Job search location")
    ap.add_argument("--max-per-query", type=int, default=8, help="Max jobs per query")
    ap.add_argument("--delay-ms", type=int, default=2200, help="Polite delay between page fetches (ms)")
    ap.add_argument("--max-retries", type=int, default=2, help="Max retries on 429/5xx responses")
    ap.add_argument("--insecure", action="store_true", help="Disable TLS cert check (corporate proxies only)")
    ap.add_argument("--out", type=Path, default=Path("output/scraped_jobs.json"))
    args = ap.parse_args()

    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    queries = [q.strip() for q in args.queries.split(",") if q.strip()] if args.queries else profile.get("suggested_queries", [])
    if not queries:
        raise SystemExit("No search queries inferred or supplied. Pass --queries.")

    results = asyncio.run(
        scrape_and_verify(
            profile,
            queries,
            args.location,
            args.max_per_query,
            insecure=args.insecure,
            delay_ms=args.delay_ms,
            max_retries=args.max_retries,
        )
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[✓] Saved {len(results)} active verified/fallback jobs to {args.out}")


if __name__ == "__main__":
    main()
