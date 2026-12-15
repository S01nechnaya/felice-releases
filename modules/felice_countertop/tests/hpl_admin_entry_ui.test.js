'use strict';
// Real CE installer Twig, its pinned jQuery/Bootstrap/CSS and the production PHP
// bridge. Only the admin shell, labels and HTTP upload response are fixtures.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const cp = require('node:child_process');
const root = path.resolve(__dirname, '..');
const ce = path.join(__dirname, 'fixtures', 'occlub3');
const moduleTwig = fs.readFileSync(path.join(root, 'upload/admin/view/template/extension/module/felice_countertop.twig'), 'utf8');
const version = /const VERSION = '([0-9.]+)'/.exec(fs.readFileSync(path.join(root, 'upload/system/library/felice_countertop/config.php'), 'utf8'))[1];
const escape = value => String(value == null ? '' : value).replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[char]));

// Like hpl_ui.test.js, fail on unsupported Twig syntax. The small extension for
// loops lets us render the actual admin templates instead of a second UI copy.
function renderTwig(source, data) {
  const tokens = source.split(/({{[\s\S]*?}}|{%[\s\S]*?%}|{#[\s\S]*?#})/).filter(Boolean);
  let cursor = 0;
  const command = token => token.startsWith('{%') ? token.slice(2, -2).trim() : '';
  function parse(stops = []) {
    const nodes = [];
    while (cursor < tokens.length) {
      const token = tokens[cursor], block = command(token), verb = block.split(' ')[0];
      if (stops.includes(verb)) break;
      cursor++;
      if (token.startsWith('{#')) continue;
      if (verb === 'if') {
        const branches = [{test:block.slice(3), nodes:parse(['elseif', 'else', 'endif'])}];
        while (command(tokens[cursor] || '').startsWith('elseif ')) {
          const test = command(tokens[cursor++]).slice(7);
          branches.push({test, nodes:parse(['elseif', 'else', 'endif'])});
        }
        if (command(tokens[cursor] || '') === 'else') { cursor++; branches.push({test:null, nodes:parse(['endif'])}); }
        assert.equal(command(tokens[cursor++] || ''), 'endif', 'unclosed real Twig condition');
        nodes.push({kind:'if', branches});
      } else if (verb === 'for') {
        const loop = /^for\s+(\w+)\s+in\s+([\w.]+)$/.exec(block);
        assert(loop, 'unsupported real Twig loop: ' + block);
        const children = parse(['endfor']);
        assert.equal(command(tokens[cursor++] || ''), 'endfor', 'unclosed real Twig loop');
        nodes.push({kind:'for', name:loop[1], list:loop[2], children});
      } else if (block) assert.fail('unsupported real Twig block: ' + block);
      else nodes.push({kind:token.startsWith('{{') ? 'value' : 'text', value:token.startsWith('{{') ? token.slice(2, -2).trim() : token});
    }
    return nodes;
  }
  const tree = parse();
  assert.equal(cursor, tokens.length);
  function lookup(expression, values) {
    if (/^(['"])[\s\S]*\1$/.test(expression)) return expression.slice(1, -1);
    if (expression === 'true') return true;
    if (expression === 'false') return false;
    if (expression === 'null') return null;
    assert(/^[a-zA-Z_]\w*(?:\.\w+)*$/.test(expression), 'unsupported Twig value: ' + expression);
    const names = expression.split('.');
    assert(Object.prototype.hasOwnProperty.call(values, names[0]), 'missing real Twig fixture value: ' + expression);
    return names.reduce((value, name) => value == null ? undefined : value[name], values);
  }
  function splitTop(expression, operator) {
    let depth = 0, quote = '', start = 0;
    const parts = [];
    for (let i = 0; i < expression.length; i++) {
      const char = expression[i];
      if (quote) { if (char === quote && expression[i - 1] !== '\\') quote = ''; continue; }
      if (char === "'" || char === '"') quote = char;
      else if (char === '(') depth++;
      else if (char === ')') depth--;
      else if (!depth && expression.startsWith(operator, i)) { parts.push(expression.slice(start, i)); start = i + operator.length; i = start - 1; }
    }
    parts.push(expression.slice(start));
    return parts;
  }
  function truth(expression, values) {
    expression = expression.trim();
    const or = splitTop(expression, ' or '); if (or.length > 1) return or.some(part => truth(part, values));
    const and = splitTop(expression, ' and '); if (and.length > 1) return and.every(part => truth(part, values));
    if (expression.startsWith('not ')) return !truth(expression.slice(4), values);
    if (expression.startsWith('(') && expression.endsWith(')')) return truth(expression.slice(1, -1), values);
    const comparison = /^([\w.]+)\s*(==|!=|is same as)\s*\(?(.+?)\)?$/.exec(expression);
    if (comparison) {
      const equal = lookup(comparison[1], values) === lookup(comparison[3], values);
      return comparison[2] === '!=' ? !equal : equal;
    }
    const value = lookup(expression, values);
    return Array.isArray(value) ? value.length > 0 : Boolean(value);
  }
  function render(nodes, values) {
    return nodes.map(node => {
      if (node.kind === 'text') return node.value;
      if (node.kind === 'if') {
        const branch = node.branches.find(item => item.test === null || truth(item.test, values));
        return branch ? render(branch.nodes, values) : '';
      }
      if (node.kind === 'for') return (lookup(node.list, values) || []).map((value, index) => render(node.children, {...values, [node.name]:value, loop:{index0:index}})).join('');
      const [name, ...filters] = node.value.split('|').map(value => value.trim());
      let value = lookup(name, values);
      for (const filter of filters) { assert(['e', 'escape', 'raw'].includes(filter), 'unsupported Twig filter: ' + filter); if (filter !== 'raw') value = escape(value); }
      return value == null ? '' : String(value);
    }).join('');
  }
  return render(tree, data);
}

function shell() {
  return '<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Isolated HPL admin regression</title>' +
    '<link rel="stylesheet" href="/fixture/bootstrap.css"><link rel="stylesheet" href="/fixture/stylesheet.css">' +
    '<script src="/fixture/jquery-2.1.1.min.js"></script><script src="/fixture/bootstrap.min.js"></script>' +
    '</head><body><div id="container"><header id="header" class="navbar navbar-static-top"><div class="container-fluid"><span class="navbar-brand">OpenCart · изолированный тест</span></div></header>';
}
function commonValues(token) {
  return {header:shell(), footer:'</div></body></html>', column_left:'<nav id="column-left"><div id="navigation">Панель администратора</div></nav>',
    user_token:token, breadcrumbs:[{href:'index.php?route=common/dashboard&user_token=' + token, text:'Главная'}]};
}
function installerHtml(twig, token) {
  return renderTwig(twig, {...commonValues(token), heading_title:'Установка дополнений', text_upload:'Загрузка расширения',
    help_upload:'Загрузите файл расширения .ocmod.zip', entry_upload:'Загрузить файл', button_upload:'Загрузить',
    text_loading:'Загрузка…', text_progress:'Процесс установки', entry_progress:'Прогресс', text_history:'История установки'});
}
function moduleHtml(token, feedback = '') {
  const url = 'index.php?route=extension/module/felice_countertop&user_token=' + token;
  return renderTwig(moduleTwig, {...commonValues(token), heading_title:'Феличе — калькулятор HPL', version, category_url:'', editor_url:'/calculator', cancel:'/modules',
    action:url, category_id:87, placement_valid:true, placement_message:'Выбрана категория «Компакт плита HPL» (ID 87).', status:true,
    rates:Array.from({length:15}, (_, index) => ({key:'rate' + index, label:'Тестовый тариф ' + (index + 1), value:310, unit:'₽/м'})), override_rows:[],
    check_url:url.replace('felice_countertop&', 'felice_countertop/checkUpdate&'), install_url:url.replace('felice_countertop&', 'felice_countertop/installUpdate&'),
    rollback_url:url.replace('felice_countertop&', 'felice_countertop/rollbackUpdate&'), update:null, backup:null,
    update_feedback:feedback === 'success' || feedback === 'error', success:feedback === 'success' ? 'Установлена актуальная или более новая версия.' : feedback === 'settings' ? 'Настройки HPL-калькулятора сохранены.' : '',
    error_warning:feedback === 'error' ? 'Не удалось получить каталог обновлений. Повторите проверку.' : '',
    bootstrap_json:JSON.stringify({searchUrl:'/search'})});
}

function renderedFixtures() {
  const json = cp.execFileSync(process.env.PHP_BIN || 'php', [path.join(__dirname, 'hpl_admin_entry_fixture.php')], {encoding:'utf8'});
  const fixture = JSON.parse(json);
  for (const name of ['enabled', 'denied', 'notInstalled', 'duplicate', 'expectedUrl', 'modulesUrl', 'token']) assert.equal(typeof fixture[name], 'string', 'PHP fixture is missing ' + name);
  const pages = Object.fromEntries(['enabled', 'denied', 'notInstalled', 'duplicate'].map(name => [name, installerHtml(fixture[name], fixture.token)]));
  const native = installerHtml(fs.readFileSync(path.join(ce, 'installer.twig'), 'utf8'), fixture.token);
  const nativeScript = native.match(/<script type="text\/javascript">[\s\S]*?<\/script>/)[0];
  for (const [name, html] of Object.entries(pages)) {
    assert.equal((html.match(/id="felice-hpl-github-entry"/g) || []).length, 1, name + ': duplicate bridge');
    assert.equal((html.match(/id="felice-hpl-github-update"/g) || []).length, 1, name + ': duplicate button');
    assert(html.includes(nativeScript), name + ': bridge changed the native installer JavaScript');
    assert(html.includes('id="button-upload"'), name + ': native upload button disappeared');
  }
  assert.equal(pages.enabled, pages.duplicate, 'injecting the bridge twice changed the page');
  for (const feedback of ['', 'success', 'error', 'settings']) {
    const html = moduleHtml(fixture.token, feedback);
    assert.equal((html.match(/id="felice-hpl-updates"/g) || []).length, 1, 'module updater anchor must be unique');
    assert(html.includes('Проверить обновления'), 'existing updater controls disappeared');
  }
  return {fixture, pages};
}

async function main() {
  const {fixture, pages} = renderedFixtures();
  if (process.env.HPL_UI_RENDER_ONLY === '1') { console.log('PASS real CE Twig + PHP bridge and module feedback render contract (browser checks not run)'); return; }
  let chromium;
  try { chromium = require('playwright-core').chromium; } catch (_) { chromium = require('playwright').chromium; }
  const uploads = [], pageErrors = [], serverErrors = [];
  const files = {'bootstrap.css':'text/css', 'stylesheet.css':'text/css', 'jquery-2.1.1.min.js':'application/javascript', 'bootstrap.min.js':'application/javascript'};
  const server = http.createServer((request, response) => {
    const url = new URL(request.url, 'http://localhost');
    const send = (body, type = 'text/html; charset=utf-8') => { response.writeHead(200, {'Content-Type':type}); response.end(body); };
    try {
      if (url.pathname.startsWith('/fixture/') && files[path.basename(url.pathname)]) { const name = path.basename(url.pathname); send(fs.readFileSync(path.join(ce, name)), files[name]); return; }
      if (url.pathname.endsWith('/view/javascript/felice_countertop_admin.js')) { send(fs.readFileSync(path.join(root, 'upload/admin/view/javascript/felice_countertop_admin.js')), 'application/javascript'); return; }
      if (url.pathname === '/favicon.ico') { response.writeHead(204); response.end(); return; }
      const route = url.searchParams.get('route');
      if (route === 'marketplace/installer/history') { send('<p id="fixture-native-history">История установки: тестовая запись</p>'); return; }
      if (route === 'marketplace/installer/upload') {
        let body = ''; request.on('data', chunk => { body += chunk.toString('latin1'); });
        request.on('end', () => { uploads.push({method:request.method, token:url.searchParams.get('user_token'), body}); send(JSON.stringify({text:'Штатная загрузка ZIP получила тестовый файл.'}), 'application/json'); }); return;
      }
      if (route === 'extension/module/felice_countertop') { send(moduleHtml(fixture.token, url.searchParams.get('fixture_result') || '')); return; }
      if (route === 'marketplace/installer') { const mode = url.searchParams.get('fixture_mode') || 'enabled'; assert(pages[mode], 'unknown fixture mode'); send(pages[mode]); return; }
      response.writeHead(404); response.end('Fixture route not found');
    } catch (error) { serverErrors.push(error.message); response.writeHead(500); response.end(error.message); }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const address = 'http://127.0.0.1:' + server.address().port;
  let browser;
  const dir = path.join(__dirname, 'tmp', 'admin-entry'); fs.mkdirSync(dir, {recursive:true});
  try {
    let executablePath = process.env.CHROME_BIN;
    if (!executablePath) {
      for (const command of ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser']) {
        try { executablePath = cp.execFileSync('which', [command], {encoding:'utf8', stdio:['ignore', 'pipe', 'ignore']}).trim(); if (executablePath) break; } catch (_) {}
      }
    }
    browser = await chromium.launch({headless:true, ...(executablePath ? {executablePath} : {}), args:['--no-sandbox']});
    const context = await browser.newContext({viewport:{width:1280, height:900}, reducedMotion:'reduce'});
    // Pinned styles import Google Fonts; the isolated regression needs no network.
    await context.route('**/*', route => new URL(route.request().url()).origin === address ? route.continue() : route.abort());
    const page = await context.newPage();
    page.on('pageerror', error => pageErrors.push(error.message));
    const installerUrl = mode => address + '/admin/index.php?route=marketplace/installer&user_token=' + fixture.token + '&fixture_mode=' + mode;
    const moduleUrl = new URL(fixture.expectedUrl, address + '/admin/index.php');
    assert.equal(moduleUrl.searchParams.get('user_token'), fixture.token, 'bridge lost the session token');
    assert.equal(moduleUrl.searchParams.get('route'), 'extension/module/felice_countertop');
    assert.equal(moduleUrl.hash, '#felice-hpl-updates', 'bridge lost the updater anchor');

    for (const width of [1280, 375]) {
      await page.setViewportSize({width, height:900});
      await page.goto(installerUrl('enabled'), {waitUntil:'networkidle'});
      const native = page.locator('#button-upload'), github = page.locator('#felice-hpl-github-update');
      assert(await native.isVisible() && await github.isVisible(), width + ': installer controls must be visible');
      assert.equal((await github.innerText()).trim(), 'Обновление через GitHub');
      assert.equal(new URL(await github.getAttribute('href'), page.url()).href, moduleUrl.href);
      const layout = await page.evaluate(() => {
        const upload = document.getElementById('button-upload'), entry = document.getElementById('felice-hpl-github-entry'), button = document.getElementById('felice-hpl-github-update');
        const rect = node => { const r = node.getBoundingClientRect(); return {x:r.x, y:r.y, width:r.width, height:r.height}; };
        return {upload:rect(upload), button:rect(button), adjacent:upload.nextElementSibling === entry, sameParent:upload.parentNode === entry.parentNode, scrollWidth:document.documentElement.scrollWidth, viewport:innerWidth};
      });
      assert(layout.adjacent && layout.sameParent, width + ': GitHub entry must be beside the actual upload control');
      assert(layout.scrollWidth <= layout.viewport + 2, width + ': entry causes horizontal overflow');
      if (width > 767) { assert(Math.abs(layout.button.y - layout.upload.y) < 3, 'desktop buttons are on different rows'); assert(layout.button.x >= layout.upload.x + layout.upload.width, 'desktop controls overlap'); }
      else { assert(layout.button.y >= layout.upload.y - 2 && layout.button.y <= layout.upload.y + layout.upload.height + 16, 'mobile button moved away from upload'); }
      assert(/калькулятора? столешниц HPL/i.test(await page.locator('#felice-hpl-github-help').innerText()));
      await page.screenshot({path:path.join(dir, width > 767 ? 'installer-desktop.png' : 'installer-mobile.png'), fullPage:true});
      const chooser = page.waitForEvent('filechooser');
      await native.click();
      await (await chooser).setFiles({name:'hpl-test.ocmod.zip', mimeType:'application/zip', buffer:Buffer.from('PK\u0005\u0006' + '\u0000'.repeat(18), 'binary')});
      await page.locator('#progress-text').filter({hasText:'Штатная загрузка ZIP получила тестовый файл.'}).waitFor();
      await page.waitForFunction(() => !document.getElementById('button-upload').disabled);
      assert(await native.isEnabled(), 'native upload stayed disabled after its request');
      assert.equal(await page.locator('#felice-hpl-github-update').count(), 1, 'native upload duplicated the entry');
      await github.click();
      await page.waitForURL(moduleUrl.href);
      const panelTop = await page.locator('#felice-hpl-updates').evaluate(node => node.getBoundingClientRect().top);
      assert(panelTop >= -2 && panelTop < 820, width + ': installer link did not open the updater section');
      const checkButton = await page.locator('#felice-hpl-updates button').first().boundingBox();
      assert(checkButton.y >= 0 && checkButton.y + checkButton.height <= 900, width + ': updater action is outside the viewport after following the anchor');
    }
    assert.equal(uploads.length, 2, 'native upload should work once on desktop and once on mobile');
    for (const upload of uploads) { assert.equal(upload.method, 'POST'); assert.equal(upload.token, fixture.token); assert(upload.body.includes('filename="hpl-test.ocmod.zip"'), 'native multipart file payload changed'); }

    for (const mode of ['denied', 'notInstalled']) {
      await page.goto(installerUrl(mode), {waitUntil:'networkidle'});
      const button = page.locator('#felice-hpl-github-update');
      assert.equal(await button.evaluate(node => node.tagName), 'BUTTON');
      assert(await button.isDisabled(), mode + ': unavailable module entry must not navigate to a denied route');
      const help = page.locator('#felice-hpl-github-help');
      assert(await help.isVisible());
      assert((await help.innerText()).length > 'Калькулятор столешниц HPL'.length, mode + ': activation/access explanation is missing');
      const activation = help.locator('a'); assert.equal(await activation.count(), 1);
      assert.equal(new URL(await activation.getAttribute('href'), page.url()).href, new URL(fixture.modulesUrl, page.url()).href);
      assert(await page.locator('#button-upload').isEnabled(), mode + ': native upload must remain available');
    }
    await page.goto(installerUrl('duplicate'), {waitUntil:'networkidle'});
    assert.equal(await page.locator('#felice-hpl-github-entry').count(), 1);
    assert.equal(await page.locator('#felice-hpl-github-update').count(), 1);

    for (const feedback of ['success', 'error', 'settings']) {
      const url = new URL(moduleUrl.href); url.searchParams.set('fixture_result', feedback); if (feedback === 'settings') url.hash = '';
      await page.goto(url.href, {waitUntil:'networkidle'});
      const selector = feedback === 'settings' ? '#felice-hpl-admin > .alert-success' : '#felice-hpl-updates .alert-' + (feedback === 'error' ? 'danger' : 'success');
      const notice = page.locator(selector); assert.equal(await notice.count(), 1, feedback + ': feedback is misplaced or duplicated');
      assert(await notice.isVisible());
      if (feedback !== 'settings') {
        const bounds = await notice.boundingBox(); assert(bounds.y >= 0 && bounds.y + bounds.height <= 900, feedback + ': updater feedback is outside the viewport after anchor navigation');
        assert.equal(await page.locator('#felice-hpl-admin > .alert').count(), 0, 'update feedback was also shown at the page top');
      } else assert.equal(await page.locator('#felice-hpl-updates .alert').count(), 0, 'settings confirmation moved into the updater');
    }
    assert.deepEqual(serverErrors, [], 'fixture rendering errors');
    assert.deepEqual(pageErrors, [], 'browser JavaScript errors');
    console.log('PASS real CE installer: desktop/mobile entry beside upload, token + updater anchor, native multipart upload unchanged, duplicate avoidance, activation/access guidance, updater feedback at anchor');
  } finally { if (browser) await browser.close(); await new Promise(resolve => server.close(resolve)); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
