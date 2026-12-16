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
fixture.branding = {name:'FELICE TEST',logo:'/hpl-test-logo.svg',telephone:'+7 (347) 292-78-80',website:'https://felice.ru'};
fixture.rates = {tiePack:660,rough:310,clean:520,chamfer:250,sinkCutout:2900,sinkGlue:4000,hobCutout:2900,hobGroove:2900,euroJoint:2800,rightJoint:1800,holeSmall:200,holeMedium:284,holeLarge:480,groove:380,bevel:612,milling:1004,water:2240};
const emptyFixture = {...fixture, products: [], warnings: ['Тестовый каталог: подходящих материалов в наличии нет.']};
const failedImageFixture = {...fixture, products:fixture.products.map(product => ({...product,image:'/hpl-missing-product-image.jpg'}))};
let alternativeFixture = {...fixture, products:fixture.products.concat([
  {id:301,name:'ТЕСТ Акционный лист',manufacturer:'Этерно',decorKey:'test-promo',decorName:'Тестовая акция',length:3050,width:1320,thickness:12,quantity:1,price:9000,originalPrice:15000,isSpecial:true,directional:false},
  {id:302,name:'ТЕСТ Нет в наличии',manufacturer:'Этерно',decorKey:'test-empty',decorName:'Нулевой остаток',length:4200,width:1320,thickness:12,quantity:0,price:1,originalPrice:9000,isSpecial:true,directional:false},
  {id:303,name:'ТЕСТ Слишком короткий',manufacturer:'Этерно',decorKey:'test-short',decorName:'Короткая акция',length:1800,width:600,thickness:12,quantity:9,price:1,originalPrice:9000,isSpecial:true,directional:false}
])};
const purchaseFixture = {...fixture, products:[
  {id:401,name:'ТЕСТ Дуб 3050 × 650',manufacturer:'Arcobaleno',decorKey:'purchase-oak',decorName:'Дуб для проверки составов',length:3050,width:650,thickness:12,quantity:2,price:10000,directional:true,orderable:true},
  {id:402,name:'ТЕСТ Дуб 4200 × 650',manufacturer:'Arcobaleno',decorKey:'purchase-oak',decorName:'Дуб для проверки составов',length:4200,width:650,thickness:12,quantity:1,price:14000,directional:true,orderable:true},
  {id:403,name:'ТЕСТ Дуб 4200 × 1320',manufacturer:'Arcobaleno',decorKey:'purchase-oak',decorName:'Дуб для проверки составов',length:4200,width:1320,thickness:12,quantity:1,price:24000,directional:true,orderable:true},
  {id:404,name:'ТЕСТ Недоступный декор',manufacturer:'Этерно',decorKey:'unavailable',decorName:'Без остатка и без заказа',length:4200,width:1320,thickness:12,quantity:0,price:100,directional:false,orderable:false}
]};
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
  if (url.pathname === '/hpl-test-failed-images') { res.writeHead(200, {'Content-Type': 'application/json'}); res.end(JSON.stringify(failedImageFixture)); return; }
  if (url.pathname === '/hpl-missing-product-image.jpg') { res.writeHead(404, {'Content-Type':'text/plain'}); res.end('Fixture image unavailable'); return; }
  if (url.pathname === '/hpl-test-alternatives') { res.writeHead(200, {'Content-Type': 'application/json'}); res.end(JSON.stringify(alternativeFixture)); return; }
  if (url.pathname === '/hpl-test-purchases') { res.writeHead(200, {'Content-Type': 'application/json'}); res.end(JSON.stringify(purchaseFixture)); return; }
  if (url.pathname === '/hpl-test-logo.svg') {
    res.writeHead(200, {'Content-Type':'image/svg+xml'});
    // Test artwork, not the production brand. Its distinctive red square lets
    // PDF raster checks prove that the loaded image repeats on every page.
    res.end('<svg xmlns="http://www.w3.org/2000/svg" width="240" height="64" viewBox="0 0 240 64"><rect x="4" y="8" width="48" height="48" fill="#d72d3d"/><text x="60" y="38" fill="#ffffff" font-family="Arial" font-size="15">FELICE-TEST-LOGO</text></svg>'); return;
  }
  if (url.pathname === '/favicon.ico') { res.writeHead(204); res.end(); return; }
  try {
    if (url.pathname === '/index.php' && url.searchParams.get('route') === 'extension/module/felice_countertop/fragment') {
      res.writeHead(200, {'Content-Type':'application/json'}); res.end(JSON.stringify(fragmentJson())); return;
    }
    res.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'});
    res.end(url.pathname === '/category' ? categoryHtml() : url.pathname === '/empty' ? html(emptyFixture, '/hpl-test-catalog-empty') : url.pathname === '/alternatives' ? html(alternativeFixture, '/hpl-test-alternatives') : url.pathname === '/purchases' ? html(purchaseFixture, '/hpl-test-purchases') : url.pathname === '/failed-images' ? html(failedImageFixture, '/hpl-test-failed-images') : html(fixture));
  } catch (error) { pageErrors.push(error.message); res.end('Fixture failed: ' + error.message); }
});

async function assertNoOverflow(page, label) {
  const size = await page.evaluate(() => ({scroll:document.documentElement.scrollWidth, viewport:window.innerWidth}));
  assert(size.scroll <= size.viewport + 2, label + ': page width ' + size.scroll + ' exceeds viewport ' + size.viewport);
}
async function assertNoPrices(page, label) {
  assert(!/₽|\d\s*(?:руб\.|рублей)/i.test(await page.locator('#felice-hpl').innerText()), label + ': a price is visible before the permitted step');
}
async function assertUnconfirmed(page, label) {
  assert.equal(await page.locator('#hpl-result .hpl-result-totals').count(), 0, label + ': stale final totals remain in the document');
  assert.equal(await page.locator('#hpl-result [data-action="print"]').count(), 0, label + ': an unconfirmed estimate can be printed');
  assert(await page.locator('#hpl-step-list [data-goto="5"]').isDisabled(), label + ': result navigation is unlocked');
  assert.equal(await page.locator('#hpl-summary [data-goto="5"]').count(), 0, label + ': sidebar bypasses Calculate');
}
async function chooseDecor(page, name) {
  let cards = page.locator('#hpl-material-list [data-option-id]');
  if (name) cards = cards.filter({hasText:name});
  await cards.first().click();
  assert.equal(await page.locator('#hpl-material-list [aria-pressed="true"]').count(), 1, 'one decor must be explicitly selected');
}
async function calculateQuote(page, button = '#hpl-next-top') {
  assert(await page.locator('[data-step-panel="4"]').isVisible(), 'Calculate belongs to the processing step');
  assert.equal(await page.locator(button).innerText(), 'Рассчитать');
  await page.locator(button).click();
  await page.locator('#hpl-result .hpl-result-totals').waitFor({state:'visible', timeout:20000});
  await page.waitForFunction(() => !document.querySelector('#hpl-step-list [data-goto="5"]').disabled);
}
async function assertCategoryPreserved(page) {
  assert.equal(await page.locator('#test-category-products [data-test-product]').count(), 3, 'category product cards disappeared');
  assert(await page.locator('#test-category-filter').isVisible(), 'category filter was hidden');
  assert(await page.locator('#test-category-products').isVisible(), 'category products were hidden');
  assert.equal(await page.locator('#test-filter-finish').inputValue(), 'matte', 'category filter selection changed');
  assert.equal(await page.locator('#test-filter-search').inputValue(), 'Мой фильтр', 'category text filter was reset');
  assert(await page.evaluate(() => window.hplTestFilter === document.getElementById('test-category-filter') && window.hplTestProducts === document.getElementById('test-category-products')), 'opening the calculator replaced native category nodes');
}
async function slowCategoryRegression(browser, address, dir) {
  const context = await browser.newContext({viewport:{width:360,height:800},reducedMotion:'reduce'});
  const page = await context.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  let releaseCore, releaseCatalog, fragmentRequests = 0, editorRequested = false;
  const coreGate = new Promise(resolve => { releaseCore = resolve; });
  const catalogGate = new Promise(resolve => { releaseCatalog = resolve; });
  try {
    await page.route('**/core.js?*', async route => { await coreGate; await route.continue(); });
    await page.route('**/editor.js?*', async route => { editorRequested = true; await route.continue(); });
    await page.route('**/*felice_countertop/fragment*', async route => {
      fragmentRequests++;
      await catalogGate;
      if (fragmentRequests === 1) return route.fulfill({status:200,contentType:'application/json',body:'{"html":'});
      await route.continue();
    });
    await page.goto(address + '/category');
    await page.locator('#felice-hpl-open').click();
    // Both the editor code and server response are deliberately blocked here.
    assert.equal(await page.locator('.hpl-quick [data-start-shape]:visible').count(),5);
    await assertNoOverflow(page,'instant picker at 360px');
    await page.locator('.hpl-quick').screenshot({path:path.join(dir,'quick-shapes.png')});
    await page.locator('[data-start-shape="l"]').click();
    assert(editorRequested,'editor must download in parallel with core');
    assert.equal(fragmentRequests,1);
    releaseCore();
    await page.locator('#hpl-dim-b').fill('1777',{timeout:5000});
    assert.equal(await page.locator('#felice-hpl').getAttribute('data-step'),'2');
    assert.equal(await page.locator('#felice-hpl').getAttribute('data-materials'),'loading');
    assert(!(await page.locator('#felice-hpl').innerText()).includes('Нет доступных материалов'));
    await page.locator('#felice-hpl-collapse').click();
    await page.locator('#felice-hpl-open').click();
    assert.equal(await page.locator('#hpl-dim-b').inputValue(),'1777');
    await page.locator('#hpl-next-top').click();
    assert(await page.locator('.hpl-pending-materials').isVisible());
    assert(await page.locator('#hpl-next-top').isDisabled());
    await assertUnconfirmed(page,'waiting for the initial catalog');
    assert.equal(fragmentRequests,1);
    releaseCatalog();
    await page.locator('#felice-hpl-retry').waitFor({state:'visible',timeout:5000});
    await assertUnconfirmed(page,'invalid fragment');
    await page.locator('#felice-hpl-retry').click();
    await page.locator('#felice-hpl-category[data-state="ready"]').waitFor({timeout:5000});
    assert.equal(fragmentRequests,2);
    assert.equal(await page.locator('#felice-hpl-bootstrap').count(),1);
    assert.equal(await page.locator('#hpl-dim-b').inputValue(),'1777');
    assert.equal(await page.locator('#felice-hpl').getAttribute('data-step'),'3');
    assert(await page.locator('#hpl-material-list [data-option-id]').count() > 0);
    await assertNoPrices(page,'after a retry with no chosen decor');
    assert.deepEqual(errors,[]);
    console.log('PASS immediate shape picker with blocked scripts, dimensions before catalog, single request across collapse, safe retry after incomplete JSON');
  } finally { releaseCore(); releaseCatalog(); await context.close(); }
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
    assert.equal(await page.locator('[data-start-shape]:visible').count(),5,'fast response must not replace the first step mid-click');
    await page.locator('[data-start-shape="straight"]').click();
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
    assert.equal(await page.locator('#felice-hpl').getAttribute('data-step'),'2','shape click goes directly to dimensions');
    await page.locator('#hpl-dim-a').fill('2000');
    await page.locator('#hpl-dim-depthA').fill('600');
    await page.locator('#hpl-dim-depthA').blur();
    await page.waitForFunction(() => /2\s*000/.test(document.getElementById('hpl-dimension-plan').textContent) && !document.getElementById('hpl-summary-status').textContent.includes('Пересчитываем'));
    await assertNoOverflow(page, 'expanded category desktop');
    const opened = await page.locator('#felice-hpl-category').screenshot({path:path.join(dir,'category-open.jpg'), type:'jpeg', quality:70});
    await page.locator('#hpl-next').click();
    await page.locator('[data-step-panel="3"] [data-grain="free"]').click();
    await chooseDecor(page);
    await page.locator('#hpl-next').click();
    await page.locator('[data-step-panel="4"] [data-edges-all="clean"][data-edge-part-id="T1"]').click();
    await calculateQuote(page, '#hpl-next');
    assert.equal(count('/hpl-test-catalog'),1,'final calculation must fetch fresh prices and stock');
    await page.locator('#hpl-result .hpl-result-totals').waitFor({state:'visible', timeout:20000});
    const before = {
      length:await page.locator('#hpl-dim-a').inputValue(), depth:await page.locator('#hpl-dim-depthA').inputValue(),
      step:await page.locator('#hpl-step-progress').innerText(), total:await page.locator('#hpl-summary .hpl-summary-total strong').innerText(),
      result:await page.locator('#hpl-result').innerText()
    };
    assert(/5\s*\/\s*5/.test(before.step), 'result step did not open');
    assert(/[0-9]/.test(before.total), 'inline quote total is missing');
    // The real print action must work when the editor lives inside a category.
    // Only the native dialog is replaced; clone creation, print CSS and cleanup run unchanged.
    await page.evaluate(() => { window.hplTestPrintCalls = 0; window.print = () => { window.hplTestPrintCalls++; }; });
    await page.locator('#hpl-result [data-action="print"]').click();
    await page.waitForFunction(() => window.hplTestPrintCalls === 1);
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
    assert.equal(await page.locator('#hpl-dim-depthA').inputValue(), before.depth, 'collapse lost depth');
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
    await assertUnconfirmed(page, 'inline dimension edit');
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    await calculateQuote(page);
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

async function separateDepthRegression(browser, address) {
  const context = await browser.newContext({viewport:{width:1360,height:1000},reducedMotion:'reduce'});
  const page = await context.newPage();
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  try {
    await page.addInitScript(saved => {
      const key = 'felice_hpl_inputs_v2_' + location.hostname + '_0';
      if (!localStorage.getItem(key)) localStorage.setItem(key, JSON.stringify(saved));
    }, {schema:2,shape:'u',grainMode:'free',dimensions:{u:{a:'3300',b:'1900',c:'1800',depth:'520'}}});
    await page.goto(address,{waitUntil:'networkidle'});
    await page.locator('#hpl-next-top').click();
    for (const side of ['A','B','C']) assert.equal(await page.locator('#hpl-dim-depth' + side).inputValue(),'520','legacy common depth must migrate into side ' + side);
    for (const [side,value] of [['A','600'],['B','450'],['C','700']]) await page.locator('#hpl-dim-depth' + side).fill(value);
    await page.locator('#hpl-dim-a').fill('1100');
    await page.locator('#hpl-next-top').click();
    assert(await page.locator('[data-step-panel="2"]').isVisible(),'overlapping U arms must block both navigation routes');
    assert((await page.locator('#hpl-dim-errors').innerText()).includes('суммы глубин B и C'));
    await page.locator('#hpl-dim-a').fill('3300');
    await page.locator('#hpl-next-top').click();
    assert.equal(await page.locator('#hpl-next-top').innerText(),await page.locator('#hpl-next').innerText(),'both next labels must reflect the current step');
    const navigationPositions = await page.evaluate(() => ({
      top:document.getElementById('hpl-next-top').getBoundingClientRect().top,
      materials:document.getElementById('hpl-material-list').getBoundingClientRect().top,
      materialEnd:document.getElementById('hpl-material-list').getBoundingClientRect().bottom,
      bottom:document.getElementById('hpl-next').getBoundingClientRect().top
    }));
    assert(navigationPositions.top < navigationPositions.materials && navigationPositions.bottom >= navigationPositions.materialEnd,'navigation must appear above and below the material list');
    await chooseDecor(page);
    await page.locator('#hpl-next-top').click();
    assert.equal(await page.locator('.hpl-assembly [data-plan-part]').count(),3);
    const arm = page.locator('[data-plan-part="T2"] [data-plan-side="left"]');
    assert(await arm.evaluate(el => el.getBBox().width > el.getBBox().height),'rotated left edge should face the joint above');
    await arm.click();
    assert.equal(await page.locator('[data-edge-part-id="T2"][data-edge-side="left"]').getAttribute('aria-pressed'),'true');
    await arm.click();
    await page.locator('#hpl-op-hobCutouts').fill('1');
    assert.equal(await page.locator('#hpl-op-hobGrooves').inputValue(),'0','a hob cutout must not silently add a groove');
    await calculateQuote(page);
    assert(await page.locator('#hpl-next-top').isHidden() && await page.locator('#hpl-next').isHidden(),'both next buttons must be hidden on the result');
    const entered = (await page.locator('#hpl-entered-dimensions').innerText()).replace(/\s/g,'');
    for (const expected of ['СторонаA3300600','СторонаB1900450','СторонаC1800700']) assert(entered.includes(expected),'entered dimensions missing: ' + expected);
    const finished = (await page.locator('#hpl-result').innerText()).replace(/\s/g,'');
    for (const expected of ['3300×600','1300×450','1200×700','1304×454','1204×704']) assert(finished.includes(expected),'actual finished/blank part size is wrong: ' + expected);
    assert.equal(await page.locator('#hpl-result tr').filter({hasText:'Вырез под варочную панель'}).count(),1,'cutout must have its own bill row');
    assert.equal(await page.locator('#hpl-result tr').filter({hasText:'Паз под варочную панель'}).count(),0,'unselected groove must not be billed');
    await page.locator('#hpl-step-list [data-goto="1"]').click();
    await page.locator('[data-shape="l"]').click();
    for (const [field,value] of [['a','2700'],['b','1800'],['depthA','650'],['depthB','450']]) await page.locator('#hpl-dim-' + field).fill(value);
    await page.locator('#hpl-next-top').click();
    await assertUnconfirmed(page, 'changed L geometry');
    await chooseDecor(page);
    await page.locator('#hpl-next-top').click();
    await calculateQuote(page);
    assert((await page.locator('#hpl-result').innerText()).replace(/\s/g,'').includes('1150×450'),'L arm must subtract only depth A');
    await page.reload({waitUntil:'networkidle'});
    await page.locator('#hpl-next-top').click();
    assert.equal(await page.locator('#hpl-dim-depthA').inputValue(),'650');
    assert.equal(await page.locator('#hpl-dim-depthB').inputValue(),'450','independent depths must survive reload');
    await page.setViewportSize({width:390,height:844});
    await assertNoOverflow(page,'separate depths and duplicated navigation at 390px');
    assert.deepEqual(errors,[]);
    console.log('PASS independent L/U depths, legacy depth migration, outer and finished dimensions, overlap validation, top/bottom navigation, independent hob cutout, persistence and mobile width');
  } finally { await context.close(); }
}

async function alternativesRegression(browser,address) {
  const context = await browser.newContext({viewport:{width:1360,height:1000},reducedMotion:'reduce'});
  const page = await context.newPage();
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  try {
    await page.goto(address + '/alternatives',{waitUntil:'networkidle'});
    await page.locator('#hpl-step-list [data-goto="3"]').click();
    await page.locator('#hpl-manufacturer').selectOption('Arcobaleno');
    await chooseDecor(page, 'Тестовый дуб');
    await page.locator('#hpl-next-top').click();
    await page.locator('#hpl-op-hobCutouts').fill('1');
    await calculateQuote(page);
    let promo = page.locator('#hpl-alternatives .hpl-alternative-card').filter({hasText:'Тестовая акция'});
    assert.equal(await promo.count(),1,'another manufacturer and its sale must be offered despite the Arcobaleno filter');
    assert.equal(await promo.locator('.hpl-promotion-badge').count(),1);
    assert((await promo.innerText()).replace(/\s/g,'').includes('вналичии1шт.'),'stock quantity must be visible');
    assert(!/Нулевой остаток|Короткая акция/.test(await page.locator('#hpl-alternatives').innerText()),'zero-stock or geometrically unsuitable promotions were recommended');
    await promo.locator('[data-alternative]').click();
    assert((await page.locator('#hpl-selected-material').innerText()).includes('Тестовая акция'));
    assert.equal(await page.locator('#hpl-manufacturer').inputValue(),'Этерно','chosen cross-brand alternative must synchronize the filter');
    assert.equal(await page.locator('#hpl-dim-a').inputValue(),'2400');
    assert.equal(await page.locator('#hpl-op-hobCutouts').inputValue(),'1','changing material lost processing');
    await page.locator('#hpl-alternatives .hpl-alternative-card').filter({hasText:'Тестовый дуб'}).locator('[data-alternative]').click();
    const refresh = async () => {
      await Promise.all([
        page.waitForResponse(response => response.url().endsWith('/hpl-test-alternatives') && response.status() === 200),
        page.locator('[data-action="refresh"]').click()
      ]);
      await page.waitForFunction(() => !document.querySelector('[data-action="refresh"]').disabled);
      await assertUnconfirmed(page, 'manual catalog refresh');
      await calculateQuote(page);
    };
    alternativeFixture = {...alternativeFixture, products:alternativeFixture.products.map(product => product.id === 301 ? {...product,quantity:0} : product)};
    await refresh();
    assert.equal(await page.locator('#hpl-alternatives .hpl-alternative-card').filter({hasText:'Тестовая акция'}).count(),0,'sold-out promotion must disappear after catalog refresh');
    alternativeFixture = {...alternativeFixture, products:alternativeFixture.products.map(product => product.id === 301 ? {...product,quantity:1,price:15000,isSpecial:false} : product)};
    await refresh();
    promo = page.locator('#hpl-alternatives .hpl-alternative-card').filter({hasText:'Тестовая акция'});
    assert.equal(await promo.count(),1,'regular cross-brand alternative should remain available after the promotion ends');
    assert.equal(await promo.locator('.hpl-promotion-badge').count(),0,'an expired promotion must not retain its sale badge');
    assert.equal(await page.locator('#hpl-op-hobCutouts').inputValue(),'1');
    // Use real inputs: the editor correctly saves its current in-memory state
    // during pagehide, so writing a different state just before reload is not
    // a valid way to exercise a customer's new dimensions.
    await page.locator('#hpl-step-list [data-goto="1"]').click();
    await page.locator('[data-shape="custom"]').click();
    await page.locator('#hpl-part-T1-length').fill('2400');
    await page.locator('#hpl-part-T1-width').fill('600');
    await page.locator('[data-copy-part="T1"]').click();
    await page.locator('[data-copy-part="T1"]').click();
    await page.locator('#hpl-next-top').click();
    await page.locator('[data-step-panel="3"] [data-grain="free"]').click();
    await page.reload({waitUntil:'networkidle'});
    await assertUnconfirmed(page, 'restored three-part dimensions');
    await page.locator('#hpl-step-list [data-goto="3"]').click();
    await chooseDecor(page, 'Тестовый дуб');
    await page.locator('#hpl-next-top').click();
    await calculateQuote(page);
    assert.equal(await page.locator('#hpl-entered-dimensions tbody tr').count(),3,'stock test must actually contain three customer parts after reload');
    for (const id of ['T1','T2','T3']) {
      assert.equal(await page.locator('#hpl-part-' + id + '-length').inputValue(),'2400');
      assert.equal(await page.locator('#hpl-part-' + id + '-width').inputValue(),'600');
    }
    assert(await page.locator('#hpl-result .hpl-result-totals').isVisible(),'three-part estimate should remain feasible on stocked Arcobaleno sheets');
    assert.equal(await page.locator('#hpl-alternatives .hpl-alternative-card').filter({hasText:'Тестовая акция'}).count(),0,'one sheet fits only two parts: insufficient quantity must exclude the recommendation');
    await page.setViewportSize({width:390,height:844});
    await assertNoOverflow(page,'stock-aware alternatives at 390px');
    assert.deepEqual(errors,[]);
    console.log('PASS alternatives across manufacturer filter, genuine sale badge, choice preserves inputs, zero/insufficient stock and wrong size excluded, refreshed stock and expired sale removed');
  } finally { await context.close(); }
}

async function priceVisibilityRegression(browser, address) {
  const context = await browser.newContext({viewport:{width:1360,height:1000},reducedMotion:'reduce'});
  const page = await context.newPage();
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  let requests = 0, mode = 'fresh', releasePending = null, pendingSeen = null;
  const freshCatalog = {
    ...fixture, rates:{...fixture.rates,clean:620},
    products:fixture.products.map(product => product.id === 102 ? {...product,price:10500} : product)
  };
  const quoteAmount = async kind => Number((await page.locator('#hpl-result .hpl-result-totals [data-price-kind="' + kind + '"] strong').innerText()).replace(/[^\d,.-]/g,'').replace(',','.'));
  await page.route('**/hpl-test-catalog', async route => {
    requests++;
    const responseMode = mode;
    if (responseMode === 'pending') {
      await new Promise(resolve => { releasePending = resolve; if (pendingSeen) pendingSeen(); });
    }
    if (responseMode === 'failure') { await route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:'Temporarily unavailable'})}); return; }
    const data = responseMode === 'sold-out' ? {...freshCatalog,products:freshCatalog.products.map(product => ({...product,quantity:0}))} : freshCatalog;
    await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data)});
  });
  try {
    await page.goto(address,{waitUntil:'networkidle'});
    await page.locator('#hpl-next-top').waitFor({state:'visible'});
    await assertNoPrices(page, 'new step one');
    await assertUnconfirmed(page, 'new quote');
    assert(!/FELICE\s*·\s*(?:КОМПАКТ-ПЛИТА\s*)?HPL\s*12\s*ММ/i.test(await page.locator('#felice-hpl').textContent()), 'removed eyebrow remains in the editor');
    // The disabled result button is not the only guard: an old/restored DOM
    // control must also fail to navigate without explicit calculation.
    await page.locator('#hpl-step-list [data-goto="5"]').evaluate(button => { button.disabled = false; button.click(); });
    assert(await page.locator('[data-step-panel="1"]').isVisible(), 'result shortcut bypassed Calculate');
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    assert(await page.locator('[data-step-panel="3"]').isVisible(), 'processing without a decor must lead to material selection');
    assert.equal(await page.locator('#hpl-material-list [aria-pressed="true"]').count(), 0, 'first feasible decor was silently selected');
    assert(await page.locator('#hpl-next-top').isDisabled() && await page.locator('#hpl-next').isDisabled(), 'both material-step next controls must wait for a selection');
    await assertNoPrices(page, 'unselected material cards');
    await page.locator('#hpl-step-list [data-goto="2"]').click();
    await assertNoPrices(page, 'new dimensions step');
    await page.locator('#hpl-next-top').click();
    await chooseDecor(page, 'Тестовый дуб');
    assert((await page.locator('#hpl-material-list [aria-pressed="true"]').innerText()).includes('₽'), 'chosen material price is missing');
    const selectedGroup = await page.locator('#hpl-material-list [aria-pressed="true"]').getAttribute('data-option-group');
    for (const card of await page.locator('#hpl-material-list [aria-pressed="false"]').all()) {
      if (await card.getAttribute('data-option-group') !== selectedGroup) assert(!(await card.innerText()).includes('₽'), 'another decor reveals its price before selection');
    }
    assert.equal(await page.locator('#hpl-summary [data-price-kind="material"]').count(), 1);
    assert.equal(await page.locator('#hpl-summary [data-price-kind="processing"],#hpl-summary [data-price-kind="total"]').count(), 0);
    await assertUnconfirmed(page, 'chosen decor before Calculate');
    const legacyChoice = await page.evaluate(() => JSON.parse(localStorage.getItem('felice_hpl_inputs_v2_' + location.hostname + '_0')));
    assert.equal(legacyChoice.materialChosen,true,'an explicit decor click must be marked for future restores');
    delete legacyChoice.materialChosen;
    // Install the legacy snapshot in the next document: pagehide correctly
    // saves the live current state, so overwriting storage before reload alone
    // would not actually test migration from an old automatically chosen decor.
    await page.addInitScript(saved => {
      if (!sessionStorage.getItem('hpl_legacy_choice_migration_tested')) {
        sessionStorage.setItem('hpl_legacy_choice_migration_tested','1');
        localStorage.setItem('felice_hpl_inputs_v2_' + location.hostname + '_0',JSON.stringify(saved));
      }
    }, legacyChoice);
    await page.reload({waitUntil:'networkidle'});
    await assertNoPrices(page, 'legacy saved automatic decor');
    await page.locator('#hpl-step-list [data-goto="3"]').click();
    assert.equal(await page.locator('#hpl-material-list [aria-pressed="true"]').count(),0,'0.2.4 automatic selection was restored as an explicit customer choice');
    await assertNoPrices(page, 'legacy automatic decor requires a click');
    await chooseDecor(page, 'Тестовый дуб');
    // Prices must also disappear when returning to the earlier steps with a
    // selected decor; hiding only the initial default state is insufficient.
    await page.locator('#hpl-step-list [data-goto="1"]').click();
    await assertNoPrices(page, 'step one with a chosen decor');
    await page.locator('#hpl-next-top').click();
    await assertNoPrices(page, 'step two with a chosen decor');
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    await page.locator('.hpl-extra-works summary').click();
    assert(!(await page.locator('[data-step-panel="4"]').innerText()).includes('₽'), 'processing controls or expanded extras reveal rates');
    assert.equal(await page.locator('#hpl-next-top').innerText(), 'Рассчитать');
    assert.equal(await page.locator('#hpl-next').innerText(), 'Рассчитать');
    await page.locator('#hpl-op-hobCutouts').fill('1');
    await page.locator('[data-edges-all="clean"][data-edge-part-id="T1"]').click();
    await assertUnconfirmed(page, 'processing selection');
    assert.equal(requests, 0, 'editing previews must not fetch or approve a final quote');
    await calculateQuote(page);
    assert.equal(requests, 1, 'Calculate must refresh the catalog and processing rates');
    assert.equal(await quoteAmount('material'),10500,'Calculate used an old material price');
    assert.equal(await quoteAmount('processing'),9637.92,'Calculate used an old processing rate');
    assert.equal(await quoteAmount('total'),20137.92,'the final material/work split does not sum to the total');
    assert.equal(await page.locator('#hpl-result [data-action="print"]').count(), 1);
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    assert.equal(await page.locator('#hpl-summary [data-price-kind="processing"],#hpl-summary [data-price-kind="total"]').count(), 0, 'work totals leaked back onto the editing step');
    await page.locator('#hpl-op-hobCutouts').fill('2');
    await assertUnconfirmed(page, 'operation edit');
    await calculateQuote(page, '#hpl-next');
    await page.locator('#hpl-step-list [data-goto="2"]').click();
    await page.locator('#hpl-dim-a').fill('2480');
    await assertUnconfirmed(page, 'geometry edit');
    await assertNoPrices(page, 'edited dimensions step');
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    await calculateQuote(page);
    await page.locator('#hpl-step-list [data-goto="3"]').click();
    await page.locator('[data-step-panel="3"] [data-grain="free"]').click();
    await assertUnconfirmed(page, 'grain direction edit');
    assert(await page.locator('#hpl-next-top').isDisabled(), 'changing grain must require a concrete new purchase');
    await chooseDecor(page, 'Тестовый дуб');
    await page.locator('#hpl-next-top').click();
    await calculateQuote(page);
    await page.locator('#hpl-step-list [data-goto="3"]').click();
    await chooseDecor(page, 'Тестовый камень');
    await assertUnconfirmed(page, 'material edit');
    await page.locator('#hpl-next-top').click();
    await calculateQuote(page);
    const beforeReload = requests;
    await page.reload({waitUntil:'networkidle'});
    await assertUnconfirmed(page, 'restored inputs');
    await assertNoPrices(page, 'restored selected decor on step one');
    assert.equal(requests,beforeReload,'reload must not silently approve a quote');
    await page.locator('#hpl-next-top').click();
    assert.equal(await page.locator('#hpl-dim-a').inputValue(),'2480');
    await assertNoPrices(page, 'restored selected decor on step two');
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    assert.equal(await page.locator('#hpl-op-hobCutouts').inputValue(),'2');
    await calculateQuote(page);
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    mode = 'failure';
    await page.locator('#hpl-next-top').click();
    await page.locator('#hpl-catalog-notice').filter({hasText:'Не удалось проверить актуальные цены и наличие'}).waitFor({state:'visible'});
    await page.waitForFunction(() => !document.getElementById('hpl-next-top').disabled);
    await assertUnconfirmed(page, 'catalog fetch failure');
    assert(await page.locator('[data-step-panel="4"]').isVisible(), 'failed refresh opened the final result');
    // A response for inputs that changed in flight must not approve the new
    // values. Retrying explicitly after the response is safe and succeeds.
    mode = 'pending';
    const seen = new Promise(resolve => { pendingSeen = resolve; });
    await page.locator('#hpl-next-top').click();
    await seen;
    await page.locator('#hpl-op-hobCutouts').fill('3');
    releasePending(); releasePending = null;
    await page.locator('#hpl-catalog-notice').filter({hasText:'Параметры изменились'}).waitFor({state:'visible'});
    await page.waitForFunction(() => !document.getElementById('hpl-next-top').disabled);
    await assertUnconfirmed(page, 'input changed during catalog request');
    mode = 'fresh';
    await calculateQuote(page);
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    mode = 'sold-out';
    await page.locator('#hpl-next-top').click();
    await page.locator('[data-step-panel="3"]').waitFor({state:'visible'});
    await assertUnconfirmed(page, 'freshly sold-out material');
    assert.equal(await page.locator('#hpl-material-list [aria-pressed="true"]').count(),0,'sold-out material was kept as a purchasable quote');
    assert.deepEqual(errors,[]);
    console.log('PASS price visibility: no early totals/rates, explicit decor, guarded result/print, fresh rates and stock on Calculate, all input edits invalidate, reload does not restore approval, failed/late fetches cannot retain or create a final quote');
  } finally { if (releasePending) releasePending(); await context.close(); }
}

async function edgesAndPurchasesRegression(browser, address, dir) {
  const context = await browser.newContext({viewport:{width:1360,height:1000},reducedMotion:'reduce'});
  const page = await context.newPage(), errors = [];
  page.on('pageerror', error => errors.push(error.message));
  let currentCatalog = structuredClone(purchaseFixture), requests = 0;
  await page.route('**/hpl-test-purchases', route => { requests++; return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(currentCatalog)}); });
  const key = rows => JSON.stringify(rows.map(([id,count]) => [String(id),count]).sort((a,b) => a[0].localeCompare(b[0])));
  const card = (rows, order = false) => page.locator((order ? '#hpl-order-list' : '#hpl-material-list') + ' [data-purchase-key=\'' + key(rows) + '\']');
  const amount = async kind => Number((await page.locator('#hpl-result .hpl-result-totals [data-price-kind="' + kind + '"] strong').innerText()).replace(/[^\d,.-]/g,'').replace(',','.'));
  const edge = (part,side) => page.locator('[data-edge-part-id="' + part + '"][data-edge-side="' + side + '"]');
  const notice = 'Расчёт приблизительный. Пожалуйста, свяжитесь с нашими специалистами для уточнения стоимости, наличия материалов и деталей обработки.';
  const screenshots = [];
  try {
    await page.goto(address + '/purchases',{waitUntil:'networkidle'});
    await page.locator('[data-shape="custom"]').click();
    await page.locator('#hpl-part-T1-length').fill('2500');
    await page.locator('#hpl-part-T1-width').fill('600');
    await page.locator('[data-copy-part="T1"]').click();
    await page.locator('#hpl-next-top').click();
    await assertNoPrices(page, 'unselected compositions');
    assert.equal(await card([[401,2]]).count(),1,'two short sheets must be an explicit available composition');
    assert.equal(await card([[401,1],[402,1]]).count(),1,'mixed short and long sheets must be offered as a separate composition');
    assert.equal(await card([[403,1]]).count(),1,'one wide sheet must remain an available alternative');
    assert.equal(await card([[402,2]]).count(),0,'one long sheet in stock cannot fulfil a purchase of two');
    assert.equal(await card([[402,2]],true).count(),1,'a permitted missing long sheet must appear separately under order');
    assert.equal(await page.locator('[data-stock-product="404"]').count(),0,'zero stock without order permission must never be selectable');
    assert((await card([[402,2]],true).innerText()).replace(/\s/g,'').includes('нужно2,вналичии1,подзаказ1шт.'),'order card must show the exact shortage');
    const mixedId = await card([[401,1],[402,1]]).getAttribute('data-option-id');
    await card([[401,1],[402,1]]).click();
    screenshots.push(['PURCHASE_VARIANTS_DESKTOP',await page.locator('#hpl-material-list').screenshot({path:path.join(dir,'purchase-variants-desktop.jpg'),type:'jpeg',quality:65})]);
    await page.locator('#hpl-next-top').click();
    assert.equal(await page.locator('#hpl-edge-controls [data-edge-side]').count(),8,'each of two parts needs its own four side controls');
    assert.equal(await page.locator('#hpl-edge-controls [data-edge-side][aria-pressed="true"]').count(),0,'new parts must start with rough cuts, not an automatic clean perimeter');
    assert.equal(await page.locator('#hpl-edge-controls svg').count(),1);
    assert.equal(await page.locator('[data-plan-part]').count(),2);
    const planSide = page.locator('[data-plan-part="T2"] [data-plan-side="bottom"]');
    await planSide.dispatchEvent('click');
    assert.equal(await edge('T2','bottom').getAttribute('aria-pressed'),'true');
    await edge('T2','bottom').click();
    assert.equal(await planSide.getAttribute('aria-pressed'),'false');
    await edge('T1','top').focus(); await page.keyboard.press('Enter');
    assert.equal(await edge('T1','top').getAttribute('aria-pressed'),'true','Enter must select an individual edge');
    assert((await edge('T1','top').getAttribute('aria-label')).includes('2\u00a0504') || (await edge('T1','top').getAttribute('aria-label')).includes('2504'),'edge labels must include allowance length');
    await edge('T1','right').focus(); await page.keyboard.press('Space');
    assert.equal(await edge('T1','right').getAttribute('aria-pressed'),'true','Space must select an edge');
    await page.keyboard.press('Space');
    assert.equal(await edge('T1','right').getAttribute('aria-pressed'),'false','Space must return an edge to rough');
    assert.equal(await edge('T2','top').getAttribute('aria-pressed'),'false','a side edit must not change another part');
    assert(!(await page.locator('[data-step-panel="4"]').innerText()).includes('₽'),'edge selection must not reveal processing or hardware prices');
    screenshots.push(['EDGES_DESKTOP',await page.locator('#hpl-edge-controls').screenshot({path:path.join(dir,'edges-desktop.jpg'),type:'jpeg',quality:65})]);
    await page.setViewportSize({width:390,height:844});
    await assertNoOverflow(page,'edge controls at 390px');
    screenshots.push(['EDGES_MOBILE',await page.locator('#hpl-edge-controls').screenshot({path:path.join(dir,'edges-mobile.jpg'),type:'jpeg',quality:65})]);
    await page.setViewportSize({width:320,height:780}); await assertNoOverflow(page,'edge controls at 320px');
    await page.setViewportSize({width:1360,height:1000});
    await calculateQuote(page);
    assert.equal(requests,1);
    assert.equal(await page.locator('#hpl-material-list [aria-pressed="true"]').getAttribute('data-option-id'),mixedId,'Calculate silently substituted the cheaper two-short-sheet composition');
    assert.equal(await amount('material'),24000);
    assert.equal(await amount('processing'),5631.76,'one 2504 mm clean side and all other rough sides must be billed exactly once');
    assert.equal(await amount('accessories'),0,'zero joins must add zero tie packs');
    assert.equal(await amount('total'),29631.76,'material + mixed edge processing + hardware must add up');
    assert.equal(await page.locator('#hpl-edge-details [data-edge-detail][data-edge-finish="clean"]').count(),1,'result must describe the one chosen clean side');
    assert.equal(await page.locator('#hpl-edge-details [data-edge-detail][data-edge-finish="rough"]').count(),7,'result must describe all seven rough sides');
    assert.equal(await page.locator('#hpl-estimate-notice > p').first().innerText(),notice);
    assert.equal(await page.locator('#hpl-estimate-notice a').getAttribute('href'),'tel:+73472927880');
    for (const [joints,packs,processing,total] of [[1,2,8431.76,34751.76],[2,3,11231.76,38211.76]]) {
      await page.locator('#hpl-step-list [data-goto="4"]').click();
      await page.locator('#hpl-joint-count').fill(String(joints));
      await page.locator('#hpl-joint-count').blur();
      currentCatalog = {...currentCatalog,products:currentCatalog.products.map(product => product.id === 402 ? {...product,price:15000} : product)};
      await calculateQuote(page);
      assert.equal(await page.locator('#hpl-material-list [aria-pressed="true"]').getAttribute('data-option-id'),mixedId,'price update changed or replaced an explicit purchase ID');
      assert.equal(await amount('material'),25000,'material price must refresh without replacing its composition');
      assert.equal(await amount('processing'),processing,'joint processing must be separate from ties');
      assert.equal(await amount('accessories'),packs * 660,'tie packs for ' + joints + ' join(s) are wrong');
      assert.equal(await amount('total'),total,'tie packs are not included exactly once');
      assert.equal(await page.locator('#hpl-accessories tbody tr').count(),1,'ties must have a separate transparent bill line');
      const cells = await page.locator('#hpl-accessories tbody tr td').allTextContents();
      assert.equal(cells[1].replace(/\s/g,''),packs+'уп.');
      assert.equal(cells[2].replace(/\s/g,''),'660,00₽');
    }
    await page.locator('[data-step-panel="5"]').scrollIntoViewIfNeeded();
    screenshots.push(['EDGES_RESULT_DESKTOP',await page.screenshot({path:path.join(dir,'edges-result-desktop.jpg'),type:'jpeg',quality:65})]);
    await page.setViewportSize({width:390,height:844}); await assertNoOverflow(page,'result with edge table and four totals at 390px');
    screenshots.push(['EDGES_RESULT_MOBILE',await page.screenshot({path:path.join(dir,'edges-result-mobile.jpg'),type:'jpeg',quality:65})]);
    await page.setViewportSize({width:1360,height:1000});
    await page.evaluate(() => {window.hplTestPrintCalls=0;window.print=()=>{window.hplTestPrintCalls++;};});
    await page.locator('#hpl-result [data-action="print"]').click();
    await page.waitForFunction(()=>window.hplTestPrintCalls===1);
    assert.equal(await page.locator('#felice-hpl-printout #hpl-estimate-notice-print > p').first().innerText(),notice,'approximate estimate note must print');
    assert.equal(await page.locator('#felice-hpl-printout [data-edge-detail][data-edge-finish="clean"]').count(),1,'print lost the chosen edge');
    assert.equal(await page.locator('#felice-hpl-printout #hpl-accessories-print tbody tr').count(),1,'print lost the tie pack bill');
    assert.equal(await page.locator('#felice-hpl-printout [data-price-kind="accessories"] strong').innerText(),await page.locator('#hpl-result .hpl-result-totals [data-price-kind="accessories"] strong').innerText(),'printed hardware total differs from screen');
    assert.equal(await page.locator('#felice-hpl-printout .hpl-print-telephone').innerText(),fixture.branding.telephone);
    await page.emulateMedia({media:'print'});
    await page.pdf({path:path.join(dir,'mixed-edges-two-joins.pdf'),format:'A4',printBackground:false,preferCSSPageSize:true,displayHeaderFooter:false});
    await page.emulateMedia({media:null}); await page.evaluate(()=>window.dispatchEvent(new Event('afterprint')));
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    assert.equal(await page.locator('#hpl-joint-count').getAttribute('max'),'2');
    await page.locator('#hpl-joint-count').fill('3'); await page.locator('#hpl-next-top').click();
    await assertUnconfirmed(page,'three joints are not approved by the customer');
    assert(await page.locator('[data-step-panel="4"]').isVisible(),'unsupported joint count must remain editable');
    assert((await page.locator('#hpl-work-errors').innerText()).includes('от 0 до 2'));
    await page.locator('#hpl-joint-count').fill('0');
    await page.locator('#hpl-step-list [data-goto="3"]').click();
    await card([[401,2]]).click(); await page.locator('#hpl-next-top').click();
    const previousRequests = requests;
    currentCatalog = {...currentCatalog,products:currentCatalog.products.map(product => product.id === 401 ? {...product,quantity:1} : product)};
    await page.locator('#hpl-next-top').click();
    await page.locator('[data-step-panel="3"]').waitFor({state:'visible'});
    assert.equal(requests,previousRequests+1,'Calculate must check available quantities again');
    await assertUnconfirmed(page,'one remaining sheet cannot satisfy a selected purchase of two');
    assert.equal(await page.locator('#hpl-material-list [aria-pressed="true"],#hpl-order-list [aria-pressed="true"]').count(),0,'insufficient stock must not silently become a preorder or another composition');
    assert.equal(await card([[401,2]]).count(),0);
    assert.equal(await card([[401,2]],true).count(),1);
    assert.equal(await card([[401,1],[402,1]]).count(),1,'a still-feasible mixed composition must remain available for explicit choice');
    assert((await card([[401,2]],true).innerText()).replace(/\s/g,'').includes('нужно2,вналичии1,подзаказ1шт.'));
    await card([[401,2]],true).click(); await page.locator('#hpl-next-top').click(); await calculateQuote(page);
    assert.equal(await page.locator('#hpl-result [data-result-availability="order"]').innerText(),'Под заказ');
    assert((await page.locator('#hpl-result [data-purchase-stock="401"]').innerText()).includes('Под заказ 1 шт.'));
    assert.equal(await amount('material'),20000);
    await page.locator('#hpl-result [data-action="print"]').click(); await page.waitForFunction(()=>window.hplTestPrintCalls===2);
    assert.equal(await page.locator('#felice-hpl-printout [data-result-availability="order"]').innerText(),'Под заказ','printed preorder must keep its status');
    assert((await page.locator('#felice-hpl-printout [data-purchase-stock="401"]').innerText()).includes('Под заказ 1 шт.'),'printed preorder must keep its shortage');
    await page.evaluate(()=>window.dispatchEvent(new Event('afterprint')));
    assert.deepEqual(errors,[]);
    console.log('PASS individual edges and keyboard controls, allowance/kopeck billing, 0/1/2 joint packs, >2 blocked, composition variants, exact ID preserved on fresh prices, stock quantity recheck, separate explicit preorder and printed shortage, notice and hardware totals');
    if (process.env.HPL_PRINT_SCREENSHOTS === '1') for (const [name,data] of screenshots) console.log('HPL_SCREENSHOT_' + name + '_BASE64=' + data.toString('base64'));
  } finally { await context.close(); }
}

async function failedImageRegression(browser, address) {
  const context = await browser.newContext({viewport:{width:1360,height:1000},reducedMotion:'reduce'}), page = await context.newPage();
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  let failedImages = 0;
  page.on('response', response => { if (response.url().endsWith('/hpl-missing-product-image.jpg') && response.status() === 404) failedImages++; });
  try {
    await page.goto(address + '/failed-images',{waitUntil:'networkidle'});
    await page.locator('#hpl-step-list [data-goto="3"]').click();
    await page.locator('#hpl-material-list .hpl-decor-image').first().scrollIntoViewIfNeeded();
    await page.locator('#hpl-material-list .hpl-decor-image').first().filter({hasText:'Фото не добавлено'}).waitFor({state:'visible'});
    assert(failedImages > 0,'the regression must exercise an actual failed image response');
    await chooseDecor(page);
    await page.locator('#hpl-next-top').click();
    await calculateQuote(page);
    assert(await page.locator('#hpl-result .hpl-result-totals').isVisible(),'missing original/cache image must not block an estimate');
    await page.locator('#hpl-selected-material .hpl-result-image').filter({hasText:'Фото не добавлено'}).waitFor({state:'visible'});
    assert.deepEqual(errors,[],'image fallback caused a JavaScript failure');
    console.log('PASS unavailable product image: real HTTP404 becomes a placeholder, material remains selectable and Calculate still returns a confirmed estimate');
  } finally { await context.close(); }
}

async function legacyEdgesMigrationRegression(browser, address) {
  const context = await browser.newContext({viewport:{width:1360,height:1000},reducedMotion:'reduce'}), page = await context.newPage();
  try {
    await page.addInitScript(() => {
      const key = 'felice_hpl_inputs_v2_' + location.hostname + '_0';
      if (!localStorage.getItem(key)) localStorage.setItem(key,JSON.stringify({schema:2,shape:'custom',finish:'clean',grainMode:'free',customJointCount:'3',customParts:[{id:'T1',length:'1200',width:'600',angle:0}]}));
    });
    await page.goto(address,{waitUntil:'networkidle'});
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    assert(await page.locator('[data-step-panel="4"]').isVisible(),'a saved unsupported joint count must remain accessible for correction');
    assert.equal(await page.locator('#hpl-joint-count').inputValue(),'3','migration must not silently clamp a saved joint count');
    assert(await page.locator('#hpl-edge-migration').isVisible(),'old automatic finish requires a visible migration explanation');
    assert.equal(await page.locator('#hpl-edge-controls [data-edge-side][aria-pressed="true"]').count(),0,'legacy global clean must not survive as four hidden clean sides');
    await page.locator('#hpl-next-top').click(); await assertUnconfirmed(page,'saved unsupported joint count');
    await page.locator('#hpl-joint-count').fill('0');
    await page.locator('#hpl-step-list [data-goto="3"]').click(); await chooseDecor(page);
    await page.locator('#hpl-next-top').click();
    await page.locator('[data-edge-part-id="T1"][data-edge-side="top"]').click();
    await page.locator('#hpl-step-list [data-goto="2"]').click();
    await page.locator('[data-copy-part="T1"]').click();
    await page.locator('#hpl-step-list [data-goto="3"]').click(); await chooseDecor(page);
    await page.locator('#hpl-next-top').click();
    assert.equal(await page.locator('[data-edge-part-id="T2"][data-edge-side="top"]').getAttribute('aria-pressed'),'true','copied part must inherit its explicit sides');
    await page.locator('[data-edge-part-id="T2"][data-edge-side="top"]').click();
    assert.equal(await page.locator('[data-edge-part-id="T1"][data-edge-side="top"]').getAttribute('aria-pressed'),'true','copy must own an independent edge map');
    assert.equal(await page.locator('[data-edge-part-id="T2"][data-edge-side="top"]').getAttribute('aria-pressed'),'false');
    await calculateQuote(page);
    console.log('PASS saved >2 joint count can be corrected without clamping, legacy automatic clean becomes explicit rough, copied parts keep independent edge selections');
  } finally { await context.close(); }
}

function verifyBrandedPdf(pdfPath) {
  const info = cp.execFileSync('pdfinfo',[pdfPath],{encoding:'utf8'});
  const pageCount = Number(/^Pages:\s+(\d+)/m.exec(info)[1]);
  // Produce reviewable pages before assertions so a failed print check keeps
  // the evidence needed to distinguish clipping from missing image content.
  cp.execFileSync('pdftoppm',['-f','1','-l','1','-singlefile','-scale-to','1300','-png',pdfPath,path.join(path.dirname(pdfPath),'print-first-page')]);
  cp.execFileSync('pdftoppm',['-f',String(pageCount),'-l',String(pageCount),'-singlefile','-scale-to','1300','-png',pdfPath,path.join(path.dirname(pdfPath),'print-last-page')]);
  assert(pageCount >= 3,'multipage regression must produce at least three real estimate pages');
  const textPages = cp.execFileSync('pdftotext',['-layout',pdfPath,'-'],{encoding:'utf8'}).split('\f').filter(text => text.trim());
  const bbox = cp.execFileSync('pdftotext',['-bbox',pdfPath,'-'],{encoding:'utf8'});
  const bboxPages = Array.from(bbox.matchAll(/<page\b[^>]*>([\s\S]*?)<\/page>/g));
  const rasterFailures = [];
  assert.equal(textPages.length,pageCount);
  for (const [index,text] of textPages.entries()) {
    assert.equal((text.match(/292-78-80/g) || []).length,1,'company phone must appear once on page ' + (index + 1));
    assert(!text.includes('Другие варианты для ваших размеров'),'recommendations must not contaminate the printed selected estimate');
    assert(!/FELICE\s*·\s*(?:КОМПАКТ-ПЛИТА\s*)?HPL\s*12\s*ММ/i.test(text), 'removed strapline remains on printed page ' + (index + 1));
    const ppm = cp.execFileSync('pdftoppm',['-f',String(index+1),'-l',String(index+1),'-r','36','-singlefile',pdfPath]);
    const header = /^P6\s+(\d+)\s+(\d+)\s+255\s/.exec(ppm.subarray(0,100).toString('ascii'));
    assert(header,'cannot decode the rasterized PDF header');
    const width=Number(header[1]),height=Number(header[2]),offset=header[0].length;
    let logoRed=0,navyPad=0;
    const redAll={count:0,minX:width,minY:height,maxX:-1,maxY:-1},navyTop={count:0,minX:width,minY:height,maxX:-1,maxY:-1};
    const add=(box,x,y)=>{box.count++;box.minX=Math.min(box.minX,x);box.minY=Math.min(box.minY,y);box.maxX=Math.max(box.maxX,x);box.maxY=Math.max(box.maxY,y);};
    for (let y=0;y<height;y++) for (let x=0;x<width;x++) {
      const at=offset+(y*width+x)*3, red=ppm[at],green=ppm[at+1],blue=ppm[at+2];
      const isRed=red>180 && red<240 && green>20 && green<90 && blue>30 && blue<110;
      const isNavy=red>=40 && red<=50 && green>=55 && green<=70 && blue>=70 && blue<=90;
      if (isRed) add(redAll,x,y);
      if (isNavy && y<85) add(navyTop,x,y);
      if (y>=5 && y<43 && x>=10 && x<120) {if(isRed) logoRed++;if(isNavy) navyPad++;}
    }
    const phoneWords=bboxPages[index] ? Array.from(bboxPages[index][1].matchAll(/<word\b([^>]*)>([^<]*292-78-80[^<]*)<\/word>/g)).map(match=>({attributes:match[1],text:match[2]})) : [];
    console.log('HPL_PRINT_PAGE_DIAGNOSTICS='+JSON.stringify({page:index+1,width,height,ppmOffset:offset,logoRed,navyPad,redAll,navyTop,phoneWords}));
    if (!(logoRed>25)) rasterFailures.push('loaded fixture logo image is missing from the header of PDF page ' + (index+1));
    if (!(navyPad>200)) rasterFailures.push('dark pad behind the white logo must print with background graphics disabled on page ' + (index+1));
  }
  assert.deepEqual(rasterFailures,[],'PDF logo/pad raster checks failed');
  const pages = Array.from(bbox.matchAll(/<page\b[^>]*>([\s\S]*?)<\/page>/g));
  assert.equal(pages.length,pageCount);
  for (const [index,page] of pages.entries()) {
    const words=Array.from(page[1].matchAll(/<word\b[^>]*yMin="([\d.]+)"[^>]*yMax="([\d.]+)"[^>]*>([\s\S]*?)<\/word>/g));
    const phone=words.find(word=>word[3].includes('292-78-80'));
    assert(phone && Number(phone[2])<85,'phone must remain in the reserved header margin on page ' + (index+1));
    const body=words.filter(word=>!/^FELICE-TEST-LOGO$|^\+7$|^\(347\)$|^292-78-80$|^felice\.ru$/.test(word[3]));
    assert(body.length && body.every(word=>Number(word[1])>=85),'body text overlaps the repeating header on page ' + (index+1));
  }
  assert.equal(textPages.join('\n').split('Ваши размеры').length-1,1,'body dimensions must be printed once, not repeated with the header');
  assert.equal(textPages.join(' ').replace(/\s+/g,' ').split('Расчёт приблизительный.').length-1,1,'approximate estimate note must appear once in the printed body');
  return pageCount;
}

function logPrintScreenshots(dir) {
  for (const [file,label] of [['print-first-page.png','HPL_SCREENSHOT_PRINT_FIRST_PAGE_BASE64'],['print-last-page.png','HPL_SCREENSHOT_PRINT_LAST_PAGE_BASE64']]) {
    const filename=path.join(dir,file);
    if(fs.existsSync(filename)) console.log(label+'='+fs.readFileSync(filename).toString('base64'));
  }
}

async function printRegression(browser,address,dir) {
  const context=await browser.newContext({viewport:{width:1360,height:1000},reducedMotion:'reduce'});
  const page=await context.newPage();
  try {
    await page.addInitScript(() => {
      localStorage.setItem('felice_hpl_inputs_v2_'+location.hostname+'_0',JSON.stringify({schema:2,shape:'custom',grainMode:'free',customParts:Array.from({length:20},(_,i)=>({id:'T'+(i+1),length:'1000',width:'600',angle:0}))}));
    });
    await page.goto(address,{waitUntil:'networkidle'});
    await page.locator('#hpl-step-list [data-goto="3"]').click();
    await chooseDecor(page);
    await page.locator('#hpl-next-top').click();
    await calculateQuote(page);
    assert.equal(await page.locator('#hpl-entered-dimensions tbody tr').count(),20);
    await page.evaluate(() => {window.hplTestPrintCalls=0;window.print=()=>{window.hplTestPrintCalls++;};});
    await page.locator('#hpl-result [data-action="print"]').click();
    await page.waitForFunction(()=>window.hplTestPrintCalls===1);
    assert(await page.locator('#felice-hpl-printout .hpl-print-logo').evaluate(img=>img.complete&&img.naturalWidth>0),'print must wait for the real logo image');
    assert.equal(await page.locator('#felice-hpl-printout #hpl-alternatives-print').count(),0);
    const pdfPath=path.join(dir,'branded-multipage-estimate.pdf');
    await page.emulateMedia({media:'print'});
    console.log('HPL_PRINT_DOM_DIAGNOSTICS='+JSON.stringify(await page.evaluate(()=>{
      const selectors=['#felice-hpl-printout','.hpl-print-header','.hpl-print-logo','.hpl-print-contacts'];
      return selectors.map(selector=>{
        const node=document.querySelector(selector),rect=node.getBoundingClientRect(),css=getComputedStyle(node);
        return {selector,rect:{x:rect.x,y:rect.y,width:rect.width,height:rect.height},display:css.display,visibility:css.visibility,position:css.position,backgroundColor:css.backgroundColor,printColorAdjust:css.getPropertyValue('print-color-adjust'),objectFit:css.objectFit,padding:css.padding,naturalWidth:node.naturalWidth,currentSrc:node.currentSrc};
      });
    })));
    await page.pdf({path:pdfPath,format:'A4',printBackground:false,preferCSSPageSize:true,displayHeaderFooter:false});
    let pages;
    try { pages=verifyBrandedPdf(pdfPath); }
    catch(error) {logPrintScreenshots(dir);throw error;}
    await page.emulateMedia({media:null});
    await page.evaluate(()=>window.dispatchEvent(new Event('afterprint')));
    assert.equal(await page.locator('#felice-hpl-printout').count(),0,'PDF/cancel must clear the print copy');
    assert(await page.locator('#hpl-result .hpl-result-totals').isVisible(),'print cleanup must preserve the screen estimate');
    console.log('PASS branded PDF: '+pages+' pages, loaded logo pixels and phone on every page, reserved header margin without overlap, one body estimate and no recommendation prices');
    if (process.env.HPL_PRINT_SCREENSHOTS === '1') {
      logPrintScreenshots(dir);
    }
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
    await slowCategoryRegression(browser,address,dir);
    await page.goto(address, {waitUntil:'networkidle'});
    await page.locator('#hpl-next').waitFor({state:'visible'});
    await page.locator('#hpl-next').click();
    await page.locator('#hpl-dim-a').fill('2000');
    await page.locator('#hpl-dim-depthA').fill('600');
    await page.locator('#hpl-dim-depthA').blur();
    await page.locator('#hpl-next').click();
    await page.locator('[data-step-panel="3"] [data-grain="free"]').click();
    await chooseDecor(page);
    await page.locator('#hpl-next').click();
    await page.locator('[data-step-panel="4"] [data-edges-all="clean"][data-edge-part-id="T1"]').click();
    await calculateQuote(page, '#hpl-next');
    await page.locator('[data-step-panel="5"]').waitFor({state:'visible'});
    await page.locator('#hpl-result .hpl-result-totals').waitFor({state:'visible', timeout:20000});
    const resultText = (await page.locator('[data-step-panel="5"]').innerText()).replace(/\s/g, '');
    assert(resultText.includes('5320,32') || resultText.includes('5320.32'), 'finished 2000×600 clean work must cost 5320.32 based on blank perimeter');
    assert(await page.locator('[data-step-panel="5"] svg').count() > 0, 'no rendered layout');
    assert.equal(await page.locator('[data-step-panel="5"] input[type="tel"]').count(), 0, 'unexpected contact gate');
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    for (const id of ['sinkCutouts', 'sinkGlue', 'hobCutouts', 'hobGrooves']) await page.locator('#hpl-op-' + id).fill('1');
    await page.locator('[data-add-hole="tap"]').click();
    await page.locator('[data-add-hole="dispenser"]').click();
    await page.locator('#hpl-hole-H1-diameter').fill('11');
    await page.locator('#hpl-next').click();
    assert(await page.locator('[data-step-panel="4"]').isVisible(), 'unsupported hole tariff must stop full quote');
    assert((await page.locator('#hpl-work-errors').innerText()).includes('нет тарифа'));
    await page.locator('#hpl-hole-H1-diameter').fill('35');
    await calculateQuote(page, '#hpl-next');
    const serviceText = (await page.locator('#hpl-result').innerText()).replace(/\s/g, '');
    assert(serviceText.includes('18980,32') || serviceText.includes('18980.32'), 'sink + glue + hob cutout + hob groove + two holes must be billed separately once');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2), false, 'desktop horizontal overflow');
    await page.locator('[data-step-panel="5"]').scrollIntoViewIfNeeded();
    const desktop = await page.screenshot({path:path.join(dir,'desktop.jpg'), type:'jpeg', quality:55});
    await page.setViewportSize({width:390,height:844});
    await page.reload({waitUntil:'networkidle'});
    await assertUnconfirmed(page, 'mobile reload');
    await assertNoPrices(page, 'restored dimensions on step one');
    await page.locator('#hpl-step-list [data-goto="4"]').click();
    await calculateQuote(page);
    await page.locator('#hpl-result .hpl-result-totals').waitFor({state:'visible', timeout:20000});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2), false, 'mobile horizontal overflow');
    const mobile = await page.screenshot({path:path.join(dir,'mobile.jpg'), type:'jpeg', quality:55});
    await page.goto(address + '/empty', {waitUntil:'networkidle'});
    await page.locator('#hpl-catalog-availability').waitFor({state:'visible'});
    const emptyText = await page.locator('#felice-hpl').innerText();
    assert(emptyText.includes('Нет доступных материалов для расчёта'), 'empty catalog explanation must be visible from the first step');
    assert(!/Итого\s*0[,.]00/.test(emptyText), 'empty catalog must not quote free countertop');
    assert.equal(await page.locator('#hpl-summary .hpl-summary-total').count(), 0, 'empty catalogue must not display a total');
    await assertUnconfirmed(page, 'empty catalogue');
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
    assert.equal(await page.locator('#hpl-summary .hpl-summary-total').count(), 0);
    await assertNoPrices(page, 'empty catalogue after refresh');
    assert.deepEqual(errors, [], 'browser JavaScript errors');
    console.log('PASS desktop/mobile quiz, blank perimeter price, sink/hob/tap/dispenser wiring, unsupported hole tariff, SVG, persistence, no contact gate, visible empty-catalog reason, empty catalogue refresh, no overflow, no JS errors');
    await priceVisibilityRegression(browser,address);
    await separateDepthRegression(browser,address);
    await alternativesRegression(browser,address);
    await edgesAndPurchasesRegression(browser,address,dir);
    await legacyEdgesMigrationRegression(browser,address);
    await failedImageRegression(browser,address);
    await printRegression(browser,address,dir);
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
