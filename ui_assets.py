"""Local vector artwork and responsive styles for the pilot interface."""

from html import escape
from urllib.parse import urlencode


def icon(name):
    paths = {
        'chevron':'<path d="m9 5 7 7-7 7"/>',
        'check':'<path d="m4 12 5 5L20 6"/>',
        'history':'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l4 2"/>',
        'clock':'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l4 2"/>',
        'clipboard':'<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4v3h6V4m-6 8h6m-6 4h6"/>',
        'atm':'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M6 10h12m-12 5h4"/>',
        'building':'<path d="M3 21h18M5 21V4a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v17m0-12h5v12M8 7h1m3 0h.1M8 11h1m3 0h.1M9 21v-5h2v5"/>',
        'tune':'<path d="M3 7h3m4 0h11M3 17h11m4 0h3"/><circle cx="8" cy="7" r="2"/><circle cx="16" cy="17" r="2"/>',
        'info':'<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v1"/>',
        'menu':'<path d="M3 6h18M3 12h18M3 18h18"/>',
        'layers':'<path d="m3 7 9-5 9 5-9 5zM3 12l9 5 9-5M3 17l9 5 9-5"/>',
        'recenter':'<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>',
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
          'statistics':('统计','rank'), 'feedback':('纠错与反馈','chat'), 'signin':('管理员登录','shield')}
ADMIN = {'dashboard':('工作台','grid'),'places':('地点管理','pin'),'jobs':('数据采集','layers'),
         'candidates':('候选审核','shield'),'reviews':('纠错审核','edit'),
         'inbox':('用户反馈','chat'),'queue':('核验队列','rank')}


ADMIN['history'] = ('历史记录', 'layers')
ADMIN_HINTS = {'dashboard':'待办总览', 'places':'资料与核验', 'jobs':'来源与任务',
               'queue':'热点优先', 'candidates':'新地点入库', 'reviews':'地址纠错',
               'inbox':'补充与停业', 'history':'版本变更'}
ADMIN_GROUPS = [('概览', ('dashboard',)), ('资料与采集', ('places','jobs','queue')),
                ('审核工作', ('candidates','reviews','inbox')), ('留存记录', ('history',))]


def shell(view, content, notice, signed, hidden, filters, badges=None, status=200, *, district=False):
    admin = view in ADMIN
    badges = badges or {}
    title = (ADMIN if admin else PUBLIC)[view][0]
    def nav_link(key, text, symbol, hint=''):
        params = dict(view=key, community=filters.get('community',''), radius=filters['radius'], kind=filters['kind'])
        current = ' aria-current="page"' if key == view else ''
        count = f'<b class="nav-count">{badges[key]}</b>' if key in badges else ''
        label = f'<span>{text}' + (f'<em>{hint}</em>' if hint else '') + '</span>'
        return f'<a{current} href="/?{escape(urlencode(params))}">{icon(symbol)}{label}{count}</a>'
    if admin:
        groups = []
        for label, keys in ADMIN_GROUPS:
            links = ''.join(nav_link(key, *ADMIN[key], ADMIN_HINTS[key]) for key in keys)
            groups.append(f'<div class="nav-group"><span>{label}</span>{links}</div>')
        navigation = ''.join(groups) + nav_link('explore', '返回前台', 'back')
    else:
        items = [(key, *item) for key, item in PUBLIC.items() if key != 'signin']
        items += [('dashboard', '管理工作台', 'shield')] if signed else [('signin', *PUBLIC['signin'])]
        navigation = ''.join(nav_link(*item) for item in items)
    message = ''
    if notice:
        tone = 'error' if status >= 400 or '失败' in notice else 'success'
        role = 'alert' if tone == 'error' else 'status'
        message = f'<div class="notice notice-{tone}" role="{role}">{escape(notice)}</div>'
    account = (f'<form method="post" action="/logout">{hidden}<span>管理员</span>'
               '<button class="plain">退出登录</button></form>') if admin else ''
    heading = f'<div class="heading"><h1>{title}</h1><small>邻境管理中心</small></div>' if admin else ''
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} · 邻境</title>
    <style>{PILOT_CSS}</style></head><body class="v-{view} {'internal' if admin else 'public'}">
    <aside><a class="brand" href="/"><i>{icon('pin')}</i>邻境 <small>LINJING</small></a>
    <button id="toggle" aria-controls="menu" aria-expanded="false">{icon('menu')} 导航</button>
    <nav id="menu" aria-label="主导航">{navigation}</nav>
    <div class="campus">邻境<br><span>{"龙岗区（含校园周边）" if district else "深圳 · 龙岗区"}</span></div></aside>
    <div class="workspace"><header><span>管理中心 <b>/</b> {title}</span>{account}</header>
    <main id="content">{message}{heading}{content}</main></div><script>{SCRIPT}</script></body></html>"""


SCRIPT = """
if (document.querySelector('.notice-card[data-state=active]')) {
  const refreshNotices = async () => {
    try {
      const response = await fetch(location.href, {cache:'no-store'});
      if (!response.ok) return;
      const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
      document.querySelectorAll('.notice-card[data-state=active]').forEach(card => {
        const updated = doc.querySelector('.notice-card[data-source="' + card.dataset.source + '"]');
        if (updated && updated.dataset.state !== 'active') card.replaceWith(updated);
      });
      for (const selector of ['#notice-history','a[href*="view=candidates"] .nav-count']) {
        const updated = doc.querySelector(selector), current = document.querySelector(selector);
        if (updated && current) current.replaceWith(updated);
        else if (updated) document.querySelector('nav a[href*="view=candidates"]')?.append(updated);
      }
      if (doc.querySelector('.notice-card[data-state=active]')) setTimeout(refreshNotices, 2000);
    } catch (_) { /* Manual refresh remains available. */ }
  };
  setTimeout(refreshNotices, 1500);
}

document.querySelectorAll('.reverse-homes').forEach(box => {
  const search = box.querySelector('input'), radius = box.querySelector('select');
  const pages = box.querySelector('.reverse-pages');
  const [back, next] = pages.querySelectorAll('button');
  const rows = [...box.querySelectorAll('li[data-metres]')];
  let page = 0;
  function show(index) {
    const term = search.value.trim().toLowerCase();
    const hits = rows.filter(row => Number(row.dataset.metres) <= Number(radius.value) &&
      row.firstElementChild.textContent.toLowerCase().includes(term));
    const count = Math.ceil(hits.length / 8);
    page = Math.max(0, Math.min(index, count - 1));
    rows.forEach(row => row.hidden = true);
    hits.slice(page * 8, page * 8 + 8).forEach(row => row.hidden = false);
    pages.firstElementChild.textContent = hits.length ? hits.length + ' 个 · ' + (page + 1) + '/' + count + ' 页' : '没有匹配的小区';
    back.disabled = page === 0;
    next.disabled = page + 1 >= count;
  }
  search.oninput = radius.onchange = () => show(0);
  back.onclick = () => show(page - 1);
  next.onclick = () => show(page + 1);
  box.querySelector('.reverse-controls').hidden = pages.hidden = false;
  show(0);
});

const atlas=document.querySelector('.atlas');
if(atlas){
  atlas.querySelectorAll('dialog').forEach(dialog=>document.body.append(dialog));
  const form=atlas.querySelector('.filters');
  form.addEventListener('change',()=>form.requestSubmit());
  form.addEventListener('submit',()=>form.setAttribute('aria-busy','true'));
  document.getElementById('mobile-switch').onclick=()=>document.body.classList.add('show-map');
  document.getElementById('back-list').onclick=()=>document.body.classList.remove('show-map');
  document.querySelectorAll('.locate-place').forEach(btn=>btn.addEventListener('click',()=>{
    if(!btn.onclick)btn.closest('li').querySelector('[data-open]').click();
  }));
  document.querySelectorAll('.location-diagram a').forEach(link=>link.addEventListener('click',e=>{
    e.preventDefault();document.querySelector(link.getAttribute('href')+' [data-open]')?.click();
  }));
  if(!document.getElementById('live-map')){
    document.querySelector('.canvas').classList.add('offline');
    document.getElementById('live-mode').title='当前为离线位置示意，高德实时查找需联网配置';
  }
  document.querySelectorAll('dialog').forEach(dialog=>dialog.addEventListener('click',e=>{
    if(e.target!==dialog)return;
    const r=dialog.getBoundingClientRect();
    if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();
  }));
}
// The original select keeps the form field and remains usable without popover support.
if (typeof HTMLElement.prototype.showPopover === 'function') {
  document.querySelectorAll('.finder .filters select').forEach((select, index) => {
    const searchable = select.name === 'community';
    const options = Array.from(select.options);
    const trigger = document.createElement('button');
    const panel = document.createElement('div');
    const list = document.createElement('div');
    const display = document.createElement('span');
    const search = searchable ? document.createElement('input') : null;
    trigger.className = 'map-picker-trigger';
    trigger.type = 'button';
    trigger.setAttribute('aria-expanded', 'false');
    panel.id = 'map-picker-' + index;
    trigger.setAttribute('aria-controls', panel.id);
    trigger.setAttribute('popovertarget', panel.id);
    trigger.append(display);
    const renderTrigger = () => {
      display.textContent = select.selectedOptions[0].text;
      trigger.setAttribute('aria-label', select.getAttribute('aria-label') + '：' + display.textContent);
    };
    renderTrigger();
    panel.className = 'map-picker-menu';
    panel.setAttribute('popover', 'auto');
    list.className = 'map-picker-options';
    if (search) {
      search.type = 'search';
      search.placeholder = '搜索小区名称';
      search.setAttribute('aria-label', '搜索小区名称');
      panel.append(search);
    }
    panel.append(list);
    const optionButtons = [];
    options.forEach(option => {
      const item = document.createElement('button');
      item.type = 'button';
      item.textContent = option.text;
      item.setAttribute('aria-pressed', String(option.selected));
      item.addEventListener('click', () => {
        const changed = select.value !== option.value;
        select.value = option.value;
        renderTrigger();
        panel.hidePopover();
        trigger.focus();
        if (changed) select.dispatchEvent(new Event('change', {bubbles:true}));
      });
      optionButtons.push(item);
      list.append(item);
    });
    const empty = document.createElement('p');
    empty.hidden = true;
    empty.textContent = '没有匹配的小区';
    list.append(empty);
    if (search) search.addEventListener('input', () => {
      const query = search.value.trim().toLowerCase();
      optionButtons.forEach((button, position) => {
        button.hidden = !options[position].text.toLowerCase().includes(query);
      });
      empty.hidden = optionButtons.some(button => !button.hidden);
      list.scrollTop = 0;
    });
    panel.addEventListener('keydown', event => {
      if (!['ArrowDown', 'ArrowUp'].includes(event.key)) return;
      event.preventDefault();
      const visible = optionButtons.filter(button => !button.hidden);
      const current = visible.indexOf(document.activeElement);
      if (visible.length) {
        const next = current < 0 ? 0 : (current + (event.key === 'ArrowDown' ? 1 : -1) + visible.length) % visible.length;
        visible[next].focus();
      }
    });
    panel.addEventListener('toggle', () => {
      const isOpen = panel.matches(':popover-open');
      trigger.setAttribute('aria-expanded', String(isOpen));
      if (!isOpen) return;
      if (search) search.focus({preventScroll:true});
      else optionButtons[select.selectedIndex].focus();
    });
    trigger.addEventListener('click', () => {
      if (panel.matches(':popover-open')) return;
      if (search) { search.value = ''; search.dispatchEvent(new Event('input')); }
      const rect = (searchable ? trigger.closest('label') || trigger : trigger).getBoundingClientRect();
      const width = Math.min(innerWidth - 24, searchable ? Math.max(240, rect.width) : Math.max(138, rect.width));
      const bottomSpace = innerHeight - rect.bottom - 12;
      const upwards = bottomSpace < 160 && rect.top > bottomSpace;
      panel.style.width = width + 'px';
      panel.style.left = Math.max(12, Math.min(rect.left, innerWidth - width - 12)) + 'px';
      panel.style.maxHeight = Math.max(110, Math.min(365, upwards ? rect.top - 16 : bottomSpace)) + 'px';
      panel.style.top = upwards ? 'auto' : (rect.bottom + 6) + 'px';
      panel.style.bottom = upwards ? (innerHeight - rect.top + 6) + 'px' : 'auto';
      optionButtons.forEach((button, position) => button.setAttribute('aria-pressed', String(position === select.selectedIndex)));
    });
    window.addEventListener('resize', () => { if (panel.matches(':popover-open')) panel.hidePopover(); });
    select.hidden = true;
    select.after(trigger);
    document.body.append(panel);
  });
}
const feedbackDraft = document.getElementById('feedback-draft');
function setupFeedbackCommunitySearch(form, cards) {
  const query = form.querySelector('#feedback-community-query');
  const results = form.querySelector('#feedback-community-results');
  const current = form.querySelector('#feedback-community-name');
  const message = form.querySelector('#feedback-community-message');
  const clear = form.querySelector('.feedback-community-clear');
  const apply = form.querySelector('button[type="submit"]');
  const field = form.elements.community;
  const applied = field.value;
  const nearbyResults = form.closest('#feedback-nearby').querySelector('#feedback-nearby-results');
  const communities = JSON.parse(form.querySelector('script[type="application/json"]').textContent);
  let selected = applied;
  query.value = '';
  query.readOnly = false;
  clear.hidden = false;

  const setSelection = (id, name) => {
    selected = field.value = String(id);
    current.textContent = name;
    apply.disabled = !selected;
    cards.forEach(card => { card.disabled = selected !== applied; });
    nearbyResults.hidden = selected !== applied;
  };
  const showMessage = text => {
    message.textContent = text;
    message.hidden = !text;
  };
  const closeResults = () => {
    results.replaceChildren();
    results.hidden = true;
  };
  const renderMatches = () => {
    closeResults();
    const keyword = query.value.trim().toLowerCase();
    const matches = communities.filter(([, name]) => name.toLowerCase().includes(keyword));
    if (!matches.length) {
      showMessage('没有找到匹配的小区，请换个关键词。');
      return;
    }
    showMessage(keyword ? '找到 ' + matches.length + ' 个小区，请选择。' : '');
    const items = matches.map(([id, name]) => {
      const row = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = name;
      button.addEventListener('click', () => {
        setSelection(id, name);
        query.value = name;
        closeResults();
        showMessage(selected === applied ? '' : '点击“查看附近网点”更新第二步。');
        query.focus();
      });
      row.append(button);
      return row;
    });
    results.append(...items);
    results.hidden = false;
  };
  const search = () => {
    setSelection('', '未选择');
    renderMatches();
  };
  query.addEventListener('input', search);
  const openEmptyPicker = () => {
    if (!query.value.trim() && results.hidden) renderMatches();
  };
  query.addEventListener('focus', openEmptyPicker);
  query.addEventListener('click', openEmptyPicker);
  form.addEventListener('focusout', event => {
    if (!form.contains(event.relatedTarget)) closeResults();
  });
  clear.addEventListener('click', () => {
    query.value = '';
    search();
    query.focus();
  });
  form.addEventListener('submit', event => {
    if (!selected || field.value !== selected) event.preventDefault();
  });
  query.addEventListener('keydown', event => {
    if (event.isComposing) return;
    if (event.key === 'ArrowDown' && !results.hidden) {
      event.preventDefault();
      results.querySelector('button').focus();
    }
    if (event.key === 'Escape' && !results.hidden) {
      event.preventDefault();
      closeResults();
      showMessage('继续输入以查找小区。');
    }
  });
  results.addEventListener('keydown', event => {
    const row = event.target.closest('li');
    if (!row) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      query.focus();
      closeResults();
      showMessage('继续输入以查找小区。');
    } else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
      event.preventDefault();
      const next = event.key === 'ArrowUp' ? row.previousElementSibling : row.nextElementSibling;
      if (next) next.querySelector('button').focus();
      else if (event.key === 'ArrowUp') query.focus();
    }
  });
  return query;
}
if (feedbackDraft) {
  const draft = JSON.parse(feedbackDraft.textContent);
  const tab = ['address','closure','missing'].includes(draft.tab) ? draft.tab : 'address';
  document.getElementById('fb-' + tab).checked = true;
  const form = document.querySelector('#panel-' + tab + ' form');
  for (const key of ['place_id','community','address','reason','description']) {
    const field = form.elements.namedItem(key);
    if (field && draft[key]) field.value = draft[key];
  }
  const picker = document.getElementById('feedback-nearby');
  if (picker) {
    const forms = Array.from(document.querySelectorAll('.feedback-target-form'));
    const filters = picker.querySelector('.feedback-community-form');
    const cards = Array.from(picker.querySelectorAll('[data-feedback-target]'));
    const communitySearch = setupFeedbackCommunitySearch(filters, cards);
    const activeTab = () => document.querySelector('input[name="fb-tab"]:checked').value;
    const activeForm = () => forms.find(item => item.dataset.feedbackMode === activeTab());
    const showPicker = () => {
      for (const item of forms) {
        item.hidden = true;
        item.elements.place_id.value = '';
        item.querySelector('[data-feedback-description]').replaceChildren();
        item.querySelectorAll('input:not([type="hidden"]), textarea').forEach(field => {
          field.value = '';
          field.dispatchEvent(new Event('input'));
        });
      }
      picker.hidden = false;
    };
    const syncMode = () => {
      const closure = activeTab() === 'closure';
      const mode = closure ? 'closure' : 'address';
      filters.elements.feedback_tab.value = mode;
      picker.querySelectorAll('a[href*="bank_page="]').forEach(link => {
        const url = new URL(link.href);
        url.searchParams.set('feedback_tab', mode);
        link.href = url.pathname + url.search + url.hash;
      });
      cards.forEach(card => {
        card.textContent = closure ? '选择这家网点报告停业' : '选择这家网点纠错';
      });
    };
    syncMode();
    picker.hidden = Boolean(activeForm() && !activeForm().hidden);
    cards.forEach(card => card.addEventListener('click', () => {
      const item = activeForm();
      if (!item) return;
      const description = card.parentElement.querySelector('.feedback-place-description');
      item.elements.place_id.value = card.dataset.feedbackTarget;
      item.querySelector('[data-feedback-description]').replaceChildren(description.cloneNode(true));
      item.hidden = false;
      picker.hidden = true;
      item.querySelector('[data-feedback-selection]').focus();
    }));
    forms.forEach(item => item.querySelector('[data-feedback-reset]').addEventListener('click', () => {
      showPicker();
      communitySearch.focus();
    }));
    document.querySelectorAll('input[name="fb-tab"]').forEach(toggle => toggle.addEventListener('change', () => {
      showPicker();
      syncMode();
    }));
  }
  document.querySelectorAll('output[data-count]').forEach(counter => {
    const field = document.getElementById(counter.dataset.count);
    const update = () => { counter.value = field.value.length + ' / ' + field.maxLength; };
    field.addEventListener('input', update);
    update();
  });
}
const clueForm = document.querySelector('.compose form');
if (clueForm) {
  const link = document.querySelector('.edit-place');
  const {description, community} = clueForm.elements;
  function updateClue() {
    clueForm.querySelector('output').value = description.value.length + ' / ' + description.maxLength;
    const target = new URL(link.href);
    target.searchParams.set('community', community.value);
    link.href = target.href;
  }
  clueForm.addEventListener('input', updateClue);
  window.addEventListener('pageshow', updateClue);
}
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
  if(['approve','accept','reject','rejected','resolved'].includes(b.value)&&b.name==='decision'&&!confirm('确认执行「'+b.innerText+'」？')){e.preventDefault();return;}
  if(e.target.dataset.busy){e.preventDefault();return;}
  e.target.dataset.busy='1';
  b.setAttribute('aria-busy','true');
  b.innerText='处理中…';
});
window.addEventListener('pageshow',e=>{if(e.persisted)location.reload();});
"""

PILOT_CSS = """
:root{--navy:#182e29;--blue:#205c4b;--teal:#286652;--line:#e2e7e4;--muted:#65716b;--pale:#edf4ee;--bg:#f6f7f4;--rail:214px}
*{box-sizing:border-box}
body{margin:0;color:#1c2825;background:var(--bg);font:14px/1.6 "Segoe UI","Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
[hidden]{display:none!important}
a,summary{color:var(--blue);cursor:pointer;text-decoration:none}
a:hover,summary:hover{color:var(--teal)}
:focus-visible{outline:3px solid #659e84;outline-offset:2px}
.icon{width:19px;height:19px;vertical-align:middle;flex:none}
h1,h2,h3,h4,p,ol,ul,figure{margin:0}
h1{font-size:25px;letter-spacing:.04em}
h2{font-size:17px}h3{font-size:16px;margin-block:12px 6px}h4{font-size:14px}
p{margin:8px 0;color:var(--muted)}
small,footer,figcaption,.place-type,.query-help,.map-status,#map-tools p,#amap-live-search p{color:var(--muted);font-size:13px}
aside{position:fixed;inset:0 auto 0 0;width:var(--rail);background:linear-gradient(165deg,#18392f,#122721 85%);display:flex;flex-direction:column;padding:24px 14px;color:white;overflow:auto;z-index:99}
.brand,.brand i,aside a,header a,.heading small,header form,.row,.heading,header,.bar,.list-pager,.legend,.place-head,.place-meta{display:flex;align-items:center;gap:10px}
.brand,.brand:hover{font-size:23px;font-weight:700;color:white;padding-left:10px;letter-spacing:2px}
.brand small{font-size:10px;color:#a5c7ec;letter-spacing:.15em;align-self:end;margin-bottom:5px}
.brand i{background:#30624f;border-radius:13px 13px 13px 4px;padding:8px;transform:rotate(-5deg)}
.brand .icon{width:23px;height:23px}
#menu small{display:block;padding:38px 16px 12px;color:#99b7d7;letter-spacing:.13em}
#menu a{padding:12px 15px;border-radius:8px;color:#dce9fa;margin:4px 0;gap:14px;font-weight:500}
#menu a:hover{background:#ffffff15}
#menu a[aria-current]{background:#2d5145;color:white;box-shadow:inset 3px 0 #adcfaa}
#menu a[aria-current] .icon{color:#d4eacb}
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
input,select,textarea,button,.plain,.list-pager a,.list-pager b,.map-popup a{font:inherit;border:1px solid #dce2dd;border-radius:7px;background:white;color:#1c2825;padding:8px 11px;max-width:100%;min-height:40px;min-width:0}
input,select,textarea{width:100%;font-size:14px}input[type=checkbox]{width:17px;min-height:17px;accent-color:var(--blue)}
textarea{min-height:88px;resize:vertical}
button,.plain,.list-pager a,.list-pager b,.map-popup a{display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:8px 15px;cursor:pointer;font-weight:600;line-height:1.4}
button,.list-pager b,.map-popup a{color:white;background:var(--blue);border-color:transparent}
button:hover,.map-popup a:hover{background:#174437;color:white}
button:disabled,button[aria-busy]{opacity:.55;cursor:wait}button:disabled{cursor:default}
button.light,.locate-place,#map-tools button,#amap-search-clear,#amap-live-pager button{background:var(--pale);color:#245744;border:1px solid #d3e1d8;font-size:13px;min-height:34px;padding:7px 11px}
.plain:hover,button.light:hover,.list-pager a:hover,.locate-place:hover{color:#1a493b;background:#e5efe9}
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
.bank-badge,.count{color:#225845;background:#e5f0e8}.atm,.atm-badge,.tag{background:#fff4de;color:#87530b}
.verification-state,.verification-evidence{font-size:12px;line-height:1.7}
.place-result details{font-size:13px}.place-result summary{color:#375979}
.locate-place{width:100%;margin-top:10px}
.map-shell{border:1px solid var(--line);border-radius:9px}
#live-map{height:clamp(330px,48vh,620px);width:100%;border-radius:8px;overflow:hidden}
.live-pin{height:32px;width:32px;min-height:32px;font-size:13px;box-shadow:0 3px 9px #22302c42;border-radius:50%;border:2px solid white;padding:0}
.live-pin.community{background:#286652}.live-pin.atm{background:#b56d08;color:white}
.live-pin.hot,.live-pin:hover{outline:4px solid #22302c44}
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
.amap-result{display:grid;width:100%;text-align:left;justify-content:stretch;padding:11px 6px;background:white;color:#1c2825;border-radius:0;border-top:1px solid var(--line)}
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
th{background:#f6f7f4;font-weight:600;color:#49627c;font-size:13px}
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
.statistics-bars{padding:0;list-style:none;display:grid;gap:12px;margin:16px 0}
.statistics-bars li{display:grid;grid-template-columns:minmax(0,1fr) minmax(68px,.8fr) auto;gap:8px;align-items:center}
.statistics-bars strong{overflow-wrap:anywhere}.statistics-bars meter{width:100%}
.statistics-bars span{font-size:.8rem;color:var(--muted);text-align:right}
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

/* Shared public navigation */
.public{--rail:0px;--top:62px}
.public aside{position:relative;inset:auto;display:flex;flex-direction:row;align-items:center;width:100%;height:var(--top);padding:0 30px;background:white;border-bottom:1px solid var(--line);overflow:visible}
.public .brand{color:#1d362d;gap:9px;padding:0;white-space:nowrap}
.public .brand i{background:var(--blue);color:white;border-radius:12px;padding:7px}
.public .brand small{color:#657970;letter-spacing:2px}
.public #menu{display:flex;flex:1;align-items:center;gap:32px;margin-left:6vw;height:100%}
.public #menu a{font-weight:500;font-size:14px;color:#57635e;gap:7px;padding:0;margin:0;height:100%;border:0;border-radius:0}
.public #menu a:hover{color:var(--blue)}
.public #menu a[aria-current]{box-shadow:inset 0 -3px var(--blue);background:none;color:var(--blue);font-weight:700}
.public #menu a .icon{color:inherit;width:17px}
.public #menu a:last-of-type{margin-left:auto}
.public #menu form{margin:0}.public #menu .text-btn{white-space:nowrap}
.public .campus,.public #menu small,.public header,.v-explore .heading{display:none}
.public #toggle{background:var(--pale);color:var(--blue)}
.text-btn,button.text-btn:hover{border:0;background:none;padding:4px 0;min-height:28px;font-size:13px;font-weight:500;color:#566960}
button.text-btn:hover{color:#132e23}
.text-btn svg{width:16px}
/* Only the rows scroll. Map and filters stay in the viewport. */
.v-explore{height:100vh;height:100dvh;overflow:hidden}
.v-explore .workspace{height:calc(100% - var(--top))}
.v-explore main{display:flex;flex-direction:column;gap:0;padding:0;height:100%;max-width:none}
.v-explore .notice{border-radius:0;padding:7px 20px;background:#fff1df;color:#613c13;flex:none}
.atlas{flex:1;min-height:0;display:grid;grid-template-columns:clamp(365px,30vw,423px) minmax(0,1fr);grid-template-rows:100%;gap:16px;padding:16px;background:#f4f6f3}
.finder,.canvas{border:1px solid #e2e7e2;border-radius:18px;overflow:hidden;box-shadow:0 1px 5px #23382b0d}
.finder{background:white;display:flex;flex-direction:column;min-width:0;min-height:0;z-index:2;--pad:21px}
.find-top,.finder-foot,.caption,.modes,.tune{display:flex;align-items:center;justify-content:space-between}
.find-top{padding:22px var(--pad) 14px}
.find-top h1{font-size:21px;color:var(--blue)}
.finder form.filters{display:grid;grid-template-columns:minmax(0,1fr) 46px;gap:10px 0;margin:0;padding:0 var(--pad) 14px}
.finder .filters label{height:46px;display:flex;align-items:center;gap:7px;background:#f4f6f3;padding:0 10px 0 12px;color:#3f6455;border:0;border-radius:10px 0 0 10px}
.finder .filters label select{background:none;color:#14291f;border:none;font-weight:600;padding:0 10px 0 0;font-size:15px;height:100%;flex:1;border-radius:0}
.finder .filters label:hover{box-shadow:inset 0 0 0 1px #7ba791}
.finder .filters label:focus-within{outline:2px solid var(--blue);outline-offset:-2px;background:white}
.finder .filters label select:focus{outline:none}
.finder .filters button{grid-column:2;border-radius:0 10px 10px 0;padding:0;height:46px}
.tune{grid-column:1/-1;gap:8px}
.tune select{font-size:13px;background:#f4f6f3;border:0;border-radius:8px;min-height:34px;color:#38473f;padding:4px 8px;flex:1.2 1 0}
.tune select:first-child{flex:.88 1 0}
.modes{gap:4px;margin:0 var(--pad);padding:4px;border-radius:10px;background:#edf2ee}
.modes button{flex:1;color:#52645a;border:0;background:none;padding:0 6px;min-height:32px;border-radius:7px;font-size:14px;white-space:nowrap}
.mode-tabs{display:flex;flex:1;position:relative;isolation:isolate;min-width:0}
.mode-tabs:before{content:'';position:absolute;inset:0 50% 0 0;border-radius:7px;background:white;box-shadow:0 1px 5px #182a2226;z-index:-1}
.mode-tabs:has(#live-mode[hidden]):before{right:0}
.real .mode-tabs:before{transform:translateX(100%)}
.modes button[aria-pressed=true]{color:var(--blue)}
.mode-tabs button:enabled:hover{color:#123d30;background:#205c4b0a}
.caption,.finder-foot{padding:12px var(--pad);font-size:12px;color:#69756f}
.finder-foot{border-top:1px solid var(--line);margin-top:auto}
.saved-places,#amap-live-results{display:flex;flex:1;min-height:0;flex-direction:column;margin:0;padding:0;border:none;border-radius:0;box-shadow:none}
.finder.real .saved-places,.finder.real .filters{display:none}
.results-list,#amap-search-results{position:relative;display:block;overflow:auto;overscroll-behavior:contain;scrollbar-width:thin;scrollbar-color:#c8d4cc transparent;min-height:0;padding:0;margin:0;flex:0 1 auto}
.results-list{padding-inline:10px}
.finder .place-result{border:0;border-radius:11px;padding:0;box-shadow:none;position:relative}
.finder .place-result:after{content:'';position:absolute;bottom:0;left:var(--pad);right:var(--pad);height:1px;background:#edf0ed}
.finder .place-result.selected,.finder .amap-result.selected{background:#e6f3eb;box-shadow:inset 3px 0 var(--blue)}
.finder .place-result.selected:after{display:none}
.finder :is(.place-result,.amap-result):is(:hover,.preview):not(.selected){background:#eff6f1;color:#18392f}
.place-result:is(.preview,.selected) .num{background:var(--blue);color:white}
.place-result:is(.preview,.selected) .num.atm{background:#945619}
.place-result:is(.preview,.selected) .more{font-weight:700}
.finder .locate-place{display:grid;grid-template-columns:26px minmax(0,1fr) auto;align-items:start;gap:11px;padding:18px 11px;text-align:left;background:none;color:#1a2822;border:none;border-radius:0;margin:0}
.num{width:25px;height:25px;border-radius:9px;background:#e0eee6;color:#22523e;font-size:13px;display:grid;place-items:center}
.num.atm{background:#f7ecdc;color:#8f5723}
.place-title{display:grid;gap:6px;line-height:1.55}
.place-title strong{font-size:14px;font-weight:600;overflow-wrap:anywhere}
.place-title span{font-weight:400;font-size:13px;color:#67736c;text-overflow:ellipsis;overflow:hidden;white-space:nowrap}
.finder .place-distance{color:#243a30;font-size:13px;font-weight:600;padding-top:3px}
.finder .more{position:absolute;bottom:10px;right:12px;padding:5px 0 5px 10px;min-height:30px;background:none;border:0;color:var(--blue);font-size:12px;font-weight:500}
.more:after{content:'›';font-size:16px}
.v-explore dialog{line-height:1.7;padding:26px}
.v-explore dialog>details{border-top:1px solid var(--line);padding:8px 0}
.v-explore dialog>form[method=dialog]{margin:0;float:right;margin-left:8px}
.v-explore dialog .plain{min-height:30px;padding:4px 9px}
.v-explore dialog ul{padding-left:18px}.v-explore dialog ul li{margin-bottom:6px}
.finder .list-pager,#amap-live-pager{flex:none;border:0;box-shadow:none;border-top:1px solid var(--line);border-radius:0;padding:12px var(--pad)}
.finder .list-pager span{width:100%}
.finder .amap-result{padding:14px var(--pad);border-bottom:1px solid var(--line);border-top:0}
.finder #amap-live-search{border:0;padding:12px var(--pad) 0;gap:9px}
.live-scope,.clue-meta{display:flex;align-items:center;justify-content:space-between;width:100%;color:#566960;font-size:13px}
.live-scope span,.edit-place,.feedback-layout h2{display:flex;align-items:center;gap:8px}
.live-scope .icon,#amap-live-search button .icon{width:16px;height:16px}
.live-scope #amap-search-clear{min-height:30px;padding:0 4px;background:none;border:0;font-weight:500}
.live-scope #amap-search-clear:hover{color:#174437;text-decoration:underline}
#amap-live-search [data-amap-search]{flex:1;border-radius:10px;background:white;color:#445950;border:1px solid var(--line);font-size:14px}
#amap-live-search [aria-pressed=true]{background:#e8f4ed;color:#15543f;border-color:#8ebaa7}
#amap-live-search [data-amap-search]:hover{border-color:var(--blue)}
.v-feedback main{max-width:1150px;padding-top:32px}
.feedback-layout{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:20px;align-items:start}
.feedback-layout .surface{padding:26px;border-radius:18px}
.feedback-layout h2{margin:0;font-size:17px}
.compose form[action]{display:grid;margin:24px 0;gap:18px;align-items:stretch}
.compose label{color:#253c32;font-size:14px;gap:8px}
.compose :is(select,textarea){border-radius:10px;padding:12px;background:#fafbf9;color:#1f3329}
.compose textarea{min-height:132px;line-height:1.7}
.clue-meta{margin-top:-12px}
.clue-meta output{font-variant-numeric:tabular-nums}
.compose button{border-radius:10px;padding:10px 18px}
.compose button .icon{color:inherit;margin:0}
.edit-place{padding:16px;background:#eef5f0;border-radius:12px;gap:14px}
.edit-place:hover{background:#e2efe7}
.edit-place small{display:block;margin-top:3px}
.edit-place>.icon:last-child{margin-left:auto}
.updates{display:grid;gap:16px;min-width:0}
.activity>p:first-of-type{font-size:13px;color:var(--teal);margin:6px 0 16px}
.activity>p:last-child{border-top:1px solid var(--line);padding-top:18px;margin-bottom:0;font-size:14px}
@media(max-width:820px){
  .feedback-layout{grid-template-columns:minmax(0,1fr);gap:14px}
  .feedback-layout .surface{padding:18px}
  .v-feedback main{padding-top:16px}
  .compose .row button{flex:auto}
}
#amap-search-status:empty{display:none}
.canvas{position:relative;min-height:0;background:#eef2ec;isolation:isolate}
.canvas .map-shell,.canvas #live-map{width:100%;height:100%;min-height:0;border:0;border-radius:0}
.canvas .map-status:not(:only-child){position:absolute;top:16px;left:18px;max-width:60%;background:white;border-radius:8px;pointer-events:none}
.canvas:has(#map-tools:not([hidden])) .map-status{width:1px;height:1px;overflow:hidden;clip-path:inset(50%);padding:0}
.canvas .legend,#map-tools,#back-list,#mobile-switch,#layers[open],#map-fallback{background:white;box-shadow:0 3px 14px #243d3224;border:1px solid #152c2314;border-radius:10px}
.canvas .legend{position:absolute;top:16px;left:18px;margin:0;padding:11px 15px;border-radius:24px;font-weight:500;pointer-events:none}
.canvas .legend span:first-child:before{background:#253430}
.canvas .live-pin.community{background:#253430}
.canvas .live-pin.atm,.canvas .legend span:last-child:before{background:#a5692d}
.canvas .live-pin{box-shadow:0 2px 7px #112b2345}
.canvas .live-pin:is(.hot,.chosen){outline:0;box-shadow:0 0 0 5px #205c4b36,0 5px 14px #112b2355}
.canvas .live-pin.hot:not(.chosen):after{
  content:attr(data-label);position:absolute;bottom:calc(100% + 9px);left:50%;transform:translateX(-50%);
  white-space:nowrap;max-width:min(230px,55vw);overflow:hidden;text-overflow:ellipsis;
  padding:7px 12px;background:#193c32;color:white;border-radius:9px;box-shadow:0 4px 16px #172f2c30;
  pointer-events:none;font-size:13px
}
.canvas .live-pin{position:relative}
.canvas:has(.map-popup) .live-pin.hot:after{display:none}
.canvas #map-tools{position:absolute;right:16px;top:16px;display:flex;flex-direction:column;align-items:stretch;gap:0;padding:3px;width:46px;border-radius:14px}
.canvas #map-tools button,#layers summary{display:grid;place-items:center;font-size:13px;background:white;border:0;color:#223d31;padding:7px;min-height:34px;border-radius:9px;cursor:pointer}
.canvas #map-tools button:hover,#layers summary:hover{background:#f0f4f0}
.canvas #zoom-in,.canvas #zoom-out{font-size:21px!important;line-height:1}
#layers summary{list-style:none}
#layers[open]{position:absolute;right:0;top:112px;width:min(300px,86vw);padding:12px;max-height:calc(100dvh - 230px);overflow:auto}
#layers[open] summary{display:flex;justify-content:flex-end;color:var(--blue)}
#layers[open] label{margin:8px}
#layers[open] #map-box-status{white-space:normal;padding:4px}
#map-fallback{position:absolute;bottom:18px;right:18px;padding:3px 10px;max-width:min(430px,90%);max-height:72%;overflow:auto;font-size:12px}
#map-fallback summary{color:var(--muted)}
.canvas.offline #map-fallback,.canvas.offline .map-shell{position:static;background:transparent;box-shadow:none;max-width:100%;max-height:none;overflow:auto;padding:0;border:0}
.canvas.offline .legend,.canvas.offline #map-fallback summary{display:none}
.canvas.offline .map-status:not(:only-child),.canvas.offline .map-status{position:static;max-width:none}
.canvas.offline .location-diagram svg{max-height:65vh}
.atlas:has(.real) :is(#layers,.legend){display:none}
#mobile-switch,#back-list{display:none}
@media(min-width:901px){.public #toggle[aria-expanded=false]+nav{display:flex}.public #toggle{display:none}}
@media(max-width:900px){
.public{--top:58px}.public aside{padding:0 15px;justify-content:space-between}
.public #toggle{display:flex;padding:7px 10px;min-height:34px}
.public #menu{position:absolute;top:100%;left:0;width:100%;height:auto;padding:12px 18px;background:white;box-shadow:0 12px 16px #132d2614;display:grid;gap:4px;margin:0}
.public #menu a,.public #menu a:last-of-type{margin:0;padding:10px 4px;height:auto}
.public #menu a[aria-current]{box-shadow:none}
.atlas{grid-template-columns:1fr;position:relative;padding:0}
.canvas,.finder{position:absolute;inset:8px;border-radius:14px}
.canvas,.show-map .finder{visibility:hidden;pointer-events:none}
.show-map .canvas{visibility:visible;pointer-events:auto}
.finder{display:flex}
.v-explore dialog[open]{max-height:90dvh}
.finder{--pad:18px}
.find-top{padding-top:14px}
#mobile-switch,#back-list{display:block;background:var(--blue);color:white;min-height:34px;font-size:13px;padding:7px 12px}
#mobile-switch{margin-left:auto;align-self:start}
.finder{position:absolute}
.finder .modes{min-height:41px}
.finder .modes #mobile-switch{flex:0 0 auto;background:var(--blue);color:white}
#back-list{position:absolute;bottom:34px;left:12px}
.canvas #map-tools{top:12px;right:10px}
.canvas .legend{left:10px;top:12px;padding:9px;gap:10px}
.canvas #map-fallback{right:10px}
.canvas #map-fallback[open]{bottom:83px}
.canvas .map-status:not(:only-child){top:62px}
.canvas:has(.map-popup) #map-tools,.canvas:has(.map-popup) .legend{visibility:hidden}
#layers[open]{top:108px}
.finder .locate-place{gap:8px;padding-block:16px}
.finder .more{bottom:8px}
}
@media(max-width:370px){
.finder{--pad:12px}.tune{gap:4px}.tune select{font-size:12px;padding-inline:4px}
.place-title strong{font-size:14px}.modes button{font-size:13px}
}
@media(min-height:641px) and (max-height:810px){
.finder .locate-place{padding-block:13px}.finder .more{bottom:5px}
.find-top{padding-block:13px 8px}.finder-foot,.caption{padding-block:7px}
}
@media(max-height:640px){
.find-top{padding-block:5px}.finder form.filters{padding-bottom:8px;gap:4px 0}
.caption,.finder-foot{padding-block:4px}
.finder .locate-place{padding-block:12px}.finder .more{bottom:4px}
}
@media(max-height:470px){
.finder{overflow:auto}.finder .saved-places,.finder #amap-live-results{flex:none}
.finder .results-list,.finder #amap-search-results{overflow:visible}
}


/* Motion follows the current selection and never changes the map's hit areas. */
.v-explore dialog::backdrop{background:#132f2a52;backdrop-filter:blur(4px)}
.v-explore dialog[id^="detail-"]{margin:12px 12px 12px auto;height:calc(100dvh - 24px);max-height:none;border-radius:20px;width:min(452px,94vw)}
.v-explore dialog[id^="detail-"] h2{font-size:21px;line-height:1.45}
.v-explore dialog>details{padding:14px 0}
.v-explore dialog>details summary{display:flex;align-items:center;justify-content:space-between;font-weight:600;list-style:none}
.v-explore dialog>details summary:after{content:'';width:7px;height:7px;border:solid currentColor;border-width:0 1.5px 1.5px 0;transform:rotate(45deg);margin-right:5px}
.v-explore dialog>details[open] summary:after{transform:rotate(225deg)}
.v-explore dialog .service-info ul{padding:15px 16px;list-style:none;background:#f3f7f4;border-radius:12px}
.v-explore dialog .service-info li:last-child{margin-bottom:0}
.v-explore dialog>details[open] summary{margin-bottom:12px}
.v-explore dialog>details[open]>form{display:grid;gap:12px}
.v-explore dialog>details[open] input{margin-top:5px}
.v-explore dialog>details[open] label{display:block}
.v-explore dialog>details[open]>form button{justify-self:start}
.tune select:hover{box-shadow:inset 0 0 0 1px #7ba791}
.finder form[aria-busy=true] button .icon{display:none}
.finder form[aria-busy=true] button:before,#amap-live-results[aria-busy=true] #amap-search-status:before{
  content:'';display:inline-block;width:14px;height:14px;border-radius:50%;border:2px solid currentColor;border-right-color:transparent;vertical-align:middle
}
#amap-search-status:before{margin-right:8px}
@media(max-width:640px){
  .v-explore dialog[id^="detail-"]{margin:auto 0 0;width:100%;max-width:none;height:auto;max-height:87dvh;padding:20px;border-radius:20px 20px 0 0}
}
@keyframes enter-panel{from{opacity:0;transform:translateY(10px)}}
@keyframes enter-detail{from{opacity:0;transform:translateX(48px)}}
@keyframes enter-sheet{from{opacity:0;transform:translateY(40px)}}
@keyframes fade-in{from{opacity:0}}
@keyframes spin{to{transform:rotate(360deg)}}
@media(prefers-reduced-motion:no-preference){
  .public :is(button,select,.num,.place-result,.more:after,#menu a),.finder .filters label,.canvas #layers summary{
    transition:background-color .18s,color .18s,box-shadow .18s,transform .18s,opacity .18s
  }
  .public button:enabled:active:not(.locate-place,.amap-result,.live-pin){transform:scale(.96)}
  .public #menu a:hover .icon,.finder .more:hover:after{transform:translateX(3px)}
  .public #menu .icon{transition:transform .18s}
  .v-explore dialog>details summary:after{transition:transform .18s}
  .mode-tabs:before{transition:transform .28s cubic-bezier(.2,.8,.2,1)}
  .finder .place-result.preview .num,.canvas .live-pin.hot{transform:scale(1.12)}
  .canvas .live-pin.hot:after{animation:fade-in .15s}
  .finder .place-result,.finder .amap-result,.map-popup,#layers[open],.v-explore dialog[open],.v-explore dialog details[open]>:not(summary),.notice{
    animation:enter-panel .24s ease-out backwards
  }
  .finder :is(.place-result,.amap-result):nth-child(2){animation-delay:35ms}
  .finder :is(.place-result,.amap-result):nth-child(3){animation-delay:70ms}
  .finder :is(.place-result,.amap-result):nth-child(n+4){animation-delay:105ms}
  .v-explore dialog[open]::backdrop{animation:fade-in .22s}
  .v-explore dialog[open][id^="detail-"]{animation:enter-detail .3s cubic-bezier(.2,.8,.2,1)}
  .finder form[aria-busy=true] button:before,#amap-live-results[aria-busy=true] #amap-search-status:before{animation:spin .7s linear infinite}
  @media(max-width:900px){
    .show-map .canvas,.public #toggle[aria-expanded=true]+nav{animation:enter-panel .24s ease-out}
  }
  @media(max-width:640px){
    .v-explore dialog[open][id^="detail-"]{animation-name:enter-sheet}
  }
}

.reach{font-variant-numeric:tabular-nums;margin-bottom:20px}
.reach-tools,.reach-tools div,.reach-summary{display:flex;align-items:center;justify-content:space-between;gap:12px}
.reach-tools{font-size:14px;color:var(--muted);margin-bottom:14px}
.reach-tools div{background:#e6ebe7;padding:4px;border-radius:10px;gap:2px}
.reach-tools div a{padding:5px 19px;text-decoration:none;color:#486058;border-radius:7px}
.reach-tools a[aria-current=true]{background:white;color:#174e40;box-shadow:0 1px 4px #1232;font-weight:700}
.reach-grid{display:grid;grid-template-columns:1fr 1.15fr;gap:16px}
.reach .surface,.reach-summary{padding:22px 26px;margin:0;border-radius:16px}
.reach-summary{justify-content:center;gap:8%;background:linear-gradient(115deg,#133f36,#266050);color:white}
.reach h2{margin:0;font-size:17px}
.reach-summary h2,.reach-summary p{color:white}
.reach-summary p{margin:8px 0 0;color:#d3e7df}
.reach-summary b{font-size:32px;color:white}
.reach-ring{width:35%;max-width:144px;aspect-ratio:1;display:grid;place-items:center;border-radius:50%;background:conic-gradient(#acf1ca var(--share),#ffffff26 0)}
.reach-ring strong{display:grid;place-items:center;background:#194b40;width:85%;height:85%;border-radius:50%;font-size:clamp(21px,2.4vw,36px);color:white}
.reach ul{list-style:none;padding:0;margin:14px 0 0;display:grid;gap:10px}
.reach li,.reach-list>*{display:grid;align-items:center;gap:12px;font-size:14px}
.reach li{grid-template-columns:60px 1fr 56px}
.reach li strong{text-align:right}
.reach i{display:block;background:#edf2ef;height:10px;border-radius:6px;overflow:hidden}
.reach i b{display:block;height:100%;background:#609f8a;border-radius:inherit}
.reach li:nth-child(2) b{background:#175641}
.reach .reach-note{font-size:13px;color:var(--muted);margin:13px 2px 20px}
#breakdown{scroll-margin-top:84px}
.reach-list>*{grid-template-columns:1.3fr 1fr 1fr 22px;padding:13px 10px;border-bottom:1px solid #edf1ee}
.reach-list>div{background:#f5f7f5;color:var(--muted);font-size:13px}
.reach-list a{text-decoration:none;color:#203933}
.reach-list a:hover{background:#eef7f1}
.reach-list a span:last-of-type{display:flex;align-items:center;gap:20px}
.reach-list i{width:60%;height:7px}
@media(max-width:900px){.reach-grid{grid-template-columns:1fr}.reach-ring{max-width:110px}}
@media(max-width:620px){
.reach .surface,.reach-summary{padding:16px}
.reach>.reach-tools{flex-direction:column;align-items:stretch;font-size:13px}
.reach-tools div a{flex:1;text-align:center;padding:6px 2px}
.reach-list>*{grid-template-columns:1fr 88px 54px;padding:12px 0;gap:5px;font-size:13px}
.reach-list i,.reach-list svg{display:none}
.reach h2{font-size:16px}.reach-ring{width:32%}.reach-summary{gap:6%}
}

/* Community directory */
.v-homes main{max-width:1240px;padding-top:36px;gap:20px}
.v-homes .heading h1{font-size:28px;letter-spacing:0}
.directory{font-variant-numeric:tabular-nums}
.v-homes form.directory-search{display:grid;grid-template-columns:minmax(0,1fr) 148px 130px auto;align-items:center;gap:12px;margin:0;position:relative}
.directory-search>label{display:flex;align-items:center;gap:9px;background:white;border:1px solid #d8e0dc;border-radius:10px;padding:0 16px;color:#5f776b}
.directory-search>label:focus-within{outline:2px solid var(--blue)}
.directory-search>label input{border:0;padding:0;height:46px;outline:none;font-size:15px}
.directory-search>select,.directory-search>button{height:48px;border-radius:10px;font-size:15px}
.directory-search summary{display:flex;align-items:center;gap:7px;padding:10px;list-style:none;font-weight:600}
.directory-search summary::-webkit-details-marker{display:none}
.directory-search details[open]{grid-column:1/-1;padding:12px 18px;background:white;border:1px solid var(--line);border-radius:10px}
.directory-search:has(details[open]){grid-template-columns:minmax(0,1fr) 148px 130px}
.directory-search details[open] summary{padding:0 0 10px}
.directory-search details>div{display:grid;grid-template-columns:repeat(4,minmax(0,1fr)) auto;gap:12px;align-items:end;margin-bottom:8px}
.directory-summary{display:flex;align-items:center;gap:14px;margin:28px 0 12px}
.directory-summary strong{font-size:16px}
.directory-summary span{margin-left:auto;font-size:13px;color:#63726a}
.directory-list{border-radius:16px;background:white;border:1px solid var(--line);overflow:hidden}
.directory-list>ul{list-style:none;padding:0}
.natural-homes{margin:0 0 18px;padding:18px 20px;background:#fff;border:1px solid #dce6ea;border-radius:14px}
.natural-homes h2{margin:0 0 10px;font-size:1.125rem}
.natural-homes .natural-form{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:start;gap:8px 10px;margin:0}
.natural-form textarea{width:100%;min-width:0;min-height:44px;max-height:108px;box-sizing:border-box;
  field-sizing:content;resize:vertical;padding:10px 12px;font:inherit;line-height:1.5}
.natural-actions{display:flex;flex-wrap:wrap;gap:8px}
.natural-actions button,.natural-feedback .btn-primary{min-height:44px;margin:0;white-space:nowrap}
.natural-form small{grid-column:1/-1;margin:0;color:#405466}
.natural-homes ul{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 0;padding:0;list-style:none}
.natural-homes li{padding:5px 10px;border-radius:8px;background:#e9f0f7;color:#1c496d;overflow-wrap:anywhere}
.natural-feedback,.natural-applied{border-top:1px solid #dce6ea;margin:12px 0 0;padding-top:12px}
div.natural-feedback{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:10px}
.natural-applied p{margin:8px 0 0;color:#405466}
@media(max-width:600px){
  .natural-homes{padding:14px}
  .natural-homes .natural-form,div.natural-feedback{grid-template-columns:1fr}
  .natural-actions button{flex:1}
  .natural-feedback .btn-primary{justify-self:stretch;justify-content:center}
}
.directory-row{display:grid;grid-template-columns:minmax(0,1fr) 9% 9% 15% 172px;align-items:center;gap:12px;padding:17px 24px;border-bottom:1px solid #e9edea}
.directory-labels{padding-block:12px;background:#edf2ef;color:#52675c;font-size:13px;font-weight:500}
.directory-labels span:last-child{text-align:center}
li.directory-row:hover{background:#f8fbf9}
.home-id,.home-actions,.home-actions a{display:flex;align-items:center;gap:14px}
.home-id>span{display:grid;place-items:center;width:40px;height:40px;border-radius:11px;background:#eaf4ee;color:#2a6a54;flex:none}
.home-id .icon{width:22px;height:22px}
.home-id button,.home-actions button{padding:0;background:transparent;border:none;color:#1b3028;min-height:26px;text-align:left;font-size:16px}
.home-id button:hover,.home-actions button:hover{color:var(--blue);text-decoration:underline}
.home-id p{font-size:13px;color:#65736c;margin:3px 0 0}
.home-count b{font-size:17px;color:#243e34}
.home-count>span,.home-distance>span{display:none}
.home-actions{justify-content:flex-end;gap:18px}
.home-actions button{font-size:14px;color:#52675c;font-weight:500;min-height:38px}
.home-actions a{gap:6px;background:#eaf4ee;color:#205c4b;padding:8px 12px;border-radius:8px;font-weight:600}
.home-actions a:hover{background:var(--blue);color:white}
.home-actions .icon{width:16px}
.directory-list .list-pager{margin:0;border:0;padding:16px 24px}
.directory-row dialog form{float:right;margin:0!important}
.directory-row dialog ul{margin:20px 0}
.directory-row dialog>a{display:inline-flex;gap:8px;align-items:center;margin-top:16px;font-weight:600}
.home-empty{text-align:center;padding:44px 16px}
@media(max-width:860px){
.v-homes main{padding:22px 16px}
.v-homes .heading h1{font-size:22px}
.directory-row{grid-template-columns:minmax(0,1fr) 54px 54px 100px 166px;padding:15px;gap:8px}
.home-id>span{display:none}
.directory-search details>div{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media(max-width:700px){
.v-homes .heading small,.directory-labels{display:none}
.v-homes form.directory-search,.v-homes form.directory-search:has(details[open]){grid-template-columns:1fr auto;gap:10px}
.directory-search>label{grid-column:1/-1}
.directory-search>select{grid-column:1;grid-row:2;width:105px;height:40px}
.directory-search>button{grid-column:2;grid-row:2;height:40px;font-size:14px}
.directory-search details:not([open]){position:absolute;left:110px;top:58px}
.directory-search summary{font-size:13px;gap:4px;padding-inline:5px}
.directory-summary{margin:20px 0 10px;gap:8px;flex-wrap:wrap}
.directory-summary span{font-size:12px}
.directory-summary strong{font-size:14px}
li.directory-row{grid-template-columns:auto auto 1fr;gap:10px 16px;padding:16px}
.home-id,.home-actions{grid-column:1/-1}
.home-count,.home-distance{font-size:13px}
.home-count>span,.home-distance>span{display:inline}
.home-count b{font-size:15px}
.home-distance{text-align:right}
.home-actions{justify-content:space-between}
.home-actions{gap:8px}
.directory-list .list-pager{padding:14px 6px}
}
@media(max-width:365px){.directory-search summary .icon{display:none}.directory-search>button{padding-inline:9px}}

/* Linjing atlas. Contrast and vertical rhythm are shared across public pages and the workbench. */
:root{
  --navy:#172d45;--blue:#204d70;--teal:#2f5c7d;--line:#dce3ea;
  --muted:#4b5d6d;--pale:#edf3f8;--bg:#f5f6f8;--accent:#a24028;
  --shadow:0 2px 12px #1c35520a;
}
body{font-family:"Segoe UI","Microsoft YaHei",sans-serif;color:var(--navy);font-variant-numeric:tabular-nums}
h1,h2,h3{letter-spacing:0;color:var(--navy)}
main{max-width:1320px;padding:28px 4% 55px;gap:20px}
.public aside{border-color:var(--line);padding-inline:4%}
.public .brand,.public .brand small{color:var(--navy)}
.public .brand i{background:var(--navy);transform:none;border-radius:6px}
.public #menu{gap:27px}
.public #menu a{color:var(--muted)}
a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #aa4c28;outline-offset:3px}
button,.plain,input,select,textarea{border-radius:5px}
button:hover{background:#173b59}
.surface,.directory-list,.metric,.auth-card,.jobs-tool,.steps-card,.reach-summary{border-radius:8px;border:1px solid var(--line);box-shadow:var(--shadow)}
.v-explore .notice,.notice{border-radius:6px;padding:10px 14px;margin:0;line-height:1.5}
.notice-success,.v-explore .notice-success{background:#e5f2ec;color:#24513e;border-left:4px solid #438567}
.notice-error,.v-explore .notice-error{background:#fbece7;color:#7f2c20;border-left:4px solid #a64e39}
.page-hero{
  display:flex;justify-content:space-between;align-items:flex-end;gap:28px;
  padding:12px 0 22px;border-bottom:1px solid #c1cdd8;margin-bottom:24px
}
.hero-copy{min-width:0;max-width:760px}
.eyebrow,.overline{display:block;font-size:12px;font-weight:750;letter-spacing:.12em;color:var(--accent);margin-bottom:8px}
.page-hero h1,.auth-art h1{font-size:clamp(26px,3.2vw,48px);line-height:1.18;letter-spacing:-.04em;margin:4px 0 10px}
.mark{color:inherit}
.lead,.page-lead{max-width:68ch;color:var(--muted);font-size:14px;line-height:1.75;margin:0}
.hero-facts,.history-counts{display:flex;gap:16px;flex:none}
.hero-facts>div,.history-counts>div{display:grid;gap:2px;border-left:2px solid #c6d4df;padding-left:12px;min-width:62px}
.hero-facts strong,.history-counts strong{font-size:25px;line-height:1.1}
.hero-facts span,.history-counts span{font-size:12px;color:var(--muted)}
/* Explore */
.finder,.canvas{border-color:var(--line);border-radius:8px}
.finder{max-height:580px}
.finder .modes{background:#eaf0f6}.finder .mode-tabs:before{box-shadow:none;border-radius:4px}
.finder .locate-place{width:100%;color:var(--navy);padding-bottom:26px}
.place-title .place-line{display:flex;gap:5px;align-items:center;white-space:normal}
.place-title .place-line strong{min-width:0;white-space:normal}
.place-title .place-address{min-width:0}
.finder .num:not(.atm){background:#dceaf6;color:#204d70}.finder .num.atm{background:#faeadf;color:#793c24}
.finder .more{color:var(--blue)}.finder .more:after{content:none}.finder .more .icon{width:14px}
.finder .place-result.selected{background:#eaf2fa}
.community-link{background:transparent;color:var(--blue);border:0;text-align:left;padding:0}.community-link span{display:grid}.community-link:hover{background:#edf3f8;color:var(--navy)}
.canvas.offline{background:#eaf0f6}
.canvas.offline .location-diagram{background:radial-gradient(#c8d7e4 1px, transparent 1px) 0 0/18px 18px}
.canvas.offline .location-diagram svg{max-height:405px}
.dialog-close{position:absolute;top:12px;right:12px;z-index:1}
.v-explore dialog.detail-drawer{padding:0;margin:0 0 0 auto;height:100dvh;width:min(490px,100vw);border-radius:8px 0 0 8px;overflow:hidden}
.sheet-scroll{height:100%;overflow:auto;padding:55px 25px 25px}
.detail-hero .detail-addr,.address-box{background:#ebf2f8;padding:12px;border-left:3px solid var(--blue)}
.sheet-scroll .fix-box,.sheet-scroll>details{border-bottom:1px solid var(--line);padding:12px 0}
.fix-text{display:inline-grid}.fix-ico{margin-right:8px}.fix-box form,.fb-form{display:grid;gap:12px}
.detail-cta-note{font-size:13px}
/* Directory, statistics and records */
.v-homes form.directory-search{grid-template-columns:minmax(0,1fr) minmax(140px,.42fr) auto auto;align-items:end}
.directory-search>label.search-input{display:grid;grid-template-columns:auto 1fr;gap:0 8px;padding:0 12px}
.field-caption{display:block;color:#3b5167;font-weight:650;font-size:13px;margin-bottom:5px}
.search-input .field-caption{grid-column:1/-1;margin:5px 0 0}.search-input>input{height:36px;min-height:36px}
.radius-field select{height:46px}
.directory-search details[open]{position:static}
.directory-row{grid-template-columns:minmax(0,1fr) 125px 145px 185px}
.directory-labels{background:#eaf0f6}.home-stats{display:flex;gap:12px}
.home-stats .home-count{display:grid;gap:0}.home-distance{display:grid}
.home-distance small,.home-stats small{font-size:12px}
.home-count b{color:#204d70}.atm-count b{color:#8f3a24}
.home-monogram{color:#204d70!important;background:#e6eef6!important}
.home-dialog-head,.dialog-actions{display:flex;align-items:center;gap:12px;margin:10px 0}
.home-dialog-counts{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:12px 0}
.home-dialog-counts>div{display:grid;background:#edf3f8;padding:8px;border-radius:6px;font-size:13px}
.profile-list{margin:8px 0 8px 18px}
.reach-tabs,.history-tabs{display:flex;gap:5px;flex-wrap:wrap;margin:8px 0}
.reach-tabs>a,.btn-secondary,.btn-primary,.side-quick a,.sort-switch{display:inline-flex;gap:6px;align-items:center;padding:7px 11px;border:1px solid #cad8e4;border-radius:5px;background:#f3f7fb;color:#204d70;font-weight:650}
.reach-tabs>a[aria-current],.btn-primary{background:var(--blue);color:white;border-color:var(--blue)}
.reach-grid{grid-template-columns:1.05fr 1fr}.reach-summary{background:#173754;display:grid;grid-template-columns:1fr 112px;padding:22px;gap:12px;align-items:center}
.reach-summary h2,.reach-summary p,.reach-summary .overline,.summary-big,.reach-ring span{color:white}
.reach-summary h2>b,.reach-summary .insight>b{font-size:inherit;font-weight:750}
.reach-summary h2{font-size:19px;line-height:1.42}
.summary-big strong{font-size:44px}.summary-big span{margin-left:7px}
.reach-ring{width:112px;background:conic-gradient(#e7a886 var(--share),#385875 0)}
.reach-ring>div{display:grid;place-content:center;text-align:center;width:82%;height:82%;background:#173754;border-radius:50%}
.reach-ring strong{background:transparent;width:auto;height:auto;font-size:22px}
.reach .coverage-bars li{grid-template-columns:minmax(100px,1fr) minmax(80px,2fr) 48px}
.bar-meta{display:grid;line-height:1.3}.bar-meta span,.bar-meta small{font-size:12px;color:var(--muted)}
.bar-track,.count-cell i,.donut-row i{height:9px;border-radius:8px;background:#e6edf3;display:block;overflow:hidden}.bar-track i,.count-cell b,.donut-row i b{display:block;height:9px;background:#457397}
.breakdown-row,.coverage-head-row,.change-row,.change-head{display:grid;grid-template-columns:minmax(0,1fr) minmax(106px,.75fr) minmax(88px,.75fr) auto;align-items:center;gap:10px;padding:12px 8px;border-top:1px solid var(--line)}
.count-cell{display:grid;grid-template-columns:minmax(25px,1fr) auto;align-items:center;gap:8px}
.reach-toolbar .reach-tools{margin-bottom:8px}.reach-note,.bar-note,.breakdown-note{font-size:13px}
.data-gaps{display:flex;gap:12px;margin-top:16px}
.feedback-layout,.feedback-records,.dash-grid,.jobs-tools-grid,.auth-page{display:grid;grid-template-columns:1.25fr 1fr;gap:20px;align-items:start}
.feedback-card{position:relative}.feedback-records{margin-top:20px}
.fb-tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px;border-bottom:1px solid var(--line);padding-bottom:8px}
.fb-tabs label{display:grid;grid-template-columns:auto 1fr;align-items:center;padding:8px;cursor:pointer;border-radius:4px;color:#344c62}
.fb-tabs label span{min-width:0}.fb-tabs small{display:block;font-size:11px}
#fb-address:checked~.fb-tabs [for=fb-address],#fb-closure:checked~.fb-tabs [for=fb-closure],#fb-missing:checked~.fb-tabs [for=fb-missing]{background:#dce9f3;color:#153a57}
#fb-address:focus-visible~.fb-tabs [for=fb-address],#fb-closure:focus-visible~.fb-tabs [for=fb-closure],#fb-missing:focus-visible~.fb-tabs [for=fb-missing]{outline:2px solid var(--accent)}
.fb-panel{display:none;padding-top:14px}
#fb-address:checked~.fb-panels #panel-address,#fb-closure:checked~.fb-panels #panel-closure,#fb-missing:checked~.fb-panels #panel-missing{display:block}
.field-group{display:grid;gap:5px}.field-label .hint{display:block;color:var(--muted);font-size:12px}.req{color:var(--accent)}
.form-meta,.fb-submit-row,.record-top,.preview-top,.fb-admin-head,.job-meta{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.selected-place-preview,.steps-card,.side-info-card{padding:14px;background:#ecf2f8;margin-bottom:12px}
.steps-card{background:#173754;border-color:#173754;padding:20px;color:white}.steps-card :is(h2,p,strong,small){color:white}
.step-list{padding-left:22px}.step-list li{margin-bottom:10px}
.side-quick{display:flex;gap:8px;flex-wrap:wrap}
.record-list,.fb-admin-list{list-style:none;padding:0}.record-item{border-top:1px solid var(--line);padding:14px 0}.record-title{font-weight:750;color:var(--navy)}
.record-reason{display:grid;grid-template-columns:70px 1fr;gap:8px}
.address-pair{display:grid;grid-template-columns:1fr auto 1fr;gap:10px;align-items:center;padding:9px;background:#eef3f7}
.status-badge,.type-chip,.nav-count{display:inline-flex;padding:2px 7px;border-radius:4px;background:#e7eff7;color:#27516f;font-size:12px;font-weight:650;white-space:nowrap}
.type-chip.atm,.tone-pending{background:#faebde;color:#763b20}.tone-success{background:#e1f2e8;color:#245641}.tone-danger{background:#faeae6;color:#8b3427}
.auth-page{margin:4vh auto;max-width:980px;align-items:stretch}
.auth-art{background:#173754;color:white;padding:34px 30px;border-radius:8px}
.auth-art :is(h1,p){color:white}.auth-art .eyebrow{color:#f2ac87}
.auth-points{padding-left:18px;margin-top:20px}.auth-points li{margin:7px 0}
.auth-card{background:white;padding:30px;align-self:center}
.auth-card form{display:grid}
.internal aside{background:#14283d}
.nav-group>span{display:block;margin:14px 10px 5px;color:#b6c6d6;font-size:12px}
.internal #menu a{height:auto;margin:0;padding:7px 9px;line-height:1.25;gap:9px;border:0}
.internal #menu a em{display:block;font-style:normal;font-size:11px;color:#b6c6d6;margin-top:3px}
.internal #menu a[aria-current]{background:#294660;box-shadow:inset 3px 0 #eba372}
.internal .nav-count{margin-left:auto;background:#e3edf7;color:#183b59}
.internal .campus{margin-top:auto}
.internal .metrics{grid-template-columns:repeat(4,minmax(0,1fr))}
.metric-top,.quick-link{display:flex;align-items:center;justify-content:space-between;gap:10px}
.quick-links{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.quick-link{background:#edf3f8;padding:10px}.quick-link span{display:grid}
.jobs-tool{padding:20px;background:white}.history-hero{display:grid;gap:16px;padding-bottom:14px;border-bottom:1px solid var(--line)}
.change-fields{display:flex;gap:4px;flex-wrap:wrap}
.change-fields span,.change-version{background:#edf3f8;color:#254b69;padding:2px 5px;border-radius:4px}
@media(max-width:1000px){.internal .metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:900px){
.public #menu{gap:12px}
.v-homes form.directory-search{grid-template-columns:minmax(0,1fr) minmax(124px,.55fr) auto}
.directory-search details:not([open]){position:static}
.directory-row{grid-template-columns:minmax(0,1fr) 100px 106px 153px}
.home-id .home-monogram{display:none}
}
@media(max-width:700px){
main{padding:16px 12px 30px}
.page-hero{align-items:start;flex-direction:column;gap:12px;padding-top:0;padding-bottom:14px;margin-bottom:15px}
.hero-facts>div{min-width:0;padding-left:8px}.hero-facts strong{font-size:20px}
.lead{font-size:13px}
.finder .results-list{min-height:100px}.v-explore dialog.detail-drawer{margin:auto 0 0;height:min(85dvh,720px);width:100%;max-width:none;border-radius:12px 12px 0 0}
.v-homes form.directory-search,.v-homes form.directory-search:has(details[open]){grid-template-columns:1fr auto}
.directory-search>label{grid-column:1/-1}.directory-search>.radius-field{grid-column:1;grid-row:2}
.directory-search details:not([open]){grid-column:1/-1;grid-row:3}
.directory-search>button{align-self:end}
.directory-row{display:grid;grid-template-columns:auto 1fr}.directory-labels{display:none}
.home-id,.home-actions{grid-column:1/-1}.home-distance{text-align:right}
.reach-grid,.feedback-layout,.feedback-records,.dash-grid,.jobs-tools-grid,.auth-page{grid-template-columns:1fr}
.fb-tabs label{display:block;padding:7px 4px;font-size:13px}.fb-tabs label .icon{display:none}
.breakdown-row,.coverage-head-row,.change-row,.change-head{grid-template-columns:minmax(0,1fr) minmax(75px,.95fr) minmax(55px,.65fr);gap:6px}
.breakdown-row>.icon,.coverage-head-row>span:last-child,.change-head>span:last-child{display:none}
.change-row>a{grid-column:1/-1}
.quick-links{grid-template-columns:repeat(2,minmax(0,1fr))}
.auth-page{margin:0}.auth-art,.auth-card{padding:20px}
}
@media(max-width:420px){
.reach-summary{grid-template-columns:1fr 82px;padding:14px}.reach-ring{width:82px}.summary-big strong{font-size:34px}
.address-pair{grid-template-columns:1fr}.address-pair>span{display:none}
.home-dialog-counts{grid-template-columns:1fr 1fr}.home-dialog-counts>div:last-child{grid-column:1/-1}
}

.reach-tabs>a{white-space:nowrap}
.summary-big span{display:inline-block}
@media(max-width:700px){
  .reach-toolbar .reach-tools{display:grid;justify-content:stretch;gap:4px}
  .reach-toolbar .reach-tabs{justify-content:start}
  .fb-tabs label span.icon{display:none}
  .home-stats{gap:8px}
}

/* Keep the map and the primary action in the first view. */
.page-hero{align-items:center;gap:20px;padding:5px 0 16px;margin-bottom:18px}
.page-hero h1{font-size:clamp(25px,2.65vw,38px);letter-spacing:-.02em;margin:3px 0 7px}
.page-hero .eyebrow{margin-bottom:4px;color:#546980;letter-spacing:.08em}
.hero-copy .lead a{font-weight:650;text-underline-offset:3px;text-decoration:underline}
.hero-facts{gap:0;background:#edf1f5;border:1px solid #dce4eb;border-radius:7px;padding:9px 0}
.hero-facts>div{padding:1px 13px;min-width:70px;border-left:1px solid #cbd8e3}
.hero-facts>div:first-child{border:0}
.hero-facts strong{font-size:22px}
.finder{max-height:none}
.finder .locate-place{padding-top:11px;padding-bottom:25px}
.finder-foot{font-size:12px}
.v-homes .directory-labels{font-weight:700;color:#3c556b}
.directory-row .home-actions a{background:#e9f0f7;color:#1c496d}
.directory-row .home-actions a:hover{background:#204d70;color:white}
.directory-row .home-actions button.btn-secondary{border-color:#dce4eb}
.reach-grid{gap:14px}
.reach-summary{align-items:center}
.summary-big strong{font-size:43px;line-height:1.1}
.fb-tabs label{min-height:48px}
.fb-tabs label small{color:#4b5d6d;line-height:1.35}
.steps-card{background:#ecf2f8;border-color:#dce4eb;color:var(--navy)}
.steps-card :is(h2,p,strong,small){color:var(--navy)}
.steps-card .step-list{margin-top:10px}
.internal .heading{padding-bottom:12px;border-bottom:1px solid var(--line)}
.internal .heading small{color:#4b5d6d}
.quick-link{border-radius:6px;border:1px solid #dce4eb}
@media(max-width:900px){
}
@media(max-width:700px){
  .page-hero{align-items:start;gap:10px;padding-bottom:11px;margin-bottom:12px}
  .page-hero h1{font-size:24px}
  .hero-facts{padding-block:5px}
  .hero-facts>div{min-width:auto;padding-inline:9px}
  .hero-facts strong{font-size:18px}
  .summary-big strong{font-size:34px}
}

.v-homes form.directory-search>label.search-input{position:relative;display:grid;grid-template-columns:1fr;gap:0;padding:7px 12px 5px 40px}
.directory-search .search-input .icon{position:absolute;left:13px;top:27px}
.directory-search .search-input input{min-height:29px;height:29px;width:100%;padding:0;max-width:none}
.directory-search .search-input .field-caption{margin:0}
@media(max-width:700px){
  .v-homes .directory-summary{margin-top:13px}
  .v-homes .directory-summary>span{margin-left:0}
  .directory-search .search-input .icon{top:29px}
}

/* The field map keeps the original compact, green workspace. */
.v-explore{--navy:#182e29;--blue:#205c4b;--teal:#286652;--line:#e2e7e4;--muted:#58665f;--pale:#edf4ee;--bg:#f6f7f4;color:#1c2825}
.v-explore .brand,.v-explore .brand small{color:#1d362d}
.v-explore .brand i{background:var(--blue);border-radius:12px;transform:rotate(-5deg)}
.v-explore .finder,.v-explore .canvas{border-color:#e2e7e2;border-radius:18px}
.v-explore .finder .modes{background:#edf2ee}
.v-explore .finder .mode-tabs:before{border-radius:7px}
.v-explore .finder .num:not(.atm){background:#e0eee6;color:#22523e}
.v-explore .finder .place-result.selected{background:#e6f3eb}
.v-explore .canvas.offline,.v-explore .canvas.offline .location-diagram{background-color:#eef2ec}
.v-explore .place-line .type-chip.bank{background:#e8f0eb;color:#315849}
.v-explore .finder-foot{gap:9px;line-height:1.45}
.v-explore .community-link{min-width:0;flex:1;gap:7px}
.v-explore .community-link span{min-width:0;display:block}
.v-explore .community-link small,.v-explore .community-link strong{display:block}
.v-explore .community-link strong{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px}
.finder-inventory{flex:none;color:#58665f;text-align:right;font-size:11px}
@media(max-width:900px){
  .v-explore .finder,.v-explore .canvas{border-radius:14px}
}

/* Map choices use the same form values as their native controls. */
.finder .filters .map-picker-trigger{
  display:flex;align-items:center;justify-content:space-between;gap:8px;
  grid-column:auto;min-width:0;width:100%;height:34px;min-height:34px;
  padding:5px 8px;border:1px solid #dfe8e2;border-radius:8px;
  color:#223b32;background:#f4f7f5;font-size:13px;font-weight:600;text-align:left
}
.finder .filters label .map-picker-trigger{background:transparent;border:0;padding-inline:0;height:40px;flex:1;font-size:14px}
.finder .filters .map-picker-trigger span{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.map-picker-trigger::after{content:'';width:7px;height:7px;border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;transform:rotate(45deg);margin:0 2px 4px;flex:none}
.finder .filters .map-picker-trigger[aria-expanded=true]{background:#e6efe9}
.map-picker-menu{position:fixed;inset:auto;margin:0;padding:7px;overflow:hidden;
  color:#18382c;background:white;border:1px solid #d2e1d8;border-radius:12px;box-shadow:0 16px 40px #112c2a36}
.map-picker-menu:popover-open{display:flex;flex-direction:column;gap:5px}
.map-picker-menu input{flex:none;min-height:36px;background:#f6f9f7}
.map-picker-options{display:grid;align-content:start;gap:2px;min-height:0;overflow:auto;overscroll-behavior:contain}
.map-picker-options button{justify-content:space-between;background:white;color:#19382d;border:0;min-height:37px;padding:6px 9px;text-align:left;font-weight:500}
.map-picker-options button:hover,.map-picker-options button[aria-pressed=true]{background:#e9f3ee;color:#134636}
.map-picker-options button[aria-pressed=true]{box-shadow:inset 2px 0 #2f7158;font-weight:650}
.map-picker-options p{padding:6px 9px}
@media(max-width:420px){.finder .filters .map-picker-trigger{font-size:12px;padding-inline:5px;gap:5px}}

/* Feedback workspace. Keep the choice, form, and status in reading order. */
.v-feedback{background:#f3f6fa}
.v-feedback main{max-width:1130px}
.feedback-header{display:flex;align-items:center;justify-content:space-between;gap:14px}
.feedback-header h1{font-size:clamp(25px,3vw,38px);letter-spacing:-.025em}
.feedback-header p{margin:3px 0 0}
.feedback-header>a{display:flex;gap:8px;align-items:center;border:1px solid #d0dce7;
  background:#fff;padding:8px 11px;border-radius:8px;font-weight:650;white-space:nowrap}
.feedback-counts{font-size:13px;color:#4c6277;padding:11px 0 14px;margin-bottom:12px;border-bottom:1px solid #d2dfeb}
.feedback-counts span{padding:0 5px}
.page-feedback .feedback-layout{grid-template-columns:minmax(0,1fr) minmax(216px,29%);gap:18px}
.page-feedback .feedback-card{padding:0;border-radius:14px;overflow:hidden}
.page-feedback .fb-tabs{padding:7px;border:0;background:#e9eff6;gap:4px}
.page-feedback .fb-tabs label{grid-template-columns:auto 1fr;min-height:50px;padding:7px 10px;border-radius:8px;gap:7px}
.page-feedback .fb-tabs label .icon{width:16px;height:16px}
.page-feedback .fb-tabs label small{display:block;margin-top:2px;line-height:1.2}
.page-feedback #fb-address:checked~.fb-tabs [for=fb-address],
.page-feedback #fb-closure:checked~.fb-tabs [for=fb-closure],
.page-feedback #fb-missing:checked~.fb-tabs [for=fb-missing]{background:white;color:#194976;box-shadow:0 1px 4px #28456516}
.page-feedback .fb-panel{padding:17px 20px}
.page-feedback .fb-panel-head h2{font-size:21px}
.page-feedback .selected-place-preview{margin:0;border:1px solid #dce6f1;border-left:3px solid #47739b;border-radius:8px;background:#f2f7fc}
.page-feedback .selected-place-preview .preview-address{margin:4px 0 0}
.page-feedback .field-label .hint{display:inline;margin-left:5px}
.page-feedback .fb-form textarea{min-height:72px}
.page-feedback .fb-submit-row{padding-top:10px;border-top:1px solid #e6edf5}
.page-feedback .steps-card{background:#fff;border:1px solid #dce4eb;border-radius:12px}
.page-feedback .step-list{padding-left:16px;margin-block:12px}
.page-feedback .step-list p{font-size:13px;color:#4d6278;margin:3px 0 7px}
.page-feedback .steps-card a{border-top:1px solid #e5ecf3;padding-top:10px;display:block;font-weight:650}
.feedback-record-heading{padding-top:18px;scroll-margin-top:16px}
.feedback-record-heading p{margin:4px 0 0}
.page-feedback .feedback-records{margin-top:10px;grid-template-columns:1fr 1fr}
.page-feedback .feedback-records .surface{border-radius:12px}
@media(max-width:700px){
  .feedback-header{align-items:start}
  .feedback-header>a{padding:6px 8px;font-size:12px}
  .feedback-header p{font-size:13px}
  .page-feedback .feedback-layout,.page-feedback .feedback-records{grid-template-columns:1fr}
  .page-feedback .fb-panel{padding:15px 12px}
  .page-feedback .fb-tabs label{min-height:41px;padding:6px}
  .page-feedback .fb-tabs label small{display:none}
}

/* Keep the radio controls keyboard-accessible without duplicating their labels. */
.page-feedback input.fb-tab-input{
  position:absolute;inline-size:1px;block-size:1px;min-height:0;
  margin:0;padding:0;border:0;opacity:0;clip-path:inset(50%)
}
.finder .tune:has([name=bank_group]){display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
.directory-search details>div:has([name=subdistrict]){grid-template-columns:repeat(3,minmax(0,1fr))}
.directory-search details select{width:100%;min-height:42px}
@media(max-width:700px){.directory-search details>div:has([name=subdistrict]){grid-template-columns:repeat(2,minmax(0,1fr))}}
.reverse-homes [hidden]{display:none!important}
.reverse-controls,.reverse-pages{display:flex;gap:8px;align-items:center;margin-top:12px}
.reverse-controls input{min-width:0;flex:1}
.reverse-controls select{width:auto;max-width:45%}
.reverse-pages span{margin-right:auto;color:#49615b;font-size:13px}
.reverse-pages button{padding:6px 9px;border:1px solid var(--line);background:white;color:#225846;border-radius:6px}
.reverse-pages button:disabled{opacity:.45}
.reverse-homes>ul>li{padding:10px 0;border-bottom:1px solid var(--line)}
.canvas .live-pin.community.nearby-pin{width:24px;height:24px;min-height:24px;border:5px solid transparent;background:radial-gradient(circle,#476b88 0 5px,white 5px 7px,transparent 7px) center/24px 24px no-repeat;background-origin:border-box;box-shadow:none}
.canvas .nearby-pin:is(:hover,:focus-visible,.chosen){outline:2px solid #476b88}
.canvas:not(.show-nearby) .legend .nearby-key{display:none}
.canvas .legend .nearby-key:before{background:#476b88}
@media(max-width:420px){.canvas.show-nearby .legend{font-size:10px;gap:6px;flex-wrap:wrap;max-width:calc(100% - 85px)}}
.official-sources{margin-bottom:22px;color:#183954}
.official-sources>p,.notice-card p,.notice-card small{color:#506579;margin:6px 0 12px;font-size:13px}
.notice-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin:14px 0}
.notice-card{padding:18px;background:white;border:1px solid #d8e3eb;border-radius:12px;display:flex;flex-direction:column;gap:6px}
.notice-card h3{margin:0;font-size:18px}
.notice-card a,.official-sources summary{font-size:13px;color:#215879}
.notice-state{font-size:12px;padding:4px 9px;border-radius:20px;background:#eef3f7;color:#40566a}
[data-state=success] .notice-state{background:#e2f5ef;color:#126049}
[data-state=failed] .notice-state,.notice-card [role=alert]{background:#fff1e8;color:#90371a}
[data-state=active] .notice-state{background:#e1efff;color:#194d85}
.notice-counts{display:grid;grid-template-columns:repeat(4,1fr);background:#f3f7fa;padding:12px 4px;border-radius:8px;color:#516578;font-size:12px;text-align:center}
.notice-counts>div+div{border-left:1px solid #d8e3eb}
.notice-counts>div:nth-child(2) b{color:#17654f}
.notice-counts b{display:block;font-size:24px;line-height:1.3;color:#183954}
.notice-card code{overflow-wrap:anywhere;white-space:normal;font-size:12px}
.notice-card form{display:flex;align-items:center;gap:14px;margin:auto 0 0;padding-top:12px}
.notice-card button{min-height:38px}
@media(max-width:1000px){.notice-grid{grid-template-columns:1fr}}
.district-credit{font-size:12px;color:#475d70;text-align:center;margin:24px 0 8px}
.reach-tabs>a,.page-feedback .fb-tabs label{justify-content:center;text-align:center}
.page-feedback .preview-address b{margin-right:8px}
.page-stats .summary-copy h2{ text-wrap:balance }
.page-feedback .field-label{display:block}
.page-feedback .field-label .req{margin-left:4px}
.map-picker-menu input:focus-visible{outline:2px solid #4c856d;outline-offset:-2px}
.v-explore .map-picker-trigger:focus-visible{outline:2px solid #4c856d}

/* The location input and search action share one outline. */
.v-explore .finder .filters>label{
  border:1px solid #d5e2db;border-right:0;background:#f3f7f5;
  box-shadow:none;outline:none;border-radius:10px 0 0 10px
}
.v-explore .finder .filters>label:is(:hover,:focus-within,:has([aria-expanded=true])){
  background:#eef5f1;border-color:#65947d;box-shadow:none;outline:none
}
.v-explore .finder .filters>label .map-picker-trigger:is(:hover,:focus-visible,[aria-expanded=true]){
  background:transparent;box-shadow:none;outline:none
}
.v-explore .finder .filters>label .map-picker-trigger:focus-visible span{
  text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:4px
}

/* Public pages share the map's identity. Leave map layout and layer controls alone. */
.public:not(.v-explore){
  --navy:#18372f;--blue:#205c4b;--teal:#286652;--line:#dae5df;
  --muted:#52655e;--pale:#edf5f0;--bg:#f6f8f6;background:var(--bg)
}
.public:not(.v-explore) .brand i{background:#205c4b;border-radius:12px;transform:rotate(-5deg)}
.public:not(.v-explore) #menu a[aria-current=page]{color:#205c4b;border-color:#205c4b}
.public:not(.v-explore) :is(input,select,textarea,button){border-radius:8px}
.public:not(.v-explore) button[type=submit]:not(.btn-secondary){background:#205c4b;color:white}
.public:not(.v-explore) button[type=submit]:not(.btn-secondary):hover{background:#164436}
.public:not(.v-explore) :focus-visible{outline-color:#39785e}
.public:not(.v-explore) .page-hero{margin-bottom:16px;padding-bottom:14px}
.public .hero-facts,.directory-row .home-actions a,.natural-homes li{background:#e7f2ec;color:#185640;border-color:#d9e9df}
.directory-row .home-actions a:hover{background:#205c4b;color:white}
.directory .natural-homes{background:#eef5f0;border-color:#d6e7dc;padding:15px 18px;margin:14px 0 18px;border-radius:12px}
.directory .natural-homes h2{color:#174735;font-size:16px;margin:0 0 8px}
.directory .natural-form textarea{background:white}
.directory .natural-form small{color:#466254}
.directory .directory-list,.page-feedback .fb-panels,.public .reach-summary,.public .reach-bars{border-radius:14px}
.public .reach-summary,.public .reach-ring>div,.public .auth-art{background:#163f36}
.public .reach-ring{background:conic-gradient(#a9e2bf var(--share),#376156 0)}
.reach-summary .summary-big{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.public .reach-tabs a[aria-current=true],.public .bar-track i,.public .count-cell b{background:#27705a;color:white}
.public .page-feedback .fb-tabs,.v-homes .directory-labels{background:#e9f1ec;color:#355c4d}
.public .page-feedback .fb-tabs label{color:#294e41}
.public .page-feedback .selected-place-preview[hidden]{display:none}
#feedback-nearby[hidden],.page-feedback .feedback-target-form[hidden],
#fb-missing:checked~.fb-panels #feedback-nearby{display:none}
.page-feedback .fb-panel:has(.feedback-target-form[hidden]) .fb-panel-head{display:none}
#feedback-nearby{padding:17px 20px}
#feedback-nearby h2{font-size:16px;margin:0 0 8px}
#feedback-nearby-results>p{margin:6px 0 12px}
.feedback-community-form{display:grid;gap:7px;margin:0 0 16px}
.feedback-community-form p{margin:0;overflow-wrap:anywhere}
.feedback-community-current{color:#205c4b}
.feedback-community-form label{font-weight:600}
.feedback-community-actions{display:flex;flex-wrap:wrap;gap:8px}
.feedback-community-actions input{flex:1 1 160px;min-width:0}
.feedback-community-actions input::-webkit-search-cancel-button{display:none}
.feedback-community-actions button{min-height:40px}
.feedback-community-actions .feedback-community-clear{
  background:#f4f8f5;color:#205c4b;border:1px solid var(--line)}
.feedback-community-form>button[type=submit]{justify-self:start}
#feedback-community-results{list-style:none;margin:0;padding:4px;max-height:200px;overflow:auto;
  border:1px solid var(--line);border-radius:8px;overscroll-behavior:contain}
#feedback-community-results button{width:100%;justify-content:flex-start;min-height:40px;
  background:white;color:#19382d;border:0;text-align:left;white-space:normal}
#feedback-community-results button:is(:hover,:focus-visible){background:#e9f3ee;color:#134636}
.feedback-community-form button:disabled,.feedback-nearby-list button:disabled{opacity:.55;cursor:not-allowed}
.feedback-nearby-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;list-style:none;padding:0;margin:0 0 12px}
.feedback-nearby-list li{display:grid;align-content:start;gap:8px;padding:12px;border:1px solid var(--line);border-radius:8px}
.feedback-place-description p{margin:5px 0;overflow-wrap:anywhere}
.feedback-place-description strong{overflow-wrap:anywhere}
.feedback-nearby-list button{white-space:normal}
@media(max-width:700px){
  #feedback-nearby{padding:15px 12px}
  .feedback-community-actions input{font-size:16px}
  .feedback-nearby-list{grid-template-columns:1fr}
}
.page-feedback .fb-panel-head p{margin-bottom:8px}
.page-feedback .fb-form .field-group{min-width:0}
.public .auth-art .eyebrow{color:#b8e5cc}
.internal .notice-card{gap:5px;padding:16px}
.internal .notice-card :is(p,small){margin:3px 0;line-height:1.5}
.internal .notice-card form{padding-top:8px}
.internal .notice-card summary{padding:5px 0}
.internal .notice-counts{padding:8px 2px}
.internal .notice-counts b{font-size:21px}
@media(min-width:980px){
  .directory .natural-homes{display:grid;grid-template-columns:145px minmax(0,1fr);align-items:start}
  .directory .natural-homes h2{margin:10px 0}
  .directory .natural-homes>:not(h2){grid-column:2}
}
@media(max-width:700px){
  .public:not(.v-explore) .page-hero{gap:6px;padding-bottom:9px;margin-bottom:10px}
  .directory .page-hero{flex-direction:row;justify-content:space-between;align-items:center}
  .directory .page-hero .lead{display:none}
  .directory .page-hero h1{margin-bottom:0}
  .v-homes form.directory-search{gap:8px}
  .directory .natural-homes{padding:12px;margin:10px 0}
  .directory .natural-form{gap:7px}
  .directory .natural-form small{font-size:12px}
  .directory .directory-summary{margin:10px 0}
  .public .auth-page .auth-card{grid-row:1;order:-1}
  .public .auth-art{padding:16px}
  .public .auth-art h1{font-size:20px;margin:4px 0}
  .public .auth-art .auth-points{display:none}
  .page-feedback .fb-form{gap:10px}
  .page-feedback .fb-panel-head p,.page-feedback .field-label .hint{display:none}
  .page-feedback .fb-submit-row button{width:100%;min-height:44px}
  .internal .notice-grid{gap:10px}
  .internal .notice-card{padding:12px;gap:3px}
  .internal .notice-card button,.internal .notice-card summary{min-height:36px}
  .v-explore .finder .filters :is(select,.map-picker-trigger){min-height:38px}
}


/* Keep all collection entry points in one stack above the existing task log. */
.v-jobs main > :is(.jobs-intro,.official-sources,.jobs-tool,#notice-history){min-width:0;width:100%;margin:0}
.v-jobs .jobs-intro p{margin:0;line-height:1.6}
.v-jobs .jobs-intro strong{color:#174c70}
.v-jobs .jobs-intro p+p{color:var(--muted);font-size:13px;margin-top:4px}
.v-jobs .official-sources{background:white;border:1px solid var(--line);border-radius:12px;padding:18px}
.v-jobs :is(.official-sources,.jobs-campus) .row{justify-content:space-between;flex-wrap:wrap;gap:10px}
.v-jobs :is(.official-sources,.jobs-campus) h2{margin:0;font-size:19px}
.v-jobs .notice-grid{grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
.v-jobs .notice-card{min-width:0;background:#fbfcfd}
.v-jobs .notice-card form{flex-wrap:wrap}
.v-jobs :is(.official-sources,.jobs-tool) summary{cursor:pointer;line-height:1.5;padding:10px 0;color:#225277}
.v-jobs .notice-card summary{padding:4px 0}
.v-jobs .jobs-offline{background:#ecf4f9;padding:2px 14px;border-radius:8px;margin-bottom:4px}
.v-jobs :is(.jobs-offline,.jobs-advanced)>summary{font-size:15px;font-weight:700}
.v-jobs .jobs-offline[open]{padding-bottom:14px}
.v-jobs .jobs-campus .job-meta{justify-content:flex-start;gap:8px 18px}
.v-jobs .jobs-campus .row form{margin:0}
.v-jobs .jobs-advanced{padding:6px 18px}
.v-jobs .jobs-advanced[open]{padding-bottom:18px}
.v-jobs :is(.jobs-tool,.official-sources) p{font-size:14px;color:var(--muted);line-height:1.6;margin:6px 0 10px}
.v-jobs .jobs-advanced form{display:grid;gap:10px;justify-items:start}
.v-jobs .jobs-advanced :is(label,input,textarea),.v-jobs .jobs-offline [role=status]{min-width:0;max-width:100%;overflow-wrap:anywhere}
.v-jobs .jobs-advanced textarea{width:100%}
.v-jobs .jobs-advanced #import-feedback:empty{display:none}
@media(max-width:1000px){
  .v-jobs .jobs-intro span{display:block;margin-top:3px}
  .v-jobs .notice-grid{grid-template-columns:1fr}
  .v-jobs .official-sources,.v-jobs .jobs-campus{padding:12px}
  .v-jobs .jobs-advanced{padding-inline:12px}
  .v-jobs .jobs-advanced input[type=file]{display:block;width:100%}
}

/* Feedback picker and processing records */
.feedback-community-input{position:relative;flex:1 1 160px;min-width:0}
.feedback-community-input input{width:100%;padding-inline-end:40px}
.feedback-community-chevron{position:absolute;inset-inline-end:17px;top:16px;width:8px;height:8px;
  border-right:2px solid var(--muted);border-bottom:2px solid var(--muted);transform:rotate(45deg);pointer-events:none}
.feedback-nearby-list{max-height:460px;overflow-y:auto;padding:2px 6px 4px 2px}
.feedback-nearby-list li{display:flex;flex-direction:column;min-width:0}
.feedback-nearby-list li>button{margin-top:auto}
.feedback-distance{font-size:.92em}
.feedback-distance span{white-space:nowrap}
.page-feedback .feedback-records{align-items:stretch}
.feedback-records .activity{min-width:0}
.feedback-records .record-list{max-height:460px;overflow-y:auto;padding-inline-end:6px;overflow-wrap:anywhere}
.feedback-reason{font-size:13px;padding:7px 0}
.feedback-reason summary{cursor:pointer;color:var(--blue);width:fit-content}
.feedback-reason p{margin:6px 0 0;white-space:pre-wrap}
@media(min-width:701px){.page-feedback .fb-side{position:sticky;top:84px}}

/* Coverage and sign-in */
.reach .coverage-bars li{display:grid;align-items:center}
.reach .bar-meta{display:flex;flex-direction:column;align-items:flex-start;gap:3px;text-align:left}
.reach .bar-share{text-align:right}
.v-signin main{min-height:calc(100svh - var(--top));display:grid;align-items:center}
.v-signin .auth-page{width:min(100%,980px);margin:0 auto;gap:0;align-items:stretch;background:#fff;
  border:1px solid var(--line);border-radius:16px;overflow:hidden;box-shadow:0 10px 32px #172d4514}
.v-signin .auth-page>*{border:0;box-shadow:none;border-radius:0}
.v-signin .auth-page .auth-art{background:#173754}
.v-signin .auth-page .auth-art .eyebrow{color:#c7ddf1}
.v-signin .auth-card{align-self:stretch;display:flex;flex-direction:column;justify-content:center}
.v-signin .auth-card input:focus,.page-feedback .feedback-community-input input:focus{outline:2px solid #204d70;outline-offset:2px;border-color:#204d70}
.public.v-signin .auth-card button[type=submit]{background:#204d70;color:white}
.public.v-signin .auth-card button[type=submit]:hover{background:#173754}

/* Dashboard and collection history */
.v-dashboard .metric{grid-template-columns:minmax(0,1fr);grid-template-rows:auto auto 1fr;gap:6px;text-align:left}
.v-dashboard .metric-top{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:6px;align-items:center}
.v-dashboard .metric :is(strong,small){grid-column:1;justify-self:start;text-align:left}
.v-dashboard .donut-row .bar-row{grid-template-columns:70px minmax(0,1fr) 48px;justify-content:stretch}
.v-dashboard .donut-row .bar-row>b{white-space:nowrap;text-align:right}
.v-dashboard .donut-row .barlabel{white-space:nowrap}
.v-dashboard .rank-name{display:flex;align-items:center;gap:8px;min-width:0}
.v-dashboard .rank-no{display:grid;place-items:center;flex:0 0 24px;height:24px;border-radius:6px;background:#edf3f8;color:#204d70}
.history-links{display:flex;flex-wrap:wrap;gap:10px;margin:12px 0 0}
.history-links a:hover{background:#e7eff7;color:#173754}
:is(#notice-history,.dashboard-job-history){padding:16px;background:#fff;border:1px solid var(--line);border-radius:12px;min-width:0}
:is(#notice-history,.dashboard-job-history)>.row{flex-wrap:wrap;gap:10px}
:is(#notice-history,.dashboard-job-history) h2,.v-jobs #notice-history .job-filter{margin:0}
.v-jobs .job-filter{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.v-jobs .job-filter :is(select,button){box-sizing:border-box;height:40px}
:is(#notice-history,.dashboard-job-history) th{background:#edf3f8;color:#294660}
:is(#notice-history,.dashboard-job-history) tbody :is(tr,td){background:#fff}
:is(#notice-history,.dashboard-job-history) tbody tr:hover td{background:#f5f8fc}
:is(#notice-history,.dashboard-job-history) td{border-bottom:1px solid var(--line)}
:is(#notice-history,.dashboard-job-history) .job-package-digest{margin-top:4px;color:#52697e;font-size:12px}
:is(#notice-history,.dashboard-job-history) .job-package-digest summary{padding:2px 0;cursor:pointer}
.v-jobs .official-sources>:is(.jobs-offline,.jobs-usage){background:#f5f8fc;border:1px solid var(--line);
  border-radius:8px;margin:6px 0 0;padding:0 12px}
.v-jobs .official-sources>:is(.jobs-offline,.jobs-usage)>summary{font-size:14px;font-weight:700}
.v-jobs .official-sources>:is(.jobs-offline,.jobs-usage):hover{background:#edf3f8}
@media(max-width:700px){
  :is(#notice-history,.dashboard-job-history){padding:12px}
  :is(#notice-history,.dashboard-job-history) tbody tr{border-bottom:1px solid var(--line)}
  :is(#notice-history,.dashboard-job-history) tbody td{border-bottom:0}
  .v-dashboard .metric-top{gap:4px}
}
"""
