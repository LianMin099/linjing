from pathlib import Path
import sqlite3,os,re,secrets,time,subprocess,sys,json
from http.cookiejar import CookieJar
from urllib.request import build_opener,HTTPCookieProcessor
from urllib.parse import urlencode
from urllib.error import HTTPError
from contextlib import closing
from backup_linjing import backup_database
from collection_jobs import COMMUNITY_NOTICE_SOURCES
from collect_longcheng import stage_community_notice

def main():
    offline = Path(sys.argv[2]) if len(sys.argv)>2 else None
    path=Path(sys.argv[1]).resolve()
    assert not path.exists()
    report=backup_database(Path('data/preview-longgang.sqlite'),path)
    assert report['inventory']=={'community':753,'bank':59,'atm':11}
    password=secrets.token_urlsafe(24)
    env={k:v for k,v in os.environ.items() if not k.startswith('LJ_')}
    env.update(LJ_ADMIN_CODE=password,PYTHONIOENCODING='utf8',PORT='0')
    with subprocess.Popen([sys.executable,'-B','run_pilot.py','--db',str(path)],env=env,stdout=subprocess.PIPE,encoding='utf8') as app:
        try:
            assert '龙岗区' in app.stdout.readline()
            url=re.search('http://127.0.0.1:[0-9]+',app.stdout.readline())[0]
            client=build_opener(HTTPCookieProcessor(CookieJar()))
            def page(route,**fields):
                with client.open(url+route,urlencode(fields).encode() if fields else None,timeout=12) as r:
                    return r.read().decode()
            def denied(status,route,**fields):
                try:page(route,**fields)
                except HTTPError as e:
                    assert e.code==status, e.code
                    return
                raise AssertionError(route)
            token=re.search('name="token" value="([^"]+)"',page('/?view=signin'))[1]
            form=dict(token=token,view='jobs',radius=3000)
            route='/notice-package' if offline else '/collect-notice'
            denied(403,route,**form,provider='longcheng')
            page('/login',**form,code=password)
            assert page('/?view=jobs').count('class="notice-card"')==3
            denied(403,route,token='wrong',provider='longcheng')
            denied(400,route,**form,provider='unknown')
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
                db.row_factory=sqlite3.Row
                used=set()
                full_review = offline and '--all' in sys.argv[3:]
                if full_review:
                    assert db.execute('select count(*) from collection_candidates').fetchone()[0] == 0
                for provider,(field,publisher) in COMMUNITY_NOTICE_SOURCES.items():
                    if offline:
                        raw=(offline/(provider+'.json')).read_text(encoding='utf8')
                        denied(400,route,**form,package=raw+' ')
                        result=page(route,**form,package=raw)
                        assert '离线导入完成' in result and '校验并生成候选' in result
                        denied(400,route,**form,package=raw)
                    else:
                        page(route,**form,provider=provider)
                    denied(400,route,**form,provider=provider)
                    for _ in range(110):
                        job=db.execute("select * from collection_jobs where provider=? order by id desc",(provider,)).fetchone()
                        if job and job['status'] in ('success','failed'):break
                        time.sleep(.5)
                    print(provider,job['status'],job['candidate_count'],job['error'],job['response_sha256'],flush=True)
                    if not job['candidate_count']:continue
                    batch=page('/?view=candidates&job_id='+str(job['id']))
                    if offline:
                        assert job['trigger']=='offline' and '离线导入' in batch
                        assert job['response_sha256']==json.loads(raw)['response_sha256']
                        assert job['candidate_count']==len(json.loads(raw)['facts'])
                    assert publisher in batch
                    candidates=db.execute("select * from collection_candidates where job_id=?",(job['id'],)).fetchall()
                    with closing(sqlite3.connect(':memory:')) as replay:
                        db.backup(replay)
                        replay.row_factory=sqlite3.Row
                        values={row['source_id']:json.loads(row['dataset_json'])['places'][0][field] for row in candidates}
                        assert stage_community_notice(replay,provider,candidates[0]['source_url'],values)==0
                    if full_review:
                        continue
                    c=next((row for row in candidates if row['source_id'] not in used),candidates[0])
                    item=json.loads(c['dataset_json'])['places'][0]
                    if offline:
                        assert item['collected_at']==json.loads(raw)['collected_at']
                    used.add(c['source_id'])
                    approval=dict(token=token,view='candidates',candidate_id=c['id'],decision='accept')
                    denied(400,'/candidate',**approval)
                    page('/candidate',**approval,permission_confirmed='yes')
                    after=db.execute("select * from places where id=?",(item['target_place_id'],)).fetchone()
                    assert after[field]==item[field] and after['version']==item['target_version']+1
                    assert db.execute('select 1 from place_changes where place_id=? and source_url=?',(after['id'],c['source_url'])).fetchone()
                    assert after[field] in page('/?'+urlencode(dict(view='homes',q=after['name'])))
                    print('approved',after['name'],after['version'],after[field],flush=True)
                assert db.execute('select count(*) from places').fetchone()[0]==823
                assert not db.execute('pragma foreign_key_check').fetchall()
                if full_review:
                    rows=db.execute("""SELECT c.*,j.provider FROM collection_candidates c
                        JOIN collection_jobs j ON c.job_id=j.id ORDER BY CASE j.provider
                        WHEN 'shenzhen_green_property' THEN 1 WHEN 'longcheng' THEN 2 ELSE 3 END,c.id""").fetchall()
                    assert len(rows)==23
                    expected={}
                    for c in rows:
                        item=json.loads(c['dataset_json'])['places'][0]
                        field=COMMUNITY_NOTICE_SOURCES[c['provider']][0]
                        approval=dict(token=token,view='candidates',candidate_id=c['id'],decision='accept')
                        denied(400,'/candidate',**approval)
                        page('/candidate',**approval,permission_confirmed='yes')
                        denied(400,'/candidate',**approval,permission_confirmed='yes')
                        expected.setdefault(item['target_place_id'],{})[field]=item[field]
                    assert len(expected)==20
                    for pid,values in expected.items():
                        row=db.execute('select * from places where id=?',(pid,)).fetchone()
                        assert all(row[k]==v for k,v in values.items())
                    assert db.execute("select count(*) from collection_candidates where status='accepted'").fetchone()[0]==23
                    assert db.execute('select count(*) from places').fetchone()[0]==823
                    assert not db.execute('pragma foreign_key_check').fetchall()
                    print('PASS HTTP 23 approvals, 20 communities, consent and duplicate guards')
                else:
                    assert len(used)==3
        finally:
            app.terminate()
            app.wait()

if __name__=='__main__':main()
