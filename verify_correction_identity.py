"""Exercise full-data correction selection and approval using an in-memory copy."""
import argparse
from collections import Counter
from contextlib import closing
from html.parser import HTMLParser
from http.client import HTTPConnection
from pathlib import Path
import sqlite3
import sys
from threading import Thread
from urllib.parse import urlencode


class NearbyCards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        target = dict(attrs).get('data-feedback-target')
        if tag == 'button' and target:
            self.ids.append(int(target))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--tree', type=Path, default=Path(__file__).parent)
    args = parser.parse_args()
    sys.path.insert(0, str(args.tree.resolve()))
    from demo_web import (DemoHandler, LocalDemoServer, feedback_alternate_positions,
                          feedback_place_description)
    from linjing_db import nearby_banks

    class Handler(DemoHandler):
        def log_message(self, *args):
            pass

    class Server(LocalDemoServer):
        def service_actions(self):
            pass

    with closing(sqlite3.connect(':memory:', check_same_thread=False)) as db:
        with closing(sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True)) as original:
            original.backup(db)
        db.row_factory = sqlite3.Row
        with Server(('127.0.0.1', 0), Handler) as server:
            server.db = db
            server.pilot = True
            server.public_mode = server.trust_proxy = False
            server.public_hosts = set()
            server.admin_sessions = {}
            server.messages = {}
            server.token = 'test-form-token'
            server.admin_code = 'test-only-code'
            server.map_config = None
            loop = Thread(target=server.serve_forever)
            loop.start()
            try:
                def request(path, fields=None, cookie=None):
                    headers = {'Cookie': cookie} if cookie else {}
                    payload = None
                    if fields is not None:
                        headers['Content-Type'] = 'application/x-www-form-urlencoded'
                        payload = urlencode(fields, doseq=True)
                    with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=5)) as client:
                        client.request('GET' if fields is None else 'POST', path, payload, headers)
                        with client.getresponse() as response:
                            return response.status, response.headers, response.read().decode()

                communities = db.execute("SELECT * FROM places WHERE kind='community'").fetchall()
                places = db.execute("SELECT * FROM places WHERE kind IN ('bank', 'atm')").fetchall()
                assert len(communities) == 753 and len(places) == 70
                empty_home = None
                for home in communities:
                    rows = nearby_banks(db, home['id'], 3000)
                    if not rows:
                        empty_home = home
                    assert all(place['distance_m'] <= 3000 for place in rows)
                    alternatives = feedback_alternate_positions(home, communities, rows)
                    descriptions = [feedback_place_description(home, place, alternatives.get(place['id'], ''))
                                    for place in rows]
                    assert len(descriptions) == len(set(descriptions)), home['name']
                assert empty_home is not None
                status, _, html = request('/?' + urlencode(dict(view='feedback', community=empty_home['id'])))
                assert status == 200 and '这个小区 3 公里内没有已收录网点。' in html
                assert '前往探索周边地图' in html
                sample = next(home for home in communities if home['name'] == '奥林华府')
                rows = nearby_banks(db, sample['id'], 3000)
                for page in range(1, (len(rows) + 9) // 10 + 1):
                    status, _, html = request('/?' + urlencode(dict(
                        view='feedback', community=sample['id'], bank_page=page)))
                    assert status == 200
                    cards = NearbyCards()
                    cards.feed(html)
                    assert cards.ids == [place['id'] for place in rows[(page - 1) * 10:page * 10]]
                    assert 'id="address-place"' not in html and 'id="closure-place"' not in html
                    picker = html.split('class="feedback-community-form"', 1)[1].split('</form>', 1)[0]
                    assert '<select' not in picker and 'id="feedback-community-query"' in picker
                    assert 'name="community" value="{}"'.format(sample['id']) in picker
                    assert html.count('id="feedback-nearby-results"') == 1
                    results = html.split('id="feedback-nearby-results"', 1)[1]
                    assert '第二步：选择具体网点' in results and 'data-feedback-target=' in results
                    assert '前往探索周边地图' in html
                names = [place for place in rows if place['name'] == '中国工商银行']
                assert len(names) == 2
                assert feedback_place_description(sample, names[0]) != feedback_place_description(sample, names[1])
                counts = Counter(p['name'] for p in places)
                duplicates = [p for p in places if counts[p['name']] > 1]
                assert sum(n > 1 for n in counts.values()) == 12 and len(duplicates) == 43
                _, headers, _ = request('/login', {'token': server.token, 'code': server.admin_code})
                cookie = headers['Set-Cookie'].split(';')[0]
                fields = dict(token=server.token, address='隔离验证新地址', reason='仅供隔离回归验证')
                existing = db.execute('SELECT COUNT(*) FROM corrections').fetchone()[0]
                for bad in ('', '999999999999999999', [str(duplicates[0]['id']), str(duplicates[1]['id'])]):
                    assert request('/correction', dict(fields, place_id=bad))[0] == 400
                assert db.execute('SELECT COUNT(*) FROM corrections').fetchone()[0] == existing

                def snapshot():
                    return {r['id']: tuple(r) for r in db.execute(
                        'SELECT id,address,version,updated_at FROM places')}

                before = snapshot()
                target = names[1]['id']
                assert request('/facility-feedback', dict(
                    token=server.token, view='feedback', community=sample['id'], place_id=target,
                    feedback_kind='closure', description='仅供隔离回归验证'))[0] == 303
                row = db.execute('SELECT place_id,status FROM facility_feedback ORDER BY id DESC LIMIT 1').fetchone()
                assert row['place_id'] == target and row['status'] == 'pending' and snapshot() == before

                for place in duplicates:
                    before = snapshot()
                    target = place['id']
                    address = '隔离验证地址 {}'.format(target)
                    status, _, _ = request('/correction', dict(fields, place_id=target, address=address))
                    assert status == 303 and snapshot() == before
                    row = db.execute(
                        'SELECT id,place_id,status FROM corrections ORDER BY id DESC LIMIT 1').fetchone()
                    assert row['place_id'] == target and row['status'] == 'pending'
                    assert request('/review', dict(token=server.token, id=row['id'], decision='approve'), cookie)[0] == 303
                    after = snapshot()
                    assert [i for i in before if before[i] != after[i]] == [target]
                    assert after[target][1] == address and after[target][2] == before[target][2] + 1
                print('PASS 753 nearby lists, 12 duplicate groups, 43 individual approvals, closure, and invalid IDs')
            finally:
                server.shutdown()
                loop.join()


if __name__ == '__main__':
    main()
