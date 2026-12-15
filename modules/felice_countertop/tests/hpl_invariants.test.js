'use strict';
// Independent verification of emitted physical layouts, not of search internals.
const assert = require('node:assert/strict');
const core = require('../upload/catalog/view/javascript/felice_countertop/core.js');
const EPS = 1e-6;
let verified = 0;

function verify(result, catalog) {
  assert.equal(result.ok, true, JSON.stringify(result.errors));
  const parts = new Map(result.parts.map(p => [p.id, p]));
  const stock = new Map(catalog.products.map(p => [p.id, p]));
  for (const option of result.options) {
    const seen = new Set(), used = new Map();
    let material = 0;
    for (const sheet of option.sheets) {
      const product = stock.get(sheet.productId);
      assert(product, 'unknown product');
      used.set(product.id, (used.get(product.id) || 0) + 1);
      assert(used.get(product.id) <= Math.floor(product.quantity), 'oversells stock');
      assert.equal(sheet.length, product.length);
      assert.equal(sheet.width, product.width);
      material += product.price;
      const ps = sheet.placements;
      for (let i = 0; i < ps.length; i++) {
        const p = ps[i], part = parts.get(p.partId);
        assert(part, 'unknown part');
        assert(!seen.has(p.partId), 'duplicated part');
        seen.add(p.partId);
        assert(p.x >= -EPS && p.y >= -EPS);
        assert(p.x + p.width <= sheet.length + EPS, 'out of sheet length');
        assert(p.y + p.height <= sheet.width + EPS, 'out of sheet width');
        assert.equal(p.width, p.rotated ? part.blankWidth : part.blankLength);
        assert.equal(p.height, p.rotated ? part.blankLength : part.blankWidth);
        if (option.mode === 'aligned' && product.directional !== false) {
          assert.equal(p.grainAxis, option.grainAxis, 'assembled direction differs');
        }
        for (let j = 0; j < i; j++) {
          const q = ps[j], gap = 2;
          const separated = p.x + p.width + gap <= q.x + EPS || q.x + q.width + gap <= p.x + EPS ||
            p.y + p.height + gap <= q.y + EPS || q.y + q.height + gap <= p.y + EPS;
          assert(separated, 'overlap or missing kerf');
        }
      }
    }
    assert.equal(seen.size, parts.size, 'missing parts');
    assert(Math.abs(material - option.materialTotal) < 0.011, 'material price mismatch');
    assert(Math.abs(option.total - material - result.works.total) < 0.011, 'grand total mismatch');
    verified++;
  }
  for (const aligned of result.options.filter(o => o.mode === 'aligned')) {
    const free = result.options.find(o => o.mode === 'free' && o.decorKey === aligned.decorKey && o.manufacturer === aligned.manufacturer);
    assert(free, 'missing free comparison');
    assert(free.materialTotal <= aligned.materialTotal + 0.011, 'free mode costs more than constrained layout');
  }
}

const catalog = {version: '0.2.5', currency: 'RUB', products: [
  {id: 101, name: 'TEST wide', manufacturer: 'Arcobaleno', decorKey: 'fixture-oak', decorName: 'TEST OAK', length: 3050, width: 1320, thickness: 12, quantity: 3, price: 20000, directional: true},
  {id: 102, name: 'TEST narrow', manufacturer: 'Arcobaleno', decorKey: 'fixture-oak', decorName: 'TEST OAK', length: 3050, width: 650, thickness: 12, quantity: 3, price: 10200, directional: true},
  {id: 103, name: 'TEST long', manufacturer: 'Arcobaleno', decorKey: 'fixture-oak', decorName: 'TEST OAK', length: 4200, width: 650, thickness: 12, quantity: 2, price: 13500, directional: true},
  {id: 201, name: 'TEST Eterno', manufacturer: 'Этерно', decorKey: 'fixture-stone', decorName: 'TEST STONE', length: 3050, width: 1320, thickness: 12, quantity: 3, price: 19000, directional: true}
]};
for (const shape of ['straight', 'l', 'u', 'island']) {
  const p = core.preset(shape, {a: 2400, b: 1700, c: 1600, depth: 600, finish: 'clean'});
  verify(core.calculate(p, catalog), catalog);
}
for (const shape of ['l', 'u']) {
  for (const depths of [[450, 550, 750], [800, 450, 650], [600, 800, 400]]) {
    const p = core.preset(shape, {a: 2600, b: 1700, c: 1600,
      depthA: depths[0], depthB: depths[1], depthC: depths[2], finish: 'clean'});
    const r = core.calculate(p, catalog);
    assert(r.options.length > 0, 'different-depth preset has no feasible fixture layout');
    verify(r, catalog);
  }
}
let seed = 891233;
function random() { seed = (1664525 * seed + 1013904223) >>> 0; return seed / 4294967296; }
for (let run = 0; run < 24; run++) {
  const p = core.preset('straight', {a: 1000, depth: 600, finish: 'clean'});
  p.shape = 'custom';
  p.parts = Array.from({length: 1 + Math.floor(random() * 5)}, (_, i) => ({
    id: 'P' + i, length: 500 + Math.floor(random() * 2300), width: 350 + Math.floor(random() * 450),
    x: i * 3200, y: 0, angle: random() < 0.5 ? 0 : 90, quantity: 1, finish: random() < 0.3 ? 'rough' : 'clean'
  }));
  p.jointCount = 0;
  verify(core.calculate(p, catalog), catalog);
}
console.log('PASS independent placement / kerf / allowance / stock / grain / price invariants: ' + verified + ' layouts');
