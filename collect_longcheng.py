"""Stage residential community affiliations from a public Longcheng directory."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import html
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from urllib.request import Request, urlopen

from collection_jobs import create_upload_job, ensure_tables, utc_now
from import_places import coordinates, distance_m
from linjing_db import connect


SOURCE = 'https://www.lg.gov.cn/lglcjdb/gkmlpt/content/12/12935/mpost_12935453.html'
PERMISSION = 'https://www.ncac.gov.cn/xxfb/flfg/flfg_532/202103/t20210309_50530.html'
MAX_RESPONSE = 256 * 1024
ROOT = Path(__file__).resolve().parent
RESIDENTIAL_LIST = re.compile(
    r'(?:个居民小组(?:及|[，、；])|花园小区[，、；]?分别为|辖(?![^。；，]*个居民小组))\s*'
    r'([^。；，]{2,400}?)(?:\d+个)?花园小区'
)


def affiliations(page):
    result = {}
    for paragraph in re.findall(r'<p\b[^>]*>(.*?)</p>', page, re.I | re.S):
        line = html.unescape(re.sub(r'<[^>]+>', '', paragraph)).strip()
        heading = re.match(r'^([\u4e00-\u9fff]{1,12}?社区)(?:位于|地处|辖区范围)', line)
        if not heading:
            continue
        for listing in RESIDENTIAL_LIST.finditer(line):
            # Do not split a phase list in parentheses into separate place names.
            names = re.split(r'、(?![^()（）]*[)）])', listing.group(1))
            for name in names:
                result.setdefault(name.strip(), set()).add(heading.group(1))
    if len(result) < 10:
        raise ValueError('社区名录结构未识别。')
    return {name: next(iter(groups)) for name, groups in result.items() if len(groups) == 1}


def fetch_directory():
    user_agent = 'LinjingStudentPilot/1.0 (https://github.com/LianMin099/linjing)'
    if os.name == 'nt':
        # Use Windows TLS for the older Python installation on the project machine.
        curl = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'curl.exe'
        result = subprocess.run(
            [str(curl), '--fail', '--silent', '--max-time', '40', '--max-filesize',
             str(MAX_RESPONSE), '--user-agent', user_agent, SOURCE],
            stdout=subprocess.PIPE,
        )
        if result.returncode:
            raise ValueError('社区名录下载失败（curl 退出代码 {}）。'.format(result.returncode))
        data = result.stdout
    else:
        request = Request(SOURCE, headers={'User-Agent': user_agent})
        with urlopen(request, timeout=40) as response:
            data = response.read(MAX_RESPONSE + 1)
    if len(data) > MAX_RESPONSE:
        raise ValueError('社区名录响应超过 256 KiB。')
    return data


def stage_directory(db, data):
    directory = affiliations(data.decode('utf-8-sig'))
    school = json.loads((ROOT / 'samples/pilot_osm.json').read_text(encoding='utf-8'))['school']
    places = db.execute("SELECT * FROM places WHERE kind='community' ORDER BY id").fetchall()
    name_counts = Counter(place['name'] for place in places)
    candidates = []
    for place in places:
        name = place['name']
        affiliation = directory.get(name)
        if not affiliation or name_counts[name] != 1 or affiliation == place['administrative_community']:
            continue
        if distance_m(coordinates(school), coordinates(dict(place))) > 3000:
            continue
        candidates.append(dict(
            source_id=name, kind='community', name=name, address=place['address'],
            longitude=place['longitude'], latitude=place['latitude'],
            administrative_community=affiliation, collected_at=utc_now(),
            target_place_id=place['id'], target_version=place['version'],
        ))
    if not candidates:
        return 0
    dataset = dict(source_url=SOURCE, permission_url=PERMISSION, coordinate_system='WGS84',
                   school=school, places=candidates)
    job = create_upload_job(db, dataset, provider='longcheng')
    record = db.execute('SELECT status,candidate_count,error FROM collection_jobs WHERE id=?', (job,)).fetchone()
    if record['status'] != 'success':
        raise ValueError(record['error'] or '候选生成失败。')
    return record['candidate_count']


def main():
    parser = argparse.ArgumentParser(description='采集龙城街道公开社区名录，更新须由管理员审核。')
    parser.add_argument('--db', type=Path, required=True, help='已初始化的邻境 SQLite 文件')
    args = parser.parse_args()
    if not args.db.is_file():
        parser.error('请指定已初始化的邻境数据库。')
    try:
        data = fetch_directory()
        with closing(connect(str(args.db))) as db:
            ensure_tables(db)
            count = stage_directory(db, data)
        print('新增待审核 {} 条，原始响应 SHA-256 {}'.format(count, sha256(data).hexdigest()))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, '采集未完成：{}\n'.format(error))


if __name__ == '__main__':
    main()
