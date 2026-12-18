"""校验有明确使用依据的地点数据，按需导入 SQLite。"""
import argparse
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from linjing_db import connect, distance_m, BANK_FIELDS, COMMUNITY_FIELDS, PLACE_DETAILS, ensure_place_details


LONGGANG_SCOPE = 'longgang-handoff'
LONGGANG_MIGRATION_SCOPE = 'longgang-migration'


def has_longgang_handoff(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='database_scope'").fetchone()
                and db.execute("SELECT 1 FROM database_scope WHERE name IN (?,?)",
                               (LONGGANG_SCOPE, LONGGANG_MIGRATION_SCOPE)).fetchone())


def required_text(record, field):
    value = record.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError('缺少有效字段 {}'.format(field))
    return value.strip()


def source_link(record, field):
    url = required_text(record, field)
    parts = urlsplit(url)
    if parts.scheme != 'https' or not parts.hostname or parts.username is not None:
        raise ValueError('{} 需要不含账号凭证的 HTTPS 链接'.format(field))
    return url


def coordinates(record):
    result = []
    for field, limit in (('longitude', 180), ('latitude', 90)):
        value = record.get(field)
        if type(value) not in (int, float) or not -limit <= value <= limit or not math.isfinite(value):
            raise ValueError('{} 坐标无效'.format(field))
        result.append(value)
    return tuple(result)


def validate_dataset(dataset, *, area_check=None):
    if not isinstance(dataset, dict) or dataset.get('coordinate_system') != 'WGS84':
        raise ValueError('请提供标为 WGS84 的地点数据，学校和各地点必须使用同一坐标系')
    source = source_link(dataset, 'source_url')
    permission = source_link(dataset, 'permission_url')
    school = dataset.get('school')
    if not isinstance(school, dict):
        raise ValueError('缺少学校坐标及其来源')
    school_source = source_link(school, 'source_url')
    school_permission = source_link(school, 'permission_url')
    center = coordinates(school)
    places = dataset.get('places')
    if not isinstance(places, list) or not places:
        raise ValueError('places 必须是非空地点列表')
    rows = []
    seen = set()
    for index, place in enumerate(places, 1):
        try:
            if not isinstance(place, dict):
                raise ValueError('需要地点对象')
            external_id = required_text(place, 'source_id')
            kind = required_text(place, 'kind')
            if kind not in ('bank', 'atm', 'community'):
                raise ValueError('kind 必须是 bank、atm 或 community')
            name = required_text(place, 'name')
            address = required_text(place, 'address')
            if 'source_url' in place:
                source_link(place, 'source_url')
            if 'permission_url' in place:
                source_link(place, 'permission_url')
            if 'coordinate_system' in place and place['coordinate_system'] != 'WGS84':
                raise ValueError('地点坐标系必须与学校一致')
            if 'collected_at' in place and place['collected_at'] is not None:
                if not isinstance(place['collected_at'], str) or not place['collected_at'].strip():
                    raise ValueError('采集时间应为非空文字或 null')
            point = coordinates(place)
            if area_check is None and distance_m(center, point) > 3000:
                raise ValueError('超过学校周边 3 公里')
            if area_check is not None and not area_check(point):
                raise ValueError('坐标不在交接包的龙岗区陆域内')
            if external_id in seen:
                raise ValueError('来源编号重复')
            seen.add(external_id)
            details = {}
            fields = COMMUNITY_FIELDS if kind == 'community' else BANK_FIELDS
            for key in fields:
                if key in place and place[key] is not None:
                    value = required_text(place, key)
                    if len(value) > 300:
                        raise ValueError('{} 字段超过 300 字'.format(key))
                    if value not in ('未知', '未知（待核对）'):
                        details[key] = value
            rows.append((external_id, kind, name, address, *point, details))
        except ValueError as error:
            raise ValueError('第 {} 条：{}'.format(index, error)) from error
    return (source, permission, school_source, school_permission, *center), rows


def import_dataset(db, metadata, rows, seed_only=False, *, provenance=None):
    """按来源编号增量合并；人工审核通过的地址不被来源数据覆盖。"""
    source, permission, school_source, school_permission, school_lon, school_lat = metadata
    ensure_place_details(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('''
            CREATE TABLE IF NOT EXISTS place_imports (
                source_url TEXT NOT NULL,
                source_id TEXT NOT NULL,
                place_id INTEGER NOT NULL UNIQUE REFERENCES places(id),
                permission_url TEXT NOT NULL,
                coordinate_system TEXT NOT NULL,
                school_source_url TEXT NOT NULL,
                school_permission_url TEXT NOT NULL,
                school_longitude REAL NOT NULL,
                school_latitude REAL NOT NULL,
                imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (source_url, source_id)
            )
        ''')
        db.execute('''CREATE TABLE IF NOT EXISTS place_changes (
            id INTEGER PRIMARY KEY,
            place_id INTEGER NOT NULL REFERENCES places(id),
            old_version INTEGER NOT NULL,
            new_version INTEGER NOT NULL,
            source_url TEXT NOT NULL,
            source_id TEXT NOT NULL,
            changed_fields TEXT NOT NULL,
            collected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
        if provenance is not None:
            db.execute("""CREATE TABLE IF NOT EXISTS place_import_evidence (
                place_id INTEGER PRIMARY KEY REFERENCES places(id),
                record_id TEXT NOT NULL UNIQUE,
                source_url TEXT NOT NULL,
                license TEXT NOT NULL,
                collected_at TEXT NOT NULL,
                raw_tags_json TEXT NOT NULL,
                record_json TEXT NOT NULL
            )""")
        added = 0
        for external_id, kind, name, address, longitude, latitude, details in rows:
            existing = db.execute('''SELECT p.* FROM place_imports i JOIN places p ON p.id=i.place_id
                WHERE i.source_url=? AND i.source_id=?''', (source, external_id)).fetchone()
            if existing:
                # Bundled seed data is only a bootstrap, never a new collection.
                if seed_only:
                    continue
                protected = db.execute('''SELECT 1 FROM corrections WHERE place_id=? AND status='approved'
                    LIMIT 1''', (existing['id'],)).fetchone() is not None
                candidate = dict(kind=kind, name=name, address=existing['address'] if protected or address in ('未知', '未知（待核对）') else address,
                                 longitude=longitude, latitude=latitude)
                candidate.update(details)
                fields_for_kind = COMMUNITY_FIELDS if kind == 'community' else BANK_FIELDS
                for field in PLACE_DETAILS:
                    if field not in fields_for_kind:
                        candidate[field] = None
                changed = [field for field, value in candidate.items() if existing[field] != value]
                if changed:
                    # Keys are selected from fixed known fields, never arbitrary input.
                    assignments = ', '.join(field + '=?' for field in changed)
                    db.execute('UPDATE places SET ' + assignments +
                               ', version=version+1, updated_at=CURRENT_TIMESTAMP WHERE id=?',
                               tuple(candidate[field] for field in changed) + (existing['id'],))
                    db.execute('''INSERT INTO place_changes
                        (place_id,old_version,new_version,source_url,source_id,changed_fields)
                        VALUES (?,?,?,?,?,?)''', (existing['id'], existing['version'], existing['version'] + 1,
                                                 source, external_id, ', '.join(changed)))
                continue
            record = db.execute('''
                INSERT INTO places (kind, name, address, longitude, latitude, source)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (kind, name, address, longitude, latitude, source))
            if details:
                assignments = ', '.join(field + '=?' for field in details)
                db.execute('UPDATE places SET ' + assignments + ' WHERE id=?',
                           tuple(details.values()) + (record.lastrowid,))
            db.execute('''
                INSERT INTO place_imports (source_url, source_id, place_id, permission_url, coordinate_system,
                    school_source_url, school_permission_url, school_longitude, school_latitude)
                VALUES (?, ?, ?, ?, 'WGS84', ?, ?, ?, ?)
            ''', (source, external_id, record.lastrowid, permission, school_source, school_permission, school_lon, school_lat))
            added += 1
        if provenance is not None:
            db.executemany("""INSERT INTO place_import_evidence
                (place_id,record_id,source_url,license,collected_at,raw_tags_json,record_json)
                SELECT place_id,?,?,?,?,?,? FROM place_imports
                WHERE source_url=? AND source_id=?
                ON CONFLICT(place_id) DO UPDATE SET
                    record_id=excluded.record_id,source_url=excluded.source_url,
                    license=excluded.license,collected_at=excluded.collected_at,
                    raw_tags_json=excluded.raw_tags_json,record_json=excluded.record_json
                WHERE record_json<>excluded.record_json""",
                [(*provenance[external_id], source, external_id) for external_id, *_ in rows])
    return added


def main():
    parser = argparse.ArgumentParser(description='校验地点 JSON。只有指定 --db 才会写入 SQLite。')
    parser.add_argument('input', type=Path)
    parser.add_argument('--db', type=Path)
    args = parser.parse_args()
    try:
        metadata, rows = validate_dataset(json.loads(args.input.read_text(encoding='utf-8-sig')))
        print('通过字段、坐标及试点范围检查：{} 条。'.format(len(rows)))
        if args.db is not None:
            with closing(connect(str(args.db))) as db:
                added = import_dataset(db, metadata, rows)
            print('新增 {} 条，跳过已有 {} 条。'.format(added, len(rows) - added))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, '处理失败：{}\n'.format(error))


if __name__ == '__main__':
    main()
