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
function renderedFixtures() {
  const json = cp.execFileSync(process.env.PHP_BIN || 'php', [path.join(__dirname, 'hpl_admin_entry_fixture.php')], {encoding:'utf8'});
  const fixture = JSON.parse(json);
  const names = ['enabled', 'denied', 'moduleDenied', 'notInstalled', 'duplicate', 'flash'];
  for (const name of names.concat(['expectedUrl', 'token'])) assert.equal(typeof fixture[name], 'string', 'PHP fixture is missing ' + name);
  const pages = Object.fromEntries(names.map(name => [name, installerHtml(fixture[name], fixture.token)]));
  const native = installerHtml(fs.readFileSync(path.join(ce, 'installer.twig'), 'utf8'), fixture.token);
  const nativeScript = native.match(/<script type="text\/javascript">[\s\S]*?<\/script>/)[0];
  for (const [name, html] of Object.entries(pages)) {
    assert.equal((html.match(/id="felice-site-github-entry"/g) || []).length, 1, name + ': duplicate bridge');
    assert.equal((html.match(/id="felice-site-github-update"/g) || []).length, 1, name + ': duplicate button');
    assert.equal((html.match(/id="felice-site-updates"/g) || []).length, 1, name + ': duplicate update panel');
    assert(html.includes(nativeScript), name + ': bridge changed native installer JavaScript');
    assert(html.includes('id="button-upload"'), name + ': native upload button disappeared');
    assert(!html.includes('route=extension/module/felice_countertop'), name + ': site updating still redirects to calculator');
  }
  assert.equal(pages.enabled, pages.duplicate, 'injecting the bridge twice changed the page');
  const moduleSource = fs.readFileSync(path.join(root, 'upload/admin/view/template/extension/module/felice_countertop.twig'), 'utf8');
  assert(!moduleSource.includes('id="felice-hpl-updates"'), 'software updater remains in calculator settings');
  return {fixture, pages};
}

async function main() {
  const {fixture, pages} = renderedFixtures();
  if (process.env.HPL_UI_RENDER_ONLY === '1') { console.log('PASS real CE Twig + independent site updater render contract (browser checks not run)'); return; }
  let chromium;
  try { chromium = require('playwright-core').chromium; } catch (_) { chromium = require('playwright').chromium; }
  const uploads = [], actions = [], pageErrors = [], serverErrors = [];
  const files = {'bootstrap.css':'text/css', 'stylesheet.css':'text/css', 'jquery-2.1.1.min.js':'application/javascript', 'bootstrap.min.js':'application/javascript'};
  const release = {component:'felice_theme', name:'Оформление сайта', version:'1.0.0', current_version:'0.0.0', available:true,
    package_schema:'felice.site.package.v1', sha256:'a'.repeat(64),
    package_url:'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/releases/TEST_THEME_1_0_0.ocmod.zip', notes:'Обновление оформления и другого дополнения. <script>throw new Error("must remain text")</script>'};
  let state = {version:'0.0.0', stage:null, backup:null}, failInstall = false;
  function updateResponse(action, body) {
    if (action === 'check') return {ok:true, releases:[{...release, current_version:state.version, available:state.version !== release.version}], ...stateForUi(), message:'Каталог обновлений сайта получен.'};
    if (action === 'download') {
      assert.equal(body.get('component'), release.component); assert.equal(body.get('version'), release.version); assert.equal(body.get('sha256'), release.sha256);
      state.stage = {id:'package-' + 'b'.repeat(24), component:release.component, version:release.version, sha256:release.sha256, files_count:3, release};
      return {ok:true, ...stateForUi(), message:'Пакет скачан и проверен. Теперь его можно установить.'};
    }
    if (action === 'install') {
      assert(state.stage); assert.equal(body.get('stage_id'), state.stage.id); assert.equal(body.get('component'), release.component);
      state.backup = {id:'backup-' + 'c'.repeat(24), component:release.component, name:release.name, from:'0.0.0', to:'1.0.0', state:failInstall ? 'failed' : 'installed', legacy:false, files_count:3};
      if (failInstall) { failInstall = false; return {ok:false, ...stateForUi(), error:'Обновление прервано. Восстановите последнюю копию в центре обновлений сайта.'}; }
      state.version = '1.0.0'; state.stage = null;
      return {ok:true, ...stateForUi(), installed:{component:release.component, version:state.version}, message:'Установлено: Оформление сайта 1.0.0.'};
    }
    if (action === 'rollback') {
      assert(state.backup); assert.equal(body.get('backup_id'), state.backup.id); assert.equal(body.get('legacy'), '0');
      state.version = '0.0.0'; state.backup.state = 'rolled_back';
      return {ok:true, ...stateForUi(), restored:{component:release.component, version:state.version}, message:'Восстановлены файлы версии 0.0.0.'};
    }
    throw new Error('Unsupported site action: ' + action);
  }
  function stateForUi() { return {stage:state.stage, backup:state.backup, versions:{felice_site_updater:'1.0.0', felice_theme:state.version}}; }
  const server = http.createServer((request, response) => {
    const url = new URL(request.url, 'http://localhost');
    const send = (body, type = 'text/html; charset=utf-8') => { response.writeHead(200, {'Content-Type':type}); response.end(body); };
    try {
      if (url.pathname.startsWith('/fixture/') && files[path.basename(url.pathname)]) { const name = path.basename(url.pathname); send(fs.readFileSync(path.join(ce, name)), files[name]); return; }
      if (url.pathname === '/favicon.ico') { response.writeHead(204); response.end(); return; }
      const route = url.searchParams.get('route');
      if (route === 'marketplace/installer/history') { send('<p id="fixture-native-history">История установки: тестовая запись</p>'); return; }
      if (route === 'marketplace/installer/upload') {
        let body = ''; request.on('data', chunk => { body += chunk.toString('latin1'); });
        request.on('end', () => { uploads.push({method:request.method, token:url.searchParams.get('user_token'), body}); send(JSON.stringify({text:'Штатная загрузка ZIP получила тестовый файл.'}), 'application/json'); }); return;
      }
      if (route === 'marketplace/installer' && request.method === 'POST') {
        let body = ''; request.on('data', chunk => { body += chunk; });
        request.on('end', () => {
          try {
            const parsed = new URLSearchParams(body), action = parsed.get('felice_site_action');
            assert.equal(url.searchParams.get('user_token'), fixture.token); actions.push({action, body, route, method:request.method});
            send(JSON.stringify(updateResponse(action, parsed)), 'application/json');
          } catch (error) { serverErrors.push(error.message); send(JSON.stringify({ok:false, error:error.message}), 'application/json'); }
        }); return;
      }
      if (route === 'marketplace/installer') {
        const mode = url.searchParams.get('fixture_mode') || 'enabled'; assert(pages[mode], 'unknown fixture mode');
        state = {version:'0.0.0', stage:null, backup:null}; send(pages[mode]); return;
      }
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
    await context.route('**/*', route => new URL(route.request().url()).origin === address ? route.continue() : route.abort());
    const page = await context.newPage(); page.on('pageerror', error => pageErrors.push(error.message));
    const installerUrl = mode => address + '/admin/index.php?route=marketplace/installer&user_token=' + fixture.token + '&fixture_mode=' + mode;
    assert.equal(new URL(fixture.expectedUrl, address + '/admin/').searchParams.get('route'), 'marketplace/installer');
    for (const width of [1280, 375]) {
      await page.setViewportSize({width, height:900}); await page.goto(installerUrl('enabled'), {waitUntil:'networkidle'});
      const originalUrl = page.url(), native = page.locator('#button-upload'), github = page.locator('#felice-site-github-update');
      assert(await native.isVisible() && await github.isVisible(), width + ': installer controls must be visible');
      assert.equal((await github.innerText()).trim(), 'Обновление через GitHub'); assert.equal(await github.getAttribute('href'), null);
      const layout = await page.evaluate(() => {
        const upload = document.getElementById('button-upload'), entry = document.getElementById('felice-site-github-entry'), button = document.getElementById('felice-site-github-update');
        const rect = node => { const r = node.getBoundingClientRect(); return {x:r.x, y:r.y, width:r.width, height:r.height}; };
        return {upload:rect(upload), button:rect(button), adjacent:upload.nextElementSibling === entry, sameParent:upload.parentNode === entry.parentNode, scrollWidth:document.documentElement.scrollWidth, viewport:innerWidth};
      });
      assert(layout.adjacent && layout.sameParent, width + ': GitHub entry must be beside the actual upload control');
      assert(layout.scrollWidth <= layout.viewport + 2, width + ': entry causes horizontal overflow');
      if (width > 767) { assert(Math.abs(layout.button.y - layout.upload.y) < 3, 'desktop buttons are on different rows'); assert(layout.button.x >= layout.upload.x + layout.upload.width, 'desktop controls overlap'); }
      else assert(layout.button.y >= layout.upload.y - 2 && layout.button.y <= layout.upload.y + layout.upload.height + 16, 'mobile button moved away from upload');
      const chooser = page.waitForEvent('filechooser'); await native.click();
      await (await chooser).setFiles({name:'hpl-test.ocmod.zip', mimeType:'application/zip', buffer:Buffer.from('PK\u0005\u0006' + '\u0000'.repeat(18), 'binary')});
      await page.locator('#progress-text').filter({hasText:'Штатная загрузка ZIP получила тестовый файл.'}).waitFor();
      await page.waitForFunction(() => !document.getElementById('button-upload').disabled); assert(await native.isEnabled());
      await github.click(); assert(await page.locator('#felice-site-updates').isVisible()); assert.equal(page.url(), originalUrl, 'opening updates leaves native installer');
      await page.locator('#felice-site-check').click();
      const card = page.locator('[data-component="felice_theme"]'); await card.waitFor();
      assert((await card.innerText()).includes('<script>'), 'release notes did not remain literal text'); assert.equal(await card.locator('script').count(), 0);
      const install = card.getByRole('button', {name:'Установить 1.0.0'}); assert(await install.isDisabled(), 'install enabled before verified download');
      await card.getByRole('button', {name:'Скачать пакет', exact:true}).click();
      await page.locator('#felice-site-notice').filter({hasText:'Пакет скачан и проверен'}).waitFor(); assert(await install.isEnabled());
      assert.equal(state.version, '0.0.0', 'download changed installed state'); assert((await card.innerText()).includes('Проверены SHA-256 и 3 файлов'));
      await page.screenshot({path:path.join(dir, width > 767 ? 'installer-desktop.png' : 'installer-mobile.png'), fullPage:true});
      await install.click(); await page.locator('#felice-site-notice').filter({hasText:'Установлено: Оформление сайта 1.0.0.'}).waitFor();
      assert((await card.innerText()).includes('Установлена актуальная')); assert.equal(page.url(), originalUrl);
      await page.locator('#felice-site-rollback').click(); await page.locator('#felice-site-notice').filter({hasText:'Восстановлены файлы версии 0.0.0.'}).waitFor();
      assert.equal(state.version, '0.0.0'); assert.equal(page.url(), originalUrl); assert(await native.isEnabled());
    }
    assert.equal(uploads.length, 2);
    for (const upload of uploads) { assert.equal(upload.method, 'POST'); assert.equal(upload.token, fixture.token); assert(upload.body.includes('filename="hpl-test.ocmod.zip"')); }
    for (const mode of ['moduleDenied', 'notInstalled', 'duplicate']) {
      await page.goto(installerUrl(mode), {waitUntil:'networkidle'}); await page.locator('#felice-site-github-update').click();
      assert(await page.locator('#felice-site-check').isEnabled(), mode + ': calculator blocks independent updater');
      assert.equal(await page.locator('#felice-site-updates').count(), 1); assert(await page.locator('#button-upload').isEnabled());
    }
    await page.goto(installerUrl('denied'), {waitUntil:'networkidle'}); await page.locator('#felice-site-github-update').click();
    assert(await page.locator('#felice-site-check').isDisabled()); assert((await page.locator('#felice-site-updates').innerText()).includes('права изменения раздела'));
    await page.goto(installerUrl('flash'), {waitUntil:'networkidle'});
    assert(await page.locator('#felice-site-updates').isVisible()); assert((await page.locator('#felice-site-notice').innerText()).includes('Установлена версия 0.2.5.'));
    await page.goto(installerUrl('enabled'), {waitUntil:'networkidle'}); await page.locator('#felice-site-github-update').click(); await page.locator('#felice-site-check').click();
    const card = page.locator('[data-component="felice_theme"]'); await card.waitFor(); await card.getByRole('button', {name:'Скачать пакет', exact:true}).click();
    await page.locator('#felice-site-notice').filter({hasText:'Пакет скачан и проверен'}).waitFor(); failInstall = true;
    await card.getByRole('button', {name:'Установить 1.0.0'}).click(); await page.locator('#felice-site-notice.alert-danger').waitFor();
    assert(await page.locator('#felice-site-rollback').isVisible(), 'failed automatic recovery did not expose rollback without reloading');
    await page.locator('#felice-site-rollback').click(); await page.locator('#felice-site-notice').filter({hasText:'Восстановлены файлы версии 0.0.0.'}).waitFor();
    for (const action of actions) { assert.equal(action.route, 'marketplace/installer'); assert.equal(action.method, 'POST'); }
    assert.deepEqual(serverErrors, []); assert.deepEqual(pageErrors, []);
    console.log('PASS real CE installer: desktop/mobile inline site updates, independent module state, staged download/install/rollback on native route, failure recovery button, native upload/history retained, permission and flash state');
  } finally { if (browser) await browser.close(); await new Promise(resolve => server.close(resolve)); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
