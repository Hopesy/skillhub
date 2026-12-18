"""Shared report rules, daily parsing, and evidence-review validation."""
from __future__ import annotations
from datetime import date, datetime, timedelta
from pathlib import Path
import hashlib
import json
import re

from project_registry import PROJECTS, BY_NAME, BY_CODE, active_projects, term_rules
AGENTS = ("claude-code", "codex", "antigravity")
SECTIONS = ("今日", "明天")
WEEKLY_SECTIONS = ("本周完成", "下周计划", "需关注")
NO_PLAN = "暂无已确认安排。"
BRIEF_START = "<!-- brief:start -->"
BRIEF_END = "<!-- brief:end -->"


def check_term_rules(body: str, context_label: str) -> None:
    for rule in term_rules():
        if re.search(rule["pattern"], body):
            raise ValueError(f"{context_label}{rule['message']}")


def split_brief(markdown: str) -> tuple[str, str | None]:
    if BRIEF_START not in markdown and BRIEF_END not in markdown:
        return markdown, None
    if markdown.count(BRIEF_START) != 1 or markdown.count(BRIEF_END) != 1:
        raise ValueError("简报区块需要一组完整的起止标记。")
    detail, tail = markdown.split(BRIEF_START, 1)
    if BRIEF_END not in tail:
        raise ValueError("简报结束标记应位于开始标记之后。")
    brief, remaining = tail.split(BRIEF_END, 1)
    if remaining.strip():
        raise ValueError("简报应放在本期报告末尾。")
    return detail.rstrip() + "\n", brief.strip()


def _parse_brief_sections(text: str, allowed_sections: tuple[str, ...], *, required_sections: tuple[str, ...], empty_plan_section: str) -> dict:
    sections = {s: {} for s in allowed_sections}
    current, seen, empty_plan = None, [], False
    headers = {s + "：" for s in allowed_sections}
    for line in text.splitlines():
        line = line.strip()
        if not line or line in ("## 简报", "## 领导简报"):
            continue
        if line in headers:
            current = line[:-1]
            if current in seen:
                raise ValueError("简报的章节重复。")
            seen.append(current)
            continue
        if line == NO_PLAN and current == empty_plan_section:
            empty_plan = True
            continue
        item = re.fullmatch(r"(\d+)\.\s+([^：]+)：(.+)", line)
        if current is None or not item or item[2] not in BY_NAME or not item[3].strip():
            raise ValueError("简报使用“1. 项目名称：一句话”格式。")
        code, body = BY_NAME[item[2]], item[3].strip()
        if code in sections[current]:
            raise ValueError("简报每个章节内同一项目只写一条。")
        if int(item[1]) != len(sections[current]) + 1:
            raise ValueError("简报每个章节从 1 开始连续编号。")
        check_term_rules(body, "简报")
        sections[current][code] = [body]
    expected_order = [s for s in allowed_sections if s in seen]
    if seen != expected_order or any(s not in seen for s in required_sections) or not sections[required_sections[0]]:
        raise ValueError(f"简报按顺序包含{'、'.join(required_sections)}，并填写{required_sections[0]}重点。")
    if not sections[empty_plan_section] and not empty_plan:
        raise ValueError(f"简报请填写{empty_plan_section}或明确空状态。")
    if empty_plan and sections[empty_plan_section]:
        raise ValueError(f"简报已有{empty_plan_section}，请移除空状态。")
    return sections


def parse_brief(text: str) -> dict:
    return _parse_brief_sections(text, SECTIONS, required_sections=SECTIONS, empty_plan_section="明天")


def parse_weekly_brief(text: str) -> dict:
    return _parse_brief_sections(text, WEEKLY_SECTIONS, required_sections=("本周完成", "下周计划"), empty_plan_section="下周计划")


def render_brief_text(brief: dict, sections: tuple[str, ...] = SECTIONS, *, empty_plan_section: str = "明天", optional_sections: tuple[str, ...] = ()) -> str:
    parts = []
    for section in sections:
        lines = [section + "："]
        for project in PROJECTS:
            items = brief.get(section, {}).get(project["code"], [])
            if items:
                lines.append(f"{len(lines)}. {project['name']}：{items[0]}")
        if len(lines) == 1:
            if section in optional_sections:
                continue
            if section == empty_plan_section:
                lines.append(NO_PLAN)
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def render_weekly_brief_text(brief: dict) -> str:
    return render_brief_text(brief, WEEKLY_SECTIONS, empty_plan_section="下周计划", optional_sections=("需关注",))


def content_hash(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode()).hexdigest()


def archive_hash(path: Path) -> str:
    return content_hash(path.read_text(encoding="utf-8-sig")) if path.exists() else "missing"


def parse_daily(markdown: str, *, partial: bool = False) -> dict:
    markdown, brief_text = split_brief(markdown)
    lines = markdown.strip().splitlines()
    if not lines:
        raise ValueError("日报内容为空。")
    heading = re.fullmatch(r"#\s+.*日报[（(](\d{4}\.\d{2}\.\d{2})[）)]", lines[0].strip())
    if not heading:
        raise ValueError("日报一级标题应为 # 日报（YYYY.MM.DD）。")
    day = date.fromisoformat(heading[1].replace(".", "-"))
    result = {"day": day.isoformat(), "preface": [], "sections": {s: {} for s in SECTIONS}, "emptyPlan": False}
    current = None
    seen = []
    for raw in lines[1:]:
        line = raw.strip()
        if not line:
            continue
        match = re.fullmatch(r"(今日|明天)：(\d{4}\.\d{2}\.\d{2})", line)
        if match:
            current = match[1]
            expected = day + timedelta(days=current == "明天")
            if match[2] != expected.strftime("%Y.%m.%d"):
                raise ValueError(f"{current}日期应为 {expected:%Y.%m.%d}，并与章节名称同一行。")
            if current in seen:
                raise ValueError(f"日报章节重复：{current}")
            seen.append(current)
            continue
        if current is None:
            if line.startswith(("统计范围：", "统计截止：", "统计截止时间：")):
                result["preface"].append(line)
                continue
            raise ValueError(f"日报章节前的内容格式异常：{line[:80]}")
        if line == NO_PLAN and current == "明天":
            result["emptyPlan"] = True
            continue
        item = re.fullmatch(r"- \*\*([^：*]+)：\*\*(.+)", line)
        if not item or item[1] not in BY_NAME or not item[2].strip():
            raise ValueError(f"事项应使用规范的加粗项目前缀：{line[:80]}")
        body = item[2].strip()
        check_term_rules(body, "报告正文")
        project = BY_NAME[item[1]]
        items = result["sections"][current].setdefault(project, [])
        if body in items:
            raise ValueError(f"{current}的{item[1]}事项重复。")
        items.append(body)
    if seen != [s for s in SECTIONS if s in seen] or (not partial and seen != list(SECTIONS)):
        raise ValueError("日报按顺序包含今日、明天两个章节，日期写在同一行。")
    if not any(result["sections"][s] for s in SECTIONS):
        raise ValueError("日报需要至少一项实际工作内容。")
    if not partial and not result["sections"]["今日"]:
        raise ValueError("请补充今日的实际进展。")
    if not partial and not result["sections"]["明天"] and not result["emptyPlan"]:
        raise ValueError("请补充明天安排；安排尚待确定时填写“暂无已确认安排。”。")
    if result["emptyPlan"] and result["sections"]["明天"]:
        raise ValueError("明天已有具体安排，请移除重复的空状态说明。")
    if brief_text is not None:
        result["brief"] = parse_brief(brief_text)
    return result


def render_daily(report: dict) -> str:
    day = date.fromisoformat(report["day"])
    parts = [f"# 日报（{day:%Y.%m.%d}）"] + report["preface"]
    for section in SECTIONS:
        section_day = day + timedelta(days=section == "明天")
        parts.append(f"{section}：{section_day:%Y.%m.%d}")
        for project in PROJECTS:
            for item in report["sections"][section].get(project["code"], []):
                parts.append(f"- **{project['name']}：**{item}")
        if section == "明天" and not report["sections"][section] and report["emptyPlan"]:
            parts.append(NO_PLAN)
    if report.get("brief") is not None:
        parts.append(BRIEF_START + "\n## 简报\n\n" + render_brief_text(report["brief"]) + "\n" + BRIEF_END)
    return "\n\n".join(parts) + "\n"


def merge_daily(existing: dict, incoming: dict) -> dict:
    result = json.loads(json.dumps(existing))
    if result["day"] != incoming["day"]:
        raise ValueError("合并日报的日期应一致。")
    if incoming["preface"]:
        result["preface"] = incoming["preface"]
    for section in SECTIONS:
        result["sections"][section].update(incoming["sections"][section])
    if incoming.get("brief") is not None:
        brief = result.setdefault("brief", {s: {} for s in SECTIONS})
        for section in SECTIONS:
            brief[section].update(incoming["brief"][section])
    result["emptyPlan"] = not result["sections"]["明天"]
    return result


def validate_project_entries(report: dict) -> None:
    """Enforce the current daily layout when saving; older reports remain readable."""
    for section in SECTIONS:
        for code, items in report["sections"][section].items():
            if len(items) > 1:
                raise ValueError(f"{section}的{BY_CODE[code]['name']}应合并为一条；每个章节内同一项目只写一条。")


def validate_brief(report: dict, *, previous: dict | None = None, incoming: dict | None = None, required: bool = False) -> None:
    brief = report.get("brief")
    if brief is None:
        if required or (previous and previous.get("brief") is not None):
            raise ValueError("请为本期日报同步编写简报。")
        return
    for section in SECTIONS:
        if set(brief[section]) != set(report["sections"][section]):
            raise ValueError(f"简报的{section}项目应与详细留痕对应。")
        for code, items in brief[section].items():
            if len(items) != 1 or not items[0].strip():
                raise ValueError("简报每个章节每项目填写一句简要内容。")
            if previous and previous.get("brief") is not None:
                changed = previous["sections"][section].get(code) != report["sections"][section].get(code)
                supplied = (incoming or {}).get("brief", {}).get(section, {}).get(code)
                if changed and not supplied:
                    raise ValueError(f"{BY_CODE[code]['name']}的{section}留痕已变化，请同步核对并提供该项简报。")


def quality_notes(report: dict) -> list[str]:
    notes = []
    for section in SECTIONS:
        for code, items in report["sections"][section].items():
            if len(items) > 1 or any(len(item) > 180 for item in items):
                notes.append(f"{section}·{BY_CODE[code]['name']}可进一步归纳；明确要求的详细内容按用户安排保留。")
        for code, items in report.get("brief", {}).get(section, {}).items():
            if any(len(item) > 60 for item in items):
                notes.append(f"简报{section}·{BY_CODE[code]['name']}建议压缩为一句短话，突出主要结果或行动。")
    return notes


def validate_review(review: dict, report: dict, index: dict | None = None) -> None:
    if review.get("reportDate") != report["day"]:
        raise ValueError("事实核对记录的报告日期应与日报一致。")
    facts, plans = review.get("facts", []), review.get("plans", [])
    ids = [f.get("id") for f in facts]
    if not all(ids) or len(ids) != len(set(ids)):
        raise ValueError("候选成果需要稳定且唯一的事项 ID。")
    valid_status = {"in_progress", "implemented", "verified", "deployed", "accepted", "blocked"}
    for fact in facts:
        if fact.get("project") not in BY_CODE or fact.get("status") not in valid_status:
            raise ValueError("成果需要有效项目和明确阶段状态。")
        for field in ("occurredAt", "recordedAt", "confirmedAt"):
            parsed = datetime.fromisoformat(fact.get(field, "").replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError("事实时间使用带时区的 ISO 时间戳。")
        if not fact.get("evidence") or any(not e.get("reference") for e in fact["evidence"]):
            raise ValueError("每项成果需要可回查的来源位置。")
        if fact.get("metrics") and any(not m.get("scope") or not m.get("reference") for m in fact["metrics"]):
            raise ValueError("量化指标需要记录验证范围和来源。")
    for plan in plans:
        if plan.get("basis") not in {"user", "confirmed_next_step", "carryover", "stage_goal"} or not plan.get("reference") or not plan.get("expectedResult"):
            raise ValueError("明天计划需要依据、预期结果及可回查位置。")
        if plan["basis"] == "stage_goal" and not plan.get("stageReviewedAt"):
            raise ValueError("阶段目标生成计划前需核对当前阶段状态。")
    for section, entries in (("今日", facts), ("明天", plans)):
        covered = {(entry.get("project"), entry.get("text")) for entry in entries}
        required = {(code, item) for code, items in report["sections"][section].items() for item in items}
        if required - covered:
            raise ValueError(f"{section}有事项缺少对应的事实或计划依据。")
    if report.get("brief") is not None:
        entries = review.get("briefReview", [])
        covered = {(entry.get("section"), entry.get("project"), entry.get("text")) for entry in entries if entry.get("reference")}
        required = {(section, code, items[0]) for section in SECTIONS for code, items in report["brief"][section].items()}
        if required - covered:
            raise ValueError("简报各项需要对应的留痕依据及事实状态核对。")
    previous = review.get("previousPlanReview")
    if not isinstance(previous, list) or not previous:
        raise ValueError("请记录上一份日报计划的完成、延续、调整情况；首次生成写明 first_report。")
    for item in previous:
        if item.get("status") not in {"completed", "continuing", "changed", "blocked", "first_report", "no_plan"}:
            raise ValueError("上一份计划需要明确的推进状态。")
        if item["status"] not in {"first_report", "no_plan"} and (not item.get("plan") or not item.get("reference")):
            raise ValueError("上一份计划的推进结论需要原计划和当前来源。")
    if index:
        decisions = {str(d.get("path")) + ":" + str(d.get("line")): d for d in review.get("candidateDecisions", [])}
        for candidate in index.get("unmatchedCandidates", []):
            decision = decisions.get(candidate["path"] + ":" + str(candidate["line"]))
            if not decision or decision.get("decision") not in {"included", "irrelevant", "duplicate"} or not decision.get("reason"):
                raise ValueError("项目外的候选会话需要逐项核对归属并记录处理结果。")
        if review.get("sourceWindow") != {"startInclusive": index["startInclusive"], "endExclusive": index["collectedThroughExclusive"]}:
            raise ValueError("事实核对记录应覆盖本次索引的完整时间范围。")


def coverage_status(index: dict) -> list[dict]:
    rows = []
    codes = index.get('projectScope', [p['code'] for p in active_projects()])
    for code in codes:
        for agent in AGENTS:
            sources = [s for s in index.get("sources", []) if s["agent"] == agent]
            messages = [m for session in index.get("sessions", []) if session["project"] == code and session["agent"] == agent for m in session["messages"]]
            pending = sum(not m.get("readComplete", False) for m in messages)
            candidates = sum(c["agent"] == agent and code in c["projects"] for c in index.get("unmatchedCandidates", []))
            status = "source_unavailable" if not any(s["exists"] for s in sources) else "read_error" if any(s.get("errors") or s.get("invalidLines") for s in sources) else "needs_mapping" if candidates else "awaiting_read" if pending else "read_complete" if messages else "verified_zero"
            rows.append({"project": code, "agent": agent, "status": status, "messages": len(messages), "unread": pending, "candidates": candidates})
    return rows
