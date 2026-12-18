"""Collect dated residential facts from two official public notices."""
import argparse
from collections import defaultdict
from contextlib import closing
from hashlib import sha256
from html import unescape
from io import BytesIO
from pathlib import Path
import re
import sqlite3

from collect_longcheng import SOURCE, MAX_RESPONSE, affiliations, fetch_public_document, stage_community_notice
from collection_jobs import ensure_tables
from linjing_db import connect


EDUCATION_URL = 'https://www.lg.gov.cn/lgjyj/attachment/1/1722/1722096/12838781.pdf'
PROPERTY_URL = 'https://zjj.sz.gov.cn/xxgk/ztzl/lswysq/xmmd/content/post_11852414.html'


def primary_school_notices(data):
    try:
        import pdfplumber
    except ImportError:
        raise ValueError('读取招生附件需要安装 pdfplumber，可使用带该工具的 Python 环境。') from None
    schools = defaultdict(set)
    aliases = {
        '星河时代花园': '星河时代', '阳光天健城': '阳光·天健城',
        '城市立方花园（绿景大公馆）': '绿景大公馆', '星龙园': '利联·星龙园',
    }
    with pdfplumber.open(BytesIO(data)) as document:
        first_page = document.pages[0]
        if '龙岗区2026年义务教育阶段公办小学招生地段' not in re.sub(r'\s', '', first_page.extract_text() or ''):
            raise ValueError('招生附件标题或年份不匹配。')
        tables = first_page.extract_tables()
        for table in tables:
            for row in table:
                if len(row) != 3 or not all(row):
                    continue
                school, _, estate_list = [re.sub(r'\s', '', cell) for cell in row]
                # Only use named, unconditional lists. Narrative and boundary rules need manual review.
                if not re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9（）()·•、]+', estate_list):
                    continue
                if any(term in estate_list for term in ('区域', '范围', '片区', '除外', '不含', '部分', '优享', '楼栋')):
                    continue
                for estate in estate_list.split('、'):
                    schools[aliases.get(estate, estate)].add(school.replace('(集团)', '（集团）'))
    results = {name: '2026 年公办小学招生地段公示：' + next(iter(names))
               for name, names in schools.items() if len(names) == 1}
    if '星河时代' not in results:
        raise ValueError('招生表格的点名条目未识别。')
    return results


def green_property_notices(data):
    page = data.decode('utf-8-sig')
    aliases = {
        '颐安都会中央花园2期': '颐安·都会中央2期',
        '颐安都会中央花园三区': '颐安·都会中央3期',
        '颐安都会中央花园(五区)': '颐安·都会中央5期',
    }
    results = defaultdict(set)
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', page, re.I | re.S):
        cells = [unescape(re.sub(r'<[^>]+>', '', cell)).strip()
                 for cell in re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.I | re.S)]
        if len(cells) != 7:
            continue
        rating, project, district, use, _, certificate, date = cells
        if district != '龙岗' or use != '住宅' or rating not in ('一星', '二星', '三星'):
            continue
        if not re.fullmatch(r'NO\.R\d{8}', certificate) or not re.fullmatch(r'\d{4}年\d{1,2}月', date):
            continue
        results[aliases.get(project, project)].add('{}授予{}（{}）'.format(date, rating, certificate))
    if not results:
        raise ValueError('绿色物业住宅项目名单未识别。')
    return {name: next(iter(values)) for name, values in results.items() if len(values) == 1}


NOTICES = {
    'longgang_education': (EDUCATION_URL, primary_school_notices),
    'shenzhen_green_property': (PROPERTY_URL, green_property_notices),
}


WEB_NOTICES = {
    'longcheng': (SOURCE, lambda raw: affiliations(raw.decode('utf-8-sig')), '所属社区', '社区名录'),
    'longgang_education': (*NOTICES['longgang_education'], '招生地段', '2026 年小学招生公示'),
    'shenzhen_green_property': (*NOTICES['shenzhen_green_property'], '绿色物业', '历史评价与授予年月'),
}


def fetch_notice(provider):
    url, parse, _, _ = WEB_NOTICES[provider]
    raw = fetch_public_document(url, MAX_RESPONSE if provider == 'longcheng' else 2 * 1024 * 1024)
    values = parse(raw)
    if not values:
        raise ValueError('来源未解析到有效条目，请核对原文格式。')
    return values, sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description='采集公开招生或绿色物业项目资料，生成待审核候选。')
    parser.add_argument('source', choices=NOTICES)
    parser.add_argument('--db', type=Path, required=True, help='已初始化的邻境 SQLite 文件')
    args = parser.parse_args()
    if not args.db.is_file():
        parser.error('请指定已初始化的邻境数据库。')
    try:
        url, parse = NOTICES[args.source]
        data = fetch_public_document(url, 2 * 1024 * 1024)
        with closing(connect(str(args.db))) as db:
            ensure_tables(db)
            count = stage_community_notice(db, args.source, url, parse(data))
        print('新增待审核 {} 条，原始响应 SHA-256 {}'.format(count, sha256(data).hexdigest()))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, '采集未完成：{}\n'.format(error))


if __name__ == '__main__':
    main()
