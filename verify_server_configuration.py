"""Exercise the finals reverse-proxy configuration with isolated test data."""
from http.client import HTTPConnection
from pathlib import Path
import os
import re
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from verify_clean_launch import FILES


def main():
    root = Path(__file__).resolve().parent
    host = 'review.example.test'
    password = 'test-only-credential-1234'
    env = {k: v for k, v in os.environ.items() if not k.startswith('LJ_') and k != 'PORT'}
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        platform_port = listener.getsockname()[1]
    env['PORT'] = str(platform_port)
    env.update(PYTHONIOENCODING='utf-8', LJ_PUBLIC_HOSTS=host, LJ_ADMIN_CODE=password, LJ_DB=str(Path('data') / 'review.sqlite'))
    with TemporaryDirectory(prefix='linjing-public-test-') as tmp:
        folder = Path(tmp)
        for name in FILES:
            dest = folder / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, dest)
        process = subprocess.Popen([sys.executable, '-B', 'run_pilot.py', '--host', '0.0.0.0'], cwd=folder,
                                   env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding='utf-8')
        try:
            lines = [process.stdout.readline().strip() for _ in range(3)]
            port = int(re.search(r'127\.0\.0\.1:(\d+)', lines[1]).group(1))
            assert port == platform_port
            assert password not in ''.join(lines)

            def request(method, path, body=None, cookie=None, hostname=host, origin=None):
                headers = {'Host': hostname}
                if body is not None:
                    body = urlencode(body)
                    headers['Content-Type'] = 'application/x-www-form-urlencoded'
                    headers['Origin'] = origin or 'https://' + hostname
                if cookie:
                    headers['Cookie'] = cookie
                conn = HTTPConnection('127.0.0.1', port, timeout=5)
                try:
                    conn.request(method, path, body, headers)
                    res = conn.getresponse()
                    return res.status, res.getheader('Set-Cookie'), res.read().decode('utf-8')
                finally:
                    conn.close()

            assert request('GET', '/', hostname='unapproved.example.test')[0] == 404
            assert request('GET', '/healthz') == (200, None, 'ok\n')
            assert request('HEAD', '/healthz') == (200, None, '')
            assert request('GET', '/healthz', hostname='unapproved.example.test')[0] == 404
            assert (folder/'data/review.sqlite').exists()
            status, _, html = request('GET', '/')
            assert status == 200 and '当前结果 · 3 处' in html
            token = re.search(r'name="token" value="([^"]+)"', html).group(1)
            fields = {'token': token, 'code': password, 'radius': 3000}
            assert request('POST', '/login', fields, origin='https://other.example.test')[0] == 403
            assert request('POST', '/login', fields, origin='http://' + host)[0] == 403
            st, ca, _ = request('POST', '/login', fields)
            assert st == 303 and '; Secure' in ca and '; HttpOnly' in ca
            st, cb, _ = request('POST', '/login', fields)
            assert st == 303 and ca != cb
            ca, cb = ca.split(';', 1)[0], cb.split(';', 1)[0]
            for cookie in (ca, cb):
                assert '优先核验队列' in request('GET', '/', cookie=cookie)[2]
            assert request('POST', '/logout', {'token': token}, cookie=ca)[0] == 303
            assert '优先核验队列' not in request('GET', '/', cookie=ca)[2]
            assert '优先核验队列' in request('GET', '/', cookie=cb)[2]
            print('通过：平台 PORT、域名白名单、外站表单拒绝、管理员口令不写日志、独立会话、安全 Cookie。')
        finally:
            process.terminate()
            process.wait(timeout=5)

        override = subprocess.run([sys.executable, '-B', 'run_pilot.py', '--port', 'invalid'],
                                  cwd=folder, env=env, capture_output=True)
        assert override.returncode != 0
        invalid_env = dict(env, PORT='invalid')
        invalid = subprocess.run([sys.executable, '-B', 'run_pilot.py', '--host', '0.0.0.0'],
                                 cwd=folder, env=invalid_env, capture_output=True)
        assert invalid.returncode != 0
        # Simulated credentials only, no network and no real map config.
        check_env = dict(env, LJ_AMAP_JS_KEY='test-js-key-123456', LJ_AMAP_SECURITY_CODE='test-security-123456',
                         LJ_AMAP_WEB_KEY='test-web-key-123456')
        result = subprocess.run([sys.executable, '-B', '-c',
                                 "from map_config import load_config; assert len(load_config()) == 3"],
                                cwd=folder, env=check_env, capture_output=True)
        assert result.returncode == 0
        print('通过：环境变量地图配置读取；未请求真实地图接口。')


if __name__ == '__main__':
    main()
