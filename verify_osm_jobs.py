"""Exercise external task state transitions without hitting the live service."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import os
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from contextlib import contextmanager
import ssl
import socket
import collect_osm
from tempfile import TemporaryDirectory

from collection_jobs import (claim_osm, enqueue_osm, ensure_tables, finish_osm, recover_osm, review_candidate)
from collect_osm import to_dataset, fetch, CollectionError
from linjing_db import connect


def main():
    school = json.loads((Path(__file__).parent / 'samples/pilot_osm.json').read_text(encoding='utf-8'))['school']
    # Synthetic response for deterministic validation, never added to the real database.
    response = {'elements': [{'type': 'node', 'id': 1234, 'lon': school['longitude'],
                              'lat': school['latitude'], 'tags': {'amenity': 'bank', 'name': '测试银行',
                                                                    'opening_hours': '09:00-17:00'}}]}
    dataset = to_dataset(response, school)
    # The request is fixed, bounded and POST-only. Exercise transport without a real request.
    @contextmanager
    def fake_response(data):
        class Response:
            def read(self, maximum):
                assert maximum == collect_osm.MAX_RESPONSE + 1
                return data
        yield Response()

    for provider, endpoint in collect_osm.PROVIDERS.items():
        with patch.dict(os.environ, {'LJ_OSM_PROVIDER': provider}), patch('collect_osm.urlopen', return_value=fake_response(json.dumps(response).encode())) as opened:
            assert fetch(school)['places'][0]['source_id'] == 'node/1234'
            req = opened.call_args[0][0]
            assert req.full_url == endpoint and req.get_method() == 'POST'
            assert opened.call_args[1]['timeout'] == 90 and opened.call_count == 1
    with patch.dict(os.environ, {'LJ_OSM_PROVIDER': 'https://not-allowed.invalid/'}), patch('collect_osm.urlopen') as opened:
        try:
            fetch(school)
        except CollectionError as exc:
            assert '配置无效' in str(exc) and not opened.called
        else:
            raise AssertionError('Arbitrary endpoint accepted')
    for payload, expected in ((b'<html>gateway</html>', 'JSON'), (b'<error>runtime error: /opt/osm/db/osm3s_osm_base</error>', '服务端数据库不可用'), (b'x' * (collect_osm.MAX_RESPONSE + 1), '2 MiB')):
        with patch('collect_osm.urlopen', return_value=fake_response(payload)):
            try:
                fetch(school)
            except CollectionError as exc:
                assert expected in str(exc) and '/opt/osm/db' not in str(exc)
            else:
                raise AssertionError('Invalid payload accepted')
    for exc, expected in ((HTTPError(collect_osm.ENDPOINT, 502, 'Bad Gateway', None, None), '502'),
                          (socket.timeout(), '超时'), (URLError(ssl.SSLError('test')), '证书')):
        with patch('collect_osm.urlopen', side_effect=exc):
            try:
                fetch(school)
            except CollectionError as error:
                assert expected in str(error)
            else:
                raise AssertionError('Upstream error not surfaced')
    with TemporaryDirectory() as temp, closing(connect(str(Path(temp) / 'test.sqlite'))) as db:
        ensure_tables(db)
        first = enqueue_osm(db)
        try:
            enqueue_osm(db)
        except ValueError:
            pass
        else:
            raise AssertionError('duplicate job accepted')
        assert claim_osm(db) == first
        assert db.execute('SELECT status FROM collection_jobs WHERE id=?', (first,)).fetchone()[0] == 'running'
        assert finish_osm(db, first, dataset)
        assert db.execute('SELECT COUNT(*) FROM places').fetchone()[0] == 0
        candidate = db.execute("SELECT id FROM collection_candidates WHERE job_id=?", (first,)).fetchone()[0]
        review_candidate(db, candidate, True)
        assert db.execute('SELECT opening_hours FROM places').fetchone()[0] == '09:00-17:00'
        try:
            enqueue_osm(db)
        except ValueError:
            pass
        else:
            raise AssertionError('rate limit ignored')
        past = (datetime.now(timezone.utc)-timedelta(minutes=6)).isoformat(timespec='seconds')
        def allow_next():
            with db:
                db.execute("UPDATE collection_jobs SET started_at=? WHERE provider='osm'", (past,))
        allow_next()
        second = enqueue_osm(db)
        assert claim_osm(db) == second
        assert not finish_osm(db, second, error='测试上游超时')
        assert db.execute('SELECT status,error FROM collection_jobs WHERE id=?', (second,)).fetchone()['status'] == 'failed'
        allow_next()
        third = enqueue_osm(db, retry_id=second)
        assert claim_osm(db) == third
        recover_osm(db)
        assert db.execute('SELECT status FROM collection_jobs WHERE id=?', (third,)).fetchone()[0] == 'failed'
        print('通过：外部任务排队、执行、候选审核、限频、失败与重试、重启恢复。使用构造 OSM 响应，无真实网络请求。')


if __name__ == '__main__':
    main()
