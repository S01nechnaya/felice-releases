<?php
/** Current storage addresses live in native Nomenclature field 27/247. */
trait felice_catalog_inventory_locations
{
    const INV_LOCATION_FIELD = 247;

    public static function inv_location_schema()
    {
        $field = self::fields(27)[self::INV_LOCATION_FIELD] ?? null;
        $result = ['ready'=>false, 'field_id'=>self::INV_LOCATION_FIELD,
            'field_name'=>$field ? trim(strip_tags((string)($field['name'] ?? ''))) : '', 'message'=>''];
        if (!$field || (isset($field['entities_id']) && (int)$field['entities_id'] !== 27)) {
            $result['message'] = 'Не найдено штатное поле 27/247 «Ячейка хранения».'; return $result;
        }
        if (!in_array((string)$field['type'], ['fieldtype_input', 'fieldtype_textarea'], true)) {
            $result['message'] = 'Поле 27/247 должно быть сохраняемым текстовым полем, а не формулой или списком.'; return $result;
        }
        $column = db_fetch_array(db_query("SELECT DATA_TYPE,CHARACTER_MAXIMUM_LENGTH,CHARACTER_OCTET_LENGTH,EXTRA FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='app_entity_27' AND COLUMN_NAME='field_247'"));
        if (!$column || !in_array(strtolower((string)$column['DATA_TYPE']), ['char','varchar','tinytext','text','mediumtext','longtext'], true)
            || stripos((string)($column['EXTRA'] ?? ''), 'GENERATED') !== false
            || (int)($column['CHARACTER_MAXIMUM_LENGTH'] ?? 0) < 1 || (int)($column['CHARACTER_OCTET_LENGTH'] ?? 0) < 1) {
            $result['message'] = 'Колонка app_entity_27.field_247 отсутствует или не поддерживает сохранение текста.'; return $result;
        }
        $result['ready'] = true;
        $result['max_chars'] = (int)$column['CHARACTER_MAXIMUM_LENGTH'];
        $result['max_bytes'] = (int)$column['CHARACTER_OCTET_LENGTH'];
        $result['message'] = 'Ячейки сохраняются в штатное поле 27/247.';
        return $result;
    }

    private static function inv_location_assert($write = false)
    {
        $schema = self::inv_location_schema();
        if (!$schema['ready']) throw new RuntimeException($schema['message']);
        if (!self::visible(self::INV_LOCATION_FIELD)) throw new RuntimeException('Нет доступа к штатному полю 27/247 «Ячейка хранения».');
        if ($write && (!self::editable(self::INV_LOCATION_FIELD) || !self::native_can(27, 'update'))) {
            throw new RuntimeException('Нет штатных прав изменить поле 27/247 «Ячейка хранения».');
        }
        return $schema;
    }

    private static function inv_location_label($value)
    {
        $value = (string)$value;
        if (!preg_match('//u', $value)) throw new InvalidArgumentException('Некорректная кодировка названия склада.');
        return trim(preg_replace('/[\p{Z}\s]+/u', ' ', strip_tags($value)));
    }

    private static function inv_location_label_id($label, $warehouses)
    {
        $label = self::inv_location_label($label);
        if ($label === '' || strpos($label, ':') !== false || strpos($label, ';') !== false) {
            throw new RuntimeException('Для записи в поле 247 название склада не должно быть пустым или содержать «:» и «;».');
        }
        $matches = [];
        foreach ($warehouses as $id=>$name) {
            if ((int)$id > 0 && preg_match('/\A'.preg_quote($label, '/').'\z/iu', self::inv_location_label($name)) === 1) $matches[] = (int)$id;
        }
        if (count($matches) !== 1) {
            throw new RuntimeException(count($matches) ? 'Названия складов в поле 247 неоднозначны: используйте уникальные названия.' : 'Название склада в поле 247 не найдено. Проверьте переименование склада и формат «Склад: Ячейка».');
        }
        return reset($matches);
    }

    private static function inv_location_normal_address($raw)
    {
        $value = self::inv_address($raw);
        if ($value === '') return '';
        $cells = explode(',', $value); usort($cells, 'strnatcasecmp');
        return implode(',', $cells);
    }

    public static function inv_location_parse($raw, $warehouses)
    {
        if ($raw === null) $raw = '';
        if (!is_string($raw) || strlen($raw) > 262144 || !preg_match('//u', $raw)) {
            throw new InvalidArgumentException('Поле 247 содержит некорректный или слишком длинный текст.');
        }
        $raw = preg_replace('/\A[\p{Z}\s]+|[\p{Z}\s]+\z/u', '', $raw);
        if ($raw === '') return [];
        $result = [];
        foreach (explode(';', $raw) as $segment) {
            $parts = explode(':', $segment, 2);
            if (count($parts) !== 2) throw new RuntimeException('Поле 247: используйте формат «ЮГ: А22; Радуга: Б3». Произвольный текст автоматически не заменяется.');
            if ($parts[0] !== strip_tags($parts[0])) throw new RuntimeException('Название склада в поле 247 должно быть обычным текстом без HTML.');
            $id = self::inv_location_label_id($parts[0], $warehouses);
            if (isset($result[$id])) throw new RuntimeException('Один склад указан в поле 247 несколько раз. Объедините его ячейки через запятую.');
            $address = self::inv_location_normal_address(trim($parts[1]));
            if ($address === '') throw new RuntimeException('В поле 247 после названия склада не указана ячейка. Удалите пустой сегмент.');
            $result[$id] = $address;
        }
        ksort($result, SORT_NUMERIC);
        return $result;
    }

    public static function inv_location_format($map, $warehouses)
    {
        ksort($map, SORT_NUMERIC); $parts = [];
        foreach ($map as $id=>$address) {
            $id = (int)$id;
            if (!isset($warehouses[$id]) || self::inv_location_label_id($warehouses[$id], $warehouses) !== $id) {
                throw new RuntimeException('Склад для записи в поле 247 отсутствует или его название неоднозначно.');
            }
            $address = self::inv_location_normal_address($address);
            if ($address !== '') $parts[] = self::inv_location_label($warehouses[$id]).': '.$address;
        }
        return implode('; ', $parts);
    }

    // Inventory can replace an old free-text address. Inspect each warehouse
    // independently: a malformed address at one warehouse must not hide a
    // correct address at another one. Keep the strict parser for manual moves
    // and migration, where the complete previous value still has to agree.
    private static function inv_location_inventory_segments($raw, $warehouses)
    {
        $segments = [];
        foreach (preg_split('/[;\r\n]+/', (string)$raw) as $fragment) {
            $segment = preg_replace('/\A[\p{Z}\s]+|[\p{Z}\s]+\z/u', '', $fragment);
            // An invalid byte sequence in an old target address can still be
            // replaced. A foreign section is checked before it is written.
            if ($segment === null) $segment = trim($fragment);
            if ($segment === '') continue;
            $parts = explode(':', $segment, 2);
            $labelled = count($parts) === 2 && trim($parts[0]) !== '';
            $warehouse = null;
            if ($labelled) {
                try { $warehouse = self::inv_location_label_id($parts[0], $warehouses); }
                catch (Throwable $e) { /* Preserve unknown labels when there are known warehouse sections. */ }
            }
            $segments[] = ['raw'=>$segment, 'warehouse_id'=>$warehouse, 'labelled'=>$labelled,
                'body'=>count($parts) === 2 ? $parts[1] : ''];
        }
        return $segments;
    }

    public static function inv_location_readable_map($raw, $warehouses)
    {
        if ($raw === null) $raw = '';
        if (!is_string($raw) || strlen($raw) > 262144 || !preg_match('//u', $raw)) return [];
        $result = []; $invalid = [];
        foreach (self::inv_location_inventory_segments($raw, $warehouses) as $segment) {
            $id = $segment['warehouse_id'];
            if ($id === null || isset($invalid[$id])) continue;
            try {
                $one = self::inv_location_parse($segment['raw'], $warehouses);
                $result[$id] = self::inv_location_normal_address(
                    isset($result[$id]) ? $result[$id].','.$one[$id] : $one[$id]
                );
            } catch (Throwable $e) {
                // Do not prefill a partially understood address for this
                // warehouse, including duplicate sections exceeding 10 cells.
                unset($result[$id]); $invalid[$id] = true;
            }
        }
        ksort($result, SORT_NUMERIC);
        return $result;
    }

    private static function inv_location_inventory_replace($raw, $warehouse, $next, $warehouses)
    {
        $replacement = self::inv_location_format([$warehouse=>$next], $warehouses);
        $segments = self::inv_location_inventory_segments($raw, $warehouses);
        $hasKnown = false;
        foreach ($segments as $segment) {
            $id = $segment['warehouse_id'];
            if ($id === null) continue;
            $hasKnown = true;
            $mentioned = [$id=>true];
            foreach ($warehouses as $other=>$name) {
                $name = self::inv_location_label($name);
                if ((int)$other > 0 && $name !== '' && preg_match('/(?:\A|[^\p{L}\p{N}_])'.preg_quote($name, '/').'[\p{Z}\s]*:/iu', $segment['body']) === 1) {
                    $mentioned[(int)$other] = true;
                }
            }
            if (isset($mentioned[$warehouse]) && count($mentioned) > 1) {
                throw new RuntimeException('В поле 247 адреса текущего и другого склада записаны без однозначного разделителя. Разделите склады точкой с запятой, например «ЮГ: А1; Радуга: Б2», и повторите подтверждение.');
            }
        }
        $parts = []; $replaced = false;
        foreach ($segments as $segment) {
            if ($segment['warehouse_id'] === $warehouse) {
                if (!$replaced && $replacement !== '') $parts[] = $replacement;
                $replaced = true;
                continue;
            }
            // Preserve other warehouses verbatim, including old cell formats
            // and repeated sections. In a structured value, retain unknown
            // labelled sections too: the warehouse may have been renamed.
            // A wholly unstructured old value is replaced by the counted one.
            if ($segment['warehouse_id'] !== null || ($hasKnown && $segment['labelled'])) $parts[] = $segment['raw'];
        }
        if (!$replaced && $replacement !== '') array_unshift($parts, $replacement);
        $value = implode('; ', $parts);
        if (!preg_match('//u', $value)) {
            throw new RuntimeException('Старая секция другого склада в поле 247 содержит некорректную кодировку. Исправьте её, чтобы сохранить адреса этого склада.');
        }
        return $value;
    }

    private static function inv_location_warehouse_names()
    {
        if (!self::field_exists(29, 256)) throw new RuntimeException('Не найдено штатное поле наименования склада 29/256.');
        $result = [];
        // A native product field contains all warehouses, including inactive ones.
        // Filtering here would erase another warehouse when this product is saved.
        foreach (self::inv_rows('SELECT id,field_256 FROM app_entity_29 WHERE id>0 ORDER BY id') as $row) {
            $result[(int)$row['id']] = self::inv_location_label($row['field_256']);
        }
        return $result;
    }

    private static function inv_location_ids($ids)
    {
        $ids = array_values(array_unique(array_filter(array_map('intval', (array)$ids), function ($id) { return $id > 0; })));
        sort($ids, SORT_NUMERIC); return $ids;
    }

    private static function inv_location_no_legacy($ids)
    {
        if (!self::table_exists(self::INV_ADDR)) return;
        foreach (array_chunk(self::inv_location_ids($ids), 500) as $batch) {
            $legacy = db_fetch_array(db_query('SELECT product_id FROM '.self::INV_ADDR.' WHERE product_id IN ('.implode(',', $batch).') LIMIT 1'));
            if ($legacy) throw new RuntimeException('Для товара #'.(int)$legacy['product_id'].' ещё не перенесены ячейки в поле 247. Администратор должен выполнить перенос в настройках каталога.');
        }
    }

    private static function inv_native_addresses_prefetch($ids)
    {
        $ids = self::inv_location_ids($ids);
        if (!$ids || !self::inv_can() || !self::visible(self::INV_LOCATION_FIELD) || !self::inv_location_schema()['ready']) return [];
        $allowed = self::inv_warehouses(); if (!$allowed) return [];
        $names = self::inv_location_warehouse_names(); $result = [];
        foreach (array_chunk($ids, 500) as $batch) {
            foreach (self::inv_rows('SELECT e.id,e.field_247 FROM app_entity_27 e WHERE e.id IN ('.implode(',', $batch).')'.self::access_sql()) as $row) {
                // Native free text remains visible in field 247 itself. A bad value
                // must not make the whole product list unavailable or resurrect legacy data.
                $map = self::inv_location_readable_map($row['field_247'], $names);
                foreach ($map as $warehouse=>$address) if (isset($allowed[$warehouse])) {
                    $result[(int)$row['id']][] = ['warehouse'=>$allowed[$warehouse], 'address'=>$address];
                }
            }
        }
        return $result;
    }

    private static function inv_native_address_for_warehouse($ids, $warehouse)
    {
        self::inv_location_assert(); $warehouse = self::id($warehouse);
        if (!isset(self::inv_warehouses()[$warehouse])) throw new RuntimeException('Склад недоступен.');
        $ids = self::inv_location_ids($ids); self::inv_location_no_legacy($ids);
        $names = self::inv_location_warehouse_names(); $result = [];
        foreach (array_chunk($ids, 500) as $batch) {
            foreach (self::inv_rows('SELECT e.id,e.field_247 FROM app_entity_27 e WHERE e.id IN ('.implode(',', $batch).')'.self::access_sql()) as $row) {
                $map = self::inv_location_readable_map($row['field_247'], $names);
                $result[(int)$row['id']] = $map[$warehouse] ?? '';
            }
        }
        if (count($result) !== count($ids)) throw new RuntimeException('Не все товары доступны для чтения поля 247.');
        return $result;
    }

    private static function inv_location_verify_value($product, $expected)
    {
        $saved = db_fetch_array(db_query('SELECT field_247 FROM app_entity_27 WHERE id='.(int)$product));
        if (!$saved || (string)($saved['field_247'] ?? '') !== (string)$expected) {
            throw new RuntimeException('Поле 247 товара #'.(int)$product.' не сохранило точное значение. Проверьте длину поля и правила CRM.');
        }
    }

    private static function inv_location_check_length($product, $value, $schema)
    {
        if (strlen($value) > $schema['max_bytes'] || preg_match_all('/./us', $value) > $schema['max_chars']) {
            throw new RuntimeException('Все ячейки товара #'.(int)$product.' не помещаются в поле 247. Увеличьте длину родного текстового поля.');
        }
    }

    private static function inv_location_write($product, $value, $schema)
    {
        self::inv_location_check_length($product, $value, $schema);
        $data = ['field_247'=>$value];
        if (self::table_column_exists('app_entity_27', 'date_updated')) $data['date_updated'] = time();
        if (self::table_column_exists('app_entity_27', 'updated_by')) $data['updated_by'] = self::inv_user();
        db_perform('app_entity_27', $data, 'update', 'id='.(int)$product);
        self::inv_location_verify_value($product, $value);
    }

    private static function inv_native_apply_addresses($document, $rows)
    {
        $byId = [];
        foreach ($rows as $row) {
            if (!is_array($row) || !array_key_exists('fact_qty', $row)) throw new RuntimeException('Некорректные строки адресов ведомости.');
            // NULL means not counted. It never authorizes a native address
            // update, even if this helper is called with unfiltered rows.
            if ($row['fact_qty'] === null) continue;
            if (!array_key_exists('product_id', $row) || !array_key_exists('address', $row)) throw new RuntimeException('Некорректные строки адресов ведомости.');
            $id = self::id($row['product_id']);
            if (isset($byId[$id])) throw new RuntimeException('Некорректные строки адресов ведомости.');
            $byId[$id] = $row;
        }
        if (!$byId) return;
        $schema = self::inv_location_assert(true);
        self::inv_require_innodb(['app_entity_27', self::INV_DOC, self::INV_ROW, self::TABLE_AUDIT]);
        $warehouse = self::id($document['warehouse_id']);
        if (!isset(self::inv_warehouses()[$warehouse])) throw new RuntimeException('Склад недоступен.');
        $names = self::inv_location_warehouse_names();
        ksort($byId, SORT_NUMERIC); self::inv_location_no_legacy(array_keys($byId));
        foreach ($byId as $product=>$row) {
            $native = db_fetch_array(db_query('SELECT e.id,e.field_247 FROM app_entity_27 e WHERE e.id='.$product.self::access_sql().' FOR UPDATE'));
            if (!$native) throw new RuntimeException('Товар #'.$product.' недоступен.');
            $raw = (string)($native['field_247'] ?? '');
            try { $value = self::inv_location_inventory_replace($raw, $warehouse, $row['address'], $names); }
            catch (Throwable $e) { throw new RuntimeException('Товар #'.$product.': '.$e->getMessage(), 0, $e); }
            // The confirmed inventory is authoritative for this warehouse.
            // Read the current raw value under the product lock so changes to
            // another warehouse after draft creation are retained as well.
            if ($value === $raw) continue;
            self::inv_location_write($product, $value, $schema);
            self::audit('inventory_location_native_update', $product, 0, ['inventory_id'=>(int)$document['id'], 'warehouse_id'=>$warehouse, 'field_id'=>self::INV_LOCATION_FIELD, 'old'=>$raw, 'new'=>$value]);
        }
    }

    public static function inv_can_change_location()
    {
        return self::inv_can() && self::inv_installed() && self::can('edit_product')
            && self::visible(self::INV_LOCATION_FIELD) && self::editable(self::INV_LOCATION_FIELD)
            && self::native_can(27, 'update') && self::inv_location_schema()['ready'];
    }

    private static function inv_location_move_access()
    {
        self::inv_assert();
        if (!self::can('edit_product')) throw new RuntimeException('Нет права редактировать карточку товара.');
        return self::inv_location_assert(true);
    }

    public static function inv_product_location_edit($product_id)
    {
        self::inv_location_move_access(); $product = self::id($product_id);
        $native = db_fetch_array(db_query('SELECT e.* FROM app_entity_27 e WHERE e.id='.$product.self::access_sql()));
        if (!$native) throw new RuntimeException('Товар недоступен.');
        self::inv_location_no_legacy([$product]);
        $raw = (string)($native['field_247'] ?? '');
        $map = self::inv_location_parse($raw, self::inv_location_warehouse_names());
        $warehouses = [];
        foreach (self::inv_warehouses() as $id=>$name) $warehouses[] = ['id'=>(int)$id, 'name'=>$name, 'address'=>$map[(int)$id] ?? ''];
        if (!$warehouses) throw new RuntimeException('Нет доступных складов.');
        $nameField = (int)(self::config()['name_field'] ?? 0);
        $name = $nameField && self::visible($nameField) ? self::render_field($nameField, $native) : 'Товар #'.$product;
        return ['product_id'=>$product, 'product_name'=>$name, 'raw'=>$raw, 'warehouses'=>$warehouses, 'can_edit'=>true, 'max_cells'=>10];
    }

    // A cell change replaces the entire address list of one warehouse. It has
    // no quantity allocation and never creates a receipt/write-off/transfer.
    public static function inv_product_location_move($product_id, $warehouse_id, $address, $expected_raw)
    {
        $schema = self::inv_location_move_access();
        $product = self::id($product_id); $warehouse = self::id($warehouse_id);
        if (!is_string($expected_raw) || strlen($expected_raw) > 262144 || !preg_match('//u', $expected_raw)) {
            throw new InvalidArgumentException('Окно смены ячеек устарело. Откройте его заново.');
        }
        $next = self::inv_location_normal_address($address);
        if ($next === '') throw new InvalidArgumentException('Укажите хотя бы одну новую ячейку, например Б30.');
        if (!isset(self::inv_warehouses()[$warehouse])) throw new RuntimeException('Склад недоступен.');
        self::inv_guard_assert();
        self::inv_require_innodb(['app_entity_27', self::INV_DOC, self::INV_ROW, self::INV_MUTEX, self::TABLE_AUDIT]);
        return self::inv_transaction(function () use ($product, $warehouse, $next, $expected_raw, $schema) {
            // Same mutex/order as inventory creation: a count cannot begin
            // between the active-document check and the native-field update.
            self::inv_guard_mutex();
            $native = db_fetch_array(db_query('SELECT e.id,e.field_247 FROM app_entity_27 e WHERE e.id='.$product.self::access_sql().' FOR UPDATE'));
            if (!$native) throw new RuntimeException('Товар недоступен.');
            $active = db_fetch_array(db_query('SELECT d.id FROM '.self::INV_DOC.' d JOIN '.self::INV_ROW.' r ON r.inventory_id=d.id '.
                "WHERE d.status IN ('draft','prepared') AND d.warehouse_id=".$warehouse.' AND r.product_id='.$product.' ORDER BY d.id LIMIT 1 FOR UPDATE'));
            if ($active) throw new RuntimeException('Смена ячеек запрещена: товар находится на инвентаризации №'.(int)$active['id'].'. Измените ячейку в ведомости пересчёта или завершите инвентаризацию.');
            self::inv_location_no_legacy([$product]);
            $raw = (string)($native['field_247'] ?? '');
            if ($raw !== $expected_raw) throw new RuntimeException('Ячейки товара уже изменены другим сотрудником. Закройте окно, проверьте текущие адреса и повторите смену.');
            $names = self::inv_location_warehouse_names(); $map = self::inv_location_parse($raw, $names);
            if (($map[$warehouse] ?? '') === $next) {
                return ['product_id'=>$product, 'warehouse_id'=>$warehouse, 'address'=>$next, 'changed'=>false, 'message'=>'Эти ячейки уже указаны у товара.'];
            }
            $old = $map[$warehouse] ?? ''; $map[$warehouse] = $next;
            $value = self::inv_location_format($map, $names);
            self::inv_location_write($product, $value, $schema);
            self::audit('product_location_move', $product, 0, ['field_id'=>self::INV_LOCATION_FIELD, 'warehouse_id'=>$warehouse,
                'old'=>$raw, 'new'=>$value, 'old_address'=>$old, 'new_address'=>$next]);
            return ['product_id'=>$product, 'warehouse_id'=>$warehouse, 'address'=>$next, 'changed'=>true, 'message'=>'Новые ячейки сохранены: '.$next.'.'];
        });
    }

    private static function inv_location_migration_access()
    {
        global $app_user;
        if (empty($app_user['id']) || (int)($app_user['group_id'] ?? -1) !== 0 || !self::inv_can('inventory_approve')) throw new RuntimeException('Перенос ячеек доступен только администратору.');
        return self::inv_location_assert(true);
    }

    private static function inv_location_legacy_rows($product)
    {
        return self::inv_rows('SELECT l.*,d.status AS origin_status,d.approved_at AS origin_approved_at,d.warehouse_id AS origin_warehouse_id FROM '.self::INV_ADDR.' l LEFT JOIN '.self::INV_DOC.' d ON d.id=l.inventory_id WHERE l.product_id='.(int)$product.' ORDER BY l.warehouse_id FOR UPDATE');
    }

    private static function inv_location_legacy_map($legacy, $names)
    {
        $map = [];
        foreach ($legacy as $row) {
            $warehouse = (int)$row['warehouse_id'];
            if (!in_array((string)($row['origin_status'] ?? ''), ['prepared','completed'], true) || (int)($row['origin_approved_at'] ?? 0) <= 0
                || (int)($row['origin_warehouse_id'] ?? 0) !== $warehouse || (int)$row['inventory_id'] <= 0) {
                throw new RuntimeException('Не подтверждён источник старой ячейки: нужна проверка соответствующей ведомости.');
            }
            if (isset($map[$warehouse]) || !isset($names[$warehouse])) throw new RuntimeException('Старые адреса содержат повторный или отсутствующий склад.');
            $address = self::inv_location_normal_address((string)$row['address']);
            if ($address === '') throw new RuntimeException('Старая запись ячейки пуста. Требуется проверка администратора.');
            $map[$warehouse] = $address;
        }
        ksort($map, SORT_NUMERIC); return $map;
    }

    public static function inv_location_migrate_batch($after = 0, $dry_run = false)
    {
        $schema = self::inv_location_migration_access(); $after = self::id($after, true); $dry_run = (bool)$dry_run;
        $result = ['processed'=>0, 'updated'=>0, 'unchanged'=>0, 'skipped'=>0, 'next_after'=>$after, 'has_more'=>false, 'rows'=>[], 'errors'=>[], 'dry_run'=>$dry_run];
        if (!self::table_exists(self::INV_ADDR)) return $result;
        self::inv_require_innodb(['app_entity_27', self::INV_ADDR, self::INV_DOC, self::TABLE_AUDIT]);
        $candidates = self::inv_rows('SELECT DISTINCT product_id FROM '.self::INV_ADDR.' WHERE product_id>'.$after.' ORDER BY product_id LIMIT 26');
        $result['has_more'] = count($candidates) > 25;
        $names = self::inv_location_warehouse_names();
        foreach (array_slice($candidates, 0, 25) as $candidate) {
            $product = (int)$candidate['product_id']; $result['next_after'] = $product;
            $detail = ['product_id'=>$product, 'current'=>'', 'proposed'=>'', 'status'=>'error', 'message'=>''];
            try {
                self::inv_transaction(function () use ($product, $dry_run, $schema, $names, &$detail) {
                    self::inv_guard_release_mutex();
                    $native = db_fetch_array(db_query('SELECT e.id,e.field_247 FROM app_entity_27 e WHERE e.id='.$product.self::access_sql().' FOR UPDATE'));
                    if (!$native) throw new RuntimeException('Товар не найден или недоступен.');
                    $detail['current'] = (string)($native['field_247'] ?? '');
                    $legacy = self::inv_location_legacy_rows($product);
                    if (!$legacy) { $detail['status']='unchanged'; $detail['message']='Адреса уже перенесены.'; return; }
                    $map = self::inv_location_legacy_map($legacy, $names);
                    $detail['proposed'] = self::inv_location_format($map, $names);
                    $empty = preg_match('/\A[\p{Z}\s]*\z/u', $detail['current']) === 1;
                    if (!$empty) {
                        try { $current = self::inv_location_parse($detail['current'], $names); }
                        catch (Throwable $e) { $detail['status']='conflict'; $detail['message']=$e->getMessage(); return; }
                        if ($current !== $map) { $detail['status']='conflict'; $detail['message']='Родное поле 247 уже содержит другое значение. Оно сохранено без изменений.'; return; }
                    }
                    if ($empty) self::inv_location_check_length($product, $detail['proposed'], $schema);
                    if ($dry_run) {
                        $detail['status']=$empty?'ready':'unchanged';
                        $detail['message']=$empty?'Готово к переносу в поле 247.':'Родное значение уже совпадает; старую запись можно завершить.';
                        return;
                    }
                    if ($empty) self::inv_location_write($product, $detail['proposed'], $schema);
                    else self::inv_location_verify_value($product, $detail['current']);
                    $expected = $empty ? $detail['proposed'] : $detail['current'];
                    self::audit('inventory_location_native_migrate', $product, 0, ['field_id'=>self::INV_LOCATION_FIELD, 'old'=>$detail['current'], 'new'=>$expected, 'legacy_rows'=>$legacy]);
                    db_query('DELETE FROM '.self::INV_ADDR.' WHERE product_id='.$product);
                    self::inv_location_verify_value($product, $expected);
                    $detail['status']=$empty?'updated':'unchanged';
                    $detail['message']=$empty?'Записано в штатное поле 247.':'Родное значение совпадает; перенос завершён.';
                });
            } catch (Throwable $e) { $detail['status']='error'; $detail['message']=$e->getMessage(); }
            ++$result['processed'];
            if ($detail['status'] === 'updated') ++$result['updated'];
            elseif ($detail['status'] === 'unchanged') ++$result['unchanged'];
            elseif ($detail['status'] !== 'ready') { ++$result['skipped']; $result['errors'][]=['product_id'=>$product, 'message'=>$detail['message']]; }
            $result['rows'][]=$detail;
        }
        return $result;
    }

    public static function inv_location_keep_native($product_id, $expected_current)
    {
        self::inv_location_migration_access(); $product = self::id($product_id);
        if (!is_string($expected_current)) throw new InvalidArgumentException('Не передано проверяемое значение поля 247.');
        if (!self::table_exists(self::INV_ADDR)) return ['product_id'=>$product, 'status'=>'kept', 'message'=>'Старых записей адресов нет.'];
        self::inv_require_innodb(['app_entity_27', self::INV_ADDR, self::INV_DOC, self::TABLE_AUDIT]);
        $names = self::inv_location_warehouse_names();
        return self::inv_transaction(function () use ($product, $expected_current, $names) {
            self::inv_guard_release_mutex();
            $native = db_fetch_array(db_query('SELECT e.id,e.field_247 FROM app_entity_27 e WHERE e.id='.$product.self::access_sql().' FOR UPDATE'));
            if (!$native) throw new RuntimeException('Товар не найден или недоступен.');
            $raw = (string)($native['field_247'] ?? '');
            if ($raw !== $expected_current) throw new RuntimeException('Поле 247 изменилось. Обновите предварительный просмотр.');
            if (!self::inv_location_parse($raw, $names)) throw new RuntimeException('Для этого действия в родном поле 247 должны быть заполнены ячейки в формате «Склад: Ячейка».');
            $legacy = self::inv_location_legacy_rows($product);
            if (!$legacy) return ['product_id'=>$product, 'status'=>'kept', 'message'=>'Старые адреса уже обработаны.'];
            self::audit('inventory_location_keep_native', $product, 0, ['field_id'=>self::INV_LOCATION_FIELD, 'native_value'=>$raw, 'legacy_rows'=>$legacy]);
            db_query('DELETE FROM '.self::INV_ADDR.' WHERE product_id='.$product);
            self::inv_location_verify_value($product, $raw);
            return ['product_id'=>$product, 'status'=>'kept', 'message'=>'Родное поле 247 сохранено; старые адреса обработаны.'];
        });
    }
}
