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
ORIGIN = 'https://review.example.test'


def test_gateway(port):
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
    assert '用 DeepSeek 解析' in page and '全部 <strong>753</strong>' in page
    token = re.search(r'name="token" value="([^"]+)"', page)[1]
    fields = dict(token=token, parser='deepseek', question='1公里内有银行，3公里内有ATM，参考价不超过5万')
    request('/natural-homes', fields, origin='https://other.example.test', expected=403)
    request('/natural-homes', dict(fields, token='invalid'), expected=403)
    for parser, phrase in [('deepseek', 'DeepSeek 解析 ·'), ('local', '本地规则解析 ·')]:
        result = request('/natural-homes', dict(fields, parser=parser))
        assert phrase in result
        link = re.search(r'href="([^"]+)#home-results">确认并查找', result)[1]
        assert '找到 <strong>33</strong>' in request(unescape(link))
    assert '确认并查找' not in request('/?view=homes')


def main():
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
        env.update(LJ_DB=str(target), LJ_PUBLIC_HOSTS='review.example.test', LJ_TRUST_PROXY='1',
                   LJ_ADMIN_CODE=secrets.token_urlsafe(24), LJ_NATURAL_SEARCH='1',
                   LJ_DEEPSEEK_API_KEY='offline-test', PORT='0', PYTHONIOENCODING='utf-8')
        # Only the external model is stubbed. Bind to loopback even in proxy mode.
        script = ("import demo_web, run_pilot; demo_web.parse_deepseek = lambda q,k: "
                  "dict(bank_radius=1000, atm_radius=3000, price_max=50000); run_pilot.main()")
        with subprocess.Popen([sys.executable, '-B', '-c', script], cwd=folder, env=env,
                              stdout=subprocess.PIPE, encoding='utf-8') as proc:
            try:
                assert '龙岗区交接库' in proc.stdout.readline()
                port = int(re.search(r'127\.0\.0\.1:(\d+)', proc.stdout.readline())[1])
                test_gateway(port)
            finally:
                proc.terminate()
                proc.wait(timeout=10)
    print('PASS clean COPY layout, proxy origin, CSRF, anonymous model stub and local filters: 33')


if __name__ == '__main__':
    main()
