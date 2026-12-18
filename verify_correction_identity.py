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


class AddressOptions(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.required = False
        self.current = None
        self.options = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'select' and attrs.get('id') == 'address-place':
            self.active = True
            self.required = 'required' in attrs and attrs.get('name') == 'place_id'
        if self.active and tag == 'option':
            self.current = attrs['value']
            assert self.current not in self.options
            self.options[self.current] = ''

    def handle_endtag(self, tag):
        if tag == 'option':
            self.current = None
        if tag == 'select':
            self.active = False

    def handle_data(self, text):
        if self.current is not None:
            self.options[self.current] += text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--tree', type=Path, default=Path(__file__).parent)
    args = parser.parse_args()
    sys.path.insert(0, str(args.tree.resolve()))
    from demo_web import DemoHandler, LocalDemoServer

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

                status, _, html = request('/?view=feedback')
                assert status == 200
                options = AddressOptions()
                options.feed(html)
                assert options.required and options.options.pop('') == '请选择银行网点或 ATM'
                places = db.execute("SELECT * FROM places WHERE kind IN ('bank', 'atm')").fetchall()
                assert len(places) == len(set(options.options.values())) == 70
                assert set(options.options) == {str(p['id']) for p in places}
                counts = Counter(p['name'] for p in places)
                duplicates = [p for p in places if counts[p['name']] > 1]
                assert sum(n > 1 for n in counts.values()) == 12 and len(duplicates) == 43
                for p in duplicates:
                    label = options.options[str(p['id'])]
                    assert '参考点' in label and ('编号 #{}'.format(p['id'])) in label
                    assert '{:.6f}, {:.6f}'.format(p['longitude'], p['latitude']) in label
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
                print('PASS 70 unique labels, 12 duplicate groups, 43 individual approvals, and invalid IDs')
            finally:
                server.shutdown()
                loop.join()


if __name__ == '__main__':
    main()
