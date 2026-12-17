"""Reproduce the reviewed counts from the offline fixture without any network calls."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace

from check_notice_overlap import snapshot
from collection_jobs import review_candidate
from demo_web import LocalDemoServer, notice_cards, local_time


def check(db):
    hold = {('longgang_education', '星河时代'), ('longgang_education', '利联·星龙园'),
            ('shenzhen_green_property', '颐安·都会中央3期'), ('shenzhen_green_property', '颐安·都会中央5期')}
    rows = db.execute('''SELECT c.id,c.source_id,j.provider FROM collection_candidates c
                         JOIN collection_jobs j ON c.job_id=j.id WHERE c.status='pending' ''').fetchall()
    assert len(rows) == 23
    for cid, name, provider in rows:
        if (provider, name) not in hold:
            review_candidate(db, cid, True)
    page = notice_cards(db, '')
    for provider, counts in [('longcheng', (12,12,0,0)), ('longgang_education', (5,3,2,0)),
                             ('shenzhen_green_property', (6,4,2,0))]:
        card = page.split('data-source="' + provider + '"')[1].split('</article>')[0]
        for label, count in zip(('累计候选','已批准','待审核','已驳回'), counts):
            assert f'<b>{count}</b>{label}' in card
        assert ('审核候选' in card) == bool(counts[2])
        raw = Path('data/notice-facts-1217',provider+'.json').read_text(encoding='utf8')
        stamp = json.loads(raw)['collected_at']
        assert '采集时间　' + local_time(stamp) in card and '导入时间' in card
        for body, reason in [(raw, '已处理'), (raw.replace(stamp, '2026-12-17T12:00:00+00:00'), '未登记')]:
            try:
                LocalDemoServer.import_notice(SimpleNamespace(db=db,notice_work={}), body)
            except ValueError as exc:
                assert reason in str(exc)
            else:
                raise AssertionError('unexpected import')
        print(provider, counts, 'PASS')
    assert db.execute('SELECT count(*) FROM collection_jobs').fetchone()[0] == 3
    assert not db.execute('PRAGMA foreign_key_check').fetchall()


if __name__ == '__main__':
    with closing(snapshot(Path(sys.argv[1]))) as db:
        check(db)
        if len(sys.argv) == 3:
            path = Path(sys.argv[2])
            with path.open('xb'):
                pass
            with closing(sqlite3.connect(path)) as preview:
                db.backup(preview)
