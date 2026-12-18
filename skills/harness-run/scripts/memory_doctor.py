"""Deterministic structural health checks (Hard Harness) for project docs and hooks."""
from __future__ import annotations

from pathlib import Path
import re
import subprocess
from urllib.parse import unquote

from memory_store import MAX_BYTES, Store, anchor, safe_path

ACTIVE_PLAN_MAX_BYTES = 40_000
ACTIVE_PLAN_MAX_LINES = 400
NEAR_SIZE_LIMIT_BYTES = 500_000

SUMMARY_RE = re.compile(r"^#{1,3}\s+.*(接续摘要|resume\s+summary)", re.IGNORECASE)
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
INLINE_CODE_RE = re.compile(r"`[^`]+`")
LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
HTML_ANCHOR_RE = re.compile(r"""<a\s+[^>]*\b(?:id|name)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
REGRESSION_RE = re.compile(r"(回归|单测|测试|验证|test|spec|verify|assert)", re.IGNORECASE)
HOOK_CONFIG_CANDIDATES = (
    ".agents/hooks.json",
    ".codex/hooks.json",
    ".claude/settings.json",
    ".claude/settings.local.json",
)
LOCAL_PATH_RE = re.compile(r"(session_start\.py|-EncodedCommand|[A-Za-z]:\\\\|/Users/|/home/)")


def _github_slugs(heading: str) -> set[str]:
    cleaned = re.sub(r"\s*\{#[\w.-]+\}\s*$", "", heading)
    # Strip markdown punctuation (keep word chars, spaces, hyphens), matching GitHub anchor rules.
    stripped = re.sub(r"[^\w\s-]", "", cleaned.casefold()).strip()
    return {
        re.sub(r"\s", "-", stripped),       # GitHub exact: preserves "--" from " / "
        re.sub(r"\s+", "-", stripped),      # Collapsed hyphen variant
    }


def _file_anchors(store: Store, rel: str, text: str) -> set[str]:
    anchors = set()
    prefix = rel + "#"
    for key, note in store.nodes.items():
        if key.startswith(prefix) and note.section:
            anchors.add(note.section.casefold())
            anchors.update(_github_slugs(note.title))
    for match in HTML_ANCHOR_RE.finditer(text):
        anchors.add(match.group(1).strip().casefold())
    return anchors


def _iter_prose_lines(text: str):
    fence = None
    for index, line in enumerate(text.splitlines(), 1):
        marker = FENCE_RE.match(line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence is None:
            yield index, INLINE_CODE_RE.sub("", line)


def _git_check_ignored(root: Path, rel_paths: list[str]) -> set[str]:
    if not rel_paths:
        return set()
    try:
        proc = subprocess.run(
            ["git", "check-ignore", "--stdin", "-z"],
            input="\0".join(rel_paths) + "\0",
            cwd=root,
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=5,
        )
        if proc.returncode in (0, 1):
            return {item for item in proc.stdout.split("\0") if item}
    except (OSError, subprocess.TimeoutExpired):
        pass
    return set()


def _git_tracked(root: Path, rel_paths: tuple[str, ...]) -> set[str]:
    try:
        proc = subprocess.run(
            ["git", "ls-files", "-z", "--", *rel_paths],
            cwd=root,
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return {item for item in proc.stdout.split("\0") if item}
    except (OSError, subprocess.TimeoutExpired):
        pass
    return set()


def _audit_bug_tracker(store: Store, issues: list[dict]) -> dict | None:
    rel = next((p for p in store.documents if p.casefold() in {
        "docs/exec-plans/bug-tracker.md", "doc/exec-plans/bug-tracker.md",
    }), None)
    if not rel:
        return None
    text = store.documents[rel]
    summary = {"path": rel, "open": 0, "fixed_unreleased": 0, "closed": 0}
    in_active = False
    in_closed = False
    for line in text.splitlines():
        stripped = line.strip()
        if re.match(r"^##\s+", stripped):
            lower = stripped.casefold()
            in_closed = any(k in lower for k in ("已关闭", "已修复记录", "closed"))
            in_active = not in_closed and any(k in lower for k in ("活跃", "待修复", "active", "open"))
            continue
        if in_active and stripped.startswith("|") and not re.match(r"^\|\s*-+", stripped):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if not cells or cells[0].casefold() in {"编号", "id", "bug", ""}:
                continue
            row_text = " ".join(cells).casefold()
            if any(k in row_text for k in ("已修待发", "待发布", "fixed-unreleased", "fixed")):
                summary["fixed_unreleased"] += 1
            elif any(k in row_text for k in ("待修复", "外部阻塞", "open", "blocked")):
                summary["open"] += 1

    # Inspect closed bug sections (### headings under the closed ## section).
    closed_parents = {
        note.key for note in store.nodes.values()
        if note.path == rel and note.section and any(
            k in note.title.casefold() for k in ("已关闭", "已修复记录", "closed")
        )
    }
    for note in store.nodes.values():
        if note.path != rel or note.parent not in closed_parents:
            continue
        summary["closed"] += 1
        body = note.search_body if note.search_body is not None else note.body
        if not REGRESSION_RE.search(body):
            issues.append({
                "severity": "warning",
                "code": "closed-bug-missing-regression",
                "path": rel,
                "section": note.section,
                "line": note.line,
                "detail": "closed bug record should cite a regression test or verification",
            })
    return summary


def audit(
    store: Store,
    *,
    active_max_bytes: int = ACTIVE_PLAN_MAX_BYTES,
    active_max_lines: int = ACTIVE_PLAN_MAX_LINES,
    max_issues: int = 50,
) -> dict:
    issues: list[dict] = []

    # 1. Store-level scan warnings (e.g. source-too-large, duplicate-section-id).
    for warning in store.warnings:
        issues.append({
            "severity": "error" if warning == "source-too-large" else "warning",
            "code": warning,
            "path": "",
            "detail": f"store scan reported {warning}",
        })

    # 2. Decision metadata & lineage faults (report root cause node, not inherited descendants).
    faulty_keys = set()
    for note in store.nodes.values():
        _, _, fault = store.resolve(note)
        if fault:
            faulty_keys.add((note.key, fault))
    for note in store.nodes.values():
        _, _, fault = store.resolve(note)
        if not fault:
            continue
        parent_same = note.parent and (note.parent, fault) in faulty_keys
        own_fault = (
            note.key in store.ambiguous
            or bool(note.metadata.get("fault"))
            or bool(note.metadata.get("superseded_by"))
            or note.metadata.get("status") == "superseded"
        )
        if parent_same and not own_fault:
            continue
        issues.append({
            "severity": "error",
            "code": fault,
            "path": note.path,
            "section": note.section,
            "line": note.line,
            "detail": f"decision metadata/lineage fault: {fault}",
        })

    # 3. Document size and active plan hygiene.
    for rel, text in store.documents.items():
        size = len(text.encode("utf-8"))
        lines = text.splitlines()
        lower = rel.casefold()
        if size >= NEAR_SIZE_LIMIT_BYTES:
            issues.append({
                "severity": "warning",
                "code": "doc-near-size-limit",
                "path": rel,
                "bytes": size,
                "detail": f"document is {size} bytes (hard scan cap is {MAX_BYTES})",
            })
        parts = lower.split("/")
        if len(parts) >= 4 and parts[0] in {"docs", "doc"} and parts[1] == "exec-plans" and parts[2] == "active":
            if Path(rel).name.casefold() == "readme.md":
                continue
            if size > active_max_bytes or len(lines) > active_max_lines:
                issues.append({
                    "severity": "warning",
                    "code": "active-plan-oversized",
                    "path": rel,
                    "bytes": size,
                    "lines": len(lines),
                    "detail": f"active plan exceeds {active_max_bytes} bytes or {active_max_lines} lines; settle finished slices to histories/",
                })
            if not any(SUMMARY_RE.match(line) for line in lines[:60]):
                issues.append({
                    "severity": "warning",
                    "code": "active-plan-missing-summary",
                    "path": rel,
                    "line": 1,
                    "detail": "active plan should pin a top-level '## 接续摘要' within the first 60 lines",
                })

    # 4. Bug tracker hygiene.
    bug_summary = _audit_bug_tracker(store, issues)

    # 5. Relative Markdown links & anchors.
    anchor_cache: dict[str, set[str]] = {}
    missing_link_records: list[tuple[str, dict]] = []
    for rel, text in store.documents.items():
        src_path = (store.root / rel).resolve()
        for line_no, prose in _iter_prose_lines(text):
            for match in LINK_RE.finditer(prose):
                raw_target = match.group(1).strip()
                if not raw_target or raw_target.startswith(("http://", "https://", "mailto:", "file://", "tel:", "data:", "conversation:", "<", "{{")):
                    continue
                if "{{" in raw_target or "}}" in raw_target:
                    continue
                path_part, has_frag, frag = raw_target.partition("#")
                path_part = unquote(path_part)
                if not path_part:
                    target_rel = rel
                    target_path = src_path
                else:
                    try:
                        candidate = (src_path.parent / path_part).resolve()
                        if not candidate.is_relative_to(store.root):
                            issues.append({
                                "severity": "warning",
                                "code": "link-outside-project",
                                "path": rel,
                                "line": line_no,
                                "target": raw_target,
                                "detail": "relative link escapes project root",
                            })
                            continue
                        target_path = candidate
                        target_rel = candidate.relative_to(store.root).as_posix()
                    except OSError:
                        continue
                if not target_path.exists():
                    missing_link_records.append((target_rel, {
                        "severity": "warning",
                        "code": "broken-link",
                        "path": rel,
                        "line": line_no,
                        "target": raw_target,
                        "detail": f"linked target not found: {target_rel}",
                    }))
                    continue
                if has_frag and frag and target_rel in store.documents:
                    if target_rel not in anchor_cache:
                        anchor_cache[target_rel] = _file_anchors(store, target_rel, store.documents[target_rel])
                    decoded = unquote(frag).strip().casefold()
                    valid = anchor_cache[target_rel]
                    if decoded not in valid and anchor(decoded).casefold() not in valid:
                        issues.append({
                            "severity": "warning",
                            "code": "broken-anchor",
                            "path": rel,
                            "line": line_no,
                            "target": raw_target,
                            "detail": f"anchor '#{frag}' not found in {target_rel}",
                        })

    if missing_link_records:
        ignored = _git_check_ignored(store.root, sorted({t for t, _ in missing_link_records}))
        for target_rel, record in missing_link_records:
            if target_rel not in ignored:
                issues.append(record)

    # 6. Machine-local hook configs tracked by Git.
    tracked_hooks = _git_tracked(store.root, HOOK_CONFIG_CANDIDATES)
    for rel in sorted(tracked_hooks):
        try:
            hook_path = safe_path(store.root, rel)
            if hook_path.is_file() and LOCAL_PATH_RE.search(hook_path.read_text(encoding="utf-8-sig")):
                issues.append({
                    "severity": "warning",
                    "code": "hook-config-tracked-by-git",
                    "path": rel,
                    "detail": "tracked hook config embeds machine-local paths; keep local hooks untracked",
                })
        except (OSError, ValueError, UnicodeError):
            pass

    errors = sum(1 for item in issues if item["severity"] == "error")
    warnings = sum(1 for item in issues if item["severity"] == "warning")
    summary = {
        "docs": len(store.documents),
        "nodes": len(store.nodes),
        "errors": errors,
        "warnings": warnings,
    }
    if bug_summary is not None:
        summary["bugs"] = bug_summary
    return {
        "ok": errors == 0,
        "summary": summary,
        "issues": issues[:max_issues],
        "truncated": len(issues) > max_issues,
    }
