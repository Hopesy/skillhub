"""Regression checks for report-window selection and public-message extraction."""
from contextlib import redirect_stderr
from datetime import datetime
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from urllib.parse import quote

from _test_fixtures import install_sample_registry
import collect_sessions as collector


class SessionCollectionTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        install_sample_registry(self, self.home)
        self.roots = collector.project_roots(self.home)
        self.start = datetime(2026, 10, 26, tzinfo=collector.LOCAL)
        self.end = datetime(2026, 10, 29, tzinfo=collector.LOCAL)
        self.output = self.home / "report-index.json"

    def write_log(self, relative, rows):
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        if path.name.endswith(".zst"):
            from compression import zstd
            with zstd.open(path, "wt", encoding="utf-8") as stream:
                stream.write(text)
        else:
            path.write_text(text, encoding="utf-8")
        return path

    def codex_meta(self, session="codex-test", project="BetaTag"):
        return {"type": "session_meta", "timestamp": "2026-10-01T00:00:00Z", "payload": {"id": session, "cwd": self.roots[project][0], "source": "cli"}}

    def codex_message(self, stamp, text, role="assistant", **fields):
        return {"type": "response_item", "timestamp": stamp, "payload": {"type": "message", "role": role, "content": [{"type": "output_text", "text": text}], **fields}}

    def scan(self):
        with redirect_stderr(io.StringIO()):
            return collector.scan(self.home, self.start, self.end, self.roots, self.output)

    def test_old_session_and_china_midnight_boundaries(self):
        self.write_log(".codex/sessions/2026/10/01/old.jsonl", [self.codex_meta(),
            self.codex_message("2026-10-25T15:59:59Z", "before"),
            self.codex_message("2026-10-25T16:00:00Z", "start"),
            self.codex_message("2026-10-28T15:59:59Z", "inside"),
            self.codex_message("2026-10-28T16:00:00Z", "after")])
        index = self.scan()
        session = index["sessions"][0]
        page = collector.read_messages(index, session["key"], 0, 10, 0)
        self.assertEqual([m["text"] for m in page["messages"]], ["start", "inside"])
        self.assertEqual(session["first"], "2026-10-26T00:00:00+08:00")

    def test_claude_public_text_ignores_tools_thinking_and_injected_skill(self):
        common = {"cwd": self.roots["AlphaApp"][0], "sessionId": "claude-test", "timestamp": "2026-10-27T01:00:00Z"}
        self.write_log(".claude/projects/encoded/main.jsonl", [
            {**common, "type": "user", "uuid": "u1", "message": {"role": "user", "content": "完成接口核对"}},
            {**common, "type": "user", "uuid": "u2", "isMeta": True, "message": {"role": "user", "content": "injected skill"}},
            {**common, "type": "user", "uuid": "summary", "isCompactSummary": True, "message": {"role": "user", "content": "old facts repeated by compaction"}},
            {**common, "type": "user", "uuid": "notification", "message": {"role": "user", "content": "<task-notification>automatic tool completion</task-notification>"}},
            {**common, "type": "user", "uuid": "u3", "message": {"role": "user", "content": [{"type": "tool_result", "content": "tool output"}]}},
            {**common, "type": "assistant", "uuid": "a1", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "private"}, {"type": "tool_use", "name": "shell"}, {"type": "text", "text": "接口验证通过"}]}}])
        index = self.scan()
        page = collector.read_messages(index, "claude-test", 0, 10, 0)
        self.assertEqual([m["text"] for m in page["messages"]], ["完成接口核对", "接口验证通过"])

    def test_codex_event_response_dedup_and_compressed_archive(self):
        rows = [self.codex_meta(),
            {"type": "event_msg", "timestamp": "2026-10-27T01:00:00Z", "payload": {"type": "task_started", "turn_id": "turn-1"}},
            {"type": "event_msg", "timestamp": "2026-10-27T01:00:01Z", "payload": {"type": "agent_message", "message": "verified"}},
            self.codex_message("2026-10-27T01:00:02Z", "verified", id="a1"),
            self.codex_message("2026-10-27T01:00:03Z", "private", channel="analysis"),
            self.codex_message("2026-10-27T01:00:04Z", "private summary", phase="summary")]
        self.write_log(".codex/sessions/main.jsonl", rows)
        self.write_log(".codex/archived_sessions/main.jsonl.zst", rows)
        index = self.scan()
        self.assertEqual(len(index["sessions"]), 1)
        self.assertEqual(index["sessions"][0]["messageCount"], 1)
        self.assertEqual(sum(s["duplicateMessages"] for s in index["sources"]), 3)
        self.write_log(".codex/archived_sessions/unique.jsonl.zst", [self.codex_meta("archived", "GammaHub"), self.codex_message("2026-10-27T02:00:00Z", "archive result")])
        page = collector.read_messages(self.scan(), "archived", 0, 10, 0)
        self.assertEqual(page["messages"][0]["text"], "archive result")

    def test_project_scope_includes_subdirectory_and_secondary_root(self):
        for i, cwd in enumerate([self.roots["AlphaApp"][0] + "/nested", self.roots["AlphaApp"][1], self.roots["AlphaApp"][0] + "-unrelated"]):
            meta = self.codex_meta(str(i))
            meta["payload"]["cwd"] = cwd
            self.write_log(f".codex/sessions/{i}.jsonl", [meta, self.codex_message("2026-10-27T01:00:00Z", str(i))])
        self.assertEqual({s["sessionId"] for s in self.scan()["sessions"]}, {"0", "1"})

    def test_paging_and_stale_reference_detection(self):
        path = self.write_log(".codex/sessions/page.jsonl", [self.codex_meta(), self.codex_message("2026-10-27T01:00:00Z", "abcdefghij"), self.codex_message("2026-10-27T01:00:01Z", "second")])
        index = self.scan()
        first = collector.read_messages(index, "codex-test", 0, 1, 5)
        self.assertEqual(first["nextOffset"], 1)
        self.assertEqual(first["messages"][0]["text"], "abcde")
        self.assertTrue(first["messages"][0]["truncated"])
        last = collector.read_messages(index, "codex-test", 1, 1, 0)
        self.assertIsNone(last["nextOffset"])
        path.write_text(path.read_text(encoding="utf-8").replace("abcdefghij", "changed"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "重新建立索引"):
            collector.read_messages(index, "codex-test", 0, 1, 0)

    def test_missing_sources_and_unrecognized_metadata_are_visible(self):
        self.write_log(".claude/projects/unknown.jsonl", [{"type": "unsupported"}])
        index = self.scan()
        self.assertEqual(index["sessions"], [])
        self.assertTrue(index["sources"][0]["exists"])
        self.assertEqual(index["sources"][0]["metadataMissingFiles"], 1)
        self.assertFalse(index["sources"][1]["exists"])
        ag = next(s for s in index["sources"] if s["agent"] == "antigravity")
        self.assertFalse(ag["exists"])

    def write_ag_db(self, rows):
        db_path = self.home / ".gemini/antigravity/conversation_summaries.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(db_path)
        try:
            con.execute(
                "CREATE TABLE IF NOT EXISTS conversation_summaries ("
                "conversation_id TEXT PRIMARY KEY, workspace_uris TEXT NOT NULL DEFAULT '', "
                "parent_conversation_id TEXT NOT NULL DEFAULT '', nesting_depth INTEGER NOT NULL DEFAULT 0)"
            )
            con.execute("DELETE FROM conversation_summaries")
            con.executemany(
                "INSERT INTO conversation_summaries (conversation_id, workspace_uris, parent_conversation_id, nesting_depth) VALUES (?, ?, ?, ?)",
                rows,
            )
            con.commit()
        finally:
            con.close()

    def test_antigravity_transcript_extraction_workspace_matching_and_subagent(self):
        uri_root = "file:///" + quote(self.roots["AlphaApp"][0].replace("\\", "/"), safe="/")
        self.write_ag_db([
            ("ag-main", json.dumps([uri_root]), "", 0),
            ("ag-sub", json.dumps([uri_root]), "ag-main", 1),
        ])
        (self.home / ".gemini/antigravity/brain/tempmediaStorage").mkdir(parents=True)
        self.write_log(".gemini/antigravity/brain/ag-main/.system_generated/logs/transcript.jsonl", [
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "created_at": "2026-10-27T01:00:00Z",
             "content": "<USER_REQUEST>\ncompact-only\n</USER_REQUEST>"},
        ])
        self.write_log(".gemini/antigravity/brain/ag-main/.system_generated/logs/transcript_full.jsonl", [
            {"step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "created_at": "2026-10-27T01:00:00Z", "content": "system prompt"},
            {"step_index": 1, "source": "USER_EXPLICIT", "type": "USER_INPUT", "created_at": "2026-10-27T01:00:01Z",
             "content": "<USER_REQUEST>\n核对数据采集接口\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\nlocal time\n</ADDITIONAL_METADATA>\n<USER_SETTINGS_CHANGE>\nmodel\n</USER_SETTINGS_CHANGE>"},
            {"step_index": 2, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-10-27T01:00:02Z",
             "thinking": "private thinking", "tool_calls": [{"name": "run_command"}], "content": "正在检索接口"},
            {"step_index": 3, "source": "MODEL", "type": "GENERIC", "created_at": "2026-10-27T01:00:03Z", "content": "raw tool output"},
            {"step_index": 4, "source": "SYSTEM", "type": "ERROR_MESSAGE", "created_at": "2026-10-27T01:00:04Z", "content": "Error: stream interrupted"},
            {"step_index": 5, "source": "SYSTEM", "type": "CHECKPOINT", "created_at": "2026-10-27T01:00:05Z", "content": "checkpoint"},
            {"step_index": 6, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-10-27T01:00:06Z",
             "thinking": "more private", "content": "接口核对完成，6 项测试通过。"},
        ])
        self.write_log(".gemini/antigravity/brain/ag-sub/.system_generated/logs/transcript.jsonl", [
            {"step_index": 0, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-10-27T02:00:00Z", "content": "子代理完成资料核验"},
        ])
        index = self.scan()
        ag_src = next(s for s in index["sources"] if s["agent"] == "antigravity")
        self.assertEqual(ag_src["inspectedFiles"], 2)
        self.assertEqual(ag_src["metadataMissingFiles"], 0)
        self.assertEqual(ag_src["errors"], [])
        main_session = next(s for s in index["sessions"] if s["sessionId"] == "ag-main")
        sub_session = next(s for s in index["sessions"] if s["sessionId"] == "ag-sub")
        self.assertFalse(main_session["subagent"])
        self.assertTrue(sub_session["subagent"])
        self.assertEqual(main_session["project"], "AlphaApp")
        page = collector.read_messages(index, main_session["key"], 0, 10, 0)
        self.assertEqual([m["text"] for m in page["messages"]], ["核对数据采集接口", "正在检索接口", "接口核对完成，6 项测试通过。"])
        self.assertEqual([m["phase"] for m in page["messages"]], [None, "commentary", "final"])
        self.assertEqual(page["messages"][0]["timestamp"], "2026-10-27T09:00:01+08:00")

    def test_antigravity_empty_workspace_candidates_override_and_cache_refresh(self):
        self.write_ag_db([("ag-free", "", "", 0)])
        self.write_log(".gemini/antigravity/brain/ag-free/.system_generated/logs/transcript_full.jsonl", [
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "created_at": "2026-10-27T03:00:00Z",
             "content": "<USER_REQUEST>\n梳理 DeltaTrace 识别流程\n</USER_REQUEST>"},
        ])
        index = self.scan()
        self.assertEqual(index["sessions"], [])
        self.assertEqual(len(index["unmatchedCandidates"]), 1)
        self.assertEqual(index["unmatchedCandidates"][0]["projects"], ["DeltaTrace"])
        with redirect_stderr(io.StringIO()):
            mapped = collector.scan(self.home, self.start, self.end, self.roots, self.output, session_projects={"antigravity:ag-free": "DeltaTrace"})
        self.assertEqual(mapped["sessions"][0]["project"], "DeltaTrace")
        uri_root = "file:///" + quote(self.roots["DeltaTrace"][0].replace("\\", "/"), safe="/")
        self.write_ag_db([("ag-free", json.dumps([uri_root]), "", 0)])
        refreshed = self.scan()
        self.assertEqual(refreshed["sessions"][0]["project"], "DeltaTrace")
        ag_src = next(s for s in refreshed["sources"] if s["agent"] == "antigravity")
        self.assertEqual(ag_src["cachedFiles"], 0)


if __name__ == "__main__":
    unittest.main()
