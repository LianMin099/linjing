"""Check extended place fields on an upgraded legacy database and through candidate review."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from collection_jobs import create_upload_job, ensure_tables, review_candidate
from demo_web import pilot_page, pilot_filters, numeric_home_value, home_matches
from import_places import import_dataset, validate_dataset
from linjing_db import connect


def main():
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
            assert '第 2 / 2 页 · 共 12 条' in html
            assert '当前结果 · 15 处' in html and '第 2 / 2 页 · 共 15 条' in html
            assert '地图银行标记与当前页同步' in html and 'id="saved-places"' in html
            print('通过：筛选数值严格解析、未知值排除、银行排序/分页、小区筛选/分页。构造测试数据。')
            print('通过：旧库升级、扩展字段候选审核及页面展示、未知值保护、重复采集去重。数据为构造测试值。')


def verify_reviewed_expansion():
    from run_pilot import seed_reviewed_expansion
    from linjing_db import latest_verifications
    root=Path(__file__).parent
    with closing(connect(':memory:')) as db:
        ensure_tables(db)
        seed=json.loads((root/'samples/pilot_osm.json').read_text(encoding='utf-8'))
        import_dataset(db,*validate_dataset(seed),seed_only=True)
        assert seed_reviewed_expansion(db,root)==21
        assert dict(db.execute('SELECT kind,COUNT(*) FROM places GROUP BY kind').fetchall()) == {'community':27,'bank':2,'atm':1}
        assert db.execute("SELECT COUNT(*) FROM places WHERE version!=1").fetchone()[0]==0
        assert len(latest_verifications(db))==21
        assert db.execute('SELECT COUNT(*) FROM corrections').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM facility_feedback').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM collection_candidates').fetchone()[0]==0
        chosen=db.execute("SELECT id FROM places WHERE name='颐安·都会中央1期'").fetchone()[0]
        html=pilot_page(db,'test-only',3000,'',False,pilot_filters({'community':[str(chosen)]}))
        assert '27 个小区' in html and '资料来源已核对' in html and 'OSM区域代表点' in html
        with db: db.execute('UPDATE places SET version=2 WHERE id=?',(chosen,))
        assert seed_reviewed_expansion(db,root)==0 and chosen not in latest_verifications(db)
        assert db.execute('SELECT COUNT(*) FROM place_verifications').fetchone()[0]==21
        print('通过：21 条已有公开资料佐证的 OSM 小区扩充，30 条干净库存，启动重入不覆盖或重复核验。')


if __name__ == '__main__':
    main()
    verify_reviewed_expansion()
