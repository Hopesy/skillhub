"""Build an offline report dashboard from Markdown files using the standard library."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from report_model import PROJECTS, WEEKLY_SECTIONS, parse_daily, parse_weekly_brief, split_brief, render_brief_text, render_weekly_brief_text, validate_brief
from project_registry import refresh, revision



def project_ids(text: str, heading: bool = False) -> list[str]:
    value = text.lower()
    if heading:
        subject = re.split(r"[：:]", value)[0]
        subject = re.sub(r'^[一二三四五六七八九十\d]+[、.．]\s*', '', subject).strip()
        exact = [p['id'] for p in PROJECTS if subject == p['name'].lower() or subject == p['code'].lower()]
        if exact:
            return exact
        explicit = [p["id"] for p in PROJECTS if re.search(r'(?<![a-z0-9_])' + re.escape(p["code"].lower()) + r'(?![a-z0-9_])', value)]
        if explicit:
            return explicit[:1]
        # The heading's subject owns the block, even if its goal mentions another project.
        for project in PROJECTS:
            if subject.strip() == project['name'].lower() or any(alias.lower() in subject for alias in project["aliases"]):
                return [project["id"]]
    return [p["id"] for p in PROJECTS if any(a.lower() in value for a in p["aliases"])]


def inline(text: str) -> str:
    pattern = r"(`[^`\n]+`|\*\*[^*\n]+\*\*|\[[^\]\n]+\]\([^\)\n]+\))"
    chunks = re.split(pattern, text)
    result = []
    for part in chunks:
        if part.startswith("`") and part.endswith("`"):
            result.append("<code>" + html.escape(part[1:-1]) + "</code>")
        elif part.startswith("**") and part.endswith("**"):
            result.append("<strong>" + html.escape(part[2:-2]) + "</strong>")
        elif match := re.fullmatch(r"\[([^\]]+)\]\(([^)]+)\)", part):
            label, url = match.groups()
            if re.match(r"^[A-Za-z]:[/\\]", url):
                url = "file:///" + url.replace("\\", "/")
            scheme = urlsplit(url).scheme.lower()
            if scheme in {"https", "http", "mailto", "file"}:
                result.append(f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(label)}</a>')
            else:
                result.append(html.escape(label))
        else:
            result.append(html.escape(part))
    return "".join(result)


def render_md(text: str) -> str:
    """Render report-oriented headings, paragraphs, lists, links, tables and code safely."""
    lines = text.splitlines()
    output, paragraph = [], []
    list_type = None
    i = 0

    def flush_paragraph():
        if paragraph:
            output.append("<p>" + inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()

    def close_list():
        nonlocal list_type
        if list_type:
            output.append(f"</{list_type}>")
            list_type = None

    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("```"):
            flush_paragraph()
            close_list()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            output.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
        elif not line:
            flush_paragraph()
            # Blank lines between list items preserve the same list.
        elif i + 1 < len(lines) and "|" in line and re.fullmatch(r"[\s|:\-]+", lines[i + 1]) and "---" in lines[i + 1]:
            flush_paragraph()
            close_list()
            cells = lambda row: [inline(c.strip()) for c in row.strip().strip("|").split("|")]
            output.append('<div class="table-scroll"><table><thead><tr>' + "".join(f"<th>{c}</th>" for c in cells(line)) + "</tr></thead><tbody>")
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                output.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells(lines[i])) + "</tr>")
                i += 1
            output.append("</tbody></table></div>")
            continue
        elif match := re.match(r"^(#{1,6})\s+(.+)$", line):
            flush_paragraph()
            close_list()
            level = min(6, max(3, len(match[1])))
            output.append(f"<h{level}>{inline(match[2])}</h{level}>")
        elif match := re.match(r"^(?:[-*+]\s+|(\d+)[.)]\s+)(.+)$", line):
            flush_paragraph()
            kind = "ol" if match[1] else "ul"
            if kind != list_type:
                close_list()
                output.append(f"<{kind}>")
                list_type = kind
            output.append("<li>" + inline(match[2]) + "</li>")
        elif line.startswith("> "):
            flush_paragraph()
            close_list()
            output.append("<blockquote>" + inline(line[2:]) + "</blockquote>")
        else:
            close_list()
            paragraph.append(line)
        i += 1
    flush_paragraph()
    close_list()
    return "\n".join(output)


def parse_sections(markdown: str, kind: str, report_day: str | None = None) -> list[dict]:
    sections = []
    section = {"title": "今日" if kind == "daily" else "正文", "blocks": []}
    heading = ""
    content = []

    def flush():
        nonlocal content, heading
        raw = "\n".join(content).strip()
        if raw or heading:
            prefix = re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)?(?:\*\*)?(?:【([^】]+)】|([^：:\n*]+)[：:])", raw)
            owner = heading or ((prefix[1] or prefix[2]) if prefix else "")
            section["blocks"].append({"heading": heading, "projects": project_ids(owner, True) if owner else project_ids(raw), "html": render_md(raw)})
        content = []
        heading = ""

    def next_section(title):
        nonlocal section
        flush()
        if section["blocks"]:
            sections.append(section)
        section = {"title": "明天" if kind == "daily" and title == "计划" else title, "blocks": []}

    for line in markdown.splitlines():
        if re.match(r"^#\s", line):
            continue
        if re.match(r"^#{2,6}\s+\d{4}[.年/-]\d{1,2}", line):
            continue
        if kind == "daily" and (match := re.fullmatch(r"[（(](20\d{2}[./-]\d{1,2}[./-]\d{1,2})[）)]", line.strip())):
            section["note"] = match[1]
            continue
        if match := re.match(r"^##\s+(.+)$", line):
            next_section(match[1].strip())
        elif kind == "daily" and (match := re.match(r"^(?:\*\*)?(今日|明天|已完成|计划|需关注|待处理)(?:\*\*)?[：:]\s*(.*)$", line.strip())):
            next_section(match[1])
            tail = match[2].strip()
            section_date = re.fullmatch(r"[（(]?(20\d{2}[./-]\d{1,2}[./-]\d{1,2})[）)]?", tail)
            if section_date:
                section["note"] = section_date[1].replace("/", ".").replace("-", ".")
                continue
            for item in re.split(r"[；;]", tail):
                if item.strip():
                    content.append("- " + item.strip())
                    flush()
        elif (match := re.fullmatch(r"\*\*(.+)\*\*", line.strip())) or (match := re.match(r"^###\s+(.+)$", line)):
            flush()
            heading = match[1]
        elif not heading and re.match(r"^\s*[-*+]\s", line):
            flush()
            content.append(line)
        else:
            content.append(line)
    flush()
    if section["blocks"]:
        sections.append(section)
    for index, section in enumerate(sections):
        if kind == "daily" and report_day and section["title"] in {"今日", "明天"}:
            offset = 1 if section["title"] == "明天" else 0
            section.setdefault("note", (date.fromisoformat(report_day) + timedelta(days=offset)).strftime("%Y.%m.%d"))
        section["id"] = f"section-{index}"
        section["items"] = sum(len(re.findall(r"<li>", b["html"])) for b in section["blocks"])
    return sections


def report_dates(path: Path, markdown: str) -> tuple[str, str]:
    title_lines = "\n".join(line for line in markdown.splitlines() if line.startswith("# "))
    dates = []
    for y, m, d in re.findall(r"(20\d{2})[.年/-](\d{1,2})[.月/-](\d{1,2})", title_lines):
        try:
            dates.append(date(int(y), int(m), int(d)).isoformat())
        except ValueError:
            continue
    if dates:
        return min(dates), max(dates)
    match = re.search(r"(20\d{6})(?:-(\d{8}|\d{2}))?", path.stem)
    if match:
        start = datetime.strptime(match[1], "%Y%m%d").date()
        end_text = match[2]
        end = datetime.strptime(end_text, "%Y%m%d").date() if end_text and len(end_text) == 8 else start.replace(day=int(end_text)) if end_text else start
        return start.isoformat(), end.isoformat()
    raise ValueError(f"报告缺少有效日期：{path.name}")


def split_report_entries(path: Path) -> list[tuple[str, str]]:
    """Read dated level-one headings as independent reports in a Markdown archive."""
    text = path.read_text(encoding="utf-8-sig")
    entries = []
    title = None
    content = []
    fence = None
    for line in text.splitlines():
        stripped = line.lstrip()
        marker = re.match(r"^(`{3,}|~{3,})", stripped)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        heading = re.match(r"^#\s+(.+)$", line) if fence is None and marker is None else None
        if heading and re.search(r"20\d{2}[.年/-]\d{1,2}[.月/-]\d{1,2}", heading[1]):
            if title is not None:
                entries.append((title, "\n".join(content).strip() + "\n"))
            title = heading[1].strip()
            content = [line]
        elif title is not None:
            content.append(line)
    if title is not None:
        entries.append((title, "\n".join(content).strip() + "\n"))
    if text.strip() and not entries:
        raise ValueError(f"汇总文件缺少带日期的一级标题：{path}")
    return entries


def load_reports(root: Path) -> list[dict]:
    reports = []
    identities = set()
    for filename, kind in [("daily.md", "daily"), ("week.md", "weekly")]:
        path = root / "data" / filename
        if not path.exists():
            continue
        relative_path = path.relative_to(root).as_posix()
        for title, markdown in split_report_entries(path):
            start, end = report_dates(path, markdown)
            if kind == "daily" and start != end:
                raise ValueError(f"日报标题应对应单个日期：{title}")
            briefing = None
            detail_markdown, brief_text = split_brief(markdown)
            if kind == "daily":
                parsed = parse_daily(markdown)
                if parsed.get("brief") is not None:
                    validate_brief(parsed)
                    briefing = {"text": render_brief_text(parsed["brief"]), "sections": [
                        {"title": section, "items": [
                            {"project": p["id"], "name": p["name"], "text": parsed["brief"][section][p["code"]][0]}
                            for p in PROJECTS if p["code"] in parsed["brief"][section]]}
                        for section in ("今日", "明天")]}
            elif brief_text is not None:
                weekly_brief = parse_weekly_brief(brief_text)
                briefing = {"text": render_weekly_brief_text(weekly_brief), "sections": [
                    {"title": section, "items": [
                        {"project": p["id"], "name": p["name"], "text": weekly_brief[section][p["code"]][0]}
                        for p in PROJECTS if p["code"] in weekly_brief[section]]}
                    for section in WEEKLY_SECTIONS if section in ("本周完成", "下周计划") or weekly_brief[section]]}
            identity = f"{relative_path}#{start}:{end}"
            if identity in identities:
                raise ValueError(f"报告周期重复，请按来源确认最终版本后合并：{identity}")
            identities.add(identity)
            content = detail_markdown
            context_html = ""
            if kind == "daily":
                lines = detail_markdown.splitlines()
                first_section = next((i for i, line in enumerate(lines) if re.match(r"^(?:\*\*)?(?:今日|明天|已完成|计划)(?:\*\*)?[：:]", line.strip())), 0)
                preface = "\n".join(line for line in lines[:first_section] if not line.startswith("#")).strip()
                context_html = render_md(preface)
                content = "\n".join(lines[first_section:])
            else:
                lines = detail_markdown.splitlines()
                first_section = next((i for i, line in enumerate(lines) if re.match(r"^##\s+", line.strip())), 0)
                if first_section > 0:
                    preface = "\n".join(line for line in lines[:first_section] if not line.startswith("#")).strip()
                    if preface:
                        context_html = render_md(preface)
                        content = "\n".join(lines[first_section:])
            sections = parse_sections(content, kind, start)
            brief_project_ids = {item["project"] for s in (briefing or {}).get("sections", []) for item in s["items"]}
            projects = [p["id"] for p in PROJECTS if p["id"] in brief_project_ids or any(p["id"] in b["projects"] for s in sections for b in s["blocks"])]
            if kind == "daily":
                label = next(p["short"] for p in PROJECTS if p["id"] == projects[0]) if len(projects) == 1 else "综合"
                download_name = f"{label}日报-{start.replace('-', '')}.md"
            else:
                download_name = f"周报-{start.replace('-', '')}-{end.replace('-', '')}.md"
            reports.append({"id": hashlib.sha256(identity.encode()).hexdigest()[:12], "filename": download_name, "path": relative_path, "source_heading": title, "kind": kind, "start": start, "end": end, "projects": projects, "sections": sections, "context_html": context_html, "markdown": markdown, "detail_markdown": detail_markdown, "brief": briefing})
    return sorted(reports, key=lambda r: (r["end"], r["start"], r["kind"], len(r["projects"])), reverse=True)


def build(root: Path, output: Path | None = None) -> Path:
    refresh()
    output = output or root / "工作报告看板.html"
    reports = load_reports(root)
    data = {"projects": PROJECTS, "projectRevision": revision(), "reports": reports, "generated": datetime.now(timezone(timedelta(hours=8))).strftime("%Y.%m.%d %H:%M"), "directory": str(root)}
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    template = (Path(__file__).resolve().parents[1] / "assets" / "dashboard" / "template.html").read_text(encoding="utf-8")
    if template.count("__REPORT_DATA__") != 1:
        raise ValueError("看板模板数据插槽异常")
    stylesheet = (Path(__file__).resolve().parents[1] / "assets" / "dashboard" / "dashboard.css").read_text(encoding="utf-8")
    document = template.replace("__REPORT_DATA__", payload).replace("__DASHBOARD_CSS__", stylesheet)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp")
    temporary.write_text(document, encoding="utf-8")
    temporary.replace(output)
    print(f"已更新看板：{output}（{len(reports)} 份报告）")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.home() / "Documents" / "项目工作报告")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    build(args.root.resolve(), args.output)
