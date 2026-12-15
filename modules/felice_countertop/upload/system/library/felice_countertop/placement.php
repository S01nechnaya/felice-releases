<?php
/** Module-owned category and admin entry events; no theme or product settings are changed. */
class FeliceCountertopPlacement {
    const CATEGORY_KEY = 'module_felice_countertop_category_id';

    public static function events() {
        return array_merge(self::categoryEvents(), self::adminEvents());
    }

    public static function adminEvents() {
        return array(array('code' => 'felice_hpl_installer_entry',
            'trigger' => 'admin/view/marketplace/installer/after',
            'action' => 'extension/module/felice_countertop/installerEntry'));
    }

    public static function categoryEvents() {
        return array(
            array('code' => 'felice_hpl_category_assets',
                'trigger' => 'catalog/controller/product/category/before',
                'action' => 'extension/module/felice_countertop/categoryBefore'),
            array('code' => 'felice_hpl_category_entry',
                'trigger' => 'catalog/view/product/category/before',
                'action' => 'extension/module/felice_countertop/categoryView')
        );
    }

    public static function categoryId($value) {
        if (!is_int($value) && !is_string($value)) {
            throw new InvalidArgumentException('ID категории должен быть целым числом. Для автоматического выбора укажите 0.');
        }
        $value = trim((string)$value);
        if (!preg_match('/\A(?:0|[1-9][0-9]{0,9})\z/D', $value) || (float)$value > 2147483647) {
            throw new InvalidArgumentException('ID категории должен быть целым числом от 0 до 2147483647.');
        }
        return (int)$value;
    }

    public static function currentCategoryId($path) {
        if (!is_string($path) || !preg_match('/\A[1-9][0-9]*(?:_[1-9][0-9]*)*\z/D', $path)) {
            return 0;
        }
        $parts = explode('_', $path);
        $last = array_pop($parts);
        return strlen($last) <= 10 && (float)$last <= 2147483647 ? (int)$last : 0;
    }

    private static function baseQuery($storeId, $languageId) {
        return 'SELECT DISTINCT c.category_id, (SELECT cd.name FROM '.DB_PREFIX.'category_description cd '
            .'WHERE cd.category_id=c.category_id ORDER BY (cd.language_id='.(int)$languageId.') DESC, cd.language_id LIMIT 1) AS name '
            .'FROM '.DB_PREFIX.'category c INNER JOIN '.DB_PREFIX.'category_to_store cts ON cts.category_id=c.category_id '
            .'WHERE c.status=1 AND cts.store_id='.(int)$storeId;
    }

    private static function result($rows, $source) {
        if (count($rows) !== 1) {
            return array('id' => 0, 'name' => '', 'source' => count($rows) > 1 ? 'ambiguous' : 'missing',
                'message' => count($rows) > 1
                    ? 'Найдено несколько подходящих категорий. Укажите ID нужной категории — до этого блок не показывается.'
                    : 'Категория не найдена или отключена в этом магазине. Укажите ID категории «Компакт плита HPL».');
        }
        $id = (int)$rows[0]['category_id'];
        return array('id' => $id, 'name' => (string)$rows[0]['name'], 'source' => $source,
            'message' => ($source === 'configured' ? 'Выбрана категория' : 'Автоматически найдена категория')
                .' «'.(string)$rows[0]['name'].'» (ID '.$id.').');
    }

    /** A unique exact SEO keyword wins; exact category name is the fallback. No partial-name guesses. */
    public static function resolve($db, $storeId, $languageId, $configuredId = 0) {
        $id = self::categoryId($configuredId === null ? 0 : $configuredId);
        $base = self::baseQuery($storeId, $languageId);
        if ($id > 0) {
            return self::result($db->query($base.' AND c.category_id='.$id.' LIMIT 2')->rows, 'configured');
        }
        $rows = $db->query($base.' AND EXISTS (SELECT 1 FROM '.DB_PREFIX.'seo_url su '
            ."WHERE su.query=CONCAT('category_id=', c.category_id) AND su.keyword='kompakt-plita-hpl' AND su.store_id="
            .(int)$storeId.') LIMIT 2')->rows;
        if ($rows) {
            return self::result($rows, 'slug');
        }
        $rows = $db->query($base.' AND EXISTS (SELECT 1 FROM '.DB_PREFIX.'category_description cd_match '
            ."WHERE cd_match.category_id=c.category_id AND TRIM(cd_match.name)='Компакт плита HPL') LIMIT 2")->rows;
        return self::result($rows, 'name');
    }
}
