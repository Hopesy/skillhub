"""Resolve the next daily-report window and persist completed source coverage."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

from build_dashboard import report_dates, split_report_entries
from report_model import AGENTS

LOCAL = timezone(timedelta(hours=8))


def parse_time(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return (result if result.tzinfo else result.replace(tzinfo=LOCAL)).astimezone(LOCAL)


def parse_bound(value: str, *, end: bool = False) -> datetime:
    result = parse_time(value)
    return result + timedelta(days=1) if end and len(value) == 10 else result


def root_key(root: Path) -> str:
    return root.resolve().as_posix().casefold()


def checkpoint_path(root: Path, state_dir: Path | None = None) -> Path:
    state_dir = state_dir or Path.home() / ".codex" / "state" / "project-reports"
    digest = hashlib.sha256(root_key(root).encode()).hexdigest()[:16]
    return state_dir / f"{digest}-daily.json"


def daily_start(root: Path, now: datetime | None = None, *, state_dir: Path | None = None) -> dict:
    now = now or datetime.now(LOCAL)
    path = checkpoint_path(root, state_dir)
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("reportRoot") != root_key(root):
            raise ValueError("日报检查点与报告目录不匹配。")
        start = parse_time(saved["coveredThroughExclusive"])
        if start > now:
            raise ValueError("日报检查点晚于当前时间，请核对系统时间和状态记录。")
        return {"startInclusive": start.isoformat(), "basis": "checkpoint", "checkpointPath": str(path)}
    archive = root / "data" / "daily.md"
    days = [report_dates(archive, markdown)[0] for _, markdown in split_report_entries(archive)] if archive.exists() else []
    # Legacy reports have dates but no trustworthy source cutoff. Re-read that day.
    day = max((day for day in days if day <= now.date().isoformat()), default=None)
    start = parse_time(day) if day else now.replace(hour=0, minute=0, second=0, microsecond=0)
    return {"startInclusive": start.isoformat(), "basis": "latest-report-date" if day else "first-report", "checkpointPath": str(path)}


def scan_window(root: Path | None, start: str | None, end: str | None, *, now: datetime | None = None, state_dir: Path | None = None) -> tuple[datetime, datetime, dict | None]:
    now = now or datetime.now(LOCAL)
    if start:
        begin = parse_bound(start)
        finish = parse_bound(end, end=True) if end else now
        window = {"mode": "explicit"}
    else:
        if root is None or end:
            raise ValueError("请指定 --daily-root 自动衔接日报，或使用 --start 与可选 --end 指定取材范围。")
        window = {**daily_start(root, now, state_dir=state_dir), "mode": "daily-incremental", "reportRoot": root_key(root), "reportDate": now.date().isoformat()}
        begin, finish = parse_time(window["startInclusive"]), now
    if begin >= finish:
        raise ValueError("取材结束时间应晚于开始时间。")
    return begin, finish, window


def prepare_checkpoint(root: Path, report_day: str, source_index: Path | None, coverage_complete: bool, *, state_dir: Path | None = None) -> dict | None:
    # Formatting-only saves and incomplete reads preserve the previous checkpoint.
    if not coverage_complete:
        return None
    if source_index is None:
        raise ValueError("推进日报检查点需要 --source-index 指向已核对的会话索引。")
    index = json.loads(source_index.read_text(encoding="utf-8"))
    window = index.get("dailyWindow", {})
    # User-selected historical windows are independent of the continuous daily stream.
    if window.get("mode") == "explicit":
        return None
    if window.get("mode") != "daily-incremental" or window.get("reportRoot") != root_key(root):
        raise ValueError("请使用目标报告目录的 --daily-root 索引更新检查点。")
    if window.get("reportDate") != report_day:
        raise ValueError("日报日期应与本次默认取材窗口的报告日期一致。")
    begin = parse_time(index["startInclusive"])
    cutoff = parse_time(index["collectedThroughExclusive"])
    snapshot = parse_time(index["snapshotAt"])
    if parse_time(window["startInclusive"]) != begin or not begin < cutoff <= snapshot <= datetime.now(LOCAL):
        raise ValueError("会话索引的起止时间或快照时间异常，请重新取材。")
    previous = parse_time(daily_start(root, state_dir=state_dir)["startInclusive"])
    if begin > previous:
        raise ValueError("本次取材与上次检查点之间存在空档，请补查后保存检查点。")
    if cutoff <= previous:
        return None
    sources = index.get("sources", [])
    if any(not any(s.get("agent") == agent and s.get("exists") for s in sources) for agent in AGENTS):
        raise ValueError("请完成 Claude Code、Codex 与 Antigravity 三类来源覆盖后推进检查点。")
    if any(s.get("errors") or s.get("invalidLines") for s in sources):
        raise ValueError("会话索引仍有读取异常，请补查；可先保存日报并保留原检查点。")
    if any(not message.get("readComplete") for session in index.get("sessions", []) for message in session["messages"]):
        raise ValueError("本期会话正文尚有待补读内容，请完成完整阅读后推进检查点。")
    return {"schemaVersion": 1, "reportRoot": root_key(root), "reportDate": report_day,
            "coverageStartInclusive": begin.isoformat(), "coveredThroughExclusive": cutoff.isoformat(),
            "sourceIndex": str(source_index.resolve())}


def commit_checkpoint(root: Path, checkpoint: dict, *, state_dir: Path | None = None) -> Path:
    path = checkpoint_path(root, state_dir)
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if parse_time(existing["coveredThroughExclusive"]) >= parse_time(checkpoint["coveredThroughExclusive"]):
            return path
    time_key = "initializedAt" if checkpoint.get("basis") == "legacy-anchor" else "generatedAt"
    checkpoint = {**checkpoint, time_key: datetime.now(LOCAL).isoformat()}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.home() / "Documents" / "项目工作报告")
    args = parser.parse_args()
    print(json.dumps(daily_start(args.root), ensure_ascii=False, indent=2))
