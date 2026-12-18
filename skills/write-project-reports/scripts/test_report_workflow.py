"""Report-level integration tests for validation, edits, rendering and collection."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from _test_fixtures import install_sample_registry
from report_model import parse_daily, render_daily, archive_hash, validate_review, coverage_status
from report_memory import feedback, context
from save_daily_report import save_daily_report
from build_dashboard import build, load_reports
from report_checkpoint import daily_start
import collect_sessions as collector


def daily(day="2026.11.02", today="完成验证。", plans=True):
    return f"# 日报（{day}）\n\n今日：{day}\n\n- **智能标注：**{today}\n\n- **图纸分析：**完成资料整理。\n\n明天：2026.11.03\n\n" + ("- **智能标注：**继续验证。\n\n- **图纸分析：**复核资料。\n" if plans else "暂无已确认安排。\n")


class ReportWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        install_sample_registry(self, self.home)
        self.root = self.home / 'reports'
        self.state = self.home / 'state'
        self.archive = self.root / 'data/daily.md'
        self.archive.parent.mkdir(parents=True)
        self.archive.write_text(daily(), encoding='utf-8')
        self.week = self.root / 'data/week.md'
        self.week.write_text('# 周报（2026.10.26 — 2026.10.30）\n\n## 本周完成\n\n- 已完成验收。\n', encoding='utf-8')
        self.draft = self.home / 'draft.md'

    def save(self, text, **kwargs):
        self.draft.write_text(text, encoding='utf-8')
        kwargs.setdefault('base_sha', archive_hash(self.archive))
        with redirect_stdout(StringIO()):
            return save_daily_report(self.root, self.draft, state_dir=self.state, **kwargs)

    def test_validation_rejects_bad_dates_empty_sections_and_project_names(self):
        variants = [
            daily().replace('今日：2026.11.02', '今日：2026.11.01'),
            daily().replace('明天：2026.11.03', '明天：2026.12.01'),
            daily().replace('**智能标注：**', '**BetaTag：**'),
            daily().replace('完成验证。', '完成 CRM 接入。'),
            '# 日报（2026.11.02）\n\n今日：2026.11.02\n\n明天：2026.11.03\n',
            daily().split('明天：')[0],
        ]
        for text in variants:
            with self.subTest(text=text[:70]), self.assertRaises(ValueError):
                parse_daily(text)

    def test_partial_project_update_preserves_other_projects_and_plans(self):
        before = parse_daily(daily())
        self.save('# 日报（2026.11.02）\n\n今日：2026.11.02\n\n- **智能标注：**完成新一轮验证。\n')
        after = parse_daily(self.archive.read_text(encoding='utf-8'))
        self.assertEqual(after['sections']['今日']['BetaTag'], ['完成新一轮验证。'])
        self.assertEqual(after['sections']['今日']['DeltaTrace'], before['sections']['今日']['DeltaTrace'])
        self.assertEqual(after['sections']['明天'], before['sections']['明天'])

    def test_replace_requires_explicit_project_removal(self):
        text = daily().replace('- **图纸分析：**完成资料整理。\n\n', '').replace('\n\n- **图纸分析：**复核资料。', '')
        with self.assertRaisesRegex(ValueError, '遗漏'):
            self.save(text, mode='replace')
        self.save(text, mode='replace', remove_projects=['DeltaTrace'], user_edit='用户要求本期删除图纸分析')
        self.assertNotIn('DeltaTrace', parse_daily(self.archive.read_text(encoding='utf-8'))['sections']['今日'])

    def test_stale_draft_cannot_overwrite_newer_report(self):
        old = archive_hash(self.archive)
        self.save(daily(today='用户刚确认的新结果。'))
        with self.assertRaisesRegex(ValueError, '已变化'):
            self.save(daily(), base_sha=old)
        self.assertIn('用户刚确认的新结果', self.archive.read_text(encoding='utf-8'))

    def test_user_wording_and_deleted_items_survive_regeneration(self):
        self.save(daily(today='本地验证通过，等待现场联调。'), user_edit='用户修正当前进度')
        self.save(daily())
        self.assertIn('本地验证通过，等待现场联调', self.archive.read_text(encoding='utf-8'))
        self.assertTrue(feedback(self.root, '2026-11-02', self.state))
        self.assertTrue(context(self.root, '2026-11-02', self.state)['userEdits'])

    def test_user_deleted_item_stays_deleted_while_new_progress_is_kept(self):
        original = daily().replace("- **智能标注：**完成验证。", "- **智能标注：**完成验证。\n\n- **智能标注：**零散维护记录。")
        self.archive.write_text(original, encoding='utf-8')
        self.save(daily(), user_edit="用户要求移除零散维护记录")
        resurrected = original.replace("- **图纸分析：**完成资料整理。", "- **图纸分析：**新增复验结果。")
        self.save(resurrected)
        text = self.archive.read_text(encoding="utf-8")
        self.assertNotIn("零散维护记录", text)
        self.assertIn("新增复验结果", text)

    def test_save_rejects_multiple_entries_for_a_project_in_either_section(self):
        before = self.archive.read_bytes()
        variants = [
            daily().replace('完成验证。', '完成验证。\n\n- **智能标注：**补充模型核查。'),
            daily().replace('继续验证。', '继续验证。\n\n- **智能标注：**补充导出核查。'),
        ]
        for text in variants:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, '同一项目只写一条'):
                self.save(text, user_edit='本次确认的新内容')
            self.assertEqual(self.archive.read_bytes(), before)
            self.assertFalse((self.root / '工作报告看板.html').exists())

    def test_legacy_multiple_entries_can_be_consolidated_and_retained(self):
        original = daily().replace('完成验证。', '完成验证。\n\n- **智能标注：**补充模型核查。')
        self.archive.write_text(original, encoding='utf-8')
        self.assertEqual(len(context(self.root, '2026-11-02', self.state)['currentReport']['sections']['今日']['BetaTag']), 2)
        self.save(daily(today='完成验证与模型核查。'), user_edit='每个章节内同一项目只写一条')
        self.save(original)
        saved = parse_daily(self.archive.read_text(encoding='utf-8'))
        self.assertEqual(saved['sections']['今日']['BetaTag'], ['完成验证与模型核查。'])
        rendered = next(r for r in load_reports(self.root) if r['kind'] == 'daily')
        self.assertEqual([s['items'] for s in rendered['sections']], [2, 2])

    def test_explicit_final_report_repairs_legacy_duplicate_date(self):
        self.archive.write_text(daily() + "\n" + daily(today="较早的内容。"), encoding="utf-8")
        self.save(daily(today="确认后的完整版本。"), mode="replace")
        reports = [r for r in load_reports(self.root) if r["kind"] == "daily"]
        self.assertEqual(len(reports), 1)
        self.assertIn("确认后的完整版本", reports[0]["markdown"])

    def test_empty_plan_is_explicit_and_renders(self):
        self.save(daily(plans=False), mode='replace', remove_projects=['BetaTag', 'DeltaTrace'])
        report = load_reports(self.root)[0]
        self.assertEqual([s['title'] for s in report['sections']], ['今日', '明天'])
        self.assertIn('暂无已确认安排', report['sections'][1]['blocks'][0]['html'])

    def test_duplicate_daily_dates_and_weekly_periods_are_reported(self):
        self.archive.write_text(daily() + '\n' + daily().replace('# 日报', '# 图纸分析日报'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '重复'):
            load_reports(self.root)
        self.archive.write_text(daily(), encoding='utf-8')
        original = self.week.read_text(encoding='utf-8')
        self.week.write_text(original + '\n' + original.replace('# 周报', '# 项目周报'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '重复'):
            load_reports(self.root)

    def test_save_is_idempotent_and_html_matches_markdown(self):
        week = self.week.read_bytes()
        self.save(daily())
        first = self.archive.read_bytes()
        self.save(daily())
        self.assertEqual(self.archive.read_bytes(), first)
        self.assertEqual(self.week.read_bytes(), week)
        import re
        page = (self.root / '工作报告看板.html').read_text(encoding='utf-8')
        data = json.loads(re.search(r'<script type="application/json" id="report-data">(.*?)</script>', page, re.S)[1])
        self.assertEqual(data['reports'], load_reports(self.root))
        self.assertEqual(data['reports'][0]['markdown'].strip(), self.archive.read_text(encoding='utf-8').strip())

    def test_render_failure_preserves_saved_text_and_starting_checkpoint(self):
        before = daily_start(self.root, state_dir=self.state)['startInclusive']
        with patch('save_daily_report.build', side_effect=OSError('render failed')):
            with self.assertRaises(OSError):
                self.save(daily(today='已保存的新增内容。'))
        self.assertIn('已保存的新增内容', self.archive.read_text(encoding='utf-8'))
        self.assertEqual(daily_start(self.root, state_dir=self.state)['startInclusive'], before)
        with redirect_stdout(StringIO()):
            build(self.root)
        self.assertTrue((self.root / '工作报告看板.html').exists())

    def test_review_requires_facts_plan_basis_and_previous_plan_check(self):
        report = parse_daily(daily())
        with self.assertRaises(ValueError):
            validate_review({'reportDate': '2026-11-02'}, report)
        review = {'reportDate': '2026-11-02', 'facts': [], 'plans': [], 'previousPlanReview': [{'status': 'first_report'}]}
        with self.assertRaisesRegex(ValueError, '缺少'):
            validate_review(review, report)


class ExtendedCollectionTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        install_sample_registry(self, self.home)
        self.roots = collector.project_roots(self.home)
        self.start = collector.timestamp('2026-10-26T00:00:00+08:00')
        self.end = collector.timestamp('2026-10-29T00:00:00+08:00')
        self.path = self.home / '.codex/sessions/test.jsonl'
        self.path.parent.mkdir(parents=True)
        (self.home / '.claude/projects').mkdir(parents=True)
        (self.home / '.gemini/antigravity/brain').mkdir(parents=True)
        self.output = self.home / 'index.json'

    def message(self, text='完成验证'):
        return {'timestamp': '2026-10-27T12:00:00+08:00', 'type': 'response_item', 'payload': {'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': text}]}}

    def write(self, rows):
        self.path.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')

    def scan(self, **kw):
        with redirect_stderr(StringIO()):
            return collector.scan(self.home, self.start, self.end, self.roots, self.output, **kw)

    def meta(self, cwd):
        return {'type': 'session_meta', 'payload': {'id': 'session', 'cwd': cwd}}

    def test_turn_directory_changes_and_supplemental_session_mapping(self):
        self.write([self.meta(str(self.home / 'elsewhere')), {'type': 'turn_context', 'payload': {'cwd': self.roots['BetaTag'][0]}}, self.message()])
        self.assertEqual(self.scan()['sessions'][0]['project'], 'BetaTag')
        self.write([self.meta(str(self.home / 'elsewhere')), self.message('讨论 DeltaTrace 项目')])
        data = self.scan()
        self.assertTrue(data['unmatchedCandidates'])
        self.assertFalse(data['sessions'])
        self.assertEqual(self.scan(session_projects={'session': 'DeltaTrace'})['sessions'][0]['project'], 'DeltaTrace')

    def test_cached_index_refreshes_changed_logs_and_truncation_is_pending(self):
        self.write([self.meta(self.roots['BetaTag'][0]), self.message('a long result')])
        self.scan()
        data = self.scan()
        self.assertEqual(sum(s['cachedFiles'] for s in data['sources']), 1)
        collector.read_messages(data, 'session', 0, 10, 2)
        self.assertEqual(next(r for r in coverage_status(data) if r['project'] == 'BetaTag' and r['agent'] == 'codex')['status'], 'awaiting_read')
        collector.read_messages(data, 'session', 0, 10, 0)
        self.assertEqual(next(r for r in coverage_status(data) if r['project'] == 'BetaTag' and r['agent'] == 'codex')['status'], 'read_complete')
        self.write([self.meta(self.roots['BetaTag'][0]), self.message('changed result'), self.message('another event')])
        data = self.scan()
        self.assertEqual(data['sessions'][0]['messageCount'], 2)
        self.assertEqual(sum(s['cachedFiles'] for s in data['sources']), 0)

    def test_git_worktrees_are_discovered(self):
        repository = self.home / 'Desktop/BetaTag'
        repository.mkdir(parents=True)

        def git(*args):
            subprocess.run(['git', '-C', str(repository), *args], check=True, capture_output=True)

        git('init')
        git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '--allow-empty', '-m', 'fixture')
        linked = self.home / 'linked-checkout'
        git('worktree', 'add', '--detach', str(linked))
        roots = collector.project_roots(self.home)
        self.assertEqual(collector.match_project(str(linked / 'nested'), roots), 'BetaTag')


if __name__ == '__main__':
    unittest.main()
