"""Shared project configuration, including inactive historical projects."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re
import uuid

DEFAULT_PATH = Path(__file__).resolve().parents[1] / 'references/projects.json'
EXAMPLE_PATH = Path(__file__).resolve().parents[1] / 'references/projects.example.json'
TERM_RULES_PATH = Path(__file__).resolve().parents[1] / 'references/term-rules.json'
REGISTRY_PATH = DEFAULT_PATH
PROJECTS = []
BY_NAME = {}
BY_CODE = {}
COLORS = ['#277f74', '#6581c3', '#bb8a43', '#9779a8', '#bd7366', '#558d9d']


def _resolve_read_path(path=None):
    target = Path(path or REGISTRY_PATH)
    if target.exists():
        return target
    if target == DEFAULT_PATH and EXAMPLE_PATH.exists():
        return EXAMPLE_PATH
    return target


def term_rules(path=None):
    target = Path(path or TERM_RULES_PATH)
    if not target.exists():
        return []
    rules = json.loads(target.read_text(encoding='utf-8-sig'))
    if not isinstance(rules, list):
        raise ValueError('术语校验规则应为列表。')
    valid = []
    for item in rules:
        if not isinstance(item, dict) or not item.get('pattern') or not item.get('message'):
            raise ValueError('术语校验规则需包含 pattern 和 message。')
        valid.append({'pattern': str(item['pattern']), 'message': str(item['message'])})
    return valid


def validate(projects):
    seen = {key: set() for key in ('id', 'code', 'name')}
    if not isinstance(projects, list):
        raise ValueError('项目配置应为列表。')
    for item in projects:
        for key in seen:
            value = item.get(key)
            if not isinstance(value, str) or not value.strip() or value.casefold() in seen[key]:
                raise ValueError('项目名称和标识应完整且唯一。')
            seen[key].add(value.casefold())
        if not re.fullmatch(r'[A-Za-z0-9_-]+', item['id']) or not re.fullmatch(r'[A-Za-z0-9_-]+', item['code']):
            raise ValueError('项目标识格式无效。')
        if len(item['name']) > 40 or re.search(r'[\r\n：:*`<>\[\]]', item['name']):
            raise ValueError('项目名称请使用 1—40 个字，省去换行和格式符号。')
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', item.get('color', '')):
            raise ValueError('项目颜色格式无效。')
        if not isinstance(item.get('active', True), bool):
            raise ValueError('项目启用状态应为布尔值。')
        for key in ('aliases', 'roots'):
            if not isinstance(item.get(key), list) or any(not isinstance(v, str) for v in item[key]):
                raise ValueError('项目关键词与目录应为文本列表。')
    return projects


def refresh(path=None):
    global REGISTRY_PATH
    if path is not None:
        REGISTRY_PATH = Path(path)
    source = _resolve_read_path(path)
    projects = validate(json.loads(source.read_text(encoding='utf-8-sig'))) if source.exists() else []
    PROJECTS[:] = projects
    BY_NAME.clear()
    BY_NAME.update((p['name'], p['code']) for p in projects)
    BY_CODE.clear()
    BY_CODE.update((p['code'], p) for p in projects)
    return projects


def revision(path=None):
    source = _resolve_read_path(path)
    return hashlib.sha256(source.read_bytes() if source.exists() else b'[]').hexdigest()


def active_projects():
    return [p for p in PROJECTS if p.get('active', True)]


def update(change, expected_revision, path=None, verify=None):
    """Validate and persist one UI action; verify can build a dashboard transactionally."""
    path = Path(path or REGISTRY_PATH)
    lock = path.with_suffix('.lock')
    try:
        handle = lock.open('x', encoding='utf-8')
    except FileExistsError:
        raise ValueError('项目配置正在保存，请稍后重试。')
    try:
        existed = path.exists()
        source = _resolve_read_path(path)
        original = source.read_bytes() if source.exists() else b'[]'
        if hashlib.sha256(original).hexdigest() != expected_revision:
            raise ValueError('项目配置已更新，请重新打开管理项目后保存。')
        projects = validate(json.loads(original.decode('utf-8-sig')))
        if change.get('action') == 'add':
            name = str(change.get('name', '')).strip()
            root = str(change.get('root', '')).strip().replace('\\', '/')
            if root and (len(root) > 500 or not Path(root).is_absolute()):
                raise ValueError('项目目录请填写完整的绝对路径。')
            code = Path(root).name if root else ''
            if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}', code) or any(p['code'].casefold() == code.casefold() for p in projects):
                code = 'project_' + uuid.uuid4().hex[:12]
            identifier = 'project-' + uuid.uuid4().hex[:12]
            projects.append({'id': identifier, 'name': name, 'short': name, 'code': code,
                             'color': COLORS[len(projects) % len(COLORS)],
                             'aliases': list(dict.fromkeys([name, code])), 'roots': [root] if root else [], 'active': True})
        elif change.get('action') == 'status':
            item = next((p for p in projects if p['id'] == change.get('id')), None)
            if item is None or not isinstance(change.get('active'), bool):
                raise ValueError('请选择有效项目和状态。')
            item['active'] = change['active']
        else:
            raise ValueError('请选择新增、停用或恢复项目。')
        validate(projects)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(projects, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temporary.replace(path)
        try:
            refresh(path)
            if verify:
                verify()
        except Exception:
            if existed:
                temporary.write_bytes(original)
                temporary.replace(path)
            else:
                path.unlink(missing_ok=True)
            refresh(path)
            raise
        return {'projects': projects, 'revision': revision(path)}
    finally:
        handle.close()
        lock.unlink(missing_ok=True)


refresh()
