"""Loopback-only dashboard host with durable project management."""
from __future__ import annotations
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time
from urllib.parse import urlsplit, parse_qs
from urllib.request import Request, urlopen

import project_registry as registry
from build_dashboard import build, load_reports
from report_checkpoint import checkpoint_path


def version():
    scripts = Path(__file__).resolve().parent
    return hashlib.sha256(b''.join((scripts / p).read_bytes() for p in (
        'dashboard_service.py', 'project_registry.py', 'report_model.py', 'build_dashboard.py'))).hexdigest()


def state_path(root):
    checkpoint = checkpoint_path(root)
    return checkpoint.with_name(checkpoint.stem.replace('-daily', '-dashboard') + '.json')


def make_server(root, token, port=0):
    root = Path(root).resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, value, content_type='application/json; charset=utf-8'):
            data = value.encode('utf-8') if isinstance(value, str) else json.dumps(value, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            self.wfile.write(data)

        def authorized(self, query=False):
            expected_host = f'127.0.0.1:{self.server.server_port}'
            origin = self.headers.get('Origin')
            supplied = parse_qs(urlsplit(self.path).query).get('key', [''])[0] if query else self.headers.get('X-Report-Token', '')
            return (self.headers.get('Host') == expected_host and
                    (not origin or origin == 'http://' + expected_host) and
                    secrets.compare_digest(supplied, token))

        def do_GET(self):
            path = urlsplit(self.path).path
            if not self.authorized(query=path == '/dashboard'):
                return self.reply(403, {'error': '请从本地报告入口打开看板。'})
            if path == '/api/status':
                return self.reply(200, {'root': str(root), 'version': version()})
            if path == '/api/projects':
                registry.refresh()
                return self.reply(200, {'projects': registry.PROJECTS, 'revision': registry.revision()})
            if path == '/dashboard':
                document = (root / '工作报告看板.html').read_text(encoding='utf-8')
                service = json.dumps({'token': token}, ensure_ascii=False)
                document = document.replace('<script type="application/json" id="report-service">null</script>',
                    '<script type="application/json" id="report-service">' + service + '</script>')
                return self.reply(200, document, 'text/html; charset=utf-8')
            self.reply(404, {'error': '页面不存在。'})

        def do_POST(self):
            if not self.authorized():
                return self.reply(403, {'error': '请从本地报告入口打开看板。'})
            if urlsplit(self.path).path != '/api/projects':
                return self.reply(404, {'error': '操作不存在。'})
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 16384 or self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                    return self.reply(400, {'error': '项目输入格式无效。'})
                change = json.loads(self.rfile.read(size))
                if not isinstance(change, dict):
                    raise ValueError('项目输入格式无效。')
                result = registry.update(change, change.get('revision'), verify=lambda: build(root))
                result['reports'] = load_reports(root)
                self.reply(200, result)
            except (ValueError, KeyError, TypeError) as error:
                self.reply(400, {'error': str(error)})
            except OSError:
                self.reply(500, {'error': '保存失败，请检查项目配置文件和报告目录的访问权限。'})

    server = HTTPServer(('127.0.0.1', port), Handler)
    return server


def ensure_service(root):
    root = Path(root).resolve()
    descriptor = state_path(root)
    expected_version = version()
    if descriptor.exists():
        try:
            saved = json.loads(descriptor.read_text(encoding='utf-8'))
            request = Request(saved['origin'] + '/api/status', headers={'X-Report-Token': saved['token']})
            with urlopen(request, timeout=2) as response:
                status = json.load(response)
            if status['root'] == str(root) and saved.get('version') == expected_version:
                return saved
        except (OSError, ValueError, KeyError):
            pass
    descriptor.parent.mkdir(parents=True, exist_ok=True)
    args = [sys.executable, '-B', '-X', 'utf8', str(Path(__file__).resolve()), '--root', str(root)]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
    with descriptor.with_suffix('.log').open('ab') as log:
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   creationflags=flags, start_new_session=sys.platform != 'win32')
    for _ in range(50):
        if process.poll() is not None:
            raise RuntimeError('本地看板服务启动失败，请查看 ' + str(descriptor.with_suffix('.log')))
        if descriptor.exists():
            saved = json.loads(descriptor.read_text(encoding='utf-8'))
            if saved.get('pid') == process.pid:
                return saved
        time.sleep(.1)
    raise RuntimeError('本地看板服务尚未就绪，请稍后重新打开。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    token = secrets.token_urlsafe(32)
    server = make_server(root, token)
    import os
    data = {'root': str(root), 'origin': f'http://127.0.0.1:{server.server_port}',
            'token': token, 'pid': os.getpid(), 'version': version()}
    path = state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)
    server.serve_forever()
