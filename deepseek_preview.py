"""Verify DeepSeek with a hidden local key prompt and start the isolated preview."""
from contextlib import closing
from getpass import getpass
import os
from pathlib import Path
import secrets
import sqlite3
import sys
from urllib.error import HTTPError, URLError

from backup_linjing import backup_database
from demo_web import start_server
from import_places import has_longgang_handoff
from natural_home_search import parse_deepseek


ROOT = Path(__file__).resolve().parent
QUESTION = '3 公里内有 ATM、1 公里内有银行、参考价不超过 5 万的小区'
EXPECTED = {'atm_radius': 3000, 'bank_radius': 1000, 'price_max': 50000}
HTTP_ERRORS = {401: 'API Key 无效或已撤销。', 402: 'API 账户额度不足。',
               429: 'API 请求被限流，请稍后重试。'}


def preview_database():
    source = ROOT / 'data' / 'preview-longgang.sqlite'
    target = ROOT / 'data' / 'preview-deepseek.sqlite'
    if target.is_symlink():
        raise ValueError('DeepSeek 预览库应为单独的数据库文件。')
    if not target.exists():
        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as original:
            if not has_longgang_handoff(original):
                raise ValueError('现有本机龙岗预览库未识别。')
        backup_database(source, target)
    with closing(sqlite3.connect(target.as_uri() + '?mode=ro', uri=True)) as copy:
        if not has_longgang_handoff(copy):
            raise ValueError('DeepSeek 预览库未识别。')
    return target


def main():
    key = (os.environ.get('LJ_DEEPSEEK_API_KEY') or os.environ.get('DEEPSEEK_API_KEY') or '').strip()
    if not key:
        if not sys.stdin.isatty():
            print('缺少 DeepSeek API Key。请在本机交互终端运行此脚本。')
            return 1
        key = getpass('请输入 DeepSeek API Key（输入时隐藏）：').strip()
    if not key or not key.isascii() or any(char.isspace() for char in key):
        print('请输入有效的 DeepSeek API Key。')
        return 1
    try:
        conditions = parse_deepseek(QUESTION, key)
    except HTTPError as error:
        print(HTTP_ERRORS.get(error.code, 'DeepSeek 返回 HTTP {}。'.format(error.code)))
        return 1
    except (URLError, TimeoutError, OSError):
        print('DeepSeek 网络请求未完成。')
        return 1
    except (ValueError, TypeError, KeyError, IndexError):
        print('DeepSeek 未返回可验证的查询条件。')
        return 1
    if conditions != EXPECTED:
        print('DeepSeek 已响应，但示例条件未通过核对。')
        return 1
    try:
        target = preview_database()
        os.environ.update(LJ_DEEPSEEK_API_KEY=key, LJ_NATURAL_SEARCH='1',
                          LJ_ADMIN_CODE=secrets.token_urlsafe(24), LJ_OSM_AUTO='0')
        os.environ.pop('LJ_PUBLIC_HOSTS', None)
        print('DeepSeek 示例条件验证通过。启动隔离预览 http://127.0.0.1:55123/?view=homes', flush=True)
        start_server(target, False, 55123, host='127.0.0.1')
    except (OSError, sqlite3.Error, ValueError) as error:
        print('隔离预览启动失败：{}'.format(error))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
