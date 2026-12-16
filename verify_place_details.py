"""Check extended place fields on an upgraded legacy database and through candidate review."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from collection_jobs import create_upload_job, ensure_tables, review_candidate
from demo_web import pilot_page, pilot_filters, numeric_home_value, home_matches
from import_places import import_dataset, validate_dataset
from linjing_db import connect
from migrate_longgang import file_hash, migrate, read_only
from natural_home_search import parse_deepseek, parse_local


def verify_location_hints():
    from live_map import location_hint
    center = dict(longitude=114, latitude=22)
    for (x, y), name in zip(((0,1),(1,1),(1,0),(1,-1),(0,-1),(-1,-1),(-1,0),(-1,1)),
                            ('正北','东北','正东','东南','正南','西南','正西','西北')):
        point = dict(longitude=114+x/100, latitude=22+y/100, address='未知（待核对）')
        assert location_hint(center, point) == '所选小区' + name + '方 · 地址待核实'
        assert point['address'] == '未知（待核对）'
    assert location_hint(center, dict(center, address='')) == '共用参考点 · 地址待核实'
    assert location_hint(center, dict(center, address='清辉路88号')) == '清辉路88号'


def main():
    verify_location_hints()
    sample = json.loads((Path(__file__).parent / 'samples/pilot_osm.json').read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='linjing-fields-') as directory:
        path = Path(directory) / 'legacy.sqlite'
        # Represent the old schema; opening the existing database must migrate it.
        with closing(sqlite3.connect(path)) as legacy:
            legacy.execute('''CREATE TABLE places (
                id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, address TEXT NOT NULL,
                longitude REAL NOT NULL, latitude REAL NOT NULL, source TEXT NOT NULL,
                version INTEGER NOT NULL DEFAULT 1, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)''')
            legacy.commit()
        with closing(connect(path)) as db:
            ensure_tables(db)
            import_dataset(db, *validate_dataset(sample))
            bank = next(p for p in sample['places'] if p['kind'] == 'bank')
            community = next(p for p in sample['places'] if p['kind'] == 'community')
            bank.update(opening_hours='测试 09:00–17:00', phone='测试电话', service_type='测试服务')
            community.update(built_year='测试年代', avg_price='测试价格（非事实）',
                             property_fee='测试物业费', amenity='测试配套')
            job_id = create_upload_job(db, sample)
            rows = db.execute("SELECT id FROM collection_candidates WHERE job_id=? AND status='pending' ORDER BY id",
                              (job_id,)).fetchall()
            for row in rows:
                review_candidate(db, row['id'], True)
            record = db.execute('SELECT * FROM places WHERE name=?', (bank['name'],)).fetchone()
            assert record['phone'] == '测试电话' and record['version'] == 2
            cid = db.execute('SELECT id FROM places WHERE name=?', (community['name'],)).fetchone()['id']
            html = pilot_page(db, 'test-only', 3000, '', False, {'community': str(cid), 'kind': 'all'})
            assert '测试年代' in html and '测试价格（非事实）' in html
            html = pilot_page(db, 'test-only', 3000, '', False, {'community': '4', 'kind': 'all'})
            assert '测试电话' in html and '网点服务资料' in html and '未知' in html
            bank['phone'] = '未知'
            bank['address'] = '未知（待核对）'
            import_dataset(db, *validate_dataset(sample))
            after = db.execute('SELECT * FROM places WHERE id=?', (record['id'],)).fetchone()
            assert after['phone'] == record['phone'] and after['address'] == record['address']
            assert after['version'] == record['version']
            # Repeat the same collection with a different observation timestamp.
            for place in sample['places']:
                place['collected_at'] = '2026-12-11T00:00:00Z'
            create_upload_job(db, sample)
            for place in sample['places']:
                place['collected_at'] = '2026-12-12T00:00:00Z'
            repeated_job = create_upload_job(db, sample)
            assert db.execute('SELECT candidate_count FROM collection_jobs WHERE id=?',
                              (repeated_job,)).fetchone()[0] == 0
            # Synthetic values only: strict numeric filtering excludes unknown or wrong units.
            assert numeric_home_value('2020年','built_year') == 2020
            assert numeric_home_value('45000元/㎡（2026年11月）','avg_price') == 45000
            assert numeric_home_value('45000元/月','avg_price') is None
            assert numeric_home_value('未知','built_year') is None
            assert not home_matches({'built_year':None,'avg_price':'未知'}, {'price_min':'10000'})
            assert home_matches({'built_year':'2020年','avg_price':'45000元/㎡（样本日期）'}, {'year_min':'2019','price_max':'50000'})
            # Isolate pagination verification from actual database and map traffic.
            center=db.execute("SELECT * FROM places WHERE kind='community' ORDER BY id LIMIT 1").fetchone()
            with db:
                for i in range(12):
                    db.execute("INSERT INTO places(kind,name,address,longitude,latitude,source) VALUES('bank',?,?,?,?,?)", ('分页测试银行%02d'%i,'测试地址',center['longitude'],center['latitude'],'test-only'))
                for i in range(12):
                    db.execute("INSERT INTO places(kind,name,address,longitude,latitude,source,built_year,avg_price) VALUES('community',?,?,?,?,?,?,?)", ('分页测试小区%02d'%i,'测试地址',center['longitude'],center['latitude'],'test-only','2020年','45000元/㎡（测试）'))
            filters=pilot_filters({'community':[str(center['id'])],'kind':['all'],'sort':['name'],'bank_page':['2'],'home_page':['2'],'year_min':['2019'],'price_max':['50000']})
            html=pilot_page(db,'test-only',3000,'',False,filters)
            homes=pilot_page(db,'test-only',3000,'',False,dict(filters,view='homes'))
            assert '第 2 / 2 页 · 共 12 条' in homes and 'id="saved-places"' not in homes
            assert '当前结果 · 15 处' in html and '第 2 / 2 页 · 共 15 条' in html
            assert '地图银行标记与当前页同步' in html and 'id="saved-places"' in html
            print('通过：筛选数值严格解析、未知值排除、银行排序/分页、小区筛选/分页。构造测试数据。')
            print('通过：旧库升级、扩展字段候选审核及页面展示、未知值保护、重复采集去重。数据为构造测试值。')


def verify_reference_price_dates():
    sample = json.loads((Path(__file__).parent / 'samples/pilot_osm.json').read_text(encoding='utf-8'))
    homes = [place for place in sample['places'] if place['kind'] == 'community']
    homes[0]['avg_price'] = '42000元/㎡（2021-02-08 官方二手住房成交参考价）'
    homes[1]['avg_price'] = '52000元/㎡'
    homes[2]['avg_price'] = '53000元/㎡（备注 2000-01-01）'
    with closing(connect(':memory:')) as db:
        ensure_tables(db)
        import_dataset(db, *validate_dataset(sample))
        stats = pilot_filters({'view': ['statistics']})
        page = pilot_page(db, 'test-only', 3000, '', False, stats)
        assert '参考价发布日 2021-02-08 ·' in page
        assert '参考价发布日 2000' not in page
        assert '有历史参考价记录的 1 个' in page
        directory = pilot_page(db, 'test-only', 3000, '', False, dict(stats, view='homes'))
        assert homes[0]['avg_price'] in directory
        assert homes[2]['avg_price'] not in directory
        db.execute('CREATE TABLE database_scope(name TEXT PRIMARY KEY)')
        db.execute("INSERT INTO database_scope VALUES ('longgang-handoff')")
        db.execute('CREATE TABLE place_import_evidence(place_id INTEGER PRIMARY KEY, record_json TEXT)')
        db.execute('INSERT INTO place_import_evidence SELECT id,? FROM places WHERE name=?',
                   (json.dumps({'reference_price_date': '2023-02-08'}), homes[0]['name']))
        page = pilot_page(db, 'test-only', 3000, '', False, stats)
        assert '参考价发布日 2023-02-08 ·' in page
        assert '参考价发布日 2000' not in page and '2021-02-08' not in page
        print('通过：参考价发布日期优先使用原始字段，旧记录仅解析括号内的日期。金额与备注中的年份不计入。')


def verify_migration_copy():
    sample = json.loads((Path(__file__).parent / 'samples/pilot_osm.json').read_text(encoding='utf-8'))
    old = next(row for row in sample['places'] if row['kind'] == 'community')
    extra = dict(old, source_id='way/99999', name='隔离迁移新增样本')
    old_update = dict(old, name='来源的新名称', longitude=old['longitude'] + 0.0001,
                      address='来源的新地址', avg_price='42000元/㎡（2021-02-08 官方二手住房成交参考价）')
    with TemporaryDirectory(prefix='linjing-migration-') as directory:
        backup = Path(directory) / 'backup.sqlite'
        output = Path(directory) / 'migration.sqlite'
        with closing(connect(backup)) as db:
            import_dataset(db, *validate_dataset(sample))
            ensure_tables(db)
            create_upload_job(db, dict(sample, places=[extra]))
            before = db.execute('SELECT * FROM places WHERE name=?', (old['name'],)).fetchone()
            candidate = tuple(db.execute('SELECT * FROM collection_candidates').fetchone())
        digest = file_hash(backup)
        metadata, rows = validate_dataset(dict(sample, places=[old_update, extra]))
        evidence = {row[0]: (row[0], sample['source_url'], 'ODbL-1.0',
                             '2026-12-16T00:00:00Z', '{}', '{}') for row in rows}
        batches = [(metadata, rows, evidence)]
        assert migrate(backup, output, batches)['added'] == 1
        migrated = file_hash(output)
        assert migrate(backup, output, batches)['added'] == 0
        assert file_hash(backup) == digest and file_hash(output) == migrated
        with closing(read_only(output)) as db:
            db.row_factory = sqlite3.Row
            after = db.execute('SELECT * FROM places WHERE id=?', (before['id'],)).fetchone()
            protected = ('name', 'address', 'longitude', 'latitude', 'version', 'updated_at')
            assert all(after[key] == before[key] for key in protected)
            assert after['avg_price'] == old_update['avg_price']
            assert tuple(db.execute('SELECT * FROM collection_candidates').fetchone()) == candidate
            assert db.execute('SELECT COUNT(*) FROM place_import_evidence').fetchone()[0] == 2
        try:
            migrate(backup, backup, batches)
        except ValueError:
            pass
        else:
            raise AssertionError('迁移禁止覆盖输入备份')
        print('通过：迁移另建副本、保留地点身份及候选、补空白资料，重跑零写入。')


def verify_natural_home_search():
    known = ('中海康城花园', '中海康城花园二期')
    good = {
        '3 公里内有 ATM、1 公里内有银行、参考价不超过 5 万的小区':
            {'atm_radius': 3000, 'bank_radius': 1000, 'price_max': 50000},
        '找中海康城': {'q':'中海康城'},
        '500 米内有 ATM': {'atm_radius':500},
        '半公里内有银行': {'bank_radius':500},
        '两公里内有ATM': {'atm_radius':2000},
        '1km内有ATM': {'atm_radius':1000},
        '二千米内有银行': {'bank_radius':2000},
        '一公里内有银行网点': {'bank_radius':1000},
        '３公里内有ＡＴＭ': {'atm_radius':3000},
        '1公里内有银行和ATM': {'bank_radius':1000,'atm_radius':1000},
        '1公里内有ATM和银行': {'bank_radius':1000,'atm_radius':1000},
        '1公里内至少有ATM': {'atm_radius':1000},
        '找中海康城，同时1公里内有ATM。': {'q':'中海康城','atm_radius':1000},
        '小区名称：龙岗不存在的地方': {'q':'龙岗不存在的地方'},
        '价格不超过5万、1公里内有ATM': None,
        '参考价不少于4.5万元': {'price_min':45000},
        '历史参考价50,000到60,000元/㎡': {'price_min':50000,'price_max':60000},
        '参考价5万至6万': {'price_min':50000,'price_max':60000},
        '官方历史参考价≤5万元/平方米': {'price_max':50000},
        '参考价不少于4万且参考价至多6万': {'price_min':40000,'price_max':60000},
        '2公里内有ATM且500米内有ATM': {'atm_radius':500},
        '找性价比高的小区': None,
        '2.5公里内有ATM': None,
        '1公里内没有银行': None,
        '1公里内有银行或ATM': None,
        '参考价6万到5万': None,
        '参考价5万到6': None,
        '1公里内有银行、附近小学排名': None,
    }
    for question, expected in good.items():
        try:
            result = parse_local(question, known)
        except ValueError:
            result = None
        assert result == expected, (question, result, expected)
    response = MagicMock()
    response.__enter__.return_value = response
    valid = {'choices': [{'finish_reason':'stop','message':{'content':'{"atm_radius": 500}'}}]}
    response.read.return_value = json.dumps(valid).encode()
    with patch('natural_home_search.build_opener') as opener:
        opener.return_value.open.return_value = response
        assert parse_deepseek('500米内有ATM', 'test-only') == {'atm_radius':500}
        request = opener.return_value.open.call_args[0][0]
        assert request.full_url == 'https://api.deepseek.com/chat/completions'
        valid['choices'][0]['message']['content'] = '{"bank_radius": 2500}'
        response.read.return_value = json.dumps(valid).encode()
        try:
            parse_deepseek('2500米内有银行', 'test-only')
        except ValueError:
            pass
        else:
            raise AssertionError('模型无法提交超出白名单的距离')
    print('通过：28 条中文查询，验证歧义、矛盾和超范围处理；模型请求及输出校验使用本机替身。')


def verify_reviewed_expansion():
    from run_pilot import seed_reviewed_expansion
    from linjing_db import latest_verifications
    root=Path(__file__).parent
    with closing(connect(':memory:')) as db:
        ensure_tables(db)
        seed=json.loads((root/'samples/pilot_osm.json').read_text(encoding='utf-8'))
        import_dataset(db,*validate_dataset(seed),seed_only=True)
        assert seed_reviewed_expansion(db,root)==25
        assert dict(db.execute('SELECT kind,COUNT(*) FROM places GROUP BY kind').fetchall()) == {'community':27,'bank':5,'atm':2}
        assert db.execute("SELECT COUNT(*) FROM places WHERE version=2").fetchone()[0]==3
        assert len(latest_verifications(db))==28
        assert db.execute('SELECT COUNT(*) FROM corrections').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM facility_feedback').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM collection_candidates').fetchone()[0]==0
        chosen=db.execute("SELECT id FROM places WHERE name='颐安·都会中央1期'").fetchone()[0]
        html=pilot_page(db,'test-only',3000,'',False,pilot_filters({'community':[str(chosen)]}))
        assert '27 个小区' in html and '资料来源已核对' in html and 'OSM区域代表点' in html
        with db: db.execute('UPDATE places SET version=2 WHERE id=?',(chosen,))
        assert seed_reviewed_expansion(db,root)==0 and chosen not in latest_verifications(db)
        assert db.execute('SELECT COUNT(*) FROM place_verifications').fetchone()[0]==28
        print('通过：34 条库存，28 条当前版本资料核对记录，启动重入不覆盖或重复核验。')


def verify_existing_pilot():
    from run_pilot import seed_reviewed_expansion
    from linjing_db import record_verification
    root = Path(__file__).parent
    samples = root / 'samples'
    seed = json.loads((samples / 'pilot_osm.json').read_text(encoding='utf-8'))
    expansion = json.loads((samples / 'finals_reviewed_osm.json').read_text(encoding='utf-8'))
    old = [row for row in expansion['places'] if row['kind'] == 'community']
    for row in old:
        row.pop('amenity', None)
    with closing(connect(':memory:')) as db:
        ensure_tables(db)
        import_dataset(db, *validate_dataset(seed))
        import_dataset(db, *validate_dataset(dict(expansion, places=old)))
        home = db.execute("SELECT id FROM places WHERE name='颐安·都会中央3期'").fetchone()[0]
        record_verification(db, home, 'source_checked',
            'https://www.lg.gov.cn/xxgk/zwgk/xzzf/ssjygk/ccjgqkgs/content/post_10129618.html',
            '卫生抽查公示包含三期物业地址红棉路211号；仅作核对依据。 坐标为OSM区域代表点，非实地核验。')
        with db:
            db.execute("UPDATE places SET version=2, address='人工修订' WHERE name='中信银行深圳港中大支行'")
        assert seed_reviewed_expansion(db, root) == 4
        assert db.execute("SELECT COUNT(*) FROM places WHERE address='人工修订' AND version=2").fetchone()[0] == 1
        assert '荷坳支行' in db.execute('SELECT amenity FROM places WHERE id=?', (home,)).fetchone()[0]
        filters = pilot_filters({'community': [str(home)], 'kind': ['bank']})
        html = pilot_page(db, 'test', 3000, '', False, filters, {'js_key': 'test', 'web_key': 'test'})
        assert '0755-28696048' in html and '同一参考点' in html and 'id="live-map"' in html
        assert '0755-82816788' in html and '0755-28407465' in html
        assert '中信银行 ATM（港中大深圳上园）' not in html
        filters = pilot_filters({'community': [str(home)], 'kind': ['atm']})
        html = pilot_page(db, 'test', 3000, '', False, filters)
        assert '中信银行 ATM（港中大深圳上园）' in html and '0755-28696048' not in html
        changes = db.total_changes
        assert seed_reviewed_expansion(db, root) == 0 and db.total_changes == changes
        print('通过：原 30 条升级、已有修订保护、同点提示、银行与 ATM 分筛、再次加载零写入。')


if __name__ == '__main__':
    main()
    verify_reference_price_dates()
    verify_migration_copy()
    verify_natural_home_search()
    verify_reviewed_expansion()
    verify_existing_pilot()
