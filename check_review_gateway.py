"""Smoke-test Docker COPY inputs and a proxy-style anonymous AI query offline."""
from contextlib import closing
from html import unescape
from http.client import HTTPConnection
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode


ROOT = Path(__file__).resolve().parent
ORIGIN = 'https://linjing-collect.app.workbuddy.host'


def test_gateway(port, local_only=False):
    def request(path, fields=None, origin=ORIGIN, expected=200):
        headers = {'Host': '127.0.0.1'}
        if fields:
            headers.update({'Origin': origin, 'Content-Type': 'application/x-www-form-urlencoded'})
        with closing(HTTPConnection('127.0.0.1', port, timeout=10)) as client:
            client.request('POST' if fields else 'GET', path, urlencode(fields) if fields else None, headers)
            response = client.getresponse()
            body = response.read().decode()
            assert response.status == expected, (path, response.status)
            return body

    request('/healthz')
    page = request('/?view=homes')
    assert ('用 DeepSeek 解析' in page) != local_only and '全部 <strong>753</strong>' in page
    token = re.search(r'name="token" value="([^"]+)"', page)[1]
    fields = dict(token=token, parser='deepseek', question='1公里内有银行，3公里内有ATM，参考价不超过5万')
    request('/natural-homes', fields, origin='https://other.example.test', expected=403)
    request('/natural-homes', dict(fields, token='invalid'), expected=403)
    for parser, phrase in [('deepseek', '已用本地规则解析 ·' if local_only else 'DeepSeek 解析 ·'), ('local', '本地规则解析 ·')]:
        result = request('/natural-homes', dict(fields, parser=parser))
        assert phrase in result
        link = re.search(r'href="([^"]+)#home-results">确认并查找', result)[1]
        assert '找到 <strong>33</strong>' in request(unescape(link))
    assert '确认并查找' not in request('/?view=homes')


def test_relay(port, password, hosted_phase=0):
    import json
    import time
    from concurrent.futures import ThreadPoolExecutor
    from urllib.error import HTTPError
    from urllib.request import BaseHandler
    from unittest.mock import patch
    import review_operator as operator

    class Loopback(BaseHandler):
        handler_order = 100

        def https_open(self, req):
            from urllib.request import AbstractHTTPHandler
            from urllib.parse import urlsplit
            assert req.host == urlsplit(ORIGIN).netloc
            assert b'private-model-sentinel' not in (req.data or b'')
            req.add_unredirected_header('Host', '127.0.0.1')
            handler = AbstractHTTPHandler()
            handler.parent = self.parent
            return handler.do_open(lambda host, **kw: HTTPConnection('127.0.0.1', port, **kw), req)

    admin, visitor = operator.Session(), operator.Session()
    for client in [admin, visitor]:
        client.opener.add_handler(Loopback())
    admin.login(ORIGIN + '/', password)
    if hosted_phase:
        test_hosted(admin, visitor, password, hosted_phase)
        return
    visitor.token = admin.token
    for client in [visitor, admin]:
        client.token = admin.token if client is visitor else 'invalid'
        try:
            client.exchange(action='poll')
            raise AssertionError('missing relay authentication')
        except HTTPError as exc:
            assert exc.code == 403
    admin.token = visitor.token
    query = '1公里内有银行，3公里内有ATM，参考价不超过5万'
    fields = dict(parser='deepseek', question=query)
    homes = ORIGIN + '/?view=homes'
    assert '用 DeepSeek 解析' not in visitor.send(homes)
    with ThreadPoolExecutor(1) as pool, patch.object(operator, 'parse_deepseek',
            return_value=dict(bank_radius=1000, atm_radius=3000, price_max=50000)) as model:
        task = pool.submit(operator.service_once, admin, 'private-model-sentinel')
        for _ in range(30):
            if '经演示者电脑' in visitor.send(homes):
                break
            time.sleep(.05)
        else:
            task.result()
            raise AssertionError('relay text missing')
        assert not admin.exchange(action='complete', ticket='stale', result='{}')['accepted']
        result = visitor.send(ORIGIN + '/natural-homes', fields)
        assert task.result()
        model.assert_called_once_with(query, 'private-model-sentinel')
        assert 'DeepSeek 解析 ·' in result
        link = re.search(r'href="([^"]+)#home-results">确认并查找', result)[1]
        assert '找到 <strong>33</strong>' in visitor.send(ORIGIN + unescape(link))
    assert '用 DeepSeek 解析' not in visitor.send(homes)
    assert '已用本地规则解析' in visitor.send(ORIGIN + '/natural-homes', fields)
    admin.send(ORIGIN + '/logout', dict(radius=3000))
    print('PASS relay login, private key isolation, consent, stale ticket, query and offline fallback')


def test_hosted(admin, visitor, password, phase):
    from provision_review_key import configure, seal
    from urllib.error import HTTPError
    visitor.token = admin.token
    homes = ORIGIN + '/?view=homes'
    def denied(session, action, code, packet=''):
        try:
            configure(session, action, packet)
        except HTTPError as exc:
            assert exc.code == code
            return
        raise AssertionError('unexpected access')
    denied(visitor, 'diagnostics', 403)
    info = configure(admin, 'diagnostics')
    assert info['aes_gcm'] and info['models_http'] == 401 and info['volume_free_bytes'] > 0
    if phase == -1:
        assert not info['hosted_enabled']
        denied(admin, 'install', 400, seal(password, 'sk-private-model-sentinel'))
        assert '用 DeepSeek 解析' not in visitor.send(homes)
        print('PASS admin-only diagnostics without credential storage')
        return
    assert info['hosted_enabled']
    denied(visitor, 'status', 403)
    denied(visitor, 'remove', 403)
    fields = dict(parser='deepseek', question='1公里内有银行，3公里内有ATM，参考价不超过5万')
    if phase == 1:
        assert '用 DeepSeek 解析' not in visitor.send(homes)
        packet = seal(password, 'sk-private-model-sentinel')
        denied(admin, 'install', 400, packet[:-4] + 'AAAA')
        assert configure(admin, 'install', packet) == dict(configured=True, remaining=100)
    elif phase == 2:
        assert configure(admin, 'status') == dict(configured=True, remaining=99)
    if phase < 3:
        admin.send(ORIGIN + '/logout', dict(radius=3000))
        assert '网站会将这句话' in visitor.send(homes)
        page = visitor.send(ORIGIN + '/natural-homes', fields)
        assert 'DeepSeek 解析 ·' in page and 'private-model-sentinel' not in page
        link = re.search(r'href="([^"]+)#home-results">确认并查找', page)[1]
        assert '找到 <strong>33</strong>' in visitor.send(ORIGIN + unescape(link))
    else:
        assert configure(admin, 'status')['remaining'] == 98
        assert not configure(admin, 'remove')['configured']
        assert '用 DeepSeek 解析' not in visitor.send(homes)
        assert '已用本地规则解析' in visitor.send(ORIGIN + '/natural-homes', fields)
    print('PASS hosted credential phase', phase)


def main(guarded=False, hosted=False):
    rules = (ROOT / '.dockerignore').read_text().splitlines()
    assert rules[0] == '**'
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for line in (ROOT / 'Dockerfile').read_text().splitlines():
            if line.startswith('COPY '):
                for name in line.split()[1:-1]:
                    assert '!' + name in rules, name
                    dest = folder / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / name, dest)
        source = ROOT / 'data/preview-longgang.sqlite'
        target = folder / 'district.sqlite'
        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as db:
            with closing(sqlite3.connect(str(target))) as copy:
                db.backup(copy)
        env = {k:v for k,v in os.environ.items() if not k.startswith(('LJ_', 'DEEPSEEK_', 'PYTHON'))}
        env.update(LJ_DB=str(target), LJ_PUBLIC_HOSTS=ORIGIN.split('//')[1], LJ_TRUST_PROXY='1',
                   LJ_ADMIN_CODE=secrets.token_urlsafe(24), LJ_NATURAL_SEARCH='1',
                   LJ_DEEPSEEK_API_KEY='offline-test', PORT='0', PYTHONIOENCODING='utf-8')
        # Only the external model is stubbed. Bind to loopback even in proxy mode.
        script = ("import demo_web, run_pilot; demo_web.parse_deepseek = lambda q,k: "
                  "dict(bank_radius=1000, atm_radius=3000, price_max=50000); run_pilot.main()")
        if guarded:
            import socket
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                env['PORT'] = str(sock.getsockname()[1])
            for name in ('backup_linjing.py', 'start_longgang_review.py'):
                shutil.copyfile(ROOT / name, folder / name)
            script = ("import os, pathlib, demo_web, start_longgang_review as app; "
                      "app.DATABASE = pathlib.Path(os.environ['LJ_DB']); "
                      "app.start_server = lambda db,port,host,**kw: demo_web.start_server(db,port=port,**kw); "
                      "app.main()")
            env.pop('LJ_NATURAL_SEARCH')
            env['LJ_REVIEW_RELAY'] = '1'
        if hosted:
            env.update(LJ_HOSTED_KEY='1', LJ_REVIEW_RELAY='0')
            shutil.copyfile(ROOT / 'hosted_key.py', folder / 'hosted_key.py')
            script = script.replace('app.main()', (
                "import hosted_key; hosted_key.model_endpoint_status = lambda: 401; "
                "demo_web.parse_deepseek = lambda q,k: dict(bank_radius=1000, atm_radius=3000, price_max=50000) "
                "if k=='sk-private-model-sentinel' else {}; app.main()"))
        for phase in ([-1, 1, 2, 3] if hosted else [1]):
            if hosted:
                env['LJ_HOSTED_KEY'] = 'probe' if phase == -1 else '1'
            with subprocess.Popen([sys.executable, '-B', '-c', script], cwd=folder, env=env,
                                  stdout=subprocess.PIPE, encoding='utf-8') as proc:
                try:
                    first = proc.stdout.readline()
                    if guarded:
                        assert 'sha256' in first and 'integrity' in first
                    else:
                        assert '龙岗区交接库' in first
                    port = int(re.search(r'127\.0\.0\.1:(\d+)', proc.stdout.readline())[1])
                    if hosted:
                        test_relay(port, env['LJ_ADMIN_CODE'], phase)
                    else:
                        test_gateway(port, guarded)
                    if guarded and not hosted:
                        test_relay(port, env['LJ_ADMIN_CODE'])
                finally:
                    proc.terminate()
                    proc.wait(timeout=10)
                    assert 'private-model-sentinel' not in proc.stdout.read()
            if phase == -1:
                assert not (folder / '.review-private').exists()
            if hosted:
                for f in folder.rglob('*.sqlite'):
                    assert b'private-model-sentinel' not in f.read_bytes()
        if hosted:
            return
    print('PASS proxy origin, CSRF, 33 results:', 'guarded local only' if guarded else 'model stub')


if __name__ == '__main__':
    main()
    main(guarded=True)
    if '--hosted' in sys.argv:
        main(guarded=True, hosted=True)
