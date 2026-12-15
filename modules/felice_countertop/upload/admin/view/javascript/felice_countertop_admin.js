/* FELICE HPL admin 0.2.5 */
(function () {
  'use strict';
  function ready() {
    var root = document.getElementById('felice-hpl-admin');
    var node = document.getElementById('felice-hpl-admin-bootstrap');
    if (!root || !node) return;
    var boot;
    try { boot = JSON.parse(node.textContent); } catch (e) { return; }
    if (window.location.hash === '#felice-hpl-updates' && boot.installerUrl) {
      window.location.replace(boot.installerUrl);
      return;
    }
    var body = document.querySelector('#hpl-overrides tbody');
    var rows = Array.prototype.slice.call(body.querySelectorAll('tr[data-row]'));
    var next = rows.reduce(function (n, row) { return Math.max(n, Number(row.getAttribute('data-row')) + 1); }, 0);
    function field(index, key, type, attributes) {
      return '<input class="form-control" name="override_rows[' + index + '][' + key + ']" type="' + type + '" ' + (attributes || '') + '>';
    }
    function add(productId) {
      if (body.querySelectorAll('tr').length >= 80) {
        window.alert('В форме можно сохранить до 80 исключений. Обычно достаточно исправить несколько отдельных карточек.');
        return;
      }
      var id = Number(productId) || '';
      var found = Array.prototype.find.call(body.querySelectorAll('input[name$="[product_id]"]'), function (input) {
        return id !== '' && Number(input.value) === id;
      });
      if (found) { found.focus(); return; }
      var index = next++;
      var row = document.createElement('tr');
      row.setAttribute('data-row', String(index));
      row.innerHTML = '<td>' + field(index, 'product_id', 'number', 'min="1" aria-label="ID товара"') + '</td>' +
        '<td>' + field(index, 'length', 'number', 'min="10" max="50000" step="1" aria-label="Длина"') + '</td>' +
        '<td>' + field(index, 'width', 'number', 'min="10" max="50000" step="1" aria-label="Ширина"') + '</td>' +
        '<td>' + field(index, 'decorName', 'text', 'maxlength="160" aria-label="Название декора"') + '</td>' +
        '<td>' + field(index, 'decorKey', 'text', 'maxlength="120" aria-label="Группа декора"') + '</td>' +
        '<td>' + field(index, 'finish', 'text', 'maxlength="160" aria-label="Отделка"') + '</td>' +
        '<td><select class="form-control" name="override_rows[' + index + '][directional]" aria-label="Направление рисунка">' +
        '<option value="">Авто</option><option value="1">Есть направление</option><option value="0">Без направления</option></select></td>' +
        '<td><select class="form-control" name="override_rows[' + index + '][enabled]" aria-label="Доступность">' +
        '<option value="">Авто</option><option value="1">Включать</option><option value="0">Исключить</option></select></td>' +
        '<td><button type="button" class="btn btn-danger btn-sm" data-remove-override aria-label="Удалить исключение"><i class="fa fa-trash"></i></button></td>';
      body.appendChild(row);
      var input = row.querySelector('input');
      input.value = id;
      input.focus();
    }
    document.getElementById('hpl-add-override').addEventListener('click', function () { add(''); });
    body.addEventListener('click', function (event) {
      var button = event.target.closest('[data-remove-override]');
      if (button) button.closest('tr').remove();
    });
    var search = document.getElementById('hpl-product-search');
    var results = document.getElementById('hpl-search-results');
    var timer = null, aborter = null;
    search.addEventListener('input', function () {
      clearTimeout(timer);
      if (aborter) aborter.abort();
      var query = search.value.trim();
      results.textContent = '';
      if (query.length < 2) return;
      timer = setTimeout(function () {
        aborter = new AbortController();
        var url = new URL(boot.searchUrl, window.location.href);
        url.searchParams.set('q', query);
        results.textContent = 'Поиск…';
        fetch(url.toString(), { credentials: 'same-origin', signal: aborter.signal })
          .then(function (response) {
            if (!response.ok) throw new Error('HTTP ' + response.status);
            return response.json();
          })
          .then(function (data) {
            if (data.error) throw new Error(data.error);
            results.textContent = '';
            if (!data.length) results.textContent = 'Товары Arcobaleno/Этерно не найдены.';
            data.forEach(function (product) {
              var button = document.createElement('button');
              button.type = 'button';
              button.className = 'btn btn-default btn-block';
              button.style.textAlign = 'left';
              button.style.whiteSpace = 'normal';
              button.textContent = product.name + ' · ID ' + product.product_id + ' · остаток ' + product.quantity;
              button.addEventListener('click', function () {
                add(product.product_id);
                results.textContent = '';
                search.value = '';
              });
              results.appendChild(button);
            });
          })
          .catch(function (error) {
            if (error.name !== 'AbortError') results.textContent = 'Не удалось выполнить поиск: ' + error.message;
          });
      }, 250);
    });
    root.addEventListener('submit', function (event) {
      var form = event.target;
      var message = form.getAttribute('data-hpl-confirm');
      if (message && !window.confirm(message)) {
        event.preventDefault();
        return;
      }
      Array.prototype.forEach.call(form.querySelectorAll('button[type="submit"]'), function (button) {
        button.disabled = true;
      });
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ready);
  else ready();
})();
