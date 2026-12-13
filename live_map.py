"""AMap display and tightly scoped local security-code proxy."""
import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request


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


def map_widget(community, rows, radius, config, fallback, school=None, nearby_homes=()):
    if not config:
        return '<p class="map-status">未配置在线地图，当前显示位置示意图。</p>' + fallback
    if not config.get('web_key'):
        return '<p class="map-status">在线地图还缺少高德 Web 服务 Key。请运行「配置地图.cmd」补填后重新启动。</p>' + fallback
    points = [dict(id=community['id'], name=community['name'], kind='community',
                   address=community['address'], position=[community['longitude'], community['latitude']])]
    points += [dict(id=row['id'], name=row['name'], kind=row['kind'],
                    address=row['address'], position=[row['longitude'], row['latitude']]) for row in rows]
    points += [dict(id=row['id'], name=row['name'], kind='community', address=row['address'],
                    position=[row['longitude'], row['latitude']]) for row in nearby_homes]
    data = json.dumps(dict(key=config['js_key'], points=points, radius=radius, school=school), ensure_ascii=True).replace('<', '\\u003c')
    return '''<div id="live-map" aria-label="周边高德地图"></div>
<p id="map-status" class="map-status" role="status">正在加载高德地图…</p>
<div id="map-tools" hidden>
<button type="button" id="map-reset">重置地图</button>
<label>入库图层 <select id="map-layer"><option value="default">当前查询</option><option value="all">银行和小区</option><option value="bank">仅银行和 ATM</option><option value="community">仅小区</option></select></label>
<button type="button" id="map-box">框选地点</button><button type="button" id="map-box-clear">清除框选</button>
<p id="map-box-status" role="status">图层和框选只作用于当前查询范围内的入库标记，不改变地点列表；高德临时候选独立显示。</p><ul id="map-box-list"></ul>
</div>
<div id="amap-live-search" hidden>
<h4>高德实时查找</h4>
<p>按学校周边 3 公里临时查看高德地点。结果由高德直接显示，不计入邻境已入库数量。</p>
<button type="button" data-amap-search="银行">查银行</button>
<button type="button" data-amap-search="住宅小区">查小区</button>
<button type="button" id="amap-search-clear">清除实时结果</button>
<p id="amap-search-status" role="status">点击按钮后开始搜索。</p>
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
        const converted = [];
        // The provider accepts up to 40 GPS points in one conversion request.
        for (let start = 0; start < input.length; start += 40) {
          const batch = input.slice(start, start + 40);
          const locations = batch.map(position => position.map(value => Number(value).toFixed(6)).join(',')).join('|');
          const query = new URLSearchParams({locations, coordsys:'gps', output:'json'});
          const response = await fetch('/_AMapService/v3/assistant/coordinate/convert?' + query);
          if (!response.ok) throw new Error('conversion:http');
          const result = await response.json();
          if (result.status !== '1' || typeof result.locations !== 'string')
            throw new Error('conversion:service');
          const points = result.locations.split(';').map(value => value.split(',').map(Number));
          if (points.length !== batch.length || points.some(point => point.length !== 2 || !point.every(Number.isFinite)))
            throw new Error('conversion:coordinates');
          converted.push(...points);
        }
        return converted;
      }
      status.textContent = '正在准备地图位置…';
      const hasSchool = Array.isArray(data.school) && data.school.length === 2;
      const converted = await convertGpsList([
        ...data.points.map(point => point.position),
        ...(hasSchool ? [data.school] : [])
      ]);
      const positions = converted.slice(0, data.points.length);
      if (finished) return;
      map = new AMap.Map('live-map', {center: positions[0], zoom: 14, viewMode: '2D'});
      const circle = new AMap.Circle({center:positions[0], radius:data.radius,
        strokeColor:'#2563eb', strokeWeight:1, fillColor:'#2563eb', fillOpacity:0.08});
      map.add(circle);
      const markers = [];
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
        if (card) {
          const button = document.createElement('button'); button.type='button'; button.textContent='查看地点卡片';
          button.onclick = () => {location.hash=card.id;card.scrollIntoView({block:'nearest'}); card.focus({preventScroll:true});}; panel.append(button);
        } else if (point.kind === 'community') {
          const link = document.createElement('a'); link.textContent='查询该小区周边';
          link.href='/?'+new URLSearchParams({community:String(point.id),radius:String(data.radius),kind:'all'}); panel.append(link);
        }
        openPanel(panel,positions[index]);
      }
      data.points.forEach((point, i) => {
        const content = document.createElement('button');
        content.type = 'button';
        content.className = 'live-pin ' + point.kind;
        content.textContent = point.kind === 'community' ? (i === 0 ? '家' : '区') : String(i);
        content.setAttribute('aria-label', '查看 ' + point.name);
        const marker = new AMap.Marker({position:positions[i], content:content, anchor:'center',
          offset:new AMap.Pixel(0, 0), title:point.name});
        content.addEventListener('click', event => {
          event.stopPropagation();
          showInfo(point,i);
          status.textContent = point.name + ' · 区域参考点，具体入口待核实';
        });
        map.add(marker); markers.push(marker);
        const card = document.getElementById('place-' + point.id);
        if (card) {
          card.onmouseenter = () => content.classList.add('hot');
          card.onmouseleave = () => content.classList.remove('hot');
          const locate = document.createElement('button');
          locate.type = 'button'; locate.className = 'locate-place'; locate.textContent = '在地图中查看';
          locate.onclick = () => {
            if(!visible(point,i)){layer.value='default';setLayer();}
            map.setZoomAndCenter(16, positions[i],true);
            document.getElementById('live-map').scrollIntoView({block:'center'});
            status.textContent = point.name + ' · 区域参考点，具体入口待核实';
            showInfo(point,i);
          };
          card.appendChild(locate);
        }
      });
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
      function separateMarkers() {
        const occupied = [];
        data.points.forEach((point, i) => {
          if (!visible(point, i)) return;
          const pixel = map.lngLatToContainer(new AMap.LngLat(...positions[i]));
          const x = pixel.getX(), y = pixel.getY();
          let offset = 0;
          // Fit the 32px buttons in a horizontal row with a small gap.
          while (occupied.some(([left, top]) => Math.abs(left - (x + offset)) < 36 &&
                                                Math.abs(top - y) < 36)) {
            offset = offset > 0 ? -offset : 36 - offset;
          }
          occupied.push([x + offset, y]);
          markers[i].setOffset(new AMap.Pixel(offset, 0));
        });
      }
      map.on('zoomend', separateMarkers);
      map.on('moveend', separateMarkers);
      function setLayer() {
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
        function draw() {clearBox(); tool.rectangle({strokeColor:'#163b65',fillColor:'#2563eb',fillOpacity:.12}); boxStatus.textContent='在地图上按住鼠标拖出矩形。';}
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
        liveResults.insertBefore(resultPanel, pager);
        let searchMarkers = [];
        let schoolCenter = converted[data.points.length];
        let activeKeyword = '', currentPage = 0, totalPages = 0, requestId = 0;
        livePanel.hidden = false;
        function clearResults() {
          map.remove(searchMarkers);
          searchMarkers = [];
          resultPanel.replaceChildren();
        }
        async function search(keyword, page) {
          const thisRequest = ++requestId;
          searchButtons.forEach(button => { button.disabled = true; });
          prevPage.disabled = true; nextPage.disabled = true;
          info.close(); clearResults(); liveResults.hidden = true;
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
                const title = document.createElement('strong'); title.textContent = name;
                const detail = document.createElement('span'); detail.textContent = address;
                item.append(title, detail); resultPanel.append(item);
                if (point.length === 2 && point.every(Number.isFinite)) {
                  const marker = new AMap.Marker({position:point, title:name});
                  marker.on('click', () => {
                    resultPanel.querySelectorAll('.active').forEach(el=>el.classList.remove('active'));
                    item.classList.add('active'); item.scrollIntoView({block:'nearest'});
                    searchStatus.textContent = name + ' · 高德实时候选'; });
                  map.add(marker); searchMarkers.push(marker);
                  item.onmouseenter = () => marker.setTop?.(true);
                  item.onmouseleave = () => marker.setTop?.(false);
                  item.onclick = () => {
                    map.setZoomAndCenter(16, point,true);
                    document.getElementById('live-map').scrollIntoView({block:'center'});
                    const panel=document.createElement('div'); panel.className='map-popup';
                    panel.append(title.cloneNode(true),detail.cloneNode(true));
                    openPanel(panel,point);
                  };
                } else {
                  item.disabled=true;
                }
            }
            if(searchMarkers.length)map.setFitView(searchMarkers,true,[36,36,36,36],16);
            status.textContent='学校周边 · 高德实时候选 '+result.pois.length+' 条';
            const reportedTotal = Number.parseInt(result.count, 10);
            const total = Number.isFinite(reportedTotal) && reportedTotal >= 0 ? reportedTotal : result.pois.length;
            activeKeyword = keyword; currentPage = page;
            totalPages = Math.max(1, Math.ceil(total / 10));
            liveCount.textContent = '接口约 ' + String(total) + ' 条';
            pageLabel.textContent = '第 ' + page + ' / ' + totalPages + ' 页 · 本页 ' + result.pois.length + ' 条';
            pager.hidden = totalPages <= 1;
            prevPage.disabled = page <= 1;
            nextPage.disabled = page >= totalPages;
            searchStatus.textContent = '本页显示 ' + result.pois.length + ' 条高德实时候选；未加入邻境数据库。';
            liveResults.hidden = false;
            liveResults.scrollIntoView({block:'start'});
          } catch (_) {
            if (thisRequest === requestId)
              searchStatus.textContent = '学校坐标转换或地点搜索失败，请检查服务权限或稍后再试。';
          } finally {
            if (thisRequest === requestId) searchButtons.forEach(button => { button.disabled = false; });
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
          clearResults();
          liveResults.hidden = true;
          pager.hidden = true;
          activeKeyword = ''; currentPage = 0; totalPages = 0;
          searchButtons.forEach(button => { button.disabled = false; });
          status.textContent='地图已重置 · 显示收录地点'; searchStatus.textContent = '已清除实时结果。';
          reset.onclick();
        };
      }
      map.on('complete', () => {
        if (finished) return;
        finished = true; clearTimeout(timer);
        status.textContent = '地图已加载 · 可拖动、滚轮缩放；点编号查看详情。位置为区域参考点。';
        document.getElementById('map-tools').hidden = false;
      });
      reset.onclick();
    } catch (error) { fail('地图或坐标转换失败' + (error.message.startsWith('conversion:') ? '（' + error.message.slice(11) + '）' : '') + '，请检查配置与服务权限'); }
  };
  if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',()=>document.head.appendChild(sdk),{once:true});
  else document.head.appendChild(sdk);
})();
</script>'''
