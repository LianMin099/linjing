"""Exercise external task state transitions without hitting the live service."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
from tempfile import TemporaryDirectory

from collection_jobs import (claim_osm, enqueue_osm, ensure_tables, finish_osm, recover_osm, review_candidate)
from collect_osm import to_dataset
from linjing_db import connect


def main():
    school = json.loads((Path(__file__).parent / 'samples/pilot_osm.json').read_text(encoding='utf-8'))['school']
    # Synthetic response for deterministic validation, never added to the real database.
    response = {'elements': [{'type': 'node', 'id': 1234, 'lon': school['longitude'],
                              'lat': school['latitude'], 'tags': {'amenity': 'bank', 'name': '测试银行',
                                                                    'opening_hours': '09:00-17:00'}}]}
    dataset = to_dataset(response, school)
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
