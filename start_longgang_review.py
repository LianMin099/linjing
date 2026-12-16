"""Guarded launcher for the existing WorkBuddy Longgang review volume only."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3

from backup_linjing import backup_database
from demo_web import deployment_settings, start_server
from import_places import LONGGANG_SCOPE


HOST = 'linjing-collect.app.workbuddy.host'
DATABASE = Path('/app/data/longgang_acceptance.sqlite')
INVENTORY = {'community': 753, 'bank': 59, 'atm': 11}


def verify_snapshot(path):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        if db.execute('SELECT name FROM database_scope').fetchall() != [(LONGGANG_SCOPE,)]:
            raise ValueError('unexpected database scope')
        if dict(db.execute('SELECT kind,count(*) FROM places GROUP BY kind')) != INVENTORY:
            raise ValueError('unexpected inventory')
        if db.execute('SELECT count(*) FROM place_import_evidence').fetchone()[0] != 823:
            raise ValueError('unexpected evidence count')


def main():
    hosts, _, proxy = deployment_settings()
    if hosts != {HOST} or not proxy or os.environ.get('LJ_DB') != str(DATABASE):
        raise ValueError('expected isolated host, trusted gateway and review database')
    port = int(os.environ.get('PORT', '0'))
    if not 1 <= port <= 65535:
        raise ValueError('missing platform port')
    if DATABASE.resolve(strict=True) != DATABASE or not DATABASE.is_file():
        raise ValueError('expected original review file')
    if not (Path(__file__).resolve().parent / 'samples/pilot_osm.json').is_file():
        raise ValueError('missing sample')
    os.environ.pop('LJ_DEEPSEEK_API_KEY', None)
    os.environ['LJ_OSM_AUTO'] = '0'
    os.environ.setdefault('LJ_NATURAL_SEARCH', '1')
    verify_snapshot(DATABASE)
    folder = DATABASE.parent / 'backups'
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.resolve() != folder:
        raise ValueError('unexpected backup directory')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    target = folder / ('review-' + stamp + '.sqlite')
    report = backup_database(DATABASE, target)
    verify_snapshot(target)
    print(json.dumps({key: report[key] for key in
                      ('file', 'sha256', 'bytes', 'integrity', 'foreign_key_errors', 'inventory')}),
          flush=True)
    # Open an existing DB in mode=rw. No import, seeding or creation on a missing volume.
    options = {}
    if os.environ.get('LJ_HOSTED_KEY') == 'probe':
        from hosted_key import ReviewProbe
        options['hosted_key'] = ReviewProbe(DATABASE.parent)
    elif os.environ.get('LJ_HOSTED_KEY') == '1':
        from hosted_key import HostedKey
        options['hosted_key'] = HostedKey(DATABASE.parent, os.environ['LJ_ADMIN_CODE'])
    start_server(DATABASE, port=port, host='0.0.0.0',
                 review_relay=os.environ.get('LJ_REVIEW_RELAY') == '1', **options)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise SystemExit('Review startup stopped: ' + type(exc).__name__ +
                         (': ' + str(exc) if isinstance(exc, ValueError) else ''))
