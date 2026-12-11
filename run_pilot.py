"""Prepare a standalone local pilot database and start the query page."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from demo_web import start_server
from import_places import import_dataset, validate_dataset
from linjing_db import connect


def main():
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description='Initialize and run the Linjing local pilot.')
    parser.add_argument('--db', type=Path, default=Path(os.environ.get('LJ_DB') or root / 'data' / 'pilot.sqlite'))
    parser.add_argument('--host', choices=('127.0.0.1', '0.0.0.0'), default='127.0.0.1',
                        help='Use 0.0.0.0 only behind a private container network or loopback port mapping.')
    parser.add_argument('--port', type=int, default=os.environ.get('PORT') or '0',
                        help='Listen port; defaults to platform PORT or a free local port.')
    parser.add_argument('--open-browser', action='store_true')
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
        print('Samples: {} added, {} already present.'.format(added, len(rows) - added), flush=True)
        start_server(database, args.open_browser, args.port, args.collection_file,
                     args.collection_interval_minutes, host=args.host)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, 'Unable to start Linjing: {}\n'.format(error))


if __name__ == '__main__':
    main()
