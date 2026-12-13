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

from collection_jobs import (claim_osm, enqueue_osm, ensure_tables, finish_osm, recover_osm, review_candidate, priority_due_regions, enqueue_priority_osm, schedule_due_osm)
from collect_osm import to_dataset, fetch, CollectionError
from linjing_db import connect, record_query_interest, submit_facility_feedback
from import_places import import_dataset, validate_dataset
from demo_web import collection_panel, pilot_filters


def main():
    school = json.loads((Path(__file__).parent / 'samples/pilot_osm.json').read_text(encoding='utf-8'))['school']
    # Synthetic response for deterministic validation, never added to the real database.
    response = {'elements': [{'type': 'node', 'id': 1234, 'lon': school['longitude'],
                              'lat': school['latitude'], 'tags': {'amenity': 'bank', 'name': '测试银行',
                                                                    'opening_hours': '09:00-17:00'}}]}
    dataset = to_dataset(response, school)
    assert 'around:1000,' in collect_osm.build_query(school, school)
    assert 'around:3000,' in collect_osm.build_query(school)
    # A source response may include points outside the region: do not stage them.
    nearby = dict(response['elements'][0], id=1235, lat=school['latitude']+0.02)
    targeted = to_dataset({'elements':response['elements']+[nearby]}, school, school)
    assert [x['source_id'] for x in targeted['places']] == ['node/1234']
    try:
        collect_osm.build_query(school, dict(school, latitude=school['latitude']+1))
    except CollectionError:
        pass
    else:
        raise AssertionError('Out-of-pilot target accepted')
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
        # Show and review every candidate, not just the first 30.
        import copy
        allow_next()
        batch = copy.deepcopy(dataset)
        batch['places'] = [dict(dataset['places'][0], source_id='node/{}'.format(5000+i),
                                name='测试候选{:02d}'.format(i)) for i in range(60)]
        fourth = enqueue_osm(db)
        assert claim_osm(db) == fourth and finish_osm(db, fourth, batch)
        assert db.execute('SELECT candidate_count FROM collection_jobs WHERE id=?', (fourth,)).fetchone()[0] == 60
        first_page = collection_panel(db, '', {'candidate_page':'1'})
        last_page = collection_panel(db, '', {'candidate_page':'6'})
        assert '待审核共 60 条' in first_page and '第 1 / 6 页' in first_page
        assert '第 6 / 6 页' in last_page and 'WGS84 参考坐标' in last_page
        assert '测试候选59' in first_page and '测试候选00' not in first_page
        assert '测试候选00' in last_page and '测试候选59' not in last_page
        assert '第 6 / 6 页' in collection_panel(db, '', {'candidate_page':'999'})
        assert pilot_filters({'candidate_page':['-1']})['candidate_page'] == '1'
        assert pilot_filters({'candidate_page':['2']})['candidate_page'] == '2'
        # Repeated upstream observations must not generate duplicate pending rows.
        allow_next()
        fifth = enqueue_osm(db)
        assert claim_osm(db) == fifth and finish_osm(db, fifth, batch)
        assert db.execute('SELECT candidate_count FROM collection_jobs WHERE id=?', (fifth,)).fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM collection_candidates WHERE status='pending'").fetchone()[0] == 60
        # A separate seeded database verifies target priority, due interval, and retry target.
        with closing(connect(':memory:')) as regions:
            ensure_tables(regions)
            sample = json.loads((Path(__file__).parent / 'samples/pilot_osm.json').read_text(encoding='utf-8'))
            import_dataset(regions, *validate_dataset(sample))
            a,b,c = [r[0] for r in regions.execute("SELECT id FROM places WHERE kind='community' ORDER BY id LIMIT 3")]
            for _ in range(5): record_query_interest(regions,b)
            submit_facility_feedback(regions,a,'missing','synthetic missing bank evidence')
            statuses = {r['id']:r for r in priority_due_regions(regions)}
            assert (statuses[a]['interval'],statuses[b]['interval'],statuses[c]['interval']) == (60,360,1440)
            job, _ = enqueue_priority_osm(regions)
            expected = priority_due_regions(regions)[0]['id']
            assert regions.execute('SELECT target_community_id FROM collection_jobs WHERE id=?',(job,)).fetchone()[0]==expected
            assert claim_osm(regions)==job
            assert not finish_osm(regions,job,error='test error')
            assert not next(r for r in priority_due_regions(regions) if r['id']==expected)['due']
            with regions: regions.execute('UPDATE collection_jobs SET started_at=? WHERE id=?',(past,job))
            retry = enqueue_osm(regions,retry_id=job)
            assert regions.execute('SELECT target_community_id FROM collection_jobs WHERE id=?',(retry,)).fetchone()[0]==expected
        with closing(connect(':memory:')) as retries:
            ensure_tables(retries)
            import_dataset(retries,*validate_dataset(sample))
            job = schedule_due_osm(retries)
            target = retries.execute('SELECT target_community_id FROM collection_jobs WHERE id=?',(job,)).fetchone()[0]
            for _ in range(2):
                assert claim_osm(retries)==job
                assert not finish_osm(retries,job,error='OSM 服务返回 HTTP 504')
                assert schedule_due_osm(retries) is None
                old = (datetime.now(timezone.utc)-timedelta(hours=2)).isoformat(timespec='seconds')
                with retries:
                    retries.execute('UPDATE collection_jobs SET started_at=? WHERE id=?',(old,job))
                job = schedule_due_osm(retries)
                area = retries.execute('SELECT target_community_id FROM collection_jobs WHERE id=?',(job,)).fetchone()[0]
                assert (area==target)==(_==0)
        with closing(connect(':memory:')) as scheduled:
            ensure_tables(scheduled)
            import_dataset(scheduled,*validate_dataset(sample))
            cid=scheduled.execute("SELECT id FROM places WHERE kind='community' ORDER BY id LIMIT 1").fetchone()[0]
            for _ in range(6): record_query_interest(scheduled,cid)
            first=schedule_due_osm(scheduled)
            assert first and schedule_due_osm(scheduled) is None
            assert scheduled.execute('SELECT trigger,target_community_id FROM collection_jobs WHERE id=?',(first,)).fetchone()[:] == ('scheduled',cid)
            assert claim_osm(scheduled)==first and finish_osm(scheduled,first,dataset)
            assert schedule_due_osm(scheduled) is None
            old=(datetime.now(timezone.utc)-timedelta(hours=2)).isoformat(timespec='seconds')
            with scheduled: scheduled.execute('UPDATE collection_jobs SET started_at=? WHERE id=?',(old,first))
            second=schedule_due_osm(scheduled)
            assert second and second!=first
            assert scheduled.execute('SELECT target_community_id FROM collection_jobs WHERE id=?',(second,)).fetchone()[0]!=cid
            assert claim_osm(scheduled)==second and finish_osm(scheduled,second,batch)
            with scheduled: scheduled.execute('UPDATE collection_jobs SET started_at=? WHERE id=?',(old,second))
            assert schedule_due_osm(scheduled) is None  # >=60 pending protects against backlog
            print('Scheduled priority, hourly global limit, due-region choice and backlog guard passed.')
        print('通过：候选 60 条分六页显示、坐标/许可链接、页码边界和重复采集去重。')
        print('通过：外部任务排队、执行、候选审核、限频、失败与重试、重启恢复。使用构造 OSM 响应，无真实网络请求。')


if __name__ == '__main__':
    main()
