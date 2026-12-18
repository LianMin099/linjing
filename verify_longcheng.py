"""Verify the live Longcheng source through the local administrator workflow."""
from contextlib import closing
from hashlib import sha256
from http.cookiejar import CookieJar
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

from collect_longcheng import (SOURCE, fetch_directory, fetch_public_document,
                               stage_community_notice, stage_directory)
from collect_public_notices import NOTICES
from collection_jobs import COMMUNITY_NOTICE_SOURCES
from linjing_db import connect


def verify(base_url, code, database, stage, provider, source_url, place_name, expected):
    field, publisher = COMMUNITY_NOTICE_SOURCES[provider]
    opener = build_opener(HTTPCookieProcessor(CookieJar()))
    def page(path, fields=None):
        request = Request(base_url + path, data=None if fields is None else urlencode(fields).encode('utf-8'))
        with opener.open(request, timeout=5) as response:
            return response.read().decode('utf-8')

    token = re.search(r'name="token" value="([^"]+)"', page('/')).group(1)
    form = dict(token=token, radius=3000, community='', kind='all', view='candidates')
    page('/login', dict(form, code=code))
    with closing(connect(str(database))) as db:
        candidate_count = stage(db)
        assert candidate_count >= 1
        before = db.execute("SELECT * FROM places WHERE name=?", (place_name,)).fetchone()
        assert before[field] is None
        candidate = db.execute("SELECT id FROM collection_candidates WHERE source_id=? AND source_url=?",
                               (place_name, source_url)).fetchone()
        assert candidate
        assert stage(db) == 0

    assert publisher in page('/?view=candidates')
    approval = dict(form, candidate_id=candidate['id'], decision='accept')
    try:
        page('/candidate', approval)
    except HTTPError as error:
        assert error.code == 400
    else:
        raise AssertionError('审核表单缺少许可确认时应返回 HTTP 400')
    with closing(connect(str(database))) as db:
        assert db.execute('SELECT status FROM collection_candidates WHERE id=?',
                          (candidate['id'],)).fetchone()[0] == 'pending'
    try:
        page('/candidate', dict(approval, permission_confirmed='yes'))
    except HTTPError as error:
        body = error.read().decode('utf-8')
        message = re.search(r'<p class="notice"[^>]*>(.*?)</p>', body, re.S)
        raise AssertionError(message.group(1) if message else '审核返回 HTTP {}'.format(error.code)) from error

    with closing(connect(str(database))) as db:
        after = db.execute('SELECT * FROM places WHERE id=?', (before['id'],)).fetchone()
        assert after[field] == expected
        assert after['version'] == before['version'] + 1
        for identity_field in ('source', 'address', 'longitude', 'latitude'):
            assert after[identity_field] == before[identity_field]
        change = db.execute('SELECT * FROM place_changes WHERE place_id=? AND source_url=?',
                            (after['id'], source_url)).fetchone()
        assert change['changed_fields'] == field
        assert db.execute('SELECT status FROM collection_candidates WHERE id=?',
                          (candidate['id'],)).fetchone()[0] == 'accepted'
        assert db.execute('SELECT COUNT(*) FROM places').fetchone()[0] == 34
        assert stage(db) == 0
    assert expected in page('/?' + urlencode({'view': 'homes', 'q': place_name}))
    print('{}真实采集 {} 条候选，批准 1 条，{}版本 {} → {}，库存 34 条。'.format(
        publisher, candidate_count, place_name, before['version'], after['version']))


def main():
    provider = sys.argv[1] if len(sys.argv) > 1 else 'longcheng'
    if provider == 'longcheng':
        data = fetch_directory()
        source_url, place_name, expected = SOURCE, '星河时代', '爱联社区'
        def stage(db):
            return stage_directory(db, data)
    else:
        source_url, parse = NOTICES[provider]
        data = fetch_public_document(source_url, 2 * 1024 * 1024)
        values = parse(data)
        place_name, expected = {
            'longgang_education': ('星河时代', '2026 年公办小学招生地段公示：龙岗区外国语学校（集团）星河学校'),
            'shenzhen_green_property': ('颐安·都会中央5期', '2024年12月授予三星（NO.R20243027）'),
        }[provider]
        def stage(db):
            return stage_community_notice(db, provider, source_url, values)
    with TemporaryDirectory(prefix='linjing-longcheng-') as folder:
        database = Path(folder) / 'check.sqlite'
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        env.pop('LJ_ADMIN_CODE', None)
        command = [sys.executable, '-B', 'run_pilot.py', '--reviewed-expansion', '--db', str(database)]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding='utf-8', env=env) as server:
            try:
                lines = [server.stdout.readline().strip() for _ in range(4)]
                base_url = next(line.split('：', 1)[1] for line in lines if line.startswith('邻境本机演示：'))
                code = next(line.split('：', 1)[1] for line in lines if line.startswith('本次管理员口令：'))
                verify(base_url, code, database, stage, provider, source_url, place_name, expected)
            finally:
                server.terminate()
                server.wait(timeout=5)
    print('原始响应 SHA-256 ' + sha256(data).hexdigest())


if __name__ == '__main__':
    main()
