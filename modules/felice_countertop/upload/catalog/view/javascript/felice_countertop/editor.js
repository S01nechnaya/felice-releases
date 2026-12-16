(function () {
  'use strict';
  // The category can insert the editor after the document is already ready.
  // Reopening the preserved DOM must not rebuild inputs or attach listeners twice.
  function start(target, deferred) {
    var root = target && target.nodeType === 1 ? target : document.getElementById('felice-hpl');
    if (!root || root.id !== 'felice-hpl') return false;
    if (root.getAttribute('data-initialized') === '1') return true;
    var embedded = root.getAttribute('data-embedded') === '1';
    root.classList.add('felice-hpl');
    root.classList.toggle('is-embedded', embedded);
    var Core = window.FeliceHplCore, SVG_NS = 'http://www.w3.org/2000/svg';
    var moneyFormat = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    var numberFormat = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 3 });
    var palette = ['#dce7f3', '#f4dfe2', '#e4e6f4', '#eee4d8', '#dcebea', '#ebe0ee', '#e7eadb', '#e1e6ef'];
    var shapes = [
      { id: 'straight', name: 'Прямая', description: 'Одна рабочая поверхность' },
      { id: 'l', name: 'Г-образная', description: 'Две стороны и один стык' },
      { id: 'u', name: 'П-образная', description: 'Три стороны и два стыка' },
      { id: 'island', name: 'Остров', description: 'Отдельная широкая столешница' },
      { id: 'custom', name: 'Отдельные детали', description: 'Свой набор прямоугольных деталей' }
    ];
    var steps = ['Форма', 'Размеры', 'Материал', 'Обработка', 'Расчёт'];
    var holeKinds = { tap: 'Под смеситель', dispenser: 'Под дозатор', other: 'Другое отверстие' };
    var edgeSides = ['top', 'right', 'bottom', 'left'];
    var edgeLabels = { top: 'Верхняя', right: 'Правая', bottom: 'Нижняя', left: 'Левая' };
    var estimateNotice = 'Расчёт приблизительный. Пожалуйста, свяжитесь с нашими специалистами для уточнения стоимости, наличия материалов и деталей обработки.';
    function normalizedEdges(value) {
      var result = {};
      edgeSides.forEach(function (side) { result[side] = value && value[side] === 'clean' ? 'clean' : 'rough'; });
      return result;
    }
    function edgeChoices(id) {
      var shape = state && state.edgesByShape && state.edgesByShape[state.shape];
      return normalizedEdges(shape && own(shape, id) ? shape[id] : null);
    }
    function setEdgeChoices(id, values) {
      if (!state.edgesByShape[state.shape]) state.edgesByShape[state.shape] = {};
      state.edgesByShape[state.shape][id] = normalizedEdges(values); state.edgeMigrationNotice = false;
    }
    function finishName(finish) { return finish === 'clean' ? 'Чистовой + 2 фаски' : 'Черновой рез'; }
    function edgeLength(part, side) {
      return side === 'top' || side === 'bottom' ? Number(part.blankLength == null ? part.length + 4 : part.blankLength) : Number(part.blankWidth == null ? part.width + 4 : part.blankWidth);
    }
    var boot, catalog, project, report, state, storageKey, catalogUrl;
    var waitingForCatalog = !!deferred, geometryOnly = !!deferred;
    var step = 1, greatestStep = 1, catalogRevision = 0, lastCalculationKey = '', calculationTimer = null;
    var refreshing = false, calculating = false, refreshController = null, localErrors = [], dimensionErrors = [], operationErrors = [];
    var selectedOption = null, saveAvailable = true, printTimer = null, printFocus = null, printSequence = 0, printPreparing = false;
    // A fitting preview is not an approved quote. Only the explicit Calculate
    // action can confirm the current inputs against a freshly loaded catalog.
    // This marker is deliberately never restored from or saved to localStorage.
    var confirmedQuoteKey = '';
    var $ = function (selector) { return root.querySelector(selector); };
    var $$ = function (selector) { return Array.prototype.slice.call(root.querySelectorAll(selector)); };
    var own = function (obj, key) { return Object.prototype.hasOwnProperty.call(obj || {}, key); };
    var finite = function (value) { if (value === null || value === undefined || value === '') return null; var n = Number(value); return Number.isFinite(n) ? n : null; };
    var nvalue = function (value) { return Number(String(value == null ? '' : value).replace(',', '.')); };
    var number = function (value) { var n = finite(value); return n === null ? '—' : numberFormat.format(n); };
    var money = function (value) { var n = finite(value); return n === null ? '—' : moneyFormat.format(n) + ' ₽'; };
    var clone = function (value) { return JSON.parse(JSON.stringify(value)); };
    var modeName = function (mode) { return mode === 'free' ? 'Разрешить поворот' : 'Единое направление'; };
    var sheetText = function (count) {
      var a = Math.abs(count) % 100, b = a % 10;
      return count + ' ' + (a > 10 && a < 20 ? 'заготовок' : b === 1 ? 'заготовка' : b >= 2 && b <= 4 ? 'заготовки' : 'заготовок');
    };

    // Catalogue values are inserted as textContent, never as HTML, SVG markup,
    // CSS or event handlers. Only the static shell below uses innerHTML.
    function element(tag, attributes, children) {
      var node = document.createElement(tag);
      Object.keys(attributes || {}).forEach(function (name) {
        var value = attributes[name];
        if (value === null || value === undefined || value === false) return;
        if (name === 'text') node.textContent = String(value);
        else if (name === 'class') node.className = value;
        else if (name === 'checked' || name === 'disabled' || name === 'selected' || name === 'hidden') node[name] = Boolean(value);
        else node.setAttribute(name, String(value));
      });
      append(node, children); return node;
    }
    function append(node, children) {
      if (children === null || children === undefined || children === false) return node;
      (Array.isArray(children) ? children : [children]).forEach(function (child) {
        if (child === null || child === undefined || child === false) return;
        if (Array.isArray(child)) append(node, child);
        else node.appendChild(child && child.nodeType ? child : document.createTextNode(String(child)));
      });
      return node;
    }
    function clear(node) { while (node && node.firstChild) node.removeChild(node.firstChild); return node; }
    function svgNode(tag, attrs, children) {
      var node = document.createElementNS(SVG_NS, tag);
      Object.keys(attrs || {}).forEach(function (name) { if (attrs[name] !== null && attrs[name] !== undefined) node.setAttribute(name, String(attrs[name])); });
      append(node, children); return node;
    }
    function safeUrl(value, sameOrigin) {
      if (typeof value !== 'string' || !value.trim()) return '';
      try {
        var url = new URL(value, window.location.href);
        if (!/^https?:$/.test(url.protocol) || (sameOrigin && url.origin !== window.location.origin)) return '';
        return url.href;
      } catch (e) { return ''; }
    }
    function makeButton(text, attrs) { return element('button', Object.assign({ type: 'button', class: 'hpl-button', text: text }, attrs || {})); }
    function fatal(message) {
      clear(root);
      var box = element('section', { class: 'hpl-empty', role: 'alert' }, [
        element(embedded ? 'h2' : 'h1', { text: 'Не удалось открыть калькулятор' }), element('p', { text: message }),
        makeButton('Обновить страницу', { class: 'hpl-button hpl-button-primary' })
      ]);
      box.querySelector('button').addEventListener('click', function () { window.location.reload(); });
      root.appendChild(box);
    }
    function readCatalog(data) {
      if (!data || typeof data !== 'object' || !Array.isArray(data.products)) throw new Error('Каталог материалов не получен. Обновите страницу и повторите расчёт.');
      if (data.error) throw new Error(String(data.error));
      return {
        version: String(data.version || ''), currency: data.currency || 'RUB', products: data.products,
        rates: data.rates && typeof data.rates === 'object' ? data.rates : {},
        settings: data.settings && typeof data.settings === 'object' ? data.settings : { allowance: 2, kerf: 2, maxParts: 20 },
        warnings: Array.isArray(data.warnings) ? data.warnings : [],
        branding: data.branding && typeof data.branding === 'object' ? data.branding : null
      };
    }
    try {
      var bootstrapNode = root.querySelector('#felice-hpl-bootstrap') ||
        (root.parentElement && root.parentElement.querySelector('#felice-hpl-bootstrap')) ||
        document.getElementById('felice-hpl-bootstrap');
      if (!bootstrapNode && !deferred) throw new Error('Не получены данные для расчёта. Обновите страницу.');
      boot = deferred ? { catalog: { products: [] } } : JSON.parse(bootstrapNode.textContent);
      if (!Core || typeof Core.calculate !== 'function' || typeof Core.preset !== 'function') throw new Error('Не загрузился расчётный модуль. Обновите страницу.');
      catalog = readCatalog(boot.catalog || boot);
      catalogUrl = safeUrl(boot.catalog_url || boot.catalogUrl || root.getAttribute('data-catalog-url'), true);
    } catch (e) { fatal(e.message || 'Обновите страницу и попробуйте ещё раз.'); return false; }
    root.setAttribute('data-initialized', '1');

    function initialState() {
      return {
        schema: 3, shape: 'straight',
        dimensions: {
          straight: { a: '2400', depthA: '600' }, l: { a: '2800', b: '1800', depthA: '600', depthB: '600' },
          u: { a: '3000', b: '1800', c: '1800', depthA: '600', depthB: '600', depthC: '600' }, island: { a: '1800', depthA: '900' }
        },
        customParts: [{ id: 'T1', length: '1200', width: '600', angle: 0 }],
        edgesByShape: { straight: {}, l: {}, u: {}, island: {}, custom: {} }, edgeMigrationNotice: false,
        grainMode: 'aligned', jointType: 'euro', customJointCount: '0',
        operations: { sinkCutouts: '0', sinkGlue: '0', hobCutouts: '0', hobGrooves: '0', holes: [], grooveMeters: '0', bevelMeters: '0', millingMeters: '0', waterSections: '0' },
        manufacturer: '', selectedGroup: '', selectedOptionId: '', materialChosen: false, search: ''
      };
    }
    function inputText(value, fallback) {
      if (typeof value !== 'string' && typeof value !== 'number') return fallback;
      var s = String(value).trim();
      return s.length <= 16 && /^\d*(?:[.,]\d*)?$/.test(s) ? s : fallback;
    }
    function restoreState() {
      var next = initialState();
      try {
        var raw = localStorage.getItem(storageKey);
        if (!raw) return next;
        var saved = JSON.parse(raw);
        if (!saved || (saved.schema !== 2 && saved.schema !== 3)) return next;
        if (shapes.some(function (s) { return s.id === saved.shape; })) next.shape = saved.shape;
        Object.keys(next.dimensions).forEach(function (shape) {
          Object.keys(next.dimensions[shape]).forEach(function (key) {
            if (saved.dimensions && saved.dimensions[shape]) {
              var previous = saved.dimensions[shape];
              // Older releases stored one common depth. Use it for every
              // side only when that side has not yet been saved separately.
              var value = own(previous, key) ? previous[key] : /^depth[A-C]$/.test(key) ? previous.depth : undefined;
              next.dimensions[shape][key] = inputText(value, next.dimensions[shape][key]);
            }
          });
        });
        if (Array.isArray(saved.customParts) && saved.customParts.length) {
          next.customParts = saved.customParts.slice(0, 20).map(function (p, index) {
            p = p || {};
            var id = saved.schema === 3 && typeof p.id === 'string' && /^T[1-9][0-9]{0,3}$/.test(p.id) ? p.id : 'T' + (index + 1);
            return { id: id, length: inputText(p.length, '1200'), width: inputText(p.width, '600'), angle: p.angle === 90 ? 90 : 0 };
          });
        }
        // An older global 'clean' default is not an explicit selection of four
        // edges. Keep dimensions, but start the new edge editor with rough cuts.
        next.edgeMigrationNotice = saved.schema === 2 || saved.edgeMigrationNotice === true;
        if (saved.schema === 3 && saved.edgesByShape && typeof saved.edgesByShape === 'object') {
          Object.keys(next.edgesByShape).forEach(function (shape) {
            var rows = saved.edgesByShape[shape];
            if (!rows || typeof rows !== 'object' || Array.isArray(rows)) return;
            Object.keys(rows).slice(0, 20).forEach(function (id) {
              if (/^T[1-9][0-9]{0,3}$/.test(id)) next.edgesByShape[shape][id] = normalizedEdges(rows[id]);
            });
          });
        }
        next.grainMode = saved.grainMode === 'free' ? 'free' : 'aligned';
        next.jointType = saved.jointType === 'right' ? 'right' : 'euro';
        next.customJointCount = inputText(saved.customJointCount, '0');
        if (saved.operations && typeof saved.operations === 'object') {
          Object.keys(next.operations).filter(function (k) { return k !== 'holes'; }).forEach(function (key) { next.operations[key] = inputText(saved.operations[key], '0'); });
          if (Array.isArray(saved.operations.holes)) next.operations.holes = saved.operations.holes.slice(0, 20).map(function (hole, index) {
            hole = hole || {};
            return { id: 'H' + (index + 1), kind: own(holeKinds, hole.kind) ? hole.kind : 'other', diameter: inputText(hole.diameter, '35'), count: inputText(hole.count, '1') };
          });
        }
        if (typeof saved.manufacturer === 'string') next.manufacturer = saved.manufacturer.slice(0, 100);
        // Group IDs include encoded decor names; a valid Cyrillic name can
        // exceed 500 characters after encoding. Preserve the whole group key.
        // Releases before 0.2.5 saved an automatically chosen first decor.
        // Keep a saved decor only when a customer actually selected it.
        if (saved.schema === 3 && saved.materialChosen === true && typeof saved.selectedGroup === 'string' && typeof saved.selectedOptionId === 'string') {
          next.selectedGroup = saved.selectedGroup.slice(0, 4096); next.selectedOptionId = saved.selectedOptionId.slice(0, 16384);
          next.materialChosen = Boolean(next.selectedGroup && next.selectedOptionId);
        }
        if (typeof saved.search === 'string') next.search = saved.search.slice(0, 200);
      } catch (e) { saveAvailable = false; }
      return next;
    }
    storageKey = 'felice_hpl_inputs_v2_' + window.location.hostname + '_' + String(boot.storeId || boot.store_id || 0);
    state = restoreState();
    function save() {
      try { localStorage.setItem(storageKey, JSON.stringify(state)); saveAvailable = true; } catch (e) { saveAvailable = false; }
      var note = $('#hpl-save-note');
      if (note) note.textContent = saveAvailable ? 'Ваши размеры сохраняются в этом браузере' : 'Автосохранение в этом браузере недоступно';
    }

    var headingTag = embedded ? 'h2' : 'h1';
    root.innerHTML =
      '<header class="hpl-hero"><div>' +
      '<' + headingTag + ' id="hpl-main-title">Столешница по вашим размерам</' + headingTag + '><p>Выберите форму, укажите размеры и получите стоимость материала и обработки.</p></div>' +
      '<div class="hpl-hero-mark" aria-hidden="true"><span>12</span><small>мм</small></div></header>' +
      '<div class="hpl-topline"><span id="hpl-save-note"></span><button type="button" class="hpl-text-button" data-action="refresh">Обновить каталог</button></div>' +
      '<div id="hpl-catalog-notice" class="hpl-notice" role="status" hidden></div>' +
      '<div id="hpl-catalog-availability" class="hpl-notice hpl-notice-warning" role="status" hidden></div>' +
      '<nav class="hpl-steps" aria-label="Шаги расчёта"><ol id="hpl-step-list"></ol></nav>' +
      '<div class="hpl-layout"><div class="hpl-main">' +
      '<div class="hpl-top-nav hpl-quiz-nav" aria-label="Переход между шагами вверху"><button type="button" class="hpl-button" id="hpl-prev-top" data-action="previous">Назад</button><span id="hpl-step-progress-top" class="hpl-muted" data-step-progress></span>' +
      '<button type="button" class="hpl-button hpl-button-primary" id="hpl-next-top" data-action="next">Дальше: размеры</button></div>' +
      '<section class="hpl-panel hpl-step-panel" data-step-panel="1" aria-labelledby="hpl-step-title-1">' +
      '<div class="hpl-section-top"><span class="hpl-step-label">ШАГ 1 ИЗ 5</span><h2 id="hpl-step-title-1" tabindex="-1">Какая у вас столешница?</h2><p>Выберите форму. На следующем шаге укажите размеры готовой поверхности.</p></div>' +
      '<div id="hpl-shape-grid" class="hpl-shape-grid" role="group" aria-label="Форма столешницы"></div>' +
      '<div class="hpl-inline-note"><span class="hpl-note-icon" aria-hidden="true">i</span><p>Для нескольких независимых столешниц, подоконников или уже разбитого на части проекта выберите «Отдельные детали».</p></div></section>' +
      '<section class="hpl-panel hpl-step-panel" data-step-panel="2" aria-labelledby="hpl-step-title-2" hidden>' +
      '<div class="hpl-section-top"><span class="hpl-step-label">ШАГ 2 ИЗ 5</span><h2 id="hpl-step-title-2" tabindex="-1">Укажите готовые размеры</h2><p>Все размеры — в миллиметрах. Припуски на обработку калькулятор добавит сам.</p></div>' +
      '<div id="hpl-dimension-controls"></div><div id="hpl-dim-errors" class="hpl-validation" aria-live="polite" tabindex="-1" hidden></div><div id="hpl-dimension-note" class="hpl-inline-note"></div>' +
      '<div class="hpl-scheme-section"><div class="hpl-mini-heading"><h3>Схема готовых деталей</h3><span>Вид сверху</span></div><div id="hpl-dimension-plan" class="hpl-plan"></div><p id="hpl-dimension-caption" class="hpl-caption"></p></div></section>' +
      '<section class="hpl-panel hpl-step-panel" data-step-panel="3" aria-labelledby="hpl-step-title-3" hidden>' +
      '<div class="hpl-section-top"><span class="hpl-step-label">ШАГ 3 ИЗ 5</span><h2 id="hpl-step-title-3" tabindex="-1">Подберите декор и формат</h2><p>Выберите декор и состав листов. Сначала показаны варианты, для которых хватает материала в наличии; ниже — варианты под заказ.</p></div>' +
      '<fieldset class="hpl-fieldset"><legend>Как расположить рисунок</legend><div id="hpl-grain-choices" class="hpl-choice-grid"></div><p class="hpl-caption">Единое направление не означает совпадение прожилок на стыках.</p></fieldset>' +
      '<div class="hpl-catalog-filters"><label class="hpl-field" for="hpl-manufacturer"><span>Производитель</span><select id="hpl-manufacturer"></select></label>' +
      '<label class="hpl-field" for="hpl-decor-search"><span>Найти декор</span><input id="hpl-decor-search" type="search" placeholder="Название или артикул" autocomplete="off"></label></div>' +
      '<div id="hpl-catalog-count" class="hpl-muted"></div><div id="hpl-material-list" class="hpl-material-grid hpl-decor-groups"></div>' +
      '<section id="hpl-order-section" class="hpl-order-section" aria-labelledby="hpl-order-title" hidden><h3 id="hpl-order-title">Под заказ</h3><p class="hpl-caption">Для этих составов листов текущего остатка недостаточно. Недостающее количество, возможность поставки и её срок уточните у специалистов.</p><div id="hpl-order-list" class="hpl-material-grid hpl-decor-groups"></div></section><div id="hpl-unavailable-list"></div></section>' +
      '<section class="hpl-panel hpl-step-panel" data-step-panel="4" aria-labelledby="hpl-step-title-4" hidden>' +
      '<div class="hpl-section-top"><span class="hpl-step-label">ШАГ 4 ИЗ 5</span><h2 id="hpl-step-title-4" tabindex="-1">Какая обработка нужна?</h2><p>Выберите все нужные работы и нажмите «Рассчитать». Стоимость обработки и общая сумма появятся на следующем шаге.</p></div>' +
      '<fieldset class="hpl-fieldset"><legend>Обработка сторон каждой детали</legend><p class="hpl-caption">Нажмите на нужную сторону схемы, чтобы выбрать чистовую обработку с фаской сверху и снизу. Повторное нажатие вернёт черновой рез. По умолчанию все стороны — черновые.</p>' +
      '<div id="hpl-edge-migration" class="hpl-notice" hidden></div><div id="hpl-edge-controls" class="hpl-edge-controls"></div><p id="hpl-perimeter-note" class="hpl-caption"></p></fieldset>' +
      '<div id="hpl-joint-controls"></div><fieldset class="hpl-fieldset"><legend>Мойка и варочная панель</legend><div id="hpl-operation-controls" class="hpl-operation-list"></div><p id="hpl-sink-note" class="hpl-caption" hidden></p></fieldset>' +
      '<fieldset class="hpl-fieldset"><legend>Отверстия</legend><div id="hpl-hole-controls"></div><div class="hpl-add-actions">' +
      '<button class="hpl-button hpl-button-small" type="button" data-add-hole="tap">+ Под смеситель</button><button class="hpl-button hpl-button-small" type="button" data-add-hole="dispenser">+ Под дозатор</button>' +
      '<button class="hpl-button hpl-button-small" type="button" data-add-hole="other">+ Другое отверстие</button></div><p id="hpl-hole-rates" class="hpl-caption"></p></fieldset>' +
      '<details class="hpl-extra-works"><summary>Дополнительная обработка</summary><div id="hpl-extra-controls"></div></details><div id="hpl-work-errors" class="hpl-validation" aria-live="polite" tabindex="-1" hidden></div></section>' +
      '<section class="hpl-panel hpl-step-panel" data-step-panel="5" aria-labelledby="hpl-step-title-5" hidden>' +
      '<div class="hpl-section-top"><span class="hpl-step-label">ШАГ 5 ИЗ 5</span><h2 id="hpl-step-title-5" tabindex="-1">Ваш расчёт</h2><p>Материал, обработка и схема раскроя по введённым размерам.</p></div><div id="hpl-result"></div></section>' +
      '<div class="hpl-footer-nav hpl-quiz-nav" aria-label="Переход между шагами внизу"><button type="button" class="hpl-button" id="hpl-prev" data-action="previous">Назад</button><span id="hpl-step-progress" class="hpl-muted" data-step-progress></span>' +
      '<button type="button" class="hpl-button hpl-button-primary" id="hpl-next" data-action="next">Дальше: размеры</button></div></div>' +
      '<aside class="hpl-sidebar" aria-label="Схема и стоимость"><div class="hpl-sidebar-preview"><div class="hpl-mini-heading"><h3>Ваша планировка</h3><span>Вид сверху</span></div><div id="hpl-sidebar-plan" class="hpl-plan"></div></div>' +
      '<div class="hpl-summary" id="hpl-summary"></div><div class="hpl-sidebar-note"><b>Размеры готового изделия</b><p id="hpl-allowance-note"></p></div></aside></div>' +
      '<div class="hpl-bottom-note">Расчёт по введённым размерам и доступным товарам. Доставка и монтаж на месте в сумму не входят. Остатки товаров не резервируются.</div>' +
      '<div id="hpl-live" class="hpl-visually-hidden" role="status" aria-live="polite"></div>';
    if (root.getAttribute('data-heading')) $('#hpl-main-title').textContent = root.getAttribute('data-heading');
    $('#hpl-decor-search').value = state.search;
    if (!catalogUrl) $$('[data-action="refresh"]').forEach(function (b) { b.hidden = true; });

    function shapeIcon(name) {
      var svg = svgNode('svg', { viewBox: '0 0 120 78', 'aria-hidden': 'true', focusable: 'false' });
      var paths = { straight: 'M12 25H108V53H12Z', l: 'M18 10H103V34H42V68H18Z', u: 'M12 12H108V68H85V35H35V68H12Z', island: 'M21 15H99V63H21Z', custom: 'M9 10H76V33H9ZM9 45H51V68H9ZM86 10H109V68H86Z' };
      svg.appendChild(svgNode('path', { d: paths[name], fill: 'currentColor', 'fill-opacity': '.11', stroke: 'currentColor', 'stroke-width': '2', 'stroke-linejoin': 'round' }));
      if (name === 'l') svg.appendChild(svgNode('path', { d: 'M18 34H42', stroke: 'currentColor', 'stroke-dasharray': '3 3' }));
      if (name === 'u') svg.appendChild(svgNode('path', { d: 'M12 35H35M85 35H108', stroke: 'currentColor', 'stroke-dasharray': '3 3' }));
      return svg;
    }
    function renderShapeControls() {
      clear($('#hpl-shape-grid'));
      shapes.forEach(function (shape) {
        $('#hpl-shape-grid').appendChild(element('button', { type: 'button', class: 'hpl-shape-card' + (state.shape === shape.id ? ' is-selected' : ''), 'data-shape': shape.id, 'aria-pressed': state.shape === shape.id ? 'true' : 'false' }, [
          shapeIcon(shape.id), element('strong', { text: shape.name }), element('span', { text: shape.description })
        ]));
      });
    }
    function numberField(id, label, value, attrs, hint) {
      var input = element('input', Object.assign({ id: id, type: 'number', inputmode: 'decimal', value: value, min: 0, max: 50000, step: 1, autocomplete: 'off' }, attrs || {}));
      input.value = value;
      return element('label', { class: 'hpl-field', for: id }, [element('span', { text: label }), element('div', { class: 'hpl-input-wrap' }, [input]), hint ? element('small', { text: hint }) : null]);
    }
    function renderDimensionControls() {
      var box = clear($('#hpl-dimension-controls'));
      if (state.shape === 'custom') {
        box.appendChild(element('p', { class: 'hpl-muted', text: 'Каждая строка — одна готовая деталь. Для одинаковых деталей используйте «Копировать».' }));
        var rows = element('div', { class: 'hpl-part-rows' });
        state.customParts.forEach(function (part, index) {
          rows.appendChild(element('div', { class: 'hpl-part-row' }, [
            element('div', { class: 'hpl-part-tag', text: 'Деталь ' + (index + 1) }),
            numberField('hpl-part-' + part.id + '-length', 'Длина, мм', part.length, { min: 1, 'data-part-id': part.id, 'data-part-field': 'length' }),
            numberField('hpl-part-' + part.id + '-width', 'Глубина / ширина, мм', part.width, { min: 1, 'data-part-id': part.id, 'data-part-field': 'width' }),
            element('div', { class: 'hpl-part-actions' }, [
              makeButton(part.angle === 90 ? 'Вертикально ↕' : 'Горизонтально ↔', { class: 'hpl-text-button', 'data-rotate-part': part.id, title: 'Положение детали в готовом изделии', 'aria-label': 'Изменить положение детали ' + (index + 1) + ' на схеме' }),
              makeButton('Копировать', { class: 'hpl-text-button', 'data-copy-part': part.id, disabled: state.customParts.length >= 20, 'aria-label': 'Копировать деталь ' + (index + 1) }),
              makeButton('Удалить', { class: 'hpl-text-button hpl-danger-text', 'data-remove-part': part.id, disabled: state.customParts.length <= 1, 'aria-label': 'Удалить деталь ' + (index + 1) })
            ])
          ]));
        });
        box.appendChild(rows); box.appendChild(makeButton('+ Добавить деталь', { 'data-action': 'add-part', disabled: state.customParts.length >= 20 }));
        box.appendChild(element('p', { class: 'hpl-caption', text: 'До 20 деталей в одном расчёте. Положение на схеме задаёт направление детали в готовом изделии.' }));
      } else {
        var dimensions = state.dimensions[state.shape], sides = state.shape === 'u' ? ['a', 'b', 'c'] : state.shape === 'l' ? ['a', 'b'] : ['a'];
        sides.forEach(function (side) {
          var letter = side.toUpperCase(), depthKey = 'depth' + letter;
          var title = sides.length === 1 ? 'Готовая деталь' : letter + ' · ' + (side === 'a' ? (state.shape === 'u' ? 'Центральная сторона' : 'Первая сторона') : side === 'b' ? (state.shape === 'u' ? 'Левая сторона' : 'Вторая сторона') : 'Правая сторона');
          box.appendChild(element('div', { class: 'hpl-dimension-part' }, [
            element('h3', { text: title }),
            element('div', { class: 'hpl-dimension-grid' }, [
              numberField('hpl-dim-' + side, sides.length > 1 ? 'Длина по внешнему краю, мм' : 'Длина, мм', dimensions[side], { min: 1, 'data-dimension': side }),
              numberField('hpl-dim-' + depthKey, state.shape === 'island' ? 'Ширина, мм' : 'Глубина' + (sides.length > 1 ? ' ' + letter : '') + ', мм', dimensions[depthKey], { min: 1, 'data-dimension': depthKey })
            ])
          ]));
        });
      }
      var note = clear($('#hpl-dimension-note'));
      note.appendChild(element('span', { class: 'hpl-note-icon', 'aria-hidden': 'true', text: 'i' }));
      note.appendChild(element('p', { text: state.shape === 'l' || state.shape === 'u'
        ? (state.shape === 'u' ? 'Длины A, B и C' : 'Длины A и B') + ' измеряются по внешним краям. Для каждой стороны задайте свою глубину. Деталь A занимает угол: из длины ' + (state.shape === 'u' ? 'деталей B и C вычитается' : 'детали B вычитается') + ' только глубина A. Размеры готовых деталей показаны на схеме.'
        : state.shape === 'custom' ? 'Указывайте размеры готовых деталей без припусков. Прямоугольные детали размещаются на схеме отдельно; количество соединений вы зададите в обработке.'
        : 'Указывайте размер после обработки. Например, для готовой детали 2400 × 600 мм требуется заготовка 2404 × 604 мм.' }));
    }
    function choiceButton(group, value, title, description, priceText) {
      var attrs = { type: 'button', class: 'hpl-choice', 'aria-pressed': state.grainMode === value ? 'true' : 'false' };
      attrs['data-' + group] = value;
      return element('button', attrs, [
        element('span', { class: 'hpl-choice-dot', 'aria-hidden': 'true' }),
        element('span', { class: 'hpl-choice-content' }, [element('strong', { text: title }), element('span', { text: description }), priceText ? element('b', { class: 'hpl-choice-price', text: priceText }) : null])
      ]);
    }
    function renderGrainControls() {
      var box = clear($('#hpl-grain-choices'));
      box.appendChild(choiceButton('grain', 'aligned', 'Единое направление', 'Рисунок всех деталей направлен одинаково на схеме кухни.'));
      box.appendChild(choiceButton('grain', 'free', 'Разрешить поворот', 'При раскрое детали можно повернуть на 90°.'));
      updateChoiceStates();
    }
    function countOperation(key, title, description) {
      return element('div', { class: 'hpl-operation-row' }, [
        element('div', { class: 'hpl-operation-description' }, [element('label', { for: 'hpl-op-' + key, text: title }), element('p', { text: description })]),
        numberField('hpl-op-' + key, 'Количество', state.operations[key], { 'data-operation': key, min: 0, max: 100 })
      ]);
    }
    function renderWorkControls() {
      renderJointControls();
      var operations = clear($('#hpl-operation-controls'));
      operations.appendChild(countOperation('sinkCutouts', 'Вырез под мойку', 'Подготовка выреза. Вклейка выбирается отдельно.'));
      operations.appendChild(countOperation('sinkGlue', 'Вклейка мойки', 'Работа по вклейке; стоимость самой мойки не включена.'));
      operations.appendChild(countOperation('hobCutouts', 'Вырез под варочную панель', 'Сквозной вырез под панель. Паз выбирается отдельно.'));
      operations.appendChild(countOperation('hobGrooves', 'Паз под варочную панель', 'Паз под посадку панели. Сквозной вырез в эту работу не входит.'));
      var extras = clear($('#hpl-extra-controls'));
      [['grooveMeters', 'Паз / четверть'], ['bevelMeters', 'Скос торца под 45°'], ['millingMeters', 'Фигурная фрезеровка']].forEach(function (row) {
        extras.appendChild(element('div', { class: 'hpl-operation-row' }, [
          element('div', { class: 'hpl-operation-description' }, [element('label', { for: 'hpl-op-' + row[0], text: row[1] })]),
          numberField('hpl-op-' + row[0], 'Длина, м', state.operations[row[0]], { 'data-operation': row[0], step: '0.001', min: 0, max: 1000 })
        ]));
      });
      extras.appendChild(countOperation('waterSections', 'Проточки для стока воды', 'Количество участков с проточками.'));
      renderHoles();
      $('#hpl-hole-rates').textContent = 'Доступные диаметры: 3–10, 12–20 и 25–60 мм. Стоимость выбранных отверстий войдёт в итоговый расчёт обработки.';
      updateChoiceStates();
    }
    function renderJointControls() {
      var box = clear($('#hpl-joint-controls'));
      var count = state.shape === 'l' ? 1 : state.shape === 'u' ? 2 : state.shape === 'custom' ? nvalue(state.customJointCount) : 0;
      if (!count && state.shape !== 'custom') return;
      var fieldset = element('fieldset', { class: 'hpl-fieldset' }, [element('legend', { text: 'Соединения деталей' })]);
      if (state.shape === 'custom') fieldset.appendChild(numberField('hpl-joint-count', 'Количество соединений', state.customJointCount, { 'data-joint-count': '1', min: 0, max: 2 }));
      else fieldset.appendChild(element('p', { class: 'hpl-caption', text: 'Для выбранной формы: ' + count + (count === 1 ? ' соединение.' : ' соединения.') }));
      var label = element('label', { class: 'hpl-field', for: 'hpl-joint-type' }, [element('span', { text: 'Тип соединения' })]);
      var select = element('select', { id: 'hpl-joint-type' });
      select.appendChild(element('option', { value: 'euro', text: 'Еврозапил' }));
      select.appendChild(element('option', { value: 'right', text: 'Соединение под 90°' }));
      select.value = state.jointType;
      label.appendChild(select); fieldset.appendChild(label);
      fieldset.appendChild(element('p', { class: 'hpl-caption', id: 'hpl-ties-note' }));
      fieldset.appendChild(element('p', { class: 'hpl-caption', text: 'Автоматический расчёт стяжек предусмотрен для одного или двух соединений. Для большего количества уточните комплектацию у специалистов.' }));
      box.appendChild(fieldset);
    }
    function renderHoles() {
      var box = clear($('#hpl-hole-controls'));
      if (!state.operations.holes.length) box.appendChild(element('p', { class: 'hpl-muted', text: 'Отверстия не добавлены. При необходимости укажите точный диаметр.' }));
      state.operations.holes.forEach(function (hole, index) {
        var kind = element('select', { id: 'hpl-hole-' + hole.id + '-kind', 'data-hole-id': hole.id, 'data-hole-field': 'kind' });
        Object.keys(holeKinds).forEach(function (key) { kind.appendChild(element('option', { value: key, text: holeKinds[key] })); });
        kind.value = hole.kind;
        box.appendChild(element('div', { class: 'hpl-hole-row' }, [
          element('label', { class: 'hpl-field', for: 'hpl-hole-' + hole.id + '-kind' }, [element('span', { text: 'Отверстие ' + (index + 1) }), kind]),
          numberField('hpl-hole-' + hole.id + '-diameter', 'Диаметр, мм', hole.diameter, { min: 3, max: 60, 'data-hole-id': hole.id, 'data-hole-field': 'diameter' }),
          numberField('hpl-hole-' + hole.id + '-count', 'Количество', hole.count, { min: 1, max: 100, 'data-hole-id': hole.id, 'data-hole-field': 'count' }),
          makeButton('Удалить', { class: 'hpl-text-button hpl-danger-text', 'data-remove-hole': hole.id, 'aria-label': 'Удалить отверстие ' + (index + 1) })
        ]));
      });
      $$('[data-add-hole]').forEach(function (b) { b.disabled = state.operations.holes.length >= 20; });
    }
    function updateChoiceStates() {
      $$('[data-grain]').forEach(function (b) { var active = b.getAttribute('data-grain') === state.grainMode; b.classList.toggle('is-selected', active); b.setAttribute('aria-pressed', active ? 'true' : 'false'); });
    }
    function checkNumber(raw, minimum, maximum, integer, field, label, errors) {
      var value = nvalue(raw);
      if (String(raw).trim() === '' || !Number.isFinite(value) || value < minimum || value > maximum || (integer && !Number.isInteger(value))) {
        errors.push({ field: field, message: label + ': укажите ' + (integer ? 'целое число ' : 'число ') + 'от ' + number(minimum) + ' до ' + number(maximum) + '.' }); return false;
      }
      return true;
    }
    function validateInput() {
      dimensionErrors = []; operationErrors = [];
      if (state.shape === 'custom') state.customParts.forEach(function (p, index) {
        checkNumber(p.length, 1, 50000, true, 'hpl-part-' + p.id + '-length', 'Длина детали ' + (index + 1), dimensionErrors);
        checkNumber(p.width, 1, 50000, true, 'hpl-part-' + p.id + '-width', 'Ширина детали ' + (index + 1), dimensionErrors);
      });
      else {
        var d = state.dimensions[state.shape];
        Object.keys(d).forEach(function (key) { checkNumber(d[key], 1, 50000, true, 'hpl-dim-' + key, /^depth/.test(key) ? 'Глубина ' + key.slice(-1) : 'Сторона ' + key.toUpperCase(), dimensionErrors); });
        if (!dimensionErrors.length && (state.shape === 'l' || state.shape === 'u')) {
          if (nvalue(d.b) <= nvalue(d.depthA)) dimensionErrors.push({ field: 'hpl-dim-b', message: 'Сторона B должна быть длиннее глубины A.' });
          if (state.shape === 'l' && nvalue(d.depthB) > nvalue(d.a)) dimensionErrors.push({ field: 'hpl-dim-depthB', message: 'Глубина B не может быть больше стороны A.' });
          if (state.shape === 'u' && nvalue(d.c) <= nvalue(d.depthA)) dimensionErrors.push({ field: 'hpl-dim-c', message: 'Сторона C должна быть длиннее глубины A.' });
          if (state.shape === 'u' && nvalue(d.a) <= nvalue(d.depthB) + nvalue(d.depthC)) dimensionErrors.push({ field: 'hpl-dim-a', message: 'Сторона A должна быть больше суммы глубин B и C, чтобы между боковыми деталями оставалось место.' });
        }
      }
      ['sinkCutouts', 'sinkGlue', 'hobCutouts', 'hobGrooves', 'waterSections'].forEach(function (key) { checkNumber(state.operations[key], 0, 100, true, 'hpl-op-' + key, 'Количество работ', operationErrors); });
      ['grooveMeters', 'bevelMeters', 'millingMeters'].forEach(function (key) { checkNumber(state.operations[key], 0, 1000, false, 'hpl-op-' + key, 'Длина дополнительной обработки', operationErrors); });
      if (state.shape === 'custom') checkNumber(state.customJointCount, 0, 2, true, 'hpl-joint-count', 'Количество соединений', operationErrors);
      state.operations.holes.forEach(function (hole, index) {
        checkNumber(hole.count, 1, 100, true, 'hpl-hole-' + hole.id + '-count', 'Количество отверстий ' + (index + 1), operationErrors);
        var valid = checkNumber(hole.diameter, 3, 60, true, 'hpl-hole-' + hole.id + '-diameter', 'Диаметр отверстия ' + (index + 1), operationErrors), diameter = nvalue(hole.diameter);
        if (valid && !((diameter >= 3 && diameter <= 10) || (diameter >= 12 && diameter <= 20) || (diameter >= 25 && diameter <= 60))) operationErrors.push({ field: 'hpl-hole-' + hole.id + '-diameter', message: 'Для отверстия Ø ' + number(diameter) + ' мм в прайсе нет тарифа. Полный расчёт с этим диаметром недоступен.' });
      });
      localErrors = dimensionErrors.concat(operationErrors);
    }
    function assembleProject() {
      var p;
      if (state.shape === 'custom') {
        var x = 0, y = 0, rowHeight = 0;
        p = { shape: 'custom', parts: [], jointCount: nvalue(state.customJointCount) };
        state.customParts.forEach(function (part) {
          var length = nvalue(part.length), width = nvalue(part.width), boxWidth = part.angle === 90 ? width : length, boxHeight = part.angle === 90 ? length : width;
          if (x > 0 && x + boxWidth > 6500) { x = 0; y += rowHeight + 200; rowHeight = 0; }
          p.parts.push({ id: part.id, length: length, width: width, x: x, y: y, angle: part.angle, quantity: 1, edges: edgeChoices(part.id) });
          x += boxWidth + 200; rowHeight = Math.max(rowHeight, boxHeight);
        });
      } else {
        var dimensions = {};
        Object.keys(state.dimensions[state.shape]).forEach(function (key) { dimensions[key] = nvalue(state.dimensions[state.shape][key]); });
        p = Core.preset(state.shape, dimensions);
        p.parts.forEach(function (part) { delete part.finish; part.edges = edgeChoices(part.id); });
      }
      p.jointType = state.jointType; p.grainMode = state.grainMode; p.operations = {};
      Object.keys(state.operations).filter(function (key) { return key !== 'holes'; }).forEach(function (key) { p.operations[key] = nvalue(state.operations[key]); });
      p.operations.holes = state.operations.holes.map(function (hole) { return { kind: hole.kind, diameter: nvalue(hole.diameter), count: nvalue(hole.count) }; });
      return p;
    }
    function groupKey(option) {
      // The core's identifier includes all compatibility discriminators.
      // Equal visible decor keys alone must not merge different surfaces.
      if (option && typeof option.groupKey === 'string') return option.groupKey;
      if (option && typeof option.id === 'string') return option.id.replace(/:(aligned|free)$/, '');
      return String(option.manufacturer || '') + '\u001f' + String(option.decorKey || '') + '\u001f' + String(option.decorName || '');
    }
    function quoteInputsKey() {
      return JSON.stringify({
        shape: state.shape, dimensions: state.shape === 'custom' ? state.customParts : state.dimensions[state.shape],
        edges: state.edgesByShape[state.shape], grainMode: state.grainMode, jointType: state.jointType,
        customJointCount: state.customJointCount, operations: state.operations, selectedGroup: state.selectedGroup, selectedOptionId: state.selectedOptionId
      });
    }
    function quoteKey() { return catalogRevision + ':' + quoteInputsKey(); }
    function quoteIsCurrent() {
      return Boolean(confirmedQuoteKey && confirmedQuoteKey === quoteKey() && selectedOption && report && report.ok && !localErrors.length);
    }
    function invalidateQuote() {
      confirmedQuoteKey = '';
      if (step === 5) step = 4;
      greatestStep = Math.min(greatestStep, 4);
      if (printPreparing || document.getElementById('felice-hpl-printout')) clearPrint();
    }
    function allOptions() { return report ? (Array.isArray(report.options) ? report.options : []).concat(Array.isArray(report.orderOptions) ? report.orderOptions : []) : []; }
    function optionsForMode(includeOrder) { return (includeOrder ? allOptions() : report && Array.isArray(report.options) ? report.options : []).filter(function (option) { return option.mode === state.grainMode; }); }
    function matchesManufacturer(option) { return !state.manufacturer || option.manufacturer === state.manufacturer; }
    function selectCurrentOption() {
      var candidates = optionsForMode(true); selectedOption = null;
      if (state.materialChosen && state.selectedOptionId) selectedOption = candidates.find(function (option) {
        return option.id === state.selectedOptionId && groupKey(option) === state.selectedGroup && purchaseFacts(option).estimable;
      }) || null;
    }
    function recalculate() {
      if (calculationTimer) { clearTimeout(calculationTimer); calculationTimer = null; }
      if (confirmedQuoteKey && confirmedQuoteKey !== quoteKey()) invalidateQuote();
      validateInput();
      try {
        if (!dimensionErrors.length) project = assembleProject();
        // The first two steps only need geometry. Avoid a full sheet search
        // and building a hidden list of all decors on every dimension edit.
        if (geometryOnly) {
          renderValidation(); renderPlan(); renderSummary(); renderNavigation(); updateChoiceStates();
          save(); $('#hpl-summary').removeAttribute('aria-busy');
          return;
        }
        if (localErrors.length) {
          report = { ok: false, errors: localErrors.map(function (e) { return e.message; }), warnings: [], parts: dimensionErrors.length ? [] : project.parts, works: { lines: [], total: null, perimeterM: null }, options: [], unavailable: [] };
          lastCalculationKey = '';
        } else {
          var key = catalogRevision + ':' + JSON.stringify(project);
          if (key !== lastCalculationKey) {
            report = Core.calculate(project, catalog, catalog.settings);
            if (!report || !Array.isArray(report.options)) throw new Error('Некорректный ответ расчётного модуля.');
            lastCalculationKey = key;
          }
        }
      } catch (e) {
        report = { ok: false, errors: ['Не удалось выполнить расчёт. Проверьте введённые размеры и попробуйте обновить страницу.'], warnings: [], parts: [], works: { lines: [], total: null, perimeterM: null }, options: [], unavailable: [] };
        lastCalculationKey = '';
      }
      selectCurrentOption(); renderDynamic(); save(); $('#hpl-summary').removeAttribute('aria-busy');
    }
    function scheduleCalculation() {
      if (calculationTimer) clearTimeout(calculationTimer);
      invalidateQuote(); renderResults(); renderSummary(); renderNavigation();
      $('#hpl-summary').setAttribute('aria-busy', 'true');
      var status = $('#hpl-summary-status'); if (status) status.textContent = 'Пересчитываем…';
      calculationTimer = setTimeout(recalculate, 180); save();
    }
    function showErrors(box, errors) {
      clear(box); box.hidden = !errors.length; if (!errors.length) return;
      box.appendChild(element('strong', { text: 'Уточните параметры' }));
      var list = element('ul');
      errors.forEach(function (error) {
        var item = element('li');
        if (error.field && document.getElementById(error.field)) item.appendChild(makeButton(error.message, { class: 'hpl-error-link', 'data-focus-field': error.field }));
        else item.textContent = error.message || String(error);
        list.appendChild(item);
      });
      box.appendChild(list);
    }
    function renderValidation() {
      $$('[aria-invalid="true"]').forEach(function (input) { input.removeAttribute('aria-invalid'); });
      localErrors.forEach(function (e) { var input = document.getElementById(e.field); if (input) input.setAttribute('aria-invalid', 'true'); });
      showErrors($('#hpl-dim-errors'), dimensionErrors);
      var otherErrors = operationErrors.slice();
      if (!localErrors.length && report && !report.ok) (report.errors || []).forEach(function (text) { otherErrors.push({ message: String(text) }); });
      showErrors($('#hpl-work-errors'), otherErrors);
    }
    function renderManufacturers() {
      var select = clear($('#hpl-manufacturer')), values = [];
      select.appendChild(element('option', { value: '', text: 'Все производители' }));
      catalog.products.forEach(function (product) { if (typeof product.manufacturer === 'string' && values.indexOf(product.manufacturer) === -1) values.push(product.manufacturer); });
      values.sort(function (a, b) { return a.localeCompare(b, 'ru'); });
      if (state.manufacturer && values.indexOf(state.manufacturer) === -1) values.push(state.manufacturer);
      values.forEach(function (value) { select.appendChild(element('option', { value: value, text: value })); }); select.value = state.manufacturer;
    }
    function productFor(option) {
      var purchase = option && option.purchases && option.purchases[0];
      return purchase ? catalog.products.find(function (product) { return String(product.id) === String(purchase.productId); }) || null : null;
    }
    function productImage(product, className) {
      var box = element('div', { class: className || 'hpl-material-image' }), url = product && safeUrl(product.image);
      if (url) {
        var img = element('img', { src: url, alt: '', loading: 'lazy', decoding: 'async' });
        img.addEventListener('error', function () { clear(box); box.appendChild(element('span', { text: 'Фото не добавлено' })); }, { once: true });
        box.appendChild(img);
      } else box.appendChild(element('span', { text: 'Фото не добавлено' }));
      return box;
    }
    function emptyState(title, text, action) { return element('div', { class: 'hpl-empty' }, [element('h3', { text: title }), element('p', { text: text }), action || null]); }
    function reasonStrings() {
      var result = [];
      function add(value) {
        var text = typeof value === 'string' ? value : value && (value.message || value.reason);
        if (text && result.indexOf(String(text)) === -1) result.push(String(text).slice(0, 600));
      }
      if (!catalog.products.length) catalog.warnings.forEach(add);
      if (report) {
        (report.unavailable || []).filter(function (item) { return item.mode === state.grainMode && matchesManufacturer(item); }).forEach(add);
        if (!report.ok) (report.errors || []).forEach(add);
      }
      return result;
    }
    function renderCatalogAvailability() {
      var box = clear($('#hpl-catalog-availability'));
      box.hidden = waitingForCatalog || catalog.products.length > 0;
      if (box.hidden) return;
      box.appendChild(element('strong', { text: 'Нет доступных материалов для расчёта' }));
      box.appendChild(element('p', { text: 'В каталоге пока нет компакт-плит HPL 12 мм с размерами, ценой и доступным количеством или возможностью заказа. Вы можете указать размеры и работы; полная сумма появится после подбора материала.' }));
      var reasons = [];
      catalog.warnings.forEach(function (warning) {
        var text = typeof warning === 'string' ? warning : warning && (warning.message || warning.reason);
        if (text && reasons.indexOf(String(text)) === -1) reasons.push(String(text).slice(0, 600));
      });
      if (reasons.length) box.appendChild(element('ul', {}, reasons.slice(0, 3).map(function (text) { return element('li', { text: text }); })));
    }
    function purchaseLabel(purchase) {
      var product = catalog.products.find(function (item) { return String(item.id) === String(purchase.productId); });
      var length = purchase.length == null ? product && product.length : purchase.length;
      var width = purchase.width == null ? product && product.width : purchase.width;
      return number(length) + ' × ' + number(width) + ' мм — ' + number(purchase.quantity) + ' шт.';
    }
    function renderVariantGroups(target, options) {
      var groups = new Map();
      options.forEach(function (option) {
        var key = groupKey(option);
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(option);
      });
      groups.forEach(function (variants, key) {
        var first = variants[0], product = productFor(first);
        var group = element('article', { class: 'hpl-decor-group', 'data-decor-group': key }, [
          element('div', { class: 'hpl-decor-heading' }, [productImage(product, 'hpl-decor-image'), element('div', {}, [
            element('span', { class: 'hpl-manufacturer-name', text: first.manufacturer }),
            element('h3', { text: first.decorName || (product && product.name) || 'Компакт-плита HPL' }),
            element('p', { class: 'hpl-caption', text: variants.length === 1 ? 'Подходящий состав листов' : 'Выберите один из ' + variants.length + ' составов листов' })
          ])])
        ]);
        var grid = element('div', { class: 'hpl-format-options' });
        variants.forEach(function (option, index) {
          var active = selectedOption && selectedOption.id === option.id, facts = purchaseFacts(option), order = option.availability === 'order';
          var card = element('button', { type: 'button', class: 'hpl-material-card hpl-format-card' + (active ? ' is-selected' : '') + (order ? ' is-order' : ''),
            'data-option-id': option.id, 'data-option-group': key, 'data-purchase-key': option.purchaseKey, 'data-availability': order ? 'order' : 'in_stock',
            'aria-pressed': active ? 'true' : 'false', 'aria-label': first.manufacturer + ', ' + first.decorName + '. ' + (option.purchases || []).map(purchaseLabel).join('; ') });
          var body = element('span', { class: 'hpl-material-body' }, [
            element('span', { class: 'hpl-visually-hidden', text: first.manufacturer + ' ' + first.decorName }),
            element('span', { class: 'hpl-variant-heading' }, [element('strong', { text: 'Вариант ' + (index + 1) }),
              element('span', { class: 'hpl-availability-badge' + (order ? ' is-order' : ''), text: order ? 'Под заказ' : 'В наличии' })]),
            element('strong', { class: 'hpl-variant-count', text: sheetText(option.sheetCount) }),
            element('span', { class: 'hpl-purchase-lines' }, (option.purchases || []).map(function (purchase) {
              return element('span', { text: purchaseLabel(purchase) });
            }))
          ]);
          body.appendChild(element('span', { class: 'hpl-variant-stock' }, facts.stock.map(function (item) {
            return element('span', { 'data-stock-product': item.productId, text: number(item.length) + ' × ' + number(item.width) + ': нужно ' + number(item.quantity) + ', в наличии ' + number(item.remaining) + (item.toOrder ? ', под заказ ' + number(item.toOrder) : '') + ' шт.' });
          })));
          // Choosing a decor unlocks comparison of that decor's material
          // variants; prices of other decors remain hidden until selected.
          if (state.materialChosen && state.selectedGroup === key) body.appendChild(element('span', { class: 'hpl-material-total', 'data-price-kind': 'material', text: 'Материал: ' + money(option.materialTotal) }));
          body.appendChild(element('span', { class: 'hpl-select-label', text: active ? '✓ Выбран этот состав' : order ? 'Выбрать для расчёта под заказ' : 'Выбрать этот состав' }));
          card.appendChild(body); grid.appendChild(card);
        });
        group.appendChild(grid); target.appendChild(group);
      });
    }
    function renderCatalog() {
      if (geometryOnly) return;
      var list = clear($('#hpl-material-list')), orderList = clear($('#hpl-order-list')), unavailable = clear($('#hpl-unavailable-list'));
      var candidates = optionsForMode().filter(matchesManufacturer), orderCandidates = optionsForMode(true).filter(function (option) { return option.availability === 'order' && matchesManufacturer(option); });
      var query = state.search.toLocaleLowerCase('ru').replace(/ё/g, 'е').trim();
      function matchesQuery(option) {
        var text = [option.decorName, option.manufacturer].concat((option.purchases || []).map(function (p) { return p.name; })).join(' ').toLocaleLowerCase('ru').replace(/ё/g, 'е');
        return !query || text.indexOf(query) !== -1;
      }
      var visible = candidates.filter(matchesQuery), visibleOrders = orderCandidates.filter(matchesQuery);
      $('#hpl-order-section').hidden = !visibleOrders.length;
      $('#hpl-catalog-count').textContent = visible.length || visibleOrders.length ? 'В наличии: ' + visible.length + ' вариантов' + (visibleOrders.length ? ' · Под заказ: ' + visibleOrders.length : '') : '';
      if (!catalog.products.length) list.appendChild(emptyState('Нет доступных материалов для расчёта', 'В каталоге сейчас нет подходящих компакт-плит HPL 12 мм с размерами, ценой и доступным количеством или возможностью заказа.'));
      else if (localErrors.length || (report && !report.ok)) list.appendChild(emptyState('Сначала уточните параметры', 'Исправьте отмеченные размеры или параметры обработки, чтобы подобрать материал.', makeButton('К параметрам', { 'data-goto': dimensionErrors.length ? 2 : 4 })));
      else if (!candidates.length) {
        list.appendChild(emptyState(visibleOrders.length ? 'В наличии нужного количества нет' : 'Подходящий раскрой не найден', visibleOrders.length ? 'Ниже показаны рассчитанные варианты, для которых потребуется заказать недостающие листы.' : 'В рассчитанных вариантах не найдена раскладка всех деталей с выбранным направлением рисунка и доступным количеством листов.'));
        if (state.grainMode === 'aligned' && report.options.some(function (o) { return o.mode === 'free' && matchesManufacturer(o); })) unavailable.appendChild(makeButton('Посмотреть варианты с поворотом', { class: 'hpl-button hpl-button-primary', 'data-grain': 'free' }));
        unavailable.appendChild(element('p', { class: 'hpl-caption', text: 'Для столешницы со стыком можно выбрать «Отдельные детали» и указать размеры каждой части.' }));
      } else if (!visible.length && !visibleOrders.length) list.appendChild(emptyState('Декор не найден', 'Измените поисковый запрос или выберите другого производителя.', makeButton('Сбросить поиск', { 'data-action': 'clear-search' })));
      renderVariantGroups(list, visible); renderVariantGroups(orderList, visibleOrders);
      var reasons = reasonStrings();
      if (!candidates.length && reasons.length) unavailable.appendChild(element('div', { class: 'hpl-inline-note' }, [
        element('div', {}, [element('strong', { text: 'Почему нет результата в наличии' }), element('ul', {}, reasons.slice(0, 5).map(function (text) { return element('li', { text: text }); }))])
      ]));
      if (state.selectedOptionId && !selectedOption && (candidates.length || orderCandidates.length)) unavailable.appendChild(element('div', { class: 'hpl-notice hpl-notice-warning' }, [
        element('strong', { text: 'Прежний состав листов сейчас не подходит' }), element('p', { text: 'Проверьте новое наличие и выберите конкретный состав листов. Материал и количество автоматически не заменены.' })
      ]));
    }
    function placementMap(option) {
      var map = Object.create(null);
      (option && option.sheets || []).forEach(function (sheet) { (sheet.placements || []).forEach(function (placement) { map[String(placement.partId)] = placement; }); });
      return map;
    }
    function partsForPlan() { return dimensionErrors.length ? [] : report && report.parts && report.parts.length ? report.parts : project && project.parts || []; }
    function partName(id) { var index = partsForPlan().findIndex(function (part) { return String(part.id) === String(id); }); return index >= 0 ? String.fromCharCode(65 + index) : String(id); }
    function arrowDefs(id) {
      return svgNode('defs', {}, [svgNode('marker', { id: id, markerWidth: 7, markerHeight: 7, refX: 6, refY: 3.5, orient: 'auto-start-reverse', markerUnits: 'strokeWidth' }, [svgNode('path', { d: 'M0 0L7 3.5L0 7Z', fill: '#263c5c' })])]);
    }
    function grainArrow(svg, x, y, width, height, axis, markerId) {
      if ((axis !== 0 && axis !== 90) || Math.min(width, height) < 20) return;
      var attrs = { stroke: '#263c5c', 'stroke-width': 2, 'vector-effect': 'non-scaling-stroke', 'marker-start': 'url(#' + markerId + ')', 'marker-end': 'url(#' + markerId + ')', opacity: .9 };
      if (axis === 0) { attrs.x1 = x + width * .27; attrs.x2 = x + width * .73; attrs.y1 = y + height * .77; attrs.y2 = attrs.y1; }
      else { attrs.x1 = x + width * .78; attrs.x2 = attrs.x1; attrs.y1 = y + height * .27; attrs.y2 = y + height * .73; }
      svg.appendChild(svgNode('line', attrs));
    }
    function planSvg(parts, option, id) {
      if (!parts.length) return element('div', { class: 'hpl-plan-empty', text: 'Схема появится после ввода корректных размеров.' });
      var rects = parts.map(function (p) { return { part: p, x: finite(p.x) || 0, y: finite(p.y) || 0, width: p.angle === 90 ? p.width : p.length, height: p.angle === 90 ? p.length : p.width }; });
      var minX = Math.min.apply(null, rects.map(function (r) { return r.x; })), minY = Math.min.apply(null, rects.map(function (r) { return r.y; }));
      var maxX = Math.max.apply(null, rects.map(function (r) { return r.x + r.width; })), maxY = Math.max.apply(null, rects.map(function (r) { return r.y + r.height; }));
      var span = Math.max(maxX - minX, maxY - minY), pad = Math.max(100, span * .075), font = Math.max(35, Math.min(95, span / 34));
      var svg = svgNode('svg', { viewBox: [minX - pad, minY - pad, maxX - minX + pad * 2, maxY - minY + pad * 2].join(' '), role: 'img', 'aria-labelledby': id + '-title', focusable: 'false' });
      svg.appendChild(svgNode('title', { id: id + '-title' }, 'Схема готовых деталей столешницы. Размеры в миллиметрах; стрелки показывают направление рисунка выбранного раскроя.'));
      svg.appendChild(arrowDefs(id + '-arrow'));
      var placements = placementMap(option);
      rects.forEach(function (r, index) {
        var p = r.part, name = partName(p.id), placement = placements[String(p.id)], group = svgNode('g');
        group.appendChild(svgNode('title', {}, 'Деталь ' + name + ': ' + number(p.length) + ' × ' + number(p.width) + ' мм'));
        group.appendChild(svgNode('rect', { x: r.x, y: r.y, width: r.width, height: r.height, rx: 2, fill: palette[index % palette.length], stroke: '#687a93', 'stroke-width': 1.5, 'vector-effect': 'non-scaling-stroke' }));
        var textSize = Math.min(font, Math.min(r.width, r.height) / 3.8);
        if (textSize >= 10) {
          group.appendChild(svgNode('text', { x: r.x + r.width / 2, y: r.y + r.height / 2 - textSize * .2, 'text-anchor': 'middle', 'font-size': textSize, 'font-weight': 700, fill: '#24334d' }, name));
          if (r.width > textSize * 7) group.appendChild(svgNode('text', { x: r.x + r.width / 2, y: r.y + r.height / 2 + textSize * 1.05, 'text-anchor': 'middle', 'font-size': textSize * .7, fill: '#5d6e87' }, number(p.length) + ' × ' + number(p.width)));
        }
        if (placement) grainArrow(group, r.x, r.y, r.width, r.height, placement.grainAxis, id + '-arrow');
        svg.appendChild(group);
      });
      svg.appendChild(svgNode('text', { x: (minX + maxX) / 2, y: minY - pad * .36, 'text-anchor': 'middle', 'font-size': font * .7, fill: '#637189' }, number(maxX - minX) + ' мм'));
      svg.appendChild(svgNode('text', { transform: 'translate(' + (minX - pad * .4) + ' ' + ((minY + maxY) / 2) + ') rotate(-90)', 'text-anchor': 'middle', 'font-size': font * .7, fill: '#637189' }, number(maxY - minY) + ' мм'));
      return svg;
    }
    function directionCaption(option) {
      if (!option) return 'Направление рисунка появится после подбора материала.';
      var map = placementMap(option), values = Object.keys(map).map(function (key) { return map[key].grainAxis; });
      return values.length && values.every(function (axis) { return axis === null; }) ? 'Декор без заданного направления.' : 'Стрелки показывают направление рисунка в готовом изделии. Совпадение прожилок на стыках не рассчитывается.';
    }
    function renderPlan() {
      var parts = partsForPlan();
      clear($('#hpl-dimension-plan')).appendChild(planSvg(parts, selectedOption, 'hpl-dimension-drawing'));
      $('#hpl-dimension-caption').textContent = directionCaption(selectedOption);
      clear($('#hpl-sidebar-plan')).appendChild(planSvg(parts, selectedOption, 'hpl-sidebar-drawing'));
    }
    function edgeDiagram(part, name) {
      var edges = normalizedEdges(part.edges), svg = svgNode('svg', { viewBox: '0 0 260 164', role: 'img', 'aria-label': 'Деталь ' + name + '. Стороны: 1 — верхняя, 2 — правая, 3 — нижняя, 4 — левая.', focusable: 'false' });
      svg.appendChild(svgNode('rect', { x: 25, y: 25, width: 210, height: 114, rx: 2, fill: '#eef2f8' }));
      [[25,25,235,25],[235,25,235,139],[235,139,25,139],[25,139,25,25]].forEach(function (line, index) {
        var clean = edges[edgeSides[index]] === 'clean';
        svg.appendChild(svgNode('line', { x1: line[0], y1: line[1], x2: line[2], y2: line[3], stroke: clean ? '#b92537' : '#7b899d', 'stroke-width': clean ? 5 : 3, 'stroke-dasharray': clean ? null : '7 5' }));
      });
      [[130,17],[248,87],[130,158],[12,87]].forEach(function (point, index) { svg.appendChild(svgNode('text', { x: point[0], y: point[1], 'text-anchor': 'middle', 'font-size': 14, 'font-weight': 700, fill: '#253854' }, index + 1)); });
      svg.appendChild(svgNode('text', { x: 130, y: 76, 'text-anchor': 'middle', 'font-size': 25, 'font-weight': 700, fill: '#253854' }, name));
      if (finite(part.length) !== null && finite(part.width) !== null) svg.appendChild(svgNode('text', { x: 130, y: 102, 'text-anchor': 'middle', 'font-size': 13, fill: '#53647e' }, number(part.length) + ' × ' + number(part.width) + ' мм'));
      return svg;
    }
    function sharedEdgePlan(parts) {
      var custom = state.shape === 'custom', width = 0, height = 0;
      var boxes = parts.map(function (p) {
        var w = p.angle === 90 ? p.width : p.length, h = p.angle === 90 ? p.length : p.width;
        width = Math.max(width, p.x + w); height = Math.max(height, p.y + h);
        return { x: p.x, y: p.y, w: w, h: h };
      });
      var scale = Math.min(560 / width, (custom ? 1100 : 490) / height);
      var svg = svgNode('svg', { viewBox: '-12 -12 ' + (width * scale + 24) + ' ' + (height * scale + 24),
        class: 'hpl-assembly', role: 'group', 'aria-label': 'Общая схема обработки, вид сверху' });
      boxes.forEach(function (b, i) {
        var p = parts[i], name = String.fromCharCode(65 + i), edges = edgeChoices(p.id);
        var x = b.x * scale, y = b.y * scale, w = b.w * scale, h = b.h * scale;
        var size = Math.min(w, h), inset = Math.min(5, size / 10);
        var group = svgNode('g', { 'data-plan-part': p.id });
        svg.appendChild(group);
        group.appendChild(svgNode('rect', { x: x, y: y, width: w, height: h, fill: ['#e7eff9','#f7edda','#daefea'][i % 3] }));
        function label(cx, cy, value, font) {
          group.appendChild(svgNode('text', { x: cx, y: cy, dy: '.35em', 'text-anchor': 'middle',
            'font-size': font, 'font-weight': 700, fill: '#203550', 'pointer-events': 'none' }, value));
        }
        label(x + w / 2, y + h / 2, name, Math.min(25, size * 0.48));
        var l = x + inset, r = x + w - inset, t = y + inset, d = y + h - inset;
        var lines = [[l,t,r,t],[r,t,r,d],[r,d,l,d],[l,d,l,t]];
        var pad = Math.min(34, size / 2);
        var outer = [[x,y],[x+w,y],[x+w,y+h],[x,y+h]];
        var inner = [[x+pad,y+pad],[x+w-pad,y+pad],[x+w-pad,y+h-pad],[x+pad,y+h-pad]];
        edgeSides.forEach(function (side, j) {
          // Side IDs stay local to the part, including after a clockwise turn.
          var pos = (j + (p.angle === 90 ? 1 : 0)) % 4, line = lines[pos], clean = edges[side] === 'clean';
          var attrs = { x1: line[0], y1: line[1], x2: line[2], y2: line[3] };
          group.appendChild(svgNode('line', Object.assign({}, attrs, { stroke: clean ? '#b92537' : '#596b83',
            'stroke-width': Math.min(clean ? 6 : 3, inset * 1.4), 'stroke-dasharray': clean ? null : '7 4' })));
          var next = (pos + 1) % 4;
          var hit = svgNode('polygon', { points: [outer[pos],outer[next],inner[next],inner[pos]].join(' '), fill: 'transparent',
            'data-plan-side': side, 'aria-pressed': clean, role: 'button', 'aria-label': name + (j + 1) + ' · ' + finishName(edges[side]) });
          hit.appendChild(svgNode('title', {}, 'Деталь ' + name + ' · ' + (j + 1) + ' · ' + finishName(edges[side])));
          hit.addEventListener('click', function () {
            var control = $$('#hpl-edge-controls button').find(function (node) {
              return node.getAttribute('data-edge-part-id') === String(p.id) && node.getAttribute('data-edge-side') === side;
            });
            if (control) control.click();
          });
          group.appendChild(hit);
          if (size >= 70 || (pos % 2 ? w : h) >= 80 && size >= 24) {
            label((line[0] + line[2]) / 2 + [0,-15,0,15][pos], (line[1] + line[3]) / 2 + [15,0,-15,0][pos], j + 1, 16);
          }
        });
      });
      return element('div', { class: 'hpl-edge-card' }, [
        element('h3', { text: custom ? 'Детали · условная раскладка' : 'Столешница в сборе · вид сверху' }),
        element('p', { class: 'hpl-caption', text: custom ? 'Места стыков для произвольных деталей не заданы.' : 'На стыке стороны соседних деталей выбираются отдельно.' }),
        svg,
        element('p', { class: 'hpl-caption' }, [
          element('strong', { class: 'hpl-clean-key', text: '━━ Чистовой рез + 2 фаски' }), '　┄┄ Черновой рез без фасок'
        ]),
        element('p', { class: 'hpl-caption', text: 'Отметьте видимые стороны на рисунке или кнопками ниже. Номера сторон следуют за поворотом детали.' })
      ]);
    }
    function renderEdges() {
      var box = clear($('#hpl-edge-controls')), notice = $('#hpl-edge-migration');
      notice.hidden = !state.edgeMigrationNotice;
      notice.textContent = 'Сохранённые размеры перенесены. Укажите чистовые стороны на схемах: прежняя обработка всего периметра больше не применяется. Пока все стороны отмечены как черновые.';
      if (!project || !Array.isArray(project.parts) || dimensionErrors.length) { box.appendChild(element('p', { class: 'hpl-caption', text: 'Сначала укажите корректные размеры деталей.' })); return; }
      var shared = project.parts.length > 1;
      if (shared) box.appendChild(sharedEdgePlan(project.parts));
      project.parts.forEach(function (part, index) {
        var name = String.fromCharCode(65 + index), edges = edgeChoices(part.id), cleanCount = edgeSides.filter(function (side) { return edges[side] === 'clean'; }).length;
        var card = element('article', { class: 'hpl-edge-card', 'data-edge-part': part.id, 'aria-labelledby': 'hpl-edge-title-' + part.id });
        card.appendChild(element('div', { class: 'hpl-edge-heading' }, [element('h3', { id: 'hpl-edge-title-' + part.id, text: 'Деталь ' + name }), element('span', { text: number(part.length) + ' × ' + number(part.width) + ' мм' })]));
        var diagram = element('div', { class: shared ? 'hpl-side-list' : 'hpl-edge-editor', role: 'group', 'aria-label': 'Обработка сторон детали ' + name });
        edgeSides.forEach(function (side, sideIndex) {
          var clean = edges[side] === 'clean', label = shared && part.angle === 90 ? edgeLabels[edgeSides[(sideIndex + 1) % 4]] + ' на схеме' : edgeLabels[side], length = edgeLength(part, side);
          diagram.appendChild(element('button', { type: 'button', class: 'hpl-edge-button hpl-edge-' + side + (clean ? ' is-clean' : ''), 'data-edge-side': side, 'data-edge-part-id': part.id,
            'aria-pressed': clean ? 'true' : 'false', 'aria-label': 'Деталь ' + name + ', сторона ' + (sideIndex + 1) + ', ' + label.toLocaleLowerCase('ru') + ', ' + number(length) + ' мм: ' + finishName(edges[side]) + '. Переключить на ' + (clean ? 'черновой рез' : 'чистовую обработку с двумя фасками') + '.' }, [
            element('strong', { text: (sideIndex + 1) + '. ' + label }), element('span', { class: 'hpl-edge-length', text: number(length) + ' мм' }),
            element('span', { class: 'hpl-edge-finish', text: clean ? 'Чистовой' : 'Черновой' }), clean ? element('small', { text: '+ 2 фаски' }) : null
          ]));
        });
        if (!shared) diagram.appendChild(element('div', { class: 'hpl-edge-center' }, [edgeDiagram(Object.assign({}, part, { edges: edges }), name)]));
        card.appendChild(diagram);
        card.appendChild(element('p', { class: 'hpl-edge-summary', text: 'Чистовых сторон: ' + cleanCount + ' · Черновых: ' + (4 - cleanCount) }));
        card.appendChild(element('div', { class: 'hpl-edge-actions' }, [
          makeButton('Все стороны черновые', { class: 'hpl-text-button', 'data-edges-all': 'rough', 'data-edge-part-id': part.id }),
          makeButton('Все стороны чистовые', { class: 'hpl-text-button', 'data-edges-all': 'clean', 'data-edge-part-id': part.id })
        ]));
        box.appendChild(card);
      });
    }
    function worksTotal() { return report && report.works ? finite(report.works.total) : null; }
    function accessoriesTotal() { return report && report.accessories ? finite(report.accessories.total) : 0; }
    function renderSummary() {
      var box = clear($('#hpl-summary')); box.appendChild(element('div', { class: 'hpl-summary-eyebrow', text: 'ВАШ РАСЧЁТ' }));
      if (selectedOption) box.appendChild(element('div', { class: 'hpl-summary-material' }, [
        productImage(productFor(selectedOption), 'hpl-summary-image'),
        element('div', {}, [element('small', { text: selectedOption.manufacturer }), element('strong', { text: selectedOption.decorName }), element('span', { text: sheetText(selectedOption.sheetCount) })])
      ]));
      else if (waitingForCatalog) box.appendChild(element('h3', { text: root.getAttribute('data-materials') === 'error' ? 'Материалы не загрузились' : 'Загружаем материалы…' }));
      else box.appendChild(element('h3', { text: localErrors.length || (report && !report.ok) ? 'Уточните параметры' : !catalog.products.length ? 'Нет доступных материалов' : 'Материал ещё не подобран' }));
      var finalQuote = step === 5 && quoteIsCurrent();
      if (step >= 3 && selectedOption) {
        var facts = element('dl', { class: 'hpl-price-breakdown' });
        facts.appendChild(element('div', { 'data-price-kind': 'material' }, [element('dt', { text: 'Материал' }), element('dd', { text: money(selectedOption.materialTotal) })]));
        if (finalQuote) {
          facts.appendChild(element('div', { 'data-price-kind': 'processing' }, [element('dt', { text: 'Обработка' }), element('dd', { text: money(worksTotal()) })]));
          facts.appendChild(element('div', { 'data-price-kind': 'accessories' }, [element('dt', { text: 'Стяжки' }), element('dd', { text: money(accessoriesTotal()) })]));
        }
        box.appendChild(facts);
      }
      if (finalQuote) box.appendChild(element('div', { class: 'hpl-summary-total', 'data-price-kind': 'total' }, [element('span', { text: 'Итого' }), element('strong', { text: money(selectedOption.total) })]));
      var status = finalQuote ? 'По актуальному каталогу и выбранным работам' : localErrors.length ? 'Исправьте отмеченные поля для полного расчёта' : step < 3 ? 'Стоимость материала появится после выбора декора' : selectedOption ? 'Стоимость обработки и общая сумма появятся после нажатия «Рассчитать»' : 'Выберите подходящий декор, чтобы увидеть стоимость материала';
      box.appendChild(element('p', { id: 'hpl-summary-status', class: 'hpl-summary-status', text: status }));
      if (selectedOption) box.appendChild(element('p', { class: 'hpl-summary-mode', text: (selectedOption.availability === 'order' ? 'Под заказ · ' : 'В наличии · ') + modeName(state.grainMode) }));
      if (step < 5 && quoteIsCurrent()) box.appendChild(makeButton('Посмотреть расчёт', { class: 'hpl-button hpl-button-outline hpl-button-full', 'data-goto': 5 }));
      if (!selectedOption && step !== 3 && !localErrors.length) box.appendChild(makeButton('К выбору материала', { class: 'hpl-button hpl-button-outline hpl-button-full', 'data-goto': 3 }));
      $('#hpl-allowance-note').textContent = 'К длине и ширине каждой детали добавляем по 4 мм: по 2 мм с каждой стороны. Между заготовками учитываем пропил 2 мм.';
    }
    function renderPerimeter() {
      var works = report && report.works || {}, clean = finite(works.cleanMeters), rough = finite(works.roughMeters);
      $('#hpl-perimeter-note').textContent = 'Чистовая обработка: ' + number(clean) + ' м; черновой рез: ' + number(rough) + ' м. Каждая сторона считается только один раз. Фаска сверху и снизу добавляется только к чистовым сторонам. Длины сторон включают припуск: +4 мм к длине и ширине готовой детали.';
      var sinkNote = $('#hpl-sink-note'); sinkNote.hidden = nvalue(state.operations.sinkGlue) <= nvalue(state.operations.sinkCutouts);
      sinkNote.textContent = 'Количество вклеек больше количества вырезов. Если вырез ещё не выполнен, добавьте его отдельной операцией.';
      var tiesNote = $('#hpl-ties-note'), count = project && project.jointCount;
      if (tiesNote) tiesNote.textContent = count === 1 ? 'Автоматически добавятся 2 упаковки стяжек.' : count === 2 ? 'Автоматически добавятся 3 упаковки стяжек.' : count === 0 ? 'Соединений нет — стяжки не добавляются.' : 'Для указанного количества соединений требуется уточнение комплектации.';
    }
    function table(headers, rows) {
      var head = element('thead', {}, [element('tr', {}, headers.map(function (text) { return element('th', { scope: 'col', text: text }); }))]), body = element('tbody');
      rows.forEach(function (cells) { body.appendChild(element('tr', {}, cells.map(function (value, index) { return element('td', { class: index === cells.length - 1 ? 'hpl-numeric' : '' }, value); }))); });
      return element('div', { class: 'hpl-table-wrap' }, [element('table', { class: 'hpl-table' }, [head, body])]);
    }
    function resultSection(title, children) { return element('section', { class: 'hpl-result-section' }, [element('h3', { text: title }), children]); }
    function showComparison(option) {
      var sameGroup = allOptions().filter(function (o) { return groupKey(o) === groupKey(option) && o.availability === option.availability; }), aligned = option.mode === 'aligned' ? option : sameGroup.find(function (o) { return o.mode === 'aligned'; }), free = option.mode === 'free' ? option : sameGroup.find(function (o) { return o.mode === 'free'; });
      var section = resultSection('Направление рисунка и стоимость', []), grid = element('div', { class: 'hpl-comparison-grid' });
      section.classList.add('hpl-print-hide');
      ['aligned', 'free'].forEach(function (mode) {
        var item = mode === 'aligned' ? aligned : free;
        grid.appendChild(element('button', { type: 'button', class: 'hpl-comparison' + (mode === state.grainMode ? ' is-selected' : ''), 'data-grain': mode, disabled: !item, 'aria-pressed': mode === state.grainMode ? 'true' : 'false' }, [
          element('strong', { text: modeName(mode) }), element('span', { text: item ? sheetText(item.sheetCount) : 'Раскрой не найден' }), element('b', { text: item ? money(item.total) : '—' }),
          element('small', { text: item ? (mode === state.grainMode ? 'Выбранный состав листов' : 'Самый недорогой рассчитанный состав') + ' · Материал, обработка и стяжки' : 'Для доступных форматов и количества' })
        ]));
      });
      section.appendChild(grid);
      var text;
      if (aligned && free) { var saving = aligned.total - free.total; text = Math.abs(saving) < .005 ? 'У показанных составов одинаковая стоимость.' : saving > 0 ? 'Показанный состав с поворотом дешевле на ' + money(saving) + '.' : 'Показанный состав с единым направлением дешевле на ' + money(-saving) + '.'; }
      else text = 'Показаны только раскладки, для которых хватает доступных заготовок.';
      section.appendChild(element('p', { class: 'hpl-caption', text: text + ' Составы листов могут различаться. При смене направления выберите состав заново. Совпадение прожилок на стыках не рассчитывается.' }));
      return section;
    }
    function sheetSvg(sheet, index) {
      var length = finite(sheet.length), width = finite(sheet.width);
      if (!(length > 0 && width > 0)) return element('p', { text: 'Размер заготовки не указан.' });
      var pad = Math.max(60, length * .035), marker = 'hpl-sheet-arrow-' + index;
      var svg = svgNode('svg', { viewBox: [-pad, -pad, length + pad * 2, width + pad * 2].join(' '), role: 'img', 'aria-labelledby': 'hpl-sheet-title-' + index, focusable: 'false' });
      svg.appendChild(svgNode('title', { id: 'hpl-sheet-title-' + index }, 'Раскрой заготовки ' + (index + 1) + ', ' + number(length) + ' × ' + number(width) + ' мм'));
      svg.appendChild(arrowDefs(marker));
      svg.appendChild(svgNode('rect', { x: 0, y: 0, width: length, height: width, fill: '#f1f3f7', stroke: '#a6b1c2', 'stroke-width': 1.5, 'vector-effect': 'non-scaling-stroke' }));
      var product = catalog.products.find(function (p) { return String(p.id) === String(sheet.productId); });
      (sheet.placements || []).forEach(function (placement) {
        var partIndex = partsForPlan().findIndex(function (p) { return String(p.id) === String(placement.partId); }), group = svgNode('g');
        group.appendChild(svgNode('title', {}, 'Деталь ' + partName(placement.partId) + ': ' + number(placement.width) + ' × ' + number(placement.height) + ' мм' + (placement.rotated ? ', повёрнута на 90°' : '')));
        group.appendChild(svgNode('rect', { x: placement.x, y: placement.y, width: placement.width, height: placement.height, fill: palette[Math.max(0, partIndex) % palette.length], stroke: '#6f8097', 'stroke-width': 1, 'vector-effect': 'non-scaling-stroke' }));
        var textSize = Math.min(length / 36, Math.min(placement.width, placement.height) / 4);
        if (textSize >= 8) group.appendChild(svgNode('text', { x: placement.x + placement.width / 2, y: placement.y + placement.height / 2, 'text-anchor': 'middle', 'font-size': textSize, 'font-weight': 700, fill: '#273952' }, partName(placement.partId)));
        if ((!product || product.directional !== false) && placement.grainAxis !== null) grainArrow(group, placement.x, placement.y, placement.width, placement.height, 0, marker);
        svg.appendChild(group);
      });
      return svg;
    }
    function worksTable() {
      var lines = report && report.works && Array.isArray(report.works.lines) ? report.works.lines : [];
      return table(['Работа', 'Объём', 'Тариф', 'Сумма'], lines.map(function (line) { return [String(line.label || line.code || ''), number(line.quantity) + ' ' + String(line.unit || ''), money(line.rate), money(line.amount)]; }));
    }
    function edgeDetails() {
      var section = resultSection('Обработка сторон деталей', [
        element('p', { class: 'hpl-caption', text: 'Номера сторон сохранены с шага 4. В таблице каждая деталь показана до поворота, длиной по горизонтали. Чистовая сторона включает две фаски — сверху и снизу. Черновой рез к ней не добавляется.' }),
        element('div', { class: 'hpl-edge-key' }, [edgeDiagram({ edges: {} }, 'Стороны')]),
        table(['Деталь', '1. Верхняя', '2. Правая', '3. Нижняя', '4. Левая'], partsForPlan().map(function (part) {
          var edges = normalizedEdges(part.edges);
          return [element('div', {}, [element('strong', { text: partName(part.id) }), element('small', { text: number(part.length) + ' × ' + number(part.width) + ' мм' })])].concat(edgeSides.map(function (side) {
            return element('div', { 'data-edge-detail': side, 'data-edge-finish': edges[side] }, [element('span', { text: finishName(edges[side]) }), element('small', { text: number(edgeLength(part, side)) + ' мм' })]);
          }));
        }))
      ]);
      section.id = 'hpl-edge-details'; section.classList.add('hpl-edge-details'); return section;
    }
    function estimateNote() {
      var branding = catalog.branding || boot.branding || {}, phone = typeof branding.telephone === 'string' ? branding.telephone.trim() : '';
      var note = element('div', { id: 'hpl-estimate-notice', class: 'hpl-estimate-notice' }, [element('p', { text: estimateNotice })]);
      if (phone) {
        var dial = phone.replace(/[^+\d]/g, '');
        note.appendChild(element('p', { class: 'hpl-estimate-contact hpl-print-hide' }, [element('span', { text: 'Специалисты FELICE: ' }), /^\+?\d{7,15}$/.test(dial) ? element('a', { href: 'tel:' + dial, text: phone }) : element('span', { text: phone })]));
      }
      return note;
    }
    function accessorySection() {
      var accessories = report && report.accessories || {}, lines = Array.isArray(accessories.lines) ? accessories.lines : [];
      var section = resultSection('Стяжки для соединений', lines.length ? [
        table(['Комплектующие', 'Количество', 'Цена упаковки', 'Сумма'], lines.map(function (line) { return [String(line.label || line.code || ''), number(line.quantity) + ' ' + String(line.unit || ''), money(line.rate), money(line.amount)]; })),
        element('p', { class: 'hpl-caption', text: project.jointCount === 1 ? 'Для одного соединения автоматически добавлены 2 упаковки стяжек.' : 'Для двух соединений автоматически добавлены 3 упаковки стяжек.' })
      ] : [element('p', { class: 'hpl-caption', text: 'Соединений нет — стяжки не добавлены.' })]);
      section.id = 'hpl-accessories'; return section;
    }
    function enteredDimensions() {
      var isCorner = state.shape === 'l' || state.shape === 'u', rows = [];
      if (state.shape === 'custom') state.customParts.forEach(function (part) {
        rows.push(['Деталь ' + partName(part.id), number(nvalue(part.length)), number(nvalue(part.width)), '1']);
      });
      else {
        var d = state.dimensions[state.shape], sides = state.shape === 'u' ? ['a', 'b', 'c'] : state.shape === 'l' ? ['a', 'b'] : ['a'];
        sides.forEach(function (side) { rows.push([isCorner ? 'Сторона ' + side.toUpperCase() : 'Деталь A', number(nvalue(d[side])), number(nvalue(d['depth' + side.toUpperCase()])), '1']); });
      }
      var section = resultSection('Ваши размеры', [
        table(['Деталь / сторона', isCorner ? 'Длина по внешнему краю, мм' : 'Длина, мм', 'Глубина / ширина, мм', 'Количество, шт.'], rows),
        element('p', { class: 'hpl-caption', text: isCorner
          ? 'Это введённые вами размеры по внешним краям. Углы учтены один раз: из длины ' + (state.shape === 'u' ? 'B и C' : 'B') + ' вычтена глубина A. Размеры отдельных готовых деталей и заготовок приведены ниже.'
          : 'Готовые размеры без припуска. К длине и глубине каждой детали при раскрое добавлено по 4 мм.' })
      ]);
      section.id = 'hpl-entered-dimensions'; return section;
    }
    function purchaseFacts(option) {
      var valid = Boolean(option && option.purchases && option.purchases.length), available = valid, orderable = valid;
      var promotional = false, regularTotal = 0, stock = [], shortage = 0;
      (option && option.purchases || []).forEach(function (purchase) {
        var product = catalog.products.find(function (item) { return String(item.id) === String(purchase.productId); });
        var quantity = finite(purchase.quantity), remaining = product && finite(product.quantity), unitPrice = finite(purchase.unitPrice);
        if (!product || !Number.isInteger(quantity) || quantity <= 0 || remaining === null || remaining < 0 || !(unitPrice > 0)) { valid = false; available = false; orderable = false; }
        var wholeStock = remaining !== null && remaining >= 0 ? Math.floor(remaining) : 0;
        var missing = Math.max(0, (quantity || 0) - wholeStock);
        if (missing > 0) { available = false; if (!product || product.orderable !== true) orderable = false; }
        shortage += missing;
        var originalPrice = product && finite(product.originalPrice);
        var special = Boolean(product && product.isSpecial === true && originalPrice !== null && unitPrice !== null && originalPrice > unitPrice + .005);
        if (special) promotional = true;
        regularTotal += (special ? originalPrice : unitPrice || 0) * (quantity || 0);
        if (product) stock.push({ productId: product.id, name: product.name || purchase.name, quantity: quantity, remaining: wholeStock,
          toOrder: missing, length: product.length, width: product.width });
      });
      return { available: available && valid, orderable: orderable && valid && shortage > 0,
        estimable: valid && (available && option.availability !== 'order' || option.availability === 'order' && orderable && shortage > 0),
        shortage: shortage, promotional: promotional, regularTotal: Math.round(regularTotal * 100) / 100, stock: stock };
    }
    function formatNames(option) {
      return (option.purchases || []).map(purchaseLabel).join(' + ');
    }
    function alternativesFor(option) {
      // Reuse complete, stock-checked layouts. Never recommend a sheet just
      // because its length or price looks suitable, and keep the chosen grain mode.
      var pool = optionsForMode().filter(function (candidate) {
        return groupKey(candidate) !== groupKey(option) && purchaseFacts(candidate).available;
      }).sort(function (a, b) { return a.total - b.total || a.sheetCount - b.sheetCount; });
      var chosen = [];
      function add(candidate) { if (candidate && !chosen.some(function (item) { return groupKey(item) === groupKey(candidate); })) chosen.push(candidate); }
      add(pool.find(function (candidate) { return candidate.manufacturer !== option.manufacturer; }));
      add(pool.find(function (candidate) { return purchaseFacts(candidate).promotional; }));
      add(pool.find(function (candidate) { return candidate.total < option.total - .005; }));
      return chosen.sort(function (a, b) { return a.total - b.total; });
    }
    function renderAlternatives(option) {
      var options = alternativesFor(option), section = resultSection('Другие варианты для ваших размеров', []);
      section.id = 'hpl-alternatives'; section.classList.add('hpl-print-hide');
      if (!options.length) {
        section.appendChild(element('p', { class: 'hpl-caption', text: 'Среди рассчитанных вариантов сейчас нет другого производителя, более дешёвого варианта или материала по акции, для которого хватает листов и сохраняется выбранное направление рисунка.' }));
        return section;
      }
      section.appendChild(element('p', { class: 'hpl-caption', text: 'Для каждого варианта найден раскрой всех ваших деталей с припусками, пропилами и режимом «' + modeName(state.grainMode) + '». Декор и внешний вид могут отличаться. Наличие проверено по каталогу; листы не резервируются.' }));
      var grid = element('div', { class: 'hpl-alternative-grid' });
      options.forEach(function (candidate) {
        var facts = purchaseFacts(candidate), product = productFor(candidate), saving = option.total - candidate.total;
        var badges = element('div', { class: 'hpl-alternative-badges' });
        if (candidate.manufacturer !== option.manufacturer) badges.appendChild(element('span', { class: 'hpl-best-badge', text: 'Другой производитель' }));
        if (facts.promotional) badges.appendChild(element('span', { class: 'hpl-promotion-badge', text: 'Акция на материал' }));
        var card = element('article', { class: 'hpl-alternative-card', 'data-alternative-id': candidate.id }, [
          badges,
          element('div', { class: 'hpl-alternative-heading' }, [productImage(product, 'hpl-result-image'), element('div', {}, [
            element('span', { class: 'hpl-manufacturer-name', text: candidate.manufacturer }), element('h4', { text: candidate.decorName || (product && product.name) || 'Компакт-плита HPL' })
          ])]),
          element('p', { class: 'hpl-alternative-meta', text: sheetText(candidate.sheetCount) + ' · ' + formatNames(candidate) }),
          element('p', { class: 'hpl-alternative-price', text: 'Материал: ' + money(candidate.materialTotal) })
        ]);
        if (facts.promotional) card.appendChild(element('p', { class: 'hpl-caption' }, [
          'Материал без акции: ', element('s', { text: money(facts.regularTotal) }), '. Скидка на выбранные листы: ' + money(facts.regularTotal - candidate.materialTotal) + '.'
        ]));
        card.appendChild(element('p', { class: 'hpl-alternative-price', text: 'Общий итог: ' + money(candidate.total) }));
        card.appendChild(element('p', { class: 'hpl-alternative-saving' + (saving < -.005 ? ' is-more-expensive' : ''), text: Math.abs(saving) < .005 ? 'Та же итоговая стоимость' : saving > 0 ? 'Дешевле выбранного на ' + money(saving) : 'Дороже выбранного на ' + money(-saving) }));
        card.appendChild(element('ul', { class: 'hpl-alternative-stock' }, facts.stock.map(function (item) {
          return element('li', { text: item.name + ': нужно ' + number(item.quantity) + ' шт., в наличии ' + number(item.remaining) + ' шт.' });
        })));
        card.appendChild(makeButton('Выбрать этот вариант', { class: 'hpl-button hpl-button-outline hpl-button-full', 'data-option-id': candidate.id, 'data-alternative': '1' }));
        grid.appendChild(card);
      });
      section.appendChild(grid); return section;
    }
    function renderResults() {
      var box = clear($('#hpl-result'));
      if (!quoteIsCurrent()) {
        box.appendChild(emptyState('Расчёт ещё не выполнен', 'Укажите размеры, выберите декор и все нужные работы. Затем нажмите «Рассчитать» на шаге обработки.',
          makeButton(state.selectedGroup ? 'К обработке' : 'К материалам', { class: 'hpl-button hpl-button-primary', 'data-goto': state.selectedGroup ? 4 : 3 })));
        return;
      }
      var option = selectedOption, product = productFor(option);
      box.appendChild(estimateNote());
      box.appendChild(element('div', { id: 'hpl-selected-material', class: 'hpl-result-material', tabindex: '-1' }, [
        productImage(product, 'hpl-result-image'), element('div', {}, [element('span', { class: 'hpl-manufacturer-name', text: option.manufacturer }), element('h3', { text: option.decorName }), element('p', { text: 'Компакт-плита HPL 12 мм · ' + sheetText(option.sheetCount) }), element('span', { class: 'hpl-availability-badge' + (option.availability === 'order' ? ' is-order' : ''), 'data-result-availability': option.availability || 'in_stock', text: option.availability === 'order' ? 'Под заказ' : 'В наличии' })]),
        makeButton('Изменить материал', { class: 'hpl-text-button hpl-print-hide', 'data-goto': 3 })
      ]));
      box.appendChild(element('div', { class: 'hpl-result-totals' }, [
        element('div', { 'data-price-kind': 'material' }, [element('span', { text: 'Материал' }), element('strong', { text: money(option.materialTotal) })]),
        element('div', { 'data-price-kind': 'processing' }, [element('span', { text: 'Обработка' }), element('strong', { text: money(worksTotal()) })]),
        element('div', { 'data-price-kind': 'accessories' }, [element('span', { text: 'Стяжки' }), element('strong', { text: money(accessoriesTotal()) })]),
        element('div', { class: 'hpl-result-grand-total', 'data-price-kind': 'total' }, [element('span', { text: 'Итого' }), element('strong', { text: money(option.total) })])
      ]));
      box.appendChild(enteredDimensions());
      box.appendChild(renderAlternatives(option));
      box.appendChild(showComparison(option));
      box.appendChild(resultSection('Материал к покупке', [
        table(['Товар / формат', 'Количество', 'Цена', 'Сумма'], (option.purchases || []).map(function (purchase) {
          var p = catalog.products.find(function (item) { return String(item.id) === String(purchase.productId); }), url = p && safeUrl(p.url);
          var title = url ? element('a', { href: url, target: '_blank', rel: 'noopener noreferrer', text: purchase.name }) : element('span', { text: purchase.name });
          var name = element('div', {}, [title]);
          if (p) name.appendChild(element('small', { text: number(p.length) + ' × ' + number(p.width) + ' × ' + number(p.thickness) + ' мм' }));
          var stock = p && finite(p.quantity), available = stock === null ? 0 : Math.floor(stock), missing = Math.max(0, Number(purchase.quantity) - available);
          name.appendChild(element('small', { 'data-purchase-stock': purchase.productId, text: 'Нужно ' + number(purchase.quantity) + ' шт. · В наличии ' + number(available) + ' шт.' + (missing ? ' · Под заказ ' + number(missing) + ' шт.' : '') }));
          return [name, number(purchase.quantity) + ' шт.', money(purchase.unitPrice), money(purchase.amount)];
        })),
        element('p', { class: 'hpl-caption', text: 'Стоимость материала рассчитана по целым выбранным товарным заготовкам из каталога.' + (option.availability === 'order' ? ' Это оценка варианта под заказ: текущего остатка недостаточно. Поставка, срок и окончательная цена требуют подтверждения специалистами.' : ' На момент расчёта указанного остатка достаточно. Материалы не резервируются.') })
      ]));
      box.appendChild(resultSection('Обработка', [
        worksTable(),
        element('p', { class: 'hpl-caption', text: 'Чистовая обработка: ' + number(report.works.cleanMeters) + ' м; черновой рез: ' + number(report.works.roughMeters) + ' м. Каждая сторона учтена один раз. В длины сторон включён припуск: +4 мм к длине и ширине детали. Две фаски посчитаны только на выбранных чистовых сторонах.' }),
        element('div', { class: 'hpl-table-total' }, [element('span', { text: 'Обработка, всего' }), element('strong', { text: money(worksTotal()) })])
      ]));
      box.appendChild(edgeDetails());
      box.appendChild(accessorySection());
      var parts = partsForPlan();
      box.appendChild(resultSection('Готовые детали и припуски', [
        table(['Деталь', 'Готовый размер, мм', 'Заготовка, мм', 'Количество, шт.'], parts.map(function (part) {
          return [partName(part.id), number(part.length) + ' × ' + number(part.width), number(part.blankLength == null ? part.length + 4 : part.blankLength) + ' × ' + number(part.blankWidth == null ? part.width + 4 : part.blankWidth), '1'];
        })),
        element('div', { class: 'hpl-plan hpl-result-plan' }, [planSvg(parts, option, 'hpl-result-drawing')]),
        element('p', { class: 'hpl-caption', text: directionCaption(option) })
      ]));
      var layouts = resultSection('Раскладка на заготовках', [
        element('p', { class: 'hpl-caption', text: 'На схеме показаны детали с припуском. Пропил между соседними заготовками — 2 мм. Цвет и буква связывают деталь с готовой схемой выше.' })
      ]);
      (option.sheets || []).forEach(function (sheet, index) {
        layouts.appendChild(element('div', { class: 'hpl-sheet-card' }, [
          element('div', { class: 'hpl-sheet-heading' }, [element('strong', { text: 'Заготовка ' + (index + 1) + ' · ' + number(sheet.length) + ' × ' + number(sheet.width) + ' мм' }), element('span', { text: money(sheet.price) })]),
          element('div', { class: 'hpl-sheet-drawing' }, [sheetSvg(sheet, index)]),
          element('p', { class: 'hpl-caption', text: (sheet.placements || []).map(function (placement) { return partName(placement.partId) + ': ' + number(placement.width) + ' × ' + number(placement.height) + ' мм' + (placement.rotated ? ' · поворот 90°' : ''); }).join('; ') })
        ]));
      });
      if (finite(option.wasteAreaMm2) !== null) layouts.appendChild(element('p', { class: 'hpl-caption', text: 'Остатки и технологические потери: ' + number(option.wasteAreaMm2 / 1000000) + ' м². Эта площадь включает припуски и пропилы.' }));
      layouts.appendChild(element('p', { class: 'hpl-caption', text: 'Показана найденная раскладка среди рассчитанных вариантов. Схема служит для оценки количества материала и стоимости.' }));
      box.appendChild(layouts);
      if (Array.isArray(report.warnings) && report.warnings.length) box.appendChild(element('div', { class: 'hpl-notice hpl-notice-warning' }, [
        element('strong', { text: 'Примечания к расчёту' }), element('ul', {}, report.warnings.slice(0, 6).map(function (text) { return element('li', { text: String(text) }); }))
      ]));
      box.appendChild(element('div', { class: 'hpl-result-actions hpl-print-hide' }, [
        makeButton('Печать / сохранить PDF', { class: 'hpl-button hpl-button-primary', 'data-action': 'print', disabled: printPreparing }), makeButton('Изменить обработку', { 'data-goto': 4 })
      ]));
      box.appendChild(element('p', { id: 'hpl-print-status', class: 'hpl-notice hpl-print-hide', role: 'status', hidden: true }));
      box.appendChild(element('p', { class: 'hpl-caption', text: 'Цены и наличие проверены по каталогу сайта при расчёте. Размеры сохраняются в браузере; после изменения параметров или повторного открытия страницы нажмите «Рассчитать» ещё раз. Доставка и монтаж на месте не включены.' }));
    }
    function renderNavigation() {
      root.setAttribute('data-step', String(step));
      var list = clear($('#hpl-step-list'));
      steps.forEach(function (label, index) {
        var n = index + 1;
        list.appendChild(element('li', { class: n === step ? 'is-active' : n < greatestStep ? 'is-complete' : '' }, [
          element('button', { type: 'button', 'data-goto': n, disabled: n === 5 && (!quoteIsCurrent() || calculating || refreshing), 'aria-current': n === step ? 'step' : null }, [element('span', { class: 'hpl-step-number', text: n }), element('span', { class: 'hpl-step-name', text: label })])
        ]));
      });
      $$('[data-step-panel]').forEach(function (panel) { panel.hidden = Number(panel.getAttribute('data-step-panel')) !== step; });
      $$('[data-action="previous"]').forEach(function (button) { button.disabled = step === 1; });
      $$('[data-action="next"]').forEach(function (button) {
        button.hidden = step === 5;
        button.disabled = calculating || refreshing || (step === 3 && !selectedOption);
        button.textContent = step === 4 ? (calculating ? 'Рассчитываем…' : 'Рассчитать') : 'Дальше: ' + (steps[step] || '').toLocaleLowerCase('ru');
      });
      $$('[data-step-progress]').forEach(function (label) { label.textContent = step + ' / 5'; });
    }
    function renderDynamic() {
      renderValidation(); renderCatalogAvailability(); renderCatalog(); renderPlan(); renderEdges(); renderPerimeter(); renderResults(); renderSummary(); updateChoiceStates(); renderNavigation();
    }
    function announce(text) { $('#hpl-live').textContent = text; }
    function goTo(next, focus) {
      if (next < 1 || next > 5) return;
      if (calculationTimer) recalculate();
      if (next === 5 && !quoteIsCurrent()) { announce('Выберите все параметры и нажмите «Рассчитать» на шаге обработки.'); return; }
      if (next > 2 && dimensionErrors.length) { goTo(2, false); $('#hpl-dim-errors').focus(); announce('Проверьте размеры деталей.'); return; }
      if (next >= 3 && waitingForCatalog) next = 3;
      if (next >= 3 && geometryOnly && !waitingForCatalog) {
        geometryOnly = false;
        recalculate();
      }
      if (next === 4 && !selectedOption && !operationErrors.length) { goTo(3); announce('Сначала выберите декор и состав листов.'); return; }
      step = next; greatestStep = Math.max(greatestStep, step); renderNavigation(); renderSummary();
      if (focus !== false) {
        $('#hpl-step-title-' + step).focus({ preventScroll: true });
        var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        $('.hpl-steps').scrollIntoView({ block: 'start', behavior: reduceMotion ? 'auto' : 'smooth' });
      }
    }
    function nextId(items, prefix) { var used = items.map(function (item) { return item.id; }), n = 1; while (used.indexOf(prefix + n) !== -1) n++; return prefix + n; }
    function refreshNotice(text, warning) {
      var box = $('#hpl-catalog-notice'); box.hidden = !text; box.classList.toggle('hpl-notice-warning', Boolean(warning)); box.textContent = text || '';
    }
    function refreshCatalog(forCalculation) {
      if (waitingForCatalog) return Promise.resolve(false);
      if (refreshing) return Promise.resolve(false);
      invalidateQuote();
      if (!catalogUrl) { recalculate(); return Promise.resolve(true); }
      refreshing = true;
      renderDynamic();
      $$('[data-action="refresh"]').forEach(function (button) { button.disabled = true; button.textContent = 'Обновляем…'; });
      refreshNotice('Проверяем наличие, цены материалов и прайс обработки.', false);
      refreshController = typeof AbortController !== 'undefined' ? new AbortController() : null;
      var timeout = setTimeout(function () { if (refreshController) refreshController.abort(); }, 15000);
      var request = { credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } }; if (refreshController) request.signal = refreshController.signal;
      return fetch(catalogUrl, request).then(function (response) {
        if (!response.ok) throw new Error('HTTP ' + response.status); return response.json();
      }).then(function (data) {
        catalog = readCatalog(data.catalog || data); catalogRevision++;
        renderManufacturers(); renderWorkControls(); recalculate();
        refreshNotice('Цены и наличие обновлены в ' + new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' }).format(new Date()) + '.', false);
        announce(forCalculation ? 'Каталог получен. Проверяем расчёт.' : 'Каталог обновлён. Для итоговой суммы нажмите «Рассчитать».');
        return true;
      }).catch(function () {
        invalidateQuote(); renderDynamic();
        refreshNotice('Не удалось проверить актуальные цены и наличие. Итоговый расчёт недоступен. Проверьте соединение и нажмите «Рассчитать» ещё раз.', true);
        announce('Не удалось обновить каталог.');
        return false;
      }).finally(function () {
        clearTimeout(timeout); refreshing = false; refreshController = null;
        $$('[data-action="refresh"]').forEach(function (button) { button.disabled = false; button.textContent = 'Обновить каталог'; });
        renderNavigation();
      });
    }
    function checkQuoteInputs() {
      if (dimensionErrors.length) { goTo(2, false); $('#hpl-dim-errors').focus(); announce('Проверьте размеры деталей.'); return false; }
      if (operationErrors.length || (report && !report.ok)) { goTo(4, false); $('#hpl-work-errors').focus(); announce('Проверьте параметры обработки.'); return false; }
      if (!selectedOption || !purchaseFacts(selectedOption).estimable) { goTo(3); announce('Выберите подходящий декор и конкретный состав листов.'); return false; }
      return true;
    }
    function calculateQuote() {
      if (waitingForCatalog || calculating || refreshing) return;
      invalidateQuote(); recalculate();
      if (!checkQuoteInputs()) return;
      var requestedInputs = quoteInputsKey();
      calculating = true; renderNavigation();
      refreshCatalog(true).then(function (loaded) {
        if (!loaded) return;
        // A customer can edit or leave the step while the request is pending.
        // The successful response must never approve a different set of inputs.
        if (step !== 4 || quoteInputsKey() !== requestedInputs) {
          refreshNotice('Каталог обновлён. Параметры изменились: завершите выбор и нажмите «Рассчитать» ещё раз.', false);
          return;
        }
        recalculate();
        if (!checkQuoteInputs()) return;
        confirmedQuoteKey = quoteKey(); renderDynamic(); goTo(5);
        announce('Расчёт готов. Материал, обработка, стяжки и общая сумма показаны отдельно.');
      }).finally(function () { calculating = false; renderNavigation(); });
    }
    function clearPrint() {
      printSequence++; printPreparing = false;
      if (printTimer) { clearTimeout(printTimer); printTimer = null; }
      document.body.classList.remove('felice-hpl-print');
      var old = document.getElementById('felice-hpl-printout'); if (old) old.remove();
      $$('[data-action="print"]').forEach(function (button) { button.disabled = false; });
      if (printFocus && printFocus.isConnected) printFocus.focus({ preventScroll: true });
      printFocus = null;
    }
    function printNotice(text, warning) {
      var notice = $('#hpl-print-status');
      if (notice) { notice.hidden = !text; notice.textContent = text; notice.classList.toggle('hpl-notice-warning', Boolean(warning)); }
      if (text) announce(text);
    }
    function waitPrintImage(img, milliseconds) {
      return new Promise(function (resolve) {
        var timer, finished = false;
        function done(ok) {
          if (finished) return; finished = true; clearTimeout(timer);
          img.removeEventListener('load', loaded); img.removeEventListener('error', failed); resolve(ok);
        }
        function loaded() { done(img.naturalWidth > 0); }
        function failed() { done(false); }
        img.addEventListener('load', loaded); img.addEventListener('error', failed);
        timer = setTimeout(failed, milliseconds);
        if (img.complete) done(img.naturalWidth > 0);
      });
    }
    function printResult() {
      if (printPreparing) return;
      recalculate();
      if (step !== 5 || !quoteIsCurrent()) { announce('Для печати завершите выбор параметров и нажмите «Рассчитать».'); return; }
      clearPrint();
      var branding = catalog.branding || boot.branding || {}, logoUrl = safeUrl(branding.logo);
      var telephone = typeof branding.telephone === 'string' ? branding.telephone.trim() : '';
      if (!logoUrl || !telephone) { printNotice('Для печати не получены логотип или телефон магазина. Повторите расчёт, затем попробуйте напечатать его ещё раз.', true); return; }
      printPreparing = true;
      var sequence = printSequence;
      $$('[data-action="print"]').forEach(function (button) { button.disabled = true; });
      printNotice('Подготавливаем фирменный расчёт к печати…', false);
      var content = $('#hpl-result').cloneNode(true), renamed = {};
      content.id = 'felice-hpl-print-result';
      printFocus = $('#hpl-result [data-action="print"]');
      // Only the chosen estimate is printed. Recommendations and controls
      // must not look like additional purchases or alternative invoice totals.
      content.querySelectorAll('.hpl-print-hide').forEach(function (node) { node.remove(); });
      content.querySelectorAll('[id]').forEach(function (node) { var id = node.id; renamed[id] = id + '-print'; node.id = renamed[id]; });
      content.querySelectorAll('*').forEach(function (node) {
        ['marker-start', 'marker-end', 'aria-labelledby'].forEach(function (name) {
          var value = node.getAttribute(name); if (!value) return;
          Object.keys(renamed).forEach(function (id) { value = value.replace('url(#' + id + ')', 'url(#' + renamed[id] + ')'); if (value === id) value = renamed[id]; }); node.setAttribute(name, value);
        });
      });
      content.querySelectorAll('img').forEach(function (img) { img.loading = 'eager'; img.decoding = 'sync'; });
      var logo = element('img', { class: 'hpl-print-logo', src: logoUrl, alt: String(branding.name || 'FELICE'), loading: 'eager', decoding: 'sync' });
      var website = safeUrl(branding.website), websiteText = '';
      if (website) { try { websiteText = new URL(website).hostname; } catch (e) {} }
      var printHeader = element('header', { class: 'hpl-print-header' }, [
        element('div', { class: 'hpl-print-logo-wrap' }, [logo]),
        element('div', { class: 'hpl-print-contacts' }, [
          element('strong', { class: 'hpl-print-telephone', text: telephone }),
          websiteText ? element('span', { text: websiteText }) : null
        ])
      ]);
      var printBody = element('td', { class: 'hpl-print-body' }, [
        element('h1', { text: 'Расчёт столешницы' }),
        element('p', { class: 'hpl-caption', text: 'Сформирован ' + new Intl.DateTimeFormat('ru-RU', { dateStyle: 'long', timeStyle: 'short' }).format(new Date()) + '.' }), content
      ]);
      var printout = element('div', { id: 'felice-hpl-printout', class: 'felice-hpl hpl-print-document' }, [
        element('table', { class: 'hpl-print-layout', role: 'presentation' }, [
          element('thead', { class: 'hpl-print-repeat' }, [element('tr', {}, [element('td', {}, [printHeader])])]),
          element('tbody', {}, [element('tr', {}, [printBody])])
        ])
      ]);
      document.body.appendChild(printout);
      var imagePromises = [waitPrintImage(logo, 12000)];
      content.querySelectorAll('img').forEach(function (img) { imagePromises.push(waitPrintImage(img, 6000)); });
      Promise.all(imagePromises).then(function (images) {
        if (sequence !== printSequence) return;
        if (!images[0]) { clearPrint(); printNotice('Не удалось загрузить фирменный логотип для печати. Проверьте соединение и повторите попытку.', true); return; }
        printNotice('', false); document.body.classList.add('felice-hpl-print');
        // The outer table repeats only its brand header on every printed page.
        // Its body remains one estimate; the browser handles all page breaks.
        // Wait for images and a painted frame before opening the native dialog.
        requestAnimationFrame(function () { requestAnimationFrame(function () {
          if (sequence !== printSequence) return;
          printTimer = setTimeout(clearPrint, 300000);
          try { window.print(); } catch (e) { clearPrint(); printNotice('Не удалось открыть печать. Повторите попытку.', true); }
        }); });
      });
    }
    root.addEventListener('click', function (event) {
      var button = event.target.closest('button');
      if (!button || !root.contains(button) || button.disabled) return;
      var shape = button.getAttribute('data-shape');
      if (shape) {
        if (shape === state.shape) { goTo(2); return; }
        state.shape = shape; renderShapeControls(); renderDimensionControls(); renderJointControls(); recalculate(); goTo(2); return;
      }
      if (button.hasAttribute('data-goto')) { goTo(Number(button.getAttribute('data-goto'))); return; }
      if (button.hasAttribute('data-grain')) {
        var nextMode = button.getAttribute('data-grain') === 'free' ? 'free' : 'aligned';
        if (nextMode !== state.grainMode) { state.grainMode = nextMode; state.selectedOptionId = ''; state.selectedGroup = ''; state.materialChosen = false; }
        recalculate(); goTo(3, false); announce('Выбран режим: ' + modeName(state.grainMode) + '. Выберите состав листов.'); return;
      }
      if (button.hasAttribute('data-edge-side') || button.hasAttribute('data-edges-all')) {
        var edgePartId = button.getAttribute('data-edge-part-id'), edgeSide = button.getAttribute('data-edge-side'), allFinish = button.getAttribute('data-edges-all');
        if (!project || !project.parts.some(function (part) { return String(part.id) === edgePartId; })) return;
        var values = edgeChoices(edgePartId);
        if (allFinish === 'clean' || allFinish === 'rough') edgeSides.forEach(function (side) { values[side] = allFinish; });
        else if (edgeSides.indexOf(edgeSide) >= 0) values[edgeSide] = values[edgeSide] === 'clean' ? 'rough' : 'clean';
        else return;
        setEdgeChoices(edgePartId, values); recalculate();
        var focusEdge = $$('#hpl-edge-controls button').find(function (node) { return node.getAttribute('data-edge-part-id') === edgePartId && (edgeSide ? node.getAttribute('data-edge-side') === edgeSide : node.getAttribute('data-edges-all') === allFinish); });
        if (focusEdge) focusEdge.focus({ preventScroll: true });
        announce(edgeSide ? 'Сторона ' + (edgeSides.indexOf(edgeSide) + 1) + ' · ' + finishName(values[edgeSide]) + '.' : 'Все стороны детали: ' + finishName(allFinish) + '.'); return;
      }
      if (button.hasAttribute('data-option-id')) {
        var option = allOptions().find(function (item) { return String(item.id) === button.getAttribute('data-option-id'); });
        if (option) {
          var alternative = button.hasAttribute('data-alternative');
          var keepQuote = alternative && step === 5 && quoteIsCurrent() && option.mode === state.grainMode && purchaseFacts(option).available;
          if (!keepQuote) invalidateQuote();
          else if (printPreparing || document.getElementById('felice-hpl-printout')) clearPrint();
          if (alternative) {
            if (state.manufacturer) state.manufacturer = option.manufacturer;
            state.search = ''; $('#hpl-decor-search').value = ''; renderManufacturers();
          }
          state.selectedGroup = groupKey(option); state.selectedOptionId = String(option.id); state.materialChosen = true; selectCurrentOption();
          if (keepQuote) confirmedQuoteKey = quoteKey();
          renderDynamic(); save();
          var replacement = alternative ? $('#hpl-selected-material') : $$('#hpl-material-list [data-option-id], #hpl-order-list [data-option-id]').find(function (node) { return node.getAttribute('data-option-id') === String(option.id); });
          if (replacement) replacement.focus({ preventScroll: true });
          announce('Выбран состав листов для декора ' + option.decorName + (option.availability === 'order' ? ', под заказ' : ', в наличии') + (keepQuote ? '. Итоговый расчёт обновлён.' : '. Стоимость материала показана.'));
        }
        return;
      }
      if (button.hasAttribute('data-focus-field')) { var field = document.getElementById(button.getAttribute('data-focus-field')); if (field) field.focus(); return; }
      var partId = button.getAttribute('data-remove-part') || button.getAttribute('data-copy-part') || button.getAttribute('data-rotate-part');
      if (partId) {
        var part = state.customParts.find(function (p) { return p.id === partId; }); if (!part) return;
        if (button.hasAttribute('data-remove-part') && state.customParts.length > 1) { state.customParts = state.customParts.filter(function (p) { return p.id !== partId; }); delete state.edgesByShape.custom[partId]; }
        if (button.hasAttribute('data-copy-part') && state.customParts.length < 20) { var copy = clone(part); copy.id = nextId(state.customParts, 'T'); state.customParts.push(copy); state.edgesByShape.custom[copy.id] = normalizedEdges(state.edgesByShape.custom[partId]); }
        if (button.hasAttribute('data-rotate-part')) part.angle = part.angle === 90 ? 0 : 90;
        renderDimensionControls(); recalculate(); return;
      }
      if (button.hasAttribute('data-add-hole')) {
        if (state.operations.holes.length >= 20) return;
        var newHole = { id: nextId(state.operations.holes, 'H'), kind: button.getAttribute('data-add-hole'), diameter: '35', count: '1' };
        state.operations.holes.push(newHole); renderHoles(); recalculate(); document.getElementById('hpl-hole-' + newHole.id + '-diameter').focus(); return;
      }
      if (button.hasAttribute('data-remove-hole')) { state.operations.holes = state.operations.holes.filter(function (hole) { return hole.id !== button.getAttribute('data-remove-hole'); }); renderHoles(); recalculate(); return; }
      switch (button.getAttribute('data-action')) {
        case 'next': if (step === 4) calculateQuote(); else { recalculate(); goTo(step + 1); } break;
        case 'previous': goTo(step - 1); break;
        case 'refresh': refreshCatalog(); break;
        case 'print': printResult(); break;
        case 'clear-search': state.search = ''; $('#hpl-decor-search').value = ''; renderCatalog(); save(); break;
        case 'add-part':
          if (state.customParts.length >= 20) return;
          var newPart = { id: nextId(state.customParts, 'T'), length: '1200', width: '600', angle: 0 };
          state.customParts.push(newPart); renderDimensionControls(); recalculate(); document.getElementById('hpl-part-' + newPart.id + '-length').focus(); break;
      }
    });
    root.addEventListener('input', function (event) {
      var input = event.target;
      if (input.id === 'hpl-decor-search') { state.search = input.value.slice(0, 200); renderCatalog(); save(); return; }
      if (input.hasAttribute('data-dimension')) { state.dimensions[state.shape][input.getAttribute('data-dimension')] = input.value; scheduleCalculation(); return; }
      if (input.hasAttribute('data-part-field')) {
        var part = state.customParts.find(function (p) { return p.id === input.getAttribute('data-part-id'); });
        if (part) { part[input.getAttribute('data-part-field')] = input.value; scheduleCalculation(); } return;
      }
      if (input.hasAttribute('data-operation')) { state.operations[input.getAttribute('data-operation')] = input.value; scheduleCalculation(); return; }
      if (input.hasAttribute('data-joint-count')) { state.customJointCount = input.value; scheduleCalculation(); return; }
      if (input.hasAttribute('data-hole-field') && input.tagName !== 'SELECT') {
        var hole = state.operations.holes.find(function (h) { return h.id === input.getAttribute('data-hole-id'); });
        if (hole) { hole[input.getAttribute('data-hole-field')] = input.value; scheduleCalculation(); }
      }
    });
    root.addEventListener('change', function (event) {
      var input = event.target;
      if (input.id === 'hpl-manufacturer') {
        var previousGroup = state.selectedGroup;
        state.manufacturer = input.value;
        if (selectedOption && !matchesManufacturer(selectedOption)) state.selectedGroup = '';
        if (state.selectedGroup && !allOptions().some(function (o) { return groupKey(o) === state.selectedGroup && matchesManufacturer(o); })) state.selectedGroup = '';
        if (!state.selectedGroup) { state.materialChosen = false; state.selectedOptionId = ''; }
        if (previousGroup !== state.selectedGroup) invalidateQuote();
        selectCurrentOption(); renderDynamic(); save(); return;
      }
      if (input.id === 'hpl-joint-type') { state.jointType = input.value === 'right' ? 'right' : 'euro'; recalculate(); return; }
      if (input.hasAttribute('data-hole-field') && input.tagName === 'SELECT') {
        var hole = state.operations.holes.find(function (h) { return h.id === input.getAttribute('data-hole-id'); });
        if (hole && own(holeKinds, input.value)) { hole.kind = input.value; recalculate(); }
      }
    });
    root.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && event.target.tagName === 'INPUT' && event.target.type !== 'search') {
        event.preventDefault();
        if (step === 4) calculateQuote(); else { recalculate(); if (step < 5) goTo(step + 1); }
      }
    });
    window.addEventListener('afterprint', clearPrint);
    window.addEventListener('pagehide', function () { save(); clearPrint(); });
    if (deferred) {
      var pendingNote = element('p', { class: 'hpl-notice hpl-pending-materials', role: 'status', text: 'Загружаем декоры, цены и остатки…' });
      $('#hpl-material-list').before(pendingNote);
      root.setAttribute('data-materials', 'loading');
      deferred.attach = function (data) {
        var nextUrl = safeUrl(data.catalog_url || data.catalogUrl, true);
        if (!nextUrl) throw new Error('Не получен адрес проверки цен. Повторите загрузку.');
        catalog = readCatalog(data.catalog);
        boot = data; catalogUrl = nextUrl; catalogRevision++;
        waitingForCatalog = false;
        root.setAttribute('data-materials', 'ready');
        pendingNote.remove();
        $$('[data-action="refresh"]').forEach(function (b) { b.hidden = false; });
        renderManufacturers(); renderCatalogAvailability();
        // Do not rebuild fields, move focus, or navigate when the response arrives.
        if (step >= 3) { geometryOnly = false; recalculate(); }
        else renderSummary();
      };
      deferred.status = function (value) {
        root.setAttribute('data-materials', value);
        pendingNote.hidden = value === 'error';
        renderSummary();
      };
    }
    renderShapeControls(); renderDimensionControls(); renderGrainControls(); renderManufacturers(); renderWorkControls(); recalculate();
    return true;
  }
  function prepare(root) {
    var deferred = {};
    return start(root, deferred) && deferred.attach ? deferred : null;
  }
  window.FeliceHplEditor = Object.assign({}, window.FeliceHplEditor || {}, { init: start, prepare: prepare });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { start(); }, { once: true });
  start();
}());
