"""Leader brief persistence, paired updates, weekly briefs and dashboard projection."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from _test_fixtures import install_sample_registry
from report_model import (
    parse_daily,
    parse_weekly_brief,
    render_daily,
    render_weekly_brief_text,
    split_brief,
    archive_hash,
    validate_review,
)
from report_memory import context, feedback
from save_daily_report import save_daily_report
from build_dashboard import build, load_reports


DETAIL = '# 日报（2026.11.03）\n\n统计范围：2026.11.02 18:00 至 2026.11.03 17:13。\n\n今日：2026.11.03\n\n- **智能标注：**实现模型辅助识别，隔离回放通过，真实负载待验证。\n\n- **图纸分析：**完成字段回传，关系回传验收中。\n\n明天：2026.11.04\n\n- **智能标注：**开展真实并行验证。\n\n- **图纸分析：**完成关系回传验收。\n'

WEEKLY_DETAIL = """# 周报（2026.12.11 — 2026.12.18）

统计范围：北京时间 2026.12.11 17:00 至 2026.12.18 17:00（满七天）。

## 本周完成

**一、智能标注**

- 完成多轮跨厂家识别优化与大图内存治理。

**二、图纸分析**

- 完成整柜识别提速与多专业接入。

## 下周计划

**1. 智能标注：收紧边界校验并提速**

- 压缩复杂多页图纸处理耗时。

**2. 图纸分析：推进陌生样本盲测**

- 补齐跨厂家样本验证。

## 需关注

- **智能标注：**复杂多页图纸耗时仍偏高，下周重点优化。
"""

WEEKLY_BRIEF_BLOCK = """<!-- brief:start -->
## 简报

本周完成：
1. 智能标注：完成多轮跨厂家优化，陌生样本识别率明显提升且大图不再内存不足。
2. 图纸分析：整柜处理大幅提速并完成新专业接入。

下周计划：
1. 智能标注：继续收紧误判边界并压缩复杂多页图纸耗时。
2. 图纸分析：补齐跨厂家陌生样本验证并推进交付联调。

需关注：
1. 智能标注：复杂多页图纸处理耗时仍偏高，需优先提速。
<!-- brief:end -->
"""


def paired(beta='打通模型辅助链路，真实负载待验证。'):
    report = parse_daily(DETAIL)
    report['brief'] = {
        '今日': {'BetaTag': [beta], 'DeltaTrace': ['完成字段回传。']},
        '明天': {'BetaTag': ['验证真实并行负载。'], 'DeltaTrace': ['验收关系回传。']},
    }
    return render_daily(report)


class BriefTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        install_sample_registry(self, self.home)
        self.root = self.home / 'reports'
        self.state = self.home / 'state'
        self.archive = self.root / 'data/daily.md'
        self.archive.parent.mkdir(parents=True)
        self.archive.write_text(DETAIL, encoding='utf-8')
        self.draft = self.home / 'draft.md'

    def save(self, text, **kw):
        self.draft.write_text(text, encoding='utf-8')
        with redirect_stdout(StringIO()):
            return save_daily_report(self.root, self.draft, state_dir=self.state, base_sha=archive_hash(self.archive), **kw)

    def test_brief_roundtrip_preserves_detail_and_renders_independently(self):
        self.save(paired())
        saved = self.archive.read_text(encoding='utf-8')
        self.assertEqual(split_brief(saved)[0], render_daily(parse_daily(DETAIL)))
        self.assertEqual(parse_daily(saved)['brief'], parse_daily(paired())['brief'])
        report = load_reports(self.root)[0]
        self.assertEqual([s['items'] for s in report['sections']], [2, 2])
        self.assertEqual([len(s['items']) for s in report['brief']['sections']], [2, 2])
        self.assertEqual(
            report['brief']['text'],
            '今日：\n1. 智能标注：打通模型辅助链路，真实负载待验证。\n2. 图纸分析：完成字段回传。\n\n明天：\n1. 智能标注：验证真实并行负载。\n2. 图纸分析：验收关系回传。',
        )
        self.assertIn('17:13', report['detail_markdown'])
        self.assertEqual(context(self.root, '2026-11-03', self.state)['currentReport']['brief'], parse_daily(paired())['brief'])

    def test_missing_duplicate_or_unpaired_brief_rejected_before_write(self):
        original = self.archive.read_bytes()
        cases = [
            paired().replace('<!-- brief:end -->', ''),
            paired().replace('2. 图纸分析：完成字段回传。', '2. 智能标注：补充成果。'),
            paired().replace('2. 图纸分析：完成字段回传。', ''),
        ]
        for text in cases:
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.save(text)
            self.assertEqual(self.archive.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, '同步编写简报'):
            self.save(DETAIL, coverage_complete=True)

    def test_changed_detail_requires_refreshed_brief_and_preserves_other_project(self):
        self.save(paired())
        before = self.archive.read_bytes()
        partial = '# 日报（2026.11.03）\n\n今日：2026.11.03\n\n- **智能标注：**真实并行验证已通过。\n'
        with self.assertRaisesRegex(ValueError, '同步核对'):
            self.save(partial)
        self.assertEqual(self.archive.read_bytes(), before)
        report = parse_daily(partial, partial=True)
        report['brief'] = {'今日': {'BetaTag': ['真实并行验证通过。']}, '明天': {}}
        self.save(render_daily(report))
        result = parse_daily(self.archive.read_text(encoding='utf-8'))
        self.assertEqual(result['brief']['今日']['BetaTag'], ['真实并行验证通过。'])
        self.assertEqual(result['brief']['今日']['DeltaTrace'], ['完成字段回传。'])

    def test_user_brief_edit_survives_regeneration_independently(self):
        self.save(paired())
        self.save(paired('模型辅助链路已完成隔离验证。'), user_edit='用户简化简报')
        self.save(paired())
        result = parse_daily(self.archive.read_text(encoding='utf-8'))
        self.assertEqual(result['sections'], parse_daily(DETAIL)['sections'])
        self.assertEqual(result['brief']['今日']['BetaTag'], ['模型辅助链路已完成隔离验证。'])
        self.assertTrue(any(r.get('view') == 'brief' for r in feedback(self.root, '2026-11-03', self.state)))

    def test_review_requires_brief_mapping_to_evidence(self):
        report = parse_daily(paired())
        review = {'reportDate': '2026-11-03', 'facts': [], 'plans': [], 'previousPlanReview': [{'status': 'no_plan'}]}
        for code, items in report['sections']['今日'].items():
            review['facts'].append({'id': code, 'project': code, 'status': 'verified', 'text': items[0], 'occurredAt': '2026-11-03T17:00:00+08:00', 'recordedAt': '2026-11-03T17:00:00+08:00', 'confirmedAt': '2026-11-03T17:00:00+08:00', 'evidence': [{'reference': 'test evidence'}]})
        for code, items in report['sections']['明天'].items():
            review['plans'].append({'project': code, 'text': items[0], 'basis': 'user', 'reference': 'test plan', 'expectedResult': 'complete verification'})
        with self.assertRaisesRegex(ValueError, '简报'):
            validate_review(review, report)
        review['briefReview'] = [{'section': s, 'project': p, 'text': v[0], 'reference': p} for s, entries in report['brief'].items() for p, v in entries.items()]
        validate_review(review, report)

    def test_weekly_brief_parses_renders_and_separates_from_detail(self):
        week = self.root / 'data/week.md'
        week.write_text(WEEKLY_DETAIL + '\n' + WEEKLY_BRIEF_BLOCK, encoding='utf-8')
        reports = load_reports(self.root)
        weekly = next(r for r in reports if r['kind'] == 'weekly')
        self.assertEqual([s['title'] for s in weekly['sections']], ['本周完成', '下周计划', '需关注'])
        self.assertIn('统计范围：北京时间', weekly['context_html'])
        self.assertNotIn('<!-- brief:start -->', weekly['detail_markdown'])
        self.assertIn('<!-- brief:start -->', weekly['markdown'])
        self.assertEqual([s['title'] for s in weekly['brief']['sections']], ['本周完成', '下周计划', '需关注'])
        self.assertEqual([len(s['items']) for s in weekly['brief']['sections']], [2, 2, 1])
        self.assertNotIn('**', weekly['brief']['text'])
        self.assertIn('本周完成：\n1. 智能标注：', weekly['brief']['text'])
        self.assertIn('\n\n需关注：\n1. 智能标注：', weekly['brief']['text'])
        with redirect_stdout(StringIO()):
            html_path = build(self.root)
        self.assertTrue(html_path.exists())

    def test_weekly_brief_optional_concerns_empty_plan_and_legacy_weekly_without_brief(self):
        minimal_brief = parse_weekly_brief('## 简报\n\n本周完成：\n1. 智能标注：完成本轮验证。\n\n下周计划：\n暂无已确认安排。\n')
        self.assertEqual(
            render_weekly_brief_text(minimal_brief),
            '本周完成：\n1. 智能标注：完成本轮验证。\n\n下周计划：\n暂无已确认安排。',
        )
        week = self.root / 'data/week.md'
        week.write_text(WEEKLY_DETAIL, encoding='utf-8')
        weekly = next(r for r in load_reports(self.root) if r['kind'] == 'weekly')
        self.assertIsNone(weekly['brief'])
        self.assertEqual([s['title'] for s in weekly['sections']], ['本周完成', '下周计划', '需关注'])

    def test_invalid_weekly_brief_and_term_rules_are_rejected(self):
        bad_cases = [
            '本周完成：\n1. 智能标注：完成 CRM 接入。\n\n下周计划：\n暂无已确认安排。\n',
            '下周计划：\n1. 智能标注：推进联调。\n\n本周完成：\n1. 智能标注：完成验证。\n',
            '本周完成：\n1. 智能标注：一。\n2. 智能标注：二。\n\n下周计划：\n暂无已确认安排。\n',
            '本周完成：\n2. 智能标注：编号跳跃。\n\n下周计划：\n暂无已确认安排。\n',
            '本周完成：\n1. 未知项目：完成验证。\n\n下周计划：\n暂无已确认安排。\n',
        ]
        for text in bad_cases:
            with self.subTest(text=text[:40]), self.assertRaises(ValueError):
                parse_weekly_brief(text)


if __name__ == '__main__':
    unittest.main()
