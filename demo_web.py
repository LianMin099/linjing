"""本机网页演示。所有地点、审核和数据库都只用于教学。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import json
import math
import os
import re
import time
import secrets
from socketserver import TCPServer
import sqlite3
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

from map_config import load_config
from live_map import map_widget, proxy_response
from ui_assets import PILOT_CSS, CITY_ART, icon
from demo_workflow import seed_demo
from collection_jobs import (create_file_job, create_upload_job, ensure_tables,
                             review_candidate, run_due_jobs, run_job, enqueue_osm,
                             recover_osm, claim_osm, finish_osm, priority_due_regions, enqueue_priority_osm, schedule_due_osm)
from linjing_db import (connect, ensure_verification_table, ensure_query_interest_table,
                        latest_verifications, nearby_banks, nearby_communities, priority_queue,
                        record_query_interest, record_verification, review_correction,
                        submit_address_correction, ensure_place_details, BANK_FIELDS, COMMUNITY_FIELDS,
                        ensure_feedback_table, submit_facility_feedback, resolve_facility_feedback, distance_m)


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


def correction_history(db, hidden, can_review):
    records = []
    pending = 0
    for row in db.execute('''
        SELECT corrections.*, places.name FROM corrections
        JOIN places ON places.id = corrections.place_id ORDER BY corrections.id DESC
    '''):
        buttons = ''
        if row['status'] == 'pending':
            pending += 1
        if can_review and row['status'] == 'pending':
            buttons = (f'<form method="post" action="/review">{hidden}'
                       f'<input type="hidden" name="id" value="{row["id"]}">'
                       '<button name="decision" value="approve">审核通过</button> '
                       '<button class="secondary" name="decision" value="reject">驳回</button></form>')
        records.append(f'<li><strong>{STATUS[row["status"]]}</strong> · {escape(row["name"])}<br>'
                       f'<span>{escape(row["old_address"])} → {escape(row["proposed_address"])}</span><br>'
                       f'<small>依据：{escape(row["reason"])}</small>{buttons}</li>')
    history = '<ul>' + ''.join(records) + '</ul>' if records else '<p>还没有纠错记录。</p>'
    return f'<p>待审核：{pending} 条</p>' + history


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
    return {
        'bank_page': positive('bank_page','1'),
        'home_page': positive('home_page','1'),
        'sort': fields.get('sort',['distance'])[0] if fields.get('sort',['distance'])[0] in ('distance','name','farthest') else 'distance',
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
    pages=max(1,(total+size-1)//size)
    current=min(pages,max(1,int(filters.get(key,'1'))))
    def link(page,text):
        q=dict(filters,community=str(community),radius=radius);q[key]=str(page)
        return f'<a href="/?{escape(urlencode(q),quote=True)}#{anchor}">{text}</a>'
    nav=(f'<div class="list-pager">{link(current-1,"上一页") if current>1 else "上一页"}'
         f'<span>第 {current} / {pages} 页 · 共 {total} 条</span>{link(current+1,"下一页") if current<pages else "下一页"}</div>')
    return (current-1)*size, nav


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
            markers.append('<line x1="150" y1="150" x2="150" y2="128" stroke="#8871cd"/>')
            y -= 22
        color = '#8871cd' if row['kind'] == 'bank' else '#c99c5d'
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
        <circle cx="150" cy="150" r="122" fill="#eeebfa" stroke="#b7a4dc" stroke-dasharray="4 4"/><circle cx="150" cy="150" r="61" fill="none" stroke="#d6cbea" stroke-dasharray="3 4"/>
        <path d="M28 150h244 M150 28v244" stroke="#d6cbea"/>
        <text x="150" y="19">↑ 北</text>
        <circle cx="150" cy="150" r="7" fill="#7da58c"/>
        {''.join(markers)}
      </svg>
      <figcaption>中心绿点为小区，紫色为银行，金色为 ATM。虚线圆表示 {radius:,} 米查询范围。点编号可查看地点详情。位置来自样本参考坐标，图中不含道路。</figcaption>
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
    checked_at = escape(check['checked_at'])
    return f'<p class="verification-evidence">记录于 {checked_at} UTC · <a href="{url}" rel="noopener noreferrer">查看证据</a> · {note}</p>'


def verification_state(place, check):
    if check:
        if check['result'] == 'source_checked':
            return '资料来源已核对 · 现场情况仍待确认'
        return '待现场核验'
    if place['version'] > 1:
        return '未核验 · 请勿将本机修订当作真实结论'
    return '未核验'


def place_detail_html(place, fields):
    return ''.join(f'<li>{escape(label)}：{escape(place[key] or "未知")}</li>'
                   for key, label in fields.items())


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
    filters = filters or {}
    page_size = 30
    total = db.execute("SELECT COUNT(*) FROM collection_candidates WHERE status='pending'").fetchone()[0]
    pages = max(1, (total + page_size - 1) // page_size)
    current = min(pages, max(1, int(filters.get('candidate_page', '1'))))
    offset = (current - 1) * page_size
    def page_link(page, label):
        query = urlencode(dict(radius=radius, community=filters.get('community', ''),
                               kind=filters.get('kind', 'all'), candidate_page=page))
        return f'<a href="/?{escape(query, quote=True)}#collection-panel">{label}</a>'
    navigation = (f'<p>待审核共 {total} 条 · 第 {current} / {pages} 页 · 本页最多 {page_size} 条。 ' +
                  (page_link(current - 1, '上一页') if current > 1 else '上一页') + ' &nbsp; ' +
                  (page_link(current + 1, '下一页') if current < pages else '下一页') + '</p>')
    page_field = f'<input type="hidden" name="candidate_page" value="{current}">'
    jobs = db.execute('''SELECT j.*, p.name AS target_name FROM collection_jobs j
                         LEFT JOIN places p ON p.id=j.target_community_id ORDER BY j.id DESC LIMIT 15''').fetchall()
    candidates = db.execute('''SELECT c.*, j.source_type FROM collection_candidates c
        JOIN collection_jobs j ON j.id=c.job_id WHERE c.status='pending'
        ORDER BY c.id DESC LIMIT ? OFFSET ?''', (page_size, offset)).fetchall()
    state = {'pending': '待采集', 'running': '执行中', 'success': '成功', 'failed': '失败'}
    job_rows = ''.join(
        '<li><strong>任务 {} · {}</strong> · {} · 开始 {} · 结束 {} · 新候选 {}{}{}</li>'.format(
            job['id'], ('OSM 外部采集 · ' + escape(job['target_name'] or '校园全域')) if job['provider']=='osm' else '本机文件' if job['source_type'] == 'local_json' else '手动上传',
            state[job['status']] + (' · 定时触发' if job['trigger']=='scheduled' else ''), escape(job['started_at'] or '未开始'),
            escape(job['finished_at'] or '未结束'), job['candidate_count'],
            ' · 原因：' + escape(job['error']) if job['error'] else '',
            (f'<form method="post" action="/retry">{hidden}<input type="hidden" name="job_id" value="{job["id"]}"><button>重试</button></form>'
             if job['status'] == 'failed' and (job['source_type'] == 'local_json' or job['provider']=='osm') else ''))
        for job in jobs)
    candidate_rows = []
    for candidate in candidates:
        snapshot = json.loads(candidate['dataset_json'])
        item = snapshot['places'][0]
        source_url = item.get('source_url', candidate['source_url'])
        candidate_rows.append(
            f'<li><strong>{escape(item["name"])}</strong> · {escape(item["kind"])} · '
            f'{escape(item["address"])} · 来源编号 {escape(candidate["source_id"])} · '
            f'WGS84 参考坐标 {item["longitude"]:.6f}, {item["latitude"]:.6f} · '
            f'<a href="{escape(source_url, quote=True)}" rel="noopener noreferrer">来源</a> · '
            f'<a href="{escape(item.get("permission_url", snapshot["permission_url"]), quote=True)}" rel="noopener noreferrer">许可</a>'
            f'<form method="post" action="/candidate">{hidden}{page_field}'
            f'<input type="hidden" name="candidate_id" value="{candidate["id"]}">'
            '<label><input type="checkbox" name="permission_confirmed" value="yes">'
            '我已核对来源许可与地点信息，允许持久保存</label>'
            '<button name="decision" value="accept">确认入库或更新</button>'
            '<button name="decision" value="reject">驳回</button></form></li>')
    return ('<section class="surface" id="collection-panel"><h2>采集任务与候选审核</h2>'
            '<p>OSM 采集限定校园周边 3 公里，间隔至少 5 分钟，只暂存候选；高德实时结果不入库。'
            '来源：<a href="https://www.openstreetmap.org/copyright">OpenStreetMap / ODbL</a>；'
            '采集服务由部署配置选择，默认 <a href="https://overpass.private.coffee/">Private.coffee Overpass（含隐私政策）</a>，'
            '备用 <a href="https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances">VK Maps Overpass</a>。'
            '任务在后台运行，刷新页面可查看状态；确认许可、坐标及地点后再审核入库。</p>'
            f'<form method="post" action="/collect-osm">{hidden}<button>从 OSM 获取周边候选</button></form>'
            '<p>本机文件定时任务仍支持；自动区域采集需部署者启用，平台休眠期间不保证执行。</p>'
            '<h3>任务记录</h3><ol>' + (job_rows or '<li>暂无任务</li>') + '</ol>'
            '<h3>待审核候选</h3>' + navigation + f'<ol start="{offset + 1}">' + (''.join(candidate_rows) or '<li>暂无候选</li>') + '</ol>' + navigation + '</section>')




def facility_feedback_panel(db, hidden, community, is_admin):
    rows = db.execute("""SELECT f.*, c.name AS community_name, p.name AS place_name
        FROM facility_feedback f JOIN places c ON c.id=f.community_id
        LEFT JOIN places p ON p.id=f.place_id ORDER BY (f.status='pending') DESC,f.id DESC LIMIT 50""").fetchall()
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
    return (f'<section class="surface" id="facility-feedback"><h2>补充与停业反馈</h2>'
            f'<p>当前小区：{escape(community["name"])}。找不到网点？提交地点名称或位置线索；请勿填写个人联系方式。管理员核实前不新增或下架地点。</p>'
            f'<form method="post" action="/facility-feedback">{hidden}'
            '<input type="hidden" name="feedback_kind" value="missing">'
            '<label>缺少的银行或 ATM<textarea name="description" maxlength="200" required placeholder="网点名称、道路或附近地标"></textarea></label>'
            '<button>提交新增网点线索</button></form>'
            f'<h3>补充反馈 · 待处理 {pending} 条</h3><ol>' + (''.join(items) or '<li>暂无反馈</li>') + '</ol></section>')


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
    hidden = form_fields(token, radius, {'community': community['id'], 'kind': kind})
    nearby_homes = [row for row in communities if row['id'] != community['id'] and distance_m((community['longitude'],community['latitude']),(row['longitude'],row['latitude'])) <= radius]
    rows = [row for row in nearby_banks(db, community['id'], radius) if kind == 'all' or row['kind'] == kind]
    order=filters.get('sort','distance')
    if order=='name': rows.sort(key=lambda r:(r['name'],r['id']))
    elif order=='farthest': rows.sort(key=lambda r:(-r['distance_m'],r['id']))
    offset, bank_nav=pager(filters,radius,community['id'],'bank_page',len(rows),10,'saved-places')
    page_rows=rows[offset:offset+10]
    home_rows=[row for row in communities if home_matches(row,filters)]
    home_rows.sort(key=lambda row:(row["name"],row["id"]))
    home_offset, home_nav=pager(filters,radius,community['id'],'home_page',len(home_rows),10,'home-directory')
    homes=''.join(f'<li><strong>{escape(row["name"])}</strong><p>{escape(row["address"])}</p><ul>{place_detail_html(row,COMMUNITY_FIELDS)}</ul><a href="/?{escape(urlencode(dict(community=row["id"], radius=radius, kind=kind)),quote=True)}#query">查询此小区周边</a></li>' for row in home_rows[home_offset:home_offset+10])
    home_fields=''.join(f'<label>{label}<input type="number" min="1" max="9999999" name="{field}" value="{escape(filters.get(field,""),quote=True)}" placeholder="不限"></label>' for field,label in (('year_min','最早建成年代'),('year_max','最晚建成年代'),('price_min','最低均价（元/㎡）'),('price_max','最高均价（元/㎡）')))
    home_directory=(f'<section class="surface" id="home-directory"><h2>小区资料查询</h2><p>筛选已入库小区；仅比较明确的年份与元/㎡数值；年份或价格上下限颠倒时没有匹配。未知资料不计入数值筛选，价格不代表当前成交价。</p><form method="get" action="/#home-directory" class="home-filters"><input type="hidden" name="community" value="{community["id"]}"><input type="hidden" name="radius" value="{radius}"><input type="hidden" name="kind" value="{kind}">{home_fields}<button>筛选小区</button><a class="clear-filters" href="/?community={community["id"]}&amp;radius={radius}&amp;kind={kind}#home-directory">清除筛选</a></form>{home_nav}<ol class="home-results">{homes or "<li>没有符合筛选条件的小区；资料未知不等于零。</li>"}</ol>{home_nav}</section>')
    sort_options=''.join(f'<option value="{value}"{" selected" if value==order else ""}>{label}</option>' for value,label in (('distance','距离从近到远'),('farthest','距离从远到近'),('name','名称排序')))
    counts = {place_kind: sum(row['kind'] == place_kind for row in rows) for place_kind in ('bank', 'atm')}
    scale = max(1, *counts.values())
    chart = ''.join(
        f'<div class="stat-row"><span>{label}</span><div class="stat-track" role="img" '
        f'aria-label="{label} {counts[place_kind]} 条"><i class="stat-fill {place_kind}" '
        f'style="width:{counts[place_kind] / scale * 100:.0f}%"></i></div>'
        f'<strong>{counts[place_kind]}</strong></div>'
        for place_kind, label in (('bank', '银行网点'), ('atm', 'ATM'))
    )
    checks = latest_verifications(db)
    references = {row['place_id']: row for row in db.execute(
        'SELECT place_id, source_id, source_url FROM place_imports'
    )} if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='place_imports'").fetchone() else {}
    school_row = db.execute('SELECT school_longitude, school_latitude FROM place_imports LIMIT 1').fetchone() if references else None
    school = [school_row['school_longitude'], school_row['school_latitude']] if school_row else None
    results = ''.join(
        f'<li class="place-result" id="place-{row["id"]}" tabindex="-1">'
        f'<div class="place-head"><span class="place-symbol {row["kind"]}">{icon("bank")}</span>'
        f'<div class="place-title"><strong>{escape(row["name"])}</strong><div class="place-type">地点 {number:02d} · {"ATM 自助设备" if row["kind"] == "atm" else "银行服务网点"}</div></div>'
        f'<span class="place-distance">{distance_label(row["distance_m"])}<small>直线估算</small></span></div>'
        f'<p class="place-address">{escape(row["address"])}</p>'
        f'<div class="place-meta"><span class="badge {row["kind"]}-badge">{"ATM" if row["kind"] == "atm" else "银行网点"}</span>'
        f'<span class="badge">版本 {row["version"]}</span></div>'
        f'<p class="verification-state">{verification_state(row, checks.get(row["id"]))}</p>'
        + f'<details><summary>网点服务资料</summary><ul>{place_detail_html(row, BANK_FIELDS)}</ul></details>'
        + verification_evidence(checks.get(row['id']))
        + f'<details><summary>查看来源与核验状态</summary>{place_sources(references.get(row["id"]))}</details>'
        + community_links(db, row)
        + f'<details><summary>提交地址纠错</summary><form method="post" action="/correction">{hidden}'
        f'<input type="hidden" name="place_id" value="{row["id"]}">'
        '<label>建议地址 <input name="address" maxlength="100" required></label> '
        '<label>依据 <input name="reason" maxlength="200" required></label> '
        '<button>提交纠错</button></form></details>'
        + f'<details><summary>报告疑似停业</summary><form method="post" action="/facility-feedback">{hidden}'
        f'<input type="hidden" name="place_id" value="{row["id"]}"><input type="hidden" name="feedback_kind" value="closure">'
        '<label>停业依据<input name="description" maxlength="200" required></label><button>提交停业反馈</button></form></details></li>'
        for number, row in enumerate(page_rows, offset+1)
    )
    message = f'<p class="notice" role="status">{escape(notice)}</p>' if notice else ''
    if is_admin:
        admin_panel = (f'<p>当前身份：管理员</p><form method="post" action="/logout">{hidden}'
                       '<button>退出管理员模式</button></form>')
    else:
        admin_panel = (f'<p>当前身份：访客。可以提交纠错，审核需要管理员登录。</p>'
                       f'<form method="post" action="/login">{hidden}'
                       '<label>本次管理员口令 <input name="code" type="password" maxlength="64" required></label> '
                       '<button>管理员登录</button></form><small>线上评审请使用随提交材料提供的管理员口令；本机运行可查看启动窗口。</small>')
    verification_panel = ''
    priority_panel = ''
    if is_admin:
        queue = priority_due_regions(db)
        items = ''.join(f'<li><strong>{index}. {escape(item["name"])}</strong><span>查询请求 {item["searches"]} 次 · 周边待资料核对 {item["unverified"]} 处 · 待处理反馈 {item["feedback"]} · 优先分 {item["score"]} · 建议间隔 {item["interval"]//60} 小时 · {"已到期" if item["due"] else "未到期"}</span><form method="post" action="/collect-region">{hidden}<input type="hidden" name="target_id" value="{item["id"]}"><button>采集此小区 1 公里</button></form></li>'
                        for index, item in enumerate(queue, 1))
        priority_panel = '<section class="surface priority-panel"><h2>优先核验队列</h2><p>优先分 = 查询次数×2 + 待核对设施数 + 待处理反馈×5。管理员可选择优先区域发起 1 公里采集，仍仅保留学校 3 公里内候选，五分钟全局限频；建议间隔按反馈和热度缩短。手动采集与可选定期采集均不自动改地点；定期采集由部署者启用，每小时最多一项，待审核积压达60条暂停。</p>' + f'<form method="post" action="/collect-priority">{hidden}<button>按热点自动选择到期区域采集</button></form><ol>' + items + '</ol></section>'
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
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>邻境 · 真实样本查询</title>
<style>{PILOT_CSS}</style>
<aside class="sidebar"><a class="brand" href="/" aria-label="邻境首页"><span class="brand-mark">{icon('pin')}</span><span class="brand-text"><strong>邻境</strong><small>LINJING</small></span></a>
<p class="nav-label">功能导航</p><nav aria-label="页面导航"><a class="nav-link active" href="#query" aria-label="探索周边">{icon('compass')}<span class="nav-text">探索周边</span></a><a class="nav-link" href="#home-directory" aria-label="小区资料">{icon('grid')}<span class="nav-text">小区资料</span></a><a class="nav-link" href="#review" aria-label="纠错与反馈">{icon('edit')}<span class="nav-text">纠错与反馈</span></a><a class="nav-link" href="#admin" aria-label="管理工作台">{icon('shield')}<span class="nav-text">管理工作台</span></a></nav>
<div class="sidebar-note">{icon('pin')}<strong>从校园，走向周边</strong>深圳信息职业技术大学<br>周边 3 公里 · 试点探索</div></aside>
<div class="workspace"><header class="topbar"><div class="breadcrumb">邻境工作台 <b>／ &nbsp; 探索周边</b></div><div class="user-pill"><span class="avatar">{icon('shield') if is_admin else icon('grid')}</span>{'管理员模式' if is_admin else '访客模式'}</div></header>
<main><div class="page-heading"><div><h1>探索周边</h1><p>让身边的信息，更近一步。</p></div><span class="local-tag"><span class="status-dot"></span>本地试点 · 深圳龙岗</span></div>
<section class="hero"><div class="hero-copy"><div class="eyebrow">校园周边 · 银行与小区</div><h2>熟悉一座城，<br>从<em>身边的每一处</em>开始。</h2><p>发现小区附近的银行与 ATM，让每次出发都有据可依。</p><a class="hero-link" href="#query">探索我的周边 {icon('arrow')}</a></div>{CITY_ART}</section>
{message}
<section class="surface" id="query"><div class="query-header"><h2 class="section-label">{icon('search')} 发现附近</h2><span class="subtle-label">选择一个小区，开启周边探索</span></div>
<form class="filters" method="get" action="/"><label>所在小区<select name="community">{community_options}</select></label><label>探索范围<select name="radius">{options}</select></label><label>设施类型<select name="kind">{kind_options}</select></label><label>排序<select name="sort">{sort_options}</select></label><button>{icon('search')}查已入库地点</button></form><p class="query-help">试点样本按学校面历史参考点（WGS84 114.210700, 22.687940）选取，参考点不是校门；筛选距离按所选小区代表点计算。</p>{'<p class="query-help">想看更多地点？请在下方地图点击「查银行」或「查小区」。高德实时结果可翻页，仅临时显示。</p>' if map_config else ''}</section>
<section class="surface"><details><summary>所选小区资料 · {escape(community['name'])}</summary><p>{escape(community["address"])}</p><ul>{place_detail_html(community, COMMUNITY_FIELDS)}</ul><p class="verification-state">{verification_state(community, checks.get(community["id"]))}</p>{verification_evidence(checks.get(community["id"]))}{place_sources(references.get(community["id"]))}<p>资料来自对应地点来源；未知值不等于零，不代表实地核验。</p></details></section>
<section class="query-stats" aria-label="当前查询统计"><div><strong>当前结果 · {len(rows)} 处</strong><p>试点库现有 {inventory.get('community', 0)} 个小区、{inventory.get('bank', 0)} 家银行、{inventory.get('atm', 0)} 台 ATM；尚未覆盖周边全部地点。当前结果随小区、范围和类型筛选变化。</p></div><div class="stat-bars">{chart}</div></section>
<div class="query-layout"><div class="map-panel"><div class="panel-heading"><h3 class="section-label">{icon('compass')} 周边分布</h3><small>{"高德地图 · 参考点" if map_config else "相对位置示意"}</small></div><div class="map-shell"><span class="map-label">{escape(community['name'])} · {radius:,} m</span>{map_widget(community, page_rows, radius, map_config, location_diagram(community, page_rows, radius), school, nearby_homes)}</div><div class="map-legend"><span><i class="legend-dot" style="background:#7da58c"></i>所选小区</span><span><i class="legend-dot" style="background:#8871cd"></i>银行网点</span><span><i class="legend-dot" style="background:#c99c5d"></i>ATM</span></div></div>
<section id="amap-live-results" hidden><h3>高德实时结果 <span id="amap-live-count" class="count"></span></h3><p>学校周边 3 公里 · 仅本次搜索显示的候选</p><div id="amap-live-pager" hidden><button type="button" id="amap-prev-page">上一页</button><span id="amap-page-label"></span><button type="button" id="amap-next-page">下一页</button></div></section></div><section class="saved-places" id="saved-places" aria-label="已入库地点"><div class="panel-heading"><h3>已入库样本 <span class="count">{len(rows):02d}</span></h3><small>地图银行标记与当前页同步；统计覆盖全部匹配结果</small></div>{bank_nav}
{('<ul class="results-list">' + results + '</ul>') if results else '<div class="empty">' + icon('search') + '<strong>附近还没有匹配的样本</strong><p>试试扩大探索范围，或选择其他设施类型。</p></div>'}
{bank_nav}</section><div class="query-footnote"><p>中信银行网点和中国银行 ATM 分别使用港中大（深圳）下园、上园的区域代表点。距离为估算，具体入口和开放情况待核实；位置示意图不含道路。</p><p>坐标数据 © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors（ODbL）</a></p></div>
{home_directory}
<section class="surface" id="review"><div class="review-heading"><div><h2 class="section-label">{icon('edit')} 一起，让信息更准确</h2><p>发现地址有误？在地点卡片中提交纠错，审核结果会显示在这里。</p></div>{'<a class="hero-link" href="#import-panel">导入地点 →</a>' if is_admin else ''}</div><div class="review-body"><div class="admin-box" id="admin"><h3>管理工作台</h3>{admin_panel}</div><div class="history-box"><h3>反馈动态</h3>{correction_history(db, hidden, can_review=is_admin)}</div></div></section>{import_panel(hidden) if is_admin else ''}
{facility_feedback_panel(db, hidden, community, is_admin)}
{verification_panel}
{collection_panel(db, hidden, dict(filters, community=str(community['id'])), radius) if is_admin else ''}
{priority_panel}
<footer class="footer"><span>邻境 LINJING · 发现身边，连接生活</span><span>校园周边试点 · 审核与更新记录保存在数据库</span></footer></main></div></html>'''


class LocalDemoServer(HTTPServer):
    def server_bind(self):
        # A loopback-only demo does not need to resolve the Windows computer name.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def service_actions(self):
        if not self.pilot:
            return
        run_due_jobs(self.db)
        # Network I/O is in one background worker; SQLite writes stay on server thread.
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
            self.health(head=True)
        else:
            self.send_error(405)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/healthz':
            self.health()
            return
        if not self.valid_host():
            self.send_error(404)
            return
        if path.startswith('/_AMapService/'):
            self.serve_map_proxy()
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
        if self.server.pilot and 'radius' in fields and 'community' in fields and 'notice' not in fields and not any(key in fields for key in ('candidate_page','bank_page','home_page','price_min','price_max','year_min','year_max')):
            selected = pilot_filters(fields)['community']
            if selected:
                record_query_interest(self.server.db, int(selected))
        self.send_page(radius, 'radius' in fields, notice, filters=pilot_filters(fields))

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
        if self.path in ('/import', '/verify', '/candidate', '/retry', '/collect-osm', '/facility-review', '/collect-region', '/collect-priority') and not self.is_admin():
            self.send_error(403)
            return
        cookie = None
        radius = 3000 if self.server.pilot else 1000
        filters = {}
        try:
            length = int(self.headers.get('Content-Length', '0'))
            max_length = MAX_IMPORT_BYTES * 3 + 4096 if self.path == '/import' else 4096
            if not 0 < length <= max_length:
                raise ValueError('表单内容超出限制。')
            fields = parse_qs(self.rfile.read(length).decode('utf-8'), keep_blank_values=True, max_num_fields=9)
            token = fields.get('token', [''])[0]
            if not secrets.compare_digest(token.encode('utf-8'), self.server.token.encode('ascii')):
                self.send_error(403)
                return
            radius = parse_radius(fields.get('radius', [''])[0])
            if self.server.pilot:
                filters = pilot_filters(fields)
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
        db = connect(':memory:')
    else:
        db = sqlite3.connect(pilot_db.resolve().as_uri() + '?mode=rw', uri=True)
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
