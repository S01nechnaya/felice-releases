(function () {
  'use strict';

  if (window.FeliceHplCategory) {
    window.FeliceHplCategory.scan();
    return;
  }

  var current = null;
  var assets = Object.create(null);
  var scanQueued = false;

  function normalized(value) { return String(value || '').replace(/\s+/g, ' ').trim(); }
  function connected(node) { return !!node && document.documentElement.contains(node); }
  function sameOrigin(value) {
    var url = new URL(value, document.baseURI);
    if (url.origin !== window.location.origin || !/^https?:$/.test(url.protocol)) {
      throw new Error('Не удалось проверить адрес загрузки калькулятора.');
    }
    return url.href;
  }

  // The actual Prostore category has its H1 and breadcrumb menu in main > .breadcrumbs.
  // Move only our wrapper, and only when that heading exactly matches this server-selected category.
  function place(state) {
    var title = normalized(state.root.getAttribute('data-category-title'));
    var breadcrumbs = document.querySelectorAll('main .breadcrumbs');
    for (var i = 0; i < breadcrumbs.length; i++) {
      var heading = breadcrumbs[i].querySelector('h1');
      if (title && heading && normalized(heading.textContent) === title && !state.wrapper.contains(breadcrumbs[i])) {
        if (breadcrumbs[i].nextElementSibling !== state.wrapper) {
          breadcrumbs[i].parentNode.insertBefore(state.wrapper, breadcrumbs[i].nextSibling);
        }
        state.wrapper.classList.add('container-fluid', 'hpl-category-wrap--wide');
        state.productsTarget = state.wrapper.nextElementSibling;
        return;
      }
    }
    // Native OpenCart fallback: keep content_top, or place just after its own matching heading.
    var content = state.wrapper.parentNode;
    if (content && content.id === 'content') {
      var headings = content.querySelectorAll('h1, h2');
      for (var j = 0; j < headings.length; j++) {
        if (headings[j].parentNode === content && normalized(headings[j].textContent) === title) {
          content.insertBefore(state.wrapper, headings[j].nextSibling);
          break;
        }
      }
    }
    state.productsTarget = document.querySelector('.catalog__content') || document.querySelector('#product-category .product-layout');
  }

  function asset(url, type) {
    url = sameOrigin(url);
    var key = type + ':' + url;
    if (assets[key]) return assets[key];
    // The category already loads the shared category/editor stylesheet. Reuse
    // that exact versioned URL instead of appending a second stylesheet link.
    var existing = null;
    if (type === 'style') {
      var links = document.querySelectorAll('link[rel~="stylesheet"][href]');
      for (var i = 0; i < links.length; i++) {
        if (!links[i].disabled && links[i].href === url) {
          if (links[i].sheet) {
            assets[key] = Promise.resolve();
            return assets[key];
          }
          existing = links[i];
          break;
        }
      }
    }
    assets[key] = new Promise(function (resolve, reject) {
      var element = existing || document.createElement(type === 'style' ? 'link' : 'script');
      var timer, settled = false;
      function finish(error) {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        element.removeEventListener('load', loaded);
        element.removeEventListener('error', failed);
        if (error) {
          if (element.parentNode) element.parentNode.removeChild(element);
          delete assets[key];
          reject(error);
        } else {
          resolve();
        }
      }
      function loaded() { finish(); }
      function failed() { finish(new Error('Не удалось загрузить файлы калькулятора. Повторите попытку.')); }
      element.addEventListener('load', loaded);
      element.addEventListener('error', failed);
      if (!existing) {
        if (type === 'style') {
          element.rel = 'stylesheet';
          element.href = url;
        } else {
          element.src = url;
          element.async = false;
        }
      }
      timer = window.setTimeout(function () { finish(new Error('Загрузка калькулятора заняла слишком много времени. Повторите попытку.')); }, 25000);
      if (!existing) document.head.appendChild(element);
    });
    return assets[key];
  }

  function loadAssets(spec) {
    if (!spec || !Array.isArray(spec.styles) || !Array.isArray(spec.scripts)
      || spec.styles.length !== 1 || spec.scripts.length !== 2) {
      return Promise.reject(new Error('Ответ калькулятора неполный. Обновите страницу и повторите попытку.'));
    }
    var styles = Promise.all(spec.styles.map(function (url) { return asset(url, 'style'); }));
    // Dynamic classic scripts with async=false download in parallel and execute
    // in insertion order. Do not wait for core.js to finish before sending editor.js.
    return Promise.all([styles].concat(spec.scripts.map(function (url) { return asset(url, 'script'); })));
  }

  function requestFragment(url) {
    var controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    var timer = controller ? window.setTimeout(function () { controller.abort(); }, 30000) : null;
    var options = { credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } };
    if (controller) options.signal = controller.signal;
    return fetch(sameOrigin(url), options).then(function (response) {
      return response.json().then(function (payload) {
        if (!response.ok || !payload || payload.error) {
          throw new Error(payload && typeof payload.error === 'string'
            ? payload.error.slice(0, 400) : 'Не удалось получить калькулятор. Повторите попытку.');
        }
        return payload;
      });
    }).then(function (payload) {
      window.clearTimeout(timer);
      return payload;
    }, function (error) {
      window.clearTimeout(timer);
      throw error;
    });
  }

  function mount(state, payload) {
    if (typeof payload.html !== 'string' || payload.html.length > 2000000) {
      throw new Error('Ответ калькулятора неполный. Обновите страницу и повторите попытку.');
    }
    // Parse the trusted same-origin Twig fragment inertly; append only its editor and JSON bootstrap.
    // Product names and prices remain JSON data, never HTML built from catalogue values.
    var fragment = new DOMParser().parseFromString(payload.html, 'text/html');
    var root = fragment.getElementById('felice-hpl');
    var bootstrap = fragment.getElementById('felice-hpl-bootstrap');
    if (!root || root.tagName !== 'DIV' || root.getAttribute('data-embedded') !== '1'
      || root.querySelector('script') || !bootstrap || bootstrap.type !== 'application/json') {
      throw new Error('Не удалось открыть интерфейс калькулятора. Обновите страницу.');
    }
    var data = JSON.parse(bootstrap.textContent);
    if (!data || !data.catalog || !Array.isArray(data.catalog.products)) {
      throw new Error('Не удалось получить доступные материалы. Повторите попытку.');
    }
    var json = document.createElement('script');
    json.id = 'felice-hpl-bootstrap';
    json.type = 'application/json';
    json.textContent = bootstrap.textContent;
    state.deferred.attach(data);
    state.content.appendChild(json);
  }

  function scrollTo(node, focus) {
    if (!node || !connected(node)) return;
    var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    node.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
    if (focus) {
      var hadTabindex = node.hasAttribute('tabindex');
      if (!hadTabindex) node.setAttribute('tabindex', '-1');
      node.focus({ preventScroll: true });
      if (!hadTabindex) node.addEventListener('blur', function remove() { node.removeAttribute('tabindex'); node.removeEventListener('blur', remove); });
    }
  }

  // The first choice needs no network. Keep it stationary until a customer
  // chooses a shape, even if the scripts or the catalog arrive mid-click.
  function showShapes(state) {
    if (state.picker || state.started) return;
    var picker = document.createElement('div');
    picker.className = 'felice-hpl hpl-quick';
    picker.innerHTML = '<div class="hpl-section-top"><span class="hpl-step-label">ШАГ 1 ИЗ 5</span>' +
      '<h2 tabindex="-1">Какая у вас столешница?</h2><p>Выберите форму, чтобы указать размеры.</p></div>' +
      '<div class="hpl-shape-grid" role="group" aria-label="Форма столешницы"></div>';
    var grid = picker.lastElementChild;
    var savedShape = '';
    try {
      var draft = JSON.parse(localStorage.getItem('felice_hpl_inputs_v2_' + window.location.hostname + '_0'));
      if (draft && (draft.schema === 2 || draft.schema === 3)) savedShape = draft.shape;
    } catch (ignore) {}
    [
      ['straight', 'Прямая', 'Одна поверхность', 'M12 25H108V53H12Z'],
      ['l', 'Г-образная', 'Один стык', 'M18 10H103V34H42V68H18Z'],
      ['u', 'П-образная', 'Два стыка', 'M12 12H108V68H85V35H35V68H12Z'],
      ['island', 'Остров', 'Широкая поверхность', 'M21 15H99V63H21Z'],
      ['custom', 'Отдельные детали', 'Набор прямоугольников', 'M9 10H76V33H9ZM9 45H51V68H9ZM86 10H109V68H86Z']
    ].forEach(function (item) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'hpl-shape-card';
      button.setAttribute('data-start-shape', item[0]);
      button.innerHTML = '<svg viewBox="0 0 120 78" aria-hidden="true"><path d="' + item[3] +
        '" fill="currentColor" fill-opacity=".11" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>' +
        '<strong>' + item[1] + '</strong><span>' + (savedShape === item[0] ? 'Продолжить расчёт' : item[2]) + '</span>';
      button.addEventListener('click', function () {
        state.choice = item[0];
        Array.prototype.forEach.call(grid.children, function (node) { node.classList.toggle('is-selected', node === button); });
        if (!state.editor && state.error.hidden) {
          state.status.textContent = 'Открываем поля размеров…';
          state.status.hidden = false;
        }
        enterDimensions(state);
      });
      grid.appendChild(button);
    });
    state.picker = picker;
    state.panel.insertBefore(picker, state.status);
  }

  function enterDimensions(state) {
    if (!state.editor || !state.choice || state.started) return;
    var button = state.editor.querySelector('[data-shape="' + state.choice + '"]');
    if (!button) return;
    state.started = true;
    state.picker.remove();
    state.picker = null;
    state.status.hidden = true;
    state.content.hidden = false;
    button.click();
  }

  function prepareEditor(state) {
    if (state.editor) return;
    if (document.getElementById('felice-hpl') || !window.FeliceHplEditor || !window.FeliceHplEditor.prepare) {
      throw new Error('Не удалось запустить калькулятор. Обновите страницу.');
    }
    var editor = document.createElement('div');
    editor.id = 'felice-hpl';
    editor.setAttribute('data-version', state.root.getAttribute('data-version'));
    editor.setAttribute('data-embedded', '1');
    editor.setAttribute('data-heading', 'Расчёт столешницы HPL 12 мм');
    state.content.appendChild(editor);
    var deferred = window.FeliceHplEditor.prepare(editor);
    if (!deferred) {
      editor.remove();
      throw new Error('Не удалось открыть интерфейс калькулятора. Обновите страницу.');
    }
    state.editor = editor;
    state.deferred = deferred;
    editor.querySelector('#hpl-material-list').before(state.error);
    state.status.hidden = true;
    enterDimensions(state);
  }

  function ready(state) {
    state.root.setAttribute('data-state', 'ready');
    state.open.textContent = 'Продолжить расчёт →';
    state.root.dispatchEvent(new CustomEvent('felice:hpl:ready', { bubbles: true }));
  }

  function load(state) {
    if (state.pending) return state.pending;
    state.root.setAttribute('data-state', 'loading');
    state.error.hidden = true;
    if (state.editor) state.deferred.status('loading');
    if (!state.started) state.content.hidden = true;
    var version = state.root.getAttribute('data-version');
    var prefix = 'catalog/view/javascript/felice_countertop/';
    var files = {styles: [prefix + 'style.css?v=' + encodeURIComponent(version)],
      scripts: [prefix + 'core.js?v=' + encodeURIComponent(version),
        prefix + 'editor.js?v=' + encodeURIComponent(version)]};
    // Start the interface independently. A failed catalog must not discard
    // dimensions or interrupt a user already editing them.
    var interfaceReady = loadAssets(files).then(function () { prepareEditor(state); });
    var fragment = requestFragment(state.root.getAttribute('data-fragment-url')).then(
      function (payload) { return { payload: payload }; },
      function (error) { return { error: error }; }
    );
    state.pending = Promise.all([interfaceReady, fragment]).then(function (results) {
      if (results[1].error) throw results[1].error;
      mount(state, results[1].payload);
      ready(state);
      state.pending = null;
    }).catch(function (error) {
      state.pending = null;
      state.root.setAttribute('data-state', 'error');
      state.status.hidden = true;
      state.error.hidden = false;
      state.message.textContent = error && error.name === 'AbortError'
        ? 'Сервер отвечает дольше обычного. Повторите загрузку.'
        : error instanceof SyntaxError ? 'Сервер вернул неполный ответ. Повторите загрузку.'
        : error instanceof TypeError ? 'Не удалось связаться с сервером. Проверьте соединение и повторите загрузку.'
        : error && error.message ? error.message : 'Не удалось загрузить калькулятор. Повторите попытку.';
      if (state.editor) state.deferred.status('error');
    });
    return state.pending;
  }

  function expand(state) {
    state.panel.hidden = false;
    state.root.classList.add('is-open');
    state.open.hidden = true;
    state.open.setAttribute('aria-expanded', 'true');
    showShapes(state);
    if (state.root.getAttribute('data-state') === 'idle') load(state);
    scrollTo(state.panel, true);
  }

  function collapse(state, products) {
    state.panel.hidden = true;
    state.root.classList.remove('is-open');
    state.open.hidden = false;
    state.open.setAttribute('aria-expanded', 'false');
    if (products && state.productsTarget && !state.wrapper.contains(state.productsTarget)) {
      scrollTo(state.productsTarget, true);
    } else {
      scrollTo(state.open, true);
    }
  }

  function bind(root) {
    if (current && connected(current.root)) {
      if (current.root !== root) {
        var duplicate = root.closest('.hpl-category-wrap') || root;
        if (duplicate.parentNode) duplicate.parentNode.removeChild(duplicate);
      }
      return;
    }
    var state = {
      root: root, wrapper: root.closest('.hpl-category-wrap') || root,
      open: root.querySelector('#felice-hpl-open'), panel: root.querySelector('#felice-hpl-inline'),
      content: root.querySelector('#felice-hpl-inline-content'), status: root.querySelector('#felice-hpl-inline-status'),
      error: root.querySelector('#felice-hpl-inline-error'), message: root.querySelector('#felice-hpl-inline-message'),
      pending: null, productsTarget: null
    };
    if (!state.open || !state.panel || !state.content || !state.error || !state.status || !state.message) return;
    current = state;
    place(state);
    state.open.hidden = false;
    state.open.addEventListener('click', function () { expand(state); });
    root.querySelector('#felice-hpl-collapse').addEventListener('click', function () { collapse(state, false); });
    root.querySelector('#felice-hpl-products').addEventListener('click', function () { collapse(state, true); });
    root.querySelector('#felice-hpl-retry').addEventListener('click', function () { load(state); });
    root.setAttribute('data-hpl-bound', '1');
  }

  function scan() {
    var roots = document.querySelectorAll('#felice-hpl-category');
    for (var i = 0; i < roots.length; i++) bind(roots[i]);
  }

  function start() {
    scan();
    if (typeof MutationObserver === 'undefined' || !document.body) return;
    new MutationObserver(function (mutations) {
      for (var i = 0; i < mutations.length; i++) {
        for (var j = 0; j < mutations[i].addedNodes.length; j++) {
          var node = mutations[i].addedNodes[j];
          if (node.nodeType === 1 && (node.id === 'felice-hpl-category' || node.querySelector('#felice-hpl-category'))) {
            if (!scanQueued) {
              scanQueued = true;
              window.setTimeout(function () { scanQueued = false; scan(); }, 0);
            }
            return;
          }
        }
      }
    }).observe(document.body, { childList: true, subtree: true });
  }

  window.FeliceHplCategory = { scan: scan };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
}());
