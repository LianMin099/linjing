"""AMap display and tightly scoped local security-code proxy."""
import json
import math
import re
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

from ui_assets import icon


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def proxy_response(request_path, config):
    parsed = urlsplit(request_path)
    routes = {
        '/_AMapService/v3/log/init': 'https://restapi.amap.com/v3/log/init',
        '/_AMapService/v4/map/styles': 'https://webapi.amap.com/v4/map/styles',
        '/_AMapService/v3/assistant/coordinate/convert': 'https://restapi.amap.com/v3/assistant/coordinate/convert',
        '/_AMapService/v3/place/around': 'https://restapi.amap.com/v3/place/around',
    }
    if parsed.path not in routes or len(parsed.query) > 12000:
        raise ValueError('Unsupported map request')
    params = [(k, v) for k, v in parse_qsl(parsed.query, max_num_fields=40)
              if k.lower() not in ('key', 'jscode')]
    callback = dict(params).get('callback')
    if callback and not re.fullmatch(r'[A-Za-z_$][A-Za-z0-9_$.]*', callback):
        raise ValueError('Invalid callback')
    web_request = parsed.path in ('/_AMapService/v3/log/init',
                                  '/_AMapService/v3/assistant/coordinate/convert',
                                  '/_AMapService/v3/place/around')
    if web_request and not config.get('web_key'):
        raise ValueError('Web service key is not configured')
    params.append(('key', config['web_key'] if web_request else config['js_key']))
    if not web_request:
        params.append(('jscode', config['security_code']))
    url = routes[parsed.path] + '?' + urlencode(params)
    with build_opener(NoRedirect()).open(Request(url), timeout=10) as response:
        body = response.read(2 * 1024 * 1024 + 1)
        if len(body) > 2 * 1024 * 1024:
            raise ValueError('Map response too large')
        # Never return a provider response that echoes the server-side secret.
        if config['security_code'].encode('ascii') in body:
            raise ValueError('Unexpected map response')
        content_type = 'application/javascript; charset=utf-8' if callback else response.headers.get('Content-Type', 'application/json')
        return body, content_type


def reference_direction(center, point):
    east = (point['longitude'] - center['longitude']) * math.cos(math.radians(center['latitude']))
    north = point['latitude'] - center['latitude']
    if not east and not north:
        return '共用参考点'
    sector = int((math.degrees(math.atan2(east, north)) + 382.5) // 45) % 8
    return ('正北', '东北', '正东', '东南', '正南', '西南', '正西', '西北')[sector] + '方'


def location_hint(center, point):
    """Display-only bearing between nearby WGS84 reference coordinates."""
    address = (point['address'] or '').strip()
    if address not in ('', '未知', '待核对', '未知（待核对）'):
        return address
    direction = reference_direction(center, point)
    if direction == '共用参考点':
        return direction + ' · 地址待核实'
    return '所选小区' + direction + ' · 地址待核实'


def map_widget(community, rows, radius, config, fallback, school=None, nearby_homes=(), *, home_limit_note=""):
    if not config:
        return '<p class="map-status">未配置在线地图，当前显示位置示意图。</p>' + fallback
    if not config.get('web_key'):
        return '<p class="map-status">在线地图还缺少高德 Web 服务 Key。请运行「配置地图.cmd」补填后重新启动。</p>' + fallback
    points = [dict(id=community['id'], name=community['name'], kind='community',
                   address=community['address'], position=[community['longitude'], community['latitude']])]
    points += [dict(id=row['id'], name=row['name'], kind=row['kind'],
                    address=location_hint(community, row), position=[row['longitude'], row['latitude']]) for row in rows]
    points += [dict(id=row['id'], name=row['name'], kind='community', address=location_hint(community, row),
                    position=[row['longitude'], row['latitude']]) for row in nearby_homes]
    data = json.dumps(dict(key=config['js_key'], points=points, radius=radius, school=school), ensure_ascii=True).replace('<', '\\u003c')
    return '''<div id="live-map" aria-label="周边高德地图"></div>
<p id="map-status" class="map-status" role="status">正在加载高德地图…</p>
<div id="map-tools" hidden>
<button type="button" id="zoom-in" aria-label="放大">＋</button><button type="button" id="zoom-out" aria-label="缩小">−</button>
<button type="button" id="map-reset" aria-label="重置地图" title="重置地图">''' + icon('recenter') + '''</button>
<details id="layers"><summary aria-label="图层与框选" title="图层与框选">''' + icon('layers') + '''</summary><label>入库图层 <select id="map-layer"><option value="default">当前查询</option><option value="all">银行和小区</option><option value="bank">仅银行和 ATM</option><option value="community">仅小区</option></select></label>
<button type="button" id="map-box">框选地点</button><button type="button" id="map-box-clear">清除框选</button>
<p id="map-box-status" role="status">图层和框选只作用于当前查询范围内的入库标记，不改变地点列表；高德临时候选独立显示。</p>''' + home_limit_note + '''<ul id="map-box-list"></ul></details>
</div>
<div id="amap-live-search" hidden>

<div class="live-scope"><span>''' + icon('pin') + ''' 高德临时查找 · 学校周边 3 公里</span>
<button type="button" id="amap-search-clear">清除结果</button></div>
<button type="button" data-amap-search="银行" aria-pressed="false">''' + icon('bank') + ''' 银行</button>
<button type="button" data-amap-search="住宅小区" aria-pressed="false">''' + icon('grid') + ''' 小区</button>
<p id="amap-search-status" role="status"></p>
<div id="amap-search-results"></div>
</div>
<details id="map-fallback"><summary>查看离线位置示意图</summary>''' + fallback + '''</details>
<script id="map-data" type="application/json">''' + data + '''</script>
<script>
(() => {
  const data = JSON.parse(document.getElementById('map-data').textContent);
  const status = document.getElementById('map-status');
  const fallback = document.getElementById('map-fallback');
  let finished = false, map;
  function fail(message) {
    if (finished) return;
    finished = true;
    status.textContent = message + '，仍可使用下方示意图和地点列表。';
    document.getElementById('live-map').hidden = true;
    fallback.open = true;
    document.getElementById('live-mode').hidden=true;
    document.querySelector('.canvas').classList.add('offline');
    if (map) map.destroy();
  }
  const timer = setTimeout(() => fail('地图加载超时，请检查网络或地图配置'), 45000);
  window._AMapSecurityConfig = {serviceHost: location.origin + '/_AMapService'};
  const sdk = document.createElement('script');
  sdk.src = 'https://webapi.amap.com/maps?v=2.0&key=' + encodeURIComponent(data.key);
  sdk.onerror = () => fail('地图脚本加载失败');
  sdk.onload = async () => {
    if (finished) return;
    try {
      if (!window.AMap) throw new Error();
      async function convertGpsList(input) {
        const keys = input.map(position => position.map(value => Number(value).toFixed(6)).join(','));
        const converted = new Map();
        const missing = new Set();
        const storageKey = key => 'linjing:amap:gps-to-gcj02:v1:' + key;
        const validPosition = point => Array.isArray(point) && point.length === 2
          && point.every(Number.isFinite) && Math.abs(point[0]) <= 180 && Math.abs(point[1]) <= 90;
        for (const key of new Set(keys)) {
          let point;
          try {
            point = JSON.parse(window.sessionStorage.getItem(storageKey(key)));
          } catch {
            // Private browsing settings, quota and malformed entries must not block the map.
          }
          if (validPosition(point)) converted.set(key, point);
          else missing.add(key);
        }
        const pending = [...missing];
        // The provider accepts up to 40 GPS points in one conversion request.
        for (let start = 0; start < pending.length; start += 40) {
          const batch = pending.slice(start, start + 40);
          const locations = batch.join('|');
          const query = new URLSearchParams({locations, coordsys:'gps', output:'json'});
          const response = await fetch('/_AMapService/v3/assistant/coordinate/convert?' + query);
          if (!response.ok) throw new Error('conversion:http');
          const result = await response.json();
          if (result.status !== '1' || typeof result.locations !== 'string')
            throw new Error('conversion:service');
          const points = result.locations.split(';').map(value => value.split(',').map(Number));
          if (points.length !== batch.length || points.some(point => !validPosition(point)))
            throw new Error('conversion:coordinates');
          for (let i = 0; i < batch.length; i++) {
            converted.set(batch[i], points[i]);
            try {
              window.sessionStorage.setItem(storageKey(batch[i]), JSON.stringify(points[i]));
            } catch {
              // This page still has the converted position in memory.
            }
          }
        }
        return keys.map(key => converted.get(key));
      }
      status.textContent = '正在准备地图位置…';
      const hasSchool = Array.isArray(data.school) && data.school.length === 2;
      const converted = await convertGpsList([
        ...data.points.map(point => point.position),
        ...(hasSchool ? [data.school] : [])
      ]);
      const positions = converted.slice(0, data.points.length);
      if (finished) return;
      map = new AMap.Map('live-map', {center: positions[0], zoom: 14, viewMode: '2D',scrollWheel:false});
      const circle = new AMap.Circle({center:positions[0], radius:data.radius,
        strokeColor:'#286b56', strokeWeight:1, fillColor:'#286b56', fillOpacity:0.035});
      map.add(circle);
      const markers = [];
      const pins = [];
      const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
      let selectedPin, selectedRow;
      function selectPoint(pin, row) {
        selectedPin?.classList.remove('chosen');
        selectedRow?.classList.remove('selected');
        selectedPin = pin;
        selectedRow = row;
        pin?.classList.add('chosen');
        row?.classList.add('selected');
      }
      function linkPreview(row, pin, marker, name) {
        pin.dataset.label = name;
        function preview() {
          const active = row.matches(':hover,:focus-visible,:has(:focus-visible)') ||
                         pin.matches(':hover,:focus-visible');
          row.classList.toggle('preview', active);
          pin.classList.toggle('hot', active);
          marker.setTop?.(active);
        }
        for (const element of [row, pin]) {
          for (const event of ['mouseenter','mouseleave','focusin','focusout'])
            element.addEventListener(event, preview);
        }
      }
      const info = new AMap.InfoWindow({autoMove:false,offset:new AMap.Pixel(0,-18)});
      function openPanel(panel,position) {
        info.setContent(panel); info.open(map,position);
        requestAnimationFrame(()=>{
          if(!panel.isConnected)return;
          const bounds = document.getElementById('live-map').getBoundingClientRect();
          const rect = panel.getBoundingClientRect();
          const dx = Math.max(0,bounds.left+22-rect.left) - Math.max(0,rect.right+22-bounds.right);
          const dy = Math.max(0,bounds.top+22-rect.top) - Math.max(0,rect.bottom+20-bounds.bottom);
          if(dx||dy)map.panBy(dx,dy,true);
        });
      }
      function showInfo(point, index) {
        const panel = document.createElement('div'); panel.className='map-popup';
        const title = document.createElement('strong'); title.textContent = point.name;
        const address = document.createElement('p'); address.textContent = point.address || '地址未知';
        const note = document.createElement('small'); note.textContent = '已入库参考点 · 入口待核对';
        panel.append(title,address,note);
        const card = document.getElementById('place-' + point.id);
        selectPoint(pins[index],card);
        if (card) {
          const list=card.parentNode;
          if(card.offsetTop<list.scrollTop || card.offsetTop+card.offsetHeight>list.scrollTop+list.clientHeight)
            list.scrollTo({top:card.offsetTop,behavior:reducedMotion.matches?'instant':'smooth'});
          const button = document.createElement('button'); button.type='button'; button.textContent='查看详情';
          button.onclick = () => card.querySelector('[data-open]').click(); panel.append(button);
        } else if (point.kind === 'community') {
          const link = document.createElement('a'); link.textContent='查询该小区周边';
          link.href='/?'+new URLSearchParams({community:String(point.id),radius:String(data.radius),kind:'all'}); panel.append(link);
        }
        openPanel(panel,positions[index]);
      }
      data.points.forEach((point, i) => {
        const content = document.createElement('button');
        content.type = 'button';
        content.className = 'live-pin ' + point.kind + (i && point.kind === 'community' ? ' nearby-pin' : '');
        content.textContent = point.kind === 'community' ? (i === 0 ? '家' : '') : String(i);
        content.setAttribute('aria-label', '查看 ' + point.name);
        const marker = new AMap.Marker({position:positions[i], content:content, anchor:'center',
          offset:new AMap.Pixel(0, 0), title:point.name});
        content.addEventListener('click', event => {
          event.stopPropagation();
          showInfo(point,i);
          status.textContent = point.name + ' · 区域参考点，具体入口待核实';
        });
        map.add(marker); markers.push(marker); pins.push(content);
        const card = document.getElementById('place-' + point.id);
        if (card) {
          linkPreview(card,content,marker,point.name);
          const locate = card.querySelector('.locate-place');
          locate.onclick = () => {
            if(!visible(point,i)){layer.value='default';setLayer();}
            map.setZoomAndCenter(16, positions[i],true);
            document.body.classList.add('show-map');
            status.textContent = point.name + ' · 区域参考点，具体入口待核实';
            showInfo(point,i);
          };

        }
      });
      document.getElementById('zoom-in').onclick=()=>map.zoomIn();
      document.getElementById('zoom-out').onclick=()=>map.zoomOut();
      const reset = document.getElementById('map-reset');
      const layer = document.getElementById('map-layer');
      const boxStatus = document.getElementById('map-box-status');
      const boxList = document.getElementById('map-box-list');
      let tool = null, selectedBounds = null, loadingTool = false;
      function visible(point,i) {
        return layer.value === 'all' || (layer.value === 'bank' && point.kind !== 'community') ||
          (layer.value === 'community' && point.kind === 'community') ||
          (layer.value === 'default' && (i === 0 || point.kind !== 'community'));
      }
      function matchingBox() {
        boxList.replaceChildren();
        if (!selectedBounds) return;
        const selected = data.points.map((point,i)=>({point,i})).filter(({point,i})=>visible(point,i) && selectedBounds.contains(new AMap.LngLat(...positions[i])));
        boxStatus.textContent = '框选命中已入库地点 '+selected.length+' 处（当前图层）';
        selected.forEach(({point,i})=>{
          const entry=document.createElement('li'), button=document.createElement('button');
          button.type='button'; button.textContent=point.name; button.onclick=()=>showInfo(point,i); entry.append(button); boxList.append(entry);
        });
      }
      // Screen offsets only. Info windows and box selection keep the true coordinates.
      const offsets = [];
      for(let a=-6;a<=6;a++) for(let b=-6;b<=6;b++) offsets.push([36*a,36*b]);
      offsets.sort(([a,b],[c,d])=>a*a+b*b-c*c-d*d);
      function separateMarkers() {
        const occupied = [];
        const area = document.getElementById('live-map');
        const w = area.clientWidth, h = area.clientHeight;
        data.points.forEach((point, i) => {
          if (!visible(point, i)) return;
          const pixel = map.lngLatToContainer(new AMap.LngLat(...positions[i]));
          const x = pixel.getX(), y = pixel.getY();
          if (x<0 || y<0 || x>w || y>h) {
            pins[i].style.visibility = 'hidden';
            markers[i].setOffset(new AMap.Pixel(0,0));
            return;
          }
          pins[i].style.visibility = '';
          const size = pins[i].classList.contains('nearby-pin') ? 13 : 18;
          const free = ([dx,dy]) => !occupied.some(([u,v,r]) =>
            Math.abs(u-x-dx)<size+r-1 && Math.abs(v-y-dy)<size+r-1);
          const [dx,dy] = offsets.find(([a,b])=>x+a>=17 && x+a<=w-17 &&
            y+b>=17 && y+b<=h-17 && free([a,b])) || offsets.find(free) || [0,0];
          occupied.push([x+dx,y+dy,size]);
          markers[i].setOffset(new AMap.Pixel(dx,dy));
          pins[i].title = point.name + (dx || dy ? ' · 标记已错开，放大查看参考位置' : '');
        });
      }
      map.on('zoomend', separateMarkers);
      map.on('moveend', separateMarkers);
      function setLayer() {
        selectPoint(null,null);
        document.getElementById('live-map').closest('.canvas').classList.toggle('show-nearby', ['all','community'].includes(layer.value));
        markers.forEach((marker,i)=>{if(visible(data.points[i],i)) marker.show(); else marker.hide();});
        separateMarkers();
        info.close(); matchingBox();
      }
      function clearBox() {
        if(tool) tool.close(true); selectedBounds=null; boxList.replaceChildren();
        boxStatus.textContent='图层和框选只作用于当前查询范围内的入库标记，不改变地点列表；高德临时候选独立显示。';
      }
      layer.onchange = setLayer;
      document.getElementById('map-box-clear').onclick = clearBox;
      document.getElementById('map-box').onclick = () => {
        if (loadingTool) return;
        function draw() {clearBox(); tool.rectangle({strokeColor:'#163b65',fillColor:'#286b56',fillOpacity:.12}); boxStatus.textContent='在地图上按住鼠标拖出矩形。';}
        if(tool) {draw(); return;}
        loadingTool=true; boxStatus.textContent='正在加载框选工具…';
        const toolTimeout=setTimeout(()=>{if(loadingTool){loadingTool=false; boxStatus.textContent='框选工具加载超时，可稍后重试。';}},10000);
        AMap.plugin(['AMap.MouseTool'],()=>{
          clearTimeout(toolTimeout);
          if(!loadingTool || tool) return;
          loadingTool=false;
          tool=new AMap.MouseTool(map);
          tool.on('draw', event=>{selectedBounds=event.obj.getBounds(); tool.close(false); matchingBox();});
          draw();
        });
      };
      reset.onclick = () => {clearBox(); layer.value='default'; setLayer(); map.setFitView([circle, ...markers.filter((_,i)=>visible(data.points[i],i))], false, [35,35,35,35]);};
      setLayer();
      if (hasSchool) {
        const livePanel = document.getElementById('amap-live-search');
        const searchStatus = document.getElementById('amap-search-status');
        const resultPanel = document.getElementById('amap-search-results');
        const liveResults = document.getElementById('amap-live-results');
        const liveCount = document.getElementById('amap-live-count');
        const pager = document.getElementById('amap-live-pager');
        const prevPage = document.getElementById('amap-prev-page');
        const nextPage = document.getElementById('amap-next-page');
        const pageLabel = document.getElementById('amap-page-label');
        const searchButtons = [...document.querySelectorAll('[data-amap-search]')];
        document.getElementById('live-slot').append(livePanel);
        liveResults.insertBefore(resultPanel, pager);
        const liveTab=document.getElementById('live-mode'), savedTab=document.getElementById('saved-mode');
        liveTab.disabled=false;
        liveTab.removeAttribute('title');
        function switchMode(live){
          selectPoint(null,null);
          liveTab.setAttribute('aria-pressed',live);
          savedTab.setAttribute('aria-pressed',!live);
          liveResults.hidden=!live;
          document.getElementById('saved-places').hidden=live;
          document.querySelector('.finder').classList.toggle('real',live);
          document.body.classList.remove('show-map');
          info.close();
          document.getElementById('layers').open=false;
          if(live){clearBox();markers.forEach(marker=>marker.hide());map.remove(circle);}
          else map.add(circle);
        }
        liveTab.onclick=()=>{if(!liveResults.hidden)return;switchMode(true); if(!activeKeyword&&!searchButtons[0].disabled)search('银行',1);};
        savedTab.onclick=()=>{if(liveResults.hidden)return;switchMode(false);document.getElementById('amap-search-clear').click();};
        let searchMarkers = [];
        let schoolCenter = converted[data.points.length];
        let activeKeyword = '', currentPage = 0, totalPages = 0, requestId = 0;
        livePanel.hidden = false;
        const restore = reset.onclick;
        reset.onclick=()=>{
          if(liveResults.hidden)return restore();
          selectPoint(null,null);
          info.close();
          if(searchMarkers.length)map.setFitView(searchMarkers,true,[36,36,36,36],16);
          else map.setZoomAndCenter(14,schoolCenter,true);
        };
        function clearResults() {
          selectPoint(null,null);
          map.remove(searchMarkers);
          searchMarkers = [];
          resultPanel.replaceChildren();
        }
        async function search(keyword, page) {
          const thisRequest = ++requestId;
          liveResults.setAttribute('aria-busy','true');
          searchButtons.forEach(button => {
            button.disabled = true;
            button.setAttribute('aria-pressed',button.dataset.amapSearch === keyword);
          });
          prevPage.disabled = true; nextPage.disabled = true;
          info.close(); clearResults(); pager.hidden=true; liveCount.textContent='';
          markers.forEach(marker=>marker.hide());
          searchStatus.textContent = '正在查询学校附近的' + keyword + '（第 ' + page + ' 页）…';
          try {
            const query = new URLSearchParams({location:schoolCenter.join(','), radius:'3000',
              keywords:keyword, offset:'10', page:String(page), output:'json'});
            const response = await fetch('/_AMapService/v3/place/around?' + query);
            if (!response.ok) throw new Error('http');
            const result = await response.json();
            if (thisRequest !== requestId) return;
            if (result.status !== '1' || !Array.isArray(result.pois)) throw new Error('service');
            for (const poi of result.pois) {
                const name = String(poi.name || '未命名地点');
                const address = String(poi.address || '地址未知');
                const point = String(poi.location || '').split(',').map(Number);
                const item = document.createElement('button'); item.type='button';
                item.className = 'amap-result';
                const title = document.createElement('strong'); title.textContent = (resultPanel.children.length+1)+' · '+name;
                const detail = document.createElement('span'); detail.textContent = address;
                item.append(title, detail); resultPanel.append(item);
                if (point.length === 2 && point.every(Number.isFinite)) {
                  const badge=document.createElement('button');
                  badge.className='live-pin'; badge.type='button';
                  badge.textContent=String(resultPanel.children.length);
                  badge.setAttribute('aria-label',name);
                  const marker = new AMap.Marker({position:point, title:name,content:badge,anchor:'center'});
                  marker.on('click', () => {
                    selectPoint(badge,item);
                    info.close();
                    resultPanel.scrollTo({top:item.offsetTop,behavior:reducedMotion.matches?'instant':'smooth'});
                    document.body.classList.remove('show-map');
                    searchStatus.textContent = ''; });
                  map.add(marker); searchMarkers.push(marker);
                  linkPreview(item,badge,marker,name);
                  item.onclick = () => {
                    selectPoint(badge,item);
                    map.setZoomAndCenter(16, point,true);
                    document.body.classList.add('show-map');
                    const panel=document.createElement('div'); panel.className='map-popup';
                    panel.append(title.cloneNode(true),detail.cloneNode(true));
                    openPanel(panel,point);
                  };
                } else {
                  item.disabled=true;
                }
            }
            if(!result.pois.length)resultPanel.textContent='没有找到匹配地点';
            if(searchMarkers.length)map.setFitView(searchMarkers,true,[36,36,36,36],16);
            status.textContent='学校周边 · 高德实时候选 '+result.pois.length+' 条';
            const reportedTotal = Number.parseInt(result.count, 10);
            const total = Number.isFinite(reportedTotal) && reportedTotal >= 0 ? reportedTotal : result.pois.length;
            activeKeyword = keyword; currentPage = page;
            totalPages = Math.max(1, Math.ceil(total / 10));
            liveCount.textContent = '约 ' + String(total) + ' 条';
            pageLabel.textContent = '第 ' + page + ' / ' + totalPages + ' 页 · 本页 ' + result.pois.length + ' 条';
            pager.hidden = totalPages <= 1;
            prevPage.disabled = page <= 1;
            nextPage.disabled = page >= totalPages;
            searchStatus.textContent = '';
            liveResults.hidden = false;
            resultPanel.scrollTop=0;
          } catch (_) {
            if (thisRequest === requestId)
              searchStatus.textContent = '学校坐标转换或地点搜索失败，请检查服务权限或稍后再试。';
          } finally {
            if (thisRequest === requestId) {
              liveResults.removeAttribute('aria-busy');
              searchButtons.forEach(button => { button.disabled = false; });
            }
          }
        }
        searchButtons.forEach(button => {
          button.addEventListener('click', () => {
            search(button.dataset.amapSearch, 1);
          });
        });
        prevPage.onclick = () => { if (currentPage > 1) search(activeKeyword, currentPage - 1); };
        nextPage.onclick = () => { if (currentPage < totalPages) search(activeKeyword, currentPage + 1); };
        document.getElementById('amap-search-clear').onclick = () => {
          ++requestId;
          searchButtons.forEach(button => button.setAttribute('aria-pressed',false));
          liveResults.removeAttribute('aria-busy');
          clearResults();
          info.close(); liveCount.textContent='';
          pager.hidden = true;
          activeKeyword = ''; currentPage = 0; totalPages = 0;
          searchButtons.forEach(button => { button.disabled = false; });
          status.textContent='地图已重置 · 显示收录地点'; searchStatus.textContent = '已清除。';
          reset.onclick();
          if(!liveResults.hidden)markers.forEach(marker=>marker.hide());
        };
      }
      map.on('complete', () => {
        if (finished) return;
        finished = true; clearTimeout(timer);
        separateMarkers();
        status.textContent = '地图已加载 · 点击编号查看详情。位置为区域参考点。';
        document.getElementById('map-tools').hidden = false;
      });
      reset.onclick();
    } catch (error) { fail('地图或坐标转换失败' + (error.message.startsWith('conversion:') ? '（' + error.message.slice(11) + '）' : '') + '，请检查配置与服务权限'); }
  };
  if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',()=>document.head.appendChild(sdk),{once:true});
  else document.head.appendChild(sdk);
})();
</script>'''
