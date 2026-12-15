#!/usr/bin/env python3
"""
Upstream Skill Sync, Update Prompt, and Offline Backup Fallback Manager.
- Does not vendor upstream third-party skill files in GitHub.
- Checks upstream commits in skills-lock.json via git ls-remote and asks before updating.
- Provides a safe offline backup fallback inside gitignored .agents/skills/ paths
  backed by local Python modules (tools/humanizer.py, tools/grill_me.py, tools/job_scraper.py).
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
GITHUB_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")

# Concise original offline fallback stubs written ONLY into gitignored .agents/skills/
# when upstream repositories or npx are unreachable (never copied verbatim from upstream).
OFFLINE_FALLBACK_STUBS: dict[str, dict[str, str]] = {
    "humanizer": {
        "source": "blader/humanizer",
        "credit": "Siqi Chen (@blader), MIT; grounded in Wikipedia WP:AISIGNS (CC BY-SA 4.0)",
        "body": (
            "---\n"
            "name: humanizer\n"
            "description: Offline fallback for blader/humanizer paired with tools/humanizer.py.\n"
            "metadata:\n"
            "  mode: offline-backup\n"
            "  upstream: blader/humanizer\n"
            "---\n\n"
            "# Humanizer (Offline Backup Mode)\n\n"
            "> Installed as an offline backup because upstream `blader/humanizer` could not be fetched.\n"
            "> When online, run `npx skills install` or `npx skills update` to pull the full upstream skill.\n\n"
            "Run the deterministic checker:\n\n"
            "```bash\n"
            "python tools/humanizer.py --text \"<PROSE>\" --mode rewrite --json\n"
            "python tools/humanizer.py --file output/resume_suggestions.md --mode audit --json\n"
            "```\n\n"
            "Checks Wikipedia `WP:AISIGNS` tells, phonetic `a`/`an` rules, duplicate words, "
            "common prepositions, and sentence rhythm variation without fabricating claims.\n"
        ),
    },
    "grill-me": {
        "source": "mattpocock/skills",
        "credit": "Matt Pocock (mattpocock/skills)",
        "body": (
            "---\n"
            "name: grill-me\n"
            "description: Offline fallback for mattpocock/skills grill-me paired with tools/grill_me.py.\n"
            "metadata:\n"
            "  mode: offline-backup\n"
            "  upstream: mattpocock/skills\n"
            "---\n\n"
            "# Grill-Me (Offline Backup Mode)\n\n"
            "> Installed as an offline backup because upstream `mattpocock/skills` could not be fetched.\n"
            "> When online, run `npx skills install` or `npx skills update` to pull the full upstream skill.\n\n"
            "Resolve ambiguous assumptions round-by-round before executing work, and pair with:\n\n"
            "```bash\n"
            "python tools/grill_me.py --profile output/profile.json --plan-json\n"
            "```\n\n"
            "Offer an explicit skip option (`--skip-grill`) whenever the user wants direct execution.\n"
        ),
    },
    "grilling": {
        "source": "mattpocock/skills",
        "credit": "Matt Pocock (mattpocock/skills)",
        "body": (
            "---\n"
            "name: grilling\n"
            "description: Offline fallback for mattpocock/skills grilling.\n"
            "metadata:\n"
            "  mode: offline-backup\n"
            "  upstream: mattpocock/skills\n"
            "---\n\n"
            "# Grilling (Offline Backup Mode)\n\n"
            "> Installed as an offline backup because upstream `mattpocock/skills` could not be fetched.\n"
            "> When online, run `npx skills install` or `npx skills update` to pull the full upstream skill.\n\n"
            "Stress-test parsed values (paid experience years, single-mention skills, ATS defects, "
            "and target titles) before querying external job sources.\n"
        ),
    },
    "scrapling-official": {
        "source": "D4Vinci/Scrapling",
        "credit": "Karim Shoair (@D4Vinci), BSD-3-Clause",
        "body": (
            "---\n"
            "name: scrapling-official\n"
            "description: Offline fallback for D4Vinci/Scrapling paired with tools/job_scraper.py.\n"
            "metadata:\n"
            "  mode: offline-backup\n"
            "  upstream: D4Vinci/Scrapling\n"
            "---\n\n"
            "# Scrapling Official (Offline Backup Mode)\n\n"
            "> Installed as an offline backup because upstream `D4Vinci/Scrapling` could not be fetched.\n"
            "> When online, run `npx skills install` or `npx skills update` to pull the full upstream skill.\n\n"
            "Use `tools/job_scraper.py` (`FetcherSession` HTTP TLS impersonation -> `AsyncStealthySession` "
            "browser escalation, SSRF guard `SCRAPLING_INTERNAL_REQUESTS=0`, verified TLS).\n"
        ),
    },
}


def load_skills_lock(repo_root: Path) -> dict[str, dict]:
    """Read and validate entries from skills-lock.json cleanly."""
    lock_path = repo_root / "skills-lock.json"
    if not lock_path.is_file():
        return {}
    raw = json.loads(lock_path.read_text(encoding="utf-8"))
    skills = raw.get("skills", {})
    if not isinstance(skills, dict):
        return {}

    validated: dict[str, dict] = {}
    for name, entry in skills.items():
        if not isinstance(name, str) or not SKILL_NAME_RE.fullmatch(name):
            continue
        if not isinstance(entry, dict):
            continue
        source = str(entry.get("source", "")).strip()
        if not GITHUB_SLUG_RE.fullmatch(source):
            continue
        validated[name] = {
            "source": source,
            "commit": str(entry.get("commit", "")).strip(),
            "skillPath": str(entry.get("skillPath", "")).strip(),
            "sourceType": str(entry.get("sourceType", "github")).strip(),
        }
    return validated


def _fetch_remote_head_sha(source: str, timeout_s: int = 6) -> str | None:
    """Query upstream GitHub repo HEAD commit SHA safely with non-interactive env."""
    if not GITHUB_SLUG_RE.fullmatch(source):
        return None
    git_bin = shutil.which("git")
    if not git_bin:
        return None
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    url = f"https://github.com/{source}.git"
    try:
        proc = subprocess.run(
            [git_bin, "ls-remote", url, "HEAD"],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=env,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    first_token = proc.stdout.strip().splitlines()[0].split()[0].strip()
    return first_token if SHA_RE.fullmatch(first_token) else None


def _resolve_npx_and_env() -> tuple[str | None, dict[str, str]]:
    """Find npx executable and ensure its parent node directory is first in PATH."""
    env = dict(os.environ)
    node_bin = shutil.which("node")
    if not node_bin:
        for candidate in Path(env.get("LOCALAPPDATA", "")).glob(
            "Microsoft/WinGet/Packages/OpenJS.NodeJS*/node-v*/node.exe"
        ):
            if candidate.is_file():
                node_bin = str(candidate)
                break
    if node_bin:
        node_dir = str(Path(node_bin).resolve().parent)
        env["PATH"] = f"{node_dir}{os.pathsep}{env.get('PATH', '')}"
    npx_bin = shutil.which("npx", path=env.get("PATH"))
    return npx_bin, env


def _run_skills_cli(repo_root: Path, subargs: list[str]) -> tuple[bool, str]:
    """Execute vercel-labs/skills CLI safely without interactive hangs."""
    npx_bin, env = _resolve_npx_and_env()
    if not npx_bin:
        return False, "npx/node not found on PATH"
    cmd = [npx_bin, "--yes", "skills", *subargs, "--no-telemetry"]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(repo_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    detail = (proc.stdout or proc.stderr or "").strip()
    return proc.returncode == 0, detail


def install_offline_backups(repo_root: Path, skill_names: list[str] | None = None, force: bool = False) -> list[str]:
    """Write lightweight offline backup SKILL.md files into gitignored .agents/skills/."""
    written: list[str] = []
    targets = skill_names if skill_names is not None else sorted(OFFLINE_FALLBACK_STUBS)
    for name in targets:
        if name not in OFFLINE_FALLBACK_STUBS or not SKILL_NAME_RE.fullmatch(name):
            continue
        skill_file = repo_root / ".agents" / "skills" / name / "SKILL.md"
        if skill_file.is_file() and not force:
            continue
        skill_file.parent.mkdir(parents=True, exist_ok=True)
        skill_file.write_text(OFFLINE_FALLBACK_STUBS[name]["body"], encoding="utf-8")
        written.append(name)
    return written


def inspect_skills_state(
    repo_root: Path,
    check_remote: bool = False,
    remote_fetcher: Callable[[str], str | None] | None = None,
) -> dict:
    """Inspect local installed skills, offline backup readiness, and optional upstream updates."""
    lock_entries = load_skills_lock(repo_root)
    fetcher = remote_fetcher or _fetch_remote_head_sha

    remote_cache: dict[str, str | None] = {}
    skills_report: dict[str, dict] = {}
    missing: list[str] = []
    updates_available: list[dict] = []
    using_backup: list[str] = []

    for name, entry in lock_entries.items():
        skill_file = repo_root / ".agents" / "skills" / name / "SKILL.md"
        installed = skill_file.is_file()
        is_backup = False
        if installed:
            snippet = skill_file.read_text(encoding="utf-8", errors="ignore")[:300]
            is_backup = "mode: offline-backup" in snippet
        if not installed:
            missing.append(name)
        if is_backup:
            using_backup.append(name)

        source = entry["source"]
        locked_commit = entry["commit"]
        upstream_head = None
        update_available = False
        if check_remote:
            if source not in remote_cache:
                remote_cache[source] = fetcher(source)
            upstream_head = remote_cache[source]
            if upstream_head and locked_commit and upstream_head != locked_commit:
                update_available = True
                updates_available.append({
                    "skill": name,
                    "source": source,
                    "locked_commit": locked_commit[:10],
                    "upstream_commit": upstream_head[:10],
                })

        skills_report[name] = {
            "source": source,
            "locked_commit": locked_commit[:10] if locked_commit else "",
            "installed": installed,
            "mode": "offline-backup" if is_backup else ("upstream" if installed else "missing"),
            "backup_available": name in OFFLINE_FALLBACK_STUBS,
            "upstream_checked": check_remote and (upstream_head is not None),
            "upstream_commit": upstream_head[:10] if upstream_head else None,
            "update_available": update_available,
        }

    prompt_msg = None
    if updates_available:
        names = ", ".join(u["skill"] for u in updates_available)
        prompt_msg = f"Upstream skill update(s) available for [{names}]. Run 'npx skills update' now?"
    elif missing or using_backup:
        need = missing or using_backup
        prompt_msg = f"Skills [{', '.join(need)}] missing or using offline backup. Install upstream via 'npx skills install'?"

    return {
        "schema_version": "1.0",
        "lockfile_present": bool(lock_entries),
        "total_locked": len(lock_entries),
        "installed_count": sum(1 for item in skills_report.values() if item["installed"]),
        "missing": missing,
        "using_backup": using_backup,
        "backup_ready": all(name in OFFLINE_FALLBACK_STUBS for name in lock_entries),
        "updates_available": updates_available,
        "update_prompt": prompt_msg,
        "skills": skills_report,
    }


def ensure_skills(
    repo_root: Path,
    check_remote: bool = True,
    auto_update: bool = False,
    interactive: bool = True,
    use_backup_on_fail: bool = True,
    remote_fetcher: Callable[[str], str | None] | None = None,
    cli_runner: Callable[[Path, list[str]], tuple[bool, str]] | None = None,
    prompt_fn: Callable[[str], str] | None = None,
) -> dict:
    """Install missing skills from upstream (or offline backup) and ask to update if newer exist."""
    runner = cli_runner or _run_skills_cli
    ask = prompt_fn or input
    state = inspect_skills_state(repo_root, check_remote=check_remote, remote_fetcher=remote_fetcher)
    actions: list[str] = []

    if state["missing"]:
        ok, detail = runner(repo_root, ["install"])
        if ok:
            actions.append("installed_upstream_from_lockfile")
        elif use_backup_on_fail:
            restored = install_offline_backups(repo_root, skill_names=state["missing"], force=False)
            actions.append(f"restored_offline_backup:{','.join(restored)}")
        else:
            actions.append(f"install_failed:{detail[:100]}")

    state = inspect_skills_state(repo_root, check_remote=check_remote, remote_fetcher=remote_fetcher)
    if state["updates_available"]:
        prompt = state["update_prompt"] or "Upstream skill updates found. Update now? [y/N]: "
        do_update = auto_update
        if not do_update and interactive and (prompt_fn is not None or sys.stdin.isatty()):
            ans = ask(f"{prompt} [y/N]: ").strip().lower()
            do_update = ans in ("y", "yes")
        if do_update:
            ok, detail = runner(repo_root, ["update", "-y"])
            actions.append("updated_upstream_skills" if ok else f"update_failed:{detail[:100]}")
            state = inspect_skills_state(repo_root, check_remote=check_remote, remote_fetcher=remote_fetcher)
        else:
            actions.append("update_available_awaiting_user_confirmation")

    state["actions"] = actions
    return state


def main() -> int:
    ap = argparse.ArgumentParser(description="Check, update, or offline-backup upstream skills cleanly")
    ap.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parent.parent, help="Repository root")
    ap.add_argument("--check", action="store_true", help="Check local install, backup readiness, and upstream updates")
    ap.add_argument("--ensure", action="store_true", help="Install missing skills (or offline backup) and prompt on updates")
    ap.add_argument("--update", action="store_true", help="Apply upstream updates after checking")
    ap.add_argument("--backup", action="store_true", help="Generate offline backup stubs for missing skills")
    ap.add_argument("--force-backup", action="store_true", help="Overwrite local skill dirs with offline backup stubs")
    ap.add_argument("--offline", action="store_true", help="Skip live remote HEAD checks")
    ap.add_argument("--json", action="store_true", help="Output structured JSON status")
    args = ap.parse_args()

    root = args.repo_root.resolve()
    if args.backup or args.force_backup:
        written = install_offline_backups(root, force=args.force_backup)
        report = inspect_skills_state(root, check_remote=False)
        report["actions"] = [f"offline_backup_written:{','.join(written) or 'none_needed'}"]
    elif args.ensure or args.update:
        report = ensure_skills(
            root,
            check_remote=not args.offline,
            auto_update=args.update,
            interactive=(not args.json) and not args.update,
        )
    else:
        report = inspect_skills_state(root, check_remote=not args.offline)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"[Skills] Locked: {report['total_locked']} | Installed: {report['installed_count']} "
            f"| Offline Backup Ready: {'yes' if report['backup_ready'] else 'no'}"
        )
        for name, info in report["skills"].items():
            upd = f" [UPDATE: {info['locked_commit']} -> {info['upstream_commit']}]" if info["update_available"] else ""
            print(f"  - {name}: {info['mode']} ({info['source']}){upd}")
        if report.get("update_prompt"):
            print(f"\n[Prompt] {report['update_prompt']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
