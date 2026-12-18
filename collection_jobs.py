"""限定来源的采集任务和人工确认入库。"""
import json
from pathlib import Path
import sqlite3
from datetime import datetime, timedelta, timezone

from import_places import has_longgang_handoff, import_dataset, validate_dataset
from linjing_db import distance_m


MAX_BYTES = 65536
COMMUNITY_NOTICE_SOURCES = {
    'longcheng': ('administrative_community', '龙城街道办事处'),
    'longgang_education': ('primary_school_notice', '龙岗区教育局'),
    'shenzhen_green_property': ('green_property_rating', '深圳市住房和建设局'),
}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def ensure_tables(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS collection_jobs (
            id INTEGER PRIMARY KEY,
            source_type TEXT NOT NULL CHECK(source_type IN ('upload','local_json')),
            source_path TEXT,
            interval_minutes INTEGER,
            status TEXT NOT NULL CHECK(status IN ('pending','running','success','failed')),
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            next_run_at TEXT,
            candidate_count INTEGER NOT NULL DEFAULT 0,
            error TEXT,
            run_count INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS collection_candidates (
            id INTEGER PRIMARY KEY,
            job_id INTEGER NOT NULL REFERENCES collection_jobs(id),
            source_url TEXT NOT NULL,
            source_id TEXT NOT NULL,
            dataset_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending','accepted','rejected')),
            created_at TEXT NOT NULL,
            reviewed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS collection_candidates_status ON collection_candidates(status);
    ''')
    if 'response_sha256' not in {r[1] for r in db.execute('PRAGMA table_info(collection_jobs)')}:
        with db:
            db.execute('ALTER TABLE collection_jobs ADD COLUMN response_sha256 TEXT')
    if 'provider' not in {r[1] for r in db.execute('PRAGMA table_info(collection_jobs)')}:
        with db:
            db.execute('ALTER TABLE collection_jobs ADD COLUMN provider TEXT')
    if 'trigger' not in {r[1] for r in db.execute('PRAGMA table_info(collection_jobs)')}:
        with db:
            db.execute("ALTER TABLE collection_jobs ADD COLUMN trigger TEXT NOT NULL DEFAULT 'manual'")
    if 'target_community_id' not in {r[1] for r in db.execute('PRAGMA table_info(collection_jobs)')}:
        with db:
            db.execute('ALTER TABLE collection_jobs ADD COLUMN target_community_id INTEGER REFERENCES places(id)')


def eligible_campus_regions(db):
    """In the district database, only campus-area origins can schedule OSM work."""
    if not has_longgang_handoff(db):
        return None
    school = db.execute("SELECT school_longitude,school_latitude FROM place_imports LIMIT 1").fetchone()
    if school is None:
        return set()
    locations = db.execute("SELECT id,longitude,latitude FROM places WHERE kind='community'")
    return {row['id'] for row in locations if distance_m(school, (row['longitude'],row['latitude'])) <= 3000}


def enqueue_osm(db, retry_id=None, target_community_id=None, trigger="manual"):
    if trigger not in ("manual", "scheduled"):
        raise ValueError("Invalid task trigger")
    # Keep legacy source_type constraints; provider distinguishes external jobs.
    # At most one real query per five minutes, including failed queries.
    with db:
        last = db.execute("SELECT status, started_at FROM collection_jobs WHERE provider='osm' ORDER BY id DESC LIMIT 1").fetchone()
        if last and last['status'] in ('pending', 'running'):
            raise ValueError('已有 OSM 采集任务正在等待或执行。')
        latest = db.execute("SELECT MAX(started_at) FROM collection_jobs WHERE provider='osm'").fetchone()[0]
        if latest and datetime.fromisoformat(latest) > datetime.now(timezone.utc) - timedelta(minutes=5):
            raise ValueError('OSM 采集间隔至少 5 分钟，请稍后再试。')
        if retry_id is not None:
            prior = db.execute("SELECT target_community_id FROM collection_jobs WHERE id=? AND provider='osm' AND status='failed'", (retry_id,)).fetchone()
            if prior is None:
                raise ValueError('只能重试失败的 OSM 任务。')
            target_community_id = prior['target_community_id']
        if target_community_id is not None and not db.execute("SELECT 1 FROM places WHERE id=? AND kind='community'", (target_community_id,)).fetchone():
            raise ValueError('采集区域小区不存在。')
        if target_community_id is not None:
            allowed = eligible_campus_regions(db)
            if allowed is not None and target_community_id not in allowed:
                raise ValueError('该小区在校园采集范围外。龙岗区已收录资料仍可查询。')
        job = db.execute("INSERT INTO collection_jobs(source_type,provider,status,created_at,target_community_id,trigger) VALUES ('upload','osm','pending',?,?,?)", (utc_now(), target_community_id, trigger))
        return job.lastrowid



def priority_due_regions(db):
    """Rank regions by demand and compute due times from the most recent task."""
    from linjing_db import priority_queue
    now = datetime.now(timezone.utc)
    result = []
    allowed = eligible_campus_regions(db)
    for region in priority_queue(db, allowed):
        interval = 60 if region['feedback'] else 360 if region['searches'] >= 5 else 1440
        last = db.execute("""SELECT MAX(started_at) FROM collection_jobs
            WHERE provider='osm' AND target_community_id=?""", (region['id'],)).fetchone()[0]
        due = not last or datetime.fromisoformat(last) <= now - timedelta(minutes=interval)
        result.append(dict(region, interval=interval, due=due))
    return result


def enqueue_priority_osm(db, trigger="manual"):
    for region in priority_due_regions(db):
        if region['due']:
            return enqueue_osm(db, target_community_id=region['id'], trigger=trigger), region['name']
    raise ValueError('各小区尚未到建议更新间隔，请稍后再试。')



def schedule_due_osm(db):
    """Opt-in scheduler; at most one upstream task/hour globally, no catch-up burst."""
    now = datetime.now(timezone.utc)
    last = db.execute("SELECT status,started_at FROM collection_jobs WHERE provider='osm' ORDER BY id DESC LIMIT 1").fetchone()
    if last and (last['status'] in ('pending','running') or
                 (last['started_at'] and datetime.fromisoformat(last['started_at']) > now - timedelta(hours=1))):
        return None
    # Do not start a new automatic job while the prior batch awaits review; manual stays available.
    if db.execute("SELECT COUNT(*) FROM collection_candidates WHERE status='pending'").fetchone()[0] >= 60:
        return None
    # A transient timeout can use the next hourly slot once. Never spin
    # inside a request or bypass the global frequency and backlog guards.
    recent = db.execute("""SELECT id,status,target_community_id,error,trigger
        FROM collection_jobs WHERE provider='osm' ORDER BY id DESC LIMIT 2""").fetchall()
    if recent:
        job = recent[0]
        target = job['target_community_id']
        transient = any(s in (job['error'] or '') for s in ('HTTP 504','请求超时'))
        repeated = len(recent)>1 and recent[1]['target_community_id']==target and recent[1]['status']=='failed'
        if (job['status']=='failed' and job['trigger']=='scheduled' and target is not None
                and transient and not repeated and db.execute(
                    "SELECT 1 FROM places WHERE id=? AND kind='community'",(target,)).fetchone()):
            return enqueue_osm(db,retry_id=job['id'],trigger='scheduled')
    try:
        return enqueue_priority_osm(db, trigger='scheduled')[0]
    except ValueError:
        return None


def recover_osm(db):
    with db:
        db.execute("UPDATE collection_jobs SET status='failed',finished_at=?,error='进程中断，请重新采集。' WHERE provider='osm' AND status='running'", (utc_now(),))


def claim_osm(db):
    with db:
        job = db.execute("SELECT id FROM collection_jobs WHERE provider='osm' AND status='pending' ORDER BY id LIMIT 1").fetchone()
        if job:
            db.execute("UPDATE collection_jobs SET status='running',started_at=?,run_count=run_count+1 WHERE id=?", (utc_now(), job['id']))
            return job['id']
    return None


def finish_osm(db, job_id, dataset=None, error=None):
    job = db.execute("SELECT status FROM collection_jobs WHERE id=? AND provider='osm'", (job_id,)).fetchone()
    if not job or job['status'] != 'running':
        raise ValueError('外部采集任务状态无效。')
    try:
        if error is not None:
            raise ValueError(error)
        with db:
            count = _stage(db, job_id, dataset)
            db.execute("UPDATE collection_jobs SET status='success',finished_at=?,candidate_count=?,error=NULL WHERE id=?", (utc_now(), count, job_id))
        return True
    except (ValueError, sqlite3.Error) as exc:
        with db:
            db.execute("UPDATE collection_jobs SET status='failed',finished_at=?,error=? WHERE id=?", (utc_now(), str(exc)[:240], job_id))
        return False


def create_file_job(db, source_path, interval_minutes=None):
    path = Path(source_path).resolve()
    if path.suffix.lower() != '.json':
        raise ValueError('采集来源必须是本机 JSON 文件。')
    if interval_minutes is not None and not 1 <= interval_minutes <= 10080:
        raise ValueError('采集间隔必须在 1 至 10080 分钟之间。')
    now = utc_now()
    with db:
        result = db.execute('''INSERT INTO collection_jobs
            (source_type,source_path,interval_minutes,status,created_at,next_run_at)
            VALUES ('local_json',?,?,?,?,?)''', (str(path), interval_minutes, 'pending', now, now))
    return result.lastrowid


def create_upload_job(db, dataset, provider=None):
    now = utc_now()
    with db:
        result = db.execute('''INSERT INTO collection_jobs
            (source_type,status,created_at,provider) VALUES ('upload','pending',?,?)''', (now, provider))
    run_job(db, result.lastrowid, dataset)
    return result.lastrowid


def _stage(db, job_id, dataset):
    metadata, rows = validate_dataset(dataset)
    source = metadata[0]
    originals = {item['source_id'].strip(): item for item in dataset['places']}
    count = 0
    for external_id, kind, name, address, longitude, latitude, details in rows:
        item = dict(originals[external_id])
        item.update(source_id=external_id, kind=kind, name=name, address=address,
                    longitude=longitude, latitude=latitude)
        one = dict(dataset, places=[item])
        payload = json.dumps(one, ensure_ascii=False, sort_keys=True)
        latest = db.execute('''SELECT id,dataset_json,status FROM collection_candidates
            WHERE source_url=? AND source_id=? ORDER BY id DESC LIMIT 1''',
            (source, external_id)).fetchone()
        # Fetch timestamps are evidence, not changes in place attributes.
        if latest:
            prior = json.loads(latest['dataset_json'])
            def comparable(snapshot):
                snapshot = dict(snapshot)
                snapshot['places'] = [dict(record, collected_at=None) for record in snapshot['places']]
                return snapshot
            if comparable(prior) == comparable(one):
                continue
        if latest and latest['status'] == 'pending':
            if latest['dataset_json'] != payload:
                db.execute('UPDATE collection_candidates SET dataset_json=?,job_id=?,created_at=? WHERE id=?',
                           (payload, job_id, utc_now(), latest['id']))
                count += 1
            continue
        db.execute('''INSERT INTO collection_candidates
            (job_id,source_url,source_id,dataset_json,created_at) VALUES (?,?,?,?,?)''',
            (job_id, source, external_id, payload, utc_now()))
        count += 1
    return count


def run_job(db, job_id, dataset=None):
    job = db.execute('SELECT * FROM collection_jobs WHERE id=?', (job_id,)).fetchone()
    if job is None:
        raise ValueError('采集任务不存在。')
    if job['status'] == 'running':
        raise ValueError('采集任务正在执行。')
    with db:
        db.execute('''UPDATE collection_jobs SET status='running',started_at=?,finished_at=NULL,
            error=NULL,run_count=run_count+1 WHERE id=?''', (utc_now(), job_id))
    try:
        if job['source_type'] == 'local_json':
            path = Path(job['source_path'])
            if path.stat().st_size > MAX_BYTES:
                raise ValueError('来源文件超过 64 KB。')
            dataset = json.loads(path.read_text(encoding='utf-8-sig'))
        elif dataset is None:
            raise ValueError('上传任务重试需重新提交文件。')
        if not isinstance(dataset, dict):
            raise ValueError('来源文件不是 JSON 对象。')
        with db:
            db.execute('BEGIN IMMEDIATE')
            staged = _stage(db, job_id, dataset)
            next_run = (datetime.now(timezone.utc) + timedelta(minutes=job['interval_minutes'])).isoformat(timespec='seconds') if job['interval_minutes'] else None
            db.execute('''UPDATE collection_jobs SET status='success',finished_at=?,candidate_count=?,
                next_run_at=? WHERE id=?''', (utc_now(), staged, next_run, job_id))
        return staged
    except (OSError, ValueError, json.JSONDecodeError, sqlite3.Error) as error:
        with db:
            db.execute('''UPDATE collection_jobs SET status='failed',finished_at=?,error=?,
                next_run_at=NULL WHERE id=?''', (utc_now(), str(error)[:240], job_id))
        return None


def run_due_jobs(db):
    """只在进程运行时触发；重启后到期的任务执行一次，不逐次补跑。"""
    due = db.execute('''SELECT id FROM collection_jobs WHERE source_type='local_json'
        AND next_run_at IS NOT NULL AND next_run_at<=? AND status IN ('pending','success')
        ORDER BY id''', (utc_now(),)).fetchall()
    for job in due:
        run_job(db, job['id'])


def _notice_version(db, item, field):
    """Under the candidate write lock, only cross changes to other notice fields."""
    place = db.execute("""SELECT name,address,longitude,latitude,version FROM places
                          WHERE id=? AND kind='community'""", (item['target_place_id'],)).fetchone()
    conflict = '小区资料已变化，请重新采集后审核。'
    if not place or any(place[k] != item[k] for k in ('name', 'address', 'longitude', 'latitude')):
        raise ValueError(conflict)
    expected, current = item['target_version'], place['version']
    if expected == current:
        return current
    allowed = {key for key, _ in COMMUNITY_NOTICE_SOURCES.values()} - {field}
    if expected > current or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='place_changes'").fetchone():
        raise ValueError(conflict)
    history = db.execute("""SELECT old_version,new_version,changed_fields,source_id
                            FROM place_changes WHERE place_id=? AND new_version>?
                            ORDER BY id""", (item['target_place_id'], expected))
    for old, new, changed, source_id in history:
        if (old != expected or new != old + 1 or changed not in allowed
                or source_id != item['name']):
            raise ValueError(conflict)
        expected = new
    if expected != current:
        raise ValueError(conflict)
    return current


def review_candidate(db, candidate_id, accept):
    candidate = db.execute('''SELECT c.*, j.provider FROM collection_candidates c
        JOIN collection_jobs j ON j.id=c.job_id WHERE c.id=?''', (candidate_id,)).fetchone()
    if candidate is None or candidate['status'] != 'pending':
        raise ValueError('候选不存在或已经审核。')
    dataset = json.loads(candidate['dataset_json'])
    if candidate['provider'] in COMMUNITY_NOTICE_SOURCES and accept:
        field = COMMUNITY_NOTICE_SOURCES[candidate['provider']][0]
        item = dataset['places'][0]
        with db:
            updated = db.execute('''UPDATE collection_candidates SET status='accepted', reviewed_at=?
                WHERE id=? AND status='pending' AND dataset_json=?''',
                (utc_now(), candidate_id, candidate['dataset_json']))
            if updated.rowcount != 1:
                raise ValueError('候选已审核或内容有变化，请刷新后重试。')
            version = _notice_version(db, item, field)
            updated = db.execute('''UPDATE places SET {}=?,
                version=version+1,updated_at=CURRENT_TIMESTAMP
                WHERE id=? AND name=? AND version=? AND kind='community' '''.format(field),
                (item[field], item['target_place_id'], item['name'], version))
            if updated.rowcount != 1:
                raise ValueError('小区资料已变化，请重新采集后审核。')
            db.execute('''INSERT INTO place_changes
                (place_id,old_version,new_version,source_url,source_id,changed_fields)
                VALUES (?,?,?,?,?,?)''', (item['target_place_id'], version,
                version + 1, candidate['source_url'], item['source_id'], field))
        return
    if accept:
        metadata, rows = validate_dataset(dataset)
        # 来源许可需要审核者在页面确认；程序不能仅凭 URL 自动判定授权。
        import_dataset(db, metadata, rows)
    with db:
        db.execute('''UPDATE collection_candidates SET status=?,reviewed_at=?
            WHERE id=? AND status='pending' ''', ('accepted' if accept else 'rejected', utc_now(), candidate_id))
