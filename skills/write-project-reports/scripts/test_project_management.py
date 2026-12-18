"""Project lifecycle, durable HTTP actions, example fallback and historical report preservation."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from _test_fixtures import install_sample_registry
import project_registry as registry
from build_dashboard import build, load_reports, project_ids
from dashboard_service import make_server
from report_model import parse_daily, render_daily, coverage_status
from collect_sessions import project_roots, indexed_file

DAILY = '# 日报（2026.11.03）\n\n今日：2026.11.03\n\n- **智能标注：**完成验证。\n\n明天：2026.11.04\n\n暂无已确认安排。\n'


class ProjectManagementTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.config = install_sample_registry(self, self.home)
        self.root = self.home / 'reports'
        (self.root / 'data').mkdir(parents=True)
        (self.root / 'data/daily.md').write_text(DAILY, encoding='utf-8')
        build(self.root)
        self.server = make_server(self.root, 'test-capability')
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, body=None, headers=None, path='/api/projects'):
        request = Request(
            self.origin + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers if headers is not None else {'X-Report-Token': 'test-capability', 'Content-Type': 'application/json'},
        )
        with urlopen(request, timeout=3) as response:
            return json.load(response)

    def mutate(self, action, **fields):
        return self.request({'action': action, 'revision': registry.revision(), **fields})

    def test_add_persist_parse_and_disable_restore_preserving_history(self):
        archive = (self.root / 'data/daily.md').read_bytes()
        before_count = len(registry.PROJECTS)
        result = self.mutate('add', name='智能标注新项目', root=str(self.home / 'NewProject'))
        new = result['projects'][-1]
        self.assertEqual(len(result['projects']), before_count + 1)
        self.assertEqual(project_ids(new['name'], True), [new['id']])
        report = parse_daily(DAILY.replace('智能标注', new['name']))
        report['brief'] = {'今日': {new['code']: ['完成验证。']}, '明天': {}}
        self.assertEqual(parse_daily(render_daily(report))['brief'], report['brief'])
        self.mutate('status', id='beta', active=False)
        self.assertNotIn('BetaTag', project_roots(self.home))
        self.assertNotIn('BetaTag', [p['code'] for p in registry.active_projects()])
        self.assertEqual(load_reports(self.root)[0]['projects'], ['beta'])
        registry.refresh(self.config)
        self.assertFalse(registry.BY_CODE['BetaTag']['active'])
        self.mutate('status', id='beta', active=True)
        self.assertIn('BetaTag', project_roots(self.home))
        self.assertEqual((self.root / 'data/daily.md').read_bytes(), archive)

    def test_duplicate_stale_invalid_and_unauthorized_leave_config_unchanged(self):
        original = self.config.read_bytes()
        for change in (
            {'action': 'add', 'name': '智能标注'},
            {'action': 'add', 'name': '新项目', 'root': 'relative/path'},
            {'action': 'add', 'name': '<script>'},
            {'action': 'status', 'id': 'beta', 'active': 'false'},
        ):
            with self.subTest(change=change), self.assertRaises(HTTPError):
                self.request({'revision': registry.revision(), **change})
            self.assertEqual(self.config.read_bytes(), original)
        with self.assertRaises(HTTPError):
            self.request({'action': 'status', 'id': 'beta', 'active': False, 'revision': 'old'})
        for headers in ({}, {'X-Report-Token': 'test-capability', 'Content-Type': 'application/json', 'Origin': 'https://example.com'}):
            with self.assertRaises(HTTPError) as error:
                self.request({'action': 'status', 'id': 'beta', 'active': False, 'revision': registry.revision()}, headers=headers)
            self.assertEqual(error.exception.code, 403)
        self.assertEqual(self.config.read_bytes(), original)

    def test_build_failure_rolls_back_config(self):
        before = self.config.read_bytes()

        def fail():
            raise ValueError('invalid report')

        with self.assertRaises(ValueError):
            registry.update({'action': 'status', 'id': 'beta', 'active': False}, registry.revision(), verify=fail)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertTrue(registry.BY_CODE['BetaTag'].get('active', True))

    def test_missing_projects_json_falls_back_to_example_and_materializes_on_add(self):
        missing = self.home / 'fresh-projects.json'
        example = self.home / 'fresh-projects.example.json'
        example.write_text(json.dumps([registry.PROJECTS[0]], ensure_ascii=False), encoding='utf-8')
        old_default, old_example = registry.DEFAULT_PATH, registry.EXAMPLE_PATH
        try:
            registry.DEFAULT_PATH = missing
            registry.EXAMPLE_PATH = example
            registry.REGISTRY_PATH = missing
            loaded = registry.refresh()
            self.assertEqual(len(loaded), 1)
            result = registry.update({'action': 'add', 'name': '新增演示项'}, registry.revision())
            self.assertTrue(missing.exists())
            self.assertEqual(len(result['projects']), 2)
        finally:
            registry.DEFAULT_PATH = old_default
            registry.EXAMPLE_PATH = old_example
            registry.refresh(self.config)

    def test_collection_cache_updates_after_project_change_and_keeps_scan_scope(self):
        log = self.home / 'session.jsonl'
        records = [
            {'type': 'session_meta', 'payload': {'id': 'public', 'cwd': str(self.home)}},
            {'type': 'event_msg', 'timestamp': '2026-11-03T12:00:00+08:00', 'payload': {'type': 'user_message', 'message': '设备巡检完成验证'}},
        ]
        log.write_text('\n'.join(json.dumps(r) for r in records), encoding='utf-8')
        cache = self.home / 'cache'
        first, _ = indexed_file(log, 'codex', cache)
        self.assertEqual(first['messages'][0]['mentionedProjects'], [])
        new = self.mutate('add', name='设备巡检')['projects'][-1]
        second, cached = indexed_file(log, 'codex', cache)
        self.assertFalse(cached)
        self.assertEqual(second['messages'][0]['mentionedProjects'], [new['code']])
        self.mutate('status', id=new['id'], active=False)
        third, cached = indexed_file(log, 'codex', cache)
        self.assertFalse(cached)
        self.assertEqual(third['messages'][0]['mentionedProjects'], [])
        self.assertEqual({row['project'] for row in coverage_status({'projectScope': [new['code']]})}, {new['code']})


if __name__ == '__main__':
    unittest.main()
