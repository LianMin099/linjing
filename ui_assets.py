"""Local vector artwork and responsive styles for the pilot interface."""

from html import escape
from urllib.parse import urlencode


def icon(name):
    paths = {
        'menu':'<path d="M3 6h18M3 12h18M3 18h18"/>',
        'layers':'<path d="m3 7 9-5 9 5-9 5zM3 12l9 5 9-5M3 17l9 5 9-5"/>',
        'rank':'<path d="M4 6h16M4 12h12M4 18h8"/>',
        'chat':'<path d="M4 4h16v13H9l-5 4zM8 9h8M8 13h5"/>',
        'back':'<path d="M20 12H4m6-6-6 6 6 6"/>',
        'compass': '<circle cx="12" cy="12" r="9"/><path d="m16 8-3 5-5 3 3-5z"/>',
        'pin': '<path d="M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0Z"/><circle cx="12" cy="10" r="2"/>',
        'bank': '<path d="m3 8 9-5 9 5H3Zm2 3v7m7-7v7m7-7v7M3 21h18M3 18h18"/>',
        'grid': '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
        'edit': '<path d="m15 4 5 5M4 20l5-1L21 7a2 2 0 0 0-4-4L5 15Z"/>',
        'arrow': '<path d="M5 12h14m-5-5 5 5-5 5"/>',
        'shield': '<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6Z"/><path d="m8 12 3 3 5-6"/>',
        'search': '<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/>',
    }
    return '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + paths.get(name, paths['pin']) + '</svg>'


PUBLIC = {'explore':('探索周边','compass'), 'homes':('小区资料','grid'),
          'feedback':('纠错与反馈','chat'), 'signin':('管理员登录','shield')}
ADMIN = {'dashboard':('工作台','grid'),'places':('地点管理','pin'),'jobs':('数据采集','layers'),
         'candidates':('候选审核','shield'),'reviews':('纠错审核','edit'),
         'inbox':('用户反馈','chat'),'queue':('核验队列','rank')}


def shell(view, content, notice, signed, hidden, filters):
    admin = view in ADMIN
    items = (ADMIN if admin else PUBLIC).copy()
    if admin:
        items['explore'] = ('返回前台','back')
    elif signed:
        del items['signin']
        items['dashboard'] = ('管理工作台','shield')
    links = []
    for key,(text,symbol) in items.items():
        state = ' aria-current="page"' if key==view else ''
        params = dict(view=key, community=filters['community'],radius=filters['radius'],kind=filters['kind'])
        if key=='explore':
            params['bank_page']=1
        links.append(f'<a{state} href="/?{escape(urlencode(params))}">{icon(symbol)}{text}</a>')
    title = items[view][0]
    scope = '管理中心' if admin else '校园周边'
    message = f'<div class="notice" role="alert">{escape(notice)}</div>' if notice else ''
    account = (f'<form method="post" action="/logout"><span>管理员</span><button class="plain">退出登录</button>{hidden}</form>'
               if signed else f'<a href="/?view=signin">{icon("shield")} 管理员登录</a>')
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} · 邻境</title>
    <style>{PILOT_CSS}</style></head><body class="v-{view}">
    <aside><a class="brand" href="/"><i>{icon('pin')}</i>邻境 <small>LINJING</small></a>
    <button id="toggle" aria-controls="menu" aria-expanded="false">{icon('menu')} 导航</button>
    <nav id="menu" aria-label="主导航"><small>{scope}</small>{''.join(links)}</nav>
    <div class="campus">{icon('bank')}深圳信息职业技术大学<br><span>深圳 · 龙岗区</span></div></aside>
    <div class="workspace"><header><span>{scope} <b>/</b> {title}</span>{account}</header>
    <main id="content"><div class="heading"><h1>{title}</h1><small>{icon('pin')} 深圳 · 龙岗</small></div>
    {message}{content}</main></div><script>{SCRIPT}</script></body></html>"""


SCRIPT = """
const toggle = document.querySelector('#toggle');
toggle.onclick = () => toggle.setAttribute('aria-expanded',String(toggle.getAttribute('aria-expanded')!=='true'));
document.addEventListener('click',e=>{
  const el=e.target.closest('[data-open],[data-verify]');
  if(!el)return;
  const dialog=document.getElementById(el.dataset.open||'verify');
  if(el.dataset.verify)dialog.querySelector('select[name=place_id]').value=el.dataset.verify;
  dialog.showModal();
});
document.addEventListener('submit',e=>{
  const b=e.submitter;
  if(!b||e.target.method!=='post')return;
  if(b.name==='decision'&&!confirm('确认执行「'+b.innerText+'」？')){e.preventDefault();return;}
  if(e.target.dataset.busy){e.preventDefault();return;}
  e.target.dataset.busy='1';
  b.setAttribute('aria-busy','true');
  b.innerText='处理中…';
});
window.addEventListener('pageshow',e=>{if(e.persisted)location.reload();});
"""

PILOT_CSS = """
:root{--navy:#102e50;--blue:#205ed6;--teal:#087e77;--line:#dfe6ef;--muted:#536780;--pale:#edf4ff;--bg:#f4f7fb;--rail:214px}
*{box-sizing:border-box}
body{margin:0;color:#172e49;background:var(--bg);font:14px/1.6 "Segoe UI","Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
[hidden]{display:none!important}
a,summary{color:var(--blue);cursor:pointer;text-decoration:none}
a:hover,summary:hover{color:var(--teal)}
:focus-visible{outline:3px solid #4e9fff;outline-offset:2px}
.icon{width:19px;height:19px;vertical-align:middle;flex:none}
h1,h2,h3,h4,p,ol,ul,figure{margin:0}
h1{font-size:25px;letter-spacing:.04em}
h2{font-size:17px}h3{font-size:16px;margin-block:12px 6px}h4{font-size:14px}
p{margin:8px 0;color:var(--muted)}
small,footer,figcaption,.place-type,.query-help,.map-status,#map-tools p,#amap-live-search p{color:var(--muted);font-size:13px}
aside{position:fixed;inset:0 auto 0 0;width:var(--rail);background:linear-gradient(165deg,#153a63,#0c233e 85%);display:flex;flex-direction:column;padding:24px 14px;color:white;overflow:auto;z-index:99}
.brand,.brand i,aside a,header a,.heading small,header form,.row,.heading,header,.bar,.list-pager,.legend,.place-head,.place-meta{display:flex;align-items:center;gap:10px}
.brand,.brand:hover{font-size:23px;font-weight:700;color:white;padding-left:10px;letter-spacing:2px}
.brand small{font-size:10px;color:#a5c7ec;letter-spacing:.15em;align-self:end;margin-bottom:5px}
.brand i{background:#13a39b;border-radius:13px 13px 13px 4px;padding:8px;transform:rotate(-5deg)}
.brand .icon{width:23px;height:23px}
#menu small{display:block;padding:38px 16px 12px;color:#99b7d7;letter-spacing:.13em}
#menu a{padding:12px 15px;border-radius:8px;color:#dce9fa;margin:4px 0;gap:14px;font-weight:500}
#menu a:hover{background:#ffffff15}
#menu a[aria-current]{background:#245482;color:white;box-shadow:inset 3px 0 #3ddac6}
#menu a[aria-current] .icon{color:#72f1db}
#menu a:last-child{margin-top:24px;border-top:1px solid #ffffff20}
.campus{margin-top:auto;padding:40px 8px 0;font-size:12px;color:#c6d5e6}
.campus svg{margin-right:6px}.campus span{display:block;padding:5px 0 0 25px;color:#abc4dd}
.workspace{margin-left:var(--rail)}
header,.heading,.row,.list-pager{justify-content:space-between;flex-wrap:wrap}
header{background:white;padding:10px 3%;min-height:60px;border-bottom:1px solid var(--line);font-size:13px;color:var(--muted)}
header b{color:#b6c4d6;margin:0 10px}
header a{color:var(--navy)}
main{max-width:1550px;margin:auto;padding:22px 3% 52px;display:grid;gap:18px;grid-template-columns:minmax(0,1fr)}
main>*{min-width:0}.heading small{gap:5px}
.surface,.homes>li,.place-result,.metric,#amap-live-results,.empty,.list-pager{background:white;border:1px solid var(--line);border-radius:12px;box-shadow:0 2px 5px #193c6404;padding:22px;min-width:0}
.surface>h2,.surface>.row{margin-bottom:14px}
.row>*{min-width:0}.row .icon,h2 .icon{color:var(--teal);margin-right:4px}
form{display:flex;flex-wrap:wrap;gap:12px;align-items:end;min-width:0}
form:not(header form):not(td form):not(.row form){margin:12px 0}
label{display:grid;gap:6px;font-size:13px;font-weight:500;color:#425b78;flex:1 1 170px;min-width:0}
label:has(textarea),label:has([type=checkbox]),form textarea{flex-basis:100%}
label:has([type=checkbox]){display:flex;align-items:center}
input,select,textarea,button,.plain,.list-pager a,.list-pager b,.map-popup a{font:inherit;border:1px solid #ced9e7;border-radius:7px;background:white;color:#17324f;padding:8px 11px;max-width:100%;min-height:40px;min-width:0}
input,select,textarea{width:100%;font-size:14px}input[type=checkbox]{width:17px;min-height:17px;accent-color:var(--blue)}
textarea{min-height:88px;resize:vertical}
button,.plain,.list-pager a,.list-pager b,.map-popup a{display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:8px 15px;cursor:pointer;font-weight:600;line-height:1.4}
button,.list-pager b,.map-popup a{color:white;background:var(--blue);border-color:transparent}
button:hover,.map-popup a:hover{background:#144ba9;color:white}
button:disabled,button[aria-busy]{opacity:.55;cursor:wait}button:disabled{cursor:default}
button.light,.locate-place,#map-tools button,#amap-search-clear,#amap-live-pager button{background:var(--pale);color:#154fb6;border:1px solid #d6e5ff;font-size:13px;min-height:34px;padding:7px 11px}
.plain:hover,button.light:hover,.list-pager a:hover,.locate-place:hover{color:#123d89;background:#dfeaff}
button[value^=reject]{background:#fff;color:#b22b33;border:1px solid #efb6ba}
button[value^=reject]:hover{background:#ffebeb}
.bar{flex-wrap:wrap}.bar input{width:min(100%,280px)}.bar select{width:auto}
.filters,.home-filters{display:grid;grid-template-columns:1.5fr 1fr 1fr 1.15fr auto}
.home-filters{grid-template-columns:1.4fr repeat(4,1fr) auto}
.search{padding:16px 20px}.search form.filters{margin:0}.search details{font-size:13px;margin-top:12px}
summary{font-weight:500;padding:6px 0}
summary::marker{font-size:.8em}
.homes,.split,.metrics,.explorer{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;list-style:none;padding:0;align-items:start}
.homes .row{justify-content:start;font-size:16px}
.homes>li>a{display:inline-block;margin-top:12px}
.homes details,.place-result details,section>details:not(.search details){border-top:1px solid #e9eef4;padding:4px 0}
.homes ul,.place-result ul,dialog ul{padding-left:18px}
.list-pager,#amap-live-pager{display:flex;gap:6px;flex-wrap:wrap;align-items:center;justify-content:center;padding:14px;font-size:13px}
.list-pager span{margin-right:auto;color:var(--muted)}
.list-pager a,.list-pager b{padding:5px 10px;min-height:32px}
.explorer{grid-template-columns:minmax(340px, .85fr) minmax(0,1.5fr);gap:20px}
.map-panel{grid-column:2;grid-row:1;padding:16px;position:sticky;top:10px}
.list-column{grid-column:1;grid-row:1;min-width:0}
.results-list,.records,.history>ul{display:grid;list-style:none;gap:12px;padding:0}
.place-result{padding:16px}.place-result:target,.place-result:focus{border-color:var(--blue);box-shadow:0 0 0 3px #dceaff}
.place-head{align-items:start}.place-title{flex:1}.place-symbol,.avatar{display:grid;place-items:center;flex:none;border-radius:9px;width:36px;height:36px;background:var(--pale);color:var(--blue)}
.place-distance{font-size:16px;color:var(--blue);font-weight:700;text-align:right}
.place-distance small{display:block;font-weight:400;font-size:11px}
.place-meta{gap:6px}.badge,.tag,.count{display:inline-block;font-size:12px;color:#315273;background:#eef3f9;border-radius:6px;padding:3px 9px}
.bank-badge,.count{color:#1556b8;background:#e8f1ff}.atm,.atm-badge,.tag{background:#fff4de;color:#87530b}
.verification-state,.verification-evidence{font-size:12px;line-height:1.7}
.place-result details{font-size:13px}.place-result summary{color:#375979}
.locate-place{width:100%;margin-top:10px}
.map-shell{border:1px solid var(--line);border-radius:9px}
#live-map{height:clamp(330px,48vh,620px);width:100%;border-radius:8px;overflow:hidden}
.live-pin{height:32px;width:32px;min-height:32px;font-size:13px;box-shadow:0 3px 9px #17345142;border-radius:50%;border:2px solid white;padding:0}
.live-pin.community{background:#087e77}.live-pin.atm{background:#b56d08;color:white}
.live-pin.hot,.live-pin:hover{outline:4px solid #17345144}
.map-popup{display:grid;gap:9px;width:min(245px,58vw);white-space:normal;font:14px/1.5 "Microsoft YaHei",sans-serif;padding:7px}
.map-popup{max-height:240px;overflow:auto}.map-popup strong{padding-right:14px;font-size:16px}.map-popup p{margin:0}.map-popup small{color:var(--teal)}
.map-popup button,.map-popup a{width:100%;margin-top:4px}
.map-status,#map-tools,#amap-live-search,#map-fallback,figcaption{padding:10px 14px;margin:0}
#map-tools,#amap-live-search{border-top:1px solid var(--line);display:flex;align-items:center;gap:7px;flex-wrap:wrap}
#map-tools p,#amap-live-search p,#map-box-list{width:100%;margin:0}
#map-box-list{list-style:none;padding:0;display:flex;gap:5px;flex-wrap:wrap}
#map-box-list:empty{display:none}
#map-tools label{display:flex;align-items:center;flex:0 1 auto;white-space:nowrap}
#map-tools select{min-height:34px;padding:5px;width:auto}
#amap-live-results{margin-bottom:16px;padding:14px}
#amap-live-results h3{margin-top:0}
.amap-result{display:grid;width:100%;text-align:left;justify-content:stretch;padding:11px 6px;background:white;color:#17324f;border-radius:0;border-top:1px solid var(--line)}
.amap-result:hover,.amap-result.active{background:var(--pale);color:#174486}
.amap-result span{font-size:13px;color:#50637e;font-weight:400}
#amap-live-pager{padding:12px 0 0;justify-content:space-between}
.legend{gap:18px;margin-top:12px;font-size:12px}
.legend span:before{display:inline-block;content:"";width:9px;height:9px;background:var(--teal);border-radius:50%;margin-right:6px}
.legend span:nth-child(2):before{background:var(--blue)}.legend span:last-child:before{background:#b56d08}
.location-diagram{background:radial-gradient(#dde6f0 1px,transparent 1px) 0 0/16px 16px}
.location-diagram svg{display:block;margin:auto;width:100%;max-height:52vh;text-anchor:middle;font-size:10px}
figcaption{background:white}

.surface details+form{margin-top:12px}.map-shell{position:relative}#live-map:empty{background:linear-gradient(135deg,#e6eff8,#f2f8fb);display:grid;place-items:center}#live-map:empty:before{content:"正在加载高德地图…";color:var(--muted)}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;margin:12px 0}
th,td{text-align:left;padding:15px 12px;border-bottom:1px solid #e7edf4}
th{background:#f4f7fb;font-weight:600;color:#49627c;font-size:13px}
td:first-child{max-width:330px}td:last-child,th:last-child{text-align:right}td form{justify-content:flex-end}
tbody tr:hover{background:#f8fbff}
td summary{color:var(--navy);font-weight:600}
.tag.success,.metric:nth-child(2) .icon:first-child{background:#def6ef;color:#07685a}
.tag.failed{background:#ffebed;color:#b22b33}
.records li,.history li{padding:16px 0;border-top:1px solid var(--line)}
.metrics{grid-template-columns:repeat(4,minmax(0,1fr))}
.metric{display:grid;grid-template-columns:1fr auto;gap:10px;color:var(--muted);transition:box-shadow .16s}
.metric:hover,.homes>li:hover{box-shadow:0 5px 16px #18364f12}
.metric strong{font-size:30px;color:var(--navy)}
.metric .icon:first-child{grid-column:2;grid-row:1;padding:7px;width:34px;height:34px;border-radius:9px;background:var(--pale);color:var(--blue)}
.metric span,.metric .icon:last-child{align-self:center}
.metric .icon:last-child{justify-self:end}
.split{align-items:stretch}
.bar-row,.rank li{display:flex;align-items:center;justify-content:space-between;gap:16px;min-height:39px}
.bar-row meter{flex:1;height:14px}
.bar-row{display:grid;grid-template-columns:70px 1fr 24px}.bar-row meter{width:100%}.bar-row b{text-align:right}
meter::-webkit-meter-bar{background:#edf2f8;border:0}
meter::-webkit-meter-optimum-value{background:var(--blue);border-radius:5px}
.bar-row:nth-child(3) meter::-webkit-meter-optimum-value{background:#0d9488}
.bar-row:last-child meter::-webkit-meter-optimum-value{background:#da9026}
.rank{padding:0}.rank b{color:var(--teal);white-space:nowrap}
.auth{width:min(440px,100%);margin:6vh auto;padding:32px}
.auth>.icon{width:46px;height:46px;color:var(--teal);margin-bottom:16px}
.auth form button,.auth label{width:100%;flex-basis:100%}
.notice{padding:14px 20px;background:#e0f2ff;color:#184f91;border-radius:8px;border-left:4px solid var(--blue)}
dialog{border:0;border-radius:14px;padding:24px;width:min(520px,94vw);color:inherit;box-shadow:0 20px 90px #0e243c38}
dialog::backdrop{background:#0e243c66}
dialog form[method=dialog]{justify-content:flex-end;margin:0}
dialog h3{border-top:1px solid var(--line);padding-top:12px}
dialog input,dialog select{width:100%}
dialog .surface{padding:0;border:none}
#toggle{display:none}
@media(max-width:1320px){
:root{--rail:188px}.home-filters{grid-template-columns:repeat(3,minmax(0,1fr))}
.campus svg{display:none}.campus span{padding-left:0}.metric{padding:15px}
.filters{grid-template-columns:1.4fr 1fr 1fr 1fr auto}
}
@media(max-width:1120px){
:root{--rail:0px}aside{position:relative;width:100%;display:grid;grid-template-columns:1fr auto;align-items:center;padding:12px 18px}
#toggle{display:flex;background:#ffffff1c}.campus,#menu small,header>span{display:none}
#toggle[aria-expanded=false]+nav{display:none}#menu{grid-column:1/-1}
#menu a:last-child{margin-top:5px}header{justify-content:end;min-height:40px;padding-block:6px}header:has(>a){display:none}
}
@media(max-width:900px){
.filters{grid-template-columns:repeat(2,minmax(0,1fr))}.filters button{grid-column:1/-1}
.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}
.explorer,.split{display:flex;flex-direction:column}
.map-panel,.list-column{position:static;width:100%}
.home-filters{grid-template-columns:repeat(2,minmax(0,1fr))}
table,tbody,tr,td{display:block}thead{display:none}
tr{border-top:1px solid var(--line);padding:12px 0}
td,td:first-child,td:last-child{display:flex;max-width:none;padding:6px 0;justify-content:space-between;align-items:center;text-align:right;gap:12px;border:0}
td:before{content:attr(data-label);font-size:13px;color:var(--muted);flex:none}
td details{min-width:0}
}
@media(max-width:650px){
main{padding:16px 12px;gap:12px}.homes{grid-template-columns:1fr}
h1{font-size:21px}.brand{padding:0;font-size:20px}
.surface,.homes>li,.place-result{padding:14px}
.map-panel{padding:10px}.home-filters label:first-child,.home-filters .bar{grid-column:1/-1}.home-filters .bar>*{flex:1}
.bar input{width:100%}.bar select{flex:1}
.list-pager span{width:100%;text-align:center}.list-pager{gap:4px}
.list-pager a,.list-pager b{padding-inline:7px}
#live-map{height:45vh;min-height:315px}
#map-tools,#amap-live-search{padding:10px}#map-tools label{order:-1;flex-basis:100%}
.metrics{gap:9px}.metric{padding:12px;gap:4px}.metric strong{font-size:24px}
dialog{padding:16px}.auth{margin:2vh auto;padding:22px}
}
"""
