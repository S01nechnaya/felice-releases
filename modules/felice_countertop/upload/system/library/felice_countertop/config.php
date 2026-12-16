<?php
/**
 * New HPL settings use module_felice_countertop_hpl.
 * The old module_felice_countertop_data setting is never overwritten.
 */
class FeliceCountertopConfig {
    const VERSION = '0.2.9';
    const SETTINGS_KEY = 'module_felice_countertop_hpl';

    public static function defaults() {
        return array(
            'rates' => array(
                'rough' => 310, 'clean' => 520, 'chamfer' => 250,
                'sinkCutout' => 2900, 'sinkGlue' => 4000, 'hobCutout' => 2900, 'hobGroove' => 2900,
                'euroJoint' => 2800, 'rightJoint' => 1800,
                'holeSmall' => 200, 'holeMedium' => 284, 'holeLarge' => 480,
                'groove' => 380, 'bevel' => 612, 'milling' => 1004, 'water' => 2240,
                'tiePack' => 660
            ),
            'settings' => array('kerf' => 2, 'allowance' => 2, 'maxParts' => 20),
            'overrides' => array()
        );
    }

    public static function rateDefinitions() {
        return array(
            'rough' => array('Черновой рез без фасок', '₽/м'),
            'clean' => array('Чистовой рез — основной тариф', '₽/м'),
            'chamfer' => array('Одна фаска — только для чистового реза', '₽/м'),
            'sinkCutout' => array('Вырез под мойку', '₽/шт.'),
            'sinkGlue' => array('Приклейка мойки', '₽/шт.'),
            'hobCutout' => array('Вырез под варочную панель', '₽/шт.'),
            'hobGroove' => array('Паз под варочную панель', '₽/шт.'),
            'euroJoint' => array('Готовый евростык', '₽/соединение'),
            'rightJoint' => array('Готовый стык 90°', '₽/соединение'),
            'holeSmall' => array('Отверстие Ø 3–10 мм', '₽/шт.'),
            'holeMedium' => array('Отверстие Ø 12–20 мм', '₽/шт.'),
            'holeLarge' => array('Отверстие Ø 25–60 мм', '₽/шт.'),
            'groove' => array('Паз / выборка четверти', '₽/м'),
            'bevel' => array('Скос торца 45°', '₽/м'),
            'milling' => array('Фигурная фрезеровка', '₽/м'),
            'water' => array('Канавки для стока воды', '₽/участок')
        );
    }

    /** Accessories are priced separately and are not processing-PDF operations. */
    public static function accessoryDefinitions() {
        return array('tiePack' => array('Стяжки для соединений', '₽/уп.'));
    }

    public static function load($saved) {
        $out = self::defaults();
        if (!is_array($saved)) {
            return $out;
        }
        if (isset($saved['rates']) && is_array($saved['rates'])) {
            foreach ($out['rates'] as $key => $unused) {
                if (isset($saved['rates'][$key]) && is_numeric($saved['rates'][$key])
                    && is_finite((float)$saved['rates'][$key])
                    && (float)$saved['rates'][$key] >= 0
                    && (float)$saved['rates'][$key] <= 1000000) {
                    $out['rates'][$key] = round((float)$saved['rates'][$key], 2);
                }
            }
        }
        if (isset($saved['overrides']) && is_array($saved['overrides'])) {
            foreach ($saved['overrides'] as $id => $row) {
                try {
                    $normal = self::normalizeOverride($id, $row);
                    $out['overrides'][(string)$normal['id']] = $normal['data'];
                } catch (InvalidArgumentException $e) {
                    // A malformed old row must not break the public page.
                }
            }
        }
        return $out;
    }

    public static function normalize($input) {
        if (!is_array($input)) {
            throw new InvalidArgumentException('Неверные настройки калькулятора.');
        }
        $out = self::defaults();
        if (isset($input['settings'])) {
            if (!is_array($input['settings'])) {
                throw new InvalidArgumentException('Неверные параметры раскроя.');
            }
            foreach ($out['settings'] as $key => $value) {
                if (isset($input['settings'][$key]) && (string)$input['settings'][$key] !== (string)$value) {
                    throw new InvalidArgumentException('В этой версии: пропил 2 мм, припуск 2 мм с каждой стороны, до 20 деталей.');
                }
            }
        }
        if (isset($input['rates']) && !is_array($input['rates'])) {
            throw new InvalidArgumentException('Неверный формат тарифов.');
        }
        $definitions = self::rateDefinitions() + self::accessoryDefinitions();
        foreach ($out['rates'] as $key => $value) {
            if (!isset($input['rates'][$key])) {
                continue;
            }
            $number = is_scalar($input['rates'][$key]) ? str_replace(',', '.', (string)$input['rates'][$key]) : '';
            if (!is_numeric($number) || !is_finite((float)$number) || (float)$number < 0 || (float)$number > 1000000) {
                throw new InvalidArgumentException('Тариф «'.$definitions[$key][0].'»: укажите число от 0 до 1 000 000.');
            }
            $out['rates'][$key] = round((float)$number, 2);
        }
        if (isset($input['overrides'])) {
            if (!is_array($input['overrides']) || count($input['overrides']) > 500) {
                throw new InvalidArgumentException('Допустимо не более 500 исключений каталога.');
            }
            foreach ($input['overrides'] as $id => $row) {
                $normal = self::normalizeOverride($id, $row);
                if (isset($out['overrides'][(string)$normal['id']])) {
                    throw new InvalidArgumentException('Товар #'.$normal['id'].' указан дважды.');
                }
                $out['overrides'][(string)$normal['id']] = $normal['data'];
            }
        }
        return $out;
    }

    public static function overridesFromRows($rows) {
        if (!is_array($rows) || count($rows) > 500) {
            throw new InvalidArgumentException('Неверная таблица исключений.');
        }
        $out = array();
        foreach ($rows as $row) {
            if (!is_array($row)) {
                throw new InvalidArgumentException('Неверная строка исключений.');
            }
            $id = isset($row['product_id']) && is_scalar($row['product_id']) ? trim((string)$row['product_id']) : '';
            if ($id === '') {
                continue;
            }
            if (isset($out[$id])) {
                throw new InvalidArgumentException('Товар #'.$id.' указан дважды.');
            }
            unset($row['product_id']);
            $out[$id] = $row;
        }
        return $out;
    }

    private static function normalizeOverride($id, $row) {
        if (!is_scalar($id) || !preg_match('/^[1-9][0-9]{0,9}$/', (string)$id) || (float)$id > 2147483647 || !is_array($row)) {
            throw new InvalidArgumentException('Исключение каталога: нужен корректный ID товара.');
        }
        $out = array();
        foreach (array('length', 'width') as $key) {
            if (!isset($row[$key]) || $row[$key] === '') {
                continue;
            }
            if (!is_scalar($row[$key]) || !preg_match('/^[0-9]+$/', (string)$row[$key])
                || (int)$row[$key] < 10 || (int)$row[$key] > 50000) {
                throw new InvalidArgumentException('Товар #'.$id.': длина и ширина задаются целыми миллиметрами, от 10 до 50 000.');
            }
            $out[$key] = (int)$row[$key];
        }
        foreach (array('decorKey' => 120, 'decorName' => 160, 'finish' => 160) as $key => $limit) {
            if (!isset($row[$key]) || $row[$key] === '') {
                continue;
            }
            if (!is_scalar($row[$key]) || strlen((string)$row[$key]) > $limit * 4 || preg_match('/[\x00-\x1f]/', (string)$row[$key])) {
                throw new InvalidArgumentException('Товар #'.$id.': неверный текст в поле '.$key.'.');
            }
            $text = trim(strip_tags((string)$row[$key]));
            if ($text !== '') {
                $out[$key] = $text;
            }
        }
        if (isset($out['decorKey']) && !isset($out['finish'])) {
            throw new InvalidArgumentException('Товар #'.$id.': для ручного объединения форматов укажите также одинаковую отделку.');
        }
        foreach (array('directional', 'enabled') as $key) {
            if (!array_key_exists($key, $row) || $row[$key] === '' || $row[$key] === null) {
                continue;
            }
            if (!in_array($row[$key], array(true, false, 0, 1, '0', '1'), true)) {
                throw new InvalidArgumentException('Товар #'.$id.': неверное значение '.$key.'.');
            }
            $out[$key] = (bool)$row[$key];
        }
        return array('id' => (int)$id, 'data' => $out);
    }
}
