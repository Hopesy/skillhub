"""Validate, merge, persist, render and checkpoint a daily report."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import shutil
from build_dashboard import split_report_entries, build, load_reports
from report_model import archive_hash, parse_daily, render_daily, merge_daily, quality_notes, validate_review, validate_project_entries, validate_brief, BY_CODE
from report_checkpoint import prepare_checkpoint, commit_checkpoint, checkpoint_path, daily_start, parse_time, root_key
from report_memory import remember_edit, retain_user_edits


@contextmanager
def report_lock(root, state_dir):
    lock = checkpoint_path(root, state_dir).with_suffix(".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        stream = lock.open("x", encoding="utf-8")
    except FileExistsError:
        raise ValueError(f"已有报告保存正在执行，请待其结束后重试：{lock}")
    try:
        stream.write(datetime.now().astimezone().isoformat())
        stream.close()
        yield
    finally:
        stream.close()
        lock.unlink(missing_ok=True)


def save_daily_report(root: Path, source: Path, *, source_index: Path | None = None,
                      coverage_complete: bool = False, state_dir: Path | None = None,
                      base_sha: str | None = None, mode: str = "merge", remove_projects=(),
                      user_edit: str | None = None, review_file: Path | None = None) -> Path:
    if mode not in {"merge", "replace"}:
        raise ValueError("保存模式应为 merge 或 replace。")
    if any(code not in BY_CODE for code in remove_projects):
        raise ValueError("移除项目请使用规范项目代码。")
    incoming = split_report_entries(source)
    if len(incoming) != 1:
        raise ValueError("请提供一份对应单个日期的日报草稿。")
    draft = parse_daily(incoming[0][1], partial=mode == "merge")
    day = draft["day"]
    destination = root / "data/daily.md"
    with report_lock(root, state_dir):
        original_sha = archive_hash(destination)
        if destination.exists() and base_sha != original_sha:
            raise ValueError("日报已变化或缺少读取时的 base-sha，请重新读取完整日报后合并本次修改。")
        by_date = {}
        for _, entry in split_report_entries(destination) if destination.exists() else []:
            parsed = parse_daily(entry)
            entry_day = parsed["day"]
            if entry_day in by_date:
                if entry_day != day or mode != "replace":
                    raise ValueError(f"历史日报 {entry_day} 有多份记录，请按来源确认完整内容并用 replace 合并该日。")
                by_date[entry_day] = merge_daily(by_date[entry_day], parsed)
            else:
                by_date[entry_day] = parsed
        before = by_date.get(day)
        current = merge_daily(before, draft) if before and mode == "merge" else draft
        if before and mode == "replace":
            removed = {p for s in before["sections"] for p in before["sections"][s] if p not in current["sections"][s]}
            if removed - set(remove_projects):
                raise ValueError("完整替换遗漏已有项目事项，请合并保留，或按用户明确要求使用 --remove-project。")
        if not user_edit:
            current = retain_user_edits(root, current, state_dir)
        validate_project_entries(current)
        validate_brief(current, previous=before, incoming=draft, required=coverage_complete)
        markdown = render_daily(current)
        current = parse_daily(markdown)
        review = json.loads(review_file.read_text(encoding="utf-8")) if review_file else None
        index = json.loads(source_index.read_text(encoding="utf-8")) if source_index else None
        if coverage_complete and review is None:
            raise ValueError("完整生成并推进检查点前，请提供 --review-file 事实与计划核对记录。")
        if review is not None:
            validate_review(review, current, index)
        checkpoint = prepare_checkpoint(root, day, source_index, coverage_complete, state_dir=state_dir)
        anchor = None
        if checkpoint is None and not checkpoint_path(root, state_dir).exists():
            baseline = min(parse_time(daily_start(root, state_dir=state_dir)["startInclusive"]), parse_time(day))
            anchor = {"schemaVersion": 1, "reportRoot": root_key(root), "reportDate": baseline.date().isoformat(),
                      "coveredThroughExclusive": baseline.isoformat(), "basis": "legacy-anchor"}
        by_date[day] = current
        result = "\n".join(render_daily(by_date[key]).rstrip() + "\n" for key in sorted(by_date, reverse=True))
        if archive_hash(destination) != original_sha:
            raise ValueError("保存前检测到外部修改，请重新读取日报并合并。")
        if destination.exists():
            recovery = checkpoint_path(root, state_dir).parent / "recovery"
            recovery.mkdir(parents=True, exist_ok=True)
            backup = recovery / f"{checkpoint_path(root, state_dir).stem}-{datetime.now():%Y%m%d%H%M%S%f}.md"
            shutil.copyfile(destination, backup)
        if anchor:
            commit_checkpoint(root, anchor, state_dir=state_dir)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(".tmp")
        temporary.write_text(result, encoding="utf-8")
        temporary.replace(destination)
        if user_edit and before:
            remember_edit(root, before, current, user_edit, state_dir)
        build(root)
        rendered = next(r for r in load_reports(root) if r["kind"] == "daily" and r["start"] == day)
        if rendered["markdown"].strip() != markdown.strip():
            raise ValueError("看板与已保存日报的内容校验失败，请重新生成看板。")
        if [section["title"] for section in rendered["sections"]] != ["今日", "明天"]:
            raise ValueError("看板章节与日报结构不一致。")
        for section in rendered["sections"]:
            expected_items = sum(len(items) for items in current["sections"][section["title"]].values())
            if section["items"] != expected_items:
                raise ValueError("看板事项数量与日报不一致。")
        if review is not None:
            review_path = checkpoint_path(root, state_dir).with_name(checkpoint_path(root, state_dir).stem + f"-{day}-review.json")
            temp_review = review_path.with_suffix(".tmp")
            temp_review.write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
            temp_review.replace(review_path)
        if checkpoint:
            commit_checkpoint(root, checkpoint, state_dir=state_dir)
            print(f"已推进检查点：{checkpoint['coveredThroughExclusive']}")
        print(json.dumps({"saved": str(destination), "date": day, "reports": len(by_date),
                          "baseSha": archive_hash(destination), "notes": quality_notes(current)}, ensure_ascii=False))
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.home()/"Documents"/"项目工作报告")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--base-sha", help="Archive fingerprint returned by report_memory.py before editing")
    parser.add_argument("--mode", choices=["merge", "replace"], default="merge")
    parser.add_argument("--remove-project", action="append", default=[], choices=list(BY_CODE))
    parser.add_argument("--user-edit", help="The user's explicit wording correction or omission request")
    parser.add_argument("--review-file", type=Path)
    parser.add_argument("--source-index", type=Path)
    parser.add_argument("--coverage-complete", action="store_true")
    args = parser.parse_args()
    save_daily_report(args.root.resolve(), args.input.resolve(), source_index=args.source_index,
                      coverage_complete=args.coverage_complete, base_sha=args.base_sha, mode=args.mode,
                      remove_projects=args.remove_project, user_edit=args.user_edit, review_file=args.review_file)

    from open_dashboard import open_dashboard
    open_dashboard(args.root.resolve(), parse_daily(args.input.read_text(encoding="utf-8-sig"), partial=True)["day"])
