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

from collect_longcheng import SOURCE, fetch_directory, stage_directory
from linjing_db import connect


def verify(base_url, code, database, data):
    opener = build_opener(HTTPCookieProcessor(CookieJar()))
    def page(path, fields=None):
        request = Request(base_url + path, data=None if fields is None else urlencode(fields).encode('utf-8'))
        with opener.open(request, timeout=5) as response:
            return response.read().decode('utf-8')

    token = re.search(r'name="token" value="([^"]+)"', page('/')).group(1)
    form = dict(token=token, radius=3000, community='', kind='all', view='candidates')
    page('/login', dict(form, code=code))
    with closing(connect(str(database))) as db:
        candidate_count = stage_directory(db, data)
        assert candidate_count > 1
        before = db.execute("SELECT * FROM places WHERE name='星河时代'").fetchone()
        assert before['administrative_community'] is None
        candidate = db.execute("SELECT id FROM collection_candidates WHERE source_id='星河时代'").fetchone()
        assert candidate
        assert stage_directory(db, data) == 0

    assert '龙城街道办事处' in page('/?view=candidates')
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
        assert after['administrative_community'] == '爱联社区'
        assert after['version'] == before['version'] + 1
        for field in ('source', 'address', 'longitude', 'latitude'):
            assert after[field] == before[field]
        change = db.execute('SELECT * FROM place_changes WHERE place_id=? AND source_url=?',
                            (after['id'], SOURCE)).fetchone()
        assert change['changed_fields'] == 'administrative_community'
        assert db.execute('SELECT status FROM collection_candidates WHERE id=?',
                          (candidate['id'],)).fetchone()[0] == 'accepted'
        assert db.execute('SELECT COUNT(*) FROM places').fetchone()[0] == 34
        assert stage_directory(db, data) == 0
    assert '爱联社区' in page('/?' + urlencode({'view': 'homes', 'q': '星河时代'}))
    print('真实采集 {} 条候选，批准 1 条，星河时代版本 {} → {}，库存 34 条。'.format(
        candidate_count, before['version'], after['version']))


def main():
    data = fetch_directory()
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
                verify(base_url, code, database, data)
            finally:
                server.terminate()
                server.wait(timeout=5)
    print('原始响应 SHA-256 ' + sha256(data).hexdigest())


if __name__ == '__main__':
    main()
