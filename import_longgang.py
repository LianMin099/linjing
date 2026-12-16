"""Import the validated Longgang handoff into a dedicated local database."""
import argparse
from collections import Counter
from contextlib import closing
import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from import_places import LONGGANG_SCOPE, coordinates, import_dataset, source_link, validate_dataset
from linjing_db import connect

DATASETS = {
    'community': 'data/扩展_龙岗区全量/住宅小区_全量.csv',
    'bank': 'data/银行营业网点.csv',
    'atm': 'data/ATM自助设备.csv',
}
PRICE = 'data/小区参考均价_龙岗区_官方2021-02-08.csv'
FEE = 'data/小区物业费_龙岗公租房通告标准_2026-09-01.csv'
SOURCE = 'https://www.openstreetmap.org/'
LICENSE = SOURCE + 'copyright'
EXPECTED = Counter(community=753, bank=59, atm=11)


def csv_rows(package, name):
    with (package / name).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def json_file(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def verify_manifest(package):
    manifest = {item['file']: item for item in json_file(package / 'data/data_manifest.json')['files']}
    for name in [*DATASETS.values(), PRICE, FEE]:
        contents = (package / name).read_bytes()
        entry = manifest[name]
        if len(contents) != entry['bytes'] or hashlib.sha256(contents).hexdigest() != entry['sha256']:
            raise ValueError('交接清单与文件不符：' + name)


def in_ring(point, ring):
    x, y = point
    inside = False
    previous = ring[-1]
    for current in ring:
        x1, y1 = previous
        x2, y2 = current
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y-y1) / (y2-y1) + x1:
            inside = not inside
        previous = current
    return inside


def in_polygon(point, polygon):
    return in_ring(point, polygon[0]) and not any(in_ring(point, ring) for ring in polygon[1:])


def district_check(package, school):
    record = json_file(package / 'sources/evidence/longgang_boundary_nominatim.json')
    if record['name'] != '龙岗区' or record['geojson']['type'] != 'MultiPolygon' or record['osm_id'] != 5664102:
        raise ValueError('交接包缺少指定的龙岗区边界')
    land = [polygon for polygon in record['geojson']['coordinates'] if in_polygon(coordinates(school), polygon)]
    if len(land) != 1:
        raise ValueError('未能识别含校园的龙岗区陆域边界')
    return lambda point: in_polygon(point, land[0])


def name_key(name):
    return re.sub(r'[·•・\s]', '', unicodedata.normalize('NFKC', name))


def number(value):
    parsed = Decimal(value)
    if not parsed.is_finite() or parsed <= 0:
        raise ValueError('资料金额无效')
    return format(parsed, 'f')


def maps(package):
    price = {(row['community_name'], row['reference_price_cny_m2'], row['source_url'])
             for row in csv_rows(package, PRICE) if row['reference_price_date'] == '2021-02-08'}
    fees = {(name_key(row['community_name']), row['property_fee_cny_m2_month'], row['source_url'])
            for row in csv_rows(package, FEE) if row['publication_date'] == '2026-09-01'}
    return price, fees


def convert(kind, row, prices, fees):
    id_pattern = r'OSM-RES:((?:way|relation)/[1-9][0-9]*)' if kind == 'community' else r'OSM:((?:node|way|relation)/[1-9][0-9]*)'
    identity = re.fullmatch(id_pattern, row['record_id'])
    if not identity or row['source_url'] != SOURCE + identity[1] or row['source_license'] != 'ODbL-1.0':
        raise ValueError('地点来源编号或许可无效：' + row['record_id'])
    if row['crs'] != 'EPSG:4326 (WGS 84)' or datetime.fromisoformat(row['source_retrieved_at']).utcoffset() is None:
        raise ValueError('缺少 WGS84 或采集时间')
    tags = json.loads(row['raw_tags_json'])
    expected_tag = ('landuse', 'residential') if kind == 'community' else ('amenity', kind)
    if tags.get(expected_tag[0]) != expected_tag[1]:
        raise ValueError('原始标注与地点分类不一致：' + row['record_id'])
    name = row['name'].strip() or ('ATM（名称未收录）' if kind == 'atm' else '')
    address = row['address'].strip()
    if address in ('', '未知', '待核对', '待核实'):
        address = '未知（待核对）'
    place = dict(source_id=identity[1], source_url=row['source_url'], permission_url=LICENSE,
                 collected_at=row['source_retrieved_at'], kind=kind, name=name, address=address,
                 longitude=float(row['longitude']), latitude=float(row['latitude']))
    if kind != 'community':
        place.update({key: row[key].strip() for key in ('phone','opening_hours','service_type') if row[key].strip()})
        return place
    value = row['reference_price_cny_m2']
    if value:
        key = (row['reference_price_matched_name'], value, source_link(row, 'reference_price_source_url'))
        if key not in prices or row['reference_price_date'] != '2021-02-08':
            raise ValueError('历史参考价无法与原始公告匹配：' + name)
        place['avg_price'] = number(value) + '元/㎡（2021-02-08 官方二手住房成交参考价）'
    fee = row['property_fee_cny_m2_month']
    if fee:
        key = (name_key(name), fee, source_link(row, 'property_fee_source_url'))
        if key not in fees or row['property_fee_standard_date'] != '2026-09-01':
            raise ValueError('物业费无法与公租房通告匹配：' + name)
        place['property_fee'] = number(fee) + '元/㎡·月（2026-09-01，仅适用于通告所列公租房批次房源，不等同于全小区物业费）'
    groups = {'公交站':'bus_stops','地铁出入口或站点':'subway_entrances','学校及幼儿园':'schools_kindergartens',
              '医疗及药店':'medical','商超及市场':'shopping','公园及游乐场':'parks'}
    counts = []
    for label, kind_key in groups.items():
        count = row['nearby_' + kind_key + '_1km'].strip()
        if count:
            if not re.fullmatch(r'[0-9]+', count):
                raise ValueError('周边设施计数无效：' + name)
            counts.append(label + ' ' + count + ' 处')
    if counts:
        place['amenity'] = '、'.join(counts) + '（OSM 参考点 1 公里内已收录标签统计，非官方认定）'
    return place


def build_batches(package, school):
    verify_manifest(package)
    area_check = district_check(package, school)
    prices, fees = maps(package)
    records = [(kind, row) for kind, file in DATASETS.items() for row in csv_rows(package, file)]
    if Counter(kind for kind, _ in records) != EXPECTED:
        raise ValueError('交接包数量与预期不符，未导入')
    batches, seen = [], set()
    for offset in range(0, len(records), 64):
        places, evidence = [], {}
        for kind, row in records[offset:offset + 64]:
            place = convert(kind, row, prices, fees)
            source_id = place['source_id']
            if source_id in seen:
                raise ValueError('重复 OSM 编号：' + source_id)
            seen.add(source_id)
            places.append(place)
            evidence[source_id] = (row['record_id'], row['source_url'], row['source_license'],
                                   row['source_retrieved_at'], row['raw_tags_json'],
                                   json.dumps(row, ensure_ascii=False, sort_keys=True))
        dataset = dict(coordinate_system='WGS84', source_url=SOURCE, permission_url=LICENSE, school=school, places=places)
        metadata, validated = validate_dataset(dataset, area_check=area_check)
        batches.append((metadata, validated, evidence))
    return batches


def run(database, batches):
    if database.exists():
        with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as existing:
            if not existing.execute("SELECT 1 FROM sqlite_master WHERE name='database_scope'").fetchone():
                raise ValueError('已有数据库不属于龙岗预览。请指定新的数据库路径')
            if existing.execute('SELECT name FROM database_scope').fetchall() != [(LONGGANG_SCOPE,)]:
                raise ValueError('已有数据库不属于龙岗预览')
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(str(database))) as db:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS database_scope(name TEXT PRIMARY KEY)')
            db.execute('INSERT OR IGNORE INTO database_scope VALUES (?)', (LONGGANG_SCOPE,))
        added = sum(import_dataset(db, metadata, rows, provenance=evidence) for metadata, rows, evidence in batches)
        inventory = dict(db.execute('SELECT kind,count(*) FROM places GROUP BY kind'))
        linked = db.execute('SELECT count(*) FROM place_import_evidence').fetchone()[0]
        if inventory != EXPECTED or linked != sum(EXPECTED.values()) or db.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('导入后库存或来源外键未通过核对')
        print('本次新增 {} 条。库存 {}。来源记录 {} 条。'.format(added, inventory, linked))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('--db', type=Path, required=True, help='新建或重跑独立龙岗预览库')
    args = parser.parse_args()
    try:
        school = json_file(Path(__file__).parent / 'samples/pilot_osm.json')['school']
        run(args.db, build_batches(args.package, school))
    except (OSError, ValueError, KeyError, InvalidOperation, sqlite3.Error) as error:
        parser.exit(1, '导入失败：{}\n'.format(error))


if __name__ == '__main__':
    main()
