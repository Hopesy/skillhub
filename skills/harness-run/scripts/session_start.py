#!/usr/bin/env python3
"""Adapter for host SessionStart JSON contracts (Antigravity, Claude Code, Codex)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from memory_entry import navigation
from memory_store import packed


def session_locations(data: dict, host: str) -> list[Path]:
    locations = []
    cwd = data.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        locations.append(Path(cwd).resolve())
    if host == "antigravity" and isinstance(data.get("workspacePaths"), list):
        for item in data["workspacePaths"]:
            if isinstance(item, str) and item.strip():
                resolved = Path(item).resolve()
                if resolved not in locations:
                    locations.append(resolved)
    return locations


def session_identity(data: dict, host: str) -> str | None:
    keys = ("conversationId", "session_id") if host == "antigravity" else ("session_id",)
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def format_output(host: str, result: dict) -> dict:
    if result["status"] == "deduped":
        return {}
    if host == "antigravity":
        return {"injectSteps": [{"systemMessage": {"systemMessage": result["context"]}}]}
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": result["context"]}}


def linked_worktree_root(loc: Path, registered_root: Path) -> Path | None:
    """If loc sits inside a linked git worktree of registered_root, return that worktree's root."""
    expected_git = (registered_root / ".git").resolve()
    if not expected_git.is_dir():
        return None
    for candidate in (loc, *loc.parents):
        dot_git = candidate / ".git"
        if not dot_git.is_file():
            continue
        try:
            first = dot_git.read_text(encoding="utf-8-sig").splitlines()[0].strip()
            if not first.lower().startswith("gitdir:"):
                return None
            raw = first.split(":", 1)[1].strip()
            gitdir = Path(raw)
            if not gitdir.is_absolute():
                gitdir = (candidate / gitdir).resolve()
            else:
                gitdir = gitdir.resolve()
            commondir_file = gitdir / "commondir"
            if commondir_file.is_file():
                common_raw = commondir_file.read_text(encoding="utf-8-sig").strip()
                common = Path(common_raw)
                common = (gitdir / common).resolve() if not common.is_absolute() else common.resolve()
            else:
                common = gitdir.parent.parent if gitdir.parent.name == "worktrees" else gitdir
            if common == expected_git:
                return candidate
        except (OSError, IndexError, UnicodeError):
            return None
        return None
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--project", help="Registered project root, including for subdirectory sessions")
    parser.add_argument("--state-dir")
    parser.add_argument("--plan")
    args = parser.parse_args()
    try:
        raw = sys.stdin.read(65537)
        if len(raw) > 65536:
            raise ValueError("hook-input-too-large")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("hook-project-required")
        locations = session_locations(data, args.host)
        if not locations:
            raise ValueError("hook-project-required")
        root = Path(args.project).resolve() if args.project else locations[0]
        if not any(loc.is_relative_to(root) for loc in locations):
            wt = next((w for loc in locations if (w := linked_worktree_root(loc, root)) is not None), None)
            if wt is None:
                print("{}")
                return 0
            root = wt
        source = data.get("source")
        event = "startup" if source is None else source
        result = navigation(root, args.host, session_identity(data, args.host),
                            event, args.plan, args.state_dir)
        if result["warnings"]:
            print(packed(result["warnings"]), file=sys.stderr)
        print(packed(format_output(args.host, result)))
        return 0
    except (OSError, ValueError, UnicodeError) as exc:
        print("harness-run SessionStart: " + str(exc), file=sys.stderr)
        print("{}")
        return 1


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
