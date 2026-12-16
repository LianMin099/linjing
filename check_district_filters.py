"""Offline district filters and scheduling checks using an in-memory copy."""
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest import TestCase

from collection_jobs import eligible_campus_regions, priority_due_regions, schedule_due_osm, enqueue_osm
from demo_web import evidence_filter, pilot_filters, queue_panel
from linjing_db import record_query_interest, submit_facility_feedback


def check(db):
    homes = db.execute("SELECT * FROM places WHERE kind='community'").fetchall()
    banks = db.execute("SELECT * FROM places WHERE kind='bank'").fetchall()

    def selected(rows, field, value, view):
        filters = pilot_filters({'view': [view], field: [value]})
        return evidence_filter(db, rows, filters, field, 'test', 'all')[0]

    assert len(selected(homes, 'subdistrict', '龙城街道', 'homes')) == 39
    assert len(selected(homes, 'subdistrict', '_missing', 'homes')) == 546
    assert len(selected(banks, 'bank_group', '平安银行', 'explore')) == 4
    assert not selected(banks, 'bank_group', '不存在的银行', 'explore')

    eligible = eligible_campus_regions(db)
    outside = next(row['id'] for row in homes if row['id'] not in eligible)
    db.execute('DELETE FROM query_interests')
    db.execute('DELETE FROM facility_feedback')
    db.commit()
    target = priority_due_regions(db)[-1]['id']

    def interval():
        return next(row['interval'] for row in priority_due_regions(db) if row['id'] == target)

    for _ in range(4):
        record_query_interest(db, target)
    assert interval() == 1440
    record_query_interest(db, target)
    assert interval() == 360
    submit_facility_feedback(db, target, 'missing', '临时测试反馈')
    assert interval() == 60
    for _ in range(50):
        record_query_interest(db, outside)
    TestCase().assertRaises(ValueError, enqueue_osm, db, target_community_id=outside)
    for _ in range(20):
        record_query_interest(db, target)
    ranking = priority_due_regions(db)
    assert {r['id'] for r in ranking} == eligible and ranking[0]['id'] == target
    assert '累计查询满 5 次' in queue_panel(db, '', {})
    task = schedule_due_osm(db)
    assert task and schedule_due_osm(db) is None
    row = db.execute("SELECT target_community_id,trigger,status FROM collection_jobs WHERE id=?", (task,)).fetchone()
    assert tuple(row) == (target, 'scheduled', 'pending')
    print('PASS filters, 24h -> 6h -> 1h, scheduled once, eligible:', len(eligible))


if __name__ == '__main__':
    path = Path('data/preview-longgang.sqlite').resolve()
    with closing(sqlite3.connect(':memory:')) as db:
        db.row_factory = sqlite3.Row
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as original:
            original.backup(db)
        check(db)
