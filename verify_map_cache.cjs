// Exercise the shipped converter with controlled storage and proxy responses.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const source = fs.readFileSync(path.join(process.argv[2] || __dirname, 'live_map.py'), 'utf8');
const converter = source.slice(source.indexOf('      async function convertGpsList'),
                               source.indexOf("      status.textContent = '正在准备地图位置…';"));
assert.ok(converter.startsWith('      async function convertGpsList'));
const endpoint = '/_AMapService/v3/assistant/coordinate/convert';
const prefix = 'linjing:amap:gps-to-gcj02:v1:';
const points = Array.from({length: 42}, (_, i) => [114 + i / 1000, 22.7]);

function page(storage, options = {}) {
  const calls = [];
  const window = {
    get sessionStorage() {
      if (options.blockRead) throw new Error('Storage blocked');
      return {
        getItem: k => storage.get(k) ?? null,
        setItem(k, v) {
          if (options.blockWrite) throw new Error('Storage quota');
          storage.set(k, v);
        }
      };
    }
  };
  const fetch = async url => {
    const u = new URL(url, 'http://localhost');
    assert.equal(u.pathname, endpoint);
    assert.equal(u.searchParams.get('coordsys'), 'gps');
    const batch = u.searchParams.get('locations').split('|');
    calls.push(batch);
    return {
      ok: true,
      json: async () => ({
        status: '1',
        locations: options.invalid ? 'NaN,22' : batch.map(p => {
          const [lon, lat] = p.split(',').map(Number);
          return [lon + .004, lat - .003].join(',');
        }).join(';')
      })
    };
  };
  return {calls, run: vm.runInNewContext('(' + converter + ')', {window, fetch, URLSearchParams})};
}

async function main() {
  const storage = new Map();
  const cold = page(storage);
  const first = await cold.run([...points, points[0]]);
  assert.equal(first.length, 43);
  assert.equal(String(first[42]), String(first[0]));
  assert.deepEqual(cold.calls.map(batch => batch.length), [40, 2]);
  assert.equal(storage.size, 42);
  const warm = page(storage);
  const reordered = await warm.run([points[41], points[0]]);
  assert.equal(String(reordered[0]), String(first[41]));
  assert.equal(String(reordered[1]), String(first[0]));
  assert.equal(warm.calls.length, 0);
  const partial = page(storage);
  await partial.run([points[0], [115, 23]]);
  assert.deepEqual(partial.calls, [['115.000000,23.000000']]);
  storage.set(prefix + '114.000000,22.700000', 'broken');
  const corrupt = page(storage);
  await corrupt.run([points[0]]);
  assert.equal(corrupt.calls.length, 1);
  const disabled = page(new Map(), {blockRead: true});
  assert.equal((await disabled.run([points[0]])).length, 1);
  assert.equal(disabled.calls.length, 1);
  const full = page(new Map(), {blockWrite: true});
  assert.equal((await full.run([points[0]])).length, 1);
  const failedStore = new Map();
  await assert.rejects(page(failedStore, {invalid: true}).run([points[0]]), /conversion:coordinates/);
  assert.equal(failedStore.size, 0);
  console.log('PASS cold batches, same-tab reload, partial hits, duplicate order, invalid response, and storage fallback');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
