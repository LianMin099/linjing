"""Verify and measure the exploration page using a disposable in-memory copy."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
from statistics import median
import sys
from threading import Thread
from time import perf_counter
from urllib.parse import urlencode


def timing(samples):
    runs = sorted(samples)
    return {'p50_ms': round(median(runs), 2),
            'p95_ms': round(runs[round((len(runs) - 1) * .95)], 2)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tree', type=Path, default=Path(__file__).parent)
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--baseline', action='store_true')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.tree.resolve()))
    from demo_web import DemoHandler, LocalDemoServer, pilot_page, pilot_filters
    from linjing_db import nearby_banks

    class Handler(DemoHandler):
        def log_message(self, *args):
            pass

    class Server(LocalDemoServer):
        def service_actions(self):
            # Do not start data collection jobs in the measurement fixture.
            pass

    with closing(sqlite3.connect(':memory:', check_same_thread=False)) as db:
        with closing(sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True)) as source:
            source.backup(db)
        db.row_factory = sqlite3.Row
        names = ['中海康城花园', '中海康城花园二期', '奥林华府']
        ids = [
            db.execute("SELECT id FROM places WHERE name=? AND kind='community' ORDER BY id LIMIT 1",
                       (name,)).fetchone()[0]
            for name in names
        ]
        urls = ['/?' + urlencode(dict(community=i, radius=3000, kind='all')) for i in ids]

        with Server(('127.0.0.1', 0), Handler) as server:
            server.db = db
            server.pilot = True
            server.public_hosts = set()
            server.public_mode = server.trust_proxy = False
            server.token = 'performance-fixture-only'
            server.messages = {}
            server.admin_sessions = {}
            server.map_config = {'js_key': 'test-js', 'web_key': 'test-web'}
            loop = Thread(target=server.serve_forever)
            loop.start()
            try:
                def get(url, encoding=None, method='GET'):
                    headers = {} if encoding is None else {'Accept-Encoding': encoding}
                    start = perf_counter()
                    with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=12)) as client:
                        client.request(method, url, headers=headers)
                        with client.getresponse() as response:
                            body = response.read()
                            elapsed = (perf_counter() - start) * 1000
                            return elapsed, response.status, response.headers, body

                if not args.baseline:
                    path = urls[0]
                    _, status, headers, plain = get(path)
                    assert status == 200 and headers['Content-Encoding'] is None
                    assert headers['Vary'] == 'Accept-Encoding'
                    _, status, headers, compressed = get(path, 'br, GZip;q=0.8')
                    assert status == 200 and headers['Content-Encoding'] == 'gzip'
                    assert headers['Vary'] == 'Accept-Encoding'
                    assert headers['Cache-Control'] == 'no-store'
                    assert int(headers['Content-Length']) == len(compressed)
                    assert gzip.decompress(compressed) == plain
                    for encoding in ('br', 'gzip;q=0', 'gzip;q=broken'):
                        _, _, headers, body = get(path, encoding)
                        assert headers['Content-Encoding'] is None and body == plain
                    for code, expected in [('GET', b'ok\n'), ('HEAD', b'')]:
                        _, status, headers, body = get('/healthz', 'gzip', method=code)
                        assert status == 200 and headers['Content-Encoding'] is None and body == expected
                    # A second render must see changes in the current request's community rows.
                    bank = next(r for r in nearby_banks(db, ids[0], 3000) if r['kind'] == 'bank')
                    from linjing_db import nearby_communities
                    target = next(r for r in nearby_communities(db, bank['id'], 3000)
                                  if r['id'] != ids[0])
                    with db:
                        db.execute('UPDATE places SET name=? WHERE id=?',
                                   ('性能核验专用小区', target['id']))
                    _, _, _, changed = get(path)
                    assert '性能核验专用小区'.encode() in changed.split(b'class="reverse-homes"', 1)[1]
                    with db:
                        db.execute('UPDATE places SET name=? WHERE id=?',
                                   (target['name'], target['id']))

                report = {}
                for mode in [None, 'gzip']:
                    series = {}
                    for ident, name, url in zip(ids, names, urls):
                        get(url, mode)
                        runs = [get(url, mode) for _ in range(24)]
                        assert all(row[1] == 200 for row in runs)
                        _, _, _, body = runs[-1]
                        series[name] = {**timing([row[0] for row in runs]), 'wire_bytes': len(body)}
                        if args.output and mode is None:
                            # Remove only the converter implementation for a byte-for-byte view comparison.
                            text = body.decode()
                            lo = text.index('      async function convertGpsList')
                            hi = text.index("      status.textContent = '正在准备地图位置…';", lo)
                            series[name]['view_sha256'] = hashlib.sha256((text[:lo] + text[hi:]).encode()).hexdigest()
                    with ThreadPoolExecutor(4) as clients:
                        runs = list(clients.map(lambda i: get(urls[i % 3], mode), range(48)))
                    assert all(row[1] == 200 for row in runs)
                    series['4_concurrent_48'] = timing([row[0] for row in runs])
                    report[mode or 'identity'] = series
            finally:
                server.shutdown()
                loop.join()
        data = json.dumps(report, ensure_ascii=False, indent=2)
        if args.output:
            args.output.write_text(data, encoding='utf-8')
        print(data)


if __name__ == '__main__':
    main()
