"""Prepare a standalone local pilot database and start the query page."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from demo_web import start_server
from import_places import import_dataset, validate_dataset
from linjing_db import connect, record_verification



def seed_reviewed_expansion(db, root):
    """Explicit opt-in for reviewed OSM points; never rewrite existing place versions."""
    dataset = json.loads((root / 'samples' / 'finals_reviewed_osm.json').read_text(encoding='utf-8'))
    evidence = json.loads((root / 'samples' / 'finals_review_evidence.json').read_text(encoding='utf-8'))
    metadata, rows = validate_dataset(dataset)
    if len(rows) != 21 or {row[0] for row in rows} != set(evidence) or any(row[1] != 'community' for row in rows):
        raise ValueError('Reviewed expansion manifest does not match its evidence.')
    # Collect IDs before import, so an existing place or human review is not overwritten.
    existing = {row[0] for row in db.execute('SELECT source_id FROM place_imports WHERE source_url=?', (metadata[0],))}
    added = import_dataset(db, metadata, rows, seed_only=True)
    for external_id in set(evidence) - existing:
        row = db.execute('SELECT place_id FROM place_imports WHERE source_url=? AND source_id=?', (metadata[0], external_id)).fetchone()
        proof = evidence[external_id]
        record_verification(db, row['place_id'], 'source_checked', proof['evidence_url'], proof['note'] + ' 坐标为OSM区域代表点，非实地核验。')
    return added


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
                        help='Enable the 21 reviewed OSM community reference points only after confirming data-use conditions.')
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
            added = import_dataset(db, metadata, rows, seed_only=True)
            if args.reviewed_expansion:
                expanded = seed_reviewed_expansion(db, root)
            else:
                expanded = None
        print('Samples: {} added, {} already present.'.format(added, len(rows) - added), flush=True)
        if expanded is not None:
            print('Reviewed expansion: {} added (21 reference points in manifest).'.format(expanded), flush=True)
        start_server(database, args.open_browser, args.port, args.collection_file,
                     args.collection_interval_minutes, host=args.host)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, 'Unable to start Linjing: {}\n'.format(error))


if __name__ == '__main__':
    main()
