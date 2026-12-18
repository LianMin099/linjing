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


def check_mode(trust_proxy):
    root = Path(__file__).resolve().parent
    host = 'review.example.test'
    password = 'test-only-credential-1234'
    env = {k: v for k, v in os.environ.items() if not k.startswith('LJ_') and k != 'PORT'}
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        platform_port = listener.getsockname()[1]
    env['PORT'] = str(platform_port)
    env['LJ_TRUST_PROXY'] = '1' if trust_proxy else '0'
    env.update(PYTHONIOENCODING='utf-8', LJ_PUBLIC_HOSTS=host, LJ_ADMIN_CODE=password, LJ_DB=str(Path('data') / 'review.sqlite'))
    with TemporaryDirectory(prefix='linjing-public-test-') as tmp:
        folder = Path(tmp)
        for name in FILES:
            dest = folder / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, dest)
        # Stub only provider I/O; the real HTTP handler and map-config checks run.
        env.update(LJ_AMAP_JS_KEY='test-js-key-123456', LJ_AMAP_SECURITY_CODE='test-security-123456',
                   LJ_AMAP_WEB_KEY='test-web-key-123456')
        starter = ('import demo_web, run_pilot; '
                   'demo_web.proxy_response = lambda path, config: (b"mock-map", "text/plain"); '
                   'import collect_osm; collect_osm.fetch = lambda school,target=None: collect_osm.to_dataset({"elements":[{"type":"node","id":99999999,"lon":target["longitude"] if target else school["longitude"],"lat":target["latitude"] if target else school["latitude"],"tags":{"amenity":"bank","name":"Synthetic test bank"}}]},school,target); '
                   'run_pilot.main()')
        process = subprocess.Popen([sys.executable, '-B', '-c', starter, '--host', '0.0.0.0'], cwd=folder,
                                   env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding='utf-8')
        try:
            lines = [process.stdout.readline().strip() for _ in range(3)]
            port = int(re.search(r'127\.0\.0\.1:(\d+)', lines[1]).group(1))
            assert port == platform_port
            assert password not in ''.join(lines)

            gateway_host = '127.0.0.1' if trust_proxy else host

            def request(method, path, body=None, cookie=None, hostname=gateway_host, origin=None, referer=None, forwarded=None):
                headers = {'Host': hostname}
                if referer is not None:
                    headers['Referer'] = referer
                if forwarded is not None:
                    headers['X-Forwarded-Host'] = forwarded
                    headers['X-Forwarded-Proto'] = 'https'
                if body is not None:
                    body = urlencode(body)
                    headers['Content-Type'] = 'application/x-www-form-urlencoded'
                    headers['Origin'] = origin if origin is not None else 'https://' + host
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
            assert request('GET', '/', hostname='127.0.0.1')[0] == (200 if trust_proxy else 404)
            assert request('GET', '/', hostname='localhost')[0] == (200 if trust_proxy else 404)
            assert request('GET', '/', hostname='unapproved.example.test', forwarded=host)[0] == 404
            path = '/_AMapService/v3/place/around'
            assert request('GET', path, referer='https://' + host + '/?radius=3000') == (200, None, 'mock-map')
            for bad in ('http://' + host + '/', 'https://other.example.test/', 'https://127.0.0.1/', '', 'http://[broken'):
                assert request('GET', path, referer=bad, forwarded=host)[0] == 403
            assert request('GET', path)[0] == 403
            assert request('GET', '/healthz') == (200, None, 'ok\n')
            assert request('HEAD', '/healthz') == (200, None, '')
            assert request('GET', '/healthz', hostname='unapproved.example.test')[0] == 404
            assert (folder/'data/review.sqlite').exists()
            status, _, html = request('GET', '/')
            assert status == 200 and '当前结果 · 3 处' in html
            assert 'id="map-layer"' in html and 'id="map-box"' in html and 'new AMap.InfoWindow' in html
            assert 'AMap.MouseTool' in html and '仅小区' in html
            token = re.search(r'name="token" value="([^"]+)"', html).group(1)
            for view in ('dashboard','places','jobs','candidates','queue','reviews','inbox'):
                page = request('GET','/?view='+view)[2]
                assert 'name="code"' in page and 'action="/candidate"' not in page and 'id="live-map"' not in page
            for view in ('feedback','homes'):
                page = request('GET','/?view='+view)[2]
                assert 'id="live-map"' not in page and 'name="code"' not in page
            fields = {'token': token, 'code': password, 'radius': 3000}
            assert request('POST', '/login', fields, origin='https://other.example.test')[0] == 403
            assert request('POST', '/login', fields, origin='http://' + host)[0] == 403
            assert request('POST', '/login', fields, origin='https://127.0.0.1')[0] == 403
            assert request('POST', '/login', fields, origin='')[0] == 403
            assert request('POST', '/login', fields, origin='https://other.example.test', forwarded=host)[0] == 403
            st, ca, _ = request('POST', '/login', fields)
            assert st == 303 and '; Secure' in ca and '; HttpOnly' in ca
            st, cb, _ = request('POST', '/login', fields)
            assert st == 303 and ca != cb
            ca, cb = ca.split(';', 1)[0], cb.split(';', 1)[0]
            for view in ('dashboard','places','jobs','candidates','queue','reviews','inbox'):
                page = request('GET','/?view='+view,cookie=ca)[2]
                assert 'action="/logout"' in page and 'id="live-map"' not in page
                assert ('action="/collect-priority"' in page) == (view=='queue')
                assert ('action="/verify"' in page) == (view=='places')
                assert ('id="import-data"' in page) == (view=='jobs')
            for cookie in (ca, cb):
                assert '优先核验队列' in request('GET', '/?view=queue', cookie=cookie)[2]
            # Feedback stays out of places; visitors cannot review or start upstream jobs.
            from sqlite3 import connect
            from contextlib import closing
            with closing(connect(str(folder/'data/review.sqlite'))) as db:
                cid = db.execute("SELECT id FROM places WHERE kind='community' ORDER BY id LIMIT 1").fetchone()[0]
                bid = db.execute("SELECT id FROM places WHERE kind='bank' ORDER BY id LIMIT 1").fetchone()[0]
            feedback = {'token':token,'radius':3000,'community':cid,'kind':'all',
                        'feedback_kind':'missing','description':'测试新增网点线索'}
            assert request('POST','/facility-feedback',feedback)[0] == 200
            assert request('POST','/facility-feedback',feedback)[0] == 400
            assert request('POST','/facility-feedback',dict(feedback,feedback_kind='closure',place_id=bid))[0] == 200
            assert request('POST','/collect-priority',{'token':token})[0] == 403
            assert request('POST','/facility-review',{'token':token,'feedback_id':1,'decision':'resolved','resolution':'测试结论'})[0] == 403
            assert '测试新增网点线索' not in request('GET','/')[2]
            assert '测试新增网点线索' in request('GET','/?view=inbox',cookie=ca)[2]
            assert request('POST','/collect-priority',{'token':token,'radius':3000},cookie=ca)[0] == 200
            import time
            for _ in range(30):
                time.sleep(.1)
                request('GET','/',cookie=ca)
                with closing(connect(str(folder/'data/review.sqlite'))) as db:
                    job = db.execute("SELECT status,target_community_id,candidate_count FROM collection_jobs WHERE provider='osm'").fetchone()
                    if job and job[0]=='success': break
            assert job == ('success',cid,1), job
            with closing(connect(str(folder/'data/review.sqlite'))) as db:
                assert db.execute('SELECT COUNT(*) FROM places').fetchone()[0] == 9
            assert request('POST','/collect-priority',{'token':token},cookie=ca)[0] == 400
            assert request('POST','/facility-review',{'token':token,'feedback_id':1,'decision':'resolved','resolution':'测试已安排核对'},cookie=ca)[0] == 200
            assert request('POST', '/logout', {'token': token}, cookie=ca)[0] == 303
            assert '优先核验队列' not in request('GET', '/?view=queue', cookie=ca)[2]
            assert '优先核验队列' in request('GET', '/?view=queue', cookie=cb)[2]
            print('通过：访客补点/停业反馈、重复拦截、管理员权限、热点区域采集、候选暂存、全局限频与反馈处理（构造响应）。')
            print('通过：平台 PORT、域名白名单、外站表单拒绝、管理员口令不写日志、独立会话、安全 Cookie。')
        finally:
            process.terminate()
            process.wait(timeout=5)

        for bad_env in (dict(env, LJ_TRUST_PROXY='2'), dict(env, LJ_TRUST_PROXY='1', LJ_PUBLIC_HOSTS='')):
            invalid = subprocess.run([sys.executable, '-B', 'run_pilot.py', '--host', '0.0.0.0'],
                                     cwd=folder, env=bad_env, capture_output=True, timeout=10)
            assert invalid.returncode != 0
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


def main():
    check_mode(False)
    check_mode(True)
    print('PASS: direct HTTPS proxy and managed gateway Host rewrite; map proxy uses a stub, not real AMap.')


if __name__ == '__main__':
    main()
