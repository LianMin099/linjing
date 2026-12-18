"""Build and verify a Longgang migration copy from a standalone SQLite backup."""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from import_longgang import build_batches, json_file
from import_places import LONGGANG_MIGRATION_SCOPE, has_longgang_handoff, import_dataset
from linjing_db import connect


def read_only(path):
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)


def file_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def check_integrity(db):
    if [row[0] for row in db.execute('PRAGMA integrity_check')] != ['ok'] or db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('数据库完整性或外键检查未通过')


def inventory(db):
    return Counter(dict(db.execute('SELECT kind, COUNT(*) FROM places GROUP BY kind')))


def migrate_locations(db, batches):
    """Insert new places through the ordinary importer and fill only blank details."""
    existing = {(row['source_url'], row['source_id']): row for row in db.execute(
        'SELECT i.source_url, i.source_id, p.* FROM place_imports i JOIN places p ON p.id=i.place_id')}
    pending_details = []
    expected = inventory(db)
    for metadata, rows, _ in batches:
        for source_id, kind, _, _, _, _, details in rows:
            old = existing.get((metadata[0], source_id))
            if old is None:
                expected[kind] += 1
                continue
            if old['kind'] != kind:
                raise ValueError('同一来源编号的地点类型不一致：' + source_id)
            missing = {field: value for field, value in details.items()
                       if (old[field] or '').strip() in ('', '未知', '未知（待核对）')}
            for field in ('avg_price', 'property_fee'):
                if field in details and field not in missing and old[field] != details[field]:
                    raise ValueError('旧资料与龙岗交接依据需单独核对：{} {}'.format(source_id, field))
            if missing:
                pending_details.append((old['id'], missing))
    added = sum(import_dataset(db, metadata, rows, seed_only=True, provenance=evidence)
                for metadata, rows, evidence in batches)
    with db:
        for place_id, details in pending_details:
            assignments = ', '.join(field + '=?' for field in details)
            db.execute('UPDATE places SET ' + assignments + ' WHERE id=?', (*details.values(), place_id))
    evidence_count = db.execute('SELECT COUNT(*) FROM place_import_evidence').fetchone()[0]
    if inventory(db) != expected or evidence_count != sum(len(rows) for _, rows, _ in batches):
        raise ValueError('迁移后的库存或来源证据数量与来源编号比对不符')
    check_integrity(db)
    return added, len(pending_details), evidence_count


def migrate(backup, output, batches):
    if backup.resolve() == output.resolve():
        raise ValueError('输出必须与原备份分开')
    wal = backup.with_name(backup.name + '-wal')
    if wal.exists() and wal.stat().st_size:
        raise ValueError('请使用 SQLite Backup API 生成的独立备份')
    backup_hash = file_hash(backup)
    verify_existing = output.exists()
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='longgang-migrate-', dir=output.parent) as directory:
        staging = Path(directory) / 'staging.sqlite'
        with closing(read_only(output if verify_existing else backup)) as source:
            check_integrity(source)
            if verify_existing:
                if not source.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='longgang_migration'").fetchone():
                    raise ValueError('输出路径已有其他数据库，请指定新路径')
                if source.execute('SELECT backup_sha256 FROM longgang_migration').fetchall() != [(backup_hash,)]:
                    raise ValueError('已有输出与指定备份不匹配')
            elif has_longgang_handoff(source):
                raise ValueError('原备份应为未迁移的试点库')
            with closing(sqlite3.connect(staging)) as target:
                source.backup(target)
        if file_hash(backup) != backup_hash:
            raise ValueError('迁移期间原备份发生变化')
        with closing(connect(staging)) as db:
            db.execute('PRAGMA journal_mode=DELETE')
            before = db.total_changes
            added, enriched, evidence = migrate_locations(db, batches)
            counts = dict(inventory(db))
            if verify_existing:
                if db.total_changes != before:
                    raise ValueError('输入交接数据已变化，请指定新的输出路径')
            else:
                with db:
                    db.execute('CREATE TABLE IF NOT EXISTS database_scope(name TEXT PRIMARY KEY)')
                    db.execute('INSERT INTO database_scope VALUES (?)', (LONGGANG_MIGRATION_SCOPE,))
                    db.execute('CREATE TABLE longgang_migration(backup_sha256 TEXT PRIMARY KEY)')
                    db.execute('INSERT INTO longgang_migration VALUES (?)', (backup_hash,))
        if not verify_existing:
            # Claim the name exclusively, then replace our own empty placeholder.
            with output.open('xb'):
                pass
            try:
                os.replace(staging, output)
            except OSError:
                output.unlink()
                raise
    return dict(added=added, enriched=enriched, inventory=counts, evidence=evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path, help='本地龙岗交接包')
    parser.add_argument('--backup', type=Path, required=True, help='未迁移的独立 SQLite 一致性备份')
    parser.add_argument('--output', type=Path, required=True, help='新迁移副本；同批已有副本只做重跑验证')
    args = parser.parse_args()
    try:
        school = json_file(Path(__file__).parent / 'samples/pilot_osm.json')['school']
        stats = migrate(args.backup, args.output, build_batches(args.package, school))
        print(json.dumps(stats, ensure_ascii=False))
    except (OSError, KeyError, ValueError, sqlite3.Error) as error:
        parser.exit(1, '迁移未完成：{}\n'.format(error))


if __name__ == '__main__':
    main()
