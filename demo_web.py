"""本机网页演示。所有地点、审核和数据库都只用于教学。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import math
import os
import re
import time
import secrets
from socketserver import TCPServer
from threading import BoundedSemaphore, Lock
import sqlite3
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

from map_config import load_config
from live_map import map_widget, proxy_response
from ui_assets import icon, shell, PUBLIC, ADMIN
from datetime import datetime, timedelta, timezone
from demo_workflow import seed_demo
from collection_jobs import (COMMUNITY_NOTICE_SOURCES, create_file_job, create_upload_job, ensure_tables,
                             review_candidate, run_due_jobs, run_job, enqueue_osm,
                             recover_osm, claim_osm, finish_osm, priority_due_regions, enqueue_priority_osm, schedule_due_osm)
from linjing_db import (connect, ensure_verification_table, ensure_query_interest_table,
                        latest_verifications, nearby_banks, nearby_communities, priority_queue,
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
FORM_PATHS = ('/correction', '/review', '/login', '/logout', '/import', '/verify', '/candidate', '/retry', '/collect-osm', '/facility-feedback', '/facility-review', '/collect-region', '/collect-priority')
MAX_IMPORT_BYTES = 65536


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
        'category':category if category in ('bank','atm','community') else '',
        'job_state':fields.get('job_state',[''])[0] if fields.get('job_state',[''])[0] in ('pending','running','success','failed') else '',
        'history_page':positive('history_page','1'),
        'bank_page': positive('bank_page','1'),

        'home_page': positive('home_page','1'),
        'sort': fields.get('sort',['distance'])[0] if fields.get('sort',['distance'])[0] in (('nearest','farthest') if view=='statistics' else ('distance','name','farthest')) else 'distance',
        'year_min':positive('year_min'), 'year_max':positive('year_max'),
        'price_min':positive('price_min'), 'price_max':positive('price_max'),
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
    if meters < 5:
        return '不足 5 米'
    return f'{meters / 1000:.2f} 公里'


def community_links(db, place):
    if place['kind'] != 'bank':
        return ''
    matches = nearby_communities(db, place['id'], 3000)
    if not matches:
        return '<details><summary>查看网点周边小区</summary><p>3 公里内暂无已入库小区。</p></details>'
    links = ''.join(
        f'<li><a href="/?community={item["id"]}&radius=3000&kind=all">{escape(item["name"])}</a>'
        f' · {distance_label(item["distance_m"])}（直线估算）'
        f'<details><summary>小区资料</summary><ul>{place_detail_html(item, COMMUNITY_FIELDS)}</ul></details></li>'
        for item in matches)
    return f'<details><summary>网点周边小区（{len(matches)}）</summary><ul>{links}</ul></details>'



def import_panel(hidden):
    return f"""
<section class="surface" id="import-panel"><h2>手动采集候选</h2>
<p>选择有来源及使用依据的 JSON 文件。提交后只进入候选区，管理员核对许可、位置和类别后才能入库；高德临时搜索结果不要粘贴在这里。</p>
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
</script></section>"""


def collection_panel(db, hidden, filters=None, radius=3000):
    filters = dict(filters or {},view='candidates',radius=radius)
    job = filters.get('job_id')
    pending = db.execute("""SELECT c.*, j.provider FROM collection_candidates c
        JOIN collection_jobs j ON j.id=c.job_id WHERE c.status='pending'
        AND (? IS NULL OR c.job_id=?) ORDER BY c.id DESC""", (job or None, job or None))
    rows = []
    for record in pending:
        snapshot = json.loads(record['dataset_json'])
        item = snapshot['places'][0]
        if matches(item,filters):
            rows.append((record,item,snapshot))
    batch, nav = paginate(rows, filters, 'candidate_page')
    output = []
    has_imports = db.execute("SELECT 1 FROM sqlite_master WHERE name='place_imports'").fetchone()
    known_places = db.execute('SELECT id,kind,name,address,longitude,latitude FROM places').fetchall()
    for record,item,snapshot in batch:
        current = db.execute("""SELECT p.* FROM places p JOIN place_imports i ON p.id=i.place_id
            WHERE i.source_url=? AND i.source_id=?""",(record['source_url'],record['source_id'])).fetchone() if has_imports else None
        notice_source = COMMUNITY_NOTICE_SOURCES.get(record['provider'])
        if notice_source:
            current = db.execute('SELECT * FROM places WHERE id=?', (item['target_place_id'],)).fetchone()
        old = ''
        if current:
            old = f'<h3>库内记录 · 版本 {current["version"]}</h3><p>{escape(current["name"])} · {escape(current["address"])}</p>'
            old += f'<p>{current["longitude"]:.6f}, {current["latitude"]:.6f}</p>'
            old += '<ul>'+place_detail_html(current, COMMUNITY_FIELDS if current['kind']=='community' else BANK_FIELDS)+'</ul>'
        origin = escape(item.get('source_url',record['source_url']))
        terms = escape(item.get('permission_url',snapshot['permission_url']))
        name = escape(item['name'])
        source = notice_source[1] if notice_source else ('OpenStreetMap' if record['provider']=='osm' else '文件导入')
        address = escape(item['address'])
        lat,lon = item['latitude'],item['longitude']
        coordinates_label = '库内 WGS84 参考坐标' if notice_source else 'WGS84 参考坐标'
        fields = COMMUNITY_FIELDS if item['kind']=='community' else BANK_FIELDS
        extra = ''.join(f'<li>{label}：{escape(str(item[k]))}</li>' for k,label in fields.items() if item.get(k))
        duplicates = [] if notice_source or current else possible_place_matches(item, known_places)
        duplicate_details = ''
        if duplicates:
            suggestions = ''.join(
                f'<li>{escape(place["name"])} · {escape(place["address"])} · 相距约 {meters} 米'
                f'{ " · 地址一致" if same else ""}</li>' for place, meters, _, same in duplicates)
            duplicate_details = f'<h3>疑似重复</h3><ul>{suggestions}</ul><p>请核对是否是同一地点。</p>'
        preview = f'https://www.openstreetmap.org/?mlat={lat}&amp;mlon={lon}#map=17/{lat}/{lon}'
        action = f"""<button class="light" data-open="candidate-{record['id']}">查看详情</button>
        <dialog id="candidate-{record['id']}" aria-label="审核{name}"><form method="dialog"><button class="plain">关闭 ×</button></form>
        <h2>{name}</h2><p>{TYPES[item['kind']]} · {source}</p>{old}{duplicate_details}
        <h3>采集资料</h3><p>地址：{address}</p><ul>{extra}</ul>
        <p>来源编号 {escape(record['source_id'])}<br>{coordinates_label} {lon:.6f}, {lat:.6f}</p>
        <p><a target="_blank" rel="noreferrer" href="{preview}">在地图核对</a> · <a target="_blank" rel="noreferrer" href="{origin}">查看来源</a> · <a target="_blank" rel="noreferrer" href="{terms}">使用许可</a></p>
        <form method="post" action="/candidate">{hidden}<input type="hidden" name="candidate_id" value="{record['id']}">
        <label><input type="checkbox" name="permission_confirmed" value="yes" required> 已确认地点信息、来源及保存许可</label>
        <button name="decision" value="accept">{"确认更新" if current else "确认入库"}</button>
        <button formnovalidate name="decision" value="reject">驳回</button></form></dialog>"""
        comparison = '已有记录' if current else ('疑似重复' if duplicates else '待入库')
        output.append((f'<strong>{name}</strong>',TYPES[item['kind']],source,comparison,action))
    if job:
        heading = f'任务 #{escape(job)} · 待审核 {len(rows)} 条'
        reset = '<p><a href="/?view=candidates">查看所有待审核候选</a></p>'
    else:
        heading = f'待审核共 {len(rows)} 条'
        reset = ''
    return (f'<section class="surface"><h2>{heading}</h2>'+reset+search_bar(filters)
            + table(['地点名称','类型','来源','比对结果','审核'],output)+nav+'</section>')


def jobs_panel(db, hidden, filters, overview=False):
    jobs = db.execute("""SELECT j.*, p.name AS area FROM collection_jobs j
                         LEFT JOIN places p ON p.id=j.target_community_id ORDER BY j.id DESC""").fetchall()
    state_filter = filters.get('job_state','')
    if not overview and state_filter:
        selected_jobs = [j for j in jobs if j['status']==state_filter]
    else:
        selected_jobs = jobs
    batch, nav = (jobs[:5],'') if overview else paginate(selected_jobs,filters)
    output = []
    pending_by_job = dict(db.execute("""SELECT job_id, COUNT(*) FROM collection_candidates
        WHERE status='pending' GROUP BY job_id"""))
    state = {'pending':'排队中','running':'执行中','success':'成功','failed':'失败'}
    latest = {}
    for job in jobs:
        if job['provider']=='osm':
            latest.setdefault(job['target_community_id'],job['status'])
    for job in batch:
        osm = job['provider']=='osm'
        area = escape(job['area'] or '校园全域') if osm else ('本机文件' if job['source_type']=='local_json' else '上传文件')
        if job['provider'] in COMMUNITY_NOTICE_SOURCES:
            area = COMMUNITY_NOTICE_SOURCES[job['provider']][1]
        status = job['status']
        label = state[status]
        if '504' in (job['error'] or ''):
            label = '服务超时'
        action = ''
        if status=='failed':
            if osm and latest[job['target_community_id']]=='success':
                action = '后续已成功'
            elif osm or job['source_type']=='local_json':
                action = f'<form action="/retry" method="post">{hidden}<input type="hidden" name="job_id" value="{job["id"]}"><button class="light">重新采集</button></form>'
            else:
                action = '请重新上传'
        pending_count = pending_by_job.get(job['id'], 0)
        if pending_count:
            action = f'<a href="/?view=candidates&amp;job_id={job["id"]}">审核本批 {pending_count} 条</a>'
        detail = (f'<details><summary>{area}</summary><small>任务 #{job["id"]} · {"定时" if job["trigger"]=="scheduled" else "手动"}'
                  f'<br>结束 {local_time(job["finished_at"])}<br>{escape(job["error"] or "")}</small></details>')
        output.append((detail,local_time(job['started_at']),f'<span class="tag {status}">{label}</span>',job['candidate_count'],action or '—'))
    more = '<a href="/?view=jobs">全部任务 →</a>' if overview else '<a href="/?view=jobs">刷新记录</a>'
    if not overview:
        options = ''.join(f'<option value="{k}"{" selected" if state_filter==k else ""}>{v}</option>' for k,v in state.items())
        more = (f'<form class="bar" action="/"><input type="hidden" name="view" value="jobs">'
                f'<select name="job_state" aria-label="任务状态"><option value="">所有状态</option>{options}</select>'
                '<button class="light">筛选任务</button><a href="/?view=jobs">重置</a></form>')
    return (f'<section class="surface"><div class="row"><h2>最近采集</h2>{more}</div>'
            +table(['区域 / 来源','开始时间（北京）','状态','新候选','操作'],output)+nav+'</section>')


def dashboard(db, hidden, filters, inventory):
    counts = [sum(inventory.values())]
    for name in ('collection_candidates','corrections','facility_feedback'):
        counts.append(db.execute(f"SELECT COUNT(*) FROM {name} WHERE status='pending'").fetchone()[0])
    cards = ''.join(f'<a class="metric" href="/?view={key}">{icon(symbol)}<span>{label}</span><strong>{n}</strong>{icon("arrow")}</a>'
                    for (key,label,symbol),n in zip([('places','收录地点','pin'),('candidates','待审核候选','layers'),
                    ('reviews','待审纠错','edit'),('inbox','待处理反馈','chat')],counts))
    bars = ''.join(f'<div class="bar-row">{title}<meter min="0" max="{max(1,counts[0])}" value="{inventory.get(k,0)}"></meter><b>{inventory.get(k,0)}</b></div>' for k,title in TYPES.items())
    top = ''.join(f'<li>{escape(x["name"])}<b>{x["score"]} 分</b></li>' for x in priority_due_regions(db)[:3])
    return (f'<div class="metrics">{cards}</div><div class="split"><section class="surface"><h2>地点构成</h2>{bars}</section>'
            f'<section class="surface"><div class="row"><h2>核验优先级</h2><a href="/?view=queue">查看队列 →</a></div><ol class="rank">{top}</ol></section></div>'
            +'<p><a href="/?view=statistics">查看小区网点覆盖统计 →</a></p>'+jobs_panel(db,hidden,filters,True))


def statistics_panel(db, communities, filters=None):
    filters = filters or {}
    kind = filters.get('kind', 'all')
    labels = {'all': '银行或 ATM', 'bank': '银行', 'atm': 'ATM'}
    facilities = list(db.execute("SELECT kind, longitude, latitude FROM places WHERE kind IN ('bank','atm')"))
    points = [p for p in facilities if kind == 'all' or p['kind'] == kind]
    ranking = []
    for home in communities:
        center = (home['longitude'], home['latitude'])
        distances = sorted(distance_m(center, (p['longitude'], p['latitude'])) for p in points)
        ranking.append((home, distances[0] if distances else float('inf'),
                        sum(d <= 3000 for d in distances)))
    total = len(ranking)
    if not total:
        return '<p>尚未收录小区。</p>'
    coverage = {r: sum(d <= r for _, d, _ in ranking) for r in (500, 1000, 2000, 3000)}
    hits = coverage[1000]
    percent = hits * 100 / total
    tabs = ''.join(
        f'<a href="/?view=statistics&amp;kind={key}" aria-current="{str(key==kind).lower()}">{label}</a>'
        for key, label in [('all','全部'), ('bank','银行'), ('atm','ATM')])
    chart = ''.join(
        f'<li><span>{r//1000 if r>=1000 else r} {"公里" if r>=1000 else "米"}</span>'
        f'<i><b style="width:{100*n/total:.3f}%"></b></i><strong>{n} 个</strong></li>'
        for r,n in coverage.items())
    nearest = filters.get('sort') == 'nearest'
    ranking.sort(key=lambda item: (item[1] if nearest else -item[1], item[0]['name']))
    query = dict(view='statistics', kind=kind, page=filters.get('page','1'),
                 sort='nearest' if nearest else 'farthest')
    offset, nav = pager(query, 3000, '', 'page', total, 6, 'breakdown')
    rows = []
    for home, distance, count in ranking[offset:offset+6]:
        proximity = ('范围内未收录' if not count else '共用参考点' if distance == 0 else
                     f'约 {distance/1000:.2f} 公里' if distance >= 1000 else f'约 {max(1,round(distance))} 米')
        url = f'/?community={home["id"]}&amp;radius=3000&amp;kind={kind}'
        rows.append(f'<a href="{url}"><strong>{escape(home["name"])}</strong><span>{proximity}</span>'
                    f'<span><i><b style="width:{100*count/max(1,len(points)):.3f}%"></b></i>{count} 处</span>'
                    f'{icon("arrow")}</a>')
    other = 'farthest' if nearest else 'nearest'
    action = '较远优先' if nearest else '较近优先'
    banks = sum(p['kind']=='bank' for p in facilities)
    scope = {'all': f'{banks} 家银行、{len(facilities)-banks} 台 ATM',
             'bank': f'{banks} 家银行', 'atm': f'{len(facilities)-banks} 台 ATM'}[kind]
    panel = f"""
    <div class="reach">
      <div class="reach-tools"><span>已收录 {total} 个小区 · {scope}</span>
      <div role="group" aria-label="网点类型">{tabs}</div></div>
      <div class="reach-grid">
        <section class="reach-summary">
          <div class="reach-ring" style="--share:{percent:.4f}%"><strong>{percent:.0f}%</strong></div>
          <div><h2>1 公里内有{labels[kind]}</h2>
          <p><b>{hits}</b> / {total} 个小区</p></div>
        </section>
        <section class="surface"><h2>不同半径内有网点的小区数</h2><ul>{chart}</ul></section>
      </div>
      <p class="reach-note">按参考坐标计算直线距离，每个半径内同一小区只计一次。仅统计已收录网点，共用参考点不代表实际距离为零。</p>
      <section class="surface" id="breakdown">
        <div class="reach-tools"><h2>小区周边 3 公里</h2>
        <a href="/?view=statistics&amp;kind={kind}&amp;sort={other}#breakdown">{action} ⇅</a></div>
        <div class="reach-list"><div><span>小区名称</span><span>最近网点距离</span><span>网点数量</span></div>
        {''.join(rows)}</div>{nav}
      </section>
    </div>"""
    prices = [numeric_home_value(community['avg_price'], 'avg_price') for community in communities]
    known_prices = [price for price in prices if price is not None and price > 0]
    price_bars = ''
    if known_prices:
        bands = [('低于 3 万', 0, 30000), ('3 万至不足 5 万', 30000, 50000),
                 ('5 万至不足 7 万', 50000, 70000), ('7 万及以上', 70000, float('inf'))]
        for label, lower, upper in bands:
            count = sum(lower <= value < upper for value in known_prices)
            price_bars += (f'<li><strong>{label}</strong><meter max="{len(known_prices)}" value="{count}" '
                           f'aria-label="{label}元每平方米共 {count} 个小区"></meter><span>{count} 个</span></li>')
    if price_bars:
        panel += ('<section class="surface"><h2>小区均价分布</h2>'
                  f'<p>统计 {len(prices)} 个小区中有可比均价的 {len(known_prices)} 个，单位为元/㎡。</p>'
                  f'<ul class="statistics-bars">{price_bars}</ul></section>')
    return panel


def queue_panel(db, hidden, filters):
    batch, nav = paginate(priority_due_regions(db),filters)
    rows = []
    for x in batch:
        action = f'<form method="post" action="/collect-region">{hidden}<input type="hidden" name="target_id" value="{x["id"]}"><button class="light">采集周边 1 公里</button></form>'
        status = '<span class="tag">已到期</span>' if x['due'] else '未到期'
        rows.append((f'<strong>{escape(x["name"])}</strong>',x['searches'],x['unverified'],x['feedback'],x['score'],status+f'<br><small>间隔 {x["interval"]//60} 小时</small>',action))
    return (f'<section class="surface"><div class="row"><h2>优先核验队列</h2><form method="post" action="/collect-priority">{hidden}<button>采集优先到期区域</button></form></div>'
            '<details><summary>排序与采集规则</summary>优先分 = 查询次数 × 2 + 待核对设施 + 待处理反馈 × 5。按热度缩短间隔。仅保留校园 3 公里内候选，至少间隔 5 分钟。自动任务每小时最多一项，积压达 60 条暂停。</details>'
            +table(['小区名称','查询','待核对','反馈','优先分','状态','操作'],rows)+nav+'</section>')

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


def home_directory(db, communities, filters, radius):
    results = [row for row in communities if home_matches(row, filters) and matches(row, filters)]
    batch, navigation = paginate(results, filters, 'home_page')
    checks = latest_verifications(db)
    query = escape(filters.get('q', ''))
    fields = [('year_min', '最早建成年份'), ('year_max', '最晚建成年份'),
              ('price_min', '最低均价（元/㎡）'), ('price_max', '最高均价（元/㎡）')]
    advanced = any(filters.get(key) for key, _ in fields)
    inputs = ''.join(
        f'<label>{label}<input type="number" min="1" max="9999999" name="{key}" '
        f'value="{escape(filters.get(key, ""))}" placeholder="不限"></label>'
        for key, label in fields)
    options = ''.join(
        f'<option value="{r}"{" selected" if r == radius else ""}>{r//1000 if r>=1000 else r} '
        f'{"公里" if r>=1000 else "米"}内</option>' for r in RADII)
    reset = '<a href="/?view=homes">清除筛选</a>' if query or advanced or radius != 3000 else ''
    entries = []
    for row in batch:
        places = nearby_banks(db, row['id'], radius)
        banks = sum(place['kind'] == 'bank' for place in places)
        nearest = distance_label(places[0]['distance_m']) if places else '范围内未收录'
        address = row['address'].split('；坐标')[0]
        if address in ('', '未知', '未知（待核对）'):
            address = '深圳市龙岗区 · 详细地址待核实'
        address = escape(address.replace('深圳市龙岗区', '', 1).strip(' ·') or address)
        name = escape(row['name'])
        url = f'/?community={row["id"]}&amp;radius={radius}&amp;kind=all'
        entries.append(f"""
        <li class="directory-row">
          <div class="home-id"><span>{icon('building')}</span>
            <div><button data-open="home-{row['id']}">{name}</button><p>{address}</p></div>
          </div>
          <span class="home-count"><b>{banks}</b> 家<span>银行</span></span>
          <span class="home-count"><b>{len(places)-banks}</b> 台<span> ATM</span></span>
          <span class="home-distance"><span>最近网点 </span>{nearest}</span>
          <div class="home-actions">
            <button data-open="home-{row['id']}" aria-label="查看{name}资料">小区资料</button>
            <a href="{url}" aria-label="查看{name}周边的银行和 ATM">看周边 {icon('arrow')}</a>
          </div>
          <dialog id="home-{row['id']}" aria-labelledby="home-title-{row['id']}">
            <form method="dialog"><button class="plain">关闭 ×</button></form>
            <h2 id="home-title-{row['id']}">{name}</h2><p>{escape(row['address'])}</p>
            <ul>{place_detail_html(row, COMMUNITY_FIELDS, known_only=True)}</ul>
            {verification_evidence(checks.get(row['id']))}
            <a href="{url}">查看周边银行和 ATM {icon('arrow')}</a>
          </dialog>
        </li>""")
    listing = ('<div class="directory-row directory-labels"><span>小区名称与位置</span>'
               '<span>银行</span><span>ATM</span><span>最近网点</span><span>操作</span></div>'
               '<ul>' + ''.join(entries) + '</ul>') if entries else (
               '<div class="home-empty"><h3>没有找到符合条件的小区</h3>'
               '<p>试试更短的名称，或清除筛选条件。</p><a href="/?view=homes">查看全部小区</a></div>')
    return f"""
    <div class="directory">
      <form class="directory-search" action="/" role="search">
        <input type="hidden" name="view" value="homes">
        <label>{icon('search')}<input type="search" name="q" aria-label="小区名称" value="{query}"
            maxlength="60" placeholder="输入小区名称，如中海康城"></label>
        <select aria-label="周边范围" name="radius">{options}</select>
        <button>搜索小区</button>
        <details {'open' if advanced else ''}><summary>{icon('tune')} 更多筛选</summary>
          <div>{inputs}<button>应用筛选</button></div>
          <small>仅匹配有建成年份或均价资料的小区，缺失值不计为零。</small>
        </details>
      </form>
      <div class="directory-summary"><strong>共 {len(results)} 个小区</strong>{reset}
        <span>按直线距离统计已收录网点</span></div>
      <div class="directory-list">{listing}{navigation}</div>
    </div>"""


def pilot_page(db, token, radius, notice, is_admin, filters, map_config=None):
    communities = db.execute("SELECT * FROM places WHERE kind = 'community' ORDER BY name, id").fetchall()
    if not communities:
        return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><p>数据库里还没有小区记录。</p></html>'
    inventory = {row['kind']: row['total'] for row in db.execute(
        'SELECT kind, COUNT(*) AS total FROM places GROUP BY kind')}
    community = next((row for row in communities if str(row['id']) == filters['community']), communities[0])
    kind = filters['kind']
    options = ''.join(f'<option value="{r}"{" selected" if r == radius else ""}>{r} 米</option>' for r in RADII)
    community_options = ''.join(
        f'<option value="{row["id"]}"{" selected" if row["id"] == community["id"] else ""}>{escape(row["name"])}</option>'
        for row in communities
    )
    kind_options = ''.join(f'<option value="{key}"{" selected" if key == kind else ""}>{label}</option>'
                           for key, label in PLACE_TYPES.items())
    view = filters.get('view','explore')
    if view in ADMIN and not is_admin:
        view = 'signin'
    if notice == NOTICES['signed-in'] and not is_admin:
        notice = '登录状态未保存，请允许本站使用 Cookie 后重新登录。'
    if view == 'signin' and is_admin:
        view = 'dashboard'
    filters = dict(filters,view=view,community=str(community['id']),radius=radius)
    hidden = form_fields(token,radius,{k:v for k,v in filters.items() if k!='radius' and v})
    def render(content):
        return shell(view, content, notice, is_admin, hidden, filters)
    if view == 'signin':
        return render(f"""<section class="surface auth">{icon('shield')}<h2>管理员登录</h2>
            <p>登录后可审核地点、处理反馈和管理采集任务。</p>
            <form method="post" action="/login">{hidden}
            <label>管理员口令<input type="password" name="code" required maxlength="64" autocomplete="current-password" placeholder="请输入管理员口令"></label>
            <button>登录管理工作台 {icon('arrow')}</button></form>
            <small>线上评审口令见提交材料。本机运行请查看启动窗口。</small></section>""")
    if view == 'dashboard':
        return render(dashboard(db,hidden,filters,inventory))
    if view == 'queue':
        return render(queue_panel(db,hidden,filters))
    if view == 'jobs':
        auto = '已开启' if os.environ.get('LJ_OSM_AUTO')=='1' else '未开启'
        tools = f"""<section class="surface"><div class="row"><h2>校园周边采集</h2>
            <form action="/collect-osm" method="post">{hidden}<button>采集学校周边 3 公里</button></form></div>
            <p>自动采集{auto} · 间隔至少 5 分钟 · 新地点需在候选审核页确认。</p>
            <details><summary>数据来源与运行规则</summary>来源为 <a href="https://www.openstreetmap.org/copyright">OpenStreetMap / ODbL</a>。
            采集由部署配置选择 Overpass 服务。定时任务超时后，下一个采集时段优先补采一次。平台休眠期间可能暂停。高德实时结果不入库。</details>
            <details><summary>从 JSON 文件导入</summary>{import_panel(hidden)}</details></section>"""
        return render(tools + jobs_panel(db,hidden,filters))
    if view == 'candidates':
        return render(collection_panel(db,hidden,filters,radius))
    if view == 'reviews':
        return render('<section class="surface history"><h2>地址纠错</h2>'+correction_history(db,hidden,True,filters)+'</section>')
    if view == 'inbox':
        return render(facility_feedback_panel(db,hidden,community,True,filters))
    if view == 'feedback':
        fields = form_fields(token, radius, {'view':'feedback', 'kind':kind, 'feedback_kind':'missing'})
        return render(f"""<div class="feedback-layout">
          <section class="surface compose" id="facility-feedback">
            <h2>{icon('pin')} 补充银行或 ATM</h2>
            <form action="/facility-feedback" method="post">{fields}
              <label>所在小区<select name="community" aria-label="所在小区">{community_options}</select></label>
              <label>网点线索<textarea name="description" required maxlength="200" placeholder="请填写网点名称和位置，例如路口、楼栋或附近地标"></textarea></label>
              <div class="clue-meta"><small>请勿填写个人联系方式</small><output>0 / 200</output></div>
              <div class="row"><small>管理员核实后更新地图</small><button>提交线索 {icon('arrow')}</button></div>
            </form>
            <a class="edit-place" href="/?community={community['id']}&amp;radius={radius}">
              {icon('edit')}<span><strong>纠正地址或报告停业</strong><small>在附近网点中选择「详情」</small></span>{icon('arrow')}
            </a>
          </section>
          <div class="updates">{facility_feedback_panel(db,hidden,community,False,filters)}
          <section class="surface activity history"><h2>{icon('edit')} 地址纠错</h2>{correction_history(db,hidden,False,filters)}</section></div></div>""")
    if view == 'places':
        place_options = ''.join(
            f'<option value="{p["id"]}">{escape(p["name"])} · 版本 {p["version"]}</option>'
            for p in db.execute('SELECT id, name, version FROM places ORDER BY id'))
        verification_panel = (f'<section class="surface" id="verify-panel"><h2>资料核验记录</h2>'
            '<p>只记录你亲自核对过的证据。资料核对不代表设备当前可用或访客可进入；地点版本变化后重新标为未核验。</p>'
            f'<form method="post" action="/verify">{hidden}'
            f'<label>地点<select name="place_id">{place_options}</select></label>'
            '<label>核对结果<select name="result"><option value="needs_field_check">仍需现场核实</option><option value="source_checked">公开资料已核对</option></select></label>'
            '<label>证据链接<input name="evidence_url" type="url" maxlength="500" placeholder="https://…" required></label>'
            '<label>核验说明<textarea name="note" maxlength="300" required placeholder="说明核对了什么，仍有哪些未知项"></textarea></label>'
            '<button>保存核验记录</button></form></section>')
        matches_list = [r for r in db.execute('SELECT * FROM places ORDER BY kind,name,id') if matches(r,filters)]
        batch,nav = paginate(matches_list,filters)
        checks = latest_verifications(db)
        data = []
        for place in batch:
            check = checks.get(place['id'])
            details = place_detail_html(place, COMMUNITY_FIELDS if place['kind']=='community' else BANK_FIELDS)
            data.append((f'<details><summary>{escape(place["name"])}</summary>{escape(place["address"])}<ul>{details}</ul>{verification_evidence(check)}</details>',
                         TYPES[place['kind']],place['version'],verification_state(place,check),
                         f'<button class="light" data-verify="{place["id"]}">核验资料</button>'))
        return render(f'<section class="surface"><h2>收录地点 · {len(matches_list)}</h2>'+search_bar(filters)
                      +table(['地点与资料','类型','版本','核验状态','操作'],data)+nav+'</section>'
                      +'<dialog id="verify"><form method="dialog"><button class="plain">关闭 ×</button></form>'+verification_panel+'</dialog>')
    if view == 'statistics':
        return render(statistics_panel(db, communities, filters))
    if view == 'homes':
        return render(home_directory(db, communities, filters, radius))
    nearby_homes = [row for row in communities if row['id'] != community['id'] and distance_m((community['longitude'],community['latitude']),(row['longitude'],row['latitude'])) <= radius]
    rows = [row for row in nearby_banks(db, community['id'], radius) if kind == 'all' or row['kind'] == kind]
    order=filters.get('sort','distance')
    if order=='name': rows.sort(key=lambda r:(r['name'],r['id']))
    elif order=='farthest': rows.sort(key=lambda r:(-r['distance_m'],r['id']))
    offset, bank_nav=pager(filters,radius,community['id'],'bank_page',len(rows),10,'saved-places')
    page_rows=rows[offset:offset+10]

    sort_options=''.join(f'<option value="{value}"{" selected" if value==order else ""}>{label}</option>' for value,label in (('distance','距离从近到远'),('farthest','距离从远到近'),('name','名称排序')))
    counts = {place_kind: sum(row['kind'] == place_kind for row in rows) for place_kind in ('bank', 'atm')}

    checks = latest_verifications(db)
    references = {row['place_id']: row for row in db.execute(
        'SELECT place_id, source_id, source_url FROM place_imports'
    )} if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='place_imports'").fetchone() else {}
    school_row = db.execute('SELECT school_longitude, school_latitude FROM place_imports LIMIT 1').fetchone() if references else None
    school = [school_row['school_longitude'], school_row['school_latitude']] if school_row else None
    results = ''.join(
        f'<li class="place-result" id="place-{row["id"]}" tabindex="-1">'
        f'<button class="locate-place" type="button" aria-label="定位 {escape(row["name"])}"><span class="num {row["kind"]}">{number}</span>'
        f'<span class="place-title"><strong>{escape(row["name"])}</strong><span>{escape(row["address"])}</span></span>'
        f'<span class="place-distance">{distance_label(row["distance_m"])}</span></button>'
        f'<button class="more" data-open="detail-{row["id"]}" aria-label="查看{escape(row["name"])}详情">详情</button>'
        f'<dialog id="detail-{row["id"]}"><form method="dialog"><button class="plain">关闭 ×</button></form>'
        f'<h2>{escape(row["name"])}</h2><p>{escape(row["address"])}</p>'
        f'<div class="place-meta"><span class="badge {row["kind"]}-badge">{"ATM" if row["kind"] == "atm" else "银行网点"}</span>'
        f'<span class="badge">版本 {row["version"]}</span></div>'
        f'<p class="verification-state">{verification_state(row, checks.get(row["id"]))}</p>'
        + f'<details class="service-info" open><summary>网点服务资料</summary><ul>{place_detail_html(row, BANK_FIELDS)}</ul></details>'
        + f'<details><summary>查看来源与核验状态</summary>{verification_evidence(checks.get(row["id"]))}{place_sources(references.get(row["id"]))}</details>'
        + community_links(db, row)
        + f'<details><summary>提交地址纠错</summary><form method="post" action="/correction">{hidden}'
        f'<input type="hidden" name="place_id" value="{row["id"]}">'
        '<label>建议地址 <input name="address" maxlength="100" required></label> '
        '<label>依据 <input name="reason" maxlength="200" required></label> '
        '<button>提交纠错</button></form></details>'
        + f'<details><summary>报告疑似停业</summary><form method="post" action="/facility-feedback">{hidden}'
        f'<input type="hidden" name="place_id" value="{row["id"]}"><input type="hidden" name="feedback_kind" value="closure">'
        '<label>停业依据<input name="description" maxlength="200" required></label><button>提交停业反馈</button></form></details></dialog></li>'
        for number, row in enumerate(page_rows, 1)
    )
    total = inventory.get('bank',0)+inventory.get('atm',0)
    return render(f"""<div class="atlas">
    <div class="finder">
    <div class="find-top"><h1>附近的银行与 ATM</h1><button class="text-btn" data-open="about">{icon('info')} 查询说明</button></div>
    <form class="filters" action="/" method="get">
      <label>{icon("pin")}<select name="community" aria-label="所在小区">{community_options}</select></label>
      <button aria-label="查已入库地点" title="查已入库地点">{icon("search")}</button>
      <div class="tune"><select aria-label="范围" name="radius">{options}</select><select aria-label="设施" name="kind">{kind_options}</select><select aria-label="排序" name="sort">{sort_options}</select></div>
    </form>
    <dialog id="community-info"><form method="dialog"><button class="plain">关闭 ×</button></form>
      <h2>{escape(community['name'])}</h2><p>{escape(community["address"])}</p><ul>{place_detail_html(community, COMMUNITY_FIELDS)}</ul><p>{verification_state(community, checks.get(community["id"]))}</p>{verification_evidence(checks.get(community["id"]))}{place_sources(references.get(community["id"]))}</dialog>
    <div class="modes"><div class="mode-tabs"><button id="saved-mode" aria-pressed="true">附近网点</button><button id="live-mode" aria-pressed="false" disabled title="需在线地图">高德实时</button></div>
    <button id="mobile-switch" type="button">查看地图</button></div>
    <section class="saved-places" id="saved-places">
    <div class="caption"><span>当前结果 · {len(rows)} 处</span><span>直线距离</span></div>
    {('<ul class="results-list">' + results + '</ul>') if results else '<div class="empty"><strong>附近没有匹配的网点</strong><p>试试扩大范围或切换设施类型。</p></div>'}
    {bank_nav}</section>
    <section id="amap-live-results" hidden><div id="live-slot"></div><div class="caption"><span id="amap-live-count"></span><span>仅临时展示</span></div>
      <div id="amap-live-pager" hidden><button type="button" id="amap-prev-page">上一页</button><span id="amap-page-label"></span><button type="button" id="amap-next-page">下一页</button></div>
    </section>
    <div class="finder-foot"><button data-open="community-info" class="text-btn">{icon("grid")} 所选小区资料</button><span>共收录 {total} 处网点</span></div>
    </div>
    <section class="canvas" aria-label="周边地图">
    <div class="map-shell">{map_widget(community,page_rows,radius,map_config,location_diagram(community,page_rows,radius),school,nearby_homes)}</div>
    <div class="legend"><span>所选小区</span><span>银行</span><span>ATM</span></div>
    <button id="back-list">返回列表</button></section></div>
    <dialog id="about"><form method="dialog"><button class="plain">关闭 ×</button></form>
    <h2>查询说明</h2><p>选择小区或调整筛选条件后自动查询。点网点名称定位，点详情查看服务资料和提交纠错。</p>
    <p>附近网点按距小区代表点的直线距离筛选。高德实时搜索以学校周边 3 公里为范围。学校参考点（WGS84 114.210700, 22.687940）不代表校门。</p>
    <footer>试点库现有 {inventory.get('community', 0)} 个小区、{inventory.get('bank', 0)} 家银行、{inventory.get('atm', 0)} 台 ATM；尚未覆盖周边全部地点。地图银行标记与当前页同步。
    <br>港中大（深圳）银行及 ATM 以园区代表点定位，入口与开放情况待确认。坐标 © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors（ODbL）</a></footer></dialog>""")


class LocalDemoServer(ThreadingHTTPServer):
    # Let active handlers finish before start_server closes the shared database.
    daemon_threads = False
    request_queue_size = 24

    def __init__(self, address, handler):
        self.app_lock = Lock()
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

    def run_collection_jobs(self):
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

    def send_page(self, radius=1000, searched=False, notice='', status=200, filters=None):
        if self.server.pilot and self.command == 'POST' and filters and getattr(self,'browser_form',False):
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
        content = (pilot_page(self.server.db, self.server.token, radius, notice, self.is_admin(), filters or pilot_filters({}), self.server.map_config) if self.server.pilot

                   else page(self.server.db, self.server.token, radius, searched, notice))
        body = content.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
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
        if not self.valid_host() or self.path not in paths:
            self.send_error(404)
            return
        if self.server.public_mode:
            # Public mode is operated behind an HTTPS reverse proxy.
            origins = self.headers.get_all('Origin', [])
            if len(origins) != 1 or origins[0].lower() not in self.allowed_origins():
                self.send_error(403)
                return
        admin_only = self.path in ('/import', '/verify', '/candidate', '/retry', '/collect-osm',
                                   '/facility-review', '/collect-region', '/collect-priority')
        if admin_only:
            with self.server.app_lock:
                if not self.is_admin():
                    self.send_error(403)
                    return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            max_length = MAX_IMPORT_BYTES * 3 + 4096 if self.path == '/import' else 4096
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
        with self.server.app_lock:
            if admin_only and not self.is_admin():
                self.send_error(403)
                return
            self.handle_form(fields)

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
                routes = {'/login':'signin','/review':'reviews','/logout':'signin','/candidate':'candidates',
                          '/verify':'places','/facility-feedback':'feedback','/facility-review':'inbox',
                          '/collect-priority':'queue','/import':'jobs','/collect-osm':'jobs','/retry':'jobs'}
                filters['view'] = routes.get(self.path,filters['view'])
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
                    raw_id = fields.get('place_id', [''])[0]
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


def start_server(pilot_db=None, open_browser=False, port=0, collection_file=None, interval_minutes=None, host='127.0.0.1'):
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
            server.osm_pool.shutdown(wait=True)


def main():
    parser = argparse.ArgumentParser(description='邻境本机教学演示')
    parser.add_argument('--open-browser', action='store_true', help='启动后打开默认浏览器')
    parser.add_argument('--pilot-db', type=Path, help='打开真实样本数据库，持久保存本机纠错')
    args = parser.parse_args()
    start_server(args.pilot_db, args.open_browser)


if __name__ == '__main__':
    main()
