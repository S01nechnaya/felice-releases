'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {performance} = require('node:perf_hooks');
const core = require('../upload/catalog/view/javascript/felice_countertop/core.js');

function product(overrides = {}) {
  return Object.assign({id: 1, name: 'Тестовый лист', manufacturer: 'Arcobaleno',
    decorKey: 'oak-matt', decorName: 'Дуб матовый', length: 3000, width: 1300,
    thickness: 12, quantity: 10, price: 10000, directional: true}, overrides);
}
function catalog(products, extra = {}) {
  return Object.assign({version: '0.2.8', currency: 'RUB', products,
    settings: {kerf: 2, allowance: 2, maxParts: 20}}, extra);
}
function project(parts, extra = {}) {
  return Object.assign({shape: 'custom',
    parts: parts.map((p, i) => Object.assign({id: 'T' + (i + 1), length: 1000, width: 600,
      x: i * 10000, y: 0, angle: 0, quantity: 1, finish: 'clean'}, p)),
    jointType: 'euro', jointCount: 0, grainMode: 'aligned', operations: {}}, extra);
}
function option(report, mode = 'free') {
  const found = report.options.find(o => o.mode === mode);
  assert.ok(found, 'Missing ' + mode + ' option: ' + JSON.stringify(report.unavailable));
  return found;
}
function equalMoney(actual, expected) {
  assert.equal(Math.round(actual * 100), Math.round(expected * 100));
}

// Independent checker: a guillotine cut must separate nonempty groups without
// touching a blank, and leave the full kerf between the two resulting groups.
function guillotine(rects, kerf) {
  if (rects.length <= 1) return true;
  for (const [pos, size] of [['x', 'width'], ['y', 'height']]) {
    for (const r of rects) {
      const cut = r[pos] + r[size];
      const first = rects.filter(v => v[pos] + v[size] <= cut + 1e-7);
      const second = rects.filter(v => v[pos] >= cut + kerf - 1e-7);
      if (first.length && second.length && first.length + second.length === rects.length &&
          guillotine(first, kerf) && guillotine(second, kerf)) return true;
    }
  }
  return false;
}
function checkLayouts(report, stock) {
  assert.equal(report.ok, true, report.errors.join('; '));
  const parts = new Map(report.parts.map(p => [p.id, p]));
  const products = new Map(stock.products.map(p => [String(p.id), p]));
  for (const o of report.options.concat(report.orderOptions || [])) {
    const found = new Set(), purchases = new Map();
    let material = 0, area = 0;
    for (const sheet of o.sheets) {
      const p = products.get(String(sheet.productId));
      assert.ok(p);
      purchases.set(String(p.id), (purchases.get(String(p.id)) || 0) + 1);
      material += sheet.price;
      area += sheet.length * sheet.width;
      assert.ok(guillotine(sheet.placements, 2), 'Layout must allow successive full guillotine cuts');
      sheet.placements.forEach((v, i) => {
        const part = parts.get(v.partId);
        assert.ok(part);
        assert.equal(found.has(v.partId), false, 'A part must occur exactly once');
        found.add(v.partId);
        assert.equal(v.width, v.rotated ? part.blankWidth : part.blankLength);
        assert.equal(v.height, v.rotated ? part.blankLength : part.blankWidth);
        assert.ok(v.x >= 0 && v.y >= 0);
        assert.ok(v.x + v.width <= sheet.length + 1e-7);
        assert.ok(v.y + v.height <= sheet.width + 1e-7);
        if (p.directional !== false) {
          const grain = ((part.angle - (v.rotated ? 90 : 0)) % 180 + 180) % 180;
          assert.equal(v.grainAxis, grain);
          if (o.mode === 'aligned') assert.equal(v.grainAxis, o.grainAxis);
        } else assert.equal(v.grainAxis, null);
        for (const other of sheet.placements.slice(0, i)) {
          assert.ok(v.x + v.width + 2 <= other.x + 1e-7 ||
            other.x + other.width + 2 <= v.x + 1e-7 ||
            v.y + v.height + 2 <= other.y + 1e-7 ||
            other.y + other.height + 2 <= v.y + 1e-7, 'One full kerf must separate blanks');
        }
      });
    }
    assert.equal(found.size, parts.size);
    let shortage = 0;
    for (const [id, count] of purchases) {
      const p = products.get(id), missing = Math.max(0, count - Math.floor(p.quantity));
      const row = o.purchases.find(v => String(v.productId) === id);
      assert.equal(row.stockAvailable, Math.floor(p.quantity));
      assert.equal(row.toOrder, missing);
      assert.equal(row.length, p.length); assert.equal(row.width, p.width);
      if (o.availability === 'in_stock') assert.equal(missing, 0, 'Stock cannot be oversold');
      else if (missing > 0) assert.equal(p.orderable, true, 'Missing units need explicit order permission');
      shortage += missing;
    }
    assert.equal(o.totalShortage, shortage);
    assert.equal(o.availability, shortage ? 'order' : 'in_stock');
    assert.equal(report.options.includes(o), shortage === 0, 'Only physical-stock options belong above order-only options');
    assert.equal(o.sheetCount, o.sheets.length);
    assert.deepEqual(new Map(o.purchases.map(p => [String(p.productId), p.quantity])), purchases);
    equalMoney(o.materialTotal, material);
    equalMoney(o.total, material + report.works.total + report.accessories.total);
    equalMoney(o.accessoriesTotal, report.accessories.total);
    equalMoney(o.materialTotal, o.purchases.reduce((sum, p) => sum + p.amount, 0));
    const finishedArea = report.parts.reduce((sum, p) => sum + p.length * p.width, 0);
    assert.ok(Math.abs(o.wasteAreaMm2 - (area - finishedArea)) < 0.001);
    assert.equal(o.searchLimited, true);
  }
  equalMoney(report.works.total, report.works.lines.reduce((sum, l) => sum + l.amount, 0));
  equalMoney(report.accessories.total, report.accessories.lines.reduce((sum, l) => sum + l.amount, 0));
}

test('UMD API and version; finished dimensions get 2 mm on every side', () => {
  assert.equal(core.VERSION, '0.2.11');
  const data = catalog([product({length: 2004, width: 604, quantity: 1})]);
  const r = core.calculate(project([{length: 2000, width: 600}]), data);
  assert.equal(r.parts[0].blankLength, 2004);
  assert.equal(r.parts[0].blankWidth, 604);
  assert.equal(r.works.perimeterM, 5.216);
  equalMoney(r.works.total, 5.216 * 1020);
  assert.deepEqual(r.works.lines.map(v => v.code), ['clean', 'chamfer_top', 'chamfer_bottom']);
  assert.ok(r.works.lines.every(v => v.quantity === 5.216));
  assert.equal(option(r).sheetCount, 1, 'No additional unapproved edge trim');
  checkLayouts(r, data);
});

test('allowance prevents a finished-size-only fit', () => {
  const r = core.calculate(project([{length: 2000, width: 600}]),
    catalog([product({length: 2003, width: 604})]));
  assert.equal(r.options.length, 0);
  assert.ok(r.unavailable.every(u => u.code === 'part_does_not_fit' && u.proven));
});

test('area alone cannot determine sheet count', () => {
  const data = catalog([product({quantity: 2})]);
  const r = core.calculate(project([{length: 2000, width: 800, quantity: 2}]), data);
  assert.ok(r.parts.reduce((n, p) => n + p.blankLength * p.blankWidth, 0) < 3000 * 1300);
  assert.equal(option(r).sheetCount, 2);
  assert.equal(new Set(r.parts.map(p => p.id)).size, 2);
  checkLayouts(r, data);
});

test('kerf boundary: exactly one 2 mm gap, without charging it twice', () => {
  const p = project([{length: 1000, width: 600, quantity: 2}]);
  const exact = catalog([product({length: 2010, width: 604, quantity: 2})]);
  const shorter = catalog([product({length: 2009, width: 604, quantity: 2})]);
  const r1 = core.calculate(p, exact), r2 = core.calculate(p, shorter);
  assert.equal(option(r1).sheetCount, 1);
  assert.equal(option(r2).sheetCount, 2);
  checkLayouts(r1, exact); checkLayouts(r2, shorter);
});

test('aligned means a common axis after assembly; free can actually save a sheet', () => {
  const p = project([{length: 2000, width: 600, x: 0, y: 0},
    {length: 1000, width: 600, x: 0, y: 600, angle: 90}]);
  const data = catalog([product({length: 2100, width: 1300, quantity: 2})]);
  const r = core.calculate(p, data);
  assert.equal(option(r, 'aligned').sheetCount, 2);
  assert.equal(option(r, 'free').sheetCount, 1);
  assert.equal(option(r, 'aligned').grainAxis, 0);
  assert.deepEqual(new Set(option(r, 'free').sheets[0].placements.map(v => v.grainAxis)), new Set([0, 90]));
  checkLayouts(r, data);
});

test('grain never adds a fixed extra sheet; auto axis 90 can be the feasible one', () => {
  const data = catalog([product({length: 2100, width: 700, quantity: 1})]);
  const r = core.calculate(project([{length: 2000, width: 600, angle: 90}]), data);
  assert.equal(option(r, 'aligned').grainAxis, 90);
  assert.equal(option(r, 'aligned').sheetCount, 1);
  assert.equal(option(r, 'free').sheetCount, 1);
  equalMoney(option(r, 'aligned').materialTotal, option(r, 'free').materialTotal);
  checkLayouts(r, data);
});

test('more sheets cannot fix an impossible common grain axis', () => {
  const p = project([{length: 2000, width: 600, x: 0, y: 0},
    {length: 1800, width: 600, x: 0, y: 600, angle: 90}]);
  const data = catalog([product({quantity: 20})]);
  const r = core.calculate(p, data);
  assert.equal(r.options.some(o => o.mode === 'aligned'), false);
  assert.equal(option(r).sheetCount, 1);
  assert.ok(r.unavailable.some(u => u.mode === 'aligned' && u.code === 'part_does_not_fit' && u.proven));
  checkLayouts(r, data);
});

test('explicitly nondirectional material has no hidden rotation restriction or arrows', () => {
  const p = project([{length: 2000, width: 600, x: 0, y: 0},
    {length: 1800, width: 600, x: 0, y: 600, angle: 90}]);
  const data = catalog([product({directional: false, quantity: 1})]);
  const r = core.calculate(p, data);
  assert.equal(option(r, 'aligned').sheetCount, 1);
  assert.equal(option(r, 'aligned').grainAxis, null);
  assert.equal(option(r).materialTotal, option(r, 'aligned').materialTotal);
  assert.ok(r.options.every(o => o.sheets.every(s => s.placements.every(p => p.grainAxis === null))));
  checkLayouts(r, data);
});

test('compatible mixed formats combine stock without cloning available quantities', () => {
  const p = project([{length: 2000, width: 800}, {length: 1000, width: 600}]);
  const data = catalog([product({id: 1, length: 2004, width: 804, quantity: 1, price: 20000}),
    product({id: 2, length: 1004, width: 604, quantity: 1, price: 8000})]);
  const r = core.calculate(p, data);
  assert.equal(option(r).sheetCount, 2);
  equalMoney(option(r).materialTotal, 28000);
  assert.deepEqual(new Set(option(r).purchases.map(v => v.productId)), new Set([1, 2]));
  checkLayouts(r, data);
});

test('purchase objective is actual cost: two cheap sheets versus one expensive sheet', () => {
  const p = project([{length: 1000, width: 600, quantity: 2}]);
  const small = product({id: 1, length: 1004, width: 604, quantity: 2, price: 4000});
  const data1 = catalog([small, product({id: 2, length: 2010, width: 604, quantity: 1, price: 9000})]);
  const data2 = catalog([small, product({id: 2, length: 2010, width: 604, quantity: 1, price: 7000})]);
  const r1 = core.calculate(p, data1), r2 = core.calculate(p, data2);
  equalMoney(option(r1).materialTotal, 8000); assert.equal(option(r1).sheetCount, 2);
  equalMoney(option(r2).materialTotal, 7000); assert.equal(option(r2).sheetCount, 1);
  checkLayouts(r1, data1); checkLayouts(r2, data2);
});

test('available whole-sheet stock is a hard limit', () => {
  const data = catalog([product({length: 1004, width: 604, quantity: 1})]);
  const r = core.calculate(project([{quantity: 2}]), data);
  assert.equal(r.options.length, 0);
  assert.ok(r.unavailable.every(u => u.code === 'insufficient_stock_area' && u.proven));
});

test('failed bounded packing is labelled as an unproved search failure', () => {
  const data = catalog([product({quantity: 1})]);
  const r = core.calculate(project([{length: 2000, width: 800, quantity: 2}]), data);
  assert.equal(r.options.length, 0);
  assert.ok(r.unavailable.every(u => u.code === 'search_limit' && !u.proven));
  assert.ok(r.unavailable.every(u => /не доказывает/.test(u.reason)));
});

test('manufacturers, decor/finish variants and ungrouped SKUs never supply each other', () => {
  for (const mismatch of [{manufacturer: 'Этерно'}, {decorKey: 'different'},
    {decorName: 'Другой цвет'}, {surface: 'gloss'}, {decorKey: ''}]) {
    const data = catalog([product({id: 1, length: 1004, width: 604, quantity: 1}),
      product(Object.assign({id: 2, length: 1004, width: 604, quantity: 1}, mismatch))]);
    const r = core.calculate(project([{quantity: 2}]), data);
    assert.equal(r.options.length, 0, JSON.stringify(mismatch));
  }
});

test('invalid cards cannot appear in purchasable results', () => {
  const bad = [{price: 0}, {price: null}, {quantity: 0}, {quantity: 0.5},
    {thickness: 10}, {width: null}, {length: 0}, {manufacturer: 'Unknown'}];
  const data = catalog(bad.map((v, i) => product(Object.assign({id: i + 1}, v))));
  const r = core.calculate(project([{}]), data);
  assert.equal(r.options.length, 0);
  assert.ok(r.warnings.length);
});

test('duplicate product IDs cannot double available stock', () => {
  const data = catalog([product({quantity: 1}), product({quantity: 1})]);
  const r = core.calculate(project([{}]), data);
  assert.equal(r.options.length, 0);
  assert.ok(r.warnings.some(w => /ID/.test(w)));
});

test('clean and rough are alternatives; mixed finishing uses each correct perimeter', () => {
  const p = project([{length: 2000, width: 600, finish: 'rough'},
    {length: 1000, width: 600, finish: 'clean'}]);
  const r = core.calculate(p, catalog([product()]));
  equalMoney(r.works.total, 5.216 * 310 + 3.216 * 1020);
  assert.equal(r.works.lines.find(l => l.code === 'rough').quantity, 5.216);
  assert.equal(r.works.lines.find(l => l.code === 'clean').quantity, 3.216);
  assert.equal(r.works.lines.find(l => l.code === 'chamfer_top').quantity, 3.216);
});

test('sink glue and cutout are separate; legacy hob groove does not add a cutout', () => {
  const p = project([{}], {operations: {sinkCutouts: 1, sinkGlue: 1, hobGrooves: 1}});
  const r = core.calculate(p, catalog([product()]));
  equalMoney(r.works.total, 3.216 * 1020 + 2900 + 4000 + 2900);
  assert.deepEqual(r.works.lines.filter(l => /hob/.test(l.code)).map(l => [l.code, l.amount]), [['hob_groove', 2900]]);
});

test('hob cutout and groove are independent services with independent quantities and rates', () => {
  const data = catalog([product()]);
  const base = core.calculate(project([{}]), data);
  const onlyCut = core.calculate(project([{}], {operations: {hobCutouts: 2}}), data);
  equalMoney(onlyCut.works.total - base.works.total, 5800);
  assert.deepEqual(onlyCut.works.lines.filter(l => /hob/.test(l.code)).map(l => [l.code, l.quantity, l.amount]),
    [['hob_cutout', 2, 5800]]);
  const both = core.calculate(project([{}], {operations: {hobCutouts: 2, hobGrooves: 1}}),
    catalog([product()], {rates: {hobCutout: 3100.25, hobGroove: 2800.50}}));
  equalMoney(both.works.total - base.works.total, 9001);
  assert.deepEqual(both.works.lines.filter(l => /hob/.test(l.code)).map(l => [l.code, l.quantity, l.amount]),
    [['hob_cutout', 2, 6200.50], ['hob_groove', 1, 2800.50]]);
  assert.deepEqual(both.parts, base.parts, 'Services do not change purchased material geometry');
  assert.deepEqual(option(both).purchases, option(base).purchases);
  for (const hobCutouts of [-1, 0.5, 1001, '', null, 'invalid']) {
    const invalid = core.calculate(project([{}], {operations: {hobCutouts}}), data);
    assert.equal(invalid.ok, false, 'Invalid cutout quantity ' + hobCutouts);
    assert.ok(invalid.errors.some(e => /Вырезы под варочную панель/.test(e)));
    assert.equal(invalid.options.length, 0);
  }
});

test('joints add a finished-joint fee, never parts or sheets', () => {
  const data = catalog([product()]), p = project([{}]);
  const base = core.calculate(p, data);
  for (const [jointType, rate] of [['euro', 2800], ['right', 1800]]) {
    const r = core.calculate(Object.assign({}, p, {jointType, jointCount: 2}), data);
    assert.deepEqual(r.parts, base.parts);
    assert.deepEqual(option(r).sheets, option(base).sheets);
    equalMoney(r.works.total - base.works.total, 2 * rate);
    equalMoney(option(r).materialTotal, option(base).materialTotal);
  }
});

test('hole bands include exact endpoints and never fill missing tariff bands', () => {
  for (const [diameter, rate] of [[3, 200], [10, 200], [12, 284], [20, 284], [25, 480], [35, 480], [60, 480]]) {
    const r = core.calculate(project([{}], {operations: {holes: [{kind: 'tap', diameter, count: 2}]}}), catalog([product()]));
    assert.equal(r.ok, true);
    equalMoney(r.works.lines.find(l => /^hole_/.test(l.code)).amount, rate * 2);
  }
  for (const diameter of [2, 10.5, 11, 20.5, 21, 24, 24.9, 61]) {
    const r = core.calculate(project([{}], {operations: {holes: [{kind: 'other', diameter, count: 1}]}}), catalog([product()]));
    assert.equal(r.ok, false, 'Unsupported diameter ' + diameter);
    assert.equal(r.options.length, 0);
    assert.ok(r.errors.some(e => /нет тарифа/.test(e)));
  }
});

test('additional services follow metres or sections exactly once', () => {
  const r = core.calculate(project([{}], {operations: {
    grooveMeters: 1.5, bevelMeters: 2, millingMeters: 0.75, waterSections: 2
  }}), catalog([product()]));
  equalMoney(r.works.total, 3.216 * 1020 + 1.5 * 380 + 2 * 612 + 0.75 * 1004 + 2 * 2240);
});

test('L/U wall dimensions remove corner overlap and generate correct joint counts', () => {
  const l = core.preset('l', {a: 3000, b: 2000, depth: 600});
  const u = core.preset('u', {a: 3000, b: 2000, c: 1800, depth: 600});
  assert.equal(l.parts[1].length, 1400);
  assert.equal(l.jointCount, 1);
  assert.equal(u.parts[2].length, 1200);
  assert.equal(u.parts[2].x, 2400);
  assert.equal(u.jointCount, 2);
  assert.equal(core.validateProject(l).ok, true);
  assert.equal(core.validateProject(u).ok, true);
  const area = u.parts.reduce((n, p) => n + p.length * p.width, 0);
  assert.equal(area, 3000 * 600 + (2000 - 600) * 600 + (1800 - 600) * 600);
});

test('different L depths change both sheet feasibility and processing perimeter', () => {
  const p = core.preset('l', {a: 2400, b: 1800, depthA: 650, depthB: 450});
  assert.deepEqual(p.parts.map(v => [v.length, v.width, v.x, v.y, v.angle]),
    [[2400, 650, 0, 0, 0], [1150, 450, 0, 650, 90]]);
  const data = catalog([
    product({id: 1, length: 2404, width: 654, quantity: 1, price: 20000, directional: false}),
    product({id: 2, length: 1154, width: 454, quantity: 1, price: 8000, directional: false})
  ]);
  const r = core.calculate(p, data);
  assert.equal(r.works.perimeterM, 9.332);
  equalMoney(r.works.total, 9.332 * 310 + 2800);
  assert.deepEqual(r.parts.map(v => [v.blankLength, v.blankWidth]), [[2404, 654], [1154, 454]]);
  assert.equal(option(r).sheetCount, 2);
  equalMoney(option(r).materialTotal, 28000);
  checkLayouts(r, data);
});

test('different U depths preserve external dimensions and avoid repeated corner areas', () => {
  const p = core.preset('u', {a: 2800, b: 2100, c: 1750, depthA: 700, depthB: 500, depthC: 650});
  assert.deepEqual(p.parts.map(v => [v.length, v.width, v.x, v.y, v.angle]),
    [[2800, 700, 0, 0, 0], [1400, 500, 0, 700, 90], [1050, 650, 2150, 700, 90]]);
  assert.equal(p.parts[1].y + p.parts[1].length, 2100, 'Left outer side stays B');
  assert.equal(p.parts[2].y + p.parts[2].length, 1750, 'Right outer side stays C');
  assert.equal(p.parts[2].x + p.parts[2].width, 2800, 'Right edge stays at A');
  assert.equal(core.validateProject(p).ok, true);
  assert.equal(p.parts.reduce((n, v) => n + v.length * v.width, 0), 2800 * 700 + 1400 * 500 + 1050 * 650);
  const data = catalog([product({length: 4000, width: 2000, quantity: 2})]);
  const r = core.calculate(p, data);
  assert.equal(r.works.perimeterM, 14.248);
  equalMoney(r.works.total, 14.248 * 310 + 2 * 2800);
  assert.ok(r.options.length);
  checkLayouts(r, data);
});

test('per-side depths keep old projects and defaults while never masking invalid inputs', () => {
  const legacy = {a: 3000, b: 2000, c: 1800, depth: 650};
  const individual = {a: 3000, b: 2000, c: 1800, depthA: 650, depthB: 650, depthC: 650};
  for (const shape of ['straight', 'l', 'u', 'island']) {
    assert.deepEqual(core.preset(shape, legacy), core.preset(shape, individual));
  }
  assert.equal(core.preset('straight').parts[0].width, 600);
  assert.equal(core.preset('island').parts[0].width, 900);
  assert.equal(core.preset('l').operations.hobCutouts, 0);
  const mixed = core.preset('u', {a: 3000, b: 2000, c: 1800, depth: 700, depthA: 650, depthC: 500});
  assert.deepEqual(mixed.parts.map(v => [v.length, v.width]), [[3000, 650], [1350, 700], [1150, 500]]);
  assert.equal(mixed.parts[2].x, 2500);
  for (const [shape, key] of [['straight', 'depthA'], ['l', 'depthA'], ['l', 'depthB'],
    ['u', 'depthA'], ['u', 'depthB'], ['u', 'depthC']]) {
    for (const value of [0, -1, '', null, undefined, 'invalid', NaN, Infinity]) {
      assert.equal(core.validateProject(core.preset(shape, Object.assign({}, legacy, {[key]: value}))).ok,
        false, shape + '.' + key + '=' + value);
    }
  }
});

test('preset depths cannot cross arms, close the U opening, or exceed the external side', () => {
  const tooWide = core.validateProject(core.preset('l', {a: 700, b: 1800, depthA: 400, depthB: 701}));
  assert.equal(tooWide.ok, false);
  assert.ok(tooWide.errors.some(e => /глубина B.*стороны A/.test(e)));
  assert.equal(core.validateProject(core.preset('l', {a: 700, b: 1800, depthA: 400, depthB: 700})).ok, true);
  for (const a of [1099, 1100]) {
    const closed = core.validateProject(core.preset('u', {a, b: 1800, c: 1700, depthA: 600, depthB: 500, depthC: 600}));
    assert.equal(closed.ok, false);
    assert.ok(closed.errors.some(e => /суммы глубин B и C/.test(e)));
  }
  assert.equal(core.validateProject(core.preset('u', {a: 1101, b: 1800, c: 1700, depthA: 600, depthB: 500, depthC: 600})).ok, true);
  assert.equal(core.validateProject(core.preset('l', {a: 2400, b: 650, depthA: 650, depthB: 400})).ok, false);
  assert.equal(core.validateProject(core.preset('u', {a: 2400, b: 1800, c: 649, depthA: 650, depthB: 400, depthC: 500})).ok, false);
});

test('overlapping assembled details and more than 20 expanded parts are rejected', () => {
  assert.equal(core.validateProject(project([{quantity: 20}, {}])).ok, false);
  assert.equal(core.validateProject(project([{quantity: 21}])).ok, false);
  assert.equal(core.validateProject(project([{x: 0}, {x: 100}])).ok, false);
  assert.equal(core.validateProject(project([{length: NaN}])).ok, false);
  assert.equal(core.validateProject(project([{width: -1}])).ok, false);
  assert.equal(core.validateProject(null).ok, false);
});

test('free is seeded by aligned even with a small search budget; inputs stay untouched', () => {
  const p = project([{length: 1300, width: 700}, {length: 700, width: 600, angle: 90},
    {length: 800, width: 500}, {length: 450, width: 800, angle: 90}]);
  const data = catalog([product({id: 1, length: 2000, width: 1300, quantity: 2, price: 16000}),
    product({id: 2, length: 3000, width: 1300, quantity: 2, price: 24000})]);
  const before = JSON.stringify({p, data});
  const limits = {beamWidth: 4, searchNodes: 200, partChoices: 1};
  const r = core.calculate(p, data, limits), again = core.calculate(p, data, limits);
  assert.ok(option(r, 'free').materialTotal <= option(r, 'aligned').materialTotal);
  assert.deepEqual(r, again, 'A bounded search must still be deterministic');
  assert.equal(JSON.stringify({p, data}), before);
  checkLayouts(r, data);
});

test('currency values sum in kopecks and options sort by complete price', () => {
  const data = catalog([product({id: 1, decorKey: 'first', price: 10000.11}),
    product({id: 2, decorKey: 'second', price: 9999.99}),
    product({id: 3, decorKey: 'third', price: 10000.01})]);
  const r = core.calculate(project([{}]), data);
  assert.equal(r.options[0].decorKey, 'second');
  r.options.forEach(o => equalMoney(o.total, o.materialTotal + r.works.total + r.accessories.total));
  assert.ok(r.options.every((o, i) => !i || o.total >= r.options[i - 1].total));
  checkLayouts(r, data);
});

test('20-part cap remains usable and every output is physically valid', () => {
  const p = project([{length: 350, width: 250, quantity: 20}]);
  const data = catalog([product({length: 2000, width: 1300, quantity: 2})]);
  const r = core.calculate(p, data);
  assert.equal(r.parts.length, 20);
  assert.ok(r.options.length);
  checkLayouts(r, data);
});

test('representative full catalog: 200 cards / 80 compatible decor groups', t => {
  const products = [];
  for (let i = 0; i < 80; i++) {
    const common = {manufacturer: i % 2 ? 'Этерно' : 'Arcobaleno',
      decorKey: 'benchmark-' + i, decorName: 'Тестовый декор ' + i};
    products.push(product(Object.assign({}, common, {id: i * 3 + 1, length: 3050, width: 1300,
      quantity: 2, price: 30000 + i * 10})));
    products.push(product(Object.assign({}, common, {id: i * 3 + 2, length: 3050, width: 650,
      quantity: 2, price: 17000 + i * 5})));
    if (i < 40) products.push(product(Object.assign({}, common, {id: i * 3 + 3,
      length: 4200, width: 1300, quantity: 1, price: 38000 + i * 10})));
  }
  assert.equal(products.length, 200);
  const data = catalog(products);
  const p = core.preset('u', {a: 2800, b: 1800, c: 1600, depth: 600});
  const start = performance.now(), r = core.calculate(p, data), elapsed = performance.now() - start;
  assert.ok(r.options.length > 160, 'Distinct purchase vectors must not collapse to one option per decor/mode');
  assert.equal(new Set(r.options.map(o => o.groupKey)).size, 80);
  assert.equal(new Set(r.options.map(o => o.id)).size, r.options.length);
  checkLayouts(r, data);
  for (const aligned of r.options.filter(o => o.mode === 'aligned')) {
    const free = r.options.find(o => o.mode === 'free' && o.decorKey === aligned.decorKey);
    assert.ok(free.materialTotal <= aligned.materialTotal);
  }
  t.diagnostic('200 cards, 80 groups, 3 details, both grain modes: ' + elapsed.toFixed(1) + ' ms');
  assert.ok(elapsed < 2500, 'Typical full-catalog recalculation should not take multiple seconds');
});


test('new projects default to four rough sides and explicit edges override the legacy perimeter finish', () => {
  const p = core.preset('straight', {a: 2000, depthA: 600});
  const data = catalog([product({length: 3050, width: 650, quantity: 1})]);
  const r = core.calculate(p, data);
  assert.deepEqual(r.parts[0].edges, {top: 'rough', right: 'rough', bottom: 'rough', left: 'rough'});
  assert.equal(r.works.cleanMeters, 0); assert.equal(r.works.roughMeters, 5.216);
  equalMoney(r.works.total, 1616.96);
  assert.deepEqual(r.works.lines.map(v => v.code), ['rough']);
  const legacy = core.calculate(project([{length: 2000, width: 600, finish: 'clean'}]), data);
  equalMoney(legacy.works.total, 5320.32);
  const explicit = core.calculate(project([{length: 2000, width: 600, finish: 'clean',
    edges: {top: 'clean', right: 'rough', bottom: 'rough', left: 'rough'}}]), data);
  equalMoney(explicit.works.total, 3039.80);
  assert.equal(explicit.works.cleanMeters, 2.004); assert.equal(explicit.works.roughMeters, 3.212);
  assert.deepEqual(explicit.works.lines.map(v => [v.code, v.quantity, v.amount]), [
    ['rough', 3.212, 995.72], ['clean', 2.004, 1042.08],
    ['chamfer_top', 2.004, 501], ['chamfer_bottom', 2.004, 501]
  ]);
  checkLayouts(explicit, data);
});

test('all 16 edge selections charge each actual blank side exactly once and only clean sides receive two chamfers', () => {
  const sides = ['top', 'right', 'bottom', 'left'];
  for (let mask = 0; mask < 16; mask++) {
    const edges = Object.fromEntries(sides.map((side, i) => [side, mask & (1 << i) ? 'clean' : 'rough']));
    const p = project([{length: 2000, width: 600, angle: 90, quantity: 2, edges}]);
    const data = catalog([product({length: 3050, width: 1320, quantity: 2})]);
    const before = JSON.stringify({p, data});
    const r = core.calculate(p, data);
    // Hand-derived blank lengths: two long edges of 2.004m and two ends of
    // 0.604m on each of the two copies. Assembly rotation changes no billing.
    const clean = 2 * ((mask & 1 ? 2.004 : 0) + (mask & 2 ? 0.604 : 0) +
      (mask & 4 ? 2.004 : 0) + (mask & 8 ? 0.604 : 0));
    const rough = 10.432 - clean;
    assert.ok(Math.abs(r.works.cleanMeters - clean) < 1e-8);
    assert.ok(Math.abs(r.works.roughMeters - rough) < 1e-8);
    assert.equal(r.works.edgeRows.length, 8);
    for (const part of r.parts) {
      const rows = r.works.edgeRows.filter(row => row.partId === part.id);
      assert.deepEqual(rows.map(row => row.side), sides);
      assert.ok(rows.every(row => row.sourceId === 'T1' && row.finish === edges[row.side]));
      assert.deepEqual(rows.map(row => row.lengthMm), [2004, 604, 2004, 604]);
    }
    equalMoney(r.works.total, clean * 1020 + rough * 310);
    for (const code of ['clean', 'chamfer_top', 'chamfer_bottom']) {
      const row = r.works.lines.find(row => row.code === code);
      if (clean === 0) assert.equal(row, undefined);
      else assert.ok(Math.abs(row.quantity - clean) < 1e-8);
    }
    assert.equal(JSON.stringify({p, data}), before, 'Per-edge calculation must not modify input state');
    checkLayouts(r, data);
  }
});

test('incomplete or invalid edge selections cannot silently create an estimate', () => {
  const valid = {top: 'clean', right: 'rough', bottom: 'rough', left: 'rough'};
  for (const edges of [null, [], {}, {...valid, top: 'none'}, {...valid, right: undefined}, {...valid, left: true}]) {
    const r = core.calculate(project([{edges}]), catalog([product()]));
    assert.equal(r.ok, false, JSON.stringify(edges));
    assert.equal(r.options.length, 0); assert.equal(r.orderOptions.length, 0);
    assert.ok(r.errors.some(e => /сторон/.test(e)));
  }
});

test('one or two euro/right joints automatically add exactly two or three 660-ruble tie packs separately from processing', () => {
  const data = catalog([product({price: 10000.11})]);
  const p = project([{}]), base = core.calculate(p, data);
  assert.deepEqual(base.accessories, {lines: [], total: 0, packCount: 0});
  for (const [jointType, serviceRate] of [['euro', 2800], ['right', 1800]]) {
    for (const [jointCount, packs, amount] of [[1, 2, 1320], [2, 3, 1980]]) {
      const r = core.calculate({...p, jointType, jointCount}, data);
      assert.equal(r.accessories.packCount, packs);
      assert.deepEqual(r.accessories.lines, [{code: 'joint_ties', label: 'Стяжки для соединений', quantity: packs, unit: 'уп.', rate: 660, amount}]);
      equalMoney(r.accessories.total, amount);
      equalMoney(r.works.total - base.works.total, jointCount * serviceRate);
      assert.equal(r.works.lines.some(row => /tie|стяж/i.test(row.code + row.label)), false);
      equalMoney(option(r).total - option(base).total, jointCount * serviceRate + amount);
      assert.deepEqual(option(r).sheets, option(base).sheets);
      checkLayouts(r, data);
    }
  }
  const custom = core.calculate({...p, jointCount: 2}, {...data, rates: {tiePack: 675.25}});
  equalMoney(custom.accessories.total, 2025.75);
  checkLayouts(custom, data);
});

test('three or more joints are explicitly unsupported instead of receiving an invented tie-pack rule', () => {
  for (const jointCount of [3, 4, 20, 1000]) {
    const r = core.calculate(project([{}], {jointCount}), catalog([product()]));
    assert.equal(r.ok, false);
    assert.equal(r.options.length, 0); assert.equal(r.orderOptions.length, 0);
    assert.ok(r.errors.some(e => /одного или двух соединений/.test(e)));
  }
  for (const tiePack of [null, NaN, Infinity, -1, 'not a price']) {
    assert.equal(core.calculate(project([{}], {jointCount: 1}), catalog([product()], {rates: {tiePack}})).ok, false);
  }
});

function formatStock(shortQuantity = 2, shortOrderable = false) {
  return catalog([
    product({id: 101, name: '3050 × 650', length: 3050, width: 650, quantity: shortQuantity, price: 10200, orderable: shortOrderable}),
    product({id: 102, name: '4200 × 650', length: 4200, width: 650, quantity: 1, price: 13500}),
    product({id: 103, name: '4200 × 1320', length: 4200, width: 1320, quantity: 1, price: 28000}),
    product({id: 104, name: '3050 × 1320', length: 3050, width: 1320, quantity: 1, price: 24500})
  ]);
}
function purchaseVectors(options, mode = 'aligned') {
  return options.filter(o => o.mode === mode).map(o => o.purchaseKey).sort();
}
function vector(rows) { return JSON.stringify(rows); }

test('the same decor offers two narrow sheets, a mixed-length purchase, and both suitable wide formats even when prices differ', () => {
  const p = project([{length: 2500, width: 600, quantity: 2}]);
  const data = formatStock();
  const r = core.calculate(p, data);
  const expected = [vector([['101', 2]]), vector([['101', 1], ['102', 1]]), vector([['103', 1]]), vector([['104', 1]])].sort();
  assert.deepEqual(purchaseVectors(r.options), expected);
  assert.deepEqual(purchaseVectors(r.options, 'free'), expected);
  assert.equal(r.orderOptions.length, 0);
  assert.equal(new Set(r.options.map(o => o.id)).size, r.options.length);
  assert.deepEqual(r.options.filter(o => o.mode === 'aligned').map(o => o.materialTotal), [20400, 23700, 24500, 28000]);
  checkLayouts(r, data);
});

test('the required count, not the existence of a product card, decides stock availability', () => {
  const p = project([{length: 2500, width: 600, quantity: 2}]);
  for (const quantity of [1, 0]) {
    const data = formatStock(quantity, false), r = core.calculate(p, data);
    assert.equal(r.options.some(o => o.purchaseKey === vector([['101', 2]])), false);
    assert.equal(r.orderOptions.length, 0, 'Unknown ordering availability cannot be invented');
    assert.equal(r.options.some(o => o.purchaseKey === vector([['101', 1], ['102', 1]])), quantity === 1);
    assert.ok(r.options.some(o => o.purchaseKey === vector([['103', 1]])));
    checkLayouts(r, data);
  }
  const needed = catalog([product({id: 101, length: 3050, width: 650, quantity: 1})]);
  const none = core.calculate(p, needed);
  assert.equal(none.options.length, 0); assert.equal(none.orderOptions.length, 0);
  checkLayouts(none, needed);
});

test('an explicitly orderable shortage appears only below available options and exposes the exact missing quantity', () => {
  const p = project([{length: 2500, width: 600, quantity: 2}]);
  const data = formatStock(1, true), r = core.calculate(p, data);
  assert.equal(r.options.some(o => o.purchaseKey === vector([['101', 2]])), false);
  const order = r.orderOptions.find(o => o.mode === 'aligned' && o.purchaseKey === vector([['101', 2]]));
  assert.ok(order);
  assert.equal(order.availability, 'order'); assert.equal(order.totalShortage, 1);
  assert.deepEqual(order.purchases.map(row => [row.quantity, row.stockAvailable, row.toOrder]), [[2, 1, 1]]);
  assert.ok(r.options.every(o => o.availability === 'in_stock' && o.totalShortage === 0));
  assert.equal(r.options.filter(o => o.mode === 'aligned').length, 3);
  checkLayouts(r, data);
  const zero = formatStock(0, true), allOrder = core.calculate(p, zero);
  assert.equal(allOrder.options.some(o => o.purchases.some(row => row.productId === 101)), false);
  const mixed = allOrder.orderOptions.find(o => o.mode === 'aligned' && o.purchaseKey === vector([['101', 1], ['102', 1]]));
  assert.ok(mixed); assert.equal(mixed.totalShortage, 1);
  const two = allOrder.orderOptions.find(o => o.mode === 'aligned' && o.purchaseKey === vector([['101', 2]]));
  assert.ok(two); assert.equal(two.totalShortage, 2);
  checkLayouts(allOrder, zero);
});

test('mixed order/stock layouts cannot borrow missing units from a non-orderable SKU or mix manufacturers', () => {
  const p = project([{length: 3500, width: 600}, {length: 2500, width: 600}]);
  const long = product({id: 11, length: 4200, width: 650, quantity: 0, orderable: true});
  const short = product({id: 12, length: 3050, width: 650, quantity: 1, orderable: false});
  const data = catalog([long, short]), r = core.calculate(p, data);
  assert.equal(r.options.length, 0);
  assert.ok(r.orderOptions.some(o => o.purchases.length === 2));
  for (const choice of r.orderOptions) {
    const row = choice.purchases.find(row => row.productId === 12);
    if (row) assert.ok(row.quantity <= 1 && row.toOrder === 0);
  }
  checkLayouts(r, data);
  const impossible = core.calculate(p, catalog([{...long, orderable: false}, {...short, orderable: true}]));
  assert.equal(impossible.options.length, 0); assert.equal(impossible.orderOptions.length, 0);
  // An orderable half from another manufacturer cannot complete the selected
  // decor; each output still uses exactly one brand/decor compatibility group.
  const other = core.calculate(p, catalog([long, {...short, manufacturer: 'Этерно', orderable: true}]));
  assert.ok(other.orderOptions.every(o => o.purchases.every(row => row.productId === 11)));
});

test('explicit order availability never hides invalid stock, unsupported materials or a missing price', () => {
  const p = project([{length: 1000, width: 600}]);
  for (const bad of [
    {quantity: -1}, {quantity: -0.5}, {quantity: null}, {quantity: undefined}, {quantity: NaN}, {quantity: Infinity},
    {quantity: 0, orderable: 'true'}, {quantity: 0, price: 0}, {quantity: 0, price: null},
    {quantity: 0, thickness: 4}, {quantity: 0, manufacturer: 'Unknown'}
  ]) {
    const r = core.calculate(p, catalog([product({quantity: 0, orderable: true, ...bad})]));
    assert.equal(r.options.length, 0, JSON.stringify(bad));
    assert.equal(r.orderOptions.length, 0, JSON.stringify(bad));
  }
  const zero = core.calculate(p, catalog([product({quantity: 0, orderable: true})]));
  assert.equal(zero.options.length, 0); assert.ok(zero.orderOptions.length > 0);
  const plentyData = catalog([product({quantity: 137, orderable: true})]);
  const plenty = core.calculate(p, plentyData);
  assert.ok(plenty.options.every(o => o.purchases[0].stockAvailable === 137), 'Internal solver cap must not reduce the displayed stock');
  assert.equal(plenty.orderOptions.length, 0);
  checkLayouts(plenty, plentyData);
});

test('purchase IDs survive price and sufficient-stock refresh but change when a selected purchase becomes order-only', () => {
  const p = project([{length: 2500, width: 600, quantity: 2}]);
  const initial = formatStock(3, true), before = core.calculate(p, initial);
  const refreshed = formatStock(2, true);
  refreshed.products.forEach((product, index) => { product.price += 123.45 + index; });
  const after = core.calculate(p, refreshed);
  for (const previous of before.options) {
    const same = after.options.find(o => o.mode === previous.mode && o.purchaseKey === previous.purchaseKey);
    assert.ok(same); assert.equal(same.id, previous.id);
  }
  const nowOrder = core.calculate(p, formatStock(1, true));
  const previous = before.options.find(o => o.mode === 'aligned' && o.purchaseKey === vector([['101', 2]]));
  const missing = nowOrder.orderOptions.find(o => o.mode === 'aligned' && o.purchaseKey === previous.purchaseKey);
  assert.ok(missing); assert.notEqual(missing.id, previous.id);
  assert.equal(nowOrder.options.some(o => o.id === previous.id), false);
  assert.deepEqual(core.calculate(p, {...initial, products: initial.products.slice().reverse()}), before,
    'Reordering native catalog rows must not change the options or identifiers');
});

test('every alternative, including order-only ones, retains allowances, kerf and grain constraints', () => {
  const p = project([{length: 2500, width: 600}, {length: 2500, width: 600, angle: 90}]);
  const data = formatStock(1, true), r = core.calculate(p, data);
  assert.equal(r.options.some(o => o.mode === 'aligned'), false);
  assert.equal(r.orderOptions.some(o => o.mode === 'aligned'), false);
  assert.ok(r.options.some(o => o.mode === 'free'));
  assert.ok(r.orderOptions.some(o => o.mode === 'free'));
  checkLayouts(r, data);
  const boundary = project([{length: 1000, width: 600, quantity: 2}]);
  const exact = catalog([product({length: 2010, width: 604, quantity: 0, orderable: true})]);
  const short = catalog([product({length: 2009, width: 604, quantity: 0, orderable: true})]);
  const a = core.calculate(boundary, exact), b = core.calculate(boundary, short);
  assert.equal(a.options.length, 0); assert.equal(b.options.length, 0);
  assert.equal(a.orderOptions.find(o => o.mode === 'free').sheetCount, 1);
  assert.equal(b.orderOptions.find(o => o.mode === 'free').sheetCount, 2);
  checkLayouts(a, exact); checkLayouts(b, short);
});
