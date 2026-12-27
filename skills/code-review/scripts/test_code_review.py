"""Unit tests for the `code-review` deterministic engine."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import code_review
from anchoring import anchor_and_filter_findings, resolve_snippet_lines
from codex_runner import (
    AgentTimeoutError,
    SelectionResult,
    _build_codex_exec_cmd,
    _codex_cli_env,
    _collect_completion_evidence,
    _execute_headless_process,
    _inspect_stream_progress,
    _parse_agy_envelope,
    _parse_claude_envelope,
    _preserve_timeout_diagnostics,
    _terminate_process_tree,
    build_code_prompt,
    normalize_agent_name,
    resolve_codex_exec_sandbox,
    run_agent_freeform_task,
    run_codex_structured_review,
    validate_codex_response_consistency,
)
from schemas import build_review_schema
from selection import (
    CREATE_NO_WINDOW,
    DiffFile,
    _populate_patch_stats,
    classify_exclusion,
    collect_diff_selection,
    empty_tree_hash,
    is_secret_path,
)
from session_store import SessionStore, default_temp_root, resolve_artifact_root


@contextlib.contextmanager
def project_temp_dir():
    """Keep all unit-test temporary files inside an isolated per-case dir under `.<project>-temp` (F28, F40)."""
    cwd = Path.cwd().resolve()
    root = default_temp_root(cwd).parent / "unit-tests"
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="case-", dir=str(root)) as tmp:
        yield Path(tmp)


class CliPythonTests(unittest.TestCase):
    def test_supported_python_does_not_switch(self) -> None:
        with mock.patch.object(os, "execv") as execute:
            code_review._ensure_cli_python()
            execute.assert_not_called()

    @mock.patch.object(sys, "platform", "darwin")
    @mock.patch.object(sys, "version_info", (3, 9, 6))
    def test_old_macos_python_preserves_cli_arguments(self) -> None:
        args = ["preview", "--repo", "path with spaces/项目"]
        with (
            mock.patch.object(sys, "argv", ["code_review.py", *args]),
            mock.patch.object(Path, "is_file", return_value=True),
            mock.patch.object(os, "access", return_value=True),
            mock.patch.object(Path, "samefile", return_value=False),
            mock.patch.object(os, "execv", side_effect=SystemExit(0)) as execute,
            self.assertRaises(SystemExit) as exit_info,
        ):
            code_review._ensure_cli_python()
        self.assertEqual(exit_info.exception.code, 0)
        runtime, argv = execute.call_args.args
        self.assertEqual(Path(runtime).parts[-3:], ("python", "bin", "python3"))
        self.assertEqual(argv, [runtime, "-I", "-B", "-X", "utf8", str(SCRIPT_DIR / "code_review.py"), *args])

    @mock.patch.object(sys, "platform", "darwin")
    @mock.patch.object(sys, "version_info", (3, 9, 6))
    def test_missing_or_same_runtime_fails_without_recursion(self) -> None:
        for exists in (False, True):
            with (
                self.subTest(exists=exists),
                mock.patch.object(Path, "is_file", return_value=exists),
                mock.patch.object(os, "access", return_value=True),
                mock.patch.object(Path, "samefile", return_value=True),
                mock.patch.object(os, "execv") as execute,
                self.assertRaisesRegex(SystemExit, r"Python 3\.11\+"),
            ):
                code_review._ensure_cli_python()
            execute.assert_not_called()


class SelectionAndGateTests(unittest.TestCase):
    def test_secret_path_gate_blocks_env_test_and_credentials(self) -> None:
        self.assertTrue(is_secret_path(".env"))
        self.assertTrue(is_secret_path(".env.test"))
        self.assertTrue(is_secret_path("config/.env.production"))
        self.assertTrue(is_secret_path("keys/id_ed25519"))
        self.assertTrue(is_secret_path(".ssh/config"))
        self.assertTrue(is_secret_path("certs/server.pem"))
        self.assertFalse(is_secret_path(".env.example"))
        self.assertFalse(is_secret_path(".env.sample"))
        self.assertFalse(is_secret_path(".env.template"))
        self.assertFalse(is_secret_path("keys/id_ed25519.pub"))

    def test_include_still_enforces_hard_exclusions_and_exclude_tests_and_keeps_deletions(self) -> None:
        secret_df = DiffFile(path=".env.local", status="ADDED", additions=2)
        self.assertEqual(classify_exclusion(secret_df, include_globs=[".env*"]), "secret_exclude")

        test_df = DiffFile(path="tests/test_cli.py", status="ADDED")
        self.assertEqual(
            classify_exclusion(test_df, include_globs=["tests/*.py"], exclude_tests=True),
            "test_excluded",
        )
        lock_df = DiffFile(path="package-lock.json", status="MODIFIED")
        self.assertEqual(classify_exclusion(lock_df, include_globs=["*.json"]), "lockfile")

        deleted_src = DiffFile(path="src/legacy_api.py", status="DELETED", deletions=25)
        self.assertEqual(classify_exclusion(deleted_src), "")

    def test_artifact_root_cannot_equal_repo_root(self) -> None:
        with project_temp_dir() as case_dir:
            repo = case_dir / "repo"
            repo.mkdir()
            with self.assertRaises(ValueError):
                resolve_artifact_root(repo, str(repo))

    def test_increment_decrement_patch_stats_and_literal_pathspecs_and_staged_delete_recreate(self) -> None:
        df = DiffFile(path="calc.c")
        _populate_patch_stats(
            df,
            "diff --git a/calc.c b/calc.c\n--- a/calc.c\n+++ b/calc.c\n@@ -1,1 +1,1 @@\n---n;\n+++n;\n",
        )
        self.assertEqual((df.additions, df.deletions), (1, 1))

        with project_temp_dir() as case_dir:
            repo = case_dir / "repo"
            repo.mkdir()
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["git", "config", "diff.noprefix", "true"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["git", "config", "user.name", "Dev"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)

            # Empty tree hash computes OID without writing objects (F38)
            oid = empty_tree_hash(repo)
            self.assertTrue(len(oid) >= 40)

            # Path with glob brackets `[v1].py` + staged delete then recreated file `reborn.py` (F03 + F35)
            (repo / "[v1].py").write_text("a = 1\n", encoding="utf-8")
            (repo / "other1.py").write_text("a = 999\n", encoding="utf-8")
            (repo / "reborn.py").write_text("old_line = 1\n", encoding="utf-8")
            subprocess.run(["git", "--literal-pathspecs", "add", "[v1].py", "other1.py", "reborn.py"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)

            (repo / "[v1].py").write_text("a = 2\n", encoding="utf-8")
            subprocess.run(["git", "rm", "--cached", "reborn.py"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            (repo / "reborn.py").write_text("new_line = 2\n", encoding="utf-8")

            sel = collect_diff_selection(repo)
            by_p = {f.path: f for f in sel.selected_files}
            self.assertIn("[v1].py", by_p)
            self.assertNotIn("999", by_p["[v1].py"].patch)
            self.assertIn("reborn.py", by_p)
            self.assertEqual(by_p["reborn.py"].status, "MODIFIED")
            self.assertIn("+new_line = 2", by_p["reborn.py"].patch)

    def test_cross_scope_rename_from_secret_is_blocked_even_with_paths_filter(self) -> None:
        with project_temp_dir() as case_dir:
            repo = case_dir / "repo"
            repo.mkdir()
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["git", "config", "user.name", "Dev"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)

            (repo / ".env.prod").write_text("DB_PASS=topsecret\n", encoding="utf-8")
            subprocess.run(["git", "add", ".env.prod"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["git", "commit", "-m", "c1"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)

            (repo / "src").mkdir()
            subprocess.run(["git", "mv", ".env.prod", "src/settings.txt"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)

            sel = collect_diff_selection(repo, target_paths=["src"])
            self.assertEqual(len(sel.selected_files), 0)
            self.assertEqual(sel.excluded_files[0].exclude_reason, "secret_exclude")


class AnchoringTests(unittest.TestCase):
    def test_exact_line_equality_prevents_substring_false_exact_and_preserves_blank_lines(self) -> None:
        lines = [
            "reopen()",
            "open()",
            "",
            "close()",
        ]
        # `open()` must NOT match `reopen()` at line 1 as exact (F15)!
        s, e, status = resolve_snippet_lines(lines, "open()", claimed_start=1, claimed_end=1, changed_ranges=[(1, 4)])
        self.assertEqual((s, e, status), (2, 2, "relocated"))

        # Multi-line snippet with internal blank line matches lines 2..4 contiguously (F15)!
        s2, e2, st2 = resolve_snippet_lines(
            lines,
            "open()\n\nclose()",
            claimed_start=2,
            claimed_end=4,
            changed_ranges=[(1, 4)],
        )
        self.assertEqual((s2, e2, st2), (2, 4, "exact"))

    def test_plan_in_temp_dir_is_never_dropped_and_outside_repo_missing_req_is_rejected(self) -> None:
        with project_temp_dir() as case_dir:
            repo = case_dir / "myproj"
            repo.mkdir()
            plan_in_temp = repo / ".myproj-temp" / "code-review" / "draft-plan.md"
            plan_in_temp.parent.mkdir(parents=True)
            plan_text = "# Plan\n1. Step A\n2. Step B\n"
            plan_in_temp.write_text(plan_text, encoding="utf-8")

            acc_plan, drop_plan = anchor_and_filter_findings(
                raw_findings=[
                    {
                        "id": "F1",
                        "severity": "P1",
                        "category": "architecture_flaw",
                        "file": str(plan_in_temp),
                        "start_line": 3,
                        "end_line": 3,
                        "snippet": "2. Step B",
                        "title": "Plan flaw",
                        "problem": "Flaw details",
                        "fix_direction": "Fix step B",
                    }
                ],
                mode="plan",
                repo_dir=repo,
                plan_text=plan_text,
                plan_label=str(plan_in_temp),
            )
            self.assertEqual(len(drop_plan), 0)
            self.assertEqual(len(acc_plan), 1)
            self.assertEqual(acc_plan[0]["anchor_status"], "exact")

            # Outside-repo path (`../outside.py`) must be rejected even for `missing_requirement` (F32)
            acc_code, drop_code = anchor_and_filter_findings(
                raw_findings=[
                    {
                        "id": "F1",
                        "severity": "P1",
                        "category": "missing_requirement",
                        "file": "../outside.py",
                        "start_line": 0,
                        "end_line": 0,
                        "snippet": "",
                        "title": "Escape",
                        "problem": "Bad path",
                        "fix_direction": "Reject",
                    }
                ],
                mode="code",
                repo_dir=repo,
                selected_files=[],
            )
            self.assertEqual(len(acc_code), 0)
            self.assertEqual(drop_code[0]["drop_reason"], "outside_repository")

    def test_renamed_prior_finding_keeps_id_while_unverified_id_collision_splits_cleanly(self) -> None:
        with project_temp_dir() as case_dir:
            repo = case_dir / "repo"
            repo.mkdir()
            (repo / "new_name.py").write_text("x = 1\n", encoding="utf-8")
            prior = [
                {
                    "id": "F1",
                    "severity": "P1",
                    "category": "bug",
                    "file": "old_name.py",
                    "start_line": 1,
                    "end_line": 1,
                    "snippet": "x = 1",
                    "title": "Original bug",
                    "problem": "Original problem",
                    "fix_direction": "Fix it",
                }
            ]
            # Case A: F1 explicitly audited as persisting on renamed file -> keeps ID F1 (F33)
            acc_a, _ = anchor_and_filter_findings(
                raw_findings=[
                    {
                        "id": "F1",
                        "severity": "P1",
                        "category": "bug",
                        "file": "new_name.py",
                        "start_line": 1,
                        "end_line": 1,
                        "snippet": "x = 1",
                        "title": "Original bug",
                        "problem": "Still broken",
                        "fix_direction": "Fix it",
                    }
                ],
                mode="code",
                repo_dir=repo,
                selected_files=[
                    DiffFile(path="new_name.py", old_path="old_name.py", status="RENAMED", patch="@@ -1 +1 @@\n x = 1\n")
                ],
                prior_findings=prior,
                prior_findings_audit=[{"id": "F1", "status": "persisting", "note": "Still broken"}],
            )
            self.assertEqual(acc_a[0]["id"], "F1")

            # Case B: audit omitted F1, and model reused F1 for a brand-new issue -> gets F2 so F1 is preserved (F01)!
            acc_b, _ = anchor_and_filter_findings(
                raw_findings=[
                    {
                        "id": "F1",
                        "severity": "P2",
                        "category": "bug",
                        "file": "new_name.py",
                        "start_line": 1,
                        "end_line": 1,
                        "snippet": "x = 1",
                        "title": "Brand new bug",
                        "problem": "Different bug",
                        "fix_direction": "Fix new",
                    }
                ],
                mode="code",
                repo_dir=repo,
                selected_files=[
                    DiffFile(path="new_name.py", old_path="old_name.py", status="RENAMED", patch="@@ -1 +1 @@\n x = 1\n")
                ],
                prior_findings=prior,
                prior_findings_audit=[],
            )
            self.assertEqual(acc_b[0]["id"], "F2")


class SessionAndRunnerTests(unittest.TestCase):
    def test_standalone_codex_drops_only_desktop_core_identity_on_windows(self) -> None:
        marker = "CODEX_WINDOWS_REGISTERED_CORE"
        with mock.patch.dict(os.environ, {marker: "1"}), mock.patch.object(sys, "platform", "win32"):
            child = _codex_cli_env()
            self.assertEqual(os.environ[marker], "1")
            self.assertEqual(child, {k: v for k, v in os.environ.items() if k != marker})
            del os.environ[marker]
            self.assertIsNone(_codex_cli_env())

    def test_strict_schema_overview_cap_and_contradictory_verdict_guard(self) -> None:
        for mode in ("plan", "code"):
            schema = build_review_schema(mode)
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(set(schema["required"]), set(schema["properties"].keys()))

        # 5,000 excluded files + 1 selected file must keep prompt tiny via grouped counts (F34)
        excluded_many = [
            DiffFile(path=f"node_modules/pkg_{i}/index.js", exclude_reason="noise_directory")
            for i in range(5000)
        ]
        sel = SelectionResult(
            repo_dir=".",
            mode="workspace",
            files=[DiffFile(path="app.py", status="MODIFIED", patch="@@ -1 +1 @@\n+x=1\n"), *excluded_many],
        )
        prompt = build_code_prompt(sel, goal="check", plan_text="", round_no=1, prior_findings=[])
        self.assertLess(len(prompt), 20_000)
        self.assertIn("noise_directory: 5000", prompt)

        # Contradictory verdict='needs_fix' with 0 findings and 0 unresolved audits is rejected (F39)
        with self.assertRaises(RuntimeError):
            validate_codex_response_consistency(
                {"verdict": "needs_fix", "findings": [], "prior_findings_audit": []}
            )

        # Agent normalization & Claude / AGY JSON envelope parsing
        self.assertEqual(normalize_agent_name(""), "codex")
        self.assertEqual(normalize_agent_name("claude-code"), "claude")
        self.assertEqual(normalize_agent_name("agy"), "agy")
        self.assertEqual(normalize_agent_name("antigravity"), "agy")
        parsed_claude = _parse_claude_envelope(
            json.dumps(
                {
                    "is_error": False,
                    "structured_output": {
                        "verdict": "pass",
                        "summary": "OK",
                        "prior_findings_audit": [],
                        "findings": [],
                        "suppressed_over_defensive_notes": [],
                    },
                    "modelUsage": {"claude-opus-4-6": {"inputTokens": 10}},
                }
            )
        )
        self.assertEqual(parsed_claude["verdict"], "pass")
        self.assertEqual(parsed_claude["_runtime_model"], "claude-opus-4-6")

        parsed_agy = _parse_agy_envelope(
            json.dumps(
                {
                    "conversation_id": "conv-123",
                    "status": "SUCCESS",
                    "response": "Done.\n{\"verdict\":\"pass\"}\n",
                    "structured_output": {
                        "verdict": "pass",
                        "summary": "AGY OK",
                        "prior_findings_audit": [],
                        "findings": [],
                        "suppressed_over_defensive_notes": [],
                    },
                }
            ),
            structured_schema=True,
        )
        self.assertEqual(parsed_agy["verdict"], "pass")
        self.assertEqual(parsed_agy["_agent_session_id"], "conv-123")

        freeform_agy = _parse_agy_envelope(
            json.dumps({"conversation_id": "conv-456", "status": "OK", "response": "# Draft Plan\n1. Do X"}),
            structured_schema=False,
        )
        self.assertEqual(freeform_agy["agent_session_id"], "conv-456")
        self.assertIn("Draft Plan", freeform_agy["response"])

    def test_goal_only_empty_diff_runs_codex_and_commit_resume_tracks_cumulative_fixes(self) -> None:
        with project_temp_dir() as case_dir:
            repo = case_dir / "repo"
            repo.mkdir()
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["git", "config", "user.name", "Dev"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)

            (repo / "core.py").write_text("def f():\n    return 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "core.py"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["git", "commit", "-m", "base"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)

            (repo / "core.py").write_text("def f():\n    return 1 / 0\n", encoding="utf-8")
            subprocess.run(["git", "add", "core.py"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["git", "commit", "-m", "buggy"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
            buggy_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW).stdout.strip()

            responses = [
                (
                    {
                        "verdict": "needs_fix",
                        "summary": "除零错误",
                        "prior_findings_audit": [],
                        "findings": [
                            {
                                "id": "F1",
                                "severity": "P1",
                                "category": "bug",
                                "file": "core.py",
                                "start_line": 2,
                                "end_line": 2,
                                "snippet": "return 1 / 0",
                                "title": "除零崩溃",
                                "problem": "调用即崩溃",
                                "fix_direction": "返回有效值",
                            }
                        ],
                        "suppressed_over_defensive_notes": [],
                    },
                    1.0,
                ),
                (
                    {
                        "verdict": "pass",
                        "summary": "累计提交已修复",
                        "prior_findings_audit": [{"id": "F1", "status": "fixed", "note": "已修复"}],
                        "findings": [],
                        "suppressed_over_defensive_notes": [],
                    },
                    1.0,
                ),
            ]

            with mock.patch("code_review.run_codex_structured_review", side_effect=responses) as mocked_run:
                # Verify default max_rounds=1 returns BATCH_FIX_AND_DELIVER and passes empty model/effort overrides!
                buf_single = StringIO()
                with mock.patch("sys.stdout", buf_single):
                    rc_single = code_review.main(["code", "--repo", str(repo), "-c", buggy_sha, "-b", "单轮默认验证"])
                self.assertEqual(rc_single, 0)
                single_out = json.loads(buf_single.getvalue())
                self.assertEqual(single_out["max_rounds"], 1)
                self.assertEqual(single_out["gate_action"], "BATCH_FIX_AND_DELIVER")
                self.assertEqual(mocked_run.call_args_list[0].kwargs["model"], "")
                self.assertEqual(mocked_run.call_args_list[0].kwargs["effort"], "")

            with mock.patch("code_review.run_codex_structured_review", side_effect=responses) as mocked_run:
                buf1 = StringIO()
                with mock.patch("sys.stdout", buf1):
                    rc1 = code_review.main(["code", "--repo", str(repo), "-c", buggy_sha, "-b", "安全计算", "--max-rounds", "3"])
                self.assertEqual(rc1, 0)
                sid = json.loads(buf1.getvalue())["session_id"]

                # Commit a fix AND add a helper file in a repair commit, then pass `-c <repair_sha>` (F3/F09)
                (repo / "core.py").write_text("def f():\n    return 2\n", encoding="utf-8")
                subprocess.run(["git", "add", "core.py"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
                subprocess.run(["git", "commit", "-m", "repair"], cwd=repo, check=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
                repair_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW).stdout.strip()

                buf2 = StringIO()
                with mock.patch("sys.stdout", buf2):
                    rc2 = code_review.main(["code", "--repo", str(repo), "--session", sid, "-c", repair_sha])
                self.assertEqual(rc2, 0)
                prompt2 = mocked_run.call_args_list[1].kwargs["prompt"]
                # Cumulative diff from base -> repair_sha shows `return 1` -> `return 2`, NOT `1 / 0` -> `2`!
                self.assertIn("-    return 1\n+    return 2", prompt2)
                self.assertEqual(json.loads(buf2.getvalue())["gate_action"], "DELIVER_PASS")


class TimeoutWatchdogAndSandboxTests(unittest.TestCase):
    def _run_py_child(self, case_dir: Path, code: str, **kwargs):
        prompt_path = case_dir / "prompt.txt"
        stdout_path = case_dir / "stdout.log"
        stderr_path = case_dir / "stderr.log"
        prompt_path.write_text("hi\n", encoding="utf-8")
        kwargs.setdefault("task_kind", "test")
        return _execute_headless_process(
            [sys.executable, "-u", "-c", code],
            cwd=case_dir,
            prompt_path=prompt_path,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            agent_label="codex (test)",
            diag_parent=case_dir,
            poll_interval_sec=0.05,
            **kwargs,
        )

    def test_active_output_extends_past_idle_timeout_and_cleans_live_status(self) -> None:
        with project_temp_dir() as case_dir:
            status_path = case_dir / "live-status.json"
            out_path = case_dir / "out.txt"
            script = (
                "import json, sys, time\n"
                "print(json.dumps({'type':'thread.started','thread_id':'tid-live-1'}), flush=True)\n"
                "for i in range(6):\n"
                "    time.sleep(0.15)\n"
                "    print(json.dumps({'type':'item.completed','item':{'type':'reasoning','text':f'step {i}'}}), flush=True)\n"
                f"open({str(out_path)!r}, 'w', encoding='utf-8').write('DONE')\n"
            )
            rc, elapsed = self._run_py_child(
                case_dir,
                script,
                timeout_sec=5.0,
                idle_timeout_sec=0.45,
                out_path=out_path,
                status_path=status_path,
            )
            self.assertEqual(rc, 0)
            self.assertGreaterEqual(elapsed, 0.8)
            self.assertEqual(out_path.read_text(encoding="utf-8"), "DONE")
            self.assertFalse(status_path.exists())

    def test_silent_stall_triggers_idle_timeout_and_preserves_diagnostics_and_session_id(self) -> None:
        with project_temp_dir() as case_dir:
            script = (
                "import json, time\n"
                "print(json.dumps({'type':'thread.started','thread_id':'tid-stall-99'}), flush=True)\n"
                "time.sleep(10)\n"
            )
            with self.assertRaises(AgentTimeoutError) as ctx:
                self._run_py_child(
                    case_dir,
                    script,
                    timeout_sec=8.0,
                    idle_timeout_sec=0.35,
                    grace_sec=0.2,
                )
            err = ctx.exception
            self.assertEqual(err.timeout_kind, "idle_timeout")
            self.assertEqual(err.agent_session_id, "tid-stall-99")
            self.assertLess(err.elapsed_sec, 3.0)
            diag_dir = Path(err.diag_dir)
            self.assertTrue(diag_dir.is_dir())
            diag = json.loads((diag_dir / "timeout-diag.json").read_text(encoding="utf-8"))
            self.assertEqual(diag["timeout_kind"], "idle_timeout")
            self.assertEqual(diag["agent_session_id"], "tid-stall-99")
            self.assertTrue((diag_dir / "stdout.log").is_file())

    def test_endless_output_hits_hard_wall_timeout(self) -> None:
        with project_temp_dir() as case_dir:
            script = (
                "import time\n"
                "for i in range(100):\n"
                "    print(f'tick {i}', flush=True)\n"
                "    time.sleep(0.1)\n"
            )
            with self.assertRaises(AgentTimeoutError) as ctx:
                self._run_py_child(
                    case_dir,
                    script,
                    timeout_sec=0.55,
                    idle_timeout_sec=5.0,
                    grace_sec=0.2,
                )
            self.assertEqual(ctx.exception.timeout_kind, "wall_timeout")
            self.assertTrue(Path(ctx.exception.diag_dir).is_dir())

    def test_completion_grace_adopts_finished_turn_at_deadline(self) -> None:
        with project_temp_dir() as case_dir:
            out_path = case_dir / "output.json"
            script = (
                "import json, time\n"
                "print(json.dumps({'type':'thread.started','thread_id':'tid-grace'}), flush=True)\n"
                f"open({str(out_path)!r}, 'w', encoding='utf-8').write('{{\"verdict\":\"pass\"}}')\n"
                "print(json.dumps({'type':'turn.completed'}), flush=True)\n"
                "time.sleep(10)\n"
            )
            rc, _ = self._run_py_child(
                case_dir,
                script,
                timeout_sec=0.45,
                idle_timeout_sec=0.35,
                out_path=out_path,
                grace_sec=0.2,
            )
            self.assertEqual(rc, 0)
            self.assertIn("pass", out_path.read_text(encoding="utf-8"))

    def test_codex_sandbox_resolution_and_resume_flag_order_and_claude_stream_json(self) -> None:
        with project_temp_dir() as case_dir:
            fake_home = case_dir / "codex_home"
            fake_home.mkdir()
            (fake_home / "config.toml").write_text('sandbox_mode = "danger-full-access"\n', encoding="utf-8")
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(fake_home)}):
                self.assertEqual(resolve_codex_exec_sandbox(is_write=False, sandbox_override="auto"), "read-only")
                self.assertEqual(resolve_codex_exec_sandbox(is_write=False, sandbox_override="danger-full-access"), "read-only")
                self.assertEqual(resolve_codex_exec_sandbox(is_write=True, sandbox_override="auto"), "danger-full-access")
                self.assertEqual(resolve_codex_exec_sandbox(is_write=True, sandbox_override="workspace-write"), "workspace-write")

            with mock.patch("codex_runner.resolve_codex_command", return_value=["codex.exe"]):
                cmd = _build_codex_exec_cmd(
                    cwd=case_dir,
                    sandbox_mode="danger-full-access",
                    out_path=case_dir / "out.txt",
                    keep_mcp=True,
                    ephemeral=False,
                    resume_id="sess-abc",
                )
            resume_idx = cmd.index("resume")
            self.assertLess(cmd.index("-C"), resume_idx)
            self.assertLess(cmd.index("-s"), resume_idx)
            self.assertGreater(cmd.index("--json"), resume_idx)
            self.assertGreater(cmd.index("sess-abc"), resume_idx)
            self.assertNotIn("--ephemeral", cmd)

            # Claude NDJSON stream-json envelope parsing
            ndjson = "\n".join(
                [
                    json.dumps({"type": "system", "subtype": "init", "session_id": "cl-1"}),
                    json.dumps({"type": "assistant", "message": {"content": "working"}}),
                    json.dumps(
                        {
                            "type": "result",
                            "is_error": False,
                            "session_id": "cl-1",
                            "result": "all good",
                            "structured_output": {
                                "verdict": "pass",
                                "summary": "OK",
                                "prior_findings_audit": [],
                                "findings": [],
                                "suppressed_over_defensive_notes": [],
                            },
                            "modelUsage": {"claude-opus-4-6": {"inputTokens": 5}},
                        }
                    ),
                ]
            )
            parsed_struct = _parse_claude_envelope(ndjson, structured_schema=True)
            self.assertEqual(parsed_struct["verdict"], "pass")
            self.assertEqual(parsed_struct["_agent_session_id"], "cl-1")
            parsed_free = _parse_claude_envelope(ndjson, structured_schema=False)
            self.assertEqual(parsed_free["response"], "all good")
            self.assertEqual(parsed_free["agent_session_id"], "cl-1")

            # Stream progress helper extracts thread_id and last command
            so = case_dir / "s.out"
            se = case_dir / "s.err"
            so.write_text(
                json.dumps({"type": "thread.started", "thread_id": "tid-77"})
                + "\n"
                + json.dumps({"type": "item.completed", "item": {"type": "command_execution", "command": "git diff"}})
                + "\n",
                encoding="utf-8",
            )
            se.write_text("", encoding="utf-8")
            prog = _inspect_stream_progress(so, se)
            self.assertEqual(prog["agent_session_id"], "tid-77")
            self.assertIn("git diff", prog["last_activity"])

    def test_grace_completion_rechecks_evidence_for_both_orderings(self) -> None:
        # F1: Both (turn.completed -> out_path during grace) and (out_path -> turn.completed during grace) must be adopted
        for mode in ("event_first", "file_first"):
            with self.subTest(mode=mode), project_temp_dir() as case_dir:
                out_path = case_dir / "output.json"
                if mode == "event_first":
                    script = (
                        "import json, time\n"
                        "print(json.dumps({'type':'thread.started','thread_id':'tid-f1a'}), flush=True)\n"
                        "print(json.dumps({'type':'turn.completed'}), flush=True)\n"
                        "time.sleep(0.55)\n"
                        f"open({str(out_path)!r}, 'w', encoding='utf-8').write('{{\"verdict\":\"pass\"}}')\n"
                        "time.sleep(10)\n"
                    )
                else:
                    script = (
                        "import json, time\n"
                        "print(json.dumps({'type':'thread.started','thread_id':'tid-f1b'}), flush=True)\n"
                        f"open({str(out_path)!r}, 'w', encoding='utf-8').write('{{\"verdict\":\"pass\"}}')\n"
                        "time.sleep(0.55)\n"
                        "print(json.dumps({'type':'turn.completed'}), flush=True)\n"
                        "time.sleep(10)\n"
                    )
                rc, _ = self._run_py_child(
                    case_dir,
                    script,
                    timeout_sec=0.35,
                    idle_timeout_sec=5.0,
                    out_path=out_path,
                    grace_sec=0.6,
                )
                self.assertEqual(rc, 0)
                self.assertIn("pass", out_path.read_text(encoding="utf-8"))

    def test_three_backend_completion_evidence_large_claude_u2028_and_agy_contract(self) -> None:
        with project_temp_dir() as case_dir:
            # F3: >8KB Claude result + trailing system event + U+2028 inside JSON string
            large_text = "x" * 12_000 + "\u2028tail"
            claude_out = case_dir / "claude.stdout.log"
            claude_err = case_dir / "claude.stderr.log"
            claude_out.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "system", "session_id": "cl-big"}),
                        json.dumps(
                            {"type": "result", "is_error": False, "session_id": "cl-big", "result": large_text},
                            ensure_ascii=False,
                        ),
                        json.dumps({"type": "system", "subtype": "teardown"}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            claude_err.write_text("", encoding="utf-8")
            ev_cl = _collect_completion_evidence("claude", claude_out, claude_err, None)
            self.assertTrue(ev_cl["is_complete"])
            self.assertEqual(ev_cl["agent_session_id"], "cl-big")
            parsed_big = _parse_claude_envelope(claude_out.read_text(encoding="utf-8"), structured_schema=False)
            self.assertEqual(parsed_big["response"], large_text)

            # F3: Codex turn.completed followed by another item event
            cdx_out = case_dir / "codex.stdout.log"
            cdx_res = case_dir / "output.txt"
            cdx_out.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "thread.started", "thread_id": "cdx-trail"}),
                        json.dumps({"type": "turn.completed"}),
                        json.dumps({"type": "item.completed", "item": {"type": "notice", "text": "done"}}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            cdx_res.write_text("ok", encoding="utf-8")
            ev_cdx = _collect_completion_evidence("codex", cdx_out, claude_err, cdx_res)
            self.assertTrue(ev_cdx["is_complete"])
            self.assertEqual(ev_cdx["agent_session_id"], "cdx-trail")

            # F4: AGY complete JSON triggers grace/completion & extracts conversation_id; AGY rejects --timeout 0
            agy_out = case_dir / "agy.stdout.log"
            agy_out.write_text(
                json.dumps({"conversation_id": "agy-conv-9", "status": "SUCCESS", "response": "plan ready"}),
                encoding="utf-8",
            )
            ev_agy = _collect_completion_evidence("agy", agy_out, claude_err, None)
            self.assertTrue(ev_agy["is_complete"])
            self.assertEqual(ev_agy["agent_session_id"], "agy-conv-9")
            with self.assertRaisesRegex(ValueError, "--timeout 0"):
                self._run_py_child(
                    case_dir,
                    "print('hi')",
                    agent_kind="agy",
                    timeout_sec=0,
                    idle_timeout_sec=600,
                    watch_idle=False,
                )

    def test_invalid_or_empty_delivery_fails_and_preserves_existing_out_file(self) -> None:
        # F2: Truncated Claude stream & Codex missing -o must fail and NOT clobber --out-file
        with project_temp_dir() as case_dir:
            out_file = case_dir / "plan.md"
            out_file.write_text("# Original Plan\n", encoding="utf-8")

            truncated_claude = (
                json.dumps({"type": "system", "session_id": "cl-trunc"})
                + "\n"
                + json.dumps({"type": "assistant", "message": {"content": "working"}})
                + "\n"
            )
            with self.assertRaises(RuntimeError):
                _parse_claude_envelope(truncated_claude, structured_schema=False)

            def fake_missing_out(cmd, cwd, prompt_path, stdout_path, stderr_path, *args, **kwargs):
                stdout_path.write_text(json.dumps({"type": "thread.started", "thread_id": "t-empty"}) + "\n", encoding="utf-8")
                return 0, 0.1

            err_buf = StringIO()
            with (
                mock.patch("codex_runner.resolve_codex_command", return_value=["codex.exe"]),
                mock.patch("codex_runner._execute_headless_process", side_effect=fake_missing_out),
                mock.patch("sys.stderr", err_buf),
            ):
                rc = code_review.main(
                    ["discuss", "--repo", str(case_dir), "-p", "check", "--out-file", str(out_file)]
                )
            self.assertEqual(rc, 1)
            self.assertIn("did not produce output file", err_buf.getvalue())
            self.assertEqual(out_file.read_text(encoding="utf-8"), "# Original Plan\n")

    def test_termination_fallback_and_diagnostic_copy_resilience(self) -> None:
        # F1: taskkill failure on Windows still kills and waits for process (platform explicitly mocked)
        fake_proc = mock.MagicMock()
        fake_proc.pid = 43210
        fake_proc.poll.side_effect = [None, None, None]
        fake_proc.wait.side_effect = [subprocess.TimeoutExpired("proc", 5), 0]
        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch("codex_runner.subprocess.run", side_effect=OSError("taskkill denied")) as mock_run,
        ):
            _terminate_process_tree(fake_proc)
        mock_run.assert_called_once()
        self.assertEqual(mock_run.call_args.args[0][0], "taskkill")
        self.assertGreaterEqual(fake_proc.kill.call_count, 1)
        self.assertEqual(fake_proc.wait.call_count, 2)

        # F6: Single log copy failure does not lose timeout-diag.json or remaining logs
        with project_temp_dir() as case_dir:
            so = case_dir / "codex.stdout.log"
            se = case_dir / "codex.stderr.log"
            so.write_text("out-data", encoding="utf-8")
            se.write_text("err-data", encoding="utf-8")
            real_copy2 = shutil.copy2

            def flaky_copy(src, dst, *a, **kw):
                if Path(src).name == "codex.stdout.log":
                    raise PermissionError("locked")
                return real_copy2(src, dst, *a, **kw)

            with mock.patch("codex_runner.shutil.copy2", side_effect=flaky_copy):
                diag_dir_str = _preserve_timeout_diagnostics(
                    case_dir, "code", so, se, None, {"timeout_kind": "idle_timeout"}
                )
            self.assertTrue(diag_dir_str)
            diag_dir = Path(diag_dir_str)
            diag = json.loads((diag_dir / "timeout-diag.json").read_text(encoding="utf-8"))
            self.assertEqual(diag["copied_files"], ["codex.stderr.log"])
            self.assertEqual(len(diag["copy_errors"]), 1)
            self.assertTrue((diag_dir / "codex.stderr.log").is_file())

    def test_concurrent_same_process_live_status_isolation(self) -> None:
        # F12: Two concurrent production calls in one process sharing scratch_parent produce distinct heartbeats
        import concurrent.futures

        with project_temp_dir() as case_dir:
            scratch = case_dir / "shared_scratch"
            scratch.mkdir()
            observed_pairs: list[list[str]] = []

            def fake_build_cmd(*, out_path, **kwargs):
                script = (
                    "import json, time\n"
                    "print(json.dumps({'type':'thread.started','thread_id':'tid-conc'}), flush=True)\n"
                    "time.sleep(0.5)\n"
                    f"open({str(out_path)!r}, 'w', encoding='utf-8').write('ok')\n"
                    "print(json.dumps({'type':'turn.completed'}), flush=True)\n"
                )
                return [sys.executable, "-u", "-c", script]

            with mock.patch("codex_runner._build_codex_exec_cmd", side_effect=fake_build_cmd):
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    f1 = pool.submit(
                        run_agent_freeform_task,
                        "topic 1",
                        "discuss",
                        case_dir,
                        scratch,
                        agent="codex",
                        timeout_sec=10,
                    )
                    f2 = pool.submit(
                        run_agent_freeform_task,
                        "topic 2",
                        "discuss",
                        case_dir,
                        scratch,
                        agent="codex",
                        timeout_sec=10,
                    )
                    for _ in range(40):
                        live = sorted(p.name for p in scratch.glob("live-status-discuss-*.json"))
                        if len(live) >= 2:
                            observed_pairs.append(live)
                            break
                        time.sleep(0.05)
                    self.assertEqual(f1.result()["response"], "ok")
                    self.assertEqual(f2.result()["response"], "ok")

            self.assertTrue(observed_pairs, "Expected two distinct production live-status files to coexist")
            self.assertEqual(list(scratch.glob("live-status-*.json")), [])

    def test_agents_profiles_env_executability_and_exec_inline_dispatch(self) -> None:
        with project_temp_dir() as case_dir:
            # F2: Active Codex profile tightens sandbox_mode and overrides model/effort
            codex_home = case_dir / "codex_home"
            codex_home.mkdir()
            (codex_home / "config.toml").write_text(
                'profile = "dev"\n'
                'model = "top-model"\n'
                'model_reasoning_effort = "xhigh"\n'
                'sandbox_mode = "danger-full-access"\n'
                "\n"
                "[profiles.dev]\n"
                'model = "dev-model"\n'
                'model_reasoning_effort = "medium"\n'
                'sandbox_mode = "workspace-write"\n',
                encoding="utf-8",
            )
            # F4: Empty Claude settings + process env vars take effect
            claude_home = case_dir / "claude_home"
            claude_home.mkdir()
            (claude_home / "settings.json").write_text("{}", encoding="utf-8")

            fake_home = case_dir / "home"
            agy_cfg_dir = fake_home / ".gemini" / "antigravity-cli"
            agy_cfg_dir.mkdir(parents=True)
            (agy_cfg_dir / "settings.json").write_text(
                json.dumps({"model": "gemini-carbon", "effort": "high"}),
                encoding="utf-8",
            )
            # F5: Non-executable custom override file must report available=False
            bad_bin = case_dir / "README.md"
            bad_bin.write_text("# not an executable\n", encoding="utf-8")

            out_buf = StringIO()
            env_patch = {
                "CODEX_HOME": str(codex_home),
                "CLAUDE_CONFIG_DIR": str(claude_home),
                "ANTHROPIC_MODEL": "env-flash-1m",
                "CLAUDE_CODE_EFFORT_LEVEL": "low",
                "AGY_REVIEW_BIN": str(bad_bin),
            }
            with (
                mock.patch.dict(os.environ, env_patch),
                mock.patch("codex_runner.Path.home", return_value=fake_home),
                mock.patch("codex_runner.resolve_codex_command", return_value=["codex.exe"]),
                mock.patch("codex_runner.resolve_claude_command", return_value=["claude.exe"]),
                mock.patch("sys.stdout", out_buf),
            ):
                self.assertEqual(
                    resolve_codex_exec_sandbox(is_write=True, sandbox_override="auto"),
                    "workspace-write",
                )
                rc = code_review.main(["agents"])

            self.assertEqual(rc, 0)
            payload = json.loads(out_buf.getvalue())
            self.assertEqual(payload["default_agent"], "codex")
            by_name = {entry["agent"]: entry for entry in payload["agents"]}
            self.assertEqual(set(by_name), {"codex", "claude", "agy"})
            self.assertTrue(by_name["codex"]["available"])
            self.assertEqual(by_name["codex"]["default_model"], "dev-model")
            self.assertEqual(by_name["codex"]["default_effort"], "medium")
            self.assertTrue(by_name["claude"]["available"])
            self.assertEqual(by_name["claude"]["default_model"], "env-flash-1m")
            self.assertEqual(by_name["claude"]["default_effort"], "low")
            self.assertFalse(by_name["agy"]["available"])
            self.assertEqual(by_name["agy"]["command"], [])
            self.assertIn("non-executable", by_name["agy"]["error"])
            self.assertEqual(by_name["agy"]["default_model"], "gemini-carbon")

            # Verify inline `-p` exec dispatch forwards `--effort` cleanly without requiring `--plan-file`
            captured_cmds: list[list[str]] = []

            def fake_exec(cmd, cwd, prompt_path, stdout_path, stderr_path, *args, **kwargs):
                captured_cmds.append(list(cmd))
                stdout_path.write_text(
                    json.dumps({"type": "result", "session_id": "cl-inline-1", "result": "done"}) + "\n",
                    encoding="utf-8",
                )
                stderr_path.write_text("", encoding="utf-8")
                return 0, 0.2

            exec_buf = StringIO()
            with (
                mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(claude_home)}),
                mock.patch("code_review.resolve_git_root", return_value=None),
                mock.patch("codex_runner.resolve_claude_command", return_value=["claude.exe"]),
                mock.patch("codex_runner._execute_headless_process", side_effect=fake_exec),
                mock.patch("sys.stdout", exec_buf),
            ):
                rc2 = code_review.main(
                    [
                        "exec",
                        "--repo",
                        str(case_dir),
                        "--artifact-dir",
                        str(case_dir / "artifacts"),
                        "--agent",
                        "claude",
                        "--effort",
                        "low",
                        "-p",
                        "Add a small helper and verify",
                    ]
                )
            self.assertEqual(rc2, 0)
            self.assertEqual(len(captured_cmds), 1)
            self.assertIn("--effort", captured_cmds[0])
            self.assertIn("low", captured_cmds[0])
            exec_res = json.loads(exec_buf.getvalue())
            self.assertEqual(exec_res["agent"], "claude")
            self.assertEqual(exec_res["effort"], "low")
            self.assertEqual(exec_res["agent_session_id"], "cl-inline-1")

    def test_legacy_positional_signatures_final_completion_claude_sid_and_review_timeout_session(self) -> None:
        import inspect

        # F6: Legacy positional binding keeps `keep_mcp` immediately after `timeout_sec`
        bound_review = inspect.signature(run_codex_structured_review).bind(
            "p", "code", Path("."), Path("."), "codex", "", "", 600, True
        )
        bound_review.apply_defaults()
        self.assertIs(bound_review.arguments["keep_mcp"], True)
        self.assertEqual(bound_review.arguments["idle_timeout_sec"], 600)

        bound_free = inspect.signature(run_agent_freeform_task).bind(
            "p", "discuss", Path("."), Path("."), "codex", "", "", "", 600, True
        )
        bound_free.apply_defaults()
        self.assertIs(bound_free.arguments["keep_mcp"], True)
        self.assertEqual(bound_free.arguments["idle_timeout_sec"], 600)

        with project_temp_dir() as case_dir:
            # F8: Large Claude init (>4KB) + trailing tool output (>8KB) preserves session_id
            stdout_p = case_dir / "claude.stdout.log"
            stderr_p = case_dir / "claude.stderr.log"
            stdout_p.write_text(
                json.dumps({"type": "system", "subtype": "init", "session_id": "cli-42", "pad": "a" * 5000})
                + "\n"
                + json.dumps({"type": "assistant", "content": "b" * 12000})
                + "\n",
                encoding="utf-8",
            )
            stderr_p.write_text("", encoding="utf-8")
            ev_cl = _collect_completion_evidence("claude", stdout_p, stderr_p, None)
            self.assertEqual(ev_cl["agent_session_id"], "cli-42")
            self.assertFalse(ev_cl["is_complete"])

            # F7: Final completion evidence observed right after termination returns success instead of timeout
            seq = iter(
                [
                    {"has_sign": False, "is_complete": False, "agent_session_id": "tid-late", "last_activity": ""},
                    {"has_sign": False, "is_complete": False, "agent_session_id": "tid-late", "last_activity": ""},
                    {"has_sign": True, "is_complete": True, "agent_session_id": "tid-late", "last_activity": "turn.completed"},
                ]
            )
            with mock.patch("codex_runner._collect_completion_evidence", side_effect=lambda *a, **kw: next(seq)):
                rc_late, _ = self._run_py_child(
                    case_dir,
                    "import time\ntime.sleep(5)\n",
                    timeout_sec=0.35,
                    idle_timeout_sec=0.25,
                    grace_sec=0.1,
                )
            self.assertEqual(rc_late, 0)

            # F9: plan/code timeout reports review session_id (no resume_id), while discuss/exec without sid omits resume_id
            with self.assertRaises(AgentTimeoutError) as plan_ctx:
                self._run_py_child(
                    case_dir,
                    "import json, time\nprint(json.dumps({'type':'thread.started','thread_id':'ephemeral-1'}), flush=True)\ntime.sleep(5)\n",
                    timeout_sec=0.35,
                    idle_timeout_sec=0.25,
                    grace_sec=0.1,
                    task_kind="plan",
                    review_session_id="plan-20261221-0001",
                )
            plan_err = plan_ctx.exception
            plan_payload = plan_err.to_payload()
            self.assertEqual(plan_payload.get("session_id"), "plan-20261221-0001")
            self.assertNotIn("agent_session_id", plan_payload)
            self.assertIn("session=plan-20261221-0001", str(plan_err))
            self.assertNotIn("resume_id=", str(plan_err))

            with self.assertRaises(AgentTimeoutError) as agy_ctx:
                self._run_py_child(
                    case_dir,
                    "import time\ntime.sleep(5)\n",
                    agent_kind="agy",
                    watch_idle=False,
                    timeout_sec=0.35,
                    idle_timeout_sec=0.0,
                    grace_sec=0.1,
                    task_kind="discuss",
                )
            agy_payload = agy_ctx.exception.to_payload()
            self.assertNotIn("agent_session_id", agy_payload)
            self.assertNotIn("resume_id=", str(agy_ctx.exception))


if __name__ == "__main__":
    unittest.main()
