"""邻境的数据存储与纠错逻辑，使用 Python 自带的 SQLite。"""
import math
import re
import sqlite3
import unicodedata
from difflib import SequenceMatcher


BANK_FIELDS = {'opening_hours': '营业时间', 'service_type': '服务类型', 'phone': '联系电话'}
COMMUNITY_FIELDS = {'built_year': '建成年代', 'avg_price': '均价（注明日期和单位）',
                    'property_fee': '物业费（注明单位）', 'amenity': '周边配套',
                    'administrative_community': '所属社区',
                    'primary_school_notice': '公办小学招生地段参考',
                    'green_property_rating': '绿色物业评价授予记录'}
PLACE_DETAILS = {**BANK_FIELDS, **COMMUNITY_FIELDS}


def ensure_place_details(db):
    present = {row[1] for row in db.execute('PRAGMA table_info(places)')}
    with db:
        for column in PLACE_DETAILS:
            if column not in present:
                db.execute('ALTER TABLE places ADD COLUMN ' + column + ' TEXT')


def connect(path, *, check_same_thread=True):
    db = sqlite3.connect(path, check_same_thread=check_same_thread)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    db.executescript('''
        CREATE TABLE IF NOT EXISTS places (
            id INTEGER PRIMARY KEY,
            kind TEXT NOT NULL CHECK (kind IN ('community', 'bank', 'atm')),
            name TEXT NOT NULL,
            address TEXT NOT NULL,
            longitude REAL NOT NULL CHECK (longitude BETWEEN -180 AND 180),
            latitude REAL NOT NULL CHECK (latitude BETWEEN -90 AND 90),
            source TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS corrections (
            id INTEGER PRIMARY KEY,
            place_id INTEGER NOT NULL REFERENCES places(id),
            base_version INTEGER NOT NULL,
            old_address TEXT NOT NULL,
            proposed_address TEXT NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'approved', 'rejected')),
            submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            reviewed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS place_verifications (
            id INTEGER PRIMARY KEY,
            place_id INTEGER NOT NULL REFERENCES places(id),
            place_version INTEGER NOT NULL,
            result TEXT NOT NULL CHECK (result IN ('source_checked', 'needs_field_check')),
            evidence_url TEXT NOT NULL,
            note TEXT NOT NULL,
            checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS query_interests (
            community_id INTEGER PRIMARY KEY REFERENCES places(id),
            search_count INTEGER NOT NULL DEFAULT 0,
            last_searched_at TEXT
        );
    ''')
    ensure_place_details(db)
    ensure_feedback_table(db)
    return db


def latest_verifications(db):
    return {row['place_id']: row for row in db.execute('''
        SELECT v.* FROM place_verifications v
        JOIN (SELECT place_id, MAX(id) id FROM place_verifications GROUP BY place_id) last
        ON last.id = v.id
        JOIN places p ON p.id = v.place_id AND p.version = v.place_version
    ''')}


def ensure_verification_table(db):
    db.execute('''CREATE TABLE IF NOT EXISTS place_verifications (
        id INTEGER PRIMARY KEY,
        place_id INTEGER NOT NULL REFERENCES places(id),
        place_version INTEGER NOT NULL,
        result TEXT NOT NULL CHECK (result IN ('source_checked', 'needs_field_check')),
        evidence_url TEXT NOT NULL,
        note TEXT NOT NULL,
        checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )''')
    db.commit()


def ensure_query_interest_table(db):
    db.execute('''CREATE TABLE IF NOT EXISTS query_interests (
        community_id INTEGER PRIMARY KEY REFERENCES places(id),
        search_count INTEGER NOT NULL DEFAULT 0,
        last_searched_at TEXT
    )''')
    db.commit()



def ensure_feedback_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS facility_feedback (
        id INTEGER PRIMARY KEY,
        community_id INTEGER NOT NULL REFERENCES places(id),
        place_id INTEGER REFERENCES places(id),
        kind TEXT NOT NULL CHECK(kind IN ('missing', 'closure')),
        description TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','resolved','rejected')),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        reviewed_at TEXT,
        resolution TEXT
    )""")
    db.commit()


def submit_facility_feedback(db, community_id, kind, description, place_id=None):
    description = ' '.join(description.split())
    if kind not in ('missing', 'closure') or not 3 <= len(description) <= 200:
        raise ValueError('请填写 3–200 字的具体地点和反馈依据。')
    if not db.execute("SELECT 1 FROM places WHERE id=? AND kind='community'", (community_id,)).fetchone():
        raise ValueError('请选择有效小区。')
    if kind == 'closure':
        if not db.execute("SELECT 1 FROM places WHERE id=? AND kind IN ('bank','atm')", (place_id,)).fetchone():
            raise ValueError('请选择有效网点。')
    else:
        place_id = None
    with db:
        if db.execute("""SELECT 1 FROM facility_feedback WHERE community_id=? AND kind=? AND place_id IS ?
                         AND description=? AND status='pending'""", (community_id, kind, place_id, description)).fetchone():
            raise ValueError('相同反馈正在等待管理员处理。')
        return db.execute("INSERT INTO facility_feedback(community_id,place_id,kind,description) VALUES (?,?,?,?)",
                          (community_id, place_id, kind, description)).lastrowid


def resolve_facility_feedback(db, feedback_id, decision, resolution):
    resolution = ' '.join(resolution.split())
    if decision not in ('resolved', 'rejected') or not 3 <= len(resolution) <= 200:
        raise ValueError('请填写处理结论（3–200 字）。')
    with db:
        changed = db.execute("""UPDATE facility_feedback SET status=?,resolution=?,reviewed_at=CURRENT_TIMESTAMP
                                WHERE id=? AND status='pending'""", (decision, resolution, feedback_id)).rowcount
        if changed != 1:
            raise ValueError('反馈不存在或已处理。')


def record_query_interest(db, community_id):
    """只累计主动查询的地点编号，不保存访问者身份。"""
    if db.execute("SELECT 1 FROM places WHERE id = ? AND kind = 'community'", (community_id,)).fetchone() is None:
        return False
    with db:
        db.execute('''INSERT INTO query_interests (community_id, search_count, last_searched_at)
            VALUES (?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(community_id) DO UPDATE SET
            search_count = search_count + 1, last_searched_at = CURRENT_TIMESTAMP''', (community_id,))
    return True


def priority_queue(db, allowed=None):
    """按搜索需求和仍未核验的周边设施，列出人工更新顺序。"""
    checks = latest_verifications(db)
    rows = []
    for community in db.execute("SELECT id, name FROM places WHERE kind = 'community'"):
        if allowed is not None and community['id'] not in allowed:
            continue
        interest = db.execute('SELECT search_count FROM query_interests WHERE community_id = ?',
                              (community['id'],)).fetchone()
        searches = interest['search_count'] if interest else 0
        nearby = nearby_banks(db, community['id'], 3000)
        unverified = sum(place['id'] not in checks or checks[place['id']]['result'] != 'source_checked'
                         for place in nearby)
        feedback = db.execute("SELECT COUNT(*) FROM facility_feedback WHERE community_id=? AND status='pending'", (community['id'],)).fetchone()[0]
        rows.append({'id': community['id'], 'name': community['name'], 'searches': searches,
                     'feedback': feedback, 'unverified': unverified, 'score': searches * 2 + unverified + feedback * 5})
    return sorted(rows, key=lambda row: (-row['score'], row['name']))


def record_verification(db, place_id, result, evidence_url, note):
    from urllib.parse import urlsplit
    result = result.strip()
    evidence_url = evidence_url.strip()
    note = note.strip()
    parts = urlsplit(evidence_url)
    if result not in ('source_checked', 'needs_field_check'):
        raise ValueError('请选择有效的核验结果。')
    if (len(evidence_url) > 500 or parts.scheme != 'https' or not parts.hostname
            or parts.username or parts.password):
        raise ValueError('请填写不含账号信息的 HTTPS 证据链接。')
    if not note or len(note) > 300:
        raise ValueError('请填写 300 字以内的核验说明。')
    with db:
        place = db.execute('SELECT id, version FROM places WHERE id = ?', (place_id,)).fetchone()
        if place is None:
            raise ValueError('地点不存在。')
        db.execute('''INSERT INTO place_verifications
            (place_id, place_version, result, evidence_url, note)
            VALUES (?, ?, ?, ?, ?)''', (place_id, place['version'], result, evidence_url, note))


def distance_m(first, second):
    """输入使用同一坐标系，计算球面直线距离，单位为米。"""
    lon1, lat1 = map(math.radians, first)
    lon2, lat2 = map(math.radians, second)
    a = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 12742000 * math.asin(math.sqrt(min(1, a)))


def nearby_banks(db, community_id, radius_m):
    if not math.isfinite(radius_m) or radius_m <= 0:
        raise ValueError('查询半径必须是正数')
    center = db.execute(
        "SELECT longitude, latitude FROM places WHERE id = ? AND kind = 'community'",
        (community_id,),
    ).fetchone()
    if center is None:
        raise ValueError('找不到对应小区')
    matches = []
    for place in db.execute("SELECT * FROM places WHERE kind IN ('bank', 'atm')"):
        distance = distance_m(center, (place['longitude'], place['latitude']))
        if distance <= radius_m:
            matches.append(dict(place, distance_m=round(distance, 1)))
    return sorted(matches, key=lambda place: (place['distance_m'], place['id']))


def address_key(value):
    """Normalize typography and the common Shenzhen administrative prefix."""
    text = ''.join(unicodedata.normalize('NFKC', value or '').casefold().split())
    if text in ('', '未知', '未知(待核对)', '待核对'):
        return ''
    return re.sub(r'^(?:广东省)?(?:深圳市)?(?:龙岗区)?', '', text)


def possible_place_matches(candidate, records, current_id=None):
    """Find nearby, same-category records for human review."""
    def name_key(value):
        return ''.join(ch for ch in unicodedata.normalize('NFKC', value).casefold() if ch.isalnum())

    name = name_key(candidate['name'])
    if not name:
        return []
    address = address_key(candidate['address'])
    point = (candidate['longitude'], candidate['latitude'])
    matches = []
    for place in records:
        if place['id'] == current_id or place['kind'] != candidate['kind']:
            continue
        meters = distance_m(point, (place['longitude'], place['latitude']))
        if meters > 150:
            continue
        similarity = SequenceMatcher(None, name, name_key(place['name']), autojunk=False).ratio()
        same_address = bool(address and address == address_key(place['address']))
        if similarity >= .78 or (same_address and similarity >= .55):
            matches.append((place, round(meters), similarity, same_address))
    return sorted(matches, key=lambda match: (-match[3], -match[2], match[1], match[0]['id']))[:3]


def nearby_communities(db, bank_id, radius_m):
    """按同一 WGS84 坐标系求银行或 ATM 周边的小区。"""
    if not math.isfinite(radius_m) or radius_m <= 0:
        raise ValueError('查询半径必须是正数')
    center = db.execute(
        "SELECT longitude, latitude FROM places WHERE id = ? AND kind IN ('bank', 'atm')",
        (bank_id,),
    ).fetchone()
    if center is None:
        raise ValueError('找不到对应银行或 ATM')
    return communities_within(center, db.execute("SELECT * FROM places WHERE kind = 'community'"), radius_m)


def communities_within(center, communities, radius_m):
    """Find nearby communities from the caller's current rows, ordered by distance and ID."""
    matches = []
    for place in communities:
        distance = distance_m(center, (place['longitude'], place['latitude']))
        if distance <= radius_m:
            matches.append(dict(place, distance_m=distance))
    return sorted(matches, key=lambda place: (place['distance_m'], place['id']))


def submit_address_correction(db, place_id, new_address, reason):
    address, reason = new_address.strip(), reason.strip()
    if not address or not reason:
        raise ValueError('请填写新地址和纠错依据')
    normalized = address_key(address)
    if not normalized:
        raise ValueError('请填写可核对的地址。')
    with db:
        if not db.in_transaction:
            db.execute('BEGIN IMMEDIATE')
        place = db.execute('SELECT address FROM places WHERE id=?', (place_id,)).fetchone()
        if not place:
            raise ValueError('地点不存在，未提交纠错。')
        if normalized == address_key(place['address']):
            raise ValueError('建议地址和当前地址相同，未生成待审核记录。请填写有改动的地址。')
        pending = db.execute("SELECT proposed_address FROM corrections WHERE place_id=? AND status='pending'", (place_id,))
        if any(address_key(row['proposed_address']) == normalized for row in pending):
            raise ValueError('相同地址已有待审核建议，请等待处理。')
        result = db.execute('''
            INSERT INTO corrections (place_id, base_version, old_address, proposed_address, reason)
            SELECT id, version, address, ?, ? FROM places WHERE id = ?
        ''', (address, reason, place_id))
        return result.lastrowid


def review_correction(db, correction_id, approve):
    """审核与地点更新在同一事务内完成。旧版本反馈不能覆盖较新的修改。"""
    with db:
        status = 'approved' if approve else 'rejected'
        reviewed = db.execute('''
            UPDATE corrections SET status = ?, reviewed_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status = 'pending'
        ''', (status, correction_id))
        if reviewed.rowcount != 1:
            raise ValueError('反馈不存在或已审核')
        if approve:
            correction = db.execute('SELECT * FROM corrections WHERE id = ?', (correction_id,)).fetchone()
            updated = db.execute('''
                UPDATE places SET address = ?, version = version + 1, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND version = ?
            ''', (correction['proposed_address'], correction['place_id'], correction['base_version']))
            if updated.rowcount != 1:
                raise ValueError('地点已更新，请核对最新信息后重新提交')
            db.execute('''CREATE TABLE IF NOT EXISTS place_changes (
                id INTEGER PRIMARY KEY, place_id INTEGER NOT NULL REFERENCES places(id),
                old_version INTEGER NOT NULL, new_version INTEGER NOT NULL,
                source_url TEXT NOT NULL, source_id TEXT NOT NULL, changed_fields TEXT NOT NULL,
                collected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )''')
            db.execute('''INSERT INTO place_changes
                (place_id,old_version,new_version,source_url,source_id,changed_fields)
                VALUES (?,?,?,'/?view=history&history_kind=corrections',?,'address')''',
                (correction['place_id'], correction['base_version'], correction['base_version'] + 1,
                 'correction:{}'.format(correction_id)))
