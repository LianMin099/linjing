"""本机网页演示。所有地点、审核和数据库都只用于教学。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from html import escape
from http.cookies import CookieError, SimpleCookie
from collections import deque
from functools import lru_cache
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import gzip
import json
import math
import os
import re
import time
import secrets
from socketserver import TCPServer
from threading import BoundedSemaphore, Condition, Lock
import sqlite3
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

from map_config import load_config
from natural_home_search import RADII as QUERY_RADII, MAX_QUESTION, validate_conditions, check_model_conditions, nearby_query, parse_deepseek, parse_local
from live_map import map_widget, proxy_response, location_hint, reference_direction
from import_places import has_longgang_handoff, source_link
from ui_assets import icon, shell, PUBLIC, ADMIN, ADMIN_HINTS
from datetime import datetime, timedelta, timezone
from demo_workflow import seed_demo
from collect_public_notices import WEB_NOTICES, fetch_notice
from hashlib import sha256
from collect_longcheng import PERMISSION, stage_community_notice
from collection_jobs import utc_now
from collection_jobs import (COMMUNITY_NOTICE_SOURCES, create_file_job, create_upload_job, ensure_tables,
                             review_candidate, run_due_jobs, run_job, enqueue_osm,
                             recover_osm, claim_osm, finish_osm, priority_due_regions, enqueue_priority_osm, schedule_due_osm)
from linjing_db import (connect, ensure_verification_table, ensure_query_interest_table,
                        communities_within, latest_verifications, nearby_banks, nearby_communities, priority_queue,
                        record_query_interest, record_verification, review_correction,
                        submit_address_correction, ensure_place_details, BANK_FIELDS, COMMUNITY_FIELDS,
                        ensure_feedback_table, submit_facility_feedback, resolve_facility_feedback, distance_m,
                        possible_place_matches)


RADII = (100, 300, 1000, 3000)
STATUS = {'pending': '待审核', 'approved': '已通过', 'rejected': '已驳回'}
NOTICES = {'submitted': '建议已提交。审核通过前，查询仍显示原地址。',
           'approved': '审核通过。查询结果已更新，旧地址仍保留在审核记录中。',
           'rejected': '建议已驳回。查询结果继续显示原地址。',
           'signed-in': '管理员已登录，可以审核待处理的纠错。',
           'signed-out': '已退出管理员模式。',
           'open-home': '请使用本页的表单继续。',
           'pilot-only': '管理员登录在真实地点查询页，请运行「打开真实地点查询.cmd」。'}
ADMIN_COOKIE = 'linjing_admin'
PLACE_TYPES = {'all': '银行和 ATM', 'bank': '仅银行网点', 'atm': '仅 ATM'}
FORM_PATHS = ('/collect-notice', '/correction', '/review', '/login', '/logout', '/import', '/verify', '/candidate', '/retry', '/collect-osm', '/facility-feedback', '/facility-review', '/collect-region', '/collect-priority')
FORM_PATHS += ('/notice-package',)
MAX_IMPORT_BYTES = 65536
NOTICE_PACKAGES = {
    '1ee73a14e5233b3e44ca002a60c78c232e1368e7b16c3f9501e860f75b9c508d': 'longcheng',
    '4edc8df5e8512ef7a5de1d5473c998ff54d2b87c2dc8b572d79774105ecc9694': 'longgang_education',
    '54b39e69b77be9df0f3b9a6e5fd36b047264434285d093203b9a068506074488': 'shenzhen_green_property',
}


def form_fields(token, radius, filters=None):
    values = dict(token=token, radius=radius, **(filters or {}))
    return ''.join(f'<input type="hidden" name="{name}" value="{escape(str(value), quote=True)}">'
                   for name, value in values.items())


def correction_history(db, hidden, can_review, filters=None):
    records = []
    pending = db.execute("SELECT COUNT(*) FROM corrections WHERE status='pending'").fetchone()[0]
    entries = db.execute('''
        SELECT corrections.*, places.name FROM corrections
        JOIN places ON places.id = corrections.place_id ORDER BY (corrections.status='pending') DESC, corrections.id DESC
    ''').fetchall()
    nav = ''
    if filters:
        entries, nav = paginate(entries,filters,'history_page')
    for row in entries:
        buttons = ''

        if can_review and row['status'] == 'pending':
            buttons = (f'<form method="post" action="/review">{hidden}'
                       f'<input type="hidden" name="id" value="{row["id"]}">'
                       '<button name="decision" value="approve">审核通过</button> '
                       '<button class="secondary" name="decision" value="reject">驳回</button></form>')
        records.append(f'<li><strong>{STATUS[row["status"]]}</strong> · {escape(row["name"])}<br>'
                       f'<span>{escape(row["old_address"])} → {escape(row["proposed_address"])}</span><br>'
                       f'<small>依据：{escape(row["reason"])}</small>{buttons}</li>')
    history = '<ul>' + ''.join(records) + '</ul>' if records else '<p>还没有纠错记录。</p>'
    return f'<p>待审核：{pending} 条</p>' + history + nav


def page(db, token, radius, searched, notice=''):
    hidden = form_fields(token, radius)
    options = ''.join(f'<option value="{r}"{" selected" if r == radius else ""}>{r} 米</option>' for r in RADII)
    results = '<p>选择距离后点击「查附近」，查看示例小区附近的银行和 ATM。</p>'
    if searched:
        rows = nearby_banks(db, 1, radius)
        results = ''.join(
            f'<li><strong>{escape(row["name"])}</strong><span>{escape(row["address"])}</span>'
            f'<small>直线距离 {row["distance_m"]} 米 · 版本 {row["version"]}</small></li>' for row in rows
        )
        results = f'<ul>{results}</ul>' if results else '<p>这个范围内没有示例银行或 ATM。</p>'

    history = correction_history(db, hidden, can_review=True)
    message = f'<p class="notice" role="status">{escape(notice)}</p>' if notice else ''

    return f'''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>邻境 · 纠错流程演示</title>
<style>
* {{box-sizing:border-box}} body {{margin:0;background:#eef4f2;color:#19332d;font:16px/1.6 system-ui,sans-serif}}
main {{max-width:960px;margin:auto;padding:32px 18px 48px}} header {{margin-bottom:24px}}
h1 {{font-size:2.2rem;margin:4px 0}} h2 {{font-size:1.15rem;margin:0 0 12px}}
p {{margin:8px 0}} small {{color:#45645a}} .badge {{background:#d6e9e2;padding:4px 10px;border-radius:8px}}
.grid {{display:grid;grid-template-columns:1fr 1fr;gap:16px}} section {{background:white;border:1px solid #d4e2dc;border-radius:14px;padding:20px}}
section:last-child {{grid-column:1/-1}} form {{margin:10px 0}} label {{display:block;margin-bottom:8px}}
input,select,button {{font:inherit;border:1px solid #749388;border-radius:7px;padding:7px 10px}}
input:not([type=hidden]) {{display:block;width:100%;margin-top:4px}}
button {{background:#135d4c;color:white;cursor:pointer}} button.secondary {{background:white;color:#19332d}}
ul {{list-style:none;padding:0;margin:8px 0}} li {{padding:10px 0;border-top:1px solid #d4e2dc}} li span,li small {{display:block}}
.notice {{background:#d6e9e2;padding:10px 14px;border-radius:8px;margin-bottom:16px}}
@media(max-width:620px) {{.grid {{grid-template-columns:1fr}}}}
</style>
<main><header><span class="badge">本机教学演示 · 虚构地点</span><h1>邻境</h1>
<p>在一页里体验周边查询、地址纠错和审核更新。关闭启动窗口后，演示会重置。</p></header>
{message}
<div class="grid"><section><h2>1. 查附近银行</h2><form method="get" action="/">
<label for="radius">示例小区周边范围</label><select id="radius" name="radius">{options}</select>
<button>查附近</button></form>{results}</section>
<section><h2>2. 给示例银行提交纠错</h2><form method="post" action="/correction">{hidden}
<label>建议地址<input name="address" value="示例路 16 号" maxlength="100" required></label>
<label>纠错依据<input name="reason" value="演示中模拟核验门牌号" maxlength="200" required></label>
<button>提交纠错</button></form></section>
<section><h2>3. 模拟审核与修改记录</h2>{history}</section></div></main></html>'''


def parse_radius(value):
    return int(value) if value in tuple(map(str, RADII)) else 1000


def pilot_filters(fields):
    community = fields.get('community', [''])[0]
    kind = fields.get('kind', ['all'])[0]
    page = fields.get('candidate_page', ['1'])[0]
    def positive(name, fallback=''):
        val=fields.get(name,[fallback])[0]
        return val if val.isascii() and val.isdigit() and len(val)<=7 and int(val)>0 else fallback
    view = fields.get('view', ['explore'])[0]
    category = fields.get('category', [''])[0]
    return {
        'view':view if view in PUBLIC or view in ADMIN else 'explore',
        'page':positive('page','1'),
        'job_id':positive('job_id') if view=='candidates' else '',
        'q':fields.get('q',[''])[0].strip()[:60],
        **{key: fields[key][0].strip()[:60] for key, screen in
           (('subdistrict', 'homes'), ('bank_group', 'explore'))
           if view == screen and fields.get(key, [''])[0].strip()},
        'category':category if category in ('bank','atm','community') else '',
        'job_state':fields.get('job_state',[''])[0] if fields.get('job_state',[''])[0] in ('pending','running','success','failed') else '',
        'history_page':positive('history_page','1'),
        'verify_page':positive('verify_page','1'),
        'correction_page':positive('correction_page','1'),
        'history_kind':fields.get('history_kind',['changes'])[0] if view=='history' else '',
        'feedback_tab':fields.get('feedback_tab',['address'])[0] if view=='feedback' else '',
        'bank_page': positive('bank_page','1'),

        'home_page': positive('home_page','1'),
        'sort': fields.get('sort',['distance'])[0] if fields.get('sort',['distance'])[0] in (('nearest','farthest','count') if view=='statistics' else ('distance','name','farthest')) else 'distance',
        'year_min':positive('year_min'), 'year_max':positive('year_max'),
        'price_min':positive('price_min'), 'price_max':positive('price_max'),
        **{key: positive(key) for key in ('bank_radius', 'atm_radius')
           if view == 'homes' and os.environ.get('LJ_NATURAL_SEARCH') == '1'
           and int(positive(key, '0')) in QUERY_RADII},
        'candidate_page': page if page.isascii() and page.isdigit() and len(page) <= 7 and int(page) > 0 else '1',
        'community': community if community.isascii() and community.isdigit() and len(community) <= 18 else '',
        'kind': kind if kind in PLACE_TYPES else 'all',
    }



def numeric_home_value(value, field):
    # Only unambiguous supplied values; unknown, ranges and unrelated units are excluded.
    if not value:
        return None
    value = value.strip().replace(',', '').replace('，','')
    if field == 'built_year':
        match = re.fullmatch(r'([12][0-9]{3})年?', value)
    else:
        match = re.fullmatch(r'([0-9]+(?:\.[0-9]{1,2})?)\s*元/(?:平方米|㎡|m²)(?:[（(][^）)]{1,80}[）)])?', value)
    return float(match.group(1)) if match else None


def reference_price_date(value, evidence):
    published = evidence.get('reference_price_date')
    if published and re.fullmatch(r'(?:19|20)\d{2}-\d{2}-\d{2}', published):
        return published
    # Older rows lack import evidence. Only read dates in the price's parenthesized note.
    match = re.fullmatch(
        r'[0-9,，]+(?:\.[0-9]{1,2})?\s*元/(?:平方米|㎡|m²)[（(]\s*'
        r'((?:19|20)\d{2}(?:-\d{1,2}(?:-\d{1,2})?|年(?:\d{1,2}月(?:\d{1,2}日)?)?))'
        r'(?:\s+[^）)]+)?[）)]',
        (value or '').strip())
    return match.group(1) if match else ''


def home_matches(row, filters):
    for field, prefix in (('built_year','year'),('avg_price','price')):
        low, high = filters.get(prefix+'_min',''),filters.get(prefix+'_max','')
        if low or high:
            n=numeric_home_value(row[field],field)
            if n is None or (low and n<float(low)) or (high and n>float(high)):
                return False
    return True


def pager(filters, radius, community, key, total, size, anchor):
    pages = max(1, (total+size-1)//size)
    current = min(pages, max(1, int(filters.get(key,'1'))))
    if pages == 1:
        return 0, ''
    def link(page, text):
        q = dict(filters, community=str(community), radius=radius)
        q[key] = page
        url = escape(urlencode({k:v for k,v in q.items() if v}))
        return f'<a href="/?{url}#{anchor}">{text}</a>'
    buttons = []
    if current > 1:
        buttons.append(link(current-1, '上一页'))
    last = 0
    for number in sorted({1,pages,*range(max(1,current-1),min(pages,current+1)+1)}):
        if number > last+1:
            buttons.append('…')
        buttons.append(f'<b aria-current="page">{number}</b>' if number==current else link(number,number))
        last = number
    if current < pages:
        buttons.append(link(current+1,'下一页'))
    return (current-1)*size, (f'<nav class="list-pager" aria-label="翻页"><span>第 {current} / {pages} 页 · 共 {total} 条</span>'
                              + ''.join(buttons) + '</nav>')


def paginate(rows, filters, key='page'):
    offset, nav = pager(filters,filters.get('radius',3000),filters.get('community',''),key,len(rows),10,'content')
    return rows[offset:offset+10], nav


def table(labels, rows):
    head = ''.join(f'<th>{name}</th>' for name in labels)
    body = ''.join('<tr>'+''.join(f'<td data-label="{name}">{value}</td>' for name,value in zip(labels,row))+'</tr>' for row in rows)
    if not body:
        return '<p class="empty">暂无符合条件的记录</p>'
    return f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def local_time(stamp):
    if not stamp:
        return '—'
    return datetime.fromisoformat(stamp if '+' in stamp or stamp.endswith('Z') else stamp+'+00:00').astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M')


TYPES = {'community':'小区','bank':'银行网点','atm':'ATM'}


def search_bar(filters):
    options = ''.join(f'<option value="{k}"{" selected" if filters.get("category")==k else ""}>{v}</option>' for k,v in TYPES.items())
    view = filters['view']
    job = filters.get('job_id')
    job_field = f'<input type="hidden" name="job_id" value="{escape(job)}">' if job else ''
    return (f'<form class="bar" action="/"><input type="hidden" name="view" value="{view}">' + job_field +
            f'<input name="q" aria-label="搜索名称" placeholder="搜索地点名称" maxlength="60" value="{escape(filters.get("q",""))}">'
            f'<select name="category" aria-label="地点类型"><option value="">全部类型</option>{options}</select>'
            f'<button>搜索</button><a class="plain" href="/?view={view}">重置</a></form>')


def matches(row, filters):
    return (not filters.get('category') or row['kind']==filters['category']) and filters.get('q','').casefold() in row['name'].casefold()


def location_diagram(community, rows, radius):
    """Draw a local, north-up sketch from the same records as the result list."""
    center = 150
    scale = 122 / radius
    meters_per_degree = 111195
    longitude_scale = math.cos(math.radians(community['latitude']))
    markers = []
    for number, row in enumerate(rows, 1):
        x = center + (row['longitude'] - community['longitude']) * meters_per_degree * longitude_scale * scale
        y = center - (row['latitude'] - community['latitude']) * meters_per_degree * scale
        if x == center and y == center:
            markers.append('<line x1="150" y1="150" x2="150" y2="128" stroke="#285e51"/>')
            y -= 22
        color = '#285e51' if row['kind'] == 'bank' else '#c99c5d'
        name = escape(row['name'], quote=True)
        markers.append(f'<a href="#place-{row["id"]}" aria-label="查看 {name} 的详情">'
                       f'<g data-kind="{row["kind"]}"><title>{name}</title>'
                       f'<circle cx="{x:.1f}" cy="{y:.1f}" r="11" fill="{color}"/>'
                       f'<text x="{x:.1f}" y="{y + 4:.1f}" fill="white">{number}</text></g></a>')
    return f'''
    <figure class="location-diagram">
      <svg viewBox="0 0 300 300" role="group" aria-labelledby="location-title location-description">
        <title id="location-title">相对位置示意图</title>
        <desc id="location-description">以所选小区为中心，上北下南，编号与查询列表对应。</desc>
        <circle cx="150" cy="150" r="122" fill="#e4efff" stroke="#93bcf8" stroke-dasharray="4 4"/><circle cx="150" cy="150" r="61" fill="none" stroke="#b6d1f5" stroke-dasharray="3 4"/>
        <path d="M28 150h244 M150 28v244" stroke="#b6d1f5"/>
        <text x="150" y="19">↑ 北</text>
        <circle cx="150" cy="150" r="7" fill="#253430"/>
        {''.join(markers)}
      </svg>
      <figcaption>中心深色点为小区，绿色为银行，金色为 ATM。虚线圆表示 {radius:,} 米查询范围。点编号可查看地点详情。位置来自样本参考坐标，图中不含道路。</figcaption>
    </figure>'''



def place_sources(reference):
    """Present the recorded source and distinguish a campus anchor from a facility entrance."""
    if reference is None:
        return '<p>坐标来源：暂无可核验记录。</p>'
    source = reference['source_id'].split(':', 1)[0]
    object_type, _, number = source.partition('/')
    if (reference['source_url'] == 'https://www.openstreetmap.org/'
            and object_type in ('node', 'way', 'relation') and number.isascii() and number.isdigit()):
        link = f'<a href="https://www.openstreetmap.org/{object_type}/{number}">OpenStreetMap 参考点</a>'
        evidence = {
            'way/533650675:citic-cuhksz-branch-area': (
                '中信银行开业公告',
                'https://www.citicbank.com/about/companynews/banknew/message/201911/t20191105_82445.html',
            ),
            'way/544063816:cuhksz-atm-area': (
                '校方入住手册',
                'https://harmonia.cuhk.edu.cn/sites/harmonia.prod.dpsite02.cuhk.edu.cn/files/2023-08/%EF%BC%88%E5%B7%B2%E5%8E%8B%E7%BC%A9%EF%BC%89%E7%A5%A5%E6%B3%A2%E4%B9%A6%E9%99%A2%E5%85%A5%E4%BD%8F%E6%89%8B%E5%86%8C-0815_0.pdf',
            ),
        }.get(reference['source_id'])
        verified = ''
        if evidence:
            label, url = evidence
            verified = f'<p>设施名称依据：<a href="{url}">{label}</a>。当前营业和通行情况待核实。</p>'
        return f'<p>坐标来源：{link}。直线距离按区域参考点估算，具体入口待核实。</p>{verified}'
    return f'<p>坐标来源：{escape(reference["source_url"])}</p>'


def verification_evidence(check):
    if not check:
        return ''
    url = escape(check['evidence_url'], quote=True)
    note = escape(check['note'])
    checked_at = local_time(check['checked_at'])
    return f'<p class="verification-evidence">记录于 {checked_at} 北京时间 · <a href="{url}" rel="noopener noreferrer">查看证据</a> · {note}</p>'


def verification_state(place, check):
    if check:
        if check['result'] == 'source_checked':
            return '资料来源已核对 · 现场情况仍待确认'
        return '待现场核验'
    if place['version'] > 1:
        return '未核验 · 请勿将本机修订当作真实结论'
    return '未核验'


def place_detail_html(place, fields, known_only=False):
    details = ''.join(f'<li>{escape(label)}：{escape(place[key] or "未知")}</li>'
                      for key, label in fields.items()
                      if not known_only or place[key] not in (None, '', '未知', '未知（待核对）'))
    return details or '<li>暂无可展示的扩展资料</li>'


def distance_label(meters):
    if meters == 0:
        return '同一参考点'
    if meters < 1000:
        return '不足 1 米' if meters < 1 else f'{meters:.0f} 米'
    return f'{meters / 1000:.2f} 公里'


def community_links(db, place, matches=None):
    if place['kind'] != 'bank':
        return ''
    if matches is None:
        matches = nearby_communities(db, place['id'], 3000)
    if not matches:
        return '<details><summary>查看网点周边小区</summary><p>3 公里内暂无已入库小区。</p></details>'
    links = ''.join(
        f'<li data-metres="{item["distance_m"]}"><a href="/?community={item["id"]}&radius=3000&kind=all">{escape(item["name"])}</a>'
        f' · {distance_label(item["distance_m"])}（直线估算）'
        f'<details><summary>小区资料</summary><ul>{place_detail_html(item, COMMUNITY_FIELDS)}</ul></details></li>'
        for item in matches)
    return (f'<details class="reverse-homes"><summary>网点周边小区（{len(matches)}）</summary>'
            '<div class="reverse-controls" hidden><input type="search" aria-label="搜索周边小区" placeholder="输入小区名" maxlength="60">'
            '<select aria-label="距网点直线距离"><option value="500">500 米内</option><option value="1000">1 公里内</option>'
            '<option value="2000">2 公里内</option><option value="3000" selected>3 公里内</option></select></div>'
            '<div class="reverse-pages" hidden><span role="status"></span>'
            '<button type="button">上一页</button><button type="button">下一页</button></div>'
            f'<ul>{links}</ul></details>')



def import_panel(hidden):
    return f"""
<details class="jobs-tool jobs-advanced" id="import-panel">
<summary>其他合规来源 JSON 导入（高级）</summary>
<p>用于一般地点数据。请选择或粘贴带来源和使用依据的 JSON。三路官方采集包请使用上方的官方资料离线包导入。</p>
<p>提交后仅生成待审核候选，管理员核对许可、位置和类别后才能入库。请勿粘贴高德临时搜索结果。</p>
<form method="post" action="/import">{hidden}
<label>选择 JSON 文件 <input type="file" id="import-file" accept=".json,application/json"></label>
<label for="import-data">文件内容（也可以直接粘贴）</label>
<textarea id="import-data" name="dataset" rows="4" required></textarea>
<p id="import-feedback" role="status"></p>
<button>校验并生成待审核候选</button></form>
<script>
document.getElementById("import-file").addEventListener("change", async (event) => {{
  const file = event.target.files[0];
  const input = document.getElementById("import-data");
  const feedback = document.getElementById("import-feedback");
  input.value = "";
  feedback.textContent = "";
  if (!file) return;
  if (file.size > {MAX_IMPORT_BYTES}) {{
    feedback.textContent = "文件超过 64 KB，请分批导入。";
    return;
  }}
  try {{
    const text = await file.text();
    if (event.target.files[0] === file) input.value = text;
  }} catch {{
    feedback.textContent = "无法读取文件，请重选或粘贴内容。";
  }}
}});
</script></details>"""


def collection_panel(db, hidden, filters, radius=3000):
    filters = dict(filters or {}, view='candidates', radius=radius)
    job = filters.get('job_id')
    pending = db.execute("""SELECT c.*, j.provider, j.trigger FROM collection_candidates c
        JOIN collection_jobs j ON j.id=c.job_id WHERE c.status='pending'
        AND (? IS NULL OR c.job_id=?) ORDER BY c.id DESC""", (job or None, job or None))
    rows = []
    for record in pending:
        snapshot = json.loads(record['dataset_json'])
        item = snapshot['places'][0]
        if matches(item, filters):
            rows.append((record, item, snapshot))
    batch, nav = paginate(rows, filters, 'candidate_page')
    output = ''
    dialogs = ''
    has_imports = db.execute("SELECT 1 FROM sqlite_master WHERE name='place_imports'").fetchone()
    known_places = db.execute('SELECT id,kind,name,address,longitude,latitude FROM places').fetchall()
    for record, item, snapshot in batch:
        current = None
        notice_source = COMMUNITY_NOTICE_SOURCES.get(record['provider'])
        if notice_source:
            current = db.execute('SELECT * FROM places WHERE id=?', (item['target_place_id'],)).fetchone()
        elif has_imports:
            current = db.execute("""SELECT p.* FROM places p JOIN place_imports i ON p.id=i.place_id
                WHERE i.source_url=? AND i.source_id=?""", (record['source_url'], record['source_id'])).fetchone()
        old = ''
        if current:
            old = ('<h3>库内记录 · 版本 %s</h3><p>%s · %s</p><p>%s, %s</p><ul>%s</ul>'
                   % (current['version'], escape(current['name']), escape(current['address']), current['longitude'], current['latitude'],
                      place_detail_html(current, COMMUNITY_FIELDS if current['kind'] == 'community' else BANK_FIELDS)))
        origin = escape(item.get('source_url', record['source_url']))
        terms = escape(item.get('permission_url', snapshot.get('permission_url', '')))
        name = escape(item['name'])
        source = notice_source[1] if notice_source else ('OpenStreetMap' if record['provider'] == 'osm' else '文件导入')
        if record['trigger'] == 'offline':
            source += ' · 离线导入'
        address = escape(item['address'])
        lat, lon = item['latitude'], item['longitude']
        coordinates_label = '库内 WGS84 参考坐标' if notice_source else 'WGS84 参考坐标'
        fields = COMMUNITY_FIELDS if item['kind'] == 'community' else BANK_FIELDS
        extra = ''.join('<li>%s：%s</li>' % (label, escape(str(item[k]))) for k, label in fields.items() if item.get(k))
        duplicates = [] if notice_source or current else possible_place_matches(item, known_places)
        duplicate_details = ''
        if duplicates:
            suggestions = ''.join('<li>%s · %s · 相距约 %s 米%s</li>' % (escape(place['name']), escape(place['address']), meters, ' · 地址一致' if same else '') for place, meters, _, same in duplicates)
            duplicate_details = '<h3>疑似重复，请核对</h3><ul>%s</ul><p>请核对是否是同一地点。</p>' % suggestions
        preview = 'https://www.openstreetmap.org/?mlat=%s&amp;mlon=%s#map=17/%s/%s' % (lat, lon, lat, lon)
        current_label = ('已有记录 · 版本 %s' % current['version']) if current else ('疑似重复' if duplicates else '待入库')
        comparison = kind_chip(item['kind']) + ' ' + (status_badge('approved', current_label, 'tone-info') if current else (status_badge('pending', '疑似重复', 'tone-pending') if duplicates else status_badge('pending', '待入库', 'tone-neutral')))
        output += (
            '<tr><td data-label="地点"><strong>%s</strong>%s</td><td data-label="来源">%s</td><td data-label="比对结果">%s</td>'
            '<td data-label="审核操作"><button class="light" type="button" data-open="candidate-%s">查看详情与审核</button></td></tr>'
            % (name, ('<div>' + status_badge('pending', '已有库内记录，确认后将更新') + '</div>') if current else '',
               escape(source), comparison, record['id']))
        dialogs += (
            '<dialog id="candidate-%s" aria-label="审核%s" style="width:min(600px,94vw)"><form method="dialog"><button class="dialog-close plain" aria-label="关闭候选详情">关闭 ×</button></form>'
            '<h2>%s</h2><div class="place-meta">%s<span class="badge">来源：%s</span></div><p>%s</p>%s%s'
            '<h3>采集资料</h3><p><b>地址：</b>%s</p><ul>%s</ul>'
            '<p class="dialog-note">来源编号：%s<br>%s：%s, %s</p>'
            '<p class="dialog-note"><a href="%s" target="_blank" rel="noreferrer">在地图核对 ↗</a> · <a href="%s" target="_blank" rel="noreferrer">查看来源 ↗</a> · <a href="%s" target="_blank" rel="noreferrer">使用许可 ↗</a></p>'
            '<form class="fb-form" method="post" action="/candidate" style="margin-top:14px;gap:12px">%s<input type="hidden" name="candidate_id" value="%s">'
            '<label style="display:flex;align-items:flex-start;gap:8px;font-size:13px;font-weight:500"><input type="checkbox" name="permission_confirmed" value="yes" required style="width:17px;height:17px;min-height:0;margin-top:3px"> 已确认地点信息、来源及保存许可</label>'
            '<div class="dialog-actions"><button name="decision" value="accept">%s</button><button class="secondary" formnovalidate name="decision" value="reject">驳回</button></div></form></dialog>'
            % (record['id'], name, name, kind_chip(item['kind']), escape(source), escape(address), old, duplicate_details, address, extra,
               escape(record['source_id']), coordinates_label, lon, lat, preview, origin, terms, hidden, record['id'], '确认更新' if current else '确认入库'))
    # approved/rejected history counts for this job/all
    base_where = ' AND job_id=?' if job else ''
    base_args = (job,) if job else ()
    st = {r['status']: r['n'] for r in db.execute("SELECT status, COUNT(*) AS n FROM collection_candidates WHERE 1=1" + base_where + " GROUP BY status", base_args)}
    summary = ('<div class="queue-summary"><span class="due">待审核 %d</span><span>已入库或更新 %d</span><span>已驳回 %d</span></div>'
               % (st.get('pending', 0) if not job else len(rows), st.get('accepted', 0), st.get('rejected', 0)))
    job_note = ''
    if job:
        job_note = ('<div class="task-batch-note">%s 当前只显示任务 #%s 的待审核候选 · <a href="/?view=candidates">查看全部待审核候选</a></div>' % (icon('layers'), escape(job)))
    heading = ('待审核共 %d 条' % len(rows)) if not job else ('任务 #%s 待审核 %d 条' % (escape(job), len(rows)))
    return ('<section class="surface">' + summary + job_note + '<div class="row" style="margin-bottom:8px"><h2>%s</h2><a href="/?view=candidates">刷新</a></div>' % heading
            + search_bar(filters)
            + '<table><thead><tr><th>地点与类型</th><th>来源</th><th>比对结果</th><th>审核</th></tr></thead><tbody>%s</tbody></table>%s%s'
            '</section>' % (output or '<tr><td colspan="4"><div class="empty">当前没有待审核候选。新采集的地点和文件导入结果会出现在这里。</div></td></tr>', nav, dialogs))


def jobs_panel(db, hidden, filters, overview=False):
    jobs = db.execute("""SELECT j.*, p.name AS area FROM collection_jobs j
                         LEFT JOIN places p ON p.id=j.target_community_id ORDER BY j.id DESC""").fetchall()
    state_filter = filters.get('job_state', '')
    selected_jobs = [j for j in jobs if j['status'] == state_filter] if state_filter else jobs
    batch, nav = (jobs[:5], '') if overview else paginate(selected_jobs, filters)
    pending_by_job = dict(db.execute("""SELECT job_id, COUNT(*) FROM collection_candidates
        WHERE status='pending' GROUP BY job_id"""))
    latest = {}
    for job in jobs:
        if job['provider'] == 'osm':
            latest.setdefault(job['target_community_id'], job['status'])
    rows = ''
    for job in batch:
        osm = job['provider'] == 'osm'
        area_label = escape(job['area'] or '校园全域') if osm else ('本机文件' if job['source_type'] == 'local_json' else '上传文件')
        if job['provider'] in COMMUNITY_NOTICE_SOURCES:
            area_label = COMMUNITY_NOTICE_SOURCES[job['provider']][1]
        provider_name = {'osm': 'OpenStreetMap', 'longcheng': '龙城街道办', 'longgang_education': '龙岗区教育局', 'shenzhen_green_property': '深圳市住房和建设局'}.get(job['provider'], '管理员上传' if job['source_type'] == 'upload' else '本机文件')
        status = job['status']
        label = JOB_STATE.get(status, status)
        if '504' in (job['error'] or ''):
            label = '服务超时'
            tone = 'tone-pending'
        else:
            tone = JOB_TONE.get(status, 'tone-neutral')
        action = ''
        if status == 'failed':
            if osm and latest.get(job['target_community_id']) == 'success':
                action = '<span class="tag neutral">后续已成功</span>'
            elif osm or job['source_type'] == 'local_json':
                action = '<form action="/retry" method="post">' + hidden + '<input type="hidden" name="job_id" value="%s"><button class="light">重新采集</button></form>' % job['id']
            else:
                action = '请从上方来源重新采集' if job['provider'] in WEB_NOTICES else '请重新上传'
        pending_count = pending_by_job.get(job['id'], 0)
        if pending_count:
            action = '<a href="/?view=candidates&amp;job_id=%s">审核本批 %s 条 →</a>' % (job['id'], pending_count)
        detail = ('<details><summary>%s</summary><small>任务 #%s · %s · 来源 %s%s</small></details>'
                  % (area_label, job['id'], {'scheduled':'定时','offline':'离线导入'}.get(job['trigger'], '手动'), provider_name,
                     ('<br>结束 %s<br><span style="color:#9b3c33">%s</span>' % (local_time(job['finished_at']), escape(job['error']))) if job['error'] else ('<br>完成 %s 北京时间' % local_time(job['finished_at']) if job['finished_at'] else '')))
        if job['trigger'] == 'offline':
            detail += ('<details class="job-package-digest"><summary>离线包摘要</summary><small style="overflow-wrap:anywhere">'
                       '文件 SHA-256<br>%s<br>官网响应 SHA-256<br>%s</small></details>'
                       % (escape(job['source_path']), escape(job['response_sha256'])))
        rows += ('<tr><td data-label="区域 / 来源">%s</td><td data-label="开始时间（北京时间）">%s</td>'
                 '<td data-label="状态">%s</td><td data-label="新候选">%s</td><td data-label="操作">%s</td></tr>'
                 % (detail, local_time(job['started_at']), status_badge(status, label, tone), job['candidate_count'], action or '<span style="color:#9aa69d">—</span>'))
    if not rows:
        rows = '<tr><td colspan="5"><div class="empty">暂无符合筛选条件的采集任务。</div></td></tr>'
    more = ''
    if not overview:
        options = ''.join('<option value="%s"%s>%s</option>' % (k, ' selected' if state_filter == k else '', v) for k, v in JOB_STATE.items())
        more = ('<form class="bar job-filter" action="/"><input type="hidden" name="view" value="jobs">'
                '<select name="job_state" aria-label="任务状态"><option value="">所有状态</option>%s</select>'
                '<button class="light" type="submit">筛选任务</button><a class="plain" href="/?view=jobs">重置</a></form>' % options)
    if overview:
        more = '<a href="/?view=jobs">全部任务 →</a>'
    return ('<div class="row" style="margin-bottom:12px"><h2>最近采集</h2>%s</div>'
            '<table><thead><tr><th>区域 / 来源</th><th>开始时间（北京）</th><th>状态</th><th>新候选</th><th>操作</th></tr></thead><tbody>%s</tbody></table>%s' % (more, rows, nav))


def dashboard(db, hidden, filters, inventory):
    counts = [sum(inventory.values())]
    for name in ('collection_candidates', 'corrections', 'facility_feedback'):
        counts.append(db.execute("SELECT COUNT(*) FROM %s WHERE status='pending'" % name).fetchone()[0])
    pending_jobs = db.execute("SELECT COUNT(*) FROM collection_jobs WHERE status IN ('pending','running')").fetchone()[0]
    total = max(1, counts[0])
    bars = ''
    for k, title, symbol in (('community', '住宅小区', 'building'), ('bank', '银行网点', 'bank'), ('atm', '独立 ATM', 'atm')):
        value = inventory.get(k, 0)
        bars += ('<div class="bar-row"><span class="barlabel">%s</span><i><b style="width:%.3f%%"></b></i><b>%d</b></div>'
                 % (escape(title), 100 * value / total, value))
    top = ''
    priority = priority_due_regions(db)[:3]
    for i, x in enumerate(priority, 1):
        top += '<li><a class="rank-name" href="/?view=queue"><span class="rank-no">%d</span>%s</a><b>%d 分</b></li>' % (i, escape(x['name']), x['score'])
    if not top:
        top = '<li><span class="rank-name">暂无待核验区域</span></li>'
    cards = (
        _metric('places', '收录地点', counts[0], '查看并维护全部地点资料', 'pin')
        + _metric('reviews', '待审纠错', counts[2], '建议通过前不修改资料' if counts[2] else '当前没有待审核建议', 'edit', 'attention' if counts[2] else '')
        + _metric('candidates', '待审核候选', counts[1], '核对来源许可后再入库' if counts[1] else '当前没有新候选', 'shield', 'alert' if counts[1] else '')
        + _metric('inbox', '待处理反馈', counts[3], '停业与补充线索待核实' if counts[3] else '当前没有待处理线索', 'chat', 'review' if counts[3] else '')
    )
    quick = ''
    for key, label, hint in (('jobs', '数据采集', '查看任务与导入来源'), ('queue', '核验队列', '按查询热度排序核实'), ('history', '历史记录', '回看版本与核验留痕'), ('places', '地点管理', '维护资料并记录核验'), ('candidates', '候选审核', '逐条确认入库或驳回'), ('reviews', '纠错审核', '审核地址纠错建议')):
        quick += '<a class="quick-link" href="/?view=%s">%s<span><strong>%s</strong><small>%s</small></span>%s</a>' % (key, icon('shield' if key in ('candidates', 'reviews') else ('layers' if key == 'jobs' else ('rank' if key == 'queue' else ('history' if key == 'history' else 'pin')))), label, hint, icon('chevron'))
    html = (
        '<p class="page-lead">先看哪些待办需要处理：<b>纠错</b>决定资料是否更新，<b>候选</b>决定来自外部的新地点是否入库，<b>反馈</b>记录读者的补充与停业线索。每个数字都来自当前数据库的实时查询。</p>'
        + '<section class="metrics" aria-label="待办概览">' + cards + '</section>'
        + '<div class="dash-grid"><section class="surface"><div class="row"><h2>地点构成</h2><a href="/?view=statistics">查看覆盖统计 →</a></div>'
          '<p>当前共收录 %d 条地点记录，按类型分布如下；银行与独立 ATM 分开计数。</p><div class="donut-row">%s</div></section>'
          '<section class="surface"><div class="row"><h2>核验优先级</h2><a href="/?view=queue">查看完整队列 →</a></div>'
          '<p>优先分 = 查询次数 × 2 + 待核对设施数 + 待处理反馈 × 5。分数越高，越建议优先核实。</p><ol class="rank">%s</ol></section></div>'
        % (counts[0], bars, top))
    html += '<section class="surface"><div class="row"><h2>常用入口</h2>' + ('<span class="task-batch-note">%s %d 个任务排队或执行中</span>' % (icon('clock'), pending_jobs) if pending_jobs else '') + '</div><div class="quick-links">' + quick + '</div></section>'
    return html + '<section class="dashboard-job-history">' + jobs_panel(db, hidden, filters, True) + '</section>'


@lru_cache(maxsize=6)
def coverage_metrics(centers, points):
    # Ordered coordinates form the entire key. Edits automatically miss the cache.
    result = []
    for center in centers:
        distances = [distance_m(center, point) for point in points]
        result.append((min(distances, default=float('inf')), sum(d <= 3000 for d in distances)))
    return tuple(result)


def statistics_panel(db, communities, filters=None, radius=3000):
    filters = filters or {}
    district = has_longgang_handoff(db)
    kind = filters.get('kind', 'all')
    labels = {'all': '银行或 ATM', 'bank': '银行网点', 'atm': 'ATM'}
    facilities = list(db.execute("SELECT kind, longitude, latitude FROM places WHERE kind IN ('bank','atm')"))
    points = tuple((p['longitude'], p['latitude']) for p in facilities if kind == 'all' or p['kind'] == kind)
    centers = tuple((home['longitude'], home['latitude']) for home in communities)
    ranking = [(home, nearest, count) for home, (nearest, count)
               in zip(communities, coverage_metrics(centers, points))]
    total = len(ranking)
    if not total:
        return '<p>尚未收录小区。</p>'
    coverage = {r: sum(d <= r for _, d, _ in ranking) for r in (500, 1000, 2000, 3000)}
    hits = coverage[1000]
    percent = hits * 100 / total
    tabs = ''.join('<a href="/?view=statistics&amp;kind=%s"%s>%s</a>' % (key, ' aria-current="true"' if key == kind else '', label) for key, label in [('all', '全部'), ('bank', '银行'), ('atm', 'ATM')])
    chart = ''
    for r, n in coverage.items():
        unit = ('%g 公里' % (r / 1000)) if r >= 1000 else ('%d 米' % r)
        chart += ('<li><div class="bar-meta"><strong>%s内</strong><span>%d 个小区</span></div>'
                  '<div class="bar-track"><i style="width:%.3f%%"></i></div><span class="bar-share">%.0f%%</span></li>'
                  % (unit, n, 100 * n / total, 100 * n / total))
    sort = filters.get('sort', 'count')
    nearest = sort == 'nearest'
    # Coverage ranking is over all communities; the table shows every community across pages.
    ranking.sort(key=lambda item: (
        item[1] if nearest else -item[1] if sort == 'farthest' else -item[2],
        item[0]['name'], item[0]['id']))
    query = dict(view='statistics', kind=kind, page=filters.get('page', '1'), sort=sort)
    offset, nav = pager(query, 3000, '', 'page', total, 6, 'breakdown')
    rows = ''
    max_count = max(1, len(points))
    for home, distance, count in ranking[offset:offset + 6]:
        proximity = ('范围内未收录' if not count else '共用参考点' if distance == 0 else
                     '约 %.2f 公里' % (distance / 1000) if distance >= 1000 else '约 %d 米' % max(1, round(distance)))
        url = '/?community=%s&amp;radius=3000&amp;kind=%s' % (home['id'], kind)
        rows += ('<a class="breakdown-row" href="%s"><strong>%s</strong><span>%s</span>'
                 '<span class="count-cell"><i><b style="width:%.3f%%"></b></i><strong>%d 处</strong></span>%s</a>'
                 % (url, escape(home['name']), '最近已收录 · ' + proximity, 100 * count / max_count, count, icon('chevron')))
    sort_links = ''.join(
        '<a href="/?view=statistics&amp;kind=%s&amp;sort=%s#breakdown"%s>%s</a>' %
        (kind, key, ' aria-current="true"' if key == sort else '', label)
        for key, label in (('count','数量优先'),('nearest','较近优先'),('farthest','较远优先')))
    banks = sum(p['kind'] == 'bank' for p in facilities)
    scope = {'all': '%d 家银行、%d 台 ATM' % (banks, len(facilities) - banks),
             'bank': '%d 家银行' % banks, 'atm': '%d 台 ATM' % (len(facilities) - banks)}[kind]
    kind_phrase = labels[kind]
    if kind == 'all':
        headline = '银行或 ATM 覆盖率'
        measure = '任一家已收录的银行或任一独立 ATM 计入'
    elif kind == 'bank':
        headline = '银行网点覆盖率'
        measure = '仅统计已收录的银行营业网点，不计 ATM'
    else:
        headline = '独立 ATM 覆盖率'
        measure = '仅统计已收录的独立 ATM 设备，不计银行网点'
    panel = '''
    <div class="page-stats">
      <section class="page-hero"><div class="hero-copy"><span class="eyebrow">%(area)s网点覆盖概览</span>
        <h1>小区周边网点覆盖率</h1>
        <p class="lead">比较不同距离下，全部 %(total)d 个小区有多少能找到已收录的%(kind_phrase)s。查单个小区请前往<a href="/?view=homes">小区资料</a>。</p></div>
        </section>
      <div class="reach">
        <div class="reach-toolbar"><div class="reach-tools"><span class="reach-scope">收录口径：%(total)d 个小区 · %(scope)s</span>
          <div class="reach-tabs" role="group" aria-label="网点类型">%(tabs)s</div></div></div>
        <div class="reach-grid">
          <section class="reach-summary" aria-label="核心覆盖指标"><div class="summary-copy"><span class="overline">直线距离 · 1 公里内</span>
            <h2>%(headline)s</h2><div class="summary-big"><strong>%(hits)d</strong><span>个小区有网点</span></div>
            <p class="insight">另有 <b>%(missing)d 个</b>小区在该范围内未找到已收录网点。%(measure)s。</p></div>
            <div class="reach-ring" style="--share:%(percent).4f%%" role="img" aria-label="%(percent).0f%% 的小区在 1 公里内有网点"><div><strong>%(percent).0f%%</strong><span>覆盖率</span></div></div></section>
          <section class="surface reach-bars"><div class="surface-head"><div><h2>不同距离下的覆盖小区数</h2><span>每个距离独立统计，该距离内有任意已收录网点的小区只计一次</span></div></div>
            <ul class="coverage-bars">%(chart)s</ul>
            <p class="bar-note">覆盖率 = 覆盖小区数 ÷ %(total)d。按参考坐标计算直线距离，不代表步行或驾车可达时间。</p></section>
        </div>
        <p class="reach-note">仅统计已收录的%(kind_phrase)s（%(scope)s），不代表现实中全部网点。共用同一参考点时按实际计算值为 0 米；是否设有 ATM 以独立设备表为准，不把银行内设 ATM 标注计入台数。</p>
        <section class="surface breakdown" id="breakdown"><div class="surface-head"><div><h2>逐小区覆盖明细</h2><p>点击任意小区，直接打开它的周边地图查看具体网点。</p></div>
          <div class="reach-tabs" aria-label="明细排序">%(sort_links)s</div></div>
          <div class="coverage-list" role="table" aria-label="各小区 3 公里内网点覆盖明细">
            <div class="coverage-head-row" role="row"><span role="columnheader">小区名称</span><span role="columnheader">最近已收录网点</span><span role="columnheader">3 公里内已收录网点数</span><span></span></div>
            %(rows)s
          </div>%(nav)s
          <p class="breakdown-note">每页展示 6 个小区，可按网点数或最近网点距离排序。点一行可进入该小区的周边地图并带上当前网点类型。</p>
        </section>
      </div>
    </div>''' % dict(area='龙岗区 · ' if district else '', total=total, kind_phrase=kind_phrase, hits=hits, missing=total - hits, scope=scope, tabs=tabs,
                    headline=headline, measure=measure, percent=percent, chart=chart, sort_links=sort_links, rows=rows, nav=nav)
    # Data-gap note: only shows avg-price distribution if numeric comparable prices exist; otherwise states the gap honestly.
    evidence = {}
    if district:
        evidence = {row['place_id']: json.loads(row['record_json']) for row in db.execute(
            """SELECT place_id, record_json FROM place_import_evidence
               JOIN places ON places.id=place_id WHERE kind='community' AND avg_price IS NOT NULL""")}
    known_prices, price_dates = [], set()
    for row in communities:
        price = numeric_home_value(row['avg_price'], 'avg_price')
        if price is None or price <= 0:
            continue
        published = reference_price_date(row['avg_price'], evidence.get(row['id'], {}))
        if published:
            known_prices.append(price)
            price_dates.add(published)
    if known_prices:
        price_bars = ''
        for label, lower, upper in [('低于 3 万', 0, 30000), ('3 万至不足 5 万', 30000, 50000), ('5 万至不足 7 万', 50000, 70000), ('7 万及以上', 70000, float('inf'))]:
            count = sum(lower <= value < upper for value in known_prices)
            price_bars += '<li><strong>%s</strong><meter max="%d" value="%d"></meter><span>%d 个</span></li>' % (label, len(known_prices), count, count)
        panel += ('<section class="surface data-gaps"><div class="gap-icon">' + icon('bank') + '</div><div><h2>官方历史二手住房成交参考价分布（元/㎡）</h2>'
                  '<p>统计 %d 个小区中有历史参考价记录的 %d 个，缺失值不计为零。历史参考价不代表当前市场价格。</p><ul class="statistics-bars">%s</ul></div></section>' % (len(communities), len(known_prices), price_bars))
        panel += '<p class="reach-note">参考价发布日 ' + escape('、'.join(sorted(price_dates))) + ' · <a href="https://zjj.sz.gov.cn/csml/fdchcsfzyjzx/xxgk/tzgg/content/post_8545737.html">深圳市住房和建设局原公告</a> · 数据开放信息由深圳市政府数据开放平台提供。</p>'
    else:
        panel += ('<section class="surface data-gaps"><div class="gap-icon">' + icon('info') + '</div><div><h2>均价、建成年份等小区资料暂未纳入统计</h2>'
                  '<p>统计页只回答「整体覆盖怎么样」。当前库中还没有可比的参考均价与建成年份，因此不展示均价分布；这些缺口不会被当作 0 计算。</p></div></section>')
    return panel


def queue_panel(db, hidden, filters):
    ranking = priority_due_regions(db)
    batch, nav = paginate(ranking, filters)
    rows = ''
    for x in batch:
        status = '<span class="tag success">已到期</span>' if x['due'] else '<span class="tag neutral">未到期</span>'
        action = '<form method="post" action="/collect-region">' + hidden + '<input type="hidden" name="target_id" value="%s"><button class="light">采集周边 1 公里</button></form>' % x['id']
        if x.get('job_id'):
            pass
        rows += '<tr><td data-label="小区名称"><strong>%s</strong></td><td data-label="查询">%s</td><td data-label="待核对">%s</td><td data-label="待处理反馈">%s</td><td data-label="优先分"><strong>%s</strong></td><td data-label="状态与间隔">%s<br><small>建议间隔 %d 小时</small></td><td data-label="操作">%s</td></tr>' % (
            escape(x['name']), x['searches'], x['unverified'], x['feedback'], x['score'], status, x['interval'] // 60, action)
    due_count = sum(1 for x in ranking if x['due'])
    mode = '自动调度已开启' if os.environ.get('LJ_OSM_AUTO') == '1' else '自动调度已关闭，可手动采集'
    empty = '<tr><td colspan="7"><div class="empty">暂无需要核验的小区。</div></td></tr>'
    body = '<table><thead><tr><th>小区名称</th><th>查询</th><th>待核对</th><th>反馈</th><th>优先分</th><th>状态</th><th>操作</th></tr></thead><tbody>' + (rows or empty) + '</tbody></table>' + nav
    return ('<p class="page-lead">不知道先核实哪里？队列按小区查询热度、未核对设施数和待处理反馈综合打分，管理员可直接触发某个到期区域或优先级最高的到期区域。</p>'
            '<section class="surface"><div class="queue-summary"><span class="due">已到期 %d 个区域</span><span>共 %d 个可采集区域参与排序</span></div>'
            '<div class="row"><div><h2>优先核验队列</h2><p>%s</p><p style="font-size:12.5px;color:var(--muted);margin:4px 0 0">常规 24 小时，累计查询满 5 次缩短为 6 小时，有待处理反馈时为 1 小时。</p></div>'
            '<form method="post" action="/collect-priority">' % (due_count, len(ranking), mode) + hidden + '<button type="submit">采集优先到期区域</button></form></div>'
            + body +
            '<div class="queue-rule"><b>排序与采集规则：</b>优先分 = 查询次数 × 2 + 待核对设施数 + 待处理反馈 × 5。按热度缩短建议间隔；仅保留校园 3 公里内候选，至少间隔 5 分钟。自动任务每小时最多一项，积压达 60 条暂停。</div></section>')

def facility_feedback_panel(db, hidden, community, is_admin, filters):
    rows = db.execute("""SELECT f.*, c.name AS community_name, p.name AS place_name
        FROM facility_feedback f JOIN places c ON c.id=f.community_id
        LEFT JOIN places p ON p.id=f.place_id ORDER BY (f.status='pending') DESC,f.id DESC""").fetchall()
    rows, nav = paginate(rows, filters)
    pending = db.execute("SELECT COUNT(*) FROM facility_feedback WHERE status='pending'").fetchone()[0]
    items = []
    for row in rows:
        # Do not display visitor free text publicly; avoid accidental personal information disclosure.
        status = {'pending':'待处理','resolved':'已处理','rejected':'已驳回'}[row['status']]
        item = (f'<li><strong>反馈 {row["id"]} · {"缺少银行/ATM" if row["kind"]=="missing" else "疑似停业"}</strong>'
                f' · {escape(row["community_name"])} · {escape(row["place_name"] or "") } · {status}')
        if is_admin:
            item += f'<p>{escape(row["description"])}</p>'
            if row['status'] == 'pending':
                item += (f'<form method="post" action="/collect-region">{hidden}'
                         f'<input type="hidden" name="target_id" value="{row["community_id"]}"><button>采集反馈区域</button></form>'
                         f'<form method="post" action="/facility-review">{hidden}'
                         f'<input type="hidden" name="feedback_id" value="{row["id"]}">'
                         '<label>处理结论<input name="resolution" maxlength="200" required></label>'
                         '<button name="decision" value="resolved">标记已处理</button><button name="decision" value="rejected">驳回</button></form>')
            elif row['resolution']:
                item += f'<p>处理结论：{escape(row["resolution"])}</p>'
        items.append(item + '</li>')
    if not is_admin:
        contents = '<ol class="records">' + ''.join(items) + '</ol>' if items else '<p>暂无补充或停业反馈</p>'
        return (f'<section class="surface activity"><h2>{icon("chat")} 网点补充与停业</h2>'
                f'<p>待处理 {pending} 条</p>{contents}{nav}</section>')
    return ('<section class="surface" id="facility-feedback">'+
            f'<h2>补充与停业反馈 · 待处理 {pending} 条</h2><ol class="records">' + (''.join(items) or '<li>暂无反馈</li>') + '</ol>'+nav+'</section>')


def home_field_sources(record):
    links = []
    for field, label in (('reference_price_source_url','官方历史参考价原表'),
                         ('property_fee_source_url','龙岗区住建局公租房公告')):
        if record.get(field):
            url = escape(source_link(record, field))
            links.append(f'<a href="{url}" target="_blank" rel="noopener">{label}</a>')
    return '<p class="verification-evidence">' + ' · '.join(links) + '</p>' if links else ''


def nearby_home_filter(db, communities, constraints):
    facilities = db.execute("SELECT kind, longitude, latitude FROM places WHERE kind IN ('bank','atm')").fetchall()
    points = {kind: [(p['longitude'], p['latitude']) for p in facilities if p['kind'] == kind]
              for kind in constraints}
    return [row for row in communities
            if all(any(distance_m((row['longitude'], row['latitude']), point) <= limit for point in points[kind])
                   for kind, limit in constraints.items())]


def home_condition_labels(conditions):
    labels = []
    if conditions.get('q'):
        labels.append('名称含「' + conditions['q'] + '」')
    for kind, label in (('bank', '银行'), ('atm', '独立 ATM')):
        if conditions.get(kind + '_radius'):
            distance = int(conditions[kind + '_radius'])
            unit = ('%g 公里' % (distance / 1000)) if distance >= 1000 else ('%d 米' % distance)
            labels.append(unit + '内有' + label)
    for key, label in (('price_min', '历史参考价 ≥ '), ('price_max', '历史参考价 ≤ ')):
        if conditions.get(key):
            labels.append(label + '{:,} 元/㎡'.format(int(conditions[key])))
    return ''.join('<li>{}</li>'.format(escape(label)) for label in labels)


def natural_home_panel(token, preview, conditions, relay=False):
    preview = preview or {}
    proposed = preview.get('conditions')
    buttons = '<button type="submit" name="parser" value="local">解析条件</button>'
    if relay or os.environ.get('LJ_DEEPSEEK_API_KEY'):
        buttons += '<button type="submit" name="parser" value="deepseek" class="btn-secondary">用 DeepSeek 解析</button>'
        hint = '<small>仅点「用 DeepSeek 解析」时发送这句话，请勿输入个人信息。</small>'
        if relay == 'hosted':
            hint = '<small>仅点「用 DeepSeek 解析」时，网站会将这句话发送至 DeepSeek。请勿输入个人信息。</small>'
        elif relay:
            hint = '<small>仅点「用 DeepSeek 解析」时，查询句会经演示者电脑发送至 DeepSeek。请勿输入个人信息。离线时可用本地解析。</small>'
    else:
        hint = '<small>本地解析支持小区名、银行与 ATM 的距离和历史参考价。</small>'
    feedback = ''
    if proposed:
        link = '/?' + urlencode(dict(view='homes', **proposed)) + '#home-results'
        feedback = ('<div class="natural-feedback"><div><strong>%s · 请确认筛选条件</strong><ul>%s</ul></div>'
                    '<a class="btn-primary" href="%s">确认并查找</a></div>' %
                    (escape(preview['method']), home_condition_labels(proposed), escape(link)))
    elif preview.get('message'):
        feedback = '<p class="natural-feedback" role="status">' + escape(preview['message']) + '</p>'
    applied = ('<div class="natural-applied"><strong>已应用条件</strong><ul>' + home_condition_labels(conditions) +
               '</ul><p>距离按已收录地点的参考坐标估算。参考价为 2021-02-08 官方历史参考价，缺失值不参加价格筛选。</p></div>') if conditions else ''
    return ('<section class="natural-homes" aria-labelledby="natural-homes-title"><h2 id="natural-homes-title">一句话找小区</h2>'
            '<form class="natural-form" method="post" action="/natural-homes"><input type="hidden" name="token" value="%s">'
            '<textarea id="home-question" name="question" aria-label="用一句话描述查询条件" rows="1" '
            'maxlength="%d" required autocomplete="off" placeholder="例如 3 公里内有 ATM，参考价不超过 5 万">'
            '%s</textarea><div class="natural-actions">%s</div>%s</form>%s%s</section>'
            % (escape(token), MAX_QUESTION, escape(preview.get('question', '')), buttons, hint, feedback, applied))


def evidence_filter(db, rows, filters, field, label, placeholder):
    """Use only the original handoff labels; no geocoding or name inference."""
    selected = filters.get(field, '')
    condition = "p.kind='community'" if field == 'subdistrict' else "p.kind IN ('bank','atm')"
    records = db.execute("SELECT p.id,e.record_json FROM places p LEFT JOIN place_import_evidence e "
                         "ON e.place_id=p.id WHERE " + condition)
    values = {pid: (json.loads(raw).get(field) or '').strip() if raw else '' for pid, raw in records}
    options = [(key, key) for key in sorted(set(values.values()) - {''})]
    if '' in values.values():
        options.append(('_missing', '未标注'))
    if selected:
        rows = [row for row in rows if (values.get(row['id']) or '_missing') == selected]
        if selected not in dict(options):
            options.append((selected, '无匹配项'))
    choices = ''.join('<option value="%s"%s>%s</option>' %
                      (escape(key), ' selected' if selected == key else '', escape(text))
                      for key, text in [('', placeholder)] + options)
    return rows, '<select name="%s" aria-label="%s">%s</select>' % (field, label, choices)


def home_directory(db, communities, filters, radius, token='', natural=None, relay=False):
    results = [row for row in communities if home_matches(row, filters) and matches(row, filters)]
    district = has_longgang_handoff(db)
    enabled = district and os.environ.get('LJ_NATURAL_SEARCH') == '1'
    constraints = {kind: int(filters[kind + '_radius']) for kind in ('bank', 'atm')
                   if enabled and filters.get(kind + '_radius')}
    if constraints:
        results = nearby_home_filter(db, results, constraints)
    area_input = ''
    if district:
        results, selector = evidence_filter(db, results, filters, 'subdistrict', '街道或社区', '全部区域')
        area_input = '<label>街道 / 社区' + selector + '</label>'
    batch, navigation = paginate(results, filters, 'home_page')
    checks = latest_verifications(db)
    query = escape(filters.get('q', ''))
    fields = [('year_min', '最早建成年份'), ('year_max', '最晚建成年份'),
              ('price_min', '最低参考价（元/㎡）'), ('price_max', '最高参考价（元/㎡）')]
    advanced = bool(area_input and filters.get('subdistrict')) or any(filters.get(key) for key, _ in fields)
    inputs = ''.join('<label>%s<input type="number" min="1" max="9999999" name="%s" value="%s" placeholder="不限"></label>'
                     % (label, key, escape(filters.get(key, ''))) for key, label in fields)
    options = ''.join('<option value="%s"%s>%s内</option>' % (r, ' selected' if r == radius else '', ('%d 公里' % (r // 1000)) if r >= 1000 else ('%d 米' % r)) for r in RADII)
    reset = '<a href="/?view=homes">清除筛选</a>' if query or advanced or radius != 3000 or constraints else ''
    active = {key: filters[key] for key in ('q', 'bank_radius', 'atm_radius', 'price_min', 'price_max')
              if filters.get(key)}
    assist = natural_home_panel(token, natural, active, relay) if enabled else ''
    preserved = ''.join('<input type="hidden" name="%s_radius" value="%d">' % (kind, limit)
                        for kind, limit in constraints.items())
    entries = []
    for row in batch:
        places = nearby_banks(db, row['id'], radius)
        banks = sum(place['kind'] == 'bank' for place in places)
        nearest = distance_label(places[0]['distance_m']) if places else '范围内未收录'
        atms = len(places) - banks
        address = row['address'].split('；坐标')[0]
        if address in ('', '未知', '未知（待核对）'):
            address = '详细地址待核实'
        address_esc = escape(address)
        name = escape(row['name'])
        url = '/?community=%s&amp;radius=%s&amp;kind=all' % (row['id'], radius)
        check = checks.get(row['id'])
        has_missing_hint = not address_esc or '待核实' in address_esc
        profile_rows = ''
        saved = (db.execute("SELECT record_json FROM place_import_evidence WHERE place_id=?",
                            (row['id'],)).fetchone() if district else None)
        evidence = json.loads(saved['record_json']) if saved else {}
        labels = {'property_fee': '物业费标准', 'amenity': '周边配套', 'administrative_community': '所属社区',
                  'primary_school_notice': '公办小学招生地段参考', 'green_property_rating': '绿色物业评价'}
        count_known = 0
        for key, label in labels.items():
            if row[key] not in (None, '', '未知', '未知（待核对）'):
                profile_rows += '<li><b>%s：</b>%s</li>' % (label, escape(row[key]))
                count_known += 1
        for key, label in (('built_year', '建成年代'), ('avg_price', '参考价')):
            if key == 'avg_price' and not reference_price_date(row[key], evidence):
                continue
            if row[key] not in (None, '', '未知', '未知（待核对）'):
                profile_rows += '<li><b>%s：</b>%s</li>' % (label, escape(row[key]))
                count_known += 1
        if not profile_rows:
            profile_rows = '<li>暂无可展示的扩展资料</li>'
        missing_note = ('<p class="missing-note">建成年代、参考价、物业费等未收录的项目不在此展示，也不作为 0 计。资料以核实来源为准；缺失项可在查询页或纠错与反馈中反映。</p>'
                        if count_known < 3 else '<p class="missing-note">以上资料为当前库内已收录内容，未填项目不展示，不作为 0 计。</p>')
        entries.append(
            '<li class="directory-row">'
            '<div class="home-id"><span class="home-monogram">%(building)s</span><div><button class="home-name" type="button" data-open="home-%(id)s">%(name)s</button><p>%(address)s</p></div></div>'
            '<div class="home-stats"><span class="home-count bank-count"><b>%(banks)s</b><small>家银行</small></span><span class="home-count atm-count"><b>%(atms)s</b><small>台 ATM</small></span></div>'
            '<span class="home-distance"><small>最近已收录网点</small>%(nearest)s</span>'
            '<div class="home-actions"><button class="btn-secondary" type="button" data-open="home-%(id)s" aria-label="查看%(name)s资料">小区资料</button><a href="%(url)s" aria-label="在周边地图查看%(name)s的银行和 ATM">看周边 %(arrow)s</a></div>'
            '<dialog id="home-%(id)s" class="home-dialog" aria-labelledby="home-title-%(id)s">'
            '<form method="dialog"><button class="dialog-close plain" aria-label="关闭小区资料">关闭 ×</button></form>'
            '<div class="home-dialog-head"><span class="home-monogram">%(building2)s</span><div><span class="eyebrow">小区资料 · 版本 %(version)s</span><h2 id="home-title-%(id)s">%(name)s</h2></div></div>'
            '<div class="address-box"><small>当前显示地址</small><p>%(address)s</p></div>'
            '<div class="home-dialog-counts"><div class="bank"><strong>%(banks)s</strong><span>家银行 · 直线 %(radius_label)s内已收录</span></div><div class="atm"><strong>%(atms)s</strong><span>台 ATM · 直线 %(radius_label)s内已收录</span></div><div><strong>%(nearest)s</strong><span>最近已收录网点</span></div></div>'
            '<p class="verification-state">%(verification)s</p>'
            '<h3>已收录资料</h3><ul class="profile-list">%(profile_rows)s</ul>%(missing_note)s%(evidence)s'
            '<div class="dialog-actions"><a class="btn-primary" href="%(url)s">打开该小区周边地图 %(arrow2)s</a></div>'
            '</dialog></li>' % dict(
                id=row['id'], name=name, address=address_esc, building=icon('building'), building2=icon('building'),
                banks=banks, atms=atms, nearest=nearest, url=url, arrow=icon('arrow'), arrow2=icon('arrow'),
                version=row['version'], radius_label=(('%g 公里' % (radius / 1000)) if radius >= 1000 else ('%d 米' % radius)),
                verification=escape(verification_state(row, check)),
                profile_rows=profile_rows, missing_note=missing_note,
                evidence=verification_evidence(check) + home_field_sources(evidence)))
    listing = ('<div class="directory-row directory-labels"><span>小区名称与位置</span><span></span></div><ul>' + ''.join(entries) + '</ul>') if entries else (
        '<div class="home-empty"><h3>没有找到符合条件的小区</h3><p>试试更短的名称，或清除筛选条件再找。</p><a href="/?view=homes">查看全部小区</a></div>')
    inventory = {row['kind']: row['total'] for row in db.execute('SELECT kind, COUNT(*) AS total FROM places GROUP BY kind')}
    total_communities = inventory.get('community', 0)
    if filters.get('q') or advanced or radius != 3000 or constraints:
        result_text = '找到 <strong>%d</strong> 个符合条件的小区' % len(results)
    else:
        result_text = '全部 <strong>%d</strong> 个已收录小区' % len(results)
    return '''
    <div class="directory">
      <section class="page-hero"><div class="hero-copy"><span class="eyebrow">%(area)s小区目录</span>
        <h1>小区资料</h1>
        <p class="lead">查地址、历史参考价和周边网点。</p></div>
        <div class="hero-facts"><div class="fact-home"><strong>%(total_communities)d</strong><span>已收录小区</span></div></div></section>
      <div class="dir-search-card"><form class="directory-search" action="/" role="search"><input type="hidden" name="view" value="homes">%(preserved)s
        <label class="search-input">%(search)s<span class="field-caption">小区名称</span><input type="search" name="q" aria-label="小区名称" value="%(query)s" maxlength="60" placeholder="例如：中海康城"></label>
        <div class="radius-field"><span class="field-caption">网点统计范围</span><select aria-label="周边范围" name="radius">%(options)s</select></div>
        <button type="submit">搜索小区</button>
        <details%(open)s><summary>%(tune)s %(filter_title)s</summary><div>%(inputs)s<button type="submit">应用筛选</button></div>
          <small>按建成年份或参考价筛选只会匹配有该项资料的小区，缺失值不计为零。</small></details>
      </form></div>
      %(assist)s
      <div class="directory-summary" id="home-results">%(result_text)s%(reset)s<span>%(radius_label)s内已收录网点按直线距离统计，同一网点在同一小区只计一次</span></div>
      <div class="directory-list">%(listing)s%(navigation)s</div></div>''' % dict(
        area='龙岗区 · ' if district else '', total_communities=total_communities, search=icon('search'), query=query, options=options,
        open=' open' if advanced else '', tune=icon('tune'), inputs=area_input + inputs, result_text=result_text, reset=reset,
        assist=assist, preserved=preserved, filter_title='区域与资料筛选' if district else '补充资料筛选',
        radius_label=('%d 公里' % (radius // 1000)) if radius >= 1000 else ('%d 米' % radius),
        listing=listing, navigation=navigation)


STATUS_TONE = {'pending': 'tone-pending', 'approved': 'tone-success', 'rejected': 'tone-danger'}


JOB_STATE = {'pending': '排队中', 'running': '执行中', 'success': '成功', 'failed': '失败'}


JOB_TONE = {'pending': 'tone-pending', 'running': 'tone-info', 'success': 'tone-success', 'failed': 'tone-danger'}


FB_STATUS = {'pending': ('待处理', 'tone-pending'), 'resolved': ('已处理', 'tone-success'), 'rejected': ('已驳回', 'tone-danger')}


FB_KIND = {'missing': '缺少银行 / ATM', 'closure': '疑似停业'}


KIND_LABEL = {'bank': '银行网点', 'atm': 'ATM', 'community': '住宅小区'}


def kind_chip(kind):
    label = 'ATM' if kind == 'atm' else ('银行' if kind == 'bank' else KIND_LABEL.get(kind, '地点'))
    return '<span class="type-chip %s">%s</span>' % (kind, escape(label))


def status_badge(status, label=None, tone=None):
    if label is None:
        label, tone = FB_STATUS.get(status, (status, 'tone-neutral'))
        if status in STATUS_TONE:
            label = STATUS.get(status, label)
            tone = STATUS_TONE[status]
        if status in JOB_STATE:
            label, tone = JOB_STATE[status], JOB_TONE[status]
    return '<span class="status-badge %s">%s</span>' % (tone or 'tone-neutral', escape(label))


def correction_list(db, hidden, can_review, filters=None, paged=False):
    """Address correction records; visitors never receive admin action buttons."""
    pending = db.execute("SELECT COUNT(*) FROM corrections WHERE status='pending'").fetchone()[0]
    entries = db.execute('''SELECT corrections.*, places.name, places.kind FROM corrections
        JOIN places ON places.id = corrections.place_id
        ORDER BY (corrections.status='pending') DESC, corrections.id DESC''').fetchall()
    entries = [dict(row) for row in entries]
    nav = ''
    if paged and filters:
        entries, nav = paginate(entries, filters, 'history_page')
    records = ''
    labels = {'pending': '待审核', 'approved': '已通过', 'rejected': '已驳回'}
    for row in entries:
        buttons = ''
        if can_review and row['status'] == 'pending':
            buttons = ('<div class="record-actions"><form method="post" action="/review">' + hidden
                       + '<input type="hidden" name="id" value="%s">' % row['id']
                       + '<button name="decision" value="approve">审核通过</button>'
                       + '<button class="secondary" name="decision" value="reject">驳回</button></form></div>')
        check = ''
        if can_review and row['status'] != 'pending':
            check = (f'<p class="record-reason"><b>审核记录</b><span>{escape(local_time(row["reviewed_at"]))} 北京时间处理</span></p>')
        records += (
            '<li class="record-item"><div class="record-top">'
            + status_badge(row['status'], labels[row['status']], STATUS_TONE[row['status']])
            + kind_chip(row['kind'])
            + f'<span class="record-id">纠错 #{row["id"]}</span></div>'
            + f'<p class="record-title">{escape(row["name"])}</p>'
            + '<div class="address-pair"><div><small>当前地址</small><p>%s</p></div><span>→</span>'
              '<div><small>建议地址</small><p>%s</p></div></div>' % (escape(row['old_address']), escape(row['proposed_address']))
            + (f'<p class="record-reason"><b>纠错依据</b><span>{escape(row["reason"])}</span></p>' if can_review else
               f'<details class="feedback-reason"><summary>查看纠错依据</summary><p>{escape(row["reason"])}</p></details>')
            + f'<p class="record-reason"><b>提交时间</b><span>{escape(local_time(row["submitted_at"]))} 北京时间</span></p>'
            + check + buttons + '</li>')
    if records:
        history = '<ol class="record-list">' + records + '</ol>'
    else:
        history = '<div class="empty">还没有纠错记录。点上方「地址纠错」，选一个网点来提交第一条。</div>'
    summary = '' if paged else f'<p class="activity-summary">待审核 <b>{pending}</b> 条 · 共 {len(entries)} 条记录</p>'
    return summary + history + nav


def facility_records(db, hidden, is_admin, filters=None, paged=True):
    """Supplement / closure feedback. Free text is shown to administrators only."""
    rows = db.execute("""SELECT f.*, c.name AS community_name, p.name AS place_name, p.kind AS place_kind
        FROM facility_feedback f JOIN places c ON c.id=f.community_id
        LEFT JOIN places p ON p.id=f.place_id ORDER BY (f.status='pending') DESC, f.id DESC""").fetchall()
    all_count = len(rows)
    pending = sum(row['status'] == 'pending' for row in rows)
    if paged and filters:
        rows, nav = paginate(rows, filters, 'page')
    else:
        rows, nav = rows[:20], ''
    rows = [dict(row) for row in rows]
    items = []
    for row in rows:
        label, tone = FB_STATUS.get(row['status'], (row['status'], 'tone-neutral'))
        kind_label = FB_KIND.get(row['kind'], row['kind'])
        if not is_admin:
            # Visitors see only the status of their own-style submissions; no free-text or personal data is echoed.
            items.append(
                '<li class="record-item"><div class="record-top">'
                + status_badge(row['status'], label, tone)
                + f'<span class="record-id">反馈 #{row["id"]}</span></div>'
                + f'<p class="record-title">{escape(row["community_name"])} · {kind_label}'
                + (f' · {escape(row["place_name"])}' if row.get('place_name') else '') + '</p>'
                + f'<p class="record-reason"><b>提交时间</b><span>{escape(local_time(row["created_at"]))} 北京时间</span></p>'
                + ('<p class="record-reason"><b>处理结论</b><span>管理员已核实并处理，地点资料以查询页当前版本为准。</span></p>' if row['status'] == 'resolved' else '')
                + ('<p class="record-reason"><b>处理结论</b><span>经核实未采纳此次反馈，地点资料保持不变。</span></p>' if row['status'] == 'rejected' else '')
                + '</li>')
            continue
        item = (
            '<li class="record-item fb-admin-card%s">' % (' is-done' if row['status'] != 'pending' else '')
            + '<div class="fb-admin-head">' + status_badge(row['status'], label, tone)
            + f'<span class="fb-kind-badge {escape(row["kind"])}">{escape(kind_label)}</span>'
            + f'<strong>{escape(row["community_name"])}</strong>'
            + (f'<span class="fb-admin-meta">针对 · {escape(row["place_name"] or "未指定地点")}</span>' if row.get('place_name') else '')
            + f'<span class="record-id">反馈 #{row["id"]}</span></div>'
            + f'<div class="fb-admin-meta"><span>提交于 {escape(local_time(row["created_at"]))} 北京时间</span></div>'
            + f'<p class="fb-admin-desc">{escape(row["description"])}</p>')
        if row['status'] == 'pending':
            item += (
                '<div class="fb-admin-actions">'
                + '<form class="collect-form" method="post" action="/collect-region">' + hidden
                + f'<input type="hidden" name="target_id" value="{row["community_id"]}">'
                + '<button class="light">采集所属小区 1 公里</button></form>'
                + '<form class="resolve-form" method="post" action="/facility-review">' + hidden
                + f'<input type="hidden" name="feedback_id" value="{row["id"]}">'
                + '<label>处理结论（3–200 字）<input name="resolution" maxlength="200" required placeholder="写明核实结果或处理方式"></label>'
                + '<div class="decision-buttons"><button name="decision" value="resolved">标记已处理</button>'
                + '<button class="secondary" name="decision" value="rejected">驳回</button></div></form></div>')
        elif row['resolution']:
            item += f'<p class="record-resolution"><b>处理结论：</b>{escape(row["resolution"])}</p>'
        if row.get('reviewed_at'):
            item += f'<p class="record-reason"><b>处理时间</b><span>{escape(local_time(row["reviewed_at"]))} 北京时间</span></p>'
        items.append(item + '</li>')
    listing = ('<div class="fb-admin-list">' if is_admin else '<ol class="record-list">') + ''.join(items) + ('</div>' if is_admin else '</ol>') if items else (
        '<div class="empty">暂无反馈记录。访客提交的网点补充、停业线索会显示在这里。</div>' if is_admin else '<div class="empty">暂无反馈记录。提交一条线索后，可在这里查看处理状态。</div>')
    head = (f'<h2>{icon("chat")} 反馈记录</h2><p class="activity-summary">待处理 <b>{pending}</b> 条 · 共 {all_count} 条</p>' if is_admin else
            f'<h2>{icon("chat")} 反馈记录</h2><p class="activity-summary">待处理 {pending} 条 · 共 {all_count} 条 · 仅展示状态，不公开反馈原文</p>')
    return head + listing + nav


def feedback_position(community, place, meters=None):
    if meters is None:
        meters = distance_m((community['longitude'], community['latitude']),
                            (place['longitude'], place['latitude']))
    direction = reference_direction(community, place)
    if direction == '共用参考点':
        return f'与{community["name"]}共用参考点'
    qualifier = '' if meters < 1 else '约 '
    return f'距{community["name"]}{qualifier}{distance_label(meters)} · {direction}（直线距离）'


def feedback_place_description(community, place, alternate=''):
    """Human-readable place identity for cards, confirmation and inline correction."""
    meters = place.get('distance_m') if isinstance(place, dict) else None
    position = feedback_position(community, place, meters)
    address = (place['address'] or '').strip()
    if address in ('', '未知', '待核对', '未知（待核对）', '地址待核实'):
        address = '地址待核实'
    return (f'<div class="feedback-place-description">{kind_chip(place["kind"])} '
            f'<strong>{escape(place["name"])}</strong><p class="feedback-distance">'
            + escape(position).replace('（直线距离）', '<span>（直线距离）</span>') + '</p>'
            + (f'<p>也可核对：{escape(alternate)}</p>' if alternate else '')
            + f'<p><b>当前地址：</b>{escape(address)}</p></div>')


def feedback_alternate_positions(community, communities, rows):
    """Use another nearby reference when the primary card descriptions coincide."""
    groups = {}
    for place in rows:
        groups.setdefault(feedback_place_description(community, place), []).append(place)
    overlaps = [group for group in groups.values() if len(group) > 1]
    if not overlaps:
        return {}
    center = (community['longitude'], community['latitude'])
    references = sorted((c for c in communities if c['id'] != community['id']),
                        key=lambda c: distance_m(center, (c['longitude'], c['latitude'])))
    alternatives = {}
    for group in overlaps:
        for ref in references:
            points = [feedback_position(ref, place) for place in group]
            if len(set(points)) == len(group):
                alternatives.update((place['id'], point) for place, point in zip(group, points))
                break
    return alternatives


def feedback_nearby_picker(community, communities, rows, alternatives, tab, filters):
    key = tab if tab in ('address', 'closure') else 'address'
    searchable = json.dumps([(home['id'], home['name']) for home in communities], ensure_ascii=True).replace('<', '\\u003c')
    offset, navigation = pager(dict(view='feedback', feedback_tab=key, bank_page=filters.get('bank_page', '1')),
                               3000, community['id'], 'bank_page', len(rows), 10, 'feedback-nearby')
    cards = ''.join(
        f'<li>{feedback_place_description(community, place, alternatives.get(place["id"], ""))}'
        f'<button type="button" data-feedback-target="{place["id"]}">'
        '选择这家网点纠错</button></li>'
        for place in rows[offset:offset + 10])
    explore_url = escape(urlencode(dict(view='explore', community=community['id'], radius=3000, kind='all')))
    nearby = ('<ul class="feedback-nearby-list">' + cards + '</ul>' + navigation if cards else
              '<p class="empty">这个小区 3 公里内没有已收录网点。</p>')
    return ('<section id="feedback-nearby" aria-labelledby="feedback-nearby-title">'
            '<h2 id="feedback-nearby-title">第一步：先确定附近的小区</h2>'
            '<form class="feedback-community-form" method="get" action="/">'
            '<input type="hidden" name="view" value="feedback">'
            f'<input type="hidden" name="feedback_tab" value="{key}">'
            f'<input type="hidden" name="community" value="{community["id"]}">'
            '<p class="feedback-community-current" aria-live="polite">'
            f'当前小区：<strong id="feedback-community-name">{escape(community["name"])}</strong></p>'
            '<label for="feedback-community-query">搜索小区名称</label>'
            '<div class="feedback-community-actions">'
            '<div class="feedback-community-input"><input id="feedback-community-query" type="search" placeholder="例如：黄阁、中海康城"'
            ' autocomplete="off" aria-controls="feedback-community-results" readonly>'
            '<span class="feedback-community-chevron" aria-hidden="true"></span></div>'
            '<button class="feedback-community-clear" type="button" hidden>清除</button></div>'
            '<p id="feedback-community-message" aria-live="polite" hidden></p>'
            '<ul id="feedback-community-results" aria-label="匹配的小区" hidden></ul>'
            '<button type="submit">查看附近网点</button>'
            f'<script type="application/json">{searchable}</script></form>'
            '<div id="feedback-nearby-results">'
            '<h2>第二步：选择具体网点</h2>'
            f'<p>{escape(community["name"])} 3 公里内有 {len(rows)} 处已收录网点，按直线距离由近到远。</p>'
            + nearby + f'<p>没有找到？可以切换小区，或<a href="/?{explore_url}">前往探索周边地图</a>。</p></div></section>')


def feedback_selection(community, selected, alternate=''):
    description = feedback_place_description(community, selected, alternate) if selected else ''
    return ('<section class="selected-place-preview" data-feedback-selection tabindex="-1">'
            '<h3>当前选择</h3><div data-feedback-description>' + description + '</div>'
            '<button class="btn-secondary" type="button" data-feedback-reset>重新选择网点</button></section>')


def feedback_hub(db, hidden, community, communities, radius, kind, filters, token=None):
    """Public correction & feedback page: pick a place, submit, see the result."""
    community_options = ''.join(
        '<option value="%s"%s>%s</option>' % (row['id'], ' selected' if row['id'] == community['id'] else '', escape(row['name']))
        for row in communities)
    common_hidden = form_fields(token, radius, dict(view='feedback', kind=kind)) if token else hidden
    target_hidden = form_fields(token, radius, dict(view='feedback', kind=kind, community=community['id']))
    pending_fb = db.execute("SELECT COUNT(*) FROM facility_feedback WHERE status='pending'").fetchone()[0]
    total_places = db.execute("SELECT COUNT(*) FROM places WHERE kind IN ('bank', 'atm')").fetchone()[0]
    draft = filters.get('draft', {'tab': filters.get('feedback_tab', 'address')})
    tab = draft.get('tab')
    selected = None
    if draft.get('place_id'):
        selected = db.execute("SELECT * FROM places WHERE id=? AND kind IN ('bank', 'atm')",
                              (draft['place_id'],)).fetchone()
    nearby = nearby_banks(db, community['id'], 3000)
    alternatives = feedback_alternate_positions(community, communities, nearby)

    def target_form(mode, action):
        current = selected if mode == tab else None
        visible = '' if current else ' hidden'
        place_id = current['id'] if current else ''
        return (f'<form class="fb-form feedback-target-form" data-feedback-mode="{mode}"'
                f' method="post" action="{action}"{visible}>' + target_hidden
                + f'<input type="hidden" name="place_id" value="{place_id}">'
                + feedback_selection(community, current, alternatives.get(place_id, '')))

    def correction_form():
        return (target_form('address', '/correction')
            + '<div class="field-group"><label class="field-label" for="correction-address">建议的正确地址<span class="req">*</span><span class="hint">如门牌号、楼栋或入口位置</span></label>'
            + '<input id="correction-address" name="address" maxlength="100" required autocomplete="off" placeholder="例如：深圳市龙岗区……路 12 号 1 栋"></div>'
            + '<div class="field-group"><label class="field-label" for="correction-reason">纠错依据<span class="req">*</span><span class="hint">告诉我们你依据什么</span></label>'
            + '<textarea id="correction-reason" name="reason" maxlength="200" required placeholder="例如：银行官网公示、现场门牌或网点指引，请勿填写个人联系方式"></textarea></div>'
            + '<div class="form-meta"><small>' + icon('shield') + '请勿填写个人联系方式</small><output data-count="correction-reason" for="correction-reason">0 / 200</output></div>'
            + '<div class="fb-submit-row"><small>提交后进入待审核。审核通过前，查询页仍显示原地址。</small>'
            + '<button type="submit">提交地址纠错 ' + icon('arrow') + '</button></div></form>')
    draft_payload = json.dumps(draft, ensure_ascii=True).replace('<', '\\u003c')
    fix_script = '<script type="application/json" id="feedback-draft">' + draft_payload + '</script>'
    missing_form = (
        '<form class="fb-form" method="post" action="/facility-feedback">' + common_hidden
        + '<input type="hidden" name="feedback_kind" value="missing">'
        + '<div class="field-group"><label class="field-label" for="missing-community">所在小区<span class="req">*</span></label>'
        + '<select id="missing-community" name="community" required>' + community_options + '</select></div>'
        + '<div class="selected-place-preview"><div class="preview-top"><span class="preview-label">反馈类型</span>' + kind_chip('bank') + '</div><strong>这里还缺少一家银行或一台 ATM</strong><p class="preview-address" style="grid-template-columns:1fr">提交后由管理员核实。新地点不会自动上线。</p></div>'
        + '<div class="field-group"><label class="field-label" for="missing-description">网点线索<span class="req">*</span><span class="hint">3–200 字</span></label>'
        + '<textarea id="missing-description" name="description" maxlength="200" required placeholder="请写网点名称和位置，例如：××银行自助点，位于小区东门旁便利店，靠近××路与××路交叉口"></textarea></div>'
        + '<div class="form-meta"><small>' + icon('shield') + '请勿填写个人联系方式</small><output data-count="missing-description" for="missing-description">0 / 200</output></div>'
        + '<div class="fb-submit-row"><small>管理员核实后更新地图；重复线索不会重复受理。</small><button type="submit">提交网点线索 ' + icon('arrow') + '</button></div></form>')

    closure_form = (
        target_form('closure', '/facility-feedback')
        + '<input type="hidden" name="feedback_kind" value="closure">'
        + '<div class="field-group"><label class="field-label" for="closure-description">停业依据<span class="req">*</span><span class="hint">3–200 字</span></label>'
        + '<textarea id="closure-description" name="description" maxlength="200" required placeholder="例如：现场看到门面已更换、设备已撤走，以及观察或核实的日期"></textarea></div>'
        + '<div class="form-meta"><small>' + icon('shield') + '请勿填写个人联系方式</small><output data-count="closure-description" for="closure-description">0 / 200</output></div>'
        + '<div class="fb-submit-row"><small>反馈只提示管理员核实；核实前地点与数量保持不变。</small><button type="submit">提交停业反馈 ' + icon('arrow') + '</button></div></form>')

    page_html = (
        '<div class="page-feedback">'
        + '<section class="feedback-header"><div>'
        + '<h1>纠错与反馈</h1>'
        + '<p>发现地址有误、网点停业或地图上少了一个网点，都可以在这里反馈。</p></div>'
        + '<a href="#feedback-status">查看处理记录 <span>↓</span></a></section>'
        + '<div class="feedback-counts">%d 处已收录网点 <span>·</span> %d 条反馈待处理</div>' % (total_places, pending_fb)
        + '<section class="feedback-layout"><div class="surface feedback-card">'
        + '<div class="fb-switcher">'
        + '<input class="fb-tab-input" type="radio" name="fb-tab" id="fb-address" value="address" checked>'
        + '<input class="fb-tab-input" type="radio" name="fb-tab" id="fb-closure" value="closure">'
        + '<input class="fb-tab-input" type="radio" name="fb-tab" id="fb-missing" value="missing">'
        + '<div class="fb-tabs" role="tablist" aria-label="反馈类型">'
        + '<label for="fb-address" class="fb-tab-label"><span class="icon">' + icon('edit') + '</span><span><strong>地址纠错</strong><small>门牌、地址写错了</small></span></label>'
        + '<label for="fb-closure" class="fb-tab-label"><span class="icon">' + icon('pin') + '</span><span><strong>疑似停业</strong><small>网点或 ATM 已不在</small></span></label>'
        + '<label for="fb-missing" class="fb-tab-label"><span class="icon">' + icon('chat') + '</span><span><strong>补充网点</strong><small>这里少收录了一家</small></span></label>'
        + '</div>'
        + '<div class="fb-panels">'
        + feedback_nearby_picker(community, communities, nearby, alternatives, tab, filters)
        + '<section class="fb-panel" id="panel-address" role="tabpanel"><div class="fb-panel-head"><h2>纠正地址</h2></div>' + correction_form() + '</section>'
        + '<section class="fb-panel" id="panel-closure" role="tabpanel"><div class="fb-panel-head"><h2>报告疑似停业</h2></div>' + closure_form + '</section>'
        + '<section class="fb-panel" id="panel-missing" role="tabpanel"><div class="fb-panel-head"><h2>补充银行或 ATM</h2><p>告诉我们哪个小区附近有遗漏的网点，管理员会核实后再决定是否入库。</p></div>' + missing_form + '</section>'
        + '</div></div></div>'
        + '<div class="fb-side"><section class="steps-card"><h2>提交之后</h2><ol class="step-list">'
        + '<li><strong>管理员核实</strong><p>按你提交的地点和依据核对情况。</p></li>'
        + '<li><strong>更新处理状态</strong><p>回到下方记录区查看结果。地址纠错通过后，地图才显示新地址。</p></li>'
        + '</ol><a href="/?view=explore">去地图找网点 →</a></section></div></section>'
        + '<div class="feedback-record-heading" id="feedback-status"><h2>处理记录</h2><p>查看纠错建议和网点反馈的进度。</p></div>'
        + '<div class="feedback-records">'
        + '<section class="surface activity feedback-owned"><h2>' + icon('edit') + '地址纠错</h2><p>每一条地址纠错及其审核结果。</p>' + correction_list(db, hidden, False, None, paged=False) + '</section>'
        + '<section class="surface activity" id="status"><h2>' + icon('chat') + '反馈记录</h2><p>网点补充与疑似停业线索的处理状态。</p>' + facility_records(db, hidden, False, None, paged=False).split('<h2>', 1)[1].split('</h2>', 1)[1] + '</section>'
        + '</div></div>' + fix_script)
    return page_html


def explore_page(db, token, radius, is_admin, filters, map_config, communities, community, inventory):
    kind = filters['kind']
    rows = [row for row in nearby_banks(db, community['id'], radius) if kind == 'all' or row['kind'] == kind]
    group_input = ''
    if has_longgang_handoff(db):
        rows, group_input = evidence_filter(db, rows, filters, 'bank_group', '所属银行', '全部银行机构')
    order = filters.get('sort', 'distance')
    if order == 'name':
        rows.sort(key=lambda r: (r['name'], r['id']))
    elif order == 'farthest':
        rows.sort(key=lambda r: (-r['distance_m'], r['id']))
    offset, bank_nav = pager(filters, radius, community['id'], 'bank_page', len(rows), 10, 'saved-places')
    page_rows = rows[offset:offset + 10]
    counts = {k: sum(row['kind'] == k for row in rows) for k in ('bank', 'atm')}
    district = has_longgang_handoff(db)
    center = (community['longitude'], community['latitude'])
    nearby_distances = [(distance_m(center, (row['longitude'], row['latitude'])), row)
                        for row in communities if row['id'] != community['id']]
    nearby_distances = sorted(((meters, row) for meters, row in nearby_distances if meters <= radius),
                              key=lambda entry: (entry[0], entry[1]['id']))
    nearby_homes = [row for _, row in nearby_distances[:24 if district else len(nearby_distances)]]
    home_limit_note = ('<p>小区图层显示最近的 %d 个小区，当前范围内共收录 %d 个其他小区。</p>' %
                       (len(nearby_homes), len(nearby_distances))
                       if len(nearby_homes) < len(nearby_distances) else '')
    checks = latest_verifications(db)
    references = {row['place_id']: row for row in db.execute('SELECT place_id, source_id, source_url FROM place_imports')} if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='place_imports'").fetchone() else {}
    school_row = db.execute('SELECT school_longitude, school_latitude FROM place_imports LIMIT 1').fetchone() if references else None
    school = [school_row['school_longitude'], school_row['school_latitude']] if school_row else None

    hidden = form_fields(token, radius, {'view': 'explore', 'community': str(community['id']), 'kind': kind, 'sort': order})
    radius_options = ''.join('<option value="%s"%s>%s</option>' % (r, ' selected' if r == radius else '', ('%d 公里' % (r // 1000)) if r >= 1000 else ('%d 米' % r)) for r in RADII)
    community_options = ''.join('<option value="%s"%s>%s</option>' % (row['id'], ' selected' if row['id'] == community['id'] else '', escape(row['name'])) for row in communities)
    sort_options = ''.join('<option value="%s"%s>%s</option>' % (value, ' selected' if value == order else '', label) for value, label in (
        ('distance', '由近到远'), ('farthest', '由远到近'), ('name', '名称排序')))
    kind_options = ''.join(
        f'<option value="{key}"{" selected" if key == kind else ""}>{label}</option>'
        for key, label in (('all', '银行和 ATM'), ('bank', '仅银行'), ('atm', '仅 ATM'))
    )

    # result cards
    cards = ''
    reverse_matches = {}
    for number, row in enumerate(page_rows, 1):
        place_id = row['id']
        matches = None
        if row['kind'] == 'bank':
            bank_center = (row['longitude'], row['latitude'])
            if bank_center not in reverse_matches:
                reverse_matches[bank_center] = communities_within(bank_center, communities, 3000)
            matches = reverse_matches[bank_center]
        check = checks.get(place_id)
        addr_short = escape(location_hint(community, row))
        corrections_pending = db.execute("SELECT COUNT(*) FROM corrections WHERE place_id=? AND status='pending'", (place_id,)).fetchone()[0]
        notice_bits = ''
        if corrections_pending:
            notice_bits = '<p class="detail-cta-note">%s 该地点已有 %d 条待审核纠错，审核通过前仍显示当前地址。</p>' % (icon('info'), corrections_pending)
        cards += (
            '<li class="place-result" id="place-%(id)s" tabindex="-1">'
            '<button class="locate-place" type="button" aria-label="定位 %(name)s"><span class="num %(kind)s">%(num)s</span>'
            '<span class="place-title"><span class="place-line">%(chip)s<strong>%(name)s</strong></span>'
            '<span class="place-address">%(addr)s</span></span>'
            '<span class="place-distance">%(distance)s</span></button>'
            '<button class="more" type="button" data-open="detail-%(id)s" aria-label="查看%(name)s详情">详情%(chevron)s</button>'
            '<dialog id="detail-%(id)s" class="detail-drawer" aria-labelledby="detail-title-%(id)s">'
            '<form method="dialog"><button class="dialog-close plain" aria-label="关闭详情">关闭 ×</button></form>'
            '<div class="sheet-scroll">'
            '<div class="detail-hero"><div class="place-meta"><span class="badge %(kind)s-badge">%(kind_label)s</span><span class="badge">版本 %(version)s</span><span class="badge">距所选小区 %(distance)s</span></div>'
            '<h2 id="detail-title-%(id)s">%(name)s</h2><p class="detail-addr">%(addr)s</p>'
            '<p class="verification-state">%(verification)s</p></div>'
            '<div class="fix-box" style="margin-top:14px"><div class="service-box"><details class="service-info" open><summary>网点服务资料</summary><ul>%(service)s</ul></details></div></div>'
            '<details><summary>查看来源与核验状态</summary>%(verification_evidence)s%(sources)s</details>'
            '%(community_links)s'
            '%(pending)s'
            '<details class="fix-box"><summary><span class="fix-ico">%(edit_icon)s</span><span class="fix-text"><strong>地址错了？提交纠错</strong><small>可直接在这里建议新地址，管理员审核</small></span></summary>'
            '<form method="post" action="/correction">%(hidden)s<input type="hidden" name="place_id" value="%(id)s">'
            '<div class="selected-place-preview"><h3>当前选择</h3>%(correction_target)s</div>'
            '<label>建议地址<span class="req">*</span><input name="address" maxlength="100" required placeholder="写下正确的门牌或位置"></label>'
            '<label>纠错依据<span class="req">*</span><textarea name="reason" maxlength="200" required rows="2" placeholder="例如：官网公示、现场门牌或网点指引"></textarea></label>'
            '<button type="submit">提交地址纠错</button></form></details>'
            '<details class="fix-box"><summary><span class="fix-ico">%(pin_icon)s</span><span class="fix-text"><strong>这家网点可能停业了？</strong><small>告诉我们现场情况，管理员会核实</small></span></summary>'
            '<form method="post" action="/facility-feedback">%(hidden)s<input type="hidden" name="place_id" value="%(id)s"><input type="hidden" name="feedback_kind" value="closure">'
            '<label>停业依据<span class="req">*</span><textarea name="description" maxlength="200" required rows="2" placeholder="例如：现场看到已撤走或门面已更换，请写明时间"></textarea></label>'
            '<button type="submit">提交停业反馈</button></form></details>'
            '<p class="detail-cta-note">%(info_icon)s 距离按参考坐标直线估算。电话、营业时间可能过时，以银行官方公示或现场为准。</p>'
            '</div></dialog></li>' % dict(
                id=place_id, name=escape(row['name']), kind=row['kind'], kind_label=('ATM' if row['kind'] == 'atm' else '银行网点'),
                num=number, chip=kind_chip(row['kind']), addr=addr_short, distance=distance_label(row['distance_m']),
                version=row['version'], verification=escape(verification_state(row, check)),
                service=place_detail_html(row, BANK_FIELDS), verification_evidence=verification_evidence(check),
                sources=place_sources(references.get(place_id)), community_links=community_links(db, row, matches),
                pending=notice_bits, hidden=hidden, correction_target=feedback_place_description(community, row), edit_icon=icon('edit'), pin_icon=icon('pin'), info_icon=icon('info'),
                chevron=icon('chevron')))
    empty_html = ''
    if not cards:
        empty_title = '这个范围内没有已收录的%s' % ('ATM' if kind == 'atm' else ('银行网点' if kind == 'bank' else '银行或 ATM'))
        if group_input and filters.get('bank_group'):
            empty_title = '当前范围内没有匹配该银行筛选条件的网点'
        widen = '/?' + urlencode(dict(community=community['id'], radius=3000, kind='all' if kind != 'all' else 'all'))
        other_kind = 'bank' if kind == 'atm' else ('atm' if kind == 'bank' else '')
        tips = '<p>可以试试扩大查询距离，或切换为「全部」网点类型。</p><a href="/?%s">查看 %s 内全部网点</a>' % (urlencode(dict(community=community['id'], radius=3000, kind='all')), '3 公里')
        if radius < 3000 and kind != 'all':
            tips += '<a href="/?%s">只保留 3 公里</a>' % urlencode(dict(community=community['id'], radius=3000, kind=kind))
        empty_html = '<div class="empty"><strong>%s</strong>%s</div>' % (escape(empty_title), tips)

    caption_counts = '当前结果 · %d 处' % len(rows)
    if kind == 'all':
        caption_split = '银行 %d · ATM %d' % (counts['bank'], counts['atm'])
    elif kind == 'atm':
        caption_split = '仅看 ATM'
    else:
        caption_split = '仅看银行网点'
    community_dialog = (
        '<dialog id="community-info" class="home-dialog" aria-labelledby="community-info-title">'
        '<form method="dialog"><button class="dialog-close plain" aria-label="关闭小区资料">关闭 ×</button></form>'
        '<div class="home-dialog-head"><span class="home-monogram">%s</span><div><span class="eyebrow">所选小区</span>'
        '<h2 id="community-info-title">%s</h2></div></div>'
        '<div class="address-box"><small>当前显示地址</small><p>%s</p></div>'
        '<div class="place-meta"><span class="badge">版本 %s</span><span class="badge">参考坐标</span></div>'
        '<p class="verification-state">%s</p>'
        '<h3>已收录的小区资料</h3><ul class="profile-list">%s</ul>'
        '%s%s'
        '<div class="dialog-actions"><a class="btn-primary" href="/?%s">查看小区完整资料 %s</a></div>'
        '</dialog>') % (
            icon('building'), escape(community['name']), escape(community['address']), community['version'],
            escape(verification_state(community, checks.get(community['id']))),
            place_detail_html(community, COMMUNITY_FIELDS, known_only=True),
            verification_evidence(checks.get(community['id'])), place_sources(references.get(community['id'])),
            urlencode(dict(view='homes', q=community['name'])), icon('arrow'))

    about = (
        '<dialog id="about" aria-labelledby="about-title"><form method="dialog"><button class="dialog-close plain" aria-label="关闭说明">关闭 ×</button></form>'
        '<h2 id="about-title">怎么看这张周边地图？</h2>'
        '<ol class="profile-list" style="list-style:decimal;padding-left:30px"><li>先用上方筛选条选定小区、距离和网点类型，结果会实时更新。</li>'
        '<li>密集标记会自动错开，方位和框选按原参考点计算。点列表或地图编号可定位；点右侧「详情」可查看营业资料和反馈入口。</li>'
        '<li>想按距离或名称排序，用筛选条的排序下拉框。</li></ol>'
        '<p class="dialog-note">附近网点按距小区<strong>代表点</strong>的直线距离筛选，不是步行导航距离。银行与 ATM 均来自已收录数据，共 %d 个小区、%d 家银行、%d 台 ATM。</p>'
        '<footer class="dialog-note">%s %d 个小区、%d 家银行、%d 台 ATM；尚未覆盖周边全部地点。地图银行标记与当前页同步。港中大（深圳）银行及 ATM 以园区代表点定位，入口与开放情况待确认。坐标 © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap contributors（ODbL）</a></footer>%s</dialog>') % (
            inventory.get('community', 0), inventory.get('bank', 0), inventory.get('atm', 0),
            '龙岗区收录库现有' if district else '试点库现有', inventory.get('community', 0), inventory.get('bank', 0), inventory.get('atm', 0), home_limit_note)

    return '''<div class="atlas">
    <div class="finder">
      <div class="find-top"><h1>附近的银行与 ATM</h1>
        <button class="text-btn" type="button" data-open="about">%(info)s 查询说明</button>
      </div>
      <form class="filters" action="/" method="get" aria-label="筛选周边网点">
        <label>%(pin)s<select name="community" aria-label="所在小区">%(community_options)s</select></label>
        <button type="submit" aria-label="查已入库地点" title="查询已入库地点">%(search)s</button>
        <div class="tune">
          <select name="radius" aria-label="查询距离">%(radius_options)s</select>
          <select name="kind" aria-label="网点类型">%(kind_options)s</select>
          %(group_input)s<select name="sort" aria-label="排序">%(sort_options)s</select>
        </div>
      </form>
      <div class="modes"><div class="mode-tabs"><button id="saved-mode" type="button" aria-pressed="true">附近网点</button><button id="live-mode" type="button" aria-pressed="false" disabled title="需在线地图"><span class="live-dot"></span>高德实时</button></div>
        <button id="mobile-switch" type="button">查看地图 %(chevron)s</button></div>
      <section class="saved-places" id="saved-places" aria-live="polite">
        <div class="caption"><span><strong class="caption-count">%(count)s</strong></span><span class="caption-split">%(split)s · 按直线距离</span></div>
        %(results)s%(empty)s%(nav)s
      </section>
      <section id="amap-live-results" hidden><div id="live-slot"></div><div class="caption"><span id="amap-live-count"></span><span>仅临时展示 · 不入库</span></div>
        <div id="amap-live-pager" hidden><button type="button" id="amap-prev-page">上一页</button><span id="amap-page-label"></span><button type="button" id="amap-next-page">下一页</button></div>
      </section>
      <div class="finder-foot"><button class="community-link" type="button" data-open="community-info">%(building)s<span><small>当前所选小区</small><strong>%(community_name)s · 查看小区资料</strong></span></button><span class="finder-inventory">%(district_label)s收录 %(homes)d 小区<br>%(banks)d 家银行 · %(atms)d 台 ATM</span></div>
    </div>
    <section class="canvas" aria-label="周边地图"><div class="map-shell">%(map)s</div>
      <div class="legend"><span>所选小区</span><span class="nearby-key">附近小区</span><span>银行</span><span>ATM</span></div>
      <button id="back-list" type="button" aria-label="返回网点列表">%(back)s 返回列表</button></section>
    %(dialog)s%(about)s</div>''' % dict(
        district_label='龙岗' if district else '已', homes=inventory.get('community', 0), banks=inventory.get('bank', 0), atms=inventory.get('atm', 0), pin=icon('pin'), community_options=community_options, radius_options=radius_options,
        kind_options=kind_options, group_input=group_input, sort_options=sort_options, search=icon('search'), info=icon('info'),
        chevron=icon('chevron'), count=caption_counts, split=caption_split,
        results=('<ul class="results-list">' + cards + '</ul>') if cards else '', empty=empty_html, nav=bank_nav,
        building=icon('grid'), community_name=escape(community['name']),
        map=map_widget(community, page_rows, radius, map_config, location_diagram(community, page_rows, radius), school, nearby_homes, home_limit_note=home_limit_note),
        back=icon('back'), dialog=community_dialog, about=about)


def signin_page(hidden, notice):
    art = ('<section class="auth-art"><span class="eyebrow">邻境管理中心</span>'
           '<h1>邻境管理工作台</h1>'
           '<p class="lead">审核新采集地点，处理地址纠错与停业反馈，也可以回看每一次变更。</p>'
           '<ul class="auth-points"><li>候选入库前人工确认</li><li>审核前保留当前地点资料</li>'
           '<li>地点版本和核验证据可以回看</li></ul></section>')
    card = ('<section class="auth-card"><span class="auth-mark">' + icon('shield') + '</span><h2>管理员登录</h2>'
            '<p>输入管理员口令进入工作台，处理候选、纠错与反馈。</p>'
            '<form method="post" action="/login">' + hidden +
            '<label for="admin-code">管理员口令<input id="admin-code" type="password" name="code" required maxlength="64" autocomplete="current-password" placeholder="请输入管理员口令"></label>'
            '<button type="submit">登录管理工作台 ' + icon('arrow') + '</button></form>'
            '<p class="auth-help">' + icon('info') + '<span>本机预览请向预览提供者获取口令；口令只用于本次预览，不会显示在页面源码或截图中。</span></p></section>')
    return '<div class="auth-page">' + art + card + '</div>'


def _metric(key, label, value, hint, symbol, tone=''):
    return ('<a class="metric%s" href="/?view=%s"><span class="metric-top"><span class="metric-ico">%s</span>'
            '<span class="metric-label">%s</span><span class="metric-go">%s</span></span><strong>%s</strong><small>%s</small></a>'
            % ((' metric-' + tone) if tone else '', key, icon(symbol), escape(label), icon('arrow'), value, escape(hint)))


def offline_form(hidden):
    return f"""<details class="jobs-offline">
    <summary>官方资料离线包导入</summary>
    <p>仅在以上三路官方资料在线下载失败时使用。只接受已登记摘要的 JSON 采集包，校验后仅生成待审核候选。</p>
    <form action="/notice-package" method="post" style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">{hidden}
    <input aria-label="采集包" type="file" accept=".json" required style="flex:1 1 260px;min-width:0;max-width:100%">
    <input type="hidden" name="package"><button disabled>校验并生成候选</button>
    <span role="status"></span></form>
    <script>
    (()=>{{
      const form=document.currentScript.previousElementSibling, picker=form.querySelector('[type=file]');
      const button=form.querySelector('button'), data=form.elements.namedItem('package'), note=form.querySelector('[role=status]');
      picker.onchange=async()=>{{
        button.disabled=true; data.value=''; note.textContent='';
        const file=picker.files[0];
        if(!file)return;
        if(file.size>{MAX_IMPORT_BYTES}){{note.textContent='文件不能超过 64 KB';return;}}
        try{{
          const text=await file.text();
          if(picker.files[0]!==file)return;
          data.value=text; button.disabled=false;
        }}catch{{note.textContent='读取失败，请重新选择';}}
      }};
    }})();
    </script></details>"""


def notice_cards(db, hidden):
    cards = []
    for provider, (url, _, title, scope) in WEB_NOTICES.items():
        publisher = COMMUNITY_NOTICE_SOURCES[provider][1]
        job = db.execute("SELECT * FROM collection_jobs WHERE provider=? ORDER BY id DESC LIMIT 1", (provider,)).fetchone()
        totals = dict(db.execute("SELECT c.status,COUNT(*) FROM collection_candidates c "
                                 "JOIN collection_jobs j ON j.id=c.job_id WHERE j.provider=? "
                                 "GROUP BY c.status", (provider,)))
        pending = totals.get('pending', 0)
        accepted = totals.get('accepted', 0)
        rejected = totals.get('rejected', 0)
        running = job and job['status'] in ('pending','running')
        state = '采集中' if running else ('未采集' if not job else '采集完成' if job['status']=='success' else '采集失败')
        tone = 'active' if running else 'idle' if not job else job['status']
        stamp = local_time(job['created_at']) if job else '暂无记录'
        count = str(job['candidate_count']) if job and job['status']=='success' else '—'
        detail = ''
        if job and job['trigger'] == 'offline':
            first = db.execute("SELECT dataset_json FROM collection_candidates WHERE job_id=? "
                               "ORDER BY id LIMIT 1", (job['id'],)).fetchone()
            collected = json.loads(first[0])['places'][0].get('collected_at') if first else None
            stamp = '采集时间　' + local_time(collected) + '<br>导入时间　' + stamp
            state = '导入完成' if job['status']=='success' else '导入失败'
            detail = '<details><summary>离线包 · SHA-256</summary><code>%s</code></details>' % escape(job['source_path'])
        else:
            stamp = ('采集开始　' + stamp + '<br>采集结束　' + local_time(job['finished_at'])
                     if job else '暂无采集记录')
        if job and job['error']:
            detail = '<p role="alert">' + escape(job['error']) + '</p>'
        if job and job['response_sha256']:
            detail += '<details><summary>响应摘要 · SHA-256</summary><code>%s</code></details>' % escape(job['response_sha256'])
        action = '<input type="hidden" name="provider" value="%s"><button type="submit"%s>%s</button>' % (
            provider, ' disabled' if running else '', '采集中…' if running else '发起采集')
        batch = db.execute("SELECT MAX(c.job_id) FROM collection_candidates c JOIN collection_jobs j ON j.id=c.job_id "
                           "WHERE j.provider=? AND c.status='pending'", (provider,)).fetchone()[0]
        review = '<a href="/?view=candidates&amp;job_id=%d">审核候选 →</a>' % batch if batch else ''
        cards.append(f'''<article class="notice-card" data-source="{provider}" data-state="{tone}">
          <div class="row"><h3>{title}</h3><span class="notice-state">{state}</span></div>
          <a href="{escape(url)}" target="_blank" rel="noreferrer">{publisher} ↗</a>
          <p>{scope}</p><div class="notice-counts"><div><b>{sum(totals.values())}</b>累计候选</div>
          <div><b>{accepted}</b>已批准</div><div><b>{pending}</b>待审核</div><div><b>{rejected}</b>已驳回</div></div>
          <small>{'最近任务 #' + str(job['id']) + ' · 本批新增 ' + count if job else '尚未启动任务'}</small>
          <small>{stamp}</small>{detail}
          <form action="/collect-notice" method="post" style="margin-top:auto">{hidden}{action}{review}</form></article>''')
    return ('<section class="official-sources"><div class="row"><h2>官方资料采集</h2>'
            '<a href="/?view=jobs">刷新状态</a></div>'
            '<p>仅匹配校园 3 公里内已收录的小区。以下时间均为北京时间。</p>'
            '<div class="notice-grid">' + ''.join(cards) + '</div>' + offline_form(hidden) +
            '<details class="jobs-usage"><summary>使用依据与范围</summary><p>每个来源至少间隔 5 分钟。仅提取公开事实和出处，不转载全文。'
            '招生地段按年度公示，绿色物业按授予时间记录。审核时请核对发布机构的使用条件。'
            '<a href="' + PERMISSION + '" target="_blank" rel="noreferrer">著作权法第五条参考 ↗</a></p></details></section>')


def jobs_page(db, hidden, filters, radius):
    auto = '已开启' if os.environ.get('LJ_OSM_AUTO') == '1' else '未开启'
    scope = '当前查询库为龙岗全量交接数据。' if has_longgang_handoff(db) else ''
    intro = ('<div class="jobs-intro"><p>' + scope + '在线采集限校园周边 3 公里，所有采集结果先进入待审核。</p>'
             '<p><strong>官方主流程</strong>　所属社区、招生地段、绿色物业　<span>下载失败用官方离线包，其他来源 JSON 用底部高级导入。</span></p></div>')
    campus = ('<section class="jobs-tool jobs-campus"><div class="row"><h2>校园周边 OSM 采集</h2><form action="/collect-osm" method="post">%s<button type="submit">采集学校周边 3 公里</button></form></div>'
             '<p>从 OpenStreetMap 采集校园周边地点。自动采集按部署配置运行。</p>'
             '<div class="job-meta"><span class="%s">自动采集：%s</span><span>全局间隔至少 5 分钟</span><span>新地点需人工审核</span></div>'
             '<details><summary>数据来源与运行规则</summary><p>来源为 <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap / ODbL</a>。采集由部署配置选择 Overpass 服务。定时任务超时后，下一个采集时段优先补采一次；平台休眠期间可能暂停。高德实时结果只临时展示，不入库。</p></details></section>'
             ) % (hidden, 'on' if auto == '已开启' else '', auto)
    return intro + notice_cards(db, hidden) + campus + import_panel(hidden)


def places_panel(db, hidden, filters, radius):
    place_options = ''.join('<option value="%s">%s · 版本 %s</option>' % (p['id'], escape(p['name']), p['version']) for p in db.execute('SELECT id, name, version FROM places ORDER BY id'))
    verification_panel = ('<section class="surface" id="verify-panel"><h2>资料核验记录</h2>'
        '<p class="page-lead">只记录你亲自核对过的证据。资料核对不代表设备当前可用或访客可进入；地点版本变化后重新标为未核验。</p>'
        '<form method="post" action="/verify">' + hidden +
        '<label>地点<select name="place_id">' + place_options + '</select></label>'
        '<label>核对结果<select name="result"><option value="needs_field_check">仍需现场核实</option><option value="source_checked">公开资料已核对</option></select></label>'
        '<label>证据链接<input name="evidence_url" type="url" maxlength="500" placeholder="https://…" required></label>'
        '<label style="flex-basis:100%">核验说明<textarea name="note" maxlength="300" required placeholder="说明核对了什么，仍有哪些未知项"></textarea></label>'
        '<button type="submit">保存核验记录</button></form></section>')
    matches_list = [r for r in db.execute('SELECT * FROM places ORDER BY kind,name,id') if matches(r, filters)]
    batch, nav = paginate(matches_list, filters)
    checks = latest_verifications(db)
    data = ''
    for place in batch:
        check = checks.get(place['id'])
        details = place_detail_html(place, COMMUNITY_FIELDS if place['kind'] == 'community' else BANK_FIELDS)
        rows = '<tr><td data-label="地点与资料"><details><summary>%s</summary><small>%s</small><ul>%s</ul>%s</details></td>' % (escape(place['name']), escape(place['address']), details, verification_evidence(check))
        rows += '<td data-label="类型">%s</td><td data-label="版本">v%s</td><td data-label="核验状态">%s</td><td data-label="操作"><button class="light" type="button" data-verify="%s">核验资料</button></td></tr>' % (
            kind_chip(place['kind']), place['version'], status_badge('info' if check and check['result'] == 'source_checked' else 'pending', verification_state(place, check), 'tone-success' if check and check['result'] == 'source_checked' else 'tone-pending'), place['id'])
        data += rows
    if not data:
        data = '<tr><td colspan="5"><div class="empty">没有符合条件的地点。试试清空关键词或切换类型。</div></td></tr>'
    inv = {r['kind']: r['n'] for r in db.execute('SELECT kind, COUNT(*) n FROM places GROUP BY kind')}
    return ('<p class="page-lead">管理已收录的 %d 个小区、%d 家银行与 %d 台 ATM。这里可以筛选地点、查看完整资料和核验证据；<b>核验资料</b>会打开记录表单，并注明资料核对不等于现场确认。</p>' % (inv.get('community', 0), inv.get('bank', 0), inv.get('atm', 0))
            + '<section class="surface"><div class="row" style="margin-bottom:10px"><h2>收录地点 · %d</h2><span></span></div>' % len(matches_list) + search_bar(filters)
            + '<table><thead><tr><th>地点与资料</th><th>类型</th><th>版本</th><th>核验状态</th><th>操作</th></tr></thead><tbody>' + data + '</tbody></table>' + nav + '</section>'
            + '<dialog id="verify" style="width:min(620px,94vw)"><form method="dialog"><button class="dialog-close plain" aria-label="关闭核验表单">关闭 ×</button></form>' + verification_panel + '</dialog>')


def reviews_page(db, hidden, filters, radius):
    counts = db.execute("SELECT status, COUNT(*) n FROM corrections GROUP BY status").fetchall()
    c = {row['status']: row['n'] for row in counts}
    stats = ('<div class="reviews-summary"><a href="/?view=reviews"><span>待审核</span><strong>%d</strong></a><a href="/?view=history"><span>累计已通过</span><strong>%d</strong></a><a href="/?view=history"><span>累计已驳回</span><strong>%d</strong></a></div>'
             % (c.get('pending', 0), c.get('approved', 0), c.get('rejected', 0)))
    return ('<p class="page-lead">读者提交的地址纠错按提交时间列出，待审核优先。通过后原地址会更新为新版本并写入变更记录；驳回或处理前，前台仍显示原地址。</p>'
            + '<section class="surface history">' + stats + '<p class="activity-summary">待审核 <b>%d</b> 条 · 共 %d 条记录</p><h2>地址纠错记录</h2>' % (c.get('pending', 0), sum(c.values())) + correction_list(db, hidden, True, filters, paged=True) + '</section>'
            + '<section class="surface"><h2 style="margin-bottom:8px">审核留痕在哪里？</h2><p>已处理的纠错会保留提交、审核时间和决定；通过后产生的地址版本变化可在 <a href="/?view=history"><b>历史记录</b></a> 中按版本回看。</p></section>')


def inbox_page(db, hidden, filters, radius):
    return ('<p class="page-lead">读者提交的网点补充与疑似停业线索。待处理反馈不会自动改变地点数据：可以据此发起反馈小区 1 公里采集，或填写核实结论后标记已处理 / 驳回。</p>'
            '<section class="surface" id="facility-feedback">' + facility_records(db, hidden, True, filters, paged=True) + '</section>')


FIELD_LABELS = {'address': '地址', 'name': '名称', 'phone': '电话', 'opening_hours': '营业时间', 'service_type': '服务类型',
                'amenity': '周边配套', 'built_year': '建成年代', 'avg_price': '参考价', 'property_fee': '物业费',
                'administrative_community': '所属社区', 'primary_school_notice': '招生地段', 'green_property_rating': '绿色物业评价', 'kind': '类型'}


def history_page(db, hidden, filters, radius, collectors_read=None):
    changes = db.execute('''SELECT c.id, c.place_id, c.old_version, c.new_version, c.changed_fields, c.collected_at, c.source_id, c.source_url,
                                    p.name, p.kind
                             FROM place_changes c LEFT JOIN places p ON p.id=c.place_id ORDER BY c.id DESC''').fetchall()
    verifs = db.execute('''SELECT v.id, v.place_id, v.place_version, v.result, v.evidence_url, v.note, v.checked_at, p.name
                           FROM place_verifications v LEFT JOIN places p ON p.id=v.place_id ORDER BY v.id DESC''').fetchall()
    corrections = db.execute('SELECT status, COUNT(*) n FROM corrections GROUP BY status').fetchall()
    corr = {row['status']: row['n'] for row in corrections}
    jobs = db.execute('SELECT status, COUNT(*) n FROM collection_jobs GROUP BY status').fetchall()
    job_counts = {row['status']: row['n'] for row in jobs}
    tab = filters.get('history_kind', 'changes') if filters else 'changes'
    page_key = {'changes': 'history_page', 'verifications': 'verify_page', 'corrections': 'correction_page'}.get(tab, 'history_page')
    filters = dict(filters or {}, history_kind=tab)
    tabs = (('changes', '版本变更', len(changes), 'clipboard'), ('verifications', '资料核验', len(verifs), 'shield'), ('corrections', '纠错审核', sum(corr.values()), 'edit'), ('jobs', '采集与导入', sum(job_counts.values()), 'layers'))
    tab_html = ''.join(
        '<a href="/?view=history&amp;history_kind=%s"%s>%s<span>%s</span></a>' % (key, ' aria-current="true"' if key == tab else '', icon(sym), label)
        for key, label, count, sym in tabs)
    # tab bar uses buttons styled as pills
    content = ''
    if tab == 'changes':
        batch, nav = paginate(changes, filters, page_key)
        for row in batch:
            fields = [f.strip() for f in (row['changed_fields'] or '').split(',') if f.strip()]
            field_chips = ''.join('<span>%s</span>' % escape(FIELD_LABELS.get(f, f)) for f in fields) or '<span>资料</span>'
            name = row['name'] or ('地点 #%s' % row['place_id'])
            content += ('<div class="change-row"><div class="change-title"><strong>%s</strong><small>%s · 变更记录 #%d</small></div>'
                        '<span class="change-version">v%s <i>→</i> v%s</span>'
                        '<div class="change-fields">%s</div>'
                        '<a href="%s">查看该地点 →</a></div>'
                        % (escape(name), kind_chip(row['kind']) if row['kind'] else '', row['id'], row['old_version'], row['new_version'], field_chips,
                           '/?' + urlencode(dict(view='explore', community=row['place_id'], radius=3000, kind='all')) if row['kind'] == 'community' else '/?' + escape(urlencode(dict(view='places',q=row['name'] or '')))))
            # the last link above is already escaped or built from integer; avoid double escaping for the places link
        content = ('<div class="change-head"><span>地点 / 记录</span><span>版本变化</span><span>变更字段</span><span>操作</span></div>' + content) if batch else '<div class="empty">暂无版本变更记录。</div>'
    elif tab == 'verifications':
        batch, nav = paginate(verifs, filters, page_key)
        rows = ''
        for row in batch:
            result_label = '公开资料已核对' if row['result'] == 'source_checked' else '仍需现场核实'
            tone = 'tone-success' if row['result'] == 'source_checked' else 'tone-pending'
            rows += ('<tr><td data-label="地点"><strong>%s</strong><br><small>版本 v%s · %s 北京时间</small></td>'
                     '<td data-label="核对结果">%s</td><td data-label="说明与证据"><details><summary>查看说明</summary><p>%s</p><small><a href="%s" target="_blank" rel="noreferrer noopener">查看证据 ↗</a></small></details></td></tr>'
                     % (escape(row['name'] or ''), row['place_version'], local_time(row['checked_at']), status_badge('info', result_label, tone), escape(row['note']),
                        escape(row['evidence_url'], quote=True)))
        content = '<table><thead><tr><th>地点</th><th>核对结果</th><th>说明与证据</th></tr></thead><tbody>' + (rows or '<tr><td colspan="3"><div class="empty">暂无核验记录。</div></td></tr>') + '</tbody></table>'
        content = '<div style="margin-top:10px">' + content + '</div>'
    elif tab == 'corrections':
        entries, nav = paginate(db.execute('''SELECT corrections.*, places.name, places.kind FROM corrections
            JOIN places ON places.id = corrections.place_id ORDER BY corrections.id DESC''').fetchall(), filters, page_key)
        items = ''
        for row in entries:
            label = {'pending': '待审核', 'approved': '已通过', 'rejected': '已驳回'}.get(row['status'], row['status'])
            tone = STATUS_TONE.get(row['status'], 'tone-neutral')
            reviewed = ('<p class="record-reason"><b>处理时间</b><span>%s 北京时间</span></p>' % local_time(row['reviewed_at'])) if row['reviewed_at'] else ''
            items += ('<li class="record-item"><div class="record-top">%s%s<span class="record-id">纠错 #%s</span></div><p class="record-title">%s</p>'
                      '<div class="address-pair"><div><small>原地址</small><p>%s</p></div><span>→</span><div><small>建议地址</small><p>%s</p></div></div>'
                      '<p class="record-reason"><b>纠错依据</b><span>%s</span></p><p class="record-reason"><b>提交时间</b><span>%s 北京时间</span></p>%s</li>'
                      % (status_badge(row['status'], label, tone), kind_chip(row['kind']), row['id'], escape(row['name']), escape(row['old_address']), escape(row['proposed_address']), escape(row['reason']), local_time(row['submitted_at']), reviewed))
        content = '<ol class="record-list">' + items + '</ol>' if items else '<div class="empty">暂无纠错审核历史。</div>'
    else:
        jobs = db.execute('SELECT * FROM collection_jobs ORDER BY id DESC').fetchall()
        batch, nav = paginate(jobs, filters, page_key)
        rows = ''
        for job in batch:
            label = JOB_STATE.get(job['status'], job['status'])
            tone = JOB_TONE.get(job['status'], 'tone-neutral')
            provider = {'longcheng': '龙城街道办社区名录', 'longgang_education': '龙岗区教育局招生地段', 'shenzhen_green_property': '深圳市住建局绿色物业', 'osm': 'OpenStreetMap 采集', None: '管理员上传' if job['source_type'] == 'upload' else '本机文件'}.get(job['provider'], job['provider'])
            err = ('<p class="record-reason"><b>失败原因</b><span>%s</span></p>' % escape(job['error'])) if job['error'] else ''
            accepted = db.execute("SELECT COUNT(*) FROM collection_candidates WHERE job_id=? AND status='accepted'", (job['id'],)).fetchone()[0]
            rejected = db.execute("SELECT COUNT(*) FROM collection_candidates WHERE job_id=? AND status='rejected'", (job['id'],)).fetchone()[0]
            pending_n = db.execute("SELECT COUNT(*) FROM collection_candidates WHERE job_id=? AND status='pending'", (job['id'],)).fetchone()[0]
            rows += ('<li class="record-item"><div class="record-top">%s<span class="type-chip">%s</span><span class="record-id">任务 #%s</span></div>'
                     '<p class="record-title">%s</p>'
                     '<p class="record-reason"><b>采集结果</b><span>新候选 %s 条 · 待审核 %s · 已入库或更新 %s · 已驳回 %s</span></p>'
                     '<p class="record-reason"><b>时间</b><span>%s 开始%s · %s</span></p>%s%s</li>'
                     % (status_badge('info', label, tone), escape(str(provider)), job['id'], escape(str(provider)),
                        job['candidate_count'], pending_n, accepted, rejected,
                        local_time(job['started_at']), (' · %s 结束（北京时间）' % local_time(job['finished_at'])) if job['finished_at'] else '', '定时' if job['trigger'] == 'scheduled' else '手动',
                        err, ('<p class="record-reason"><b>说明</b><span>候选审核记录见「候选审核」页面，只展示待审核批次。</span></p>')))
        content = '<ol class="record-list">' + rows + '</ol>' if rows else '<div class="empty">暂无采集与导入任务记录。</div>'
    links = ('<section class="surface" style="padding:18px 22px"><h2 style="margin-bottom:0">相关处理入口</h2>'
             '<div class="queue-summary history-links">'
             '<a href="/?view=reviews" class="btn-secondary">待审纠错 %s 条</a>'
             '<a href="/?view=candidates" class="btn-secondary">待审核候选 %s 条</a>'
             '<a href="/?view=inbox" class="btn-secondary">待处理反馈 %s 条</a>'
             '<a href="/?view=jobs" class="btn-secondary">采集任务</a>'
             '<a href="/?view=places" class="btn-secondary">地点资料</a></div></section>') % (
                 corr.get('pending', 0), db.execute("SELECT COUNT(*) FROM collection_candidates WHERE status='pending'").fetchone()[0], db.execute("SELECT COUNT(*) FROM facility_feedback WHERE status='pending'").fetchone()[0])
    html = ('''<section class="history-hero"><div><h2>每一次变更，都留下记录。</h2><p>这里把版本变更、资料核验、纠错审核和采集导入放在同一条时间线上回看：谁改了什么、基于什么证据、什么时间发生。</p></div>
<div class="history-counts"><div><strong>%d</strong><span>版本变更</span></div><div><strong>%d</strong><span>资料核验</span></div><div><strong>%d</strong><span>纠错记录</span></div><div><strong>%d</strong><span>采集导入</span></div></div></section>
<div class="reach-tabs history-tabs" role="tablist" aria-label="历史记录类型">%s</div>
<section class="surface history" aria-live="polite">%s%s</section>%s''') % (len(changes), len(verifs), sum(corr.values()), sum(job_counts.values()), tab_html, content, nav, links)
    return html


def pilot_page(db, token, radius, notice, is_admin, filters, map_config=None, status=200, natural=None, relay=False):
    communities = db.execute("SELECT * FROM places WHERE kind = 'community' ORDER BY name, id").fetchall()
    if not communities:
        return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><p>数据库里还没有小区记录。</p></html>'
    inventory = {row['kind']: row['total'] for row in db.execute(
        'SELECT kind, COUNT(*) AS total FROM places GROUP BY kind')}
    district = has_longgang_handoff(db)
    default = next((row for row in communities if row['name'] == '中海康城花园'), communities[0]) if district else communities[0]
    community = next((row for row in communities if str(row['id']) == filters['community']), default)
    kind = filters['kind']
    view = filters.get('view','explore')
    if view in ADMIN and not is_admin:
        view = 'signin'
    if notice == NOTICES['signed-in'] and not is_admin:
        notice = '登录状态未保存，请允许本站使用 Cookie 后重新登录。'
    if view == 'signin' and is_admin:
        view = 'dashboard'
    filters = dict(filters,view=view,community=str(community['id']),radius=radius)
    hidden = form_fields(token, radius, {k:v for k,v in filters.items() if k not in ('radius','draft','feedback_tab') and v})
    def render(content):
        badges = {}
        if view in ADMIN:
            for key, table in (('candidates','collection_candidates'), ('reviews','corrections'), ('inbox','facility_feedback')):
                badges[key] = db.execute(f"SELECT count(*) FROM {table} WHERE status='pending'").fetchone()[0]
        if district and view in ('statistics', 'homes', 'feedback'):
            content += ('<footer class="district-credit">小区与网点数据 © '
                        '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">'
                        'OpenStreetMap contributors</a> · ODbL 1.0</footer>')
        return shell(view, content, notice, is_admin, hidden, filters, badges, status, district=district)
    if view == 'signin':
        return render(signin_page(hidden, notice))
    if view == 'explore':
        return render(explore_page(db, token, radius, is_admin, filters, map_config, communities, community, inventory))
    if view == 'homes':
        return render(home_directory(db, communities, filters, radius, token, natural, relay))
    if view == 'statistics':
        return render(statistics_panel(db, communities, filters, radius))
    if view == 'feedback':
        return render(feedback_hub(db, hidden, community, communities, radius, kind, filters, token))
    if view == 'dashboard':
        return render(dashboard(db, hidden, filters, inventory))
    if view == 'jobs':
        return render(jobs_page(db, hidden, filters, radius) + '<div id="notice-history">' +
                      jobs_panel(db, hidden, filters) + '</div>')
    if view == 'candidates':
        return render(collection_panel(db, hidden, filters, radius))
    if view == 'places':
        return render(places_panel(db, hidden, filters, radius))
    if view == 'reviews':
        return render(reviews_page(db, hidden, filters, radius))
    if view == 'inbox':
        return render(inbox_page(db, hidden, filters, radius))
    if view == 'queue':
        return render(queue_panel(db, hidden, filters))
    return render(history_page(db, hidden, filters, radius))


class ReviewRelay:
    """One pending question, handed directly to a waiting administrator."""
    def __init__(self):
        self.cv = Condition()
        self.waiting = False
        self.job = None
        self.answer = None

    def poll(self):
        with self.cv:
            if self.waiting or self.job:
                return {}
            self.waiting = True
            try:
                self.cv.wait_for(lambda: self.job is not None, timeout=6)
                return self.job or {}
            finally:
                self.waiting = False

    def complete(self, ticket, result):
        with self.cv:
            if not self.job or self.job['ticket'] != ticket or self.answer is not None:
                return False
            self.answer = result
            self.cv.notify_all()
            return True

    def ask(self, question):
        with self.cv:
            if not self.waiting or self.job:
                raise ValueError('offline')
            self.job = dict(ticket=secrets.token_urlsafe(24), question=question)
            self.cv.notify_all()
            try:
                self.cv.wait_for(lambda: self.answer is not None, timeout=10)
                values = validate_conditions(self.answer)
                if values.get('q'):
                    from natural_home_search import normalize
                    if normalize(values['q']) not in normalize(question):
                        raise ValueError('invalid name')
                return values
            finally:
                self.job = self.answer = None


class LocalDemoServer(ThreadingHTTPServer):
    # Let active handlers finish before start_server closes the shared database.
    daemon_threads = False
    request_queue_size = 24

    def __init__(self, address, handler):
        self.app_lock = Lock()
        self.natural_slot = BoundedSemaphore(1)
        self.model_calls = deque()
        self.public_pages = {}
        self.notice_work = {}
        self.relay = None
        self.hosted_key = None
        self.connections = BoundedSemaphore(24)
        super().__init__(address, handler)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(10)
        return connection, address

    def process_request(self, request, address):
        if not self.connections.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.connections.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.connections.release()

    def server_bind(self):
        # A loopback-only demo does not need to resolve the Windows computer name.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def service_actions(self):
        if not self.pilot or not self.app_lock.acquire(blocking=False):
            return
        try:
            self.run_collection_jobs()
        finally:
            self.app_lock.release()

    def import_notice(self, raw):
        data = raw.encode('utf8')
        digest = sha256(data).hexdigest()
        provider = NOTICE_PACKAGES.get(digest)
        if len(data) > MAX_IMPORT_BYTES or not provider:
            raise ValueError('文件未登记或内容已改变，请选择原始离线采集包。')
        package = json.loads(raw)
        if (provider != package['provider'] or package['source_url'] != WEB_NOTICES[provider][0]
                or package['permission_url'] != PERMISSION):
            raise ValueError('来源信息不匹配。')
        if provider in self.notice_work:
            raise ValueError('该来源正在采集，请等待任务结束。')
        if self.db.execute("SELECT 1 FROM collection_jobs WHERE provider=? AND response_sha256=? "
                           "AND status='success'", (provider, package['response_sha256'])).fetchone():
            raise ValueError('此来源的同一份资料已处理，请查看已有批次。')
        now = utc_now()
        with self.db:
            job = self.db.execute("INSERT INTO collection_jobs(source_type,status,created_at,started_at,"
                                  "provider,trigger,source_path,response_sha256) "
                                  "VALUES ('upload','pending',?,?,?,'offline',?,?)",
                                  (now, now, provider, digest, package['response_sha256'])).lastrowid
        return stage_community_notice(self.db, provider, package['source_url'], package['facts'],
                                      job, package['collected_at'])

    def start_notice(self, provider):
        if provider not in WEB_NOTICES:
            raise ValueError('请选择已登记的公开来源。')
        if provider in self.notice_work:
            raise ValueError('该来源正在采集。')
        last = self.db.execute("SELECT MAX(created_at) FROM collection_jobs WHERE provider=?", (provider,)).fetchone()[0]
        if last and (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds() < 300:
            raise ValueError('同一来源采集间隔至少 5 分钟。')
        now = utc_now()
        with self.db:
            job = self.db.execute("INSERT INTO collection_jobs(source_type,status,created_at,started_at,provider) "
                                  "VALUES ('upload','pending',?,?,?)", (now,now,provider)).lastrowid
        self.notice_work[provider] = (job, self.notice_pool.submit(fetch_notice, provider))

    def finish_notices(self):
        for provider, (job, future) in list(self.notice_work.items()):
            if not future.done():
                continue
            del self.notice_work[provider]
            try:
                values, digest = future.result()
                with self.db:
                    self.db.execute('UPDATE collection_jobs SET response_sha256=? WHERE id=?', (digest, job))
                stage_community_notice(self.db, provider, WEB_NOTICES[provider][0], values, job)
            except Exception as exc:
                reason = str(exc)[:180] if isinstance(exc, ValueError) else '下载或解析失败，请核对来源与网络（%s）' % type(exc).__name__
                with self.db:
                    self.db.execute("UPDATE collection_jobs SET status='failed',finished_at=?,error=? WHERE id=?",
                                    (utc_now(), reason, job))

    def run_collection_jobs(self):
        self.finish_notices()
        run_due_jobs(self.db)
        # The worker only fetches; database changes use the same lock as requests.
        if self.osm_future is not None:
            if not self.osm_future.done():
                return
            try:
                dataset = self.osm_future.result()
            except Exception as exc:
                from collect_osm import CollectionError
                message = str(exc) if isinstance(exc, CollectionError) else '外部采集失败：' + type(exc).__name__
                finish_osm(self.db, self.osm_job, error=message)
            else:
                finish_osm(self.db, self.osm_job, dataset=dataset)
            self.osm_future = None
        if self.osm_auto and time.monotonic() >= self.next_osm_check:
            self.next_osm_check = time.monotonic() + 60
            schedule_due_osm(self.db)
        job = claim_osm(self.db)
        if job is not None:
            from collect_osm import fetch
            self.osm_job = job
            target_row = self.db.execute("""SELECT p.longitude,p.latitude FROM collection_jobs j
                JOIN places p ON p.id=j.target_community_id WHERE j.id=?""", (job,)).fetchone()
            target = dict(target_row) if target_row else None
            self.osm_future = self.osm_pool.submit(fetch, self.school_reference, target)



def accepts_gzip(header_values):
    """Only compress for clients explicitly accepting gzip with positive quality."""
    for header in header_values:
        for entry in header.split(','):
            coding, *parameters = entry.split(';')
            if coding.strip().lower() != 'gzip':
                continue
            quality = 1.0
            for parameter in parameters:
                name, _, value = parameter.partition('=')
                if name.strip().lower() == 'q':
                    try:
                        quality = float(value)
                    except ValueError:
                        quality = 0.0
            if 0.0 < quality <= 1.0:
                return True
    return False


class DemoHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Map SDK query strings can carry credentials; do not log request URLs.
        pass

    def serve_map_proxy(self):
        referers = self.headers.get_all('Referer', [])
        try:
            referer = urlsplit(referers[0]) if len(referers) == 1 else None
            referer_origin = (referer.scheme.lower() + '://' + referer.netloc.lower()
                              if referer else '')
        except ValueError:
            referer_origin = ''
        if not self.server.map_config or referer_origin not in self.allowed_origins():
            print('Map proxy: request origin rejected', flush=True)
            self.send_error(403)
            return
        try:
            body, content_type = proxy_response(self.path, self.server.map_config)
        except Exception as error:
            print('Map proxy: ' + type(error).__name__, flush=True)
            # Never relay exception text: upstream URLs contain the security code.
            self.send_error(502, 'Map service unavailable')
            return
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def admin_session_id(self):
        if not self.server.pilot:
            return None
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get('Cookie', ''))
        except CookieError:
            return None
        session = cookies.get(ADMIN_COOKIE)
        if session is not None and self.server.admin_sessions.get(session.value, 0) > time.monotonic():
            return session.value
        return None

    def is_admin(self):
        return self.admin_session_id() is not None

    def session_cookie(self, value, clear=False):
        suffix = '; Secure' if self.server.public_mode else ''
        age = '; Max-Age=0' if clear else '; Max-Age=28800'
        return f'{ADMIN_COOKIE}={value}; Path=/; HttpOnly; SameSite=Strict{age}{suffix}'

    def send_page(self, radius=1000, searched=False, notice='', status=200, filters=None, natural=None):
        if status < 400 and self.server.pilot and self.command == 'POST' and filters and getattr(self,'browser_form',False):
            # Return to a safe, bookmarkable GET after a browser submission.
            key = secrets.token_urlsafe(20)
            while len(self.server.messages) >= 128:
                self.server.messages.pop(next(iter(self.server.messages)))
            self.server.messages[key] = (time.monotonic()+120,notice,status)
            self.send_response(303)
            self.send_header('Location','/?'+urlencode(dict(filters,radius=radius,flash=key)))
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            return
        admin = self.is_admin() if self.server.pilot else False
        cacheable = (self.server.pilot and self.command == 'GET' and status == 200
                     and not admin and not notice and not natural
                     and self.path in ('/', '/?view=homes', '/?view=statistics'))
        relay = self.server.relay
        online = bool(relay and (relay.waiting or relay.job))
        if self.server.hosted_key and self.server.hosted_key.remaining:
            online = 'hosted'
        body = None
        if cacheable:
            db = self.server.db
            # total_changes covers our connection, data_version covers other writers.
            revision = (online, db.total_changes, db.execute('PRAGMA data_version').fetchone()[0])
            cached = self.server.public_pages.get(self.path)
            if cached and cached[0] == revision and cached[1] > time.monotonic():
                body = cached[2]
        if body is None:
            content = (pilot_page(self.server.db, self.server.token, radius, notice, admin,
                                  filters or pilot_filters({}), self.server.map_config, status, natural, online)
                       if self.server.pilot else page(self.server.db, self.server.token, radius, searched, notice))
            body = content.encode('utf-8')
            if cacheable:
                self.server.public_pages[self.path] = (revision, time.monotonic() + 15, body)
        encoded = accepts_gzip(self.headers.get_all('Accept-Encoding', []))
        if encoded:
            try:
                body = gzip.compress(body, compresslevel=1, mtime=0)
            except TypeError:
                # Python 3.7's gzip.compress does not accept mtime.
                body = gzip.compress(body, compresslevel=1)
        self.send_response(status)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Vary', 'Accept-Encoding')
        if encoded:
            self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        port = self.server.server_port
        accepted = {'127.0.0.1:{}'.format(port), 'localhost:{}'.format(port)}
        accepted.update(self.server.public_hosts)
        if self.server.trust_proxy:
            # Managed gateways may replace the public Host with bare loopback.
            accepted.update(('127.0.0.1', 'localhost', '[::1]'))
        values = self.headers.get_all('Host', [])
        return len(values) == 1 and values[0].lower() in accepted

    def allowed_origins(self):
        host = self.headers['Host'].lower()
        if not self.server.public_mode:
            return {'http://' + host}
        # Never infer the browser's public origin from a rewritten proxy Host,
        # or trust a client-controlled X-Forwarded-Host / X-Forwarded-Proto.
        if self.server.trust_proxy:
            return {'https://' + name for name in self.server.public_hosts}
        return {'https://' + host} if host in self.server.public_hosts else set()

    def health(self, head=False):
        if not self.valid_host():
            self.send_error(404)
            return
        try:
            self.server.db.execute('SELECT 1').fetchone()
            body, status = b'ok\n', 200
        except sqlite3.Error:
            body, status = b'unavailable\n', 503
        self.send_response(status)
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def do_HEAD(self):
        if urlsplit(self.path).path == '/healthz':
            with self.server.app_lock:
                self.health(head=True)
        else:
            self.send_error(405)

    def do_GET(self):
        path = urlsplit(self.path).path
        # A slow map provider must not hold up database-backed pages.
        if path.startswith('/_AMapService/'):
            if not self.valid_host():
                self.send_error(404)
                return
            self.serve_map_proxy()
            return
        with self.server.app_lock:
            self.handle_page_request(path)

    def handle_page_request(self, path):
        if path == '/healthz':
            self.health()
            return
        if not self.valid_host():
            self.send_error(404)
            return
        if path in FORM_PATHS:
            notice = 'pilot-only' if path in ('/login', '/logout', '/import', '/verify', '/candidate', '/retry', '/collect-osm', '/facility-feedback', '/facility-review', '/collect-region', '/collect-priority') and not self.server.pilot else 'open-home'
            self.send_response(303)
            self.send_header('Location', '/?notice=' + notice)
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            return
        if path != '/':
            self.send_error(404)
            return
        fields = parse_qs(urlsplit(self.path).query)
        radius = parse_radius(fields.get('radius', ['3000' if self.server.pilot else ''])[0])
        notice = NOTICES.get(fields.get('notice', [''])[0], '')
        if self.server.pilot and pilot_filters(fields)["view"]=="explore" and 'radius' in fields and 'community' in fields and 'flash' not in fields and 'notice' not in fields and not any(key in fields for key in ('candidate_page','bank_page','home_page','price_min','price_max','year_min','year_max')):

            selected = pilot_filters(fields)['community']
            if selected:
                record_query_interest(self.server.db, int(selected))
        flash = self.server.messages.pop(fields.get('flash',[''])[0],None)
        status = 200
        if flash and flash[0]>time.monotonic():
            notice,status = flash[1:]
        self.send_page(radius, 'radius' in fields, notice, status=status,filters=pilot_filters(fields))

    def do_POST(self):
        paths = FORM_PATHS if self.server.pilot else ('/correction', '/review')
        natural = (self.path == '/natural-homes' and self.server.pilot
                   and os.environ.get('LJ_NATURAL_SEARCH') == '1')
        manage = self.path == '/review-key' and self.server.hosted_key is not None
        bridge = self.path == '/review-relay' and self.server.relay is not None
        if not self.valid_host() or (self.path not in paths and not natural and not bridge and not manage):
            self.send_error(404)
            return
        if self.server.public_mode:
            # Public mode is operated behind an HTTPS reverse proxy.
            origins = self.headers.get_all('Origin', [])
            if len(origins) != 1 or origins[0].lower() not in self.allowed_origins():
                self.send_error(403)
                return
        admin_only = self.path in ('/notice-package', '/collect-notice', '/import', '/verify', '/candidate', '/retry', '/collect-osm',
                                   '/facility-review', '/collect-region', '/collect-priority')
        if admin_only or bridge or manage:
            with self.server.app_lock:
                if not self.is_admin():
                    self.send_error(403)
                    return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            max_length = MAX_IMPORT_BYTES * 3 + 4096 if self.path in ('/import','/notice-package') else 4096
            if not 0 < length <= max_length:
                raise ValueError('表单内容超出限制。')
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError('表单内容未完整接收。')
            fields = parse_qs(body.decode('utf-8'), keep_blank_values=True, max_num_fields=25)
        except ValueError as error:
            with self.server.app_lock:
                self.send_page(3000 if self.server.pilot else 1000, notice=str(error), status=400)
            return
        if bridge or manage:
            if not secrets.compare_digest(fields.get('token', [''])[0].encode(), self.server.token.encode()):
                self.send_error(403)
                return
            action = fields.get('action', [''])[0]
            if manage:
                store = self.server.hosted_key
                if not self.server.natural_slot.acquire(blocking=False):
                    self.send_error(409)
                    return
                try:
                    if action == 'diagnostics':
                        result = store.diagnostics()
                    else:
                        store.configure(action, fields.get('packet', [''])[0])
                        result = dict(configured=bool(store.key), remaining=store.remaining)
                except (ValueError, ImportError, OSError, sqlite3.Error):
                    self.send_error(400)
                    return
                finally:
                    self.server.natural_slot.release()
            elif action == 'poll':
                result = self.server.relay.poll()
            elif action == 'complete':
                try:
                    data = json.loads(fields.get('result', [''])[0])
                    if not isinstance(data, dict):
                        raise ValueError()
                except (ValueError, RecursionError):
                    self.send_error(400)
                    return
                result = {'accepted': self.server.relay.complete(fields.get('ticket', [''])[0], data)}
            else:
                self.send_error(400)
                return
            raw = json.dumps(result).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if natural:
            self.handle_natural_homes(fields)
            return
        with self.server.app_lock:
            if admin_only and not self.is_admin():
                self.send_error(403)
                return
            self.handle_form(fields)

    def handle_natural_homes(self, fields):
        token = fields.get('token', [''])[0]
        if not secrets.compare_digest(token.encode('utf-8'), self.server.token.encode('ascii')):
            self.send_error(403)
            return
        question = fields.get('question', [''])[0].strip()
        with self.server.app_lock:
            if not has_longgang_handoff(self.server.db):
                self.send_error(404)
                return
            names = [row[0] for row in self.server.db.execute("SELECT name FROM places WHERE kind='community'")]
        preview = {'question': question[:MAX_QUESTION]}
        status = 200
        if not 1 <= len(question) <= MAX_QUESTION:
            preview['message'] = '请输入 1 至 160 个字。'
            status = 400
        elif fields.get('parser', ['local'])[0] == 'deepseek' and not nearby_query(question):
            key = os.environ.get('LJ_DEEPSEEK_API_KEY')
            relay = self.server.relay
            store = self.server.hosted_key
            if not (key or store and store.remaining or relay and relay.waiting) or not self.server.natural_slot.acquire(blocking=False):
                preview['message'] = '在线解析暂不可用，可以点「解析条件」或使用下方筛选。'
            else:
                try:
                    # The slot protects the rolling budget, including failed requests.
                    calls = self.server.model_calls
                    now = time.monotonic()
                    while calls and calls[0] <= now - 60:
                        calls.popleft()
                    if len(calls) >= 10:
                        preview['message'] = '本分钟在线解析次数已用完。可直接点「解析条件」使用本地查询，或稍后重试。'
                    else:
                        calls.append(now)
                        if store:
                            key = store.take()
                        parsed = relay.ask(question) if relay else parse_deepseek(question, key)
                        values = check_model_conditions(question, parsed, names)
                        preview.update(method='DeepSeek 解析', conditions=values)
                except (OSError, sqlite3.Error, HTTPException, ValueError, TypeError, KeyError, IndexError, RecursionError):
                    preview['message'] = '在线解析未能确认条件。请写明名称、距离或历史参考价，或用下方筛选。'
                finally:
                    self.server.natural_slot.release()
        if status == 200 and 'conditions' not in preview:
            reason = preview.get('message')
            try:
                method = '在线解析未完成，已用本地规则解析' if reason else '本地规则解析'
                preview.update(method=method, conditions=parse_local(question, names))
            except ValueError as error:
                preview['message'] = reason or str(error)
        with self.server.app_lock:
            self.send_page(3000, status=status, filters=pilot_filters({'view': ['homes']}), natural=preview)

    def handle_form(self, fields):
        cookie = None
        radius = 3000 if self.server.pilot else 1000
        filters = {}
        try:
            self.browser_form = 'view' in fields
            token = fields.get('token', [''])[0]
            if not secrets.compare_digest(token.encode('utf-8'), self.server.token.encode('ascii')):
                self.send_error(403)
                return
            radius = parse_radius(fields.get('radius', [''])[0])
            if self.server.pilot:
                filters = pilot_filters(fields)
                routes = {'/collect-notice':'jobs','/login':'signin','/review':'reviews','/logout':'signin','/candidate':'candidates',
                          '/verify':'places','/facility-feedback':'feedback','/facility-review':'inbox',
                          '/collect-priority':'queue','/import':'jobs','/collect-osm':'jobs','/retry':'jobs'}
                filters['view'] = routes.get(self.path,filters['view'])
                if filters['view'] == 'feedback' and self.path in ('/facility-feedback','/correction'):
                    filters['feedback_tab'] = 'address' if self.path == '/correction' else fields.get('feedback_kind',[''])[0]
            if self.path == '/notice-package':
                filters['view'] = 'jobs'
                count = self.server.import_notice(fields.get('package', [''])[0])
                self.send_page(radius, notice=f'离线导入完成，新增 {count} 条待审核候选。', filters=filters)
                return
            if self.path == '/collect-notice':
                provider = fields.get('provider', [''])[0]
                self.server.start_notice(provider)
                self.send_page(radius, notice='已启动采集，完成后请查看候选。', filters=filters)
                return
            if self.path == '/verify':
                raw_id = fields.get('place_id', [''])[0]
                if not raw_id.isascii() or not raw_id.isdigit() or len(raw_id) > 18:
                    raise ValueError('请选择有效的地点。')
                record_verification(self.server.db, int(raw_id), fields.get('result', [''])[0],
                                    fields.get('evidence_url', [''])[0], fields.get('note', [''])[0])
                self.send_page(radius, notice='核验记录已保存；现场情况仍须按证据确认。', filters=filters)
                return
            if self.path == '/import':
                raw = fields.get('dataset', [''])[0]
                if len(raw.encode('utf-8')) > MAX_IMPORT_BYTES:
                    raise ValueError('文件超过 64 KB，请分批导入。')
                try:
                    dataset = json.loads(raw.lstrip('\ufeff'))
                except (ValueError, RecursionError) as error:
                    raise ValueError('文件不是有效的 JSON。') from error
                job_id = create_upload_job(self.server.db, dataset)
                job = self.server.db.execute('SELECT * FROM collection_jobs WHERE id=?', (job_id,)).fetchone()
                self.send_page(radius, notice=(f'任务 {job_id} 已生成 {job["candidate_count"]} 条待审核候选。'
                    if job['status'] == 'success' else f'任务 {job_id} 失败：{job["error"]}'),
                               filters=filters)
                return
            if self.path == '/candidate':
                raw_id = fields.get('candidate_id', [''])[0]
                decision = fields.get('decision', [''])[0]
                if not raw_id.isascii() or not raw_id.isdigit() or decision not in ('accept', 'reject'):
                    raise ValueError('候选审核参数无效。')
                if decision == 'accept' and fields.get('permission_confirmed', [''])[0] != 'yes':
                    raise ValueError('入库前请先核对并确认来源许可与地点信息。')
                review_candidate(self.server.db, int(raw_id), decision == 'accept')
                self.send_page(radius, notice='候选已' + ('确认入库或更新。' if decision == 'accept' else '驳回。'),
                               filters=filters)
                return
            if self.path == '/facility-feedback':
                community = filters.get('community', '')
                raw_place = fields.get('place_id', [''])[0]
                if not community or (raw_place and (not raw_place.isascii() or not raw_place.isdigit() or len(raw_place)>18)):
                    raise ValueError('请选择有效地点。')
                submit_facility_feedback(self.server.db, int(community), fields.get('feedback_kind',[''])[0],
                                         fields.get('description',[''])[0], int(raw_place) if raw_place else None)
                self.send_page(radius, notice='反馈已进入管理员待处理队列，地点尚未改变。', filters=filters)
                return
            if self.path == '/facility-review':
                raw_id = fields.get('feedback_id',[''])[0]
                if not raw_id.isascii() or not raw_id.isdigit() or len(raw_id)>18:
                    raise ValueError('反馈编号无效。')
                resolve_facility_feedback(self.server.db, int(raw_id), fields.get('decision',[''])[0], fields.get('resolution',[''])[0])
                self.send_page(radius, notice='反馈处理结论已保存。', filters=filters)
                return
            if self.path == '/collect-priority':
                job_id, name = enqueue_priority_osm(self.server.db)
                self.send_page(radius, notice=f'已按热度选择 {name}，区域任务 {job_id} 已排队。', filters=filters)
                return
            if self.path == '/collect-region':
                raw_id = fields.get('target_id',[''])[0]
                if not raw_id.isascii() or not raw_id.isdigit() or len(raw_id)>18:
                    raise ValueError('采集区域无效。')
                job_id = enqueue_osm(self.server.db, target_community_id=int(raw_id))
                self.send_page(radius, notice=f'区域采集任务 {job_id} 已排队，请刷新查看。', filters=filters)
                return
            if self.path == '/collect-osm':
                job_id = enqueue_osm(self.server.db)
                self.send_page(radius, notice=f'OSM 采集任务 {job_id} 已排队。刷新查看进度和结果。', filters=filters)
                return
            if self.path == '/retry':
                raw_id = fields.get('job_id', [''])[0]
                if not raw_id.isascii() or not raw_id.isdigit():
                    raise ValueError('采集任务编号无效。')
                job = self.server.db.execute('SELECT * FROM collection_jobs WHERE id=?', (int(raw_id),)).fetchone()
                if job is None or job['status'] != 'failed':
                    raise ValueError('任务不存在或不能重试。')
                if job['provider'] == 'osm':
                    enqueue_osm(self.server.db, retry_id=job['id'])
                elif job['source_type'] == 'local_json':
                    run_job(self.server.db, job['id'])
                else:
                    raise ValueError('上传任务请重新提交文件。')
                self.send_page(radius, notice='任务已重试，请查看执行记录。', filters=filters)
                return
            if self.path == '/login':
                code = fields.get('code', [''])[0].strip()
                if not secrets.compare_digest(code.encode('utf-8'), self.server.admin_code.encode('ascii')):
                    self.send_page(radius, notice='口令不正确，请核对管理员提供的口令。', status=403, filters=filters)
                    return
                now = time.monotonic()
                self.server.admin_sessions = {k: v for k, v in self.server.admin_sessions.items() if v > now}
                previous = self.admin_session_id()
                if previous:
                    self.server.admin_sessions.pop(previous, None)
                session_id = secrets.token_urlsafe(32)
                self.server.admin_sessions[session_id] = now + 28800
                cookie = self.session_cookie(session_id)

                notice = 'signed-in'
            elif self.path == '/logout':
                previous = self.admin_session_id()
                if previous:
                    self.server.admin_sessions.pop(previous, None)
                cookie = self.session_cookie('', clear=True)
                notice = 'signed-out'
            elif self.path == '/correction':
                address = fields.get('address', [''])[0]
                reason = fields.get('reason', [''])[0]
                if len(address) > 100 or len(reason) > 200:
                    raise ValueError('地址或纠错依据过长。')
                place_id = 2
                if self.server.pilot:
                    place_ids = fields.get('place_id', [])
                    raw_id = place_ids[0] if len(place_ids) == 1 else ''
                    if not raw_id.isascii() or not raw_id.isdigit() or len(raw_id) > 18:
                        raise ValueError('请选择有效的地点。')
                    place_id = int(raw_id)
                    place = self.server.db.execute(
                        "SELECT 1 FROM places WHERE id = ? AND kind IN ('bank', 'atm')", (place_id,)).fetchone()
                    if place is None:
                        raise ValueError('找不到对应银行或 ATM。')
                submit_address_correction(self.server.db, place_id, address, reason)
                notice = 'submitted'
            else:
                if self.server.pilot and not self.is_admin():
                    self.send_page(radius, notice='只有管理员可以审核纠错。', status=403, filters=filters)
                    return
                decision = fields.get('decision', [''])[0]
                feedback_id = fields.get('id', [''])[0]
                if decision not in ('approve', 'reject') or not feedback_id.isascii() or not feedback_id.isdigit() or len(feedback_id) > 18:
                    raise ValueError('请选择有效的审核操作。')
                review_correction(self.server.db, int(feedback_id), approve=decision == 'approve')
                notice = 'approved' if decision == 'approve' else 'rejected'
        except ValueError as error:
            if self.path in ('/correction','/facility-feedback') and getattr(self, 'browser_form', False):
                filters['view'] = 'feedback'
                filters['draft'] = {key: fields.get(key, [''])[0][:200] for key in
                                    ('place_id','community','address','reason','description')}
                filters['draft']['tab'] = 'address' if self.path == '/correction' else fields.get('feedback_kind',[''])[0]
            self.send_page(radius, searched=True, notice=str(error), status=400, filters=filters)
            return
        except sqlite3.Error:
            self.send_page(radius, searched=True, notice='数据库写入失败，本次修改未保存。', status=500, filters=filters)
            return
        if self.server.pilot and notice == 'signed-in':
            filters['view'] = 'dashboard'
        self.send_response(303)
        self.send_header('Location', '/?' + urlencode(dict(radius=radius, notice=notice, **filters)))
        if cookie is not None:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()


def deployment_settings():
    # Only an HTTPS reverse proxy should expose the application publicly.
    hosts = {host.strip().lower() for host in os.environ.get('LJ_PUBLIC_HOSTS', '').split(',') if host.strip()}
    if any(not re.fullmatch(r'[a-z0-9.-]+(?::[0-9]{1,5})?', host) for host in hosts):
        raise ValueError('LJ_PUBLIC_HOSTS must contain exact host names, separated by commas')
    code = os.environ.get('LJ_ADMIN_CODE', '')
    if hosts and (len(code) < 16 or not code.isascii() or not code.isprintable() or code != code.strip()):
        raise ValueError('Public mode requires a private printable ASCII administrator code of at least 16 characters')
    if code and (not code.isascii() or not code.isprintable() or code != code.strip() or len(code) > 64):
        raise ValueError('Invalid administrator code configuration')
    proxy_value = os.environ.get('LJ_TRUST_PROXY', '')
    if proxy_value not in ('', '0', '1'):
        raise ValueError('LJ_TRUST_PROXY must be 0 or 1')
    trust_proxy = proxy_value == '1'
    if trust_proxy and not hosts:
        raise ValueError('LJ_TRUST_PROXY requires an explicit public HTTPS host allowlist')
    return hosts, code, trust_proxy


def start_server(pilot_db=None, open_browser=False, port=0, collection_file=None, interval_minutes=None, host='127.0.0.1', review_relay=False, hosted_key=None):
    public_hosts, configured_code, trust_proxy = deployment_settings()
    if host not in ('127.0.0.1', '0.0.0.0') or (host != '127.0.0.1' and not public_hosts):
        raise ValueError('Non-loopback binding requires explicit LJ_PUBLIC_HOSTS and administrator configuration')
    if public_hosts and pilot_db is None:
        raise ValueError('Public mode is available only for the pilot database')
    if pilot_db is None:
        db = connect(':memory:', check_same_thread=False)
    else:
        db = sqlite3.connect(pilot_db.resolve().as_uri() + '?mode=rw', uri=True, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        ensure_place_details(db)
        ensure_verification_table(db)
        ensure_query_interest_table(db)
        ensure_feedback_table(db)
        ensure_tables(db)
        recover_osm(db)
        if collection_file is not None:
            path = str(Path(collection_file).resolve())
            existing = db.execute('''SELECT id FROM collection_jobs WHERE source_type='local_json'
                AND source_path=? AND interval_minutes IS ? LIMIT 1''', (path, interval_minutes)).fetchone()
            if existing is None:
                create_file_job(db, path, interval_minutes)
    with closing(db), LocalDemoServer((host, port), DemoHandler) as server:
        server.hosted_key = hosted_key
        if review_relay and hosted_key is None and os.environ.get('LJ_NATURAL_SEARCH') == '1':
            server.relay = ReviewRelay()
        server.public_hosts = public_hosts
        server.public_mode = bool(public_hosts)
        server.trust_proxy = trust_proxy
        server.pilot = pilot_db is not None
        server.map_config = None
        if server.pilot:
            try:
                server.map_config = load_config()
            except ValueError:
                print('地图配置不可用，将显示离线示意图。请重新配置地图。', flush=True)
        if not server.pilot:
            seed_demo(db)
        server.db = db
        server.osm_auto = os.environ.get('LJ_OSM_AUTO', '0') == '1'
        server.next_osm_check = time.monotonic() + 60
        if server.pilot:
            with db:
                db.executemany("UPDATE collection_jobs SET status='failed',finished_at=?,error='服务重启，请重新采集' "
                               "WHERE provider=? AND status IN ('pending','running')", [(utc_now(), key) for key in WEB_NOTICES])
        server.notice_pool = ThreadPoolExecutor(max_workers=1)
        server.osm_pool = ThreadPoolExecutor(max_workers=1)
        server.osm_future = None
        server.osm_job = None
        if server.pilot:
            server.school_reference = json.loads((Path(__file__).resolve().parent / 'samples' / 'pilot_osm.json').read_text(encoding='utf-8'))['school']
        server.token = secrets.token_urlsafe(24)
        server.admin_sessions = {}
        server.messages = {}
        url = 'http://127.0.0.1:{}'.format(server.server_port)
        print('邻境本机演示：' + url, flush=True)
        if server.pilot:
            server.admin_code = configured_code or secrets.token_urlsafe(12)
            if configured_code:
                print('管理员口令已由环境配置提供。', flush=True)
            else:
                print('本次管理员口令：' + server.admin_code, flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.notice_pool.shutdown(wait=True)
            server.osm_pool.shutdown(wait=True)


def main():
    parser = argparse.ArgumentParser(description='邻境本机教学演示')
    parser.add_argument('--open-browser', action='store_true', help='启动后打开默认浏览器')
    parser.add_argument('--pilot-db', type=Path, help='打开真实样本数据库，持久保存本机纠错')
    args = parser.parse_args()
    start_server(args.pilot_db, args.open_browser)


if __name__ == '__main__':
    main()
