#!/usr/bin/env python3
"""
Playwright Live Job Scraper & Real JD Verifier.
- Searches recent postings matching the candidate profile (adding entry-level filter f_E=1,2 for freshers).
- Visits each posting URL to inspect the actual Job Description text (never guessing from title).
- Drops removed (HTTP 404/410) and closed ('No longer accepting applications') posts.
- If a detail fetch is rate-limited (429/403), gracefully marks jd_verified=False and stores
  a transparent General Role Description fallback instead of hallucinating JD claims.
"""

import argparse
import asyncio
import json
import re
from pathlib import Path
from urllib.parse import urlparse, urlunparse
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright


def clean_url(url: str) -> str:
    if not url:
        return ""
    p = urlparse(url)
    return urlunparse((p.scheme, p.netloc, p.path, "", "", ""))


def extract_years_requirement(jd_text: str):
    """Inspect actual JD text for stated years of experience requirements."""
    tl = jd_text.lower()
    if any(k in tl for k in ["0-1 year", "0 - 1 year", "0 to 1 year", "0-2 year", "0 - 2 year", "fresher", "freshers", "immediate joiners", "no prior experience"]):
        return "0-1 Yr / Fresher Confirmed", 0, 1

    # Check numeric ranges like "3-5 years", "5+ years", "3 to 4 years", "minimum 3 years"
    matches = re.findall(r"(?:minimum\s+|at\s+least\s+)?(\d{1,2})\s*(?:-|to|\+)?\s*(\d{1,2})?\s*\+?\s*years?\s+(?:of\s+)?(?:relevant\s+|hands-on\s+|work\s+|industry\s+|professional\s+)?experience", tl)
    if not matches:
        matches = re.findall(r"ideal candidate has\s+(\d{1,2})\s*(?:to|-)\s*(\d{1,2})?\s*years?", tl)
    if matches:
        lows = [int(m[0]) for m in matches if m[0].isdigit()]
        if lows:
            min_yr = min(lows)
            max_yr = int(matches[0][1]) if matches[0][1].isdigit() else min_yr
            return f"JD States {min_yr}{'-' + str(max_yr) if max_yr > min_yr else '+'} Years", min_yr, max_yr

    return "Years Not Explicitly Stated", None, None


async def scrape_and_verify(profile: dict, queries: list[str], location: str, max_per_query: int):
    is_entry = profile.get("is_fresher_or_junior", True)
    candidates = []
    seen = set()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--disable-http2"])
        context = await browser.new_context(
            ignore_https_errors=True,
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        )
        page = await context.new_page()

        for q in queries:
            q_enc = q.replace(" ", "%20")
            loc_enc = location.replace(" ", "%20")
            # Recent (30d) + Entry-Level filter when fresher/0-1 yr
            url = f"https://www.linkedin.com/jobs/search?keywords={q_enc}&location={loc_enc}&f_TPR=r2592000"
            if is_entry:
                url += "&f_E=1%2C2"
            try:
                await page.goto(url, timeout=25000, wait_until="domcontentloaded")
                await page.wait_for_timeout(1800)
                await page.mouse.wheel(0, 1200)
                await page.wait_for_timeout(1000)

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
                print(f"[Scrape] '{q}': +{added} postings")
            except Exception as e:
                print(f"[Scrape ERR] '{q}': {e}")

        # Verify actual JD pages sequentially with polite delay to reduce 429s
        verified_results = []
        print(f"\n[*] Verifying actual Job Descriptions for {len(candidates)} candidates...")
        for job in candidates:
            jd_verified = False
            jd_text = ""
            removed = False
            req_note = "General role profile (JD page unavailable)"
            min_yr, max_yr = None, None

            try:
                resp = await page.goto(job["url"], wait_until="domcontentloaded", timeout=15000)
                code = resp.status if resp else 0
                await page.wait_for_timeout(1300)
                soup = BeautifulSoup(await page.content(), "html.parser")
                body_txt = soup.get_text(" ", strip=True)
                body_l = body_txt.lower()

                if code in (404, 410) or "was not found" in body_l or "page not found" in body_l:
                    removed = True
                elif "no longer accepting applications" in body_l or "this job is no longer available" in body_l:
                    removed = True
                else:
                    desc_el = soup.select_one(".show-more-less-html__markup")
                    if desc_el:
                        jd_text = desc_el.get_text(" ", strip=True)
                        jd_verified = True
                        req_note, min_yr, max_yr = extract_years_requirement(jd_text)
                    elif code == 200 and len(body_txt) > 500:
                        jd_text = body_txt[:3000]
                        jd_verified = True
                        req_note, min_yr, max_yr = extract_years_requirement(jd_text)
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
    ap.add_argument("--out", type=Path, default=Path("output/scraped_jobs.json"))
    args = ap.parse_args()

    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    queries = [q.strip() for q in args.queries.split(",") if q.strip()] if args.queries else profile.get("suggested_queries", [])
    if not queries:
        raise SystemExit("No search queries inferred or supplied. Pass --queries.")

    results = asyncio.run(scrape_and_verify(profile, queries, args.location, args.max_per_query))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[✓] Saved {len(results)} active verified/fallback jobs to {args.out}")


if __name__ == "__main__":
    main()
