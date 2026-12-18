"""Index and page project-scoped Claude Code / Codex chat messages read-only."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import subprocess
from urllib.parse import unquote, urlparse

from report_model import AGENTS, PROJECTS as PROJECT_CONFIG, coverage_status

from report_checkpoint import scan_window

LOCAL = timezone(timedelta(hours=8))
def active_project_codes() -> tuple[str, ...]:
    return tuple(p["code"] for p in PROJECT_CONFIG if p.get("active", True))


PROJECTS = active_project_codes()


def project_roots(home: Path, mappings: dict | None = None) -> dict[str, list[str]]:
    roots = {p["code"]: [str(home / value) if not Path(value).is_absolute() else value for value in p["roots"]] for p in PROJECT_CONFIG if p.get('active', True)}
    for code, paths in (mappings or {}).items():
        if code not in roots:
            raise ValueError(f"未知项目：{code}")
        roots[code].extend(paths)
    for code, paths in roots.items():
        for path in list(paths):
            if not (Path(path) / ".git").exists():
                continue
            try:
                result = subprocess.run(["git", "-C", path, "worktree", "list", "--porcelain"], capture_output=True, text=True, encoding="utf-8", timeout=10)
                if result.returncode == 0:
                    paths.extend(line[9:] for line in result.stdout.splitlines() if line.startswith("worktree "))
            except (OSError, subprocess.TimeoutExpired):
                pass
        roots[code] = list(dict.fromkeys(paths))
    return roots


def normalized(path: str) -> str:
    return path.replace("\\", "/").rstrip("/").casefold()


def match_project(cwd: str, roots: dict[str, list[str]]) -> str | None:
    cwd = normalized(cwd)
    for name, paths in roots.items():
        if any(cwd == normalized(p) or cwd.startswith(normalized(p) + "/") for p in paths):
            return name
    return None


def timestamp(value) -> datetime | None:
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000 if value > 1e12 else value, timezone.utc)
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result.replace(tzinfo=LOCAL) if result.tzinfo is None else result
    except (ValueError, TypeError, OverflowError):
        return None


@contextmanager
def open_log(path: Path):
    if path.name.endswith(".zst"):
        try:
            from compression import zstd
        except ImportError as exc:
            raise RuntimeError("压缩会话读取需要 Python 3.14 或更新版本") from exc
        with zstd.open(path, "rt", encoding="utf-8") as stream:
            yield stream
    else:
        with path.open(encoding="utf-8-sig") as stream:
            yield stream


def parse_workspace_uris(raw: str | None) -> list[str]:
    """Decode Antigravity workspace_uris JSON array into normalized filesystem paths."""
    if not raw or not str(raw).strip():
        return []
    try:
        parsed_json = json.loads(raw)
    except (ValueError, TypeError):
        return []
    items = parsed_json if isinstance(parsed_json, list) else ([parsed_json] if isinstance(parsed_json, str) else [])
    paths = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            continue
        if item.startswith("file://"):
            uri = urlparse(item)
            path = unquote(uri.path)
            if uri.netloc and uri.netloc.casefold() != "localhost":
                path = f"//{uri.netloc}{path}"
            elif re.match(r"^/[A-Za-z]:", path):
                path = path[1:]
        else:
            path = item
        if path and path not in paths:
            paths.append(path)
    return paths


def antigravity_summaries(home: Path) -> dict[str, dict]:
    """Read Antigravity conversation workspace and parent metadata read-only from SQLite."""
    db_path = home / ".gemini/antigravity/conversation_summaries.db"
    if not db_path.exists():
        return {}
    con = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=5.0)
    try:
        rows = con.execute(
            "SELECT conversation_id, workspace_uris, parent_conversation_id, nesting_depth FROM conversation_summaries"
        ).fetchall()
    finally:
        con.close()
    return {
        cid: {
            "cwds": parse_workspace_uris(ws),
            "subagent": bool(parent) or bool(depth and depth > 0),
        }
        for cid, ws, parent, depth in rows
        if cid
    }


def log_files(root: Path, agent: str = ""):
    if not root.exists():
        return
    if agent == "antigravity":
        for conv_dir in sorted(p for p in root.iterdir() if p.is_dir()):
            logs_dir = conv_dir / ".system_generated" / "logs"
            full_log = logs_dir / "transcript_full.jsonl"
            compact_log = logs_dir / "transcript.jsonl"
            if full_log.is_file():
                yield full_log
            elif compact_log.is_file():
                yield compact_log
        return
    yield from sorted(p for p in root.rglob("*") if p.is_file() and (p.name.endswith(".jsonl") or p.name.endswith(".jsonl.zst")))


def metadata(path: Path, agent: str, ag_meta: dict | None = None) -> dict:
    if agent == "antigravity":
        session_id = path.parents[2].name
        cwds = list((ag_meta or {}).get("cwds", []))
        return {
            "sessionId": session_id,
            "cwd": cwds[0] if cwds else "",
            "cwds": cwds,
            "origin": "antigravity",
            "subagent": bool((ag_meta or {}).get("subagent", False)),
        }
    with open_log(path) as stream:
        for number, line in enumerate(stream, 1):
            if number > 150:
                break
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(row, dict):
                continue
            if agent == "codex" and row.get("type") == "session_meta":
                info = row.get("payload", {})
                return {"sessionId": info.get("id") or info.get("session_id"), "cwd": info.get("cwd", ""), "origin": info.get("source"), "subagent": "subagent" in json.dumps(info.get("source", ""))}
            if agent == "claude-code" and row.get("cwd"):
                return {"sessionId": row.get("sessionId") or row.get("session_id") or path.stem, "cwd": row["cwd"], "origin": "claude-code", "subagent": bool(row.get("isSidechain")) or "subagents" in path.parts}
    return {}


def text_blocks(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(block.get("text", "") for block in content if isinstance(block, dict) and block.get("type") in {"text", "input_text", "output_text"})
    return ""


def visible_message(row: dict, agent: str) -> dict | None:
    if agent == "claude-code":
        if row.get("type") not in {"user", "assistant"} or row.get("isMeta") or row.get("isCompactSummary"):
            return None
        body = row.get("message", {})
        if not isinstance(body, dict):
            return None
        role = body.get("role", row["type"])
        text = text_blocks(body.get("content"))
        phase = body.get("stop_reason")
        message_id = row.get("uuid") or body.get("id")
    elif agent == "antigravity":
        row_type = row.get("type")
        step_index = row.get("step_index")
        message_id = f"step-{step_index}" if step_index is not None else None
        if row_type == "USER_INPUT" and row.get("source") == "USER_EXPLICIT":
            raw_text = row.get("content")
            if not isinstance(raw_text, str):
                return None
            match = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw_text, flags=re.S)
            if match:
                text = match.group(1)
            else:
                text = re.sub(r"<(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)\b.*?</(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)>", "", raw_text, flags=re.S)
            role = "user"
            phase = None
        elif row_type == "PLANNER_RESPONSE" and row.get("source") == "MODEL":
            role = "assistant"
            text = row.get("content")
            phase = "commentary" if row.get("tool_calls") else "final"
        else:
            return None
    else:
        body = row.get("payload", {})
        if not isinstance(body, dict):
            return None
        if row.get("type") == "response_item" and body.get("type") == "message":
            role = body.get("role")
            phase = body.get("phase") or body.get("channel")
            if role not in {"user", "assistant"} or phase in {"analysis", "summary"}:
                return None
            text = text_blocks(body.get("content"))
            message_id = body.get("id")
        elif row.get("type") == "event_msg" and body.get("type") in {"user_message", "agent_message"}:
            role = "user" if body["type"] == "user_message" else "assistant"
            text = body.get("message", "")
            phase = body.get("phase")
            message_id = body.get("id")
            if phase in {"analysis", "summary"}:
                return None
        else:
            return None
    if role not in {"user", "assistant"} or not isinstance(text, str):
        return None
    text = re.sub(r"<in-app-browser-context\b.*?</in-app-browser-context>", "", text, flags=re.S).strip()
    text = re.sub(r"^## My request:\s*", "", text)
    if not text or text.startswith(("# AGENTS.md instructions", "<environment_context>", "<task-notification>")):
        return None
    return {"role": role, "phase": phase, "messageId": message_id, "text": text}


def indexed_file(path: Path, agent: str, cache_dir: Path, use_cache: bool = True, *, ag_meta: dict | None = None) -> tuple[dict, bool]:
    stat = path.stat()
    signature = [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns] + ([ag_meta] if agent == "antigravity" else [])
    project_signature = [[p['code'], p['name']] for p in PROJECT_CONFIG if p.get('active', True)]
    cache_path = cache_dir / (hashlib.sha256(str(path.resolve()).encode()).hexdigest() + ".json")
    if use_cache and cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if cached.get("version") == 4 and cached.get("signature") == signature and cached.get('projectSignature') == project_signature:
                return cached, True
        except (OSError, ValueError):
            pass
    info = metadata(path, agent, ag_meta=ag_meta)
    result = {"version": 4, "signature": signature, "projectSignature": project_signature, "info": info, "messages": [], "invalidLines": 0}
    cwd, turn = info.get("cwd", ""), None
    with open_log(path) as stream:
        for number, line in enumerate(stream, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                result["invalidLines"] += 1
                continue
            if not isinstance(row, dict):
                result["invalidLines"] += 1
                continue
            payload = row.get("payload", {})
            if row.get("cwd"):
                cwd = row["cwd"]
            if isinstance(payload, dict):
                if row.get("type") == "turn_context" and payload.get("cwd"):
                    cwd = payload["cwd"]
                if row.get("type") == "event_msg" and payload.get("type") == "task_started":
                    turn = payload.get("turn_id")
            when = timestamp(row.get("timestamp") or row.get("created_at"))
            message = visible_message(row, agent)
            if when is None or message is None:
                continue
            result["messages"].append({"path": str(path), "line": number, "timestamp": when.astimezone(LOCAL).isoformat(),
                "role": message["role"], "phase": message["phase"], "messageId": message["messageId"], "turnId": turn,
                "characters": len(message["text"]), "sha256": hashlib.sha256(message["text"].encode()).hexdigest(), "cwd": cwd,
                "mentionedProjects": [p['code'] for p in PROJECT_CONFIG if p.get('active', True) and any(value.casefold() in message['text'].casefold() for value in (p['code'], p['name']))]})
    final = path.stat()
    if use_cache and [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns] == [final.st_size, final.st_mtime_ns, final.st_ctime_ns]:
        cache_dir.mkdir(parents=True, exist_ok=True)
        temp = cache_path.with_suffix(".tmp")
        temp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        temp.replace(cache_path)
    return result, False


def write_index(index: dict, output: Path):
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(output)


def scan(home: Path, start: datetime, end: datetime, roots: dict[str, list[str]], output: Path,
         daily_window: dict | None = None, *, session_projects: dict | None = None, use_cache: bool = True) -> dict:
    snapshot_at = datetime.now(LOCAL)
    cutoff = min(end, snapshot_at)
    source_roots = [
        ("claude-code", home / ".claude/projects"),
        ("codex", home / ".codex/sessions"),
        ("codex", home / ".codex/archived_sessions"),
        ("antigravity", home / ".gemini/antigravity/brain"),
    ]
    stats, sessions, seen, candidates = [], {}, set(), []
    cache_dir = home / ".codex/state/project-reports/session-cache"
    ag_summaries = {}
    ag_error = None
    try:
        ag_summaries = antigravity_summaries(home)
    except (OSError, sqlite3.Error) as exc:
        ag_error = str(exc)
    for agent, root in source_roots:
        stat = {"agent": agent, "root": str(root), "exists": root.exists(), "inspectedFiles": 0,
                "metadataMissingFiles": 0, "projectFiles": 0, "periodFiles": 0, "duplicateMessages": 0,
                "invalidLines": 0, "cachedFiles": 0, "errors": []}
        if agent == "antigravity" and ag_error:
            stat["errors"].append({"path": str(home / ".gemini/antigravity/conversation_summaries.db"), "error": ag_error})
        stats.append(stat)
        for path in log_files(root, agent):
            stat["inspectedFiles"] += 1
            try:
                ag_meta = ag_summaries.get(path.parents[2].name) if agent == "antigravity" else None
                indexed, cached = indexed_file(path, agent, cache_dir, use_cache, ag_meta=ag_meta)
                stat["cachedFiles"] += int(cached)
                info = indexed["info"]
                if not info:
                    stat["metadataMissingFiles"] += 1
                    continue
                session_id = info.get("sessionId") or path.stem
                override = (session_projects or {}).get(f"{agent}:{session_id}") or (session_projects or {}).get(session_id)
                if override and override not in active_project_codes():
                    raise ValueError(f"会话映射的项目无效：{override}")
                file_projects, file_matches = set(), 0
                for record in indexed["messages"]:
                    if override:
                        matched = [override]
                    else:
                        cwds = info.get("cwds") or ([record["cwd"]] if record["cwd"] else [])
                        if record["cwd"] and record["cwd"] != info.get("cwd", ""):
                            cwds = [record["cwd"]]
                        matched = list(dict.fromkeys(p for c in cwds if (p := match_project(c, roots))))
                    for project in matched:
                        file_projects.add(project)
                    when = timestamp(record["timestamp"])
                    if not start <= when < cutoff:
                        continue
                    if not matched:
                        if record["mentionedProjects"]:
                            candidates.append({"agent": agent, "sessionId": session_id, "path": str(path), "line": record["line"], "projects": record["mentionedProjects"], "timestamp": record["timestamp"]})
                        continue
                    for project in matched:
                        key = f"{agent}:{project}:{session_id}"
                        identity = record["messageId"] or record["turnId"] or record["timestamp"]
                        id_key = (agent, project, session_id, record["role"], identity, record["sha256"])
                        semantic_key = (agent, project, session_id, record["turnId"] or identity, record["role"], record["sha256"])
                        if id_key in seen or semantic_key in seen:
                            stat["duplicateMessages"] += 1
                            continue
                        seen.update((id_key, semantic_key))
                        entry = {k: v for k, v in record.items() if k != "mentionedProjects"}
                        session = sessions.setdefault(key, {"key": key, "agent": agent, "project": project, "sessionId": session_id,
                                                            "cwd": record["cwd"], "subagent": info.get("subagent", False), "messages": []})
                        session["messages"].append(entry)
                        file_matches += 1
                stat["projectFiles"] += bool(file_projects)
                stat["periodFiles"] += bool(file_matches)
                if file_projects:
                    stat["invalidLines"] += indexed["invalidLines"]
            except (OSError, RuntimeError, ValueError, EOFError) as exc:
                stat["errors"].append({"path": str(path), "error": str(exc)})
        print(json.dumps({"agent": agent, "root": str(root), "inspected": stat["inspectedFiles"], "cached": stat["cachedFiles"], "projectFiles": stat["projectFiles"], "periodFiles": stat["periodFiles"], "errors": len(stat["errors"])}, ensure_ascii=False), file=sys.stderr, flush=True)
    for session in sessions.values():
        session["messages"].sort(key=lambda m: (m["timestamp"], m["path"], m["line"]))
        session["first"], session["last"] = session["messages"][0]["timestamp"], session["messages"][-1]["timestamp"]
        session["messageCount"] = len(session["messages"])
        session["roles"] = dict(Counter(m["role"] for m in session["messages"]))
    collection = {"schemaVersion": 2, "generatedAt": datetime.now(LOCAL).isoformat(), "snapshotAt": snapshot_at.isoformat(),
                  "collectedThroughExclusive": cutoff.isoformat(), "startInclusive": start.isoformat(), "endExclusive": end.isoformat(),
                  "sources": stats, "projectScope": list(roots), "unmatchedCandidates": candidates,
                  "sessions": sorted(sessions.values(), key=lambda s: (s["project"], s["agent"], s["last"]))}
    if daily_window is not None:
        collection["dailyWindow"] = daily_window
    write_index(collection, output)
    return collection


def compact_summary(index: dict, output: Path):
    totals = []
    for project in active_project_codes():
        for agent in AGENTS:
            sessions = [s for s in index["sessions"] if s["project"] == project and s["agent"] == agent]
            totals.append({"project": project, "agent": agent, "sessions": len(sessions), "messages": sum(s["messageCount"] for s in sessions)})
    return {"index": str(output), "period": [index["startInclusive"], index["endExclusive"]], "cutoff": index["collectedThroughExclusive"], "coverage": coverage_status(index), "candidateMessages": len(index.get("unmatchedCandidates", [])), "errors": sum(len(s["errors"]) for s in index["sources"]), "invalidLines": sum(s["invalidLines"] for s in index["sources"]), "metadataMissingFiles": sum(s["metadataMissingFiles"] for s in index["sources"])}


def read_messages(index: dict, key: str, offset: int, limit: int, max_chars: int) -> dict:
    matches = [s for s in index["sessions"] if s["key"] == key or s["sessionId"] == key]
    if len(matches) != 1:
        raise ValueError("请使用索引中的精确 session key，确保只匹配一个会话")
    session = matches[0]
    selected = session["messages"][offset:offset + limit]
    by_path = defaultdict(dict)
    for order, ref in enumerate(selected):
        by_path[ref["path"]][ref["line"]] = (order, ref)
    results = []
    for filename, wanted in by_path.items():
        with open_log(Path(filename)) as stream:
            for number, line in enumerate(stream, 1):
                if number > max(wanted):
                    break
                if number not in wanted:
                    continue
                order, ref = wanted[number]
                message = visible_message(json.loads(line), session["agent"])
                if not message or hashlib.sha256(message["text"].encode()).hexdigest() != ref["sha256"]:
                    raise ValueError(f"原会话记录已变化，请重新建立索引：{filename}:{number}")
                text = message["text"]
                results.append((order, {**ref, "text": text[:max_chars] if max_chars else text, "truncated": bool(max_chars and len(text) > max_chars)}))
    if len(results) != len(selected):
        raise ValueError("部分索引消息已移动，请重新扫描会话")
    for _, item in results:
        if not item["truncated"]:
            next(ref for ref in selected if ref["path"] == item["path"] and ref["line"] == item["line"])["readComplete"] = True
    return {"session": {k: v for k, v in session.items() if k != "messages"}, "offset": offset, "nextOffset": offset + len(selected) if offset + len(selected) < session["messageCount"] else None, "messages": [item for _, item in sorted(results)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    scan_parser = commands.add_parser("scan")
    scan_parser.add_argument("--start", help="Asia/Shanghai date or ISO timestamp; overrides the daily checkpoint")
    scan_parser.add_argument("--end", help="Inclusive date or exclusive ISO timestamp; defaults to now")
    scan_parser.add_argument("--daily-root", type=Path, help="Resume daily collection from the last saved coverage checkpoint")
    scan_parser.add_argument("--home", type=Path, default=Path.home())
    scan_parser.add_argument("--output", type=Path, required=True)
    scan_parser.add_argument("--project-map", type=Path, help="JSON with roots and sessionProjects mappings")
    scan_parser.add_argument("--no-cache", action="store_true")
    list_parser = commands.add_parser("list")
    list_parser.add_argument("--index", type=Path, required=True)
    list_parser.add_argument("--agent", choices=AGENTS)
    list_parser.add_argument("--project", choices=active_project_codes())
    read_parser = commands.add_parser("read")
    read_parser.add_argument("--index", type=Path, required=True)
    read_parser.add_argument("--session", required=True)
    read_parser.add_argument("--offset", type=int, default=0)
    read_parser.add_argument("--limit", type=int, default=10)
    read_parser.add_argument("--max-chars", type=int, default=2500)
    args = parser.parse_args()
    if args.action == "scan":
        try:
            start, end, window = scan_window(args.daily_root, args.start, args.end)
        except ValueError as exc:
            parser.error(str(exc))
        mapping = json.loads(args.project_map.read_text(encoding="utf-8")) if args.project_map else {}
        data = scan(args.home, start, end, project_roots(args.home, mapping.get("roots")), args.output, window, session_projects=mapping.get("sessionProjects"), use_cache=not args.no_cache)
        result = compact_summary(data, args.output)
    else:
        data = json.loads(args.index.read_text(encoding="utf-8"))
        if args.action == "list":
            result = [{k: v for k, v in s.items() if k != "messages"} for s in data["sessions"] if (not args.agent or args.agent == s["agent"]) and (not args.project or args.project == s["project"])]
        else:
            if args.offset < 0 or args.limit < 1 or args.max_chars < 0:
                parser.error("offset 和 max-chars 应为非负值，limit 应为正值")
            result = read_messages(data, args.session, args.offset, args.limit, args.max_chars)
            write_index(data, args.index)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
