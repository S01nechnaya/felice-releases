/*
 * FELICE HPL calculator 0.2.4.
 * Millimetres; prices are compared and summed in kopecks.
 * Deterministic bounded guillotine search, without a global-optimum claim.
 */
(function (root, factory) {
  'use strict';
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.FeliceHplCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  var VERSION = '0.2.4', EPS = 0.0000001, MAX_PARTS = 20;
  var DEFAULT_RATES = {
    rough: 310, clean: 520, chamfer: 250, sinkCutout: 2900, sinkGlue: 4000,
    hobCutout: 2900, hobGroove: 2900, euroJoint: 2800, rightJoint: 1800,
    holeSmall: 200, holeMedium: 284, holeLarge: 480,
    groove: 380, bevel: 612, milling: 1004, water: 2240
  };
  var DEFAULT_SETTINGS = {
    kerf: 2, allowance: 2, maxParts: MAX_PARTS,
    beamWidth: 32, searchNodes: 8000, partChoices: 3
  };
  function number(value) {
    if (typeof value !== 'number' && typeof value !== 'string') return NaN;
    if (typeof value === 'string' && !value.trim()) return NaN;
    var n = Number(value);
    return Number.isFinite(n) ? n : NaN;
  }
  function own(object, name) { return Object.prototype.hasOwnProperty.call(object, name); }
  function given(object, name, fallback) { return own(object, name) ? object[name] : fallback; }
  function round(value, digits) {
    var factor = Math.pow(10, digits);
    return Math.round((value + Number.EPSILON) * factor) / factor;
  }
  function cents(value) { return Math.round((value + Number.EPSILON) * 100); }
  function text(value) { return typeof value === 'string' ? value.trim() : ''; }
  function key(value) { return text(value).toLowerCase().replace(/ё/g, 'е').replace(/\s+/g, ' '); }
  function axis(value) { return ((value % 180) + 180) % 180; }
  function compareText(a, b) { return a < b ? -1 : a > b ? 1 : 0; }
  function emptyOperations() {
    return {sinkCutouts: 0, sinkGlue: 0, hobCutouts: 0, hobGrooves: 0, holes: [],
      grooveMeters: 0, bevelMeters: 0, millingMeters: 0, waterSections: 0};
  }

  function preset(shape, dimensions) {
    var d = dimensions && typeof dimensions === 'object' ? dimensions : {};
    var type = String(shape || 'straight').toLowerCase();
    // Older saved projects have one shared depth. Explicit per-side values,
    // including invalid/empty ones, must never be replaced by that fallback.
    var legacyDepth = given(d, 'depth', type === 'island' ? 900 : 600);
    var depthA = number(given(d, 'depthA', legacyDepth));
    var depthB = number(given(d, 'depthB', legacyDepth));
    var depthC = number(given(d, 'depthC', legacyDepth));
    var a = number(given(d, 'a', type === 'island' ? 1800 : 2400));
    var b = number(given(d, 'b', 1800)), c = number(given(d, 'c', 1800));
    var finish = given(d, 'finish', 'clean');
    var parts = [{id: 'T1', length: a, width: depthA, x: 0, y: 0,
      angle: 0, quantity: 1, finish: finish}];
    if (type === 'l' || type === 'u') {
      parts.push({id: 'T2', length: b - depthA, width: depthB,
        x: 0, y: depthA, angle: 90, quantity: 1, finish: finish});
    }
    if (type === 'u') {
      parts.push({id: 'T3', length: c - depthA, width: depthC,
        x: a - depthC, y: depthA, angle: 90, quantity: 1, finish: finish});
    }
    return {shape: type, parts: parts, jointType: 'euro',
      jointCount: type === 'u' ? 2 : type === 'l' ? 1 : 0,
      grainMode: 'aligned', operations: emptyOperations()};
  }

  function holeBand(diameter) {
    if (diameter >= 3 && diameter <= 10) return 'holeSmall';
    if (diameter >= 12 && diameter <= 20) return 'holeMedium';
    if (diameter >= 25 && diameter <= 60) return 'holeLarge';
    return null;
  }

  function normalizeProject(project, maxParts) {
    var errors = [], warnings = [], expanded = [], baseParts = [];
    if (!project || typeof project !== 'object' || Array.isArray(project)) {
      return {ok: false, errors: ['Не задан проект столешницы.'], warnings: [], parts: [], project: null};
    }
    var shape = given(project, 'shape', 'custom');
    if (['straight', 'l', 'u', 'island', 'custom'].indexOf(shape) < 0) errors.push('Неизвестная форма столешницы.');
    var input = Array.isArray(project.parts) ? project.parts : [];
    if (!input.length) errors.push('Добавьте хотя бы одну деталь столешницы.');
    if (input.length > maxParts) errors.push('Допустимо не более ' + maxParts + ' деталей, включая повторения.');
    var ids = new Set(), reserved = new Set();
    input.forEach(function (part) { if (part && typeof part.id === 'string') reserved.add(part.id.trim()); });
    var totalCount = 0;
    input.slice(0, MAX_PARTS + 1).forEach(function (part, index) {
      if (!part || typeof part !== 'object' || Array.isArray(part)) {
        errors.push('Некорректная деталь № ' + (index + 1) + '.'); return;
      }
      var id = text(part.id);
      if (!id || id.length > 80 || /[\u0000-\u001f]/.test(id) || ids.has(id)) {
        errors.push('У каждой детали должен быть свой непустой идентификатор.'); id = 'detail-' + (index + 1);
      }
      ids.add(id);
      var length = number(part.length), width = number(part.width);
      if (!(length > 0 && length <= 100000 && width > 0 && width <= 100000)) {
        errors.push(id + ': длина и ширина должны быть положительными размерами в миллиметрах.');
      }
      var x = number(given(part, 'x', 0)), y = number(given(part, 'y', 0));
      if (!Number.isFinite(x) || !Number.isFinite(y) || Math.abs(x) > 1000000 || Math.abs(y) > 1000000) {
        errors.push(id + ': некорректное положение на схеме.');
      }
      var angle = number(given(part, 'angle', 0));
      if (angle !== 0 && angle !== 90) errors.push(id + ': допустимый угол детали на схеме — 0° или 90°.');
      var quantity = number(given(part, 'quantity', 1));
      if (!Number.isInteger(quantity) || quantity < 1 || quantity > maxParts) {
        errors.push(id + ': количество должно быть целым числом от 1 до ' + maxParts + '.'); quantity = 1;
      }
      totalCount += quantity;
      var finish = given(part, 'finish', 'clean');
      if (finish !== 'clean' && finish !== 'rough') errors.push(id + ': выберите чистовую или черновую обработку.');
      var normalized = {id: id, length: length, width: width, x: x, y: y,
        angle: angle, quantity: quantity, finish: finish};
      baseParts.push(normalized);
      for (var copy = 0; copy < quantity && expanded.length < maxParts; copy++) {
        var copyId = id;
        if (copy > 0) {
          var suffix = copy + 1; copyId = id + '#' + suffix;
          while (reserved.has(copyId)) copyId = id + '#' + (++suffix);
          reserved.add(copyId);
        }
        expanded.push(Object.assign({}, normalized, {id: copyId, sourceId: id, copyIndex: copy, quantity: 1}));
      }
    });
    if (totalCount > maxParts && input.length <= maxParts) errors.push('Допустимо не более ' + maxParts + ' деталей, включая повторения.');
    // In L/U presets the first side spans both corner areas. Side depths must
    // stay within that outside length; a U also needs an opening between arms.
    if (shape === 'l' && baseParts.length === 2 && baseParts[0].angle === 0 && baseParts[1].angle === 90 &&
        baseParts[1].width > baseParts[0].length + EPS) {
      errors.push('Для Г-образной формы глубина B не может быть больше длины стороны A.');
    }
    if (shape === 'u' && baseParts.length === 3 && baseParts[0].angle === 0 && baseParts[1].angle === 90 && baseParts[2].angle === 90 &&
        baseParts[0].length <= baseParts[1].width + baseParts[2].width + EPS) {
      errors.push('Для П-образной формы сторона A должна быть больше суммы глубин B и C, чтобы между деталями оставался проём.');
    }
    // x/y are the upper-left corner of the assembled bounding rectangle.
    // Quantities represent copies, not new overlapping assembled geometry.
    for (var i = 0; i < baseParts.length; i++) {
      for (var j = i + 1; j < baseParts.length; j++) {
        var a = baseParts[i], b = baseParts[j];
        var aw = a.angle === 90 ? a.width : a.length, ah = a.angle === 90 ? a.length : a.width;
        var bw = b.angle === 90 ? b.width : b.length, bh = b.angle === 90 ? b.length : b.width;
        if (Math.min(a.x + aw, b.x + bw) - Math.max(a.x, b.x) > EPS &&
            Math.min(a.y + ah, b.y + bh) - Math.max(a.y, b.y) > EPS) {
          errors.push(a.id + ' и ' + b.id + ': детали на собранной схеме пересекаются; угол нельзя учитывать дважды.');
        }
      }
    }
    var grainMode = given(project, 'grainMode', 'aligned');
    if (grainMode !== 'aligned' && grainMode !== 'free') errors.push('Выберите режим направления рисунка.');
    var jointType = given(project, 'jointType', 'euro');
    if (jointType !== 'euro' && jointType !== 'right') errors.push('Неизвестный тип соединения.');
    function count(value, label) {
      var n = number(value);
      if (!Number.isInteger(n) || n < 0 || n > 1000) { errors.push(label + ': укажите целое количество от 0 до 1000.'); return 0; }
      return n;
    }
    function meters(value, label) {
      var n = number(value);
      if (!Number.isFinite(n) || n < 0 || n > 10000) { errors.push(label + ': укажите неотрицательную длину в метрах.'); return 0; }
      return n;
    }
    var jointCount = count(given(project, 'jointCount', 0), 'Соединения');
    var raw = project.operations && typeof project.operations === 'object' ? project.operations : {};
    var operations = {
      sinkCutouts: count(given(raw, 'sinkCutouts', 0), 'Вырезы под мойку'),
      sinkGlue: count(given(raw, 'sinkGlue', 0), 'Приклейка мойки'),
      hobCutouts: count(given(raw, 'hobCutouts', 0), 'Вырезы под варочную панель'),
      hobGrooves: count(given(raw, 'hobGrooves', 0), 'Пазы под варочную панель'),
      holes: [],
      grooveMeters: meters(given(raw, 'grooveMeters', 0), 'Паз / четверть'),
      bevelMeters: meters(given(raw, 'bevelMeters', 0), 'Скос торца 45°'),
      millingMeters: meters(given(raw, 'millingMeters', 0), 'Фрезеровка'),
      waterSections: count(given(raw, 'waterSections', 0), 'Водостоки')
    };
    var holes = given(raw, 'holes', []);
    if (!Array.isArray(holes) || holes.length > 100) errors.push('Некорректный список отверстий.');
    else holes.forEach(function (hole, index) {
      if (!hole || typeof hole !== 'object') { errors.push('Некорректное отверстие № ' + (index + 1) + '.'); return; }
      var n = count(given(hole, 'count', 1), 'Отверстие № ' + (index + 1));
      if (!n) return;
      var diameter = number(hole.diameter);
      if (!holeBand(diameter)) errors.push('Для отверстия Ø ' + (Number.isFinite(diameter) ? diameter : '?') + ' мм нет тарифа: допустимы 3–10, 12–20 или 25–60 мм.');
      var kind = given(hole, 'kind', 'other');
      if (['tap', 'dispenser', 'other'].indexOf(kind) < 0) errors.push('Неизвестное назначение отверстия № ' + (index + 1) + '.');
      operations.holes.push({kind: kind, diameter: diameter, count: n});
    });
    return {ok: errors.length === 0, errors: errors, warnings: warnings, parts: expanded,
      project: {shape: shape, parts: baseParts, grainMode: grainMode, jointType: jointType,
        jointCount: jointCount, operations: operations}};
  }

  function validateProject(project) {
    var result = normalizeProject(project, MAX_PARTS);
    return {ok: result.ok, errors: result.errors, warnings: result.warnings, parts: result.parts};
  }

  function normalizeSettings(catalog, override, errors) {
    var settings = Object.assign({}, DEFAULT_SETTINGS,
      catalog && catalog.settings && typeof catalog.settings === 'object' ? catalog.settings : {},
      override && typeof override === 'object' ? override : {});
    ['kerf', 'allowance'].forEach(function (name) {
      settings[name] = number(settings[name]);
      if (!Number.isFinite(settings[name]) || settings[name] < 0 || settings[name] > 20) errors.push('Некорректная настройка «' + (name === 'kerf' ? 'пропил' : 'припуск на сторону') + '».');
    });
    settings.maxParts = number(settings.maxParts);
    if (!Number.isInteger(settings.maxParts) || settings.maxParts < 1 || settings.maxParts > MAX_PARTS) errors.push('Лимит деталей должен быть целым числом от 1 до ' + MAX_PARTS + '.');
    [['beamWidth', 4, 64], ['searchNodes', 200, 20000], ['partChoices', 1, 4]].forEach(function (spec) {
      var n = number(settings[spec[0]]);
      settings[spec[0]] = Number.isFinite(n) ? Math.min(spec[2], Math.max(spec[1], Math.floor(n))) : DEFAULT_SETTINGS[spec[0]];
    });
    return settings;
  }

  function normalizeRates(catalog, errors) {
    var rates = Object.assign({}, DEFAULT_RATES);
    var supplied = catalog && catalog.rates && typeof catalog.rates === 'object' ? catalog.rates : {};
    Object.keys(DEFAULT_RATES).forEach(function (name) {
      var value = number(given(supplied, name, rates[name]));
      if (!Number.isFinite(value) || value < 0 || value > 10000000) errors.push('Некорректный тариф услуги: ' + name + '.');
      else rates[name] = cents(value) / 100;
    });
    return rates;
  }

  function workEstimate(project, parts, rates) {
    var lines = [], totalCents = 0, clean = 0, rough = 0;
    parts.forEach(function (part) {
      var perimeter = 2 * (part.blankLength + part.blankWidth) / 1000;
      if (part.finish === 'rough') rough += perimeter; else clean += perimeter;
    });
    clean = round(clean, 6); rough = round(rough, 6);
    function add(code, label, quantity, unit, rate) {
      if (!(quantity > 0)) return;
      quantity = round(quantity, 6);
      var amountCents = Math.round(quantity * cents(rate) + EPS);
      lines.push({code: code, label: label, quantity: quantity, unit: unit, rate: rate, amount: amountCents / 100});
      totalCents += amountCents;
    }
    add('rough', 'Черновой рез — периметр заготовок', rough, 'м', rates.rough);
    add('clean', 'Чистовой рез — периметр заготовок', clean, 'м', rates.clean);
    add('chamfer_top', 'Фаска сверху — периметр заготовок', clean, 'м', rates.chamfer);
    add('chamfer_bottom', 'Фаска снизу — периметр заготовок', clean, 'м', rates.chamfer);
    var op = project.operations;
    add('sink_cutout', 'Вырез под мойку', op.sinkCutouts, 'шт.', rates.sinkCutout);
    add('sink_glue', 'Приклейка мойки', op.sinkGlue, 'шт.', rates.sinkGlue);
    add('hob_cutout', 'Вырез под варочную панель', op.hobCutouts, 'шт.', rates.hobCutout);
    add('hob_groove', 'Паз под варочную панель', op.hobGrooves, 'шт.', rates.hobGroove);
    if (project.jointType === 'right') add('joint_right', 'Готовый угловой стык 90°', project.jointCount, 'стык', rates.rightJoint);
    else add('joint_euro', 'Готовый стык — еврозапил', project.jointCount, 'стык', rates.euroJoint);
    var holeRows = new Map();
    op.holes.forEach(function (hole) {
      var rowKey = hole.kind + ':' + hole.diameter, row = holeRows.get(rowKey);
      if (row) row.count += hole.count; else holeRows.set(rowKey, Object.assign({}, hole));
    });
    holeRows.forEach(function (hole) {
      var description = hole.kind === 'tap' ? ' под кран' : hole.kind === 'dispenser' ? ' под дозатор' : '';
      add('hole_' + hole.kind + '_' + hole.diameter, 'Отверстие' + description + ' Ø ' + hole.diameter + ' мм', hole.count, 'шт.', rates[holeBand(hole.diameter)]);
    });
    add('groove', 'Паз / четверть', op.grooveMeters, 'м', rates.groove);
    add('bevel', 'Скос торца 45°', op.bevelMeters, 'м', rates.bevel);
    add('milling', 'Фрезеровка по шаблону', op.millingMeters, 'м', rates.milling);
    add('water', 'Водостоки', op.waterSections, 'секция', rates.water);
    return {lines: lines, total: totalCents / 100, perimeterM: round(clean + rough, 6)};
  }

  function manufacturer(value) {
    var name = key(value);
    if (name === 'arcobaleno' || name === 'аркобалено') return 'Arcobaleno';
    if (name === 'eterno' || name === 'этерно') return 'Этерно';
    return null;
  }

  function catalogGroups(catalog, warnings) {
    var products = catalog && Array.isArray(catalog.products) ? catalog.products : [];
    var duplicateIds = new Set(), seen = new Set();
    products.forEach(function (p) {
      if (!p || p.id === undefined || p.id === null) return;
      var id = String(p.id);
      if (seen.has(id)) duplicateIds.add(id);
      seen.add(id);
    });
    var groups = new Map(), excluded = 0;
    products.forEach(function (p) {
      if (!p || typeof p !== 'object') { excluded++; return; }
      var brand = manufacturer(p.manufacturer);
      var length = number(p.length), width = number(p.width), thickness = number(p.thickness);
      var quantity = Math.floor(number(p.quantity)), price = number(p.price);
      var validId = (typeof p.id === 'number' && Number.isInteger(p.id) && p.id > 0) || (typeof p.id === 'string' && p.id.trim());
      if (!validId || duplicateIds.has(String(p.id)) || !brand || thickness !== 12 ||
          !(length > 0 && length <= 100000 && width > 0 && width <= 100000) ||
          !(quantity > 0) || !(price > 0 && price <= 1000000000) || cents(price) <= 0) {
        excluded++; return;
      }
      var decor = text(p.decorKey), decorName = text(p.decorName), surface = key(p.finish || p.surface || '');
      // Explicit decorKey is the catalog compatibility assertion; contradictory
      // named decor or finish variants are still kept separate defensively.
      var groupKey = brand + '\u001f' + (decor ? key(decor) + '\u001f' + key(decorName) + '\u001f' + surface : 'sku:' + String(p.id));
      if (!groups.has(groupKey)) groups.set(groupKey, {key: groupKey, decorKey: decor || 'sku:' + String(p.id),
        decorName: decorName || text(p.name) || 'Декор #' + p.id, manufacturer: brand, directional: false, products: []});
      var group = groups.get(groupKey), directional = p.directional !== false;
      group.directional = group.directional || directional;
      group.products.push({id: p.id, name: text(p.name) || 'Лист #' + p.id,
        length: length, width: width, area: length * width, quantity: Math.min(MAX_PARTS, quantity),
        price: cents(price) / 100, priceCents: cents(price), directional: directional,
        image: text(p.image), url: text(p.url)});
    });
    if (duplicateIds.size) warnings.push('Повторяющиеся ID товаров исключены из расчёта, чтобы не удвоить остаток.');
    if (excluded) warnings.push('Из вариантов покупки исключено неподходящих карточек: ' + excluded + ' (производитель, толщина, размеры, цена или наличие).');
    return Array.from(groups.values()).sort(function (a, b) { return compareText(a.key, b.key); }).map(function (group) {
      group.products.sort(function (a, b) {
        return a.priceCents - b.priceCents || a.area - b.area || a.length - b.length || a.width - b.width || compareText(String(a.id), String(b.id));
      });
      return group;
    });
  }

  function orientations(part, grainAxis, directional) {
    if (!directional || grainAxis === null) return Math.abs(part.blankLength - part.blankWidth) <= EPS ? [false] : [false, true];
    return [axis(part.angle - grainAxis) === 90];
  }
  function fit(part, product, rotation) {
    var w = rotation ? part.blankWidth : part.blankLength, h = rotation ? part.blankLength : part.blankWidth;
    return w <= product.length + EPS && h <= product.width + EPS;
  }
  function blankArea(part) { return part.blankLength * part.blankWidth; }

  // Corner placement with vertical-first / horizontal-first guillotine cuts.
  // Descendant free rectangles remain disjoint, with exactly one kerf.
  function splitRectangle(rect, w, h, kerf, verticalFirst) {
    var right = rect.width - w - kerf, below = rect.height - h - kerf, result = [];
    if (verticalFirst) {
      if (right > EPS) result.push({x: rect.x + w + kerf, y: rect.y, width: right, height: rect.height});
      if (below > EPS) result.push({x: rect.x, y: rect.y + h + kerf, width: w, height: below});
    } else {
      if (below > EPS) result.push({x: rect.x, y: rect.y + h + kerf, width: rect.width, height: below});
      if (right > EPS) result.push({x: rect.x + w + kerf, y: rect.y, width: right, height: h});
    }
    return result;
  }
  function rectSignature(rect) { return [rect.x, rect.y, rect.width, rect.height].join(','); }

  function movesFor(state, index, parts, group, grainAxis, kerf) {
    var part = parts[index], moves = [], seenMoves = new Set();
    var rotations = orientations(part, grainAxis, group.directional);
    function consider(sheetIndex, productIndex, rectIndex, rect) {
      rotations.forEach(function (rotated) {
        var w = rotated ? part.blankWidth : part.blankLength, h = rotated ? part.blankLength : part.blankWidth;
        if (w > rect.width + EPS || h > rect.height + EPS) return;
        for (var split = 0; split < 2; split++) {
          var free = splitRectangle(rect, w, h, kerf, split === 0);
          var signature = [sheetIndex, productIndex, rectIndex, rotated ? 1 : 0, free.map(rectSignature).sort().join(';')].join('|');
          if (seenMoves.has(signature)) continue;
          seenMoves.add(signature);
          moves.push({partIndex: index, sheetIndex: sheetIndex, productIndex: productIndex,
            rectIndex: rectIndex, x: rect.x, y: rect.y, width: w, height: h,
            rotated: rotated, free: free, slack: rect.width * rect.height - w * h,
            shortSide: Math.min(rect.width - w, rect.height - h)});
        }
      });
    }
    state.sheets.forEach(function (sheet, sheetIndex) {
      sheet.free.forEach(function (rect, rectIndex) { consider(sheetIndex, sheet.productIndex, rectIndex, rect); });
    });
    group.products.forEach(function (product, productIndex) {
      if (state.used[productIndex] >= product.quantity) return;
      consider(-1, productIndex, 0, {x: 0, y: 0, width: product.length, height: product.width});
    });
    return moves;
  }

  function applyMove(state, move, parts, group) {
    var sheets = state.sheets.slice(), used = state.used, cost = state.cost, area = state.area;
    var product = group.products[move.productIndex], source;
    var placement = {partIndex: move.partIndex, x: move.x, y: move.y, width: move.width, height: move.height, rotated: move.rotated};
    if (move.sheetIndex < 0) {
      source = {productIndex: move.productIndex, free: move.free, placements: [placement]};
      sheets.push(source); used = state.used.slice(); used[move.productIndex]++;
      cost += product.priceCents; area += product.area;
    } else {
      source = sheets[move.sheetIndex];
      sheets[move.sheetIndex] = {productIndex: source.productIndex,
        free: source.free.slice(0, move.rectIndex).concat(source.free.slice(move.rectIndex + 1), move.free),
        placements: source.placements.concat([placement])};
    }
    return {sheets: sheets, used: used, cost: cost, area: area,
      remainingArea: state.remainingArea - blankArea(parts[move.partIndex]),
      todo: state.todo.filter(function (index) { return index !== move.partIndex; })};
  }

  function better(a, b) {
    if (!a) return false;
    if (!b) return true;
    return a.cost < b.cost || (a.cost === b.cost &&
      (a.sheets.length < b.sheets.length || (a.sheets.length === b.sheets.length && a.area < b.area - EPS)));
  }
  function emptyState(parts, group, order) {
    return {sheets: [], used: group.products.map(function () { return 0; }), cost: 0, area: 0,
      remainingArea: parts.reduce(function (sum, p) { return sum + blankArea(p); }, 0), todo: order.slice()};
  }

  function greedy(parts, group, grainAxis, settings, order, style) {
    var state = emptyState(parts, group, order);
    for (var step = 0; step < order.length; step++) {
      var moves = movesFor(state, order[step], parts, group, grainAxis, settings.kerf);
      if (!moves.length) return null;
      moves.sort(function (a, b) {
        var pa = group.products[a.productIndex], pb = group.products[b.productIndex];
        var ca = a.sheetIndex < 0 ? pa.priceCents : 0, cb = b.sheetIndex < 0 ? pb.priceCents : 0;
        if (style === 1 && ca && cb) {
          var density = ca / pa.area - cb / pb.area;
          if (Math.abs(density) > EPS) return density;
        }
        return ca - cb || (style === 2 ? a.shortSide - b.shortSide : a.slack - b.slack) ||
          a.shortSide - b.shortSide || a.productIndex - b.productIndex || a.sheetIndex - b.sheetIndex ||
          a.rectIndex - b.rectIndex || Number(a.rotated) - Number(b.rotated);
      });
      state = applyMove(state, moves[0], parts, group);
    }
    return state;
  }

  function lowerBound(state, parts, group, grainAxis) {
    var freeArea = 0, fragments = 0;
    state.sheets.forEach(function (sheet) { sheet.free.forEach(function (r) { freeArea += r.width * r.height; fragments++; }); });
    var required = Math.max(0, state.remainingArea - freeArea), extra = 0;
    var remainingProducts = group.products.map(function (p, i) { return {p: p, count: p.quantity - state.used[i], index: i}; })
      .filter(function (entry) { return entry.count > 0; })
      .sort(function (a, b) { return a.p.priceCents / a.p.area - b.p.priceCents / b.p.area || a.index - b.index; });
    for (var j = 0; j < remainingProducts.length && required > EPS; j++) {
      var item = remainingProducts[j], usedArea = Math.min(required, item.p.area * item.count);
      extra += usedArea * item.p.priceCents / item.p.area; required -= usedArea;
    }
    if (required > EPS) return null;
    // Necessary checks only: individual fit does not prove a joint layout.
    for (var i = 0; i < state.todo.length; i++) {
      var part = parts[state.todo[i]], rotations = orientations(part, grainAxis, group.directional);
      var possible = rotations.some(function (rotated) {
        var w = rotated ? part.blankWidth : part.blankLength, h = rotated ? part.blankLength : part.blankWidth;
        return state.sheets.some(function (sheet) {
          return sheet.free.some(function (r) { return w <= r.width + EPS && h <= r.height + EPS; });
        }) || remainingProducts.some(function (entry) { return w <= entry.p.length + EPS && h <= entry.p.width + EPS; });
      });
      if (!possible) return null;
    }
    return {cost: state.cost + Math.ceil(extra - EPS), fragments: fragments};
  }
  function stateKey(state) {
    return state.todo.slice().sort(function (a, b) { return a - b; }).join(',') + '|' +
      state.sheets.map(function (sheet) {
        return sheet.productIndex + ':' + sheet.free.map(rectSignature).sort().join(';');
      }).sort().join('|');
  }

  function searchLayout(parts, group, grainAxis, settings, seed) {
    var unfit = parts.filter(function (part) {
      return !group.products.some(function (product) {
        return orientations(part, grainAxis, group.directional).some(function (rotated) { return fit(part, product, rotated); });
      });
    });
    if (unfit.length) return {state: null, code: 'part_does_not_fit', partIds: unfit.map(function (p) { return p.id; }), proven: true};
    var totalBlankArea = parts.reduce(function (sum, p) { return sum + blankArea(p); }, 0);
    var stockArea = group.products.reduce(function (sum, p) { return sum + p.area * p.quantity; }, 0);
    if (stockArea + EPS < totalBlankArea) return {state: null, code: 'insufficient_stock_area', proven: true};
    var indices = parts.map(function (_, i) { return i; });
    var availability = parts.map(function (part) {
      return group.products.reduce(function (sum, p) {
        return sum + (orientations(part, grainAxis, group.directional).some(function (r) { return fit(part, p, r); }) ? p.quantity : 0);
      }, 0);
    });
    var hardOrder = indices.slice().sort(function (a, b) {
      return availability[a] - availability[b] ||
        Math.max(parts[b].blankLength, parts[b].blankWidth) - Math.max(parts[a].blankLength, parts[a].blankWidth) ||
        blankArea(parts[b]) - blankArea(parts[a]) || a - b;
    });
    var areaOrder = indices.slice().sort(function (a, b) { return blankArea(parts[b]) - blankArea(parts[a]) || a - b; });
    var best = seed || null, orders = [hardOrder];
    if (hardOrder.join(',') !== areaOrder.join(',')) orders.push(areaOrder);
    orders.forEach(function (order) {
      for (var style = 0; style < 3; style++) {
        var candidate = greedy(parts, group, grainAxis, settings, order, style);
        if (better(candidate, best)) best = candidate;
      }
    });
    // Cheap bound makes ordinary small kitchens fast across many decor groups.
    var singleSheetLowerCost = parts.reduce(function (bound, part) {
      var cheapest = Infinity;
      group.products.forEach(function (p) {
        if (orientations(part, grainAxis, group.directional).some(function (r) { return fit(part, p, r); })) cheapest = Math.min(cheapest, p.priceCents);
      });
      return Math.max(bound, cheapest);
    }, 0);
    if (best && best.sheets.length === 1 && best.cost === singleSheetLowerCost) return {state: best};

    var beam = [emptyState(parts, group, hardOrder)];
    var depthBudget = Math.max(32, Math.floor(settings.searchNodes / parts.length));
    for (var depth = 0; depth < parts.length && beam.length; depth++) {
      var candidates = new Map(), examined = 0, exhausted = false;
      for (var si = 0; si < beam.length && !exhausted; si++) {
        var state = beam[si], seenParts = new Set(), choices = [];
        for (var ti = 0; ti < state.todo.length && choices.length < settings.partChoices; ti++) {
          var pi = state.todo[ti], p = parts[pi];
          var shape = [p.blankLength, p.blankWidth, grainAxis === null ? 0 : p.angle].join(':');
          if (!seenParts.has(shape)) { seenParts.add(shape); choices.push(pi); }
        }
        for (var ci = 0; ci < choices.length && !exhausted; ci++) {
          var moves = movesFor(state, choices[ci], parts, group, grainAxis, settings.kerf);
          for (var mi = 0; mi < moves.length; mi++) {
            if (++examined > depthBudget) { exhausted = true; break; }
            var next = applyMove(state, moves[mi], parts, group);
            if (best && (next.cost > best.cost || (next.cost === best.cost && next.sheets.length > best.sheets.length))) continue;
            if (!next.todo.length) { if (better(next, best)) best = next; continue; }
            var bound = lowerBound(next, parts, group, grainAxis);
            if (!bound || (best && bound.cost > best.cost)) continue;
            next.bound = bound.cost; next.fragments = bound.fragments; next.signature = stateKey(next);
            if (!candidates.has(next.signature)) candidates.set(next.signature, next);
          }
        }
      }
      beam = Array.from(candidates.values()).sort(function (a, b) {
        return a.bound - b.bound || a.cost - b.cost || a.sheets.length - b.sheets.length ||
          a.area - b.area || a.fragments - b.fragments || compareText(a.signature, b.signature);
      }).slice(0, settings.beamWidth);
    }
    return best ? {state: best} : {state: null, code: 'search_limit', proven: false};
  }

  function verifyLayout(state, parts, group, grainAxis, settings) {
    var used = group.products.map(function () { return 0; }), found = new Set(), valid = true;
    state.sheets.forEach(function (sheet) {
      var product = group.products[sheet.productIndex]; used[sheet.productIndex]++;
      sheet.placements.forEach(function (p, i) {
        var part = parts[p.partIndex];
        if (!part || found.has(p.partIndex)) { valid = false; return; }
        found.add(p.partIndex);
        var w = p.rotated ? part.blankWidth : part.blankLength, h = p.rotated ? part.blankLength : part.blankWidth;
        if (Math.abs(p.width - w) > EPS || Math.abs(p.height - h) > EPS || p.x < -EPS || p.y < -EPS ||
            p.x + w > product.length + EPS || p.y + h > product.width + EPS) valid = false;
        if (grainAxis !== null && group.directional && axis(part.angle - (p.rotated ? 90 : 0)) !== grainAxis) valid = false;
        for (var j = 0; j < i; j++) {
          var q = sheet.placements[j], s = settings.kerf;
          if (!(p.x + p.width + s <= q.x + EPS || q.x + q.width + s <= p.x + EPS ||
                p.y + p.height + s <= q.y + EPS || q.y + q.height + s <= p.y + EPS)) valid = false;
        }
      });
    });
    return valid && found.size === parts.length && used.every(function (n, i) { return n <= group.products[i].quantity; });
  }

  function makeOption(result, group, parts, works, mode, grainAxis) {
    var state = result.state, purchaseMap = new Map();
    var sheets = state.sheets.map(function (sheet) {
      var product = group.products[sheet.productIndex], purchase = purchaseMap.get(sheet.productIndex);
      if (!purchase) {
        purchase = {productId: product.id, name: product.name, quantity: 0, unitPrice: product.price, amount: 0};
        purchaseMap.set(sheet.productIndex, purchase);
      }
      purchase.quantity++; purchase.amount = purchase.quantity * product.priceCents / 100;
      return {productId: product.id, name: product.name, length: product.length, width: product.width,
        price: product.price, placements: sheet.placements.map(function (p) {
          return {partId: parts[p.partIndex].id, x: p.x, y: p.y, width: p.width, height: p.height,
            rotated: p.rotated, grainAxis: product.directional ? axis(parts[p.partIndex].angle - (p.rotated ? 90 : 0)) : null};
        })};
    });
    var finishedArea = parts.reduce(function (sum, p) { return sum + p.length * p.width; }, 0);
    return {id: encodeURIComponent(group.key) + ':' + mode, decorKey: group.decorKey,
      decorName: group.decorName, manufacturer: group.manufacturer, mode: mode,
      grainAxis: group.directional && mode === 'aligned' ? grainAxis : null,
      materialTotal: state.cost / 100, total: (state.cost + cents(works.total)) / 100,
      sheetCount: sheets.length, sheets: sheets, purchases: Array.from(purchaseMap.values()),
      wasteAreaMm2: round(Math.max(0, state.area - finishedArea), 4), searchLimited: true};
  }

  function unavailable(group, mode, result) {
    var reason;
    if (result.code === 'part_does_not_fit') {
      reason = 'Детали ' + (result.partIds || []).join(', ') + ' с припуском не помещаются в доступные форматы' +
        (mode === 'aligned' ? ' при общем направлении рисунка (проверены обе оси).' : ' даже с поворотом на 90°.');
    } else if (result.code === 'insufficient_stock_area') {
      reason = 'Площадь всех имеющихся листов этого декора меньше необходимой площади заготовок.';
    } else {
      reason = 'В пределах ограниченного поиска не найдена раскладка на имеющемся количестве листов. Это не доказывает невозможность другого раскроя.';
    }
    return {id: encodeURIComponent(group.key) + ':' + mode, decorKey: group.decorKey, decorName: group.decorName,
      manufacturer: group.manufacturer, mode: mode, code: result.code || 'search_limit',
      proven: result.proven === true, reason: reason, message: reason};
  }

  function calculate(project, catalog, overrideSettings) {
    var result = {ok: false, errors: [], warnings: [], parts: [], works: {lines: [], total: 0, perimeterM: 0}, options: [], unavailable: []};
    var source = catalog && typeof catalog === 'object' ? catalog : {};
    if (Array.isArray(source.warnings)) result.warnings = source.warnings.filter(function (w) { return typeof w === 'string'; }).slice();
    if (source.currency && source.currency !== 'RUB') result.errors.push('Расчёт поддерживает цены в рублях.');
    var settings = normalizeSettings(source, overrideSettings, result.errors);
    var checked = normalizeProject(project, Number.isInteger(settings.maxParts) ? settings.maxParts : MAX_PARTS);
    result.errors = result.errors.concat(checked.errors); result.warnings = result.warnings.concat(checked.warnings);
    var rates = normalizeRates(source, result.errors);
    if (result.errors.length) return result;
    result.parts = checked.parts.map(function (part) {
      return Object.assign({}, part, {blankLength: part.length + settings.allowance * 2, blankWidth: part.width + settings.allowance * 2});
    });
    result.works = workEstimate(checked.project, result.parts, rates);
    var groups = catalogGroups(source, result.warnings);
    if (!groups.length) result.warnings.push('Нет подходящих листов HPL 12 мм Arcobaleno / Этерно с положительной ценой и остатком.');
    groups.forEach(function (group) {
      var aligned, alignedAxis = null;
      if (group.directional) {
        var horizontal = searchLayout(result.parts, group, 0, settings, null);
        var vertical = searchLayout(result.parts, group, 90, settings, null);
        if (horizontal.state && (!vertical.state || !better(vertical.state, horizontal.state))) { aligned = horizontal; alignedAxis = 0; }
        else if (vertical.state) { aligned = vertical; alignedAxis = 90; }
        else {
          // Both axes must be ruled out before claiming dimensional impossibility.
          if (horizontal.proven && vertical.proven) {
            aligned = {state: null, proven: true,
              code: horizontal.code === 'insufficient_stock_area' || vertical.code === 'insufficient_stock_area' ? 'insufficient_stock_area' : 'part_does_not_fit',
              partIds: Array.from(new Set((horizontal.partIds || []).concat(vertical.partIds || [])))};
          } else aligned = {state: null, code: 'search_limit', proven: false};
        }
      }
      // An aligned layout is feasible in free mode. Seed it so the heuristic
      // cannot make the less-constrained mode more expensive.
      var free = searchLayout(result.parts, group, null, settings, aligned && aligned.state ? aligned.state : null);
      if (!group.directional) { aligned = free; alignedAxis = null; }
      [[aligned, 'aligned', alignedAxis], [free, 'free', null]].forEach(function (entry) {
        var found = entry[0], mode = entry[1], chosenAxis = entry[2];
        if (found && found.state && verifyLayout(found.state, result.parts, group, chosenAxis, settings)) {
          result.options.push(makeOption(found, group, result.parts, result.works, mode, chosenAxis));
        } else result.unavailable.push(unavailable(group, mode, found && !found.state ? found : {code: 'search_limit', proven: false}));
      });
    });
    result.options.sort(function (a, b) {
      return a.total - b.total || a.sheetCount - b.sheetCount || a.wasteAreaMm2 - b.wasteAreaMm2 || compareText(a.id, b.id);
    });
    result.ok = true;
    return result;
  }

  return {VERSION: VERSION, preset: preset, calculate: calculate, validateProject: validateProject};
});

