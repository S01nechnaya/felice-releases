<?php
/**
 * Processing tariff import. Reading/preview only: never changes site settings.
 *
 * PDF: reads a text PDF locally with the isolated bundled parser, joins text by
 * coordinates and matches operation + thickness/diameter, never fixed prices.
 * CSV: explicit operation/unit/price columns; a template is supplied below.
 *
 * Callers must require admin modify permission, POST + CSRF, a genuine uploaded
 * file, and explicit confirmation. Apply only an ok preview, merge its rates
 * into FRESH settings and validate with FeliceCountertopConfig::normalize().
 */
require_once __DIR__.'/config.php';

class FeliceCountertopPriceImport {
    const MAX_BYTES = 2097152;
    const MAX_ROWS = 200;
    const MAX_PDF_PAGES = 10;

    /**
     * @return array ok,format,rows,errors,warnings,rates,count,changed,unchanged,missing
     * rates is EMPTY when any row is ambiguous or invalid; never a partial apply.
     * A valid incomplete price list contains ONLY the present operation rates.
     */
    public static function preview($path, $originalName, array $currentRates) {
        $result = array(
            'ok' => false, 'format' => '', 'rows' => array(), 'errors' => array(),
            'warnings' => array(), 'rates' => array(), 'count' => 0,
            'changed' => 0, 'unchanged' => 0, 'missing' => array()
        );
        try {
            if (!is_string($path) || strpos($path, "\0") !== false || strpos($path, '://') !== false
                || !is_file($path) || is_link($path) || !is_readable($path)) {
                throw new InvalidArgumentException('Загруженный файл недоступен. Выберите прайс ещё раз.');
            }
            if (!is_scalar($originalName)) {
                throw new InvalidArgumentException('Неверное имя файла прайса.');
            }
            $format = strtolower(pathinfo((string)$originalName, PATHINFO_EXTENSION));
            if (!in_array($format, array('pdf', 'csv'), true)) {
                throw new InvalidArgumentException('Загрузите текстовый PDF или CSV по шаблону. Другие форматы не поддерживаются.');
            }
            $result['format'] = $format;
            $size = filesize($path);
            if (!$size || $size > self::MAX_BYTES) {
                throw new InvalidArgumentException('Размер прайса должен быть больше нуля и не более 2 МБ.');
            }
            $content = file_get_contents($path, false, null, 0, self::MAX_BYTES + 1);
            if ($content === false || strlen($content) !== $size || strlen($content) > self::MAX_BYTES) {
                throw new InvalidArgumentException('Не удалось полностью прочитать загруженный прайс.');
            }
            $parsed = $format === 'pdf' ? self::readPdf($content) : self::readCsv($content);
            $result['errors'] = $parsed['errors'];
            $result['warnings'] = $parsed['warnings'];
            $definitions = FeliceCountertopConfig::rateDefinitions();
            $current = FeliceCountertopConfig::load(array('rates' => $currentRates));
            $seen = array();
            foreach ($parsed['rows'] as $candidate) {
                $code = $candidate['code'];
                if (!isset($definitions[$code])) {
                    $result['errors'][] = $candidate['line'].': неизвестная операция.';
                    continue;
                }
                if (isset($seen[$code])) {
                    $result['errors'][] = $candidate['line'].': операция «'.$definitions[$code][0].'» указана повторно (ранее '.$seen[$code].').';
                    continue;
                }
                $seen[$code] = $candidate['line'];
                try {
                    $price = self::parsePrice($candidate['value']);
                } catch (InvalidArgumentException $e) {
                    $result['errors'][] = $candidate['line'].': '.$e->getMessage();
                    continue;
                }
                $old = (float)$current['rates'][$code];
                $changed = abs($old - $price) > 0.00001;
                $result['rows'][] = array(
                    'line' => $candidate['line'], 'code' => $code, 'label' => $definitions[$code][0],
                    'unit' => $definitions[$code][1], 'old' => $old, 'new' => $price, 'price' => $price,
                    'changed' => $changed, 'source' => $candidate['source']
                );
                $result['rates'][$code] = $price;
                $result[$changed ? 'changed' : 'unchanged']++;
            }
            $result['count'] = count($result['rows']);
            foreach ($definitions as $code => $definition) {
                if (!isset($result['rates'][$code])) {
                    $result['missing'][] = $code;
                }
            }
            if (!$result['count'] && !$result['errors']) {
                $result['errors'][] = 'В прайсе не найдены подходящие операции обработки компакт-плиты 12 мм. Текущие цены сохранены.';
            }
            if ($result['missing'] && $result['count']) {
                $result['warnings'][] = 'Операции, которых нет в распознанной таблице, сохранят текущие цены: '.implode(', ', array_map(function($code) use ($definitions) {
                    return $definitions[$code][0];
                }, $result['missing'])).'.';
            }
            if (isset($result['rates']['chamfer'])) {
                $result['warnings'][] = 'Фаска — тариф за одну сторону. Калькулятор учитывает две фаски только на выбранных чистовых сторонах. Черновой рез рассчитывается без фасок. Импорт не удваивает сам тариф.';
            }
            $result['ok'] = !$result['errors'] && $result['count'] > 0;
            if (!$result['ok']) {
                $result['rates'] = array();
            }
        } catch (InvalidArgumentException $e) {
            $result['errors'][] = $e->getMessage();
            $result['rates'] = array();
        } catch (Throwable $e) {
            $result['errors'][] = 'Не удалось прочитать прайс. Загрузите текстовый PDF без пароля или CSV по шаблону.';
            $result['rates'] = array();
        }
        return $result;
    }

    /** UTF-8 BOM, semicolon CSV, current tariffs; no formula cells. */
    public static function templateCsv(array $rates) {
        $current = FeliceCountertopConfig::load(array('rates' => $rates));
        $rows = array(array('Код', 'Работа', 'Единица', 'Цена'));
        foreach (FeliceCountertopConfig::rateDefinitions() as $code => $definition) {
            $rows[] = array($code, $definition[0], $definition[1], number_format((float)$current['rates'][$code], 2, ',', ''));
        }
        $lines = array();
        foreach ($rows as $row) {
            $quoted = array();
            foreach ($row as $cell) {
                $quoted[] = '"'.str_replace('"', '""', $cell).'"';
            }
            $lines[] = implode(';', $quoted);
        }
        return "\xEF\xBB\xBF".implode("\r\n", $lines)."\r\n";
    }

    private static function lower($value) {
        $value = str_replace(array("\xC2\xA0", "\xE2\x80\xAF"), ' ', (string)$value);
        if (function_exists('mb_strtolower')) {
            return mb_strtolower($value, 'UTF-8');
        }
        return strtolower(strtr($value, array_combine(
            preg_split('//u', 'АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ', -1, PREG_SPLIT_NO_EMPTY),
            preg_split('//u', 'абвгдеёжзийклмнопрстуфхцчшщъыьэюя', -1, PREG_SPLIT_NO_EMPTY)
        )));
    }

    private static function key($value) {
        return preg_replace('/[^a-zа-я0-9]+/u', '', str_replace('ё', 'е', self::lower($value)));
    }

    private static function compact($value) {
        return trim(preg_replace('/\s+/u', ' ', str_replace(array("\xC2\xA0", "\xE2\x80\xAF"), ' ', (string)$value)));
    }

    private static function excerpt($value) {
        $value = self::compact($value);
        if (function_exists('mb_substr')) {
            return mb_substr($value, 0, 360, 'UTF-8');
        }
        return strlen($value) <= 1440 ? $value : '';
    }

    /** Numeric syntax is deliberate: no expressions, negative/ambiguous values. */
    private static function parsePrice($value) {
        if (!is_scalar($value) || strlen((string)$value) > 100) {
            throw new InvalidArgumentException('цена должна быть числом от 0 до 1 000 000.');
        }
        $value = self::compact((string)$value);
        $currency = '(?:₽|руб(?:\.|лей|ля)?|р\.?|rub)';
        if (!preg_match('/^(?:'.$currency.'\s*)?([0-9][0-9 ,.]*)(?:\s*'.$currency.')?$/ui', $value, $match)) {
            throw new InvalidArgumentException('цена должна быть числом от 0 до 1 000 000, без формул и отрицательных значений.');
        }
        $number = trim($match[1]);
        if (strpos($number, ' ') !== false) {
            if (!preg_match('/^[0-9]{1,3}(?: [0-9]{3})+(?:[,.][0-9]{1,2})?$/D', $number)) {
                throw new InvalidArgumentException('неверная группировка разрядов в цене «'.$value.'».');
            }
            $number = str_replace(' ', '', $number);
        }
        if (strpos($number, ',') !== false && strpos($number, '.') !== false) {
            if (preg_match('/^[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]{1,2}$/D', $number)) {
                $number = str_replace(',', '', $number);
            } elseif (preg_match('/^[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{1,2}$/D', $number)) {
                $number = str_replace(',', '.', str_replace('.', '', $number));
            } else {
                throw new InvalidArgumentException('неоднозначный десятичный разделитель в цене «'.$value.'».');
            }
        } elseif (strpos($number, ',') !== false) {
            $number = str_replace(',', '.', $number);
        }
        if (!preg_match('/^[0-9]+(?:\.[0-9]{1,2})?$/D', $number) || !is_finite((float)$number)
            || (float)$number > 1000000) {
            throw new InvalidArgumentException('цена должна быть от 0 до 1 000 000, максимум два знака после запятой.');
        }
        return round((float)$number, 2);
    }

    private static function aliases() {
        $extra = array(
            'rough' => array('Черновая обработка', 'Черновой пил', 'Черновой распил', 'Черновой распил без обработки торцов'),
            'clean' => array('Чистовая обработка', 'Чистовой пил', 'Чистовой распил', 'Чистовой распил с обработкой торцов фрезой полировка'),
            'chamfer' => array('Одна фаска (в расчёте всегда две)', 'Одна фаска', 'Фаска с одной стороны', 'Фаска 1x1 2x2 с одной стороны'),
            'sinkCutout' => array('Выпил под раковину', 'Вырез под раковину', 'Выпил под мойку'),
            'sinkGlue' => array('Вклейка мойки', 'Приклеивание мойки'),
            'hobCutout' => array('Выпил под варочную панель', 'Вырез варочной панели'),
            'hobGroove' => array('Паз под варочную панель 6 мм'),
            'euroJoint' => array('Еврозапил', 'Евростык', 'Выпил под еврозапил'),
            'rightJoint' => array('Стык 90 градусов', 'Соединение 90 градусов', 'Запил 90 градусов', 'Запил под угол 90 градусов'),
            'holeSmall' => array('Отверстие 3-10 мм', 'Сверление отверстий 3-10 мм'),
            'holeMedium' => array('Отверстие 12-20 мм', 'Сверление отверстий 12-20 мм'),
            'holeLarge' => array('Отверстие 25-60 мм', 'Сверление отверстий 25-60 мм'),
            'groove' => array('Паз четверть', 'Выборка четверти', 'Дополнительные работы Паз Четверть'),
            'bevel' => array('Торцевой скос 45', 'Торцевой скос 45 градусов'),
            'milling' => array('Нестандартная фрезеровка'),
            'water' => array('Изготовление пазов по пласти', 'Сток для воды', 'Пазы для стока воды')
        );
        $map = array();
        foreach (FeliceCountertopConfig::rateDefinitions() as $code => $definition) {
            $map[self::key($code)] = $code;
            $map[self::key($definition[0])] = $code;
            foreach ($extra[$code] as $alias) {
                $map[self::key($alias)] = $code;
            }
        }
        return $map;
    }

    private static function unitKey($value) {
        $value = self::key(preg_replace('/₽|руб(?:\.|лей|ля)?|rub/ui', '', (string)$value));
        if (in_array($value, array('м', 'мп', 'пм', 'погм', 'метр', 'погонныйметр', 'm'), true)) {
            return 'm';
        }
        if (in_array($value, array('шт', 'штука', 'штук', 'ед', 'pc', 'pcs', 'piece'), true)) {
            return 'piece';
        }
        if (in_array($value, array('соединение', 'стык', 'готовоесоединение', 'joint'), true)) {
            return 'joint';
        }
        if (in_array($value, array('участок', 'штучасток', 'секция', 'section'), true)) {
            return 'section';
        }
        return '';
    }

    private static function readCsv($content) {
        $content = preg_replace('/^\xEF\xBB\xBF/', '', $content);
        if (!preg_match('//u', $content)) {
            if (!function_exists('iconv')) {
                throw new InvalidArgumentException('Сохраните CSV в кодировке UTF-8.');
            }
            $converted = @iconv('Windows-1251', 'UTF-8', $content);
            if ($converted === false || !preg_match('//u', $converted)) {
                throw new InvalidArgumentException('Не удалось определить кодировку CSV. Сохраните файл в UTF-8.');
            }
            $content = $converted;
        }
        if (preg_match('/[\x00-\x08\x0B\x0C\x0E-\x1F]/', $content)) {
            throw new InvalidArgumentException('CSV содержит недопустимые управляющие символы.');
        }
        $headers = array(
            'код' => 'code', 'кодоперации' => 'code', 'code' => 'code',
            'работа' => 'label', 'наименование' => 'label', 'операция' => 'label', 'услуга' => 'label', 'label' => 'label',
            'единица' => 'unit', 'едизм' => 'unit', 'единицаизмерения' => 'unit', 'unit' => 'unit',
            'цена' => 'price', 'ценаруб' => 'price', 'стоимость' => 'price', 'стоимостьзаед' => 'price',
            'тариф' => 'price', 'price' => 'price'
        );
        $first = '';
        foreach (preg_split('/\r\n|\r|\n/', $content) as $line) {
            if (trim($line) !== '') { $first = $line; break; }
        }
        $delimiter = null;
        $best = 0;
        foreach (array(';', ',', "\t") as $candidate) {
            $score = 0;
            foreach (str_getcsv($first, $candidate, '"', '\\') as $cell) {
                if (isset($headers[self::key($cell)])) { $score++; }
            }
            if ($score > $best) { $best = $score; $delimiter = $candidate; }
        }
        if ($best < 3 || $delimiter === null) {
            throw new InvalidArgumentException('В CSV нужны заголовки «Код» или «Работа», «Единица», «Цена». Используйте шаблон.');
        }
        $out = array('rows' => array(), 'errors' => array(), 'warnings' => array());
        $handle = fopen('php://temp/maxmemory:2097152', 'w+b');
        if (!$handle) { throw new RuntimeException('CSV temporary stream is unavailable.'); }
        try {
            fwrite($handle, $content);
            rewind($handle);
            $columns = null;
            $width = 0;
            $record = 0;
            $aliases = self::aliases();
            $definitions = FeliceCountertopConfig::rateDefinitions();
            while (($cells = fgetcsv($handle, self::MAX_BYTES + 1, $delimiter, '"', '\\')) !== false) {
                $record++;
                if ($record > self::MAX_ROWS + 1) {
                    throw new InvalidArgumentException('В CSV допускается не более '.self::MAX_ROWS.' строк.');
                }
                $nonempty = false;
                foreach ($cells as $cell) {
                    if ($cell !== null && trim($cell) !== '') { $nonempty = true; break; }
                }
                if (!$nonempty) { continue; }
                if (count($cells) > 16) {
                    throw new InvalidArgumentException('В CSV допускается не более 16 столбцов.');
                }
                if ($columns === null) {
                    $columns = array();
                    $width = count($cells);
                    foreach ($cells as $i => $cell) {
                        $key = self::key($cell);
                        if (!isset($headers[$key])) { continue; }
                        if (isset($columns[$headers[$key]])) {
                            throw new InvalidArgumentException('В заголовке CSV повторяется столбец «'.$cell.'».');
                        }
                        $columns[$headers[$key]] = $i;
                    }
                    if ((!isset($columns['code']) && !isset($columns['label'])) || !isset($columns['unit']) || !isset($columns['price'])) {
                        throw new InvalidArgumentException('В CSV нужны столбцы «Код» или «Работа», «Единица» и «Цена».');
                    }
                    continue;
                }
                $where = 'Строка '.$record;
                if (count($cells) !== $width) {
                    $out['errors'][] = $where.': число столбцов не совпадает с заголовком. Десятичную запятую в CSV с разделителем-запятой заключайте в кавычки.';
                    continue;
                }
                $tooLong = false;
                foreach ($cells as $cell) { if (strlen((string)$cell) > 1500) { $tooLong = true; } }
                if ($tooLong) {
                    $out['errors'][] = $where.': слишком длинное значение.';
                    continue;
                }
                $rawCode = isset($columns['code']) ? trim((string)$cells[$columns['code']]) : '';
                $label = isset($columns['label']) ? trim((string)$cells[$columns['label']]) : '';
                $code = '';
                if ($rawCode !== '') {
                    foreach ($definitions as $candidate => $unused) {
                        if (strtolower($rawCode) === strtolower($candidate)) { $code = $candidate; break; }
                    }
                } elseif ($label !== '' && isset($aliases[self::key($label)])) {
                    $code = $aliases[self::key($label)];
                }
                if ($code === '') {
                    $out['errors'][] = $where.': не удалось сопоставить операцию «'.self::excerpt($rawCode !== '' ? $rawCode : $label).'». Укажите код из шаблона.';
                    continue;
                }
                if ($label !== '' && isset($aliases[self::key($label)]) && $aliases[self::key($label)] !== $code) {
                    $out['errors'][] = $where.': код и название указывают на разные операции.';
                    continue;
                }
                $unit = $cells[$columns['unit']];
                if (self::unitKey($unit) === '' || self::unitKey($unit) !== self::unitKey($definitions[$code][1])) {
                    $out['errors'][] = $where.': для «'.$definitions[$code][0].'» нужна единица '.$definitions[$code][1].'.';
                    continue;
                }
                $out['rows'][] = array('code' => $code, 'value' => $cells[$columns['price']],
                    'line' => $where, 'source' => self::excerpt(implode(' | ', $cells)));
            }
        } finally {
            fclose($handle);
        }
        return $out;
    }

    private static function readPdf($content) {
        if (strncmp($content, '%PDF-', 5) !== 0) {
            throw new InvalidArgumentException('Файл с расширением PDF не содержит заголовок PDF.');
        }
        if (preg_match('/\/Encrypt\b/', $content)) {
            throw new InvalidArgumentException('PDF защищён паролем. Сохраните открытый текстовый PDF и загрузите его снова.');
        }
        if (!function_exists('mb_convert_encoding') || !function_exists('iconv') || !function_exists('gzuncompress')) {
            throw new InvalidArgumentException('Для чтения PDF на сервере нужны расширения PHP mbstring, iconv и zlib.');
        }
        // Small office price lists only: bound streams before decompression.
        if (preg_match_all('/\bstream[\r\n]/', $content) > 80 || preg_match_all('/\b[0-9]+\s+[0-9]+\s+obj\b/', $content) > 2048) {
            throw new InvalidArgumentException('Слишком сложный PDF. Экспортируйте только страницы с ценами обработки.');
        }
        require_once __DIR__.'/pdf_loader.php';
        try {
            $config = new \FeliceHplVendor\PdfParser\Config();
            $config->setDecodeMemoryLimit(1048576);
            $config->setMaxNestingDepth(64);
            $config->setRetainImageContent(false);
            $config->setHorizontalOffset("\t");
            $parser = new \FeliceHplVendor\PdfParser\Parser(array(), $config);
            $pdf = $parser->parseContent($content);
            $objects = $pdf->getObjects();
            if (count($objects) > 2048) {
                throw new InvalidArgumentException('В PDF слишком много объектов для прайса.');
            }
            $decodedBytes = 0;
            foreach ($objects as $object) {
                $decodedBytes += strlen((string)$object->getContent());
                if ($decodedBytes > 12582912) {
                    throw new InvalidArgumentException('Распакованный PDF слишком большой. Экспортируйте только таблицу обработки.');
                }
            }
            $pages = $pdf->getPages();
            if (!$pages || count($pages) > self::MAX_PDF_PAGES) {
                throw new InvalidArgumentException('В PDF допускается от 1 до '.self::MAX_PDF_PAGES.' страниц.');
            }
            $pageLines = array();
            $textSize = 0;
            foreach ($pages as $pageIndex => $page) {
                $points = $page->getDataTm();
                if (count($points) > 15000) {
                    throw new InvalidArgumentException('В PDF слишком сложная таблица. Экспортируйте таблицу обработки отдельно.');
                }
                $lines = self::pdfLines($points);
                foreach ($lines as $line) { $textSize += strlen($line['text']); }
                if ($textSize > 204800) {
                    throw new InvalidArgumentException('В PDF слишком много текста для прайса обработки.');
                }
                $pageLines[$pageIndex + 1] = $lines;
            }
        } catch (InvalidArgumentException $e) {
            throw $e;
        } catch (Throwable $e) {
            throw new InvalidArgumentException('Не удалось прочитать структуру PDF. Экспортируйте прайс как текстовый PDF без пароля; скан или фотография не распознаются.');
        }
        if ($textSize < 10) {
            throw new InvalidArgumentException('PDF не содержит доступного текста: вероятно, это скан или фотография. Загрузите PDF, экспортированный из исходной таблицы, либо CSV по шаблону.');
        }
        return self::pdfRows($pageLines);
    }

    /** Group nearby baselines, then sort top-to-bottom / left-to-right. */
    private static function pdfLines(array $points) {
        $fragments = array();
        foreach ($points as $point) {
            if (!isset($point[0][4], $point[0][5], $point[1]) || !is_scalar($point[1])) { continue; }
            $text = self::compact((string)$point[1]);
            if ($text === '' || !preg_match('//u', $text)) { continue; }
            $x = (float)$point[0][4];
            $y = (float)$point[0][5];
            if (!is_finite($x) || !is_finite($y) || abs($x) > 100000 || abs($y) > 100000) {
                throw new InvalidArgumentException('Неверные координаты текста в PDF.');
            }
            $fragments[] = array('x' => $x, 'y' => $y, 'text' => $text);
        }
        usort($fragments, function($a, $b) {
            if (abs($a['y'] - $b['y']) > 0.001) { return $a['y'] < $b['y'] ? 1 : -1; }
            return $a['x'] <=> $b['x'];
        });
        $lines = array();
        foreach ($fragments as $fragment) {
            $last = count($lines) - 1;
            if ($last < 0 || abs($lines[$last]['y'] - $fragment['y']) > 1.8) {
                $lines[] = array('y' => $fragment['y'], 'parts' => array($fragment));
            } else {
                $lines[$last]['parts'][] = $fragment;
            }
        }
        foreach ($lines as &$line) {
            usort($line['parts'], function($a, $b) { return $a['x'] <=> $b['x']; });
            $line['text'] = implode(' ', array_map(function($part) { return $part['text']; }, $line['parts']));
        }
        unset($line);
        return $lines;
    }

    private static function pdfFamily($text) {
        $text = self::lower($text);
        $patterns = array(
            'sinkGlue' => '/(?:прикле|вкле|приклеива).*мойк/u',
            'hobGroove' => '/паз.*вароч/u',
            'bothCutouts' => '/(?:выпил|вырез).*(?:раковин|мойк).*вароч/u',
            'hobCutout' => '/(?:выпил|вырез).*вароч/u',
            'sinkCutout' => '/(?:выпил|вырез).*(?:раковин|мойк)/u',
            'rough' => '/чернов.*(?:распил|пил|обработ)/u',
            'clean' => '/чистов.*(?:распил|пил|обработ)/u',
            'holes' => '/(?:сверлен.*отверст|отверсти.*(?:ø|ǿ|Ǿ|диаметр|3|12|25))/u',
            'water' => '/(?:паз.*пласт|сток.*вод|канавк.*вод)/u',
            'groove' => '/(?:паз|выборк).*четверт/u',
            'bevel' => '/(?:торцев.*скос|скос.*(?:торц|45))/u',
            'chamfer' => '/фаск/u',
            'milling' => '/(?:нестандартн.*детал|(?:нестандартн|фигурн).*фрезер|фрезеров)/u',
            'joints' => '/(?:еврозапил|евростык)/u',
            'rightJoint' => '/(?:стык|соединен|запил).*(?:90|прям)/u'
        );
        foreach ($patterns as $family => $pattern) {
            if (preg_match($pattern, $text)) { return $family; }
        }
        return '';
    }

    private static function pdfAmount($line) {
        // A monetary cell can be separated into adjacent PDF text fragments.
        $text = self::compact($line['text']);
        $currency = '(?:₽|руб(?:\.|лей|ля)?|р\.|rub)';
        if (preg_match('/(?:^|\s)('.$currency.'\s*[0-9][0-9 ,.]*[0-9]|'.$currency.'\s*[0-9])\s*$/ui', $text, $match)) {
            return trim($match[1]);
        }
        if (preg_match('/(?:^|\s)([0-9][0-9 ,.]*\s*'.$currency.')\s*$/ui', $text, $match)) {
            return trim($match[1]);
        }
        // Plain numeric cells only when separate from the operation/units.
        $parts = $line['parts'];
        if (count($parts) >= 2) {
            $last = $parts[count($parts) - 1]['text'];
            if (preg_match('/^[0-9]+(?:[ ,.][0-9]+)*$/D', $last)) {
                return $last;
            }
        }
        return null;
    }

    private static function pdfThickness($text) {
        $text = self::lower($text);
        if (preg_match('/(?:hpl|толщин[а-я -]*|плит[а-я -]*)\s*([0-9]{1,2})\s*[-–—]\s*([0-9]{1,2})\s*мм?/u', $text, $m)) {
            if ((int)$m[1] > (int)$m[2]) { return null; }
            return (int)$m[1] <= 12 && (int)$m[2] >= 12;
        }
        if (preg_match('/(?:hpl|толщин[а-я -]*|плит[а-я -]*)\s*([0-9]{1,2})\s*мм?/u', $text, $m)) {
            return (int)$m[1] === 12;
        }
        return null;
    }

    private static function pdfHole($text) {
        $text = str_replace(array('Ǿ', 'ǿ', 'Ø', 'ø', '⌀'), '', self::lower($text));
        foreach (array('holeSmall' => array(3, 10), 'holeMedium' => array(12, 20), 'holeLarge' => array(25, 60)) as $code => $range) {
            $pattern = '/(?<![0-9])'.$range[0].'\s*(?:мм?)?\s*(?:до|[-–—])\s*'.$range[1].'\s*мм?/u';
            if (preg_match($pattern, $text)) { return $code; }
        }
        return '';
    }

    private static function pdfUnitValid($text, $code) {
        $text = self::lower($text);
        if (in_array($code, array('rough', 'clean', 'chamfer', 'groove', 'bevel', 'milling'), true)) {
            return (bool)preg_match('/(?:м\s*\.\s*п\.?|п(?:ог)?\.?\s*м\.?|₽\s*\/\s*м|руб\.?\s*\/\s*м|погонн[а-я ]*метр)/u', $text);
        }
        // Source PDF uses шт. for one ready joint, and шт.(участок) for water.
        if (in_array($code, array('euroJoint', 'rightJoint'), true)) {
            return (bool)preg_match('/(?:шт\.?|соединени|стык)/u', $text);
        }
        if ($code === 'water') {
            return (bool)preg_match('/(?:участок|секци)/u', $text);
        }
        return (bool)preg_match('/(?:шт\.?|штук)/u', $text);
    }

    private static function pdfRows(array $pageLines) {
        $out = array('rows' => array(), 'errors' => array(), 'warnings' => array(
            'Из PDF импортируются только работы для HPL 12 мм. Цены листов и остатки из файла не используются.'
        ));
        $thinIgnored = 0;
        foreach ($pageLines as $pageNumber => $lines) {
            $family = '';
            $operationSource = '';
            $priceTable = false;
            $materialSection = false;
            foreach ($lines as $index => $line) {
                $text = self::compact($line['text']);
                $lower = self::lower($text);
                $where = 'PDF, стр. '.$pageNumber.', строка '.($index + 1);
                if (preg_match('/(?:цена\s+на\s+компакт|фартук|остат[кк]|поставка\s+на|наличие\s+на\s+склад)/u', $lower)) {
                    $materialSection = true;
                }
                if ($materialSection) { continue; }
                if (preg_match('/операци.*(?:характеристик|стоимост|цена)/u', $lower)) { $priceTable = true; }
                $identified = self::pdfFamily($text);
                if ($identified !== '') {
                    $family = $identified;
                    $operationSource = $text;
                    $priceTable = true;
                }
                $amount = self::pdfAmount($line);
                if ($amount === null) { continue; }
                if (!$priceTable) { continue; }
                if ($family === '') {
                    $out['errors'][] = $where.': есть цена, но операция не распознана: '.self::excerpt($text);
                    continue;
                }
                // A new numbered unknown operation must never inherit the last one.
                $jointContinuation = $family === 'joints'
                    && preg_match('/^\s*90\s*(?:°|град(?:\.|усов)?|г\b)/u', $lower);
                if ($identified === '' && !$jointContinuation && preg_match('/^\s*[0-9]{1,3}\s+[А-Яа-яЁё]/u', $text)) {
                    $out['errors'][] = $where.': не распознана новая операция: '.self::excerpt($text);
                    $family = '';
                    continue;
                }
                $codes = array();
                if ($family === 'rough' || $family === 'clean' || $family === 'milling') {
                    $thickness = self::pdfThickness($text);
                    if ($thickness === false) { $thinIgnored++; continue; }
                    if ($thickness === null) {
                        $out['errors'][] = $where.': для «'.$family.'» не указана толщина, включающая 12 мм: '.self::excerpt($text);
                        continue;
                    }
                    $codes[] = $family;
                } elseif ($family === 'holes') {
                    $hole = self::pdfHole($text);
                    if ($hole === '') {
                        $out['errors'][] = $where.': не удалось определить диапазон диаметра отверстия (3–10, 12–20 или 25–60 мм).';
                        continue;
                    }
                    $codes[] = $hole;
                } elseif ($family === 'bothCutouts') {
                    $codes = array('sinkCutout', 'hobCutout');
                } elseif ($family === 'joints') {
                    $codes[] = preg_match('/(?<![0-9])90\s*(?:°|град|г\b)/u', $lower) ? 'rightJoint' : 'euroJoint';
                } else {
                    $codes[] = $family;
                }
                if ($family === 'chamfer' && preg_match('/(?:двух|две|2)\s*сторон/u', $lower)) {
                    $out['errors'][] = $where.': в прайсе фаска указана за две стороны. Нужен тариф одной стороны; сумма автоматически не делится.';
                    continue;
                }
                foreach ($codes as $code) {
                    if (!self::pdfUnitValid($text, $code)) {
                        $out['errors'][] = $where.': не удалось подтвердить единицу измерения для «'.FeliceCountertopConfig::rateDefinitions()[$code][0].'».';
                        continue;
                    }
                    $source = $identified !== '' ? $text : $operationSource.' / '.$text;
                    $out['rows'][] = array('code' => $code, 'value' => $amount, 'line' => $where, 'source' => self::excerpt($source));
                }
                if (count($out['rows']) > self::MAX_ROWS) {
                    throw new InvalidArgumentException('В PDF слишком много строк обработки.');
                }
            }
        }
        if ($thinIgnored) {
            $out['warnings'][] = 'Пропущено строк для другой толщины: '.$thinIgnored.'. Используются только тарифы, включающие 12 мм.';
        }
        return $out;
    }
}
