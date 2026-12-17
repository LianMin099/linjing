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
import socket
import sqlite3
import ssl
import subprocess
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from collection_jobs import COMMUNITY_NOTICE_SOURCES, create_upload_job, run_job, ensure_tables, utc_now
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


def _http_failure(status):
    hint = {
        401: '需要授权，请暂停采集',
        403: '访问被拒绝，请核实来源访问限制和托管出口',
        404: '未找到文件，请核实公告地址',
        410: '文件已移除，请核实来源',
        429: '请求受限，请暂停采集并遵守来源限频',
    }.get(status, '服务或网关异常，请稍后核实' if 500 <= status < 600 else '请核实来源和网络')
    return ValueError('公开资料下载失败（HTTP {}）。{}'.format(status, hint))


def fetch_public_document(url, max_response):
    user_agent = 'LinjingStudentPilot/1.0 (https://github.com/LianMin099/linjing)'
    if os.name == 'nt':
        # Use Windows TLS for the older Python installation on the project machine.
        curl = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'curl.exe'
        result = subprocess.run(
            [str(curl), '--fail', '--silent', '--max-time', '40', '--max-filesize',
             str(max_response), '--user-agent', user_agent, '--write-out', '%{http_code}', url],
            stdout=subprocess.PIPE,
        )
        data, code = result.stdout[:-3], result.stdout[-3:]
        if code.isdigit() and 300 <= int(code) <= 599:
            raise _http_failure(int(code))
        if result.returncode:
            raise ValueError('公开资料下载失败（curl 退出代码 {}）。'.format(result.returncode))
        if len(code) != 3 or not code.isdigit() or not 200 <= int(code) < 300:
            raise ValueError('公开资料下载未返回有效的 HTTP 状态码。')
    else:
        request = Request(url, headers={'User-Agent': user_agent})
        try:
            with urlopen(request, timeout=40) as response:
                data = response.read(max_response + 1)
        except HTTPError as exc:
            exc.close()
            raise _http_failure(exc.code) from None
        except (URLError, OSError) as exc:
            reason = getattr(exc, 'reason', exc)
            hint = '连接失败'
            if isinstance(reason, ssl.SSLError):
                hint = 'TLS 连接失败，请核实证书和网络'
            elif isinstance(reason, socket.gaierror):
                hint = 'DNS 解析失败，请核实网络'
            elif isinstance(reason, (socket.timeout, TimeoutError)):
                hint = '连接或读取超时'
            raise ValueError('公开资料下载失败（{}）。'.format(hint)) from None
    if len(data) > max_response:
        raise ValueError('公开资料响应超过 {} KiB。'.format(max_response // 1024))
    return data


def fetch_directory():
    return fetch_public_document(SOURCE, MAX_RESPONSE)


def stage_community_notice(db, provider, source_url, values, job=None, collected_at=None):
    field = COMMUNITY_NOTICE_SOURCES[provider][0]
    school = json.loads((ROOT / 'samples/pilot_osm.json').read_text(encoding='utf-8'))['school']
    places = db.execute("SELECT * FROM places WHERE kind='community' ORDER BY id").fetchall()
    name_counts = Counter(place['name'] for place in places)
    candidates = []
    for place in places:
        name = place['name']
        value = values.get(name)
        if not value or name_counts[name] != 1 or value == place[field]:
            continue
        if distance_m(coordinates(school), coordinates(dict(place))) > 3000:
            continue
        candidates.append(dict(
            source_id=name, kind='community', name=name, address=place['address'],
            longitude=place['longitude'], latitude=place['latitude'],
            collected_at=collected_at or utc_now(), **{field: value},
            target_place_id=place['id'], target_version=place['version'],
        ))
    if not candidates:
        if job is not None:
            with db:
                db.execute("UPDATE collection_jobs SET status='success',finished_at=?,run_count=1 WHERE id=?", (utc_now(),job))
        return 0
    dataset = dict(source_url=source_url, permission_url=PERMISSION, coordinate_system='WGS84',
                   school=school, places=candidates)
    if job is None:
        job = create_upload_job(db, dataset, provider=provider)
    else:
        run_job(db, job, dataset)
    record = db.execute('SELECT status,candidate_count,error FROM collection_jobs WHERE id=?', (job,)).fetchone()
    if record['status'] != 'success':
        raise ValueError(record['error'] or '候选生成失败。')
    return record['candidate_count']


def stage_directory(db, data):
    return stage_community_notice(db, 'longcheng', SOURCE, affiliations(data.decode('utf-8-sig')))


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
