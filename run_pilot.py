"""Prepare a standalone local pilot database and start the query page."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from demo_web import start_server
from import_places import has_longgang_handoff, import_dataset, source_link, validate_dataset
from linjing_db import BANK_FIELDS, connect, record_verification



def seed_reviewed_expansion(db, root):
    """Import reviewed points and fill missing details on untouched pilot records."""
    samples = root / 'samples'
    dataset = json.loads((samples / 'finals_reviewed_osm.json').read_text(encoding='utf-8'))
    evidence = json.loads((samples / 'finals_review_evidence.json').read_text(encoding='utf-8'))
    base = json.loads((samples / 'pilot_osm.json').read_text(encoding='utf-8'))
    metadata, rows = validate_dataset(dataset)
    if {row[0] for row in rows} != set(evidence):
        raise ValueError('Reviewed expansion manifest does not match its evidence.')

    supplements = dataset['supplements']
    originals = {point['source_id']: point for point in base['places']}
    supplemental_points = []
    for key, info in supplements.items():
        point = originals[key].copy()
        point.update({field: info[field] for field in BANK_FIELDS if field in info})
        supplemental_points.append(point)
        evidence[key] = info

    _, supplemental_rows = validate_dataset(dict(base, places=supplemental_points))
    added = import_dataset(db, metadata, rows, seed_only=True)
    rows.extend(supplemental_rows)
    for key, kind, name, address, lon, lat, details in rows:
        proof = evidence[key]
        with db:
            db.execute('BEGIN IMMEDIATE')
            place = db.execute("""SELECT p.* FROM places p JOIN place_imports i ON p.id=i.place_id
                WHERE i.source_url=? AND i.source_id=? AND p.version=1
                AND NOT EXISTS (SELECT 1 FROM corrections WHERE place_id=p.id AND status='pending')""",
                (metadata[0], key)).fetchone()
            identity = ('kind', 'name', 'address', 'longitude', 'latitude')
            if not place or tuple(place[k] for k in identity) != (kind, name, address, lon, lat):
                continue
            previous = db.execute('SELECT * FROM place_verifications WHERE place_id=? ORDER BY id DESC LIMIT 1',
                                  (place['id'],)).fetchone()
            missing = [field for field in details if not place[field]]
            # Only the original bundled community check can be extended automatically.
            original_note = proof['note'] + ' 坐标为OSM区域代表点，非实地核验。'
            if previous and not (missing == ['amenity'] and previous['result'] == 'source_checked'
                                 and previous['evidence_url'] == proof['evidence_url']
                                 and previous['note'] == original_note):
                continue
            if any(place[field] and place[field] != value for field, value in details.items()):
                continue
            if missing:
                assignments = ', '.join(field + '=?' for field in missing)
                db.execute('UPDATE places SET ' + assignments +
                           ', version=version+1, updated_at=CURRENT_TIMESTAMP WHERE id=?',
                           tuple(details[field] for field in missing) + (place['id'],))
                db.execute("""INSERT INTO place_changes
                    (place_id,old_version,new_version,source_url,source_id,changed_fields)
                    VALUES (?,1,2,?,?,?)""", (place['id'], proof['evidence_url'], key, ', '.join(missing)))
            note = proof['note'] + (' 坐标为OSM节点，非实地核验。' if key.startswith('node/')
                                    else ' 坐标为OSM区域代表点，非实地核验。')
            if 'amenity' in details:
                note += ' 配套信息见对应支行的银行公示。'
            record_verification(db, place['id'], 'source_checked', proof['evidence_url'], note)
    return added


def seed_reviewed_addresses(db, root):
    """Fill the reviewed pilot's missing location descriptions from published evidence."""
    addresses = json.loads((root / 'samples/finals_community_addresses.json').read_text(encoding='utf-8'))
    updated = 0
    with db:
        db.execute('BEGIN IMMEDIATE')
        for entry in addresses:
            evidence_url = source_link(entry, 'evidence_url')
            place = db.execute("""
                SELECT p.* FROM places p JOIN place_imports i ON i.place_id=p.id
                WHERE i.source_url='https://www.openstreetmap.org/' AND i.source_id=?
                AND p.kind='community' AND p.name=?
                AND (p.address IN ('未知', '未知（待核对）')
                     OR (p.name='恒大城市之光' AND p.address='龙岗大道'))
                AND NOT EXISTS (SELECT 1 FROM corrections
                    WHERE place_id=p.id AND status IN ('pending','approved'))
                """, (entry['source_id'], entry['name'])).fetchone()
            if place is None:
                continue
            address = entry['address']
            if entry['level'] != '门牌':
                address = '{} · {}'.format(entry['level'], address)
            db.execute("""UPDATE places SET address=?,version=version+1,updated_at=CURRENT_TIMESTAMP
                WHERE id=?""", (address, place['id']))
            version = place['version'] + 1
            db.execute("""INSERT INTO place_changes
                (place_id,old_version,new_version,source_url,source_id,changed_fields)
                VALUES (?,?,?,?,?,'address')""",
                (place['id'], place['version'], version, evidence_url, entry['source_id']))
            db.execute("""INSERT INTO place_verifications
                (place_id,place_version,result,evidence_url,note) VALUES (?,?, 'source_checked',?,?)""",
                (place['id'], version, evidence_url, '公开资料核对范围为{}，地图位置仍使用试点参考点。'.format(entry['level'])))
            updated += 1
    return updated


def main():
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description='Initialize and run the Linjing local pilot.')
    parser.add_argument('--db', type=Path, default=Path(os.environ.get('LJ_DB') or root / 'data' / 'pilot.sqlite'))
    parser.add_argument('--host', choices=('127.0.0.1', '0.0.0.0'), default='127.0.0.1',
                        help='Use 0.0.0.0 only behind a private container network or loopback port mapping.')
    parser.add_argument('--port', type=int, default=os.environ.get('PORT') or '0',
                        help='Listen port; defaults to platform PORT or a free local port.')
    parser.add_argument('--open-browser', action='store_true')
    parser.add_argument('--reviewed-expansion', action='store_true', default=os.environ.get('LJ_REVIEWED_EXPANSION')=='1',
                        help='Enable reviewed community and financial service reference points only after confirming data-use conditions.')
    parser.add_argument('--collection-file', type=Path, help='有保存许可的本机 JSON 来源文件；仅生成待审核候选')
    parser.add_argument('--collection-interval-minutes', type=int, help='程序运行期间重新读取来源文件的间隔')
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    if args.collection_interval_minutes is not None and args.collection_file is None:
        parser.error('--collection-interval-minutes requires --collection-file')
    try:
        dataset = json.loads((root / 'samples' / 'pilot_osm.json').read_text(encoding='utf-8'))
        metadata, rows = validate_dataset(dataset)
        database = args.db.resolve()
        database.parent.mkdir(parents=True, exist_ok=True)
        with closing(connect(str(database))) as db:
            district = has_longgang_handoff(db)
            if not district:
                added = import_dataset(db, metadata, rows, seed_only=True)
                if args.reviewed_expansion:
                    expanded = seed_reviewed_expansion(db, root)
                    seed_reviewed_addresses(db, root)
                else:
                    expanded = None
        if district:
            print('龙岗区交接库已加载。', flush=True)
        else:
            print('Samples: {} added, {} already present.'.format(added, len(rows) - added), flush=True)
            if expanded is not None:
                print('Reviewed expansion: {} added.'.format(expanded), flush=True)
        start_server(database, args.open_browser, args.port, args.collection_file,
                     args.collection_interval_minutes, host=args.host)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, 'Unable to start Linjing: {}\n'.format(error))


if __name__ == '__main__':
    main()
