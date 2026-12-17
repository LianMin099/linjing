"""Export only scoped public facts. Never persist HTML, PDF or local place metadata."""
import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from collect_longcheng import ROOT, PERMISSION, coordinates, distance_m, utc_now
from collect_public_notices import WEB_NOTICES, fetch_notice


def export(provider, db_path, directory):
    school = json.loads((ROOT / 'samples/pilot_osm.json').read_text(encoding='utf8'))['school']
    with closing(sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT name,longitude,latitude FROM places WHERE kind='community'").fetchall()
    names = Counter(row['name'] for row in rows)
    scope = {r['name'] for r in rows if names[r['name']] == 1 and
             distance_m(coordinates(school), coordinates(dict(r))) <= 3000}
    values, digest = fetch_notice(provider)
    facts = {k: v for k, v in values.items() if k in scope}
    if not facts:
        raise ValueError('没有匹配到小区')
    package = dict(provider=provider, source_url=WEB_NOTICES[provider][0], permission_url=PERMISSION,
                   collected_at=utc_now(), response_sha256=digest, facts=facts)
    data = json.dumps(package, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    if len(data) > 65536:
        raise ValueError('超过 64 KB')
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / (provider + '.json')).open('xb') as handle:
        handle.write(data)
    print(provider, len(facts), sha256(data).hexdigest(), digest, package['collected_at'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('provider', choices=WEB_NOTICES)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--db', type=Path, default=Path('data/preview-longgang.sqlite'))
    args = parser.parse_args()
    export(args.provider, args.db, args.directory)
