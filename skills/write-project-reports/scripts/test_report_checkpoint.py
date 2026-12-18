"""Regression checks for continuous daily coverage and checkpoint persistence."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from _test_fixtures import install_sample_registry
import collect_sessions as collector
from report_checkpoint import daily_start, scan_window, parse_time, checkpoint_path, commit_checkpoint
from save_daily_report import save_daily_report
from report_model import archive_hash, parse_daily, render_daily


class DailyCheckpointTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        install_sample_registry(self, self.home)
        self.root = self.home / "reports"
        self.state = self.home / "state"
        self.archive = self.root / "data/daily.md"
        self.archive.parent.mkdir(parents=True)
        self.archive.write_text(self.report("2026.10.30"), encoding="utf-8")
        self.draft = self.home / "draft.md"
        self.draft.write_text(self.report("2026.11.02"), encoding="utf-8")
        self.index = self.home / "sessions.json"
        self.now = parse_time("2026-11-02T17:30:00+08:00")

    def report(self, day):
        tomorrow = (datetime.strptime(day, "%Y.%m.%d") + timedelta(days=1)).strftime("%Y.%m.%d")
        return f"# 日报（{day}）\n\n今日：{day}\n\n- **智能标注：**完成当期验证。\n\n明天：{tomorrow}\n\n暂无已确认安排。\n"

    def seed(self, cutoff="2026-10-30T18:00:00+08:00"):
        from report_checkpoint import root_key
        commit_checkpoint(self.root, {"schemaVersion": 1, "reportRoot": root_key(self.root), "reportDate": "2026-10-30", "coveredThroughExclusive": cutoff}, state_dir=self.state)

    def make_index(self, *, errors=False):
        begin, end, window = scan_window(self.root, None, None, now=self.now, state_dir=self.state)
        data = {"startInclusive": begin.isoformat(), "endExclusive": end.isoformat(),
                "snapshotAt": end.isoformat(), "collectedThroughExclusive": end.isoformat(),
                "dailyWindow": window, "sources": [
                    {"agent": "claude-code", "exists": True, "errors": ["read failure"] if errors else [], "invalidLines": 0},
                    {"agent": "codex", "exists": True, "errors": [], "invalidLines": 0},
                    {"agent": "antigravity", "exists": True, "errors": [], "invalidLines": 0}]}
        self.index.write_text(json.dumps(data), encoding="utf-8")
        return data

    def save(self, *, complete=False, index=None):
        review_path = None
        if complete:
            report = parse_daily(self.draft.read_text(encoding="utf-8"))
            report['brief'] = {'今日': {'BetaTag': ['完成当期验证。']}, '明天': {}}
            self.draft.write_text(render_daily(report), encoding='utf-8')
            data = json.loads(index.read_text(encoding="utf-8"))
            review = {"reportDate": report["day"], "facts": [{"id": "beta-test", "project": "BetaTag", "status": "verified", "text": report["sections"]["今日"]["BetaTag"][0], "occurredAt": "2026-11-02T10:00:00+08:00", "recordedAt": "2026-11-02T10:00:00+08:00", "confirmedAt": "2026-11-02T10:00:00+08:00", "evidence": [{"reference": "test verification"}]}], "plans": [], "previousPlanReview": [{"status": "no_plan"}]}
            review['briefReview'] = [{'section': '今日', 'project': 'BetaTag', 'text': '完成当期验证。', 'reference': 'beta-test'}]
            if "startInclusive" in data:
                review["sourceWindow"] = {"startInclusive": data["startInclusive"], "endExclusive": data["collectedThroughExclusive"]}
            review_path = self.home / "review.json"
            review_path.write_text(json.dumps(review), encoding="utf-8")
        with redirect_stdout(StringIO()):
            return save_daily_report(self.root, self.draft, source_index=index, coverage_complete=complete, state_dir=self.state, base_sha=archive_hash(self.archive), review_file=review_path)

    def start(self):
        return daily_start(self.root, self.now, state_dir=self.state)["startInclusive"]

    def test_first_report_and_legacy_day_fallback(self):
        self.assertEqual(self.start(), "2026-10-30T00:00:00+08:00")
        other = self.home / "empty"
        result = daily_start(other, self.now, state_dir=self.state)
        self.assertEqual(result["startInclusive"], "2026-11-02T00:00:00+08:00")
        self.assertEqual(result["basis"], "first-report")

    def test_gap_across_weekend_and_checkpoint_boundary_are_collected(self):
        self.seed()
        begin, end, window = scan_window(self.root, None, None, now=self.now, state_dir=self.state)
        self.assertEqual(begin.isoformat(), "2026-10-30T18:00:00+08:00")
        roots = collector.project_roots(self.home)
        codex = self.home / ".codex/sessions/main.jsonl"
        codex.parent.mkdir(parents=True)
        (self.home / ".claude/projects").mkdir(parents=True)
        (self.home / ".gemini/antigravity/brain").mkdir(parents=True)
        rows = [{"type": "session_meta", "payload": {"id": "test", "cwd": roots["BetaTag"][0]}}]
        for stamp, value in [("2026-10-30T17:59:59+08:00", "earlier"), ("2026-10-30T18:00:00+08:00", "boundary"), ("2026-10-31T20:00:00+08:00", "weekend"), ("2026-11-02T17:29:59+08:00", "latest"), ("2026-11-02T17:30:00+08:00", "next-window")]:
            rows.append({"timestamp": stamp, "type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": value}]}})
        codex.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        with redirect_stderr(StringIO()):
            result = collector.scan(self.home, begin, end, roots, self.index, window)
        page = collector.read_messages(result, result["sessions"][0]["key"], 0, 20, 0)
        self.assertEqual([row["text"] for row in page["messages"]], ["boundary", "weekend", "latest"])
        collector.write_index(result, self.index)
        self.assertEqual(self.start(), begin.isoformat())
        self.save(complete=True, index=self.index)
        self.assertEqual(self.start(), "2026-11-02T17:30:00+08:00")

    def test_only_successful_complete_save_advances_to_actual_cutoff(self):
        self.seed()
        data = self.make_index()
        data["collectedThroughExclusive"] = "2026-11-02T17:20:00+08:00"
        self.index.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.start(), "2026-10-30T18:00:00+08:00")
        self.save(complete=True, index=self.index)
        self.assertEqual(self.start(), "2026-11-02T17:20:00+08:00")
        saved = json.loads(checkpoint_path(self.root, self.state).read_text(encoding="utf-8"))
        self.assertGreaterEqual(parse_time(saved["generatedAt"]), parse_time(saved["coveredThroughExclusive"]))
        self.assertEqual(saved["reportDate"], "2026-11-02")

    def test_formatting_and_partial_saves_preserve_checkpoint(self):
        self.seed()
        before = checkpoint_path(self.root, self.state).read_bytes()
        self.make_index()
        self.save(index=self.index)
        self.assertEqual(checkpoint_path(self.root, self.state).read_bytes(), before)
        self.draft.write_text(self.report("2026.11.02").replace("完成当期验证", "调整措辞"), encoding="utf-8")
        self.save()
        self.assertEqual(checkpoint_path(self.root, self.state).read_bytes(), before)

    def test_partial_save_pins_legacy_start_instead_of_skipping_gap(self):
        self.save()
        self.assertIn("2026.11.02", self.archive.read_text(encoding="utf-8"))
        self.assertEqual(self.start(), "2026-10-30T00:00:00+08:00")

    def test_explicit_dates_and_timestamps_override_and_preserve_checkpoint(self):
        self.seed()
        before = checkpoint_path(self.root, self.state).read_bytes()
        begin, end, window = scan_window(self.root, "2026-10-28", "2026-10-29", now=self.now, state_dir=self.state)
        self.assertEqual(begin.isoformat(), "2026-10-28T00:00:00+08:00")
        self.assertEqual(end.isoformat(), "2026-10-30T00:00:00+08:00")
        self.assertEqual(window["mode"], "explicit")
        begin, end, _ = scan_window(None, "2026-10-28T09:00:00+08:00", "2026-10-28T12:00:00+08:00", now=self.now)
        self.assertEqual((end - begin).total_seconds(), 10800)
        self.index.write_text(json.dumps({"dailyWindow": window, "startInclusive": begin.isoformat(), "collectedThroughExclusive": end.isoformat()}), encoding="utf-8")
        self.save(complete=True, index=self.index)
        self.assertEqual(checkpoint_path(self.root, self.state).read_bytes(), before)

    def test_read_errors_or_missing_source_preserve_report_and_checkpoint(self):
        self.seed()
        before = self.archive.read_bytes()
        self.make_index(errors=True)
        with self.assertRaisesRegex(ValueError, "读取异常"):
            self.save(complete=True, index=self.index)
        data = self.make_index()
        data["sources"][0]["exists"] = False
        self.index.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "三类来源"):
            self.save(complete=True, index=self.index)
        self.assertEqual(self.archive.read_bytes(), before)
        self.assertEqual(self.start(), "2026-10-30T18:00:00+08:00")

    def test_gap_or_wrong_report_date_is_rejected_before_save(self):
        self.seed()
        before = self.archive.read_bytes()
        data = self.make_index()
        data["startInclusive"] = "2026-11-02T00:00:00+08:00"
        data["dailyWindow"]["startInclusive"] = data["startInclusive"]
        self.index.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "空档"):
            self.save(complete=True, index=self.index)
        self.make_index()
        self.draft.write_text(self.report("2026.11.01"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "日报日期"):
            self.save(complete=True, index=self.index)
        self.assertEqual(self.archive.read_bytes(), before)

    def test_failed_report_write_keeps_previous_checkpoint(self):
        self.seed()
        self.make_index()
        before = checkpoint_path(self.root, self.state).read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                self.save(complete=True, index=self.index)
        self.assertEqual(checkpoint_path(self.root, self.state).read_bytes(), before)

    def test_same_day_rerun_continues_and_checkpoint_never_moves_back(self):
        self.seed()
        first = self.make_index()
        first["collectedThroughExclusive"] = "2026-11-02T12:00:00+08:00"
        self.index.write_text(json.dumps(first), encoding="utf-8")
        self.save(complete=True, index=self.index)
        self.assertEqual(self.make_index()["startInclusive"], "2026-11-02T12:00:00+08:00")
        self.save(complete=True, index=self.index)
        self.assertEqual(self.start(), "2026-11-02T17:30:00+08:00")
        self.index.write_text(json.dumps(first), encoding="utf-8")
        self.save(complete=True, index=self.index)
        self.assertEqual(self.start(), "2026-11-02T17:30:00+08:00")


if __name__ == "__main__":
    unittest.main()
