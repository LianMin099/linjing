"""Fetch a bounded OSM candidate dataset. No automatic database writes."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import socket
import ssl

from import_places import coordinates, distance_m, validate_dataset

# This provider explicitly permits application access (including non-editing apps).
ENDPOINT = 'https://overpass.private.coffee/api/interpreter'
PROVIDER_TERMS = 'https://overpass.private.coffee/'
PROVIDERS = {
    'privatecoffee': ENDPOINT,
    'vk': 'https://maps.vk.com/osm/tools/overpass/api/interpreter',
}
REQUEST_TIMEOUT = 90


def provider_endpoint():
    provider = os.environ.get('LJ_OSM_PROVIDER', 'privatecoffee')
    if provider not in PROVIDERS:
        raise CollectionError('OSM 采集服务配置无效；请选择受支持的固定服务。')
    return PROVIDERS[provider]


class CollectionError(ValueError):
    """Safe, user-facing diagnosis of an upstream collection failure."""
SOURCE = 'https://www.openstreetmap.org/'
LICENSE = SOURCE + 'copyright'
MAX_RESPONSE = 2 * 1024 * 1024
BATCH_LIMIT = 60
ROOT = Path(__file__).resolve().parent


def build_query(school, target=None):
    lon, lat = coordinates(target or school)
    if target and distance_m(coordinates(school), (lon, lat)) > 3000:
        raise CollectionError('采集区域不在校园试点内。')
    around = 'around:{},{:.7f},{:.7f}'.format(1000 if target else 3000, lat, lon)
    # Named residential land use is a candidate for a community, not a verified entrance.
    return ('[out:json][timeout:60];('
            'nwr(' + around + ')["amenity"~"^(bank|atm)$"];'
            'nwr(' + around + ')["landuse"="residential"]["name"];'
            ');out center;')


def clean_text(value):
    return ' '.join(value.split())[:200] if isinstance(value, str) else ''


def to_dataset(payload, school, target=None):
    if not isinstance(payload, dict) or payload.get('remark') or not isinstance(payload.get('elements'), list):
        raise ValueError('OSM 响应不完整或包含服务端错误。')
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    center = coordinates(school)
    rows = {}
    for entry in payload['elements']:
        if not isinstance(entry, dict):
            continue
        typ, ident = entry.get('type'), entry.get('id')
        if typ not in ('node', 'way', 'relation') or type(ident) is not int or ident <= 0:
            continue
        tags = entry.get('tags')
        if not isinstance(tags, dict):
            continue
        kind = tags.get('amenity')
        if kind not in ('bank', 'atm'):
            if tags.get('landuse') != 'residential':
                continue
            kind = 'community'
        name = clean_text(tags.get('name:zh') or tags.get('name'))
        if not name:
            continue
        point = entry if typ == 'node' else entry.get('center')
        if not isinstance(point, dict):
            continue
        row = {'longitude': point.get('lon'), 'latitude': point.get('lat')}
        try:
            if distance_m(center, coordinates(row)) > 3000 or (target and distance_m(coordinates(target), coordinates(row)) > 1000):
                continue
        except ValueError:
            continue
        source_id = '{}/{}'.format(typ, ident)
        address = clean_text(tags.get('addr:full')) or ' '.join(
            filter(None, [clean_text(tags.get('addr:street')), clean_text(tags.get('addr:housenumber'))]))
        row.update(source_id=source_id, kind=kind, name=name, address=address or '未知（待核对）',
                   source_url=SOURCE + source_id, permission_url=LICENSE,
                   coordinate_system='WGS84', collected_at=now)
        if kind in ('bank', 'atm'):
            for key, raw in (('opening_hours', tags.get('opening_hours')),
                             ('phone', tags.get('contact:phone') or tags.get('phone'))):
                value = clean_text(raw)
                if value:
                    row[key] = value
        rows[source_id] = row
    ordered = sorted(rows.values(), key=lambda x: (x['kind'], distance_m(center, coordinates(x)), x['source_id']))
    if not ordered:
        raise ValueError('本次没有可核对的具名候选，不生成空数据集。')
    return {'coordinate_system': 'WGS84', 'source_url': SOURCE, 'permission_url': LICENSE,
            'school': school, 'places': ordered[:BATCH_LIMIT]}


def fetch(school, target=None):
    request = Request(provider_endpoint(), data=urlencode({'data': build_query(school, target)}).encode('ascii'),
                      headers={'User-Agent': 'LinjingStudentPilot/1.0 (https://github.com/LianMin099/linjing)',
                               'Content-Type': 'application/x-www-form-urlencoded',
                               'Accept': 'application/json'})
    # One request, no automatic retries. Bound response size and wait time.
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            data = response.read(MAX_RESPONSE + 1)
    except HTTPError as exc:
        raise CollectionError('OSM 服务返回 HTTP {}；未保存候选。'.format(exc.code)) from None
    except (socket.timeout, TimeoutError):
        raise CollectionError('OSM 服务请求超时；未保存候选。') from None
    except URLError as exc:
        if isinstance(exc.reason, ssl.SSLError):
            raise CollectionError('OSM 服务证书校验失败；未保存候选。') from None
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise CollectionError('OSM 服务请求超时；未保存候选。') from None
        raise CollectionError('OSM 服务网络连接失败；未保存候选。') from None
    if len(data) > MAX_RESPONSE:
        raise CollectionError('OSM 响应超过 2 MiB，停止处理。')
    try:
        return to_dataset(json.loads(data), school, target)
    except (UnicodeError, ValueError) as exc:
        if isinstance(exc, (json.JSONDecodeError, UnicodeError)):
            # Never expose raw upstream HTML, internal paths or arbitrary reflected text.
            if b'osm3s_osm_base' in data and b'runtime error' in data.lower():
                raise CollectionError('OSM 服务端数据库不可用；未保存候选。') from None
            raise CollectionError('OSM 服务未返回有效 JSON（可能是网关或服务异常）；未保存候选。') from None
        raise CollectionError(str(exc)) from None


def main():
    parser = argparse.ArgumentParser(description='低频获取 OSM 试点候选，不自动入库。')
    parser.add_argument('--output', type=Path, required=True, help='候选 JSON 文件（建议在 data/ 下）')
    args = parser.parse_args()
    try:
        if args.output.exists():
            raise ValueError('输出文件已存在，请使用新的文件名。')
        school = json.loads((ROOT / 'samples' / 'pilot_osm.json').read_text(encoding='utf-8'))['school']
        dataset = fetch(school)
        validate_dataset(dataset)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8') as target:
            json.dump(dataset, target, ensure_ascii=False, indent=2)
        counts = {kind: sum(p['kind'] == kind for p in dataset['places']) for kind in ('bank', 'atm', 'community')}
        print('获取具名候选：银行 {}、ATM {}、住宅区域 {}。未入库、未核验。'.format(
            counts['bank'], counts['atm'], counts['community']))
    except (ValueError, OSError) as exc:
        parser.exit(1, '获取失败：{}\n'.format(str(exc)[:160]))


if __name__ == '__main__':
    main()
