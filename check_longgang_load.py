"""Local-only Longgang HTTP checks. No real model calls or persistent writes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import os
import statistics
import json
import re
from html import unescape
from urllib.parse import parse_qsl, urlsplit
from pathlib import Path
import sqlite3
from threading import Thread, Event
from time import perf_counter
from unittest.mock import patch
from urllib.parse import urlencode
import demo_web as web


def check(server):
    def request(path, fields=None):
        start = perf_counter()
        with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=20)) as client:
            client.request('POST' if fields else 'GET', path, urlencode(fields) if fields else None)
            response = client.getresponse()
            html = response.read().decode()
            assert response.status == 200, (path, response.status)
            if path == '/?view=statistics':
                for n in (133,334,558,661):
                    assert '>%d 个<small>小区' % n in html
            elif 'homes' in path:
                assert '一句话找小区' in html
            else:
                assert '中海康城' in html
            return perf_counter()-start, html

    paths = ['/', '/?view=homes', '/?view=statistics'] * 20
    with ThreadPoolExecutor(max_workers=10) as pool:
        runs = []
        for _ in range(3):
            start = perf_counter()
            times = sorted(t for t,_ in pool.map(request, paths))
            runs.append(perf_counter()-start)
            print('60 requests, 10 workers: %.2fs p95 %.3fs max %.3fs' %
                  (runs[-1], times[56], times[-1]))
        print("Median %.2fs" % statistics.median(runs))


        assert len(server.public_pages) == 3
        with server.app_lock:
            server.db.execute("UPDATE places SET name='缓存复核' WHERE name='中海康城花园'")
            server.db.commit()
        assert '缓存复核' in request('/')[1]
        request('/?view=homes&q=test')
        assert len(server.public_pages) == 3

        entered, release = Event(), Event()

        def model(question, key):
            entered.set()
            assert release.wait(8)
            raise TimeoutError()

        def ask(question='1公里内有银行'):
            return request('/natural-homes', dict(token='test', question=question, parser='deepseek'))[1]

        with patch.object(web, 'parse_deepseek', side_effect=model) as mock:
            pending = pool.submit(ask)
            try:
                assert entered.wait(5)
                assert '已用本地规则解析' in ask()
                price = ask('历史参考价5万到6万')
                assert 'price_min=50000' in price and 'price_max=60000' in price
                request('/?view=statistics')
            finally:
                release.set()
            assert 'bank_radius=1000' in pending.result()
            assert '探索周边」选择中心' in ask('请帮我找中海康城附近的小区')
            assert mock.call_count == 1
            for _ in range(9):
                assert '确认并查找' in ask()
            assert '次数已用完' in ask('生活方便')
            assert mock.call_count == 10
            server.model_calls[0] -= 61
            assert '确认并查找' not in ask('生活方便')
            assert mock.call_count == 11
        evidence = Path(__file__).with_name('docs') / 'model28.jsonl'
        cases = evidence.read_text('utf8').splitlines()
        assert len(cases) == 28
        for line in cases:
            number, question, expected, observed, online = json.loads(line)
            server.model_calls.clear()
            with patch.object(web, 'parse_deepseek', return_value=observed,
                              side_effect=None if online else ValueError()):
                page = ask(question)
            link = re.search(r'href="([^"]+#home-results)">确认并查找', page)
            result = None
            if link:
                pairs = parse_qsl(urlsplit(unescape(link[1])).query)
                result = {k: v if k == 'q' else int(v) for k, v in pairs if k != 'view'}
            assert result == expected, (number, expected, result)
        print('PASS 28 recorded UI outcomes replayed through HTTP')
        print('PASS slow model, busy, timeout, clarification, rolling quota and recovery')


def main():
    with closing(sqlite3.connect(':memory:', check_same_thread=False)) as db:
        with closing(sqlite3.connect(Path('data/preview-longgang.sqlite').resolve().as_uri()+'?mode=ro', uri=True)) as src:
            src.backup(db)
        db.row_factory = sqlite3.Row
        with web.LocalDemoServer(('127.0.0.1',0), web.DemoHandler) as server:
            server.db, server.pilot = db, True
            server.public_hosts, server.public_mode, server.trust_proxy = set(), False, False
            server.map_config, server.osm_future, server.osm_auto = None, None, False
            server.admin_sessions, server.messages, server.token = {}, {}, 'test'
            with patch.dict(os.environ, LJ_NATURAL_SEARCH='1', LJ_DEEPSEEK_API_KEY='mock'), patch.object(server,'service_actions'):
                thread = Thread(target=server.serve_forever)
                thread.start()
                try:
                    check(server)
                finally:
                    server.shutdown()
                    thread.join()


if __name__ == '__main__':
    main()
