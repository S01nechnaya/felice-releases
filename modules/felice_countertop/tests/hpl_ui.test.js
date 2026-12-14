'use strict';
// Isolated browser smoke test. All products/prices below are explicitly test fixtures.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const cp = require('node:child_process');
let chromium;
try { chromium = require('playwright-core').chromium; }
catch (_) { chromium = require('playwright').chromium; }
const root = path.resolve(__dirname, '..');
const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, 'frontend_fixture.json'), 'utf8'));
const emptyFixture = {...fixture, products: [], warnings: ['Тестовый каталог: подходящих материалов в наличии нет.']};
const assetPaths = {
  '/assets/core.js': ['upload/catalog/view/javascript/felice_countertop/core.js', 'application/javascript'],
  '/assets/editor.js': ['upload/catalog/view/javascript/felice_countertop/editor.js', 'application/javascript'],
  '/assets/editor.css': ['upload/catalog/view/stylesheet/felice_countertop/editor.css', 'text/css']
};
function html(catalog, catalogUrl = '/hpl-test-catalog') {
  let twig = fs.readFileSync(path.join(root, 'upload/catalog/view/theme/default/template/extension/module/felice_countertop.twig'), 'utf8');
  twig = twig.replace(/{% if column_left and column_right %}[\s\S]*?{% endif %}/g, '');
  const header = '<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HPL isolated UI test</title><link rel="stylesheet" href="/assets/editor.css"><style>body{margin:0;background:#f7f7f5;font-family:Arial,sans-serif}.container{max-width:1180px;margin:auto;padding:20px}.test-header{padding:18px 30px;background:#fff;border-bottom:1px solid #ddd;color:#ad242b;font-size:21px;font-weight:bold}.test-header small{font-size:11px;color:#777;margin-left:20px}</style><script defer src="/assets/core.js"></script><script defer src="/assets/editor.js"></script></head><body><header class="test-header">FELICE <small>ИЗОЛИРОВАННЫЙ ТЕСТ · ВЫМЫШЛЕННЫЕ ТОВАРЫ И ЦЕНЫ</small></header>';
  const values = {header, footer: '</body></html>', column_left: '', column_right: '', content_top: '', content_bottom: '', class: 'col-sm-12', catalog_url: catalogUrl, heading_title: 'Калькулятор столешницы HPL', version: '0.2.0', 'bootstrap_json|raw': JSON.stringify({catalog, catalog_url: catalogUrl}).replace(/</g, '\\u003c').replace(/>/g, '\\u003e').replace(/&/g, '\\u0026')};
  twig = twig.replace(/{{\s*([^}]+?)\s*}}/g, (_, key) => values[key.trim()] === undefined ? '' : values[key.trim()]);
  assert(!twig.includes('{%'), 'test renderer must cover every Twig condition');
  return twig;
}
const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (assetPaths[url.pathname]) {
    const [file, type] = assetPaths[url.pathname]; res.writeHead(200, {'Content-Type': type}); res.end(fs.readFileSync(path.join(root, file))); return;
  }
  if (url.pathname === '/hpl-test-catalog') { res.writeHead(200, {'Content-Type': 'application/json'}); res.end(JSON.stringify(fixture)); return; }
  if (url.pathname === '/hpl-test-catalog-empty') { res.writeHead(200, {'Content-Type': 'application/json'}); res.end(JSON.stringify(emptyFixture)); return; }
  if (url.pathname === '/favicon.ico') { res.writeHead(204); res.end(); return; }
  res.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'});
  res.end(url.pathname === '/empty' ? html(emptyFixture, '/hpl-test-catalog-empty') : html(fixture));
});

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const address = 'http://127.0.0.1:' + server.address().port;
  let executablePath = process.env.CHROME_BIN;
  if (!executablePath) {
    for (const command of ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser']) {
      try { executablePath = cp.execFileSync('which', [command], {encoding:'utf8'}).trim(); if (executablePath) break; } catch (_) {}
    }
  }
  const browser = await chromium.launch({headless:true, ...(executablePath ? {executablePath} : {}), args:['--no-sandbox']});
  const context = await browser.newContext({viewport:{width:1360,height:1000}, reducedMotion:'reduce'});
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  try {
    await page.goto(address, {waitUntil:'networkidle'});
    await page.locator('#hpl-next').waitFor({state:'visible'});
    await page.locator('#hpl-next').click();
    await page.locator('#hpl-dim-a').fill('2000');
    await page.locator('#hpl-dim-depth').fill('600');
    await page.locator('#hpl-dim-depth').blur();
    await page.locator('#hpl-next').click();
    await page.locator('[data-step-panel="3"] [data-grain="free"]').click();
    await page.locator('#hpl-next').click();
    await page.locator('[data-step-panel="4"] [data-finish="clean"]').click();
    await page.locator('#hpl-next').click();
    await page.locator('[data-step-panel="5"]').waitFor({state:'visible'});
    await page.locator('#hpl-result .hpl-result-totals').waitFor({state:'visible', timeout:20000});
    const resultText = (await page.locator('[data-step-panel="5"]').innerText()).replace(/\s/g, '');
    assert(resultText.includes('5320,32') || resultText.includes('5320.32'), 'finished 2000×600 clean work must cost 5320.32 based on blank perimeter');
    assert(await page.locator('[data-step-panel="5"] svg').count() > 0, 'no rendered layout');
    assert.equal(await page.locator('[data-step-panel="5"] input[type="tel"]').count(), 0, 'unexpected contact gate');
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    for (const id of ['sinkCutouts', 'sinkGlue', 'hobGrooves']) await page.locator('#hpl-op-' + id).fill('1');
    await page.locator('[data-add-hole="tap"]').click();
    await page.locator('[data-add-hole="dispenser"]').click();
    await page.locator('#hpl-hole-H1-diameter').fill('11');
    await page.locator('#hpl-next').click();
    assert(await page.locator('[data-step-panel="4"]').isVisible(), 'unsupported hole tariff must stop full quote');
    assert((await page.locator('#hpl-work-errors').innerText()).includes('нет тарифа'));
    await page.locator('#hpl-hole-H1-diameter').fill('35');
    await page.locator('#hpl-next').click();
    const serviceText = (await page.locator('#hpl-result').innerText()).replace(/\s/g, '');
    assert(serviceText.includes('16080,32') || serviceText.includes('16080.32'), 'sink + glue + hob groove + two holes must be billed separately once');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2), false, 'desktop horizontal overflow');
    const dir = path.join(root, 'tmp', 'ui'); fs.mkdirSync(dir, {recursive:true});
    await page.locator('[data-step-panel="5"]').scrollIntoViewIfNeeded();
    const desktop = await page.screenshot({path:path.join(dir,'desktop.jpg'), type:'jpeg', quality:55});
    await page.setViewportSize({width:390,height:844});
    await page.reload({waitUntil:'networkidle'});
    await page.locator('#hpl-step-list [data-goto="5"]').click();
    await page.locator('#hpl-result .hpl-result-totals').waitFor({state:'visible', timeout:20000});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2), false, 'mobile horizontal overflow');
    const mobile = await page.screenshot({path:path.join(dir,'mobile.jpg'), type:'jpeg', quality:55});
    await page.goto(address + '/empty', {waitUntil:'networkidle'});
    await page.locator('#hpl-catalog-availability').waitFor({state:'visible'});
    const emptyText = await page.locator('#felice-hpl').innerText();
    assert(emptyText.includes('Нет доступных материалов для расчёта'), 'empty catalog explanation must be visible from the first step');
    assert(!/Итого\s*0[,.]00/.test(emptyText), 'empty catalog must not quote free countertop');
    assert.equal((await page.locator('#hpl-summary .hpl-summary-total strong').innerText()).trim(), '—', 'empty catalogue total must be unavailable');
    await page.locator('#hpl-step-list [data-goto="3"]').click();
    assert.equal(await page.locator('#hpl-material-list [data-option-id]').count(), 0, 'empty catalogue must not show purchasable fixtures');
    assert((await page.locator('#hpl-material-list').innerText()).includes('Нет доступных материалов'));
    await Promise.all([
      page.waitForResponse(response => response.url().endsWith('/hpl-test-catalog-empty') && response.status() === 200),
      page.locator('[data-action="refresh"]').click()
    ]);
    await page.locator('#hpl-catalog-notice').filter({hasText:'Цены и наличие обновлены'}).waitFor({state:'visible'});
    assert(await page.locator('#hpl-catalog-availability').isVisible(), 'empty reason must remain visible after a successful empty refresh');
    assert.equal(await page.locator('#hpl-material-list [data-option-id]').count(), 0, 'empty refresh must not inject full-catalog products');
    assert.equal((await page.locator('#hpl-summary .hpl-summary-total strong').innerText()).trim(), '—');
    assert.deepEqual(errors, [], 'browser JavaScript errors');
    console.log('PASS desktop/mobile quiz, blank perimeter price, sink/hob/tap/dispenser wiring, unsupported hole tariff, SVG, persistence, no contact gate, visible empty-catalog reason, empty catalogue refresh, no overflow, no JS errors');
    if (process.env.HPL_PRINT_SCREENSHOTS === '1') {
      console.log('HPL_SCREENSHOT_DESKTOP_BASE64=' + desktop.toString('base64'));
      console.log('HPL_SCREENSHOT_MOBILE_BASE64=' + mobile.toString('base64'));
    }
  } finally { await browser.close(); await new Promise(resolve => server.close(resolve)); }
}
main().catch(e => { console.error(e); server.close(); process.exitCode = 1; });
