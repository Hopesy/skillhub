"""Persist user edits outside the delivery directory and prepare drafting context."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from report_checkpoint import checkpoint_path, daily_start
from report_model import archive_hash, parse_daily
from build_dashboard import split_report_entries
from project_registry import active_projects


def memory_path(root, state_dir=None):
    return checkpoint_path(root, state_dir).with_name(checkpoint_path(root, state_dir).stem + "-feedback.json")


def feedback(root, day=None, state_dir=None):
    path = memory_path(root, state_dir)
    records = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    return [r for r in records if day is None or r["day"] == day]


def retain_user_edits(root, report, state_dir=None):
    for record in feedback(root, report["day"], state_dir):
        view = record.get("view", "detail")
        container = report.get("brief", {}) if view == "brief" else report["sections"]
        if record["section"] not in container:
            continue
        items = container[record["section"]].get(record["project"], [])
        if items == record["before"]:
            container[record["section"]][record["project"]] = record["after"]
        else:
            # Restore exact edited/deleted items while preserving genuinely added items.
            removed = [item for item in record["before"] if item not in record["after"]]
            if any(item in items for item in removed):
                kept = [item for item in items if item not in removed]
                container[record["section"]][record["project"]] = list(dict.fromkeys(record["after"] + kept))
    for section in report["sections"]:
        report["sections"][section] = {p: items for p, items in report["sections"][section].items() if items}
        if report.get("brief") is not None:
            report["brief"][section] = {p: items for p, items in report["brief"][section].items() if items}
    report["emptyPlan"] = not report["sections"]["明天"]
    return report


def remember_edit(root, before, after, reason, state_dir=None):
    records = feedback(root, state_dir=state_dir)
    for view, key in (("detail", "sections"), ("brief", "brief")):
        for section in after.get(key, {}):
            old_items, new_items = before.get(key, {}).get(section, {}), after[key][section]
            for project in set(old_items) | set(new_items):
                old, new = old_items.get(project, []), new_items.get(project, [])
                if old != new:
                    records.append({"day": after["day"], "view": view, "section": section, "project": project,
                                    "before": old, "after": new, "reason": reason,
                                    "confirmedAt": datetime.now().astimezone().isoformat()})
    path = memory_path(root, state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def load_stage_priorities():
    priorities_path = Path(__file__).resolve().parents[1] / "references/stage-priorities.json"
    if not priorities_path.exists():
        return []
    active_codes = {p["code"] for p in active_projects()}
    return [item for item in json.loads(priorities_path.read_text(encoding="utf-8-sig")) if item.get("project") in active_codes]


def context(root, day=None, state_dir=None):
    path = root / "data/daily.md"
    reports = [parse_daily(text) for _, text in split_report_entries(path)] if path.exists() else []
    reports.sort(key=lambda r: r["day"], reverse=True)
    return {"baseSha": archive_hash(path), "nextWindow": daily_start(root, state_dir=state_dir),
            "currentReport": next((r for r in reports if r["day"] == day), None),
            "previousReport": next((r for r in reports if day is None or r["day"] < day), None),
            "userEdits": feedback(root, day, state_dir),
            "activeProjects": active_projects(),
            "stagePriorities": load_stage_priorities()}


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.home()/"Documents"/"项目工作报告")
    parser.add_argument("--date", help="YYYY-MM-DD")
    args=parser.parse_args()
    print(json.dumps(context(args.root, args.date), ensure_ascii=False, indent=2))
