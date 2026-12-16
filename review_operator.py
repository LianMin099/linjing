"""Operator-side relay. Outbound HTTPS only. Never install on the hosted server."""
from getpass import getpass
from http.cookiejar import CookieJar
import json
import re
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, Request

from natural_home_search import MAX_QUESTION, NoRedirect, parse_deepseek


ORIGIN = 'https://linjing-collect.app.workbuddy.host'


class Session:
    def __init__(self):
        self.opener = build_opener(NoRedirect(), HTTPCookieProcessor(CookieJar()))
        self.token = ''

    def send(self, url, fields=None):
        parts = urlsplit(url)
        if parts.scheme != 'https' or parts.netloc != urlsplit(ORIGIN).netloc:
            raise ValueError()
        data = urlencode(dict(fields, token=self.token)).encode() if fields else None
        req = Request(url, data, {'Origin': ORIGIN} if fields else {})
        try:
            with self.opener.open(req, timeout=14) as response:
                return response.read(2000000).decode()
        except HTTPError as exc:
            with exc:
                if exc.code == 303 and url in (ORIGIN+'/login', ORIGIN+'/logout'):
                    return ''
                raise

    def login(self, link, password):
        if not link.startswith(ORIGIN + '/'):
            raise ValueError()
        self.send(link)
        page = self.send(ORIGIN + '/?view=homes')
        match = re.search(r'name="token" value="([^"]+)"', page)
        if not match or '一句话找小区' not in page:
            raise ValueError()
        self.token = match[1]
        self.send(ORIGIN + '/login', dict(code=password, radius=3000))

    def exchange(self, **fields):
        return json.loads(self.send(ORIGIN + '/review-relay', fields))


def service_once(session, key):
    job = session.exchange(action='poll')
    if not job:
        return False
    question = job['question']
    if not isinstance(question, str) or not 1 <= len(question) <= MAX_QUESTION:
        raise ValueError()
    try:
        result = parse_deepseek(question, key)
    except Exception:
        result = {}
    accepted = session.exchange(action='complete', ticket=job['ticket'], result=json.dumps(result))
    print('条件已送达' if accepted.get('accepted') and result else '本次未完成，网页使用本地规则或提示修改。')
    return True


def main():
    if not sys.stdin.isatty():
        raise ValueError()
    session = Session()
    session.login(getpass('完整隔离分享链接（隐藏）：').strip(), getpass('隔离站管理员口令（隐藏）：'))
    try:
        key = getpass('DeepSeek Key（仅在本机使用，隐藏）：').strip()
        if not key or not key.isascii() or any(c.isspace() for c in key):
            raise ValueError()
        print('正在连接。保持窗口开启，刷新小区资料查看入口。Ctrl+C 断开。最多 60 次调用或 2 小时。')
        deadline = time.monotonic() + 7200
        count = 0
        while time.monotonic() < deadline and count < 60:
            if service_once(session, key):
                count += 1
            else:
                time.sleep(.2)
    finally:
        session.send(ORIGIN + '/logout', dict(radius=3000))


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('已停止。')
    except Exception:
        sys.exit('连接失败或会话结束。请核对隔离站版本、分享链接、管理员登录及网络。')
