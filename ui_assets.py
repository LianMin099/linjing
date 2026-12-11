"""Local vector artwork and responsive styles for the pilot interface."""

def icon(name):
    paths = {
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


CITY_ART = '''<svg class="city-art" viewBox="0 0 480 265" aria-hidden="true">
<defs><linearGradient id="building" x2="1" y2="1"><stop stop-color="#fff"/><stop offset="1" stop-color="#dad8fc"/></linearGradient></defs>
<ellipse cx="264" cy="230" rx="178" ry="24" fill="#dddcf4"/>
<path d="m65 190 165-88 208 101-164 54Z" fill="#e9e8fc" stroke="#d0cef0"/>
<path d="m96 208 168-91m-81 127 166-90" stroke="#fff" stroke-width="15"/>
<path d="m105 169 204 100" stroke="#fff" stroke-width="12"/>
<path d="m158 151 48-25 48 25-48 27Z" fill="#c8c2fa"/>
<path d="M158 151V75l48 24v79Z" fill="#aaa3ef"/><path d="M206 99 254 75v76l-48 27Z" fill="url(#building)"/>
<path d="m158 75 48-25 48 25-48 24Z" fill="#f8f7ff"/>
<g stroke="#8178ce" stroke-width="5"><path d="m169 98 26 13m-26 4 26 13m-26 4 26 13"/></g>
<g stroke="#b1a9ee" stroke-width="5"><path d="m217 112 25-13m-25 31 25-13m-25 30 25-13"/></g>
<path d="m277 187 59 28 57-30v-67l-57 30-59-28Z" fill="#b6b0ee"/>
<path d="m336 148 57-30v67l-57 30Z" fill="url(#building)"/>
<path d="m267 120 68-38 67 36-66 37Z" fill="#7062cd"/>
<path d="m290 119 45-25 43 23-43 24Z" fill="#8d80e4"/>
<g stroke="#f4f2ff" stroke-width="7"><path d="m290 142 0 33m17-25v33m17-24v32"/></g>
<path d="m347 164 30-15m-30 29 30-15" stroke="#c0b9ef" stroke-width="5"/>
<g><path d="M113 182v-39" stroke="#718967" stroke-width="5"/><ellipse cx="113" cy="140" rx="17" ry="24" fill="#b5cc97"/><path d="M411 217v-32" stroke="#718967" stroke-width="5"/><ellipse cx="411" cy="177" rx="14" ry="22" fill="#a0bb80"/><path d="M240 237v-29" stroke="#718967" stroke-width="5"/><ellipse cx="240" cy="203" rx="12" ry="19" fill="#b9d09d"/></g>
<g transform="translate(284 28)"><rect width="105" height="38" rx="12" fill="white"/><circle cx="19" cy="19" r="5" fill="#8270e8"/><text x="34" y="24" font-family="sans-serif" font-size="13" fill="#62558d">发现身边</text></g>
<g transform="translate(121 28)"><path d="M0 13a13 13 0 1 1 26 0c0 10-13 23-13 23S0 23 0 13" fill="#7563d8"/><circle cx="13" cy="13" r="5" fill="white"/></g>
</svg>'''


PILOT_CSS = '''
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:25px}
:root{color-scheme:light;--ink:#28293d;--muted:#73758a;--accent:#7160ce;--line:#ececf2;--bg:#f7f8fc}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.65 "Segoe UI","Microsoft YaHei",sans-serif}
a{color:var(--accent);text-underline-offset:3px}h1,h2,h3,p{margin:0}button,input,select,textarea{font:inherit}button,a,summary{ -webkit-tap-highlight-color:transparent}
.icon{width:21px;height:21px;flex-shrink:0;vertical-align:middle}.sidebar{position:fixed;inset:0 auto 0 0;width:220px;background:#fff;border-right:1px solid var(--line);padding:34px 23px;display:flex;flex-direction:column;z-index:5}
.brand{display:flex;align-items:center;gap:11px;text-decoration:none;color:var(--ink)}.brand-mark{display:grid;place-items:center;background:#7463d5;color:white;width:39px;height:42px;border-radius:14px 14px 14px 3px;transform:rotate(-5deg)}.brand strong{font-size:24px;letter-spacing:3px}.brand small{font-size:9px;display:block;letter-spacing:3px;color:#9896aa;line-height:1.2}
.nav-label{font-size:10px;color:#a3a2b4;letter-spacing:2px;margin:55px 13px 15px}.sidebar nav{display:grid;gap:9px}.nav-link{display:flex;align-items:center;gap:12px;padding:13px 15px;text-decoration:none;color:#7b7b8f;border-radius:11px;font-weight:600}.nav-link.active{background:#eeebfb;color:#7461cc}.nav-link:hover{background:#f3f1fc}.sidebar-note{margin-top:auto;padding:18px 14px;border-radius:13px;background:#f7f8fc;color:#828397;font-size:11px}.sidebar-note strong{display:block;color:#4e5065;margin:10px 0 4px;font-size:13px}
.workspace{margin-left:220px;max-width:1640px}.topbar{height:84px;padding:0 42px;display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid var(--line);background:#ffffffa8}.breadcrumb{font-size:12px;color:#9594a6}.breadcrumb b{font-weight:500;color:#57576c;margin-left:10px}.user-pill{display:flex;align-items:center;gap:10px;font-size:12px;color:#737386}.avatar{display:grid;place-items:center;width:32px;height:32px;border-radius:50%;background:#ede9fa;color:#7c66c9}
main{padding:30px 42px 35px;max-width:1400px;margin:auto}.page-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:23px;gap:15px}.page-heading h1{font-size:27px;font-weight:700;letter-spacing:-1px}.page-heading p{color:var(--muted);font-size:12px;margin-top:4px}.local-tag{display:flex;align-items:center;gap:7px;color:#89889a;font-size:11px}.status-dot{height:6px;width:6px;border-radius:50%;background:#8cae80}
.hero{position:relative;display:flex;align-items:center;min-height:238px;border-radius:19px;background:#eeedfa;overflow:hidden;margin-bottom:25px}.hero-copy{padding:30px 34px;position:relative;z-index:1;width:58%}.eyebrow{font-size:10px;letter-spacing:2px;font-weight:700;color:#8b7eb7}.hero h2{font-size:32px;line-height:1.4;letter-spacing:1px;margin:11px 0}.hero h2 em{font-style:normal;color:#7965cd}.hero p{font-size:12px;color:#87809e}.hero-link{display:inline-flex;align-items:center;gap:22px;color:#6e59ba;text-decoration:none;font-size:12px;font-weight:650;margin-top:22px}.hero-link .icon{width:17px}.city-art{position:absolute;width:45%;height:100%;right:0;top:0}
.surface{background:#fff;border:1px solid var(--line);border-radius:16px;padding:23px;margin-bottom:22px}.section-label{display:flex;align-items:center;gap:9px}.section-label>.icon{color:#8c7ec9;width:19px}h2{font-size:16px}h3{font-size:14px}.query-header{display:flex;align-items:center;justify-content:space-between;gap:12px}.subtle-label{font-size:11px;color:#9a99aa}.filters{display:grid;grid-template-columns:1.2fr 1fr 1fr auto;align-items:end;gap:16px;margin:20px 0 1px}label{display:block;color:#76758b;font-size:12px}select,input,textarea{background:#fafafd;border:1px solid #e6e5ee;border-radius:9px;color:#414153;padding:11px 12px;max-width:100%}.filters select{display:block;width:100%;margin-top:8px}button{border:0;border-radius:9px;background:var(--accent);color:white;padding:12px 20px;cursor:pointer;font-weight:600;font-size:13px;transition:background .18s,transform .18s}button:hover{background:#5d4cba;transform:translateY(-1px)}button .icon{width:17px;margin-right:7px}button.secondary{background:#f1eef9;color:#6e59ac}:focus-visible{outline:3px solid #b19be9;outline-offset:4px}
.query-layout{display:grid;grid-template-columns:minmax(0,1.17fr) minmax(0,1fr);gap:23px;align-items:start}.query-layout>div{min-width:0}.panel-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:18px;gap:8px}.panel-heading small{font-size:11px;color:#9d9bad}.count{font:11px "Segoe UI",sans-serif;background:#edeaf8;color:#8171b7;border-radius:5px;padding:2px 7px;margin-left:7px}.map-panel{padding:22px;background:white;border:1px solid var(--line);border-radius:16px}.map-shell{position:relative;border:1px solid #e7e6ef;background:#f7f7fc;border-radius:12px;overflow:hidden;background-image:linear-gradient(#ededf580 1px,transparent 1px),linear-gradient(90deg,#ededf580 1px,transparent 1px);background-size:28px 28px}.map-label{position:absolute;top:15px;left:15px;z-index:1;background:white;border:1px solid #eceaf4;border-radius:7px;padding:6px 10px;font-size:11px;color:#7d719a}.location-diagram{margin:0}.location-diagram svg{display:block;width:100%;height:320px;text-anchor:middle;font-size:10px;padding:20px}.location-diagram a:hover circle,.location-diagram a:focus circle{stroke:#42306f;stroke-width:3}.location-diagram figcaption{padding:13px 16px;background:white;border-top:1px solid var(--line);font-size:11px;color:#8b879c;line-height:1.8}.map-legend{display:flex;gap:15px;margin-top:17px;font-size:11px;color:#878398}.legend-dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:6px}.results-list{list-style:none;padding:0;margin:0;display:grid;gap:14px}.place-result{background:white;border:1px solid var(--line);padding:20px;border-radius:14px;transition:box-shadow .2s,border-color .2s;overflow-wrap:anywhere;scroll-margin-top:24px}.place-result:hover{border-color:#d6cfeb;box-shadow:0 5px 20px #46405d06}.place-result:target{outline:2px solid #a58add;background:#fdfbff}.place-head{display:flex;align-items:center;gap:12px;margin-bottom:13px}.place-symbol{width:41px;height:43px;border-radius:12px;background:#edeafa;color:#8571cd;display:grid;place-items:center;flex-shrink:0}.place-symbol.atm{background:#fbefdf;color:#bd9554}.place-title{min-width:0;flex:1}.place-title strong{font-size:14px;font-weight:650}.place-type{font-size:10px;color:#a29bad;margin-top:3px}.place-distance{font-size:17px;color:#7969bc;white-space:nowrap;font-weight:700}.place-distance small{display:block;font-size:9px;color:#a29bad;text-align:right;font-weight:400}.place-address{font-size:12px;color:#858196;padding:0 0 12px;border-bottom:1px solid #f0eef5}.place-meta{display:flex;align-items:center;gap:6px;margin:12px 0}.badge{font-size:10px;border-radius:5px;padding:3px 7px;background:#f3f1f7;color:#8a819e}.bank-badge{background:#eeebfa;color:#8a75bd}.atm-badge{background:#fbf1e5;color:#b58d56}details{margin-top:8px;font-size:12px}summary{cursor:pointer;color:#8a78ba;font-size:11px;list-style:none;display:flex;justify-content:space-between;align-items:center;padding:5px 0}summary::after{content:'＋';font-size:15px}details[open]>summary::after{content:'−'}details p{color:#868094;font-size:11px;margin:8px 0}details label{margin-bottom:8px}details input:not([type=hidden]){display:block;width:100%;margin-top:5px}details button{font-size:12px;padding:9px 14px}.query-footnote{font-size:10px;color:#9692a4;line-height:1.9;padding:18px 3px 24px}.query-footnote a{color:#8e80b6}.empty{padding:40px 25px;background:white;border:1px dashed #dcd8eb;border-radius:14px;text-align:center;color:#9a94aa}.empty .icon{width:34px;height:34px;color:#b7a7d5;margin-bottom:12px}.empty strong{display:block;color:#756b89;font-size:14px;margin-bottom:7px}.empty p{font-size:12px}.notice{background:#eeebfb;color:#6f5aa8;border:1px solid #e1d8f7;padding:13px 18px;border-radius:11px;margin-bottom:20px}
.review-heading{display:flex;justify-content:space-between;gap:15px;margin-bottom:20px}.review-heading p{font-size:11px;color:#9892a5;margin-top:5px}.review-body{display:grid;grid-template-columns:1fr 1fr;gap:30px}.admin-box{background:#f8f7fc;border-radius:11px;padding:18px}.admin-box p,.admin-box small{font-size:11px;color:#8c839d}.admin-box form{display:flex;align-items:end;gap:10px;flex-wrap:wrap;margin:12px 0}.admin-box label{flex:1;min-width:150px}.admin-box input{display:block;width:100%;background:white;margin-top:7px}.admin-box button{padding:11px 14px}.history-box{font-size:12px;color:#90899d}.history-box ul{list-style:none;padding:0;max-height:260px;overflow:auto}.history-box li{padding:12px 0;border-bottom:1px solid var(--line)}.history-box strong{color:#7e6bab}.history-box li form{margin-top:8px}#import-panel p{font-size:12px;color:var(--muted);margin:10px 0}#import-panel textarea{width:100%;margin:8px 0}.footer{display:flex;justify-content:space-between;color:#aaa5b6;font-size:10px;padding:0 3px}.footer span:first-child{letter-spacing:1px}
.query-stats{display:grid;grid-template-columns:minmax(170px,1fr) minmax(200px,1.35fr);gap:20px;align-items:center;background:#fff;border:1px solid var(--line);border-radius:16px;padding:18px 23px;margin-bottom:22px}.query-stats>div>strong{font-size:15px;color:#514866}.query-stats p{font-size:11px;color:#9690a3;margin-top:6px;line-height:1.6}.stat-bars{display:grid;gap:10px}.stat-row{display:grid;grid-template-columns:70px 1fr 22px;gap:10px;align-items:center;font-size:11px;color:#777187}.stat-row strong{text-align:right;color:#514866}.stat-track{height:9px;background:#f0eef6;border-radius:20px;overflow:hidden}.stat-fill{display:block;height:100%;border-radius:20px;background:#8871cd}.stat-fill.atm{background:#c99c5d}
.query-help{margin:12px 0 0;color:#6d6188;font-size:12px;line-height:1.6}
.priority-panel p{font-size:11px;color:#89849a;margin:8px 0 15px}.priority-panel ol{list-style:none;display:grid;gap:9px;margin:0;padding:0}.priority-panel li{display:flex;justify-content:space-between;gap:12px;border:1px solid #ece9f5;border-radius:10px;padding:12px 14px;font-size:12px}.priority-panel li strong{color:#6656a7}.priority-panel li span{color:#868094;text-align:right}
@media(min-width:1600px){.workspace{margin-right:auto;margin-left:max(220px,calc((100vw - 1640px)/2 + 220px))}}
@media(max-width:1150px){.sidebar{width:180px;padding:30px 17px}.workspace{margin-left:180px}main{padding:25px}.topbar{padding:0 25px}.hero h2{font-size:27px}.hero-copy{padding:25px}.filters{gap:10px}.place-head{flex-wrap:wrap}.place-distance{margin-left:auto}}
@media(max-width:900px){.sidebar{width:80px;align-items:center;padding:25px 10px}.brand-text,.nav-label,.nav-text,.sidebar-note{display:none}.sidebar nav{margin-top:40px}.nav-link{padding:13px}.workspace{margin-left:80px}.query-layout{grid-template-columns:1fr 1fr;gap:15px}.map-panel{padding:16px}.place-result{padding:16px}.filters{grid-template-columns:1fr 1fr}.hero-copy{width:65%}.city-art{right:-20px;width:43%}.hero h2{font-size:25px}}
@media(max-width:680px){.sidebar{position:static;width:auto;height:66px;padding:12px 18px;flex-direction:row;justify-content:space-between;border-right:0;border-bottom:1px solid var(--line)}.brand-text{display:block}.brand strong{font-size:19px}.brand small{font-size:7px}.brand-mark{width:32px;height:35px}.sidebar nav{display:flex;margin:0;gap:5px}.nav-link{padding:9px}.workspace{margin:0}.topbar{height:52px;padding:0 20px}.breadcrumb{font-size:10px}main{padding:22px 17px}.page-heading h1{font-size:23px}.local-tag{display:none}.hero{min-height:195px}.hero-copy{padding:23px;width:75%}.hero h2{font-size:25px}.hero p{max-width:190px;font-size:11px}.city-art{width:60%;right:-90px;opacity:.55}.eyebrow{font-size:8px}.hero-link{margin-top:15px}.surface{padding:18px}.query-stats{grid-template-columns:1fr;padding:17px;gap:13px}.query-layout{grid-template-columns:1fr}.filters{gap:13px}.filters select{padding:10px;font-size:12px}.filters button{padding:11px}.subtle-label{display:none}.location-diagram svg{height:285px}.place-head{flex-wrap:nowrap}.review-body{grid-template-columns:1fr;gap:20px}.review-heading{display:block}.footer{gap:10px;flex-wrap:wrap}.hero-copy{z-index:1}.query-footnote{padding-bottom:20px}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}*{transition:none!important}}
'''

# Keep secondary copy legible without competing with the primary controls.
PILOT_CSS += "\n.place-address,.hero p,.location-diagram figcaption,.query-footnote,.history-box,.admin-box p,.admin-box small{color:#706b81}.place-type,.place-distance small,.subtle-label,.panel-heading small{color:#7d768d}.place-address{font-size:13px}.nav-link[aria-label]:focus-visible{outline-offset:2px}\n"

PILOT_CSS += """
.map-status{font-size:12px;color:#706b81;padding:12px;background:white}.map-shell>.map-label{pointer-events:none;z-index:2}.live-pin{border:2px solid white;border-radius:50%;background:#8871cd;color:white;width:32px;height:32px;padding:0;box-shadow:0 2px 8px #4444}.live-pin.atm{background:#c99c5d}.live-pin.community{background:#7da58c}.locate-place,#map-reset{font-size:11px;padding:7px 11px;margin-top:10px;background:#eeebfa;color:#705bae}#map-fallback{padding:8px 12px;background:white}#map-reset{margin:8px 12px}#live-map[hidden]{display:none}
#amap-live-search{padding:16px;background:#fff;border-top:1px solid #e8e4f2}#amap-live-search h4{margin:0 0 6px;font-size:15px}#amap-live-search p{margin:6px 0 12px;font-size:12px;color:#706b81}#amap-live-search button{margin:0 6px 8px 0;padding:8px 12px;border-radius:9px;background:#eeebfa;color:#594891;font-size:12px}#amap-live-search button:disabled{opacity:.55}#amap-search-results{max-height:320px;overflow:auto;font-size:12px}#amap-live-search[hidden]{display:none}
#amap-search-results .amap-result{display:flex;flex-direction:column;padding:9px 4px;border-top:1px solid #eeeaf6;cursor:pointer}#amap-search-results .amap-result span{color:#706b81}
#amap-live-results{padding:18px;background:#fff;border:1px solid #dcd3f4;border-radius:14px;margin-bottom:18px;scroll-margin-top:20px}#amap-live-results[hidden]{display:none}#amap-live-results h3{margin:0;font-size:16px;color:#58478d}#amap-live-results p{margin:5px 0 12px;font-size:11px;color:#827b98}#amap-live-results #amap-search-results{max-height:410px}
#amap-live-pager{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:11px 0 2px;font-size:12px;color:#655c78}#amap-live-pager[hidden]{display:none}#amap-live-pager button{padding:7px 12px;border-radius:8px;background:#eeebfa;color:#594891}#amap-live-pager button:disabled{opacity:.45;cursor:not-allowed}
"""

PILOT_CSS += """
.verification-state{font-size:11px;color:#9b6848;background:#fff6e9;padding:5px 9px;border-radius:6px;margin:10px 0}.verification-evidence{font-size:11px;color:#797285;margin:8px 0}#verify-panel>p{font-size:12px;color:#706b81;margin:10px 0 18px}#verify-panel form{display:grid;grid-template-columns:1fr 1fr;gap:13px}#verify-panel label{font-size:12px}#verify-panel input,#verify-panel select,#verify-panel textarea{display:block;width:100%;margin-top:5px}#verify-panel textarea{min-height:80px}#verify-panel form button{align-self:end}#verify-panel label:nth-last-of-type(1){grid-column:1/-1}@media(max-width:680px){#verify-panel form{grid-template-columns:1fr}#verify-panel label:nth-last-of-type(1){grid-column:auto}}
"""


# Keep saved places below the map/search row so neither column leaves a long gap.
PILOT_CSS += """
.query-layout{align-items:stretch}
.query-layout>section{min-width:0}
.query-layout:has(>#amap-live-results[hidden]){grid-template-columns:minmax(0,1fr)}
.query-layout>#amap-live-results{margin-bottom:0;display:flex;flex-direction:column}
.query-layout>#amap-live-results[hidden]{display:none}
.query-layout>#amap-live-results #amap-search-results{flex:1;min-height:0;max-height:510px;scrollbar-gutter:stable}
.query-layout>#amap-live-results #amap-live-pager{margin-top:auto;padding-top:16px}
.saved-places{margin-top:26px}
.saved-places>.panel-heading{margin-bottom:14px}
.saved-places .results-list{grid-template-columns:repeat(3,minmax(0,1fr));align-items:start;gap:16px}
.saved-places .place-head{flex-wrap:wrap;gap:10px}
.saved-places .place-title{flex-basis:calc(100% - 55px)}
.saved-places .place-distance{margin-left:51px;font-size:16px;display:flex;align-items:baseline;gap:6px}
.saved-places .place-distance small{text-align:left}
@media(max-width:1150px){.saved-places .results-list{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:680px){.saved-places .results-list{grid-template-columns:minmax(0,1fr)}.saved-places{margin-top:20px}.query-layout>#amap-live-results #amap-search-results{max-height:360px;flex:auto}}
"""

PILOT_CSS += """
#map-tools{padding:12px;background:white;display:flex;flex-wrap:wrap;gap:8px;align-items:center}#map-tools[hidden]{display:none}#map-tools button,#map-tools select{padding:7px 10px;background:#eeebfa;color:#594891;border:1px solid #e6dff4;border-radius:8px;font-size:12px}#map-tools label{display:flex;align-items:center;gap:6px;font-size:12px}#map-tools p,#map-tools ul{width:100%;margin:0;color:#706b81;font-size:12px}#map-box-list{max-height:140px;overflow:auto}#map-reset{margin:0}
"""

PILOT_CSS += """
.list-pager{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 0;font-size:12px;color:#706b81}.list-pager a{padding:7px 12px;border-radius:8px;background:#eeebfa;color:#594891}.home-filters{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-end}.home-filters label{flex:1 1 135px}.home-results{padding-left:22px}.home-results>li{border-bottom:1px solid #e8e4f2;padding:10px 0}.home-results>li p{font-size:13px;margin:4px 0}.home-results ul{display:flex;flex-wrap:wrap;gap:10px;list-style:none;padding:0;font-size:12px}.home-results a{font-size:12px;color:#705bae}
"""

PILOT_CSS += "\n@media(min-width:901px){.filters{grid-template-columns:1.2fr 1fr 1fr 1fr auto}}\n"
