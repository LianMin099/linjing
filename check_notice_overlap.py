"""Replay pending notice reviews in memory only, using a read-only fixture."""
import json
from pathlib import Path
import sqlite3
import sys
from contextlib import closing

from collection_jobs import COMMUNITY_NOTICE_SOURCES, review_candidate


def snapshot(path):
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as source:
        source.backup(db)
    return db


def blocked(db, cid):
    before = list(db.iterdump())
    try:
        review_candidate(db, cid, True)
    except ValueError:
        assert before == list(db.iterdump())
        return
    raise AssertionError('unsafe approval')


def replay(db, reverse):
    rows = db.execute("""SELECT c.*,j.provider FROM collection_candidates c
                         JOIN collection_jobs j ON c.job_id=j.id WHERE c.status='pending'
                         ORDER BY c.id""").fetchall()
    assert len(rows) == 23
    seen = {}
    pairs = []
    for row in rows[::-1] if reverse else rows:
        item = json.loads(row['dataset_json'])['places'][0]
        pid = item['target_place_id']
        field = COMMUNITY_NOTICE_SOURCES[row['provider']][0]
        old = db.execute('SELECT version FROM places WHERE id=?', (pid,)).fetchone()[0]
        review_candidate(db, row['id'], True)
        change = db.execute("""SELECT old_version,new_version,changed_fields,source_url
                               FROM place_changes WHERE place_id=? ORDER BY id DESC LIMIT 1""", (pid,)).fetchone()
        assert tuple(change) == (old, old+1, field, row['source_url'])
        if pid in seen:
            pairs.append((seen[pid][0], row['id'], pid, field))
        seen.setdefault(pid, [row['id'], {}])[1][field] = item[field]
        place = db.execute('SELECT * FROM places WHERE id=?', (pid,)).fetchone()
        assert all(place[k] == v for k,v in seen[pid][1].items())
    assert len(seen) == 20 and len(pairs) == 3
    assert db.execute("SELECT count(*) FROM collection_candidates WHERE status='accepted'").fetchone()[0] == 23
    assert db.execute('SELECT count(*) FROM places').fetchone()[0] == 823
    assert not db.execute('PRAGMA foreign_key_check').fetchall()
    blocked(db, rows[0]['id'])
    print('PASS', 'reverse' if reverse else 'forward', len(rows), len(seen), len(pairs))
    return pairs[0]


if __name__ == '__main__':
    path = Path(sys.argv[1])
    for reverse in (False, True):
        with closing(snapshot(path)) as db:
            first, second, pid, field = replay(db, reverse)
    for fault in ('same field', 'missing', 'unknown', 'jump', 'identity', 'address', 'duplicate'):
        with closing(snapshot(path)) as db:
            review_candidate(db, first, True)
            with db:
                if fault == 'same field':
                    db.execute('UPDATE place_changes SET changed_fields=? WHERE place_id=?', (field, pid))
                    db.execute("UPDATE places SET "+field+"='changed' WHERE id=?", (pid,))
                elif fault == 'missing':
                    db.execute('DELETE FROM place_changes WHERE place_id=?', (pid,))
                elif fault == 'unknown':
                    db.execute("UPDATE place_changes SET changed_fields='other' WHERE place_id=?", (pid,))
                elif fault == 'jump':
                    db.execute('UPDATE places SET version=version+1 WHERE id=?', (pid,))
                elif fault == 'identity':
                    db.execute("UPDATE places SET name=name||'X' WHERE id=?", (pid,))
                elif fault == 'address':
                    db.execute("UPDATE places SET address=address||'X' WHERE id=?", (pid,))
                else:
                    db.execute('''INSERT INTO place_changes(place_id,old_version,new_version,source_id,source_url,changed_fields)
                                  SELECT place_id,old_version,new_version,source_id,source_url,changed_fields
                                  FROM place_changes WHERE place_id=?''', (pid,))
            blocked(db, second)
            print('PASS rollback', fault)
