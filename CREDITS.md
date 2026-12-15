# Credits, Upstream Skills & Third-Party Attributions

**JobMatch Engine** does **not** vendor third-party agent skill files directly in GitHub. Upstream community skills are declared in [`skills-lock.json`](skills-lock.json), ignored from git tracking in [`.gitignore`](.gitignore), and installed directly from their official upstream repositories via [`skills`](https://github.com/vercel-labs/skills):

```bash
# Install locked upstream skills from their official GitHub sources:
npx skills install

# Check for newer upstream commits and ask before updating:
python tools/skills_manager.py --ensure

# Offline backup (writes lightweight local fallback stubs into gitignored .agents/skills/ if offline):
python tools/skills_manager.py --backup
```

Wait-free update check via JSON:

```bash
python tools/skills_manager.py --check --json
```

All core runtime logic (`tools/humanizer.py`, `tools/grill_me.py`, `tools/job_scraper.py`) also works 100% standalone offline even if external skills are not installed yet.

Or install individually:

```bash
npx skills add blader/humanizer
npx skills add mattpocock/skills --skill grill-me grilling
npx skills add D4Vinci/Scrapling --skill scrapling-official
```

---

## Upstream Agent Skills

| Skill | Author / Maintainer | Upstream Repository | License | Role in JobMatch |
| :--- | :--- | :--- | :--- | :--- |
| **`humanizer`** | Siqi Chen (`@blader`) | [github.com/blader/humanizer](https://github.com/blader/humanizer) | MIT | Anti-AI-writing style guidance installed locally from upstream (`npx skills add blader/humanizer`); paired with article/preposition checks in [`tools/humanizer.py`](tools/humanizer.py). |
| **`grill-me` & `grilling`** | Matt Pocock | [github.com/mattpocock/skills](https://github.com/mattpocock/skills) | Upstream repo terms | Interactive assumption interrogation methodology (`npx skills add mattpocock/skills --skill grill-me grilling`) that inspired [`tools/grill_me.py`](tools/grill_me.py) and [`.claude/commands/grill-me.md`](.claude/commands/grill-me.md). |
| **`scrapling-official`** | Karim Shoair (`@D4Vinci`) | [github.com/D4Vinci/Scrapling](https://github.com/D4Vinci/Scrapling) | BSD-3-Clause | Official Scrapling scraping/crawling agent skill paired with the Python `scrapling` library. |

*(Only the repository's own custom workflow skill [`.agents/skills/job-matcher/SKILL.md`](.agents/skills/job-matcher/SKILL.md) is hosted here directly, since this repository is its upstream source.)*

---

## Editorial Taxonomies, Libraries & Tools

- **[Wikipedia: Signs of AI writing (`WP:AISIGNS`)](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing)** — Wikipedia WikiProject AI Cleanup contributors (CC BY-SA 4.0). Referenced for structural AI-writing pattern categories in [`tools/humanizer.py`](tools/humanizer.py).
- **[Scrapling (`scrapling`)](https://github.com/D4Vinci/Scrapling)** — Karim Shoair (`@D4Vinci`), BSD-3-Clause License. Core adaptive fetcher and TLS-impersonating scraper used in [`tools/job_scraper.py`](tools/job_scraper.py).
- **[Vercel Labs `skills` CLI](https://github.com/vercel-labs/skills)** — Vercel Labs, MIT License. Package manager used by [`skills-lock.json`](skills-lock.json).
- **Python Libraries**: [`pypdf`](https://github.com/py-pdf/pypdf) (BSD-3-Clause), [`python-docx`](https://github.com/python-openxml/python-docx) (MIT), [`defusedxml`](https://github.com/tiran/defusedxml) (PSF-2.0), [`curl_cffi`](https://github.com/lexiforest/curl_cffi) (MIT), [`pytest`](https://github.com/pytest-dev/pytest) (MIT).
- **Public Job Feeds & Discovery Links**: **Himalayas**, **Remote OK**, **Remotive**, **Arbeitnow**, **Wellfound**, **YC Work at a Startup**, and **HiringCafe**.
