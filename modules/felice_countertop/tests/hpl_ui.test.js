'use strict';
// Isolated browser regression. It renders the real module Twig branches and
// serves the real shipped JavaScript/CSS; only the shop shell/catalog are fixtures.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const cp = require('node:child_process');
let chromium;
const root = path.resolve(__dirname, '..');
const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, 'frontend_fixture.json'), 'utf8'));
const emptyFixture = {...fixture, products: [], warnings: ['Тестовый каталог: подходящих материалов в наличии нет.']};
const jsBase = '/catalog/view/javascript/felice_countertop/';
const versionMatch = /const VERSION = '([0-9.]+)'/.exec(fs.readFileSync(path.join(root, 'upload/system/library/felice_countertop/config.php'), 'utf8'));
assert(versionMatch, 'cannot read the packaged module version');
const releaseVersion = versionMatch[1];
const stylePath = jsBase + 'style.css';
const styleUrl = stylePath + '?v=' + releaseVersion;
const assetPaths = {};
for (const name of ['core.js', 'editor.js', 'category.js']) assetPaths[jsBase + name] = ['upload' + jsBase + name, 'application/javascript'];
assetPaths[stylePath] = ['upload' + stylePath, 'text/css'];
const fragmentUrl = '/index.php?route=extension/module/felice_countertop/fragment&category_id=87';
const catalogUrl = '/hpl-test-catalog';
const pageErrors = [];

// Deliberately small Twig interpreter: unsupported syntax fails the test instead
// of silently dropping a production branch. No second calculator markup exists.
function renderModuleTwig(values) {
  const twig = fs.readFileSync(path.join(root, 'upload/catalog/view/theme/default/template/extension/module/felice_countertop.twig'), 'utf8');
  const data = {...values};
  const frames = [];
  let active = true;
  const truth = expression => {
    expression = expression.trim();
    if (expression.includes(' or ')) return expression.split(' or ').some(truth);
    if (expression.includes(' and ')) return expression.split(' and ').every(truth);
    if (expression.startsWith('not ')) return !truth(expression.slice(4));
    if (expression === 'true') return true;
    if (expression === 'false') return false;
    assert(/^[a-zA-Z_]\w*$/.test(expression), 'unsupported Twig condition: ' + expression);
    return Boolean(data[expression]);
  };
  const escape = value => String(value).replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[char]));
  let result = '', offset = 0;
  const tokens = /{{[\s\S]*?}}|{%[\s\S]*?%}|{#[\s\S]*?#}/g;
  for (const match of twig.matchAll(tokens)) {
    if (active) result += twig.slice(offset, match.index);
    const token = match[0]; offset = match.index + token.length;
    if (token.startsWith('{#')) continue;
    const expression = token.slice(2, -2).trim();
    if (token.startsWith('{{')) {
      if (!active) continue;
      const [name, ...filters] = expression.split('|').map(value => value.trim());
      assert(Object.prototype.hasOwnProperty.call(data, name), 'missing real Twig variable in fixture: ' + name);
      let value = data[name] == null ? '' : String(data[name]);
      for (const filter of filters) {
        if (filter === 'raw') continue;
        assert(/^(?:e|escape)(?:\(['"](?:html|html_attr)['"]\))?$/.test(filter), 'unsupported Twig filter: ' + filter);
        value = escape(value);
      }
      result += value; continue;
    }
    if (expression.startsWith('if ')) {
      const condition = truth(expression.slice(3));
      frames.push({parent:active, matched:condition}); active = active && condition;
    } else if (expression.startsWith('elseif ')) {
      assert(frames.length, 'Twig elseif without if');
      const frame = frames[frames.length-1], condition = truth(expression.slice(7));
      active = frame.parent && !frame.matched && condition; frame.matched = frame.matched || condition;
    } else if (expression === 'else') {
      assert(frames.length, 'Twig else without if');
      const frame = frames[frames.length-1]; active = frame.parent && !frame.matched; frame.matched = true;
    } else if (expression === 'endif') {
      assert(frames.length, 'Twig endif without if'); active = frames.pop().parent;
    } else if (expression.startsWith('set ')) {
      const setting = /^set\s+(\w+)\s*=\s*(['"])(.*?)\2$/.exec(expression);
      assert(setting, 'unsupported Twig set: ' + expression);
      if (active) data[setting[1]] = setting[3];
    } else assert.fail('unsupported production Twig syntax: ' + expression);
  }
  assert.equal(frames.length, 0, 'unclosed production Twig condition');
  if (active) result += twig.slice(offset);
  return result;
}
function pageHeader(category = false) {
  const scripts = category ? ['category.js'] : ['core.js', 'editor.js'];
  return '<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HPL isolated UI test</title>' +
    '<link rel="stylesheet" media="all" href="' + styleUrl + '">' +
    '<style>*,*::before,*::after{box-sizing:border-box}body{margin:0;background:#f7f8fa;font-family:Arial,sans-serif}.container,.container-fluid{max-width:1180px;margin:auto;padding:20px}.test-header{padding:18px 30px;background:#fff;border-bottom:1px solid #ddd;color:#16324f;font-size:21px;font-weight:bold}.test-header small{display:inline-block;font-size:11px;color:#777;margin-left:20px}.breadcrumbs__title{margin:0 0 8px;color:#16324f}.breadcrumbs__menu{display:flex;gap:18px;list-style:none;padding:0;color:#66717f;font-size:13px}.test-category-grid{display:grid;grid-template-columns:220px minmax(0,1fr);gap:24px}.test-filter,.test-products article{background:#fff;border:1px solid #dfe4ea;border-radius:6px;padding:18px}.test-filter label{display:block;margin:10px 0}.test-filter input,.test-filter select{width:100%;max-width:100%}.test-products{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin:20px 0}.test-products article{min-height:180px}.test-category-footer{margin:24px 0;padding:16px;background:#fff}@media(max-width:700px){.test-category-grid{grid-template-columns:minmax(0,1fr)}.test-products{grid-template-columns:minmax(0,1fr)}.test-header{padding:14px 20px}.test-header small{display:block;margin:5px 0 0}.container,.container-fluid{padding:16px}}</style>' +
    scripts.map(name => '<script defer src="' + jsBase + name + '?v=' + releaseVersion + '"></script>').join('') +
    '</head><body><header class="test-header">FELICE <small>ИЗОЛИРОВАННЫЙ ТЕСТ · ВЫМЫШЛЕННЫЕ ТОВАРЫ И ЦЕНЫ</small></header>';
}
function twigValues(catalog, url = catalogUrl) {
  return {
    header:pageHeader(), footer:'</body></html>', category_entry:false, embedded:false,
    column_left:'', column_right:'', content_top:'', content_bottom:'', class:'col-sm-12',
    catalog_url:url, fragment_url:fragmentUrl, editor_url:'/index.php?route=extension/module/felice_countertop', category_title:'Компакт плита HPL',
    heading_title:'Калькулятор столешницы HPL', version:releaseVersion,
    bootstrap_json:JSON.stringify({catalog, catalog_url:url}).replace(/</g,'\\u003c').replace(/>/g,'\\u003e').replace(/&/g,'\\u0026')
  };
}
function html(catalog, url = catalogUrl) { return renderModuleTwig(twigValues(catalog, url)); }
function categoryHtml() {
  const entry = renderModuleTwig({...twigValues(null), category_entry:true});
  return pageHeader(true) + '<main id="test-category" class="main"><div class="breadcrumbs"><div class="container-fluid"><h1 class="breadcrumbs__title">Компакт плита HPL</h1><small class="breadcrumbs__counter">3 тестовых товара</small><ul class="breadcrumbs__menu"><li>Главная</li><li>Компакт плита HPL</li></ul></div></div>' +
    '<div class="catalog"><div class="container-fluid"><div class="row test-category-grid"><div id="column-left" class="col-xl-3"><aside id="test-category-filter" class="test-filter"><h2>Фильтр товаров</h2><label>Поверхность<select id="test-filter-finish"><option value="">Все</option><option value="matte">Матовая</option></select></label><label>Поиск<input id="test-filter-search" type="search"></label></aside></div><div id="content" class="col-xl-9">' + entry + '<div class="catalog__content"><div class="settings">Сортировка: по цене</div><section id="test-category-products" class="test-products products__grid">' +
    [1,2,3].map(n => '<article data-test-product="' + n + '"><h2>Тестовый лист ' + n + '</h2><p>Карточка товара в категории</p><button type="button">Подробнее</button></article>').join('') +
    '</section></div></div></div></div></div><footer class="test-category-footer">Описание группы компакт-плит</footer></main></body></html>';
}
function fragmentJson() {
  return {html:renderModuleTwig({...twigValues(fixture), embedded:true}), assets:{
    styles:[styleUrl], scripts:[jsBase + 'core.js?v=' + releaseVersion, jsBase + 'editor.js?v=' + releaseVersion]
  }};
}
function validateRenderedBranches() {
  const standalone = html(fixture), category = categoryHtml(), fragment = fragmentJson().html;
  assert(standalone.includes('id="felice-hpl"'), 'standalone real Twig branch lost the editor root');
  assert(category.includes('id="felice-hpl-category"'), 'category real Twig branch lost its entry');
  assert(!category.includes('id="felice-hpl"'), 'category embeds the heavy editor before opening');
  assert(!category.includes('"products"'), 'category embeds the catalog before opening');
  assert(fragment.includes('id="felice-hpl"') && fragment.includes('id="felice-hpl-bootstrap"'), 'fragment real Twig must include editor root and bootstrap');
  assert(!fragment.includes('<html') && !fragment.includes('id="content"'), 'embedded real Twig must not nest a second page');
  assert(category.includes('<link rel="stylesheet" media="all" href="' + styleUrl + '">'), 'category header must expose the same versioned print-capable stylesheet as its fragment');
  assert.deepEqual(fragmentJson().assets.styles, [styleUrl], 'category and fragment stylesheet URLs differ');
}
const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (assetPaths[url.pathname]) {
    const [file, type] = assetPaths[url.pathname]; res.writeHead(200, {'Content-Type': type}); res.end(fs.readFileSync(path.join(root, file))); return;
  }
  if (url.pathname === '/hpl-test-catalog') { res.writeHead(200, {'Content-Type': 'application/json'}); res.end(JSON.stringify(fixture)); return; }
  if (url.pathname === '/hpl-test-catalog-empty') { res.writeHead(200, {'Content-Type': 'application/json'}); res.end(JSON.stringify(emptyFixture)); return; }
  if (url.pathname === '/favicon.ico') { res.writeHead(204); res.end(); return; }
  try {
    if (url.pathname === '/index.php' && url.searchParams.get('route') === 'extension/module/felice_countertop/fragment') {
      res.writeHead(200, {'Content-Type':'application/json'}); res.end(JSON.stringify(fragmentJson())); return;
    }
    res.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'});
    res.end(url.pathname === '/category' ? categoryHtml() : url.pathname === '/empty' ? html(emptyFixture, '/hpl-test-catalog-empty') : html(fixture));
  } catch (error) { pageErrors.push(error.message); res.end('Fixture failed: ' + error.message); }
});

async function assertNoOverflow(page, label) {
  const size = await page.evaluate(() => ({scroll:document.documentElement.scrollWidth, viewport:window.innerWidth}));
  assert(size.scroll <= size.viewport + 2, label + ': page width ' + size.scroll + ' exceeds viewport ' + size.viewport);
}
async function assertCategoryPreserved(page) {
  assert.equal(await page.locator('#test-category-products [data-test-product]').count(), 3, 'category product cards disappeared');
  assert(await page.locator('#test-category-filter').isVisible(), 'category filter was hidden');
  assert(await page.locator('#test-category-products').isVisible(), 'category products were hidden');
  assert.equal(await page.locator('#test-filter-finish').inputValue(), 'matte', 'category filter selection changed');
  assert.equal(await page.locator('#test-filter-search').inputValue(), 'Мой фильтр', 'category text filter was reset');
  assert(await page.evaluate(() => window.hplTestFilter === document.getElementById('test-category-filter') && window.hplTestProducts === document.getElementById('test-category-products')), 'opening the calculator replaced native category nodes');
}
async function categoryRegression(browser, address, dir) {
  const context = await browser.newContext({viewport:{width:1360,height:1000}, reducedMotion:'reduce'});
  const page = await context.newPage();
  const requests = [], errors = [];
  let navigations = 0;
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => requests.push(new URL(request.url())));
  const count = pathname => requests.filter(url => url.pathname === pathname).length;
  const fragmentCount = () => requests.filter(url => url.searchParams.get('route') === 'extension/module/felice_countertop/fragment').length;
  try {
    const url = address + '/category?filter=matte&sort=p.price&order=ASC&page=2';
    await page.goto(url, {waitUntil:'networkidle'});
    await page.locator('#felice-hpl-open').waitFor({state:'visible'});
    page.on('framenavigated', frame => { if (frame === page.mainFrame()) navigations++; });
    assert.equal(await page.getByRole('button', {name:'Рассчитать стоимость', exact:true}).getAttribute('id'), 'felice-hpl-open');
    assert.equal(await page.locator('#felice-hpl-open').getAttribute('aria-expanded'), 'false', 'entry should initially be collapsed');
    assert(await page.locator('#felice-hpl-inline').isHidden(), 'inline editor should initially be hidden');
    assert.equal(await page.locator('#felice-hpl').count(), 0, 'heavy editor mounted before CTA');
    assert.equal(fragmentCount(), 0, 'catalog fragment was fetched before CTA');
    assert.equal(count('/hpl-test-catalog'), 0, 'catalog was fetched before CTA');
    assert.equal(count(jsBase + 'core.js') + count(jsBase + 'editor.js'), 0, 'calculation scripts loaded before CTA');
    assert.equal(count(stylePath), 1, 'category should request its shared stylesheet exactly once');
    assert.equal(await page.locator('link[rel="stylesheet"][href="' + styleUrl + '"][media="all"]').count(), 1, 'shared stylesheet must support both screen and print');
    const entryText = await page.locator('#felice-hpl-category').innerText();
    assert(entryText.includes('Рассчитайте столешницу HPL 12 мм'), 'entry title changed');
    assert(!/Arcobaleno|Аркобалено|Этерно|Eterno/i.test(entryText), 'entry block must not list manufacturers');
    assert(await page.evaluate(() => {
      const entry = document.getElementById('felice-hpl-category');
      const breadcrumbs = document.querySelector('.breadcrumbs');
      const filter = document.getElementById('test-category-filter');
      return Boolean(breadcrumbs.compareDocumentPosition(entry) & Node.DOCUMENT_POSITION_FOLLOWING) && Boolean(entry.compareDocumentPosition(filter) & Node.DOCUMENT_POSITION_FOLLOWING);
    }), 'entry must appear after the category heading and before filters/products');
    await page.locator('#test-filter-finish').selectOption('matte');
    await page.locator('#test-filter-search').fill('Мой фильтр');
    await page.evaluate(() => { window.hplTestFilter = document.getElementById('test-category-filter'); window.hplTestProducts = document.getElementById('test-category-products'); });
    await assertNoOverflow(page, 'closed category desktop');
    const closed = await page.screenshot({path:path.join(dir,'category-closed.jpg'), type:'jpeg', quality:60});

    await page.locator('#felice-hpl-open').click();
    await page.locator('#felice-hpl-category[data-state="ready"]').waitFor();
    await page.locator('#hpl-next').waitFor({state:'visible'});
    assert.equal(page.url(), url, 'CTA navigated away or altered category query/filter URL');
    assert.equal(navigations, 0, 'CTA performed main-frame navigation');
    assert.equal(fragmentCount(), 1, 'opening must fetch exactly one fragment');
    assert.equal(count(jsBase + 'core.js'), 1, 'core script should be loaded once on demand');
    assert.equal(count(jsBase + 'editor.js'), 1, 'editor script should be loaded once on demand');
    assert.equal(count(stylePath), 1, 'opening requested the same stylesheet again');
    assert.equal(await page.locator('link[rel="stylesheet"][href*="felice_countertop/"]').count(), 1, 'opening appended a duplicate stylesheet link');
    assert.equal(await page.locator('#felice-hpl-open').getAttribute('aria-expanded'), 'true');
    assert.equal(await page.locator('#felice-hpl').count(), 1, 'duplicate editor roots');
    assert.equal(await page.locator('#felice-hpl-bootstrap').count(), 1, 'duplicate bootstraps');
    assert.equal(await page.locator('h1').count(), 1, 'embedded editor must preserve the category as the only page H1');
    await page.evaluate(() => { window.hplTestEditor = document.getElementById('felice-hpl'); });
    assert.equal(await page.evaluate(() => window.FeliceHplEditor.init(document.getElementById('felice-hpl'))), true, 'public init should safely accept an initialized root');
    await assertCategoryPreserved(page);

    await page.locator('#hpl-next').click();
    await page.locator('#hpl-dim-a').fill('2000');
    await page.locator('#hpl-dim-depth').fill('600');
    await page.locator('#hpl-dim-depth').blur();
    await page.waitForFunction(() => /2\s*000/.test(document.getElementById('hpl-dimension-plan').textContent) && !document.getElementById('hpl-summary-status').textContent.includes('Пересчитываем'));
    await assertNoOverflow(page, 'expanded category desktop');
    const opened = await page.locator('#felice-hpl-category').screenshot({path:path.join(dir,'category-open.jpg'), type:'jpeg', quality:70});
    await page.locator('#hpl-next').click();
    await page.locator('[data-step-panel="3"] [data-grain="free"]').click();
    await page.locator('#hpl-next').click();
    await page.locator('[data-step-panel="4"] [data-finish="clean"]').click();
    await page.locator('#hpl-next').click();
    await page.locator('#hpl-result .hpl-result-totals').waitFor({state:'visible', timeout:20000});
    const before = {
      length:await page.locator('#hpl-dim-a').inputValue(), depth:await page.locator('#hpl-dim-depth').inputValue(),
      step:await page.locator('#hpl-step-progress').innerText(), total:await page.locator('#hpl-summary .hpl-summary-total strong').innerText(),
      result:await page.locator('#hpl-result').innerText()
    };
    assert(/5\s*\/\s*5/.test(before.step), 'result step did not open');
    assert(/[0-9]/.test(before.total), 'inline quote total is missing');
    // The real print action must work when the editor lives inside a category.
    // Only the native dialog is replaced; clone creation, print CSS and cleanup run unchanged.
    await page.evaluate(() => { window.hplTestPrintCalls = 0; window.print = () => { window.hplTestPrintCalls++; }; });
    await page.locator('#hpl-result [data-action="print"]').click();
    assert.equal(await page.evaluate(() => window.hplTestPrintCalls), 1, 'print action did not reach the native dialog boundary');
    assert(await page.evaluate(() => document.getElementById('felice-hpl-printout').parentNode === document.body), 'print result remains trapped inside category ancestors');
    assert(await page.evaluate(() => {
      const copy = document.getElementById('felice-hpl-printout');
      return [...copy.querySelectorAll('[marker-start],[marker-end]')].every(node => ['marker-start','marker-end'].every(attribute => {
        const match = /url\(#([^)]*)\)/.exec(node.getAttribute(attribute) || '');
        return !match || copy.contains(document.getElementById(match[1]));
      }));
    }), 'printed SVG references the hidden original drawing');
    await page.emulateMedia({media:'print'});
    assert(await page.locator('#felice-hpl-printout').isVisible(), 'print media hides the inline estimate');
    assert(await page.locator('#test-category-products').isHidden(), 'print media includes unrelated category products');
    await page.emulateMedia({media:null});
    await page.evaluate(() => window.dispatchEvent(new Event('afterprint')));
    assert.equal(await page.locator('#felice-hpl-printout').count(), 0, 'print/cancel left a duplicate estimate in the document');
    await assertCategoryPreserved(page);
    await page.locator('#felice-hpl-collapse').click();
    assert(await page.locator('#felice-hpl-inline').isHidden(), 'collapse must hide the wrapper');
    assert.equal(await page.locator('#felice-hpl-open').getAttribute('aria-expanded'), 'false');
    await assertCategoryPreserved(page);
    await page.locator('#felice-hpl-open').click();
    await page.locator('[data-step-panel="5"]').waitFor({state:'visible'});
    assert.equal(await page.locator('#hpl-dim-a').inputValue(), before.length, 'collapse lost length');
    assert.equal(await page.locator('#hpl-dim-depth').inputValue(), before.depth, 'collapse lost depth');
    assert.equal(await page.locator('#hpl-step-progress').innerText(), before.step, 'collapse reset current step');
    assert.equal(await page.locator('#hpl-summary .hpl-summary-total strong').innerText(), before.total, 'collapse changed quote total');
    assert.equal(await page.locator('#hpl-result').innerText(), before.result, 'collapse changed detailed estimate');
    assert(await page.evaluate(() => window.hplTestEditor === document.getElementById('felice-hpl')), 'reopening replaced the calculator DOM');
    assert.equal(fragmentCount(), 1, 'reopening refetched the fragment and could reset input');

    await page.locator('#hpl-step-list [data-goto="2"]').click();
    await page.locator('#hpl-dim-a').fill('2175');
    await page.locator('#felice-hpl-collapse').click();
    await page.setViewportSize({width:390,height:844});
    await assertNoOverflow(page, 'closed category at 390px');
    await page.locator('#felice-hpl-open').click();
    await page.locator('[data-step-panel="2"]').waitFor({state:'visible'});
    assert.equal(await page.locator('#hpl-dim-a').inputValue(), '2175', 'immediate collapse lost the latest dimension');
    await assertCategoryPreserved(page);
    await assertNoOverflow(page, 'expanded category at 390px');
    await page.waitForFunction(() => /2\s*175/.test(document.getElementById('hpl-dimension-plan').textContent) && !document.getElementById('hpl-summary-status').textContent.includes('Пересчитываем'));
    await page.locator('.hpl-steps').evaluate(node => node.scrollIntoView({block:'start',behavior:'instant'}));
    const mobile = await page.screenshot({path:path.join(dir,'category-mobile.jpg'), type:'jpeg', quality:60});
    await page.locator('#hpl-step-list [data-goto="5"]').click();
    await page.locator('#hpl-result .hpl-result-totals').waitFor({state:'visible', timeout:20000});
    await assertNoOverflow(page, 'inline estimate at 390px');
    assert.equal(fragmentCount(), 1, 'mobile reopening fetched the catalog again');
    assert.equal(count(stylePath), 1, 'reopening reloaded the shared stylesheet');
    assert.equal(await page.locator('link[rel="stylesheet"][href*="felice_countertop/"]').count(), 1, 'reopening duplicated the shared stylesheet');
    assert.equal(navigations, 0, 'inline flow navigated away from category');
    assert.equal(page.url(), url, 'inline flow changed category filter URL');
    assert.deepEqual(errors, [], 'inline browser JavaScript errors');
    console.log('PASS real category Twig/JS: one shared screen/print stylesheet without duplicate request or link, lazy fragment and scripts, brand-free entry, inline CTA, native products/filter preserved, quote/step/dimensions survive collapse, inline print/cancel, 390px/desktop no overflow');
    return {closed, opened, mobile};
  } catch (error) {
    await page.screenshot({path:path.join(dir,'category-failure.jpg'), type:'jpeg', quality:60}).catch(() => {});
    throw error;
  } finally { await context.close(); }
}

async function main() {
  validateRenderedBranches();
  if (process.env.HPL_UI_RENDER_ONLY === '1') { console.log('PASS actual Twig standalone/category/embedded render contract (browser checks not run)'); return; }
  try { chromium = require('playwright-core').chromium; }
  catch (_) { chromium = require('playwright').chromium; }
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
  const dir = path.join(root, 'tests', 'tmp', 'ui'); fs.mkdirSync(dir, {recursive:true});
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
    const category = await categoryRegression(browser, address, dir);
    assert.deepEqual(pageErrors, [], 'real Twig fixture render errors');
    if (process.env.HPL_PRINT_SCREENSHOTS === '1') {
      console.log('HPL_SCREENSHOT_DESKTOP_BASE64=' + desktop.toString('base64'));
      console.log('HPL_SCREENSHOT_MOBILE_BASE64=' + mobile.toString('base64'));
      console.log('HPL_SCREENSHOT_CATEGORY_CLOSED_BASE64=' + category.closed.toString('base64'));
      console.log('HPL_SCREENSHOT_CATEGORY_OPEN_BASE64=' + category.opened.toString('base64'));
      console.log('HPL_SCREENSHOT_CATEGORY_MOBILE_BASE64=' + category.mobile.toString('base64'));
    }
  } catch (error) {
    await page.screenshot({path:path.join(dir,'standalone-failure.jpg'), type:'jpeg', quality:60}).catch(() => {});
    throw error;
  } finally { await browser.close(); await new Promise(resolve => server.close(resolve)); }
}
main().catch(e => { console.error(e); server.close(); process.exitCode = 1; });
