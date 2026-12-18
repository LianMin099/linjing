"""Make a standalone SQLite backup without creating or modifying the source database."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic


HISTORY_TABLES = ('places', 'place_imports', 'place_import_evidence', 'collection_jobs',
                  'collection_candidates', 'corrections', 'facility_feedback',
                  'place_verifications', 'place_changes', 'query_interests')


def backup_database(source, destination):
    source = source.resolve(strict=True)
    if source == destination.resolve() or destination.exists() or destination.is_symlink():
        raise ValueError('请指定尚不存在的备份文件')
    with TemporaryDirectory(prefix='.linjing-backup-', dir=destination.parent) as directory:
        snapshot = Path(directory) / 'snapshot.sqlite'
        deadline = monotonic() + 60

        def check_deadline(status, remaining, total):
            if remaining and monotonic() > deadline:
                raise TimeoutError('等待 SQLite 一致性快照超过 60 秒')

        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as original:
            with closing(sqlite3.connect(snapshot)) as saved:
                original.backup(saved, pages=256, progress=check_deadline)
                saved.execute('PRAGMA journal_mode=DELETE')
                if saved.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                    raise ValueError('备份完整性检查未通过')
                if saved.execute('PRAGMA foreign_key_check').fetchone():
                    raise ValueError('备份外键检查未通过')
                tables = {row[0] for row in saved.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if 'places' not in tables:
                    raise ValueError('源文件缺少邻境地点表')
                counts = {name: saved.execute('SELECT count(*) FROM ' + name).fetchone()[0]
                          for name in HISTORY_TABLES if name in tables}
                inventory = dict(saved.execute('SELECT kind, count(*) FROM places GROUP BY kind'))
                pending = (saved.execute("SELECT count(*) FROM collection_candidates WHERE status='pending'").fetchone()[0]
                           if 'collection_candidates' in tables else None)
        snapshot.chmod(0o600)
        digest = hashlib.sha256()
        with snapshot.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
        with destination.open('xb'):
            pass
        try:
            os.replace(snapshot, destination)
        except OSError:
            destination.unlink()
            raise
    return {'created_at_utc': datetime.now(timezone.utc).isoformat(), 'file': str(destination),
            'bytes': destination.stat().st_size, 'sha256': digest.hexdigest(), 'integrity': 'ok',
            'foreign_key_errors': 0, 'inventory': inventory, 'pending_candidates': pending,
            'table_counts': counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path, help='受控目录内尚不存在的备份文件')
    args = parser.parse_args()
    try:
        print(json.dumps(backup_database(args.source, args.destination), ensure_ascii=False))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, '未生成备份：{}\n'.format(error))


if __name__ == '__main__':
    main()
