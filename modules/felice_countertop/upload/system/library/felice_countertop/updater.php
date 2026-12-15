<?php
require_once __DIR__.'/config.php';

/**
 * Module-only updater. Downloads are data: no installer scripts are evaluated.
 * The fixed HTTPS feed is the trust source; SHA-256 is not a digital signature.
 */
class FeliceCountertopUpdater {
    const MODULE = 'felice_countertop';
    const FEED = 'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/latest-countertop-v2.json';
    const FEED_SCHEMA = 'felice.countertop.feed.v1';
    const PACKAGE_SCHEMA = 'felice.countertop.package.v1';
    const MAX_ZIP = 16777216;
    const MAX_TOTAL = 33554432;
    const MAX_FILE = 4194304;
    const MAX_ENTRIES = 500;

    private $roots;
    private $storage;
    private $currentVersion;
    private $opencartVersion;
    private $phpVersion;
    private $restoreWritesStarted = false;

    public function __construct($roots, $storage, $currentVersion = null, $opencartVersion = null, $phpVersion = null) {
        $this->roots = $roots;
        $this->storage = rtrim($storage, '/\\').'/felice_countertop_updates';
        $this->currentVersion = $currentVersion === null ? FeliceCountertopConfig::VERSION : $currentVersion;
        $this->opencartVersion = $opencartVersion === null ? (defined('VERSION') ? VERSION : '') : $opencartVersion;
        $this->phpVersion = $phpVersion === null ? PHP_VERSION : $phpVersion;
    }

    private static function version($value) {
        return is_string($value) && (bool)preg_match('/^[0-9]{1,3}(?:\.[0-9]{1,6}){2,3}$/', $value);
    }

    public static function allowedPackageUrl($url) {
        return is_string($url) && (bool)preg_match(
            '~\Ahttps://raw\.githubusercontent\.com/S01nechnaya/felice-releases/main/releases/[A-Za-z0-9][A-Za-z0-9_.-]{0,180}\.ocmod\.zip\z~D',
            $url
        );
    }

    public static function allowedPath($path) {
        if (!is_string($path) || strlen($path) > 240 || !preg_match('~\A[A-Za-z0-9_./-]+\z~D', $path)
            || $path[0] === '/' || strpos($path, '//') !== false) {
            return false;
        }
        foreach (explode('/', $path) as $segment) {
            if ($segment === '' || $segment === '.' || $segment === '..') {
                return false;
            }
        }
        $exact = array(
            'admin/controller/extension/module/felice_countertop.php',
            'admin/view/template/extension/module/felice_countertop.twig',
            'admin/view/javascript/felice_countertop_admin.js',
            'catalog/controller/extension/module/felice_countertop.php',
            'catalog/view/theme/default/template/extension/module/felice_countertop.twig',
            'catalog/view/theme/default/template/extension/module/felice_countertop_disabled.twig',
            'catalog/view/javascript/felice_countertop/style.css'
        );
        if (in_array($path, $exact, true)) {
            return true;
        }
        return (bool)preg_match('~\A(?:'
            .'(?:admin|catalog)/language/[a-z]{2}-[a-z]{2}/extension/module/felice_countertop\.php'
            .'|catalog/view/javascript/felice_countertop/[A-Za-z0-9_-]+\.js'
            .'|catalog/view/stylesheet/felice_countertop/[A-Za-z0-9_-]+\.css'
            .'|system/library/felice_countertop/(?!install(?:\.|_))[A-Za-z0-9_-]+\.php'
            .')\z~D', $path);
    }

    public static function validateFeed($feed, $currentVersion, $opencartVersion, $phpVersion, $requireNewer = true) {
        if (!is_array($feed) || !isset($feed['schema'], $feed['module'], $feed['version'], $feed['package_url'],
            $feed['sha256'], $feed['min_opencart'], $feed['max_opencart_exclusive'], $feed['min_php'])
            || $feed['schema'] !== self::FEED_SCHEMA || $feed['module'] !== self::MODULE
            || !self::version($feed['version']) || !self::allowedPackageUrl($feed['package_url'])
            || !is_string($feed['sha256']) || !preg_match('/\A[a-f0-9]{64}\z/D', $feed['sha256'])
            || !self::version($feed['min_opencart']) || !self::version($feed['max_opencart_exclusive'])
            || !self::version($feed['min_php'])) {
            throw new RuntimeException('Каталог обновлений имеет неверный формат или источник пакета.');
        }
        if (!preg_match('/^[0-9]+(?:\.[0-9]+){1,3}/', (string)$opencartVersion, $match)) {
            throw new RuntimeException('Не удалось определить версию OpenCart.');
        }
        $oc = $match[0];
        if (version_compare($oc, '3.0.0.0', '<') || version_compare($oc, '4.0.0.0', '>=')
            || version_compare($oc, $feed['min_opencart'], '<')
            || version_compare($oc, $feed['max_opencart_exclusive'], '>=')) {
            throw new RuntimeException('Обновление несовместимо с установленной версией OpenCart.');
        }
        if (version_compare((string)$phpVersion, '7.3.0', '<') || version_compare((string)$phpVersion, $feed['min_php'], '<')) {
            throw new RuntimeException('Для обновления нужна PHP '.$feed['min_php'].' или новее (не ниже 7.3).');
        }
        if ($requireNewer && (!self::version($currentVersion) || version_compare($feed['version'], $currentVersion, '<='))) {
            throw new RuntimeException('Пакет должен быть новее установленной версии.');
        }
        $feed['notes'] = isset($feed['notes']) && is_scalar($feed['notes']) ? substr((string)$feed['notes'], 0, 12000) : '';
        return $feed;
    }

    public function check() {
        $json = $this->download(self::FEED, 65536);
        $feed = json_decode($json, true);
        if (json_last_error() !== JSON_ERROR_NONE) {
            throw new RuntimeException('GitHub вернул некорректный каталог обновлений.');
        }
        $feed = self::validateFeed($feed, $this->currentVersion, $this->opencartVersion, $this->phpVersion, false);
        $feed['available'] = version_compare($feed['version'], $this->currentVersion, '>');
        return $feed;
    }

    private function download($url, $limit, $file = null) {
        if ($url !== self::FEED && !self::allowedPackageUrl($url)) {
            throw new RuntimeException('Недопустимый адрес загрузки.');
        }
        if (!function_exists('curl_init')) {
            throw new RuntimeException('Для загрузки обновлений требуется расширение PHP cURL.');
        }
        $handle = $file === null ? null : @fopen($file, 'xb');
        if ($file !== null && $handle === false) {
            throw new RuntimeException('Не удалось создать временный файл пакета.');
        }
        $body = '';
        $bytes = 0;
        $tooLarge = false;
        $ch = curl_init($url);
        curl_setopt_array($ch, array(
            CURLOPT_CONNECTTIMEOUT => 10, CURLOPT_TIMEOUT => 60,
            CURLOPT_FOLLOWLOCATION => false, CURLOPT_MAXREDIRS => 0,
            CURLOPT_SSL_VERIFYPEER => true, CURLOPT_SSL_VERIFYHOST => 2,
            CURLOPT_PROTOCOLS => CURLPROTO_HTTPS,
            CURLOPT_USERAGENT => 'FELICE-Countertop/'.$this->currentVersion,
            CURLOPT_WRITEFUNCTION => function($curl, $chunk) use (&$body, &$bytes, &$tooLarge, $limit, $handle) {
                $bytes += strlen($chunk);
                if ($bytes > $limit) {
                    $tooLarge = true;
                    return 0;
                }
                if ($handle !== null) {
                    $written = fwrite($handle, $chunk);
                    return $written === false ? 0 : $written;
                }
                $body .= $chunk;
                return strlen($chunk);
            }
        ));
        $ok = curl_exec($ch);
        $status = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
        curl_close($ch);
        if ($handle !== null) {
            fclose($handle);
        }
        if ($ok === false || $status !== 200 || $tooLarge) {
            if ($file !== null && is_file($file)) {
                @unlink($file);
            }
            throw new RuntimeException($tooLarge ? 'Пакет превышает разрешённый размер.' : 'Не удалось скачать обновление с GitHub (HTTP '.$status.').');
        }
        return $body;
    }

    /** Validate all entries before a single installed file is changed. */
    public static function inspectArchive($archive, $feed) {
        if (!class_exists('ZipArchive')) {
            throw new RuntimeException('Для установки требуется расширение PHP ZipArchive.');
        }
        if (!is_file($archive) || is_link($archive) || filesize($archive) > self::MAX_ZIP
            || !isset($feed['sha256']) || !hash_equals($feed['sha256'], hash_file('sha256', $archive))) {
            throw new RuntimeException('Контрольная сумма SHA-256 пакета не совпадает.');
        }
        $zip = new ZipArchive();
        if ($zip->open($archive, ZipArchive::CHECKCONS) !== true) {
            throw new RuntimeException('Не удалось открыть ZIP-пакет.');
        }
        try {
            if ($zip->numFiles < 2 || $zip->numFiles > self::MAX_ENTRIES) {
                throw new RuntimeException('Неверное количество файлов в пакете.');
            }
            $entries = array();
            $seen = array();
            $total = 0;
            for ($i = 0; $i < $zip->numFiles; $i++) {
                $stat = $zip->statIndex($i);
                if (!$stat || !isset($stat['name'], $stat['size'], $stat['comp_size'])) {
                    throw new RuntimeException('Повреждённая запись ZIP.');
                }
                $name = $stat['name'];
                if (!is_string($name) || strlen($name) > 250 || !preg_match('~\A[A-Za-z0-9_./-]+\z~D', $name)
                    || $name[0] === '/' || strpos($name, '//') !== false || strpos($name, '\\') !== false) {
                    throw new RuntimeException('Архив содержит запрещённый путь.');
                }
                foreach (explode('/', rtrim($name, '/')) as $part) {
                    if ($part === '' || $part === '.' || $part === '..') {
                        throw new RuntimeException('Архив содержит запрещённый путь.');
                    }
                }
                $canonical = strtolower(rtrim($name, '/'));
                if (isset($seen[$canonical])) {
                    throw new RuntimeException('Архив содержит повторяющиеся пути.');
                }
                $seen[$canonical] = true;
                $opsys = 0;
                $attributes = 0;
                if ($zip->getExternalAttributesIndex($i, $opsys, $attributes)) {
                    $type = ($attributes >> 16) & 0170000;
                    if ($type !== 0 && $type !== 0100000 && $type !== 0040000) {
                        throw new RuntimeException('Ссылки и специальные файлы в ZIP запрещены.');
                    }
                }
                if (!empty($stat['encryption_method']) || $stat['size'] < 0 || $stat['size'] > self::MAX_FILE
                    || ($stat['size'] > 0 && ($stat['comp_size'] <= 0 || $stat['size'] / $stat['comp_size'] > 200))) {
                    throw new RuntimeException('Недопустимый размер или сжатие файла в ZIP.');
                }
                $total += $stat['size'];
                if ($total > self::MAX_TOTAL) {
                    throw new RuntimeException('Распакованный пакет слишком большой.');
                }
                if (substr($name, -1) === '/') {
                    if (strpos($name, 'upload/') !== 0) {
                        throw new RuntimeException('Неизвестный каталог в ZIP.');
                    }
                    continue;
                }
                if ($name !== 'felice-countertop-package.json' && $name !== 'install.xml' && $name !== 'README_RU.md'
                    && (strpos($name, 'upload/') !== 0 || !self::allowedPath(substr($name, 7)))) {
                    throw new RuntimeException('Пакет содержит файл за пределами модуля.');
                }
                $entries[$name] = $stat;
            }
            if (!isset($entries['felice-countertop-package.json']) || $entries['felice-countertop-package.json']['size'] > 131072) {
                throw new RuntimeException('В ZIP нет паспорта модуля.');
            }
            $manifest = json_decode($zip->getFromName('felice-countertop-package.json'), true);
            if (!is_array($manifest) || !isset($manifest['schema'], $manifest['module'], $manifest['version'], $manifest['files'])
                || $manifest['schema'] !== self::PACKAGE_SCHEMA || $manifest['module'] !== self::MODULE
                || $manifest['version'] !== $feed['version'] || !is_array($manifest['files'])
                || !count($manifest['files']) || count($manifest['files']) > 250) {
                throw new RuntimeException('Паспорт пакета не соответствует выбранному выпуску.');
            }
            $files = array();
            foreach ($manifest['files'] as $entry) {
                if (!is_array($entry) || !isset($entry['path'], $entry['sha256']) || !self::allowedPath($entry['path'])
                    || !is_string($entry['sha256']) || !preg_match('/\A[a-f0-9]{64}\z/D', $entry['sha256'])
                    || isset($files[$entry['path']]) || !isset($entries['upload/'.$entry['path']])) {
                    throw new RuntimeException('Неверный список файлов в паспорте пакета.');
                }
                $size = $entries['upload/'.$entry['path']]['size'];
                // PHP reserves the requested length even for a shorter entry. Keep each
                // retained buffer near its validated size, with one byte to detect excess.
                $data = $zip->getFromName('upload/'.$entry['path'], $size + 1);
                if ($data === false || strlen($data) !== $size
                    || !hash_equals($entry['sha256'], hash('sha256', $data))) {
                    throw new RuntimeException('Повреждён файл пакета: '.$entry['path']);
                }
                $files[$entry['path']] = $data;
            }
            foreach ($entries as $name => $unused) {
                if (strpos($name, 'upload/') === 0 && !array_key_exists(substr($name, 7), $files)) {
                    throw new RuntimeException('В ZIP есть файл без контрольной суммы.');
                }
            }
            $versionPath = 'system/library/felice_countertop/config.php';
            if (!isset($files[$versionPath])
                || !preg_match('/const\s+VERSION\s*=\s*[\'"]'.preg_quote($feed['version'], '/').'[\'"]\s*;/', $files[$versionPath])) {
                throw new RuntimeException('Версия кода не соответствует паспорту пакета.');
            }
            return array('manifest' => $manifest, 'files' => $files);
        } finally {
            $zip->close();
        }
    }

    private function ensureStorage() {
        $parent = dirname($this->storage);
        if (!is_dir($parent) || !is_writable($parent) || is_link($this->storage)) {
            throw new RuntimeException('Каталог storage недоступен для резервной копии.');
        }
        if (!is_dir($this->storage) && !mkdir($this->storage, 0700)) {
            throw new RuntimeException('Не удалось создать каталог обновления.');
        }
        return $this->storage;
    }

    private function locked($callback) {
        $this->ensureStorage();
        $lockPath = $this->storage.'/update.lock';
        if (is_link($lockPath)) {
            throw new RuntimeException('Недопустимый файл блокировки.');
        }
        $lock = @fopen($lockPath, 'c+');
        if (!$lock || !flock($lock, LOCK_EX | LOCK_NB)) {
            if ($lock) {
                fclose($lock);
            }
            throw new RuntimeException('Другое обновление уже выполняется.');
        }
        try {
            return call_user_func($callback);
        } finally {
            flock($lock, LOCK_UN);
            fclose($lock);
        }
    }

    protected function writeFile($path, $data, $mode = 0644) {
        $dir = dirname($path);
        if (!is_dir($dir) && !mkdir($dir, 0755, true)) {
            throw new RuntimeException('Не удалось создать папку для файла.');
        }
        $temporary = $dir.'/.felice-hpl-'.bin2hex(random_bytes(8)).'.tmp';
        $handle = @fopen($temporary, 'xb');
        if (!$handle) {
            throw new RuntimeException('Нет доступа для записи файла.');
        }
        $offset = 0;
        try {
            while ($offset < strlen($data)) {
                $written = fwrite($handle, substr($data, $offset));
                if ($written === false || $written === 0) {
                    throw new RuntimeException('Не удалось полностью записать файл.');
                }
                $offset += $written;
            }
            fflush($handle);
            fclose($handle);
            $handle = null;
            @chmod($temporary, $mode);
            if (!@rename($temporary, $path)) {
                throw new RuntimeException('Не удалось заменить файл.');
            }
        } finally {
            if (is_resource($handle)) {
                fclose($handle);
            }
            if (is_file($temporary)) {
                @unlink($temporary);
            }
        }
        if (function_exists('opcache_invalidate')) {
            @opcache_invalidate($path, true);
        }
    }

    private function target($path, $createParents = false) {
        if (!self::allowedPath($path)) {
            throw new RuntimeException('Файл не принадлежит модулю.');
        }
        $parts = explode('/', $path);
        $kind = array_shift($parts);
        $root = isset($this->roots[$kind]) ? realpath($this->roots[$kind]) : false;
        if ($root === false || !is_dir($root)) {
            throw new RuntimeException('Не найден каталог установки '.$kind.'.');
        }
        $current = $root;
        $last = count($parts) - 1;
        foreach ($parts as $index => $part) {
            $current .= DIRECTORY_SEPARATOR.$part;
            if (is_link($current)) {
                throw new RuntimeException('Символическая ссылка в пути установки запрещена.');
            }
            if ($index < $last) {
                if (file_exists($current) && !is_dir($current)) {
                    throw new RuntimeException('Папка модуля занята файлом.');
                }
                if (!file_exists($current) && $createParents && !mkdir($current, 0755)) {
                    throw new RuntimeException('Не удалось создать папку модуля.');
                }
            } elseif (file_exists($current) && !is_file($current)) {
                throw new RuntimeException('Путь файла модуля занят каталогом.');
            }
        }
        return $current;
    }

    private function journal($record) {
        $this->writeFile($this->storage.'/last-backup.json', json_encode($record, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT), 0600);
    }

    public function status() {
        $file = $this->storage.'/last-backup.json';
        if (!is_file($file) || is_link($file) || filesize($file) > 262144) {
            return null;
        }
        $record = json_decode(file_get_contents($file), true);
        if (!is_array($record) || !isset($record['id'], $record['module'], $record['files'], $record['state'])
            || $record['module'] !== self::MODULE || !preg_match('/\Abackup-[a-f0-9]{24}\z/D', $record['id'])
            || !is_array($record['files'])) {
            return null;
        }
        return $record;
    }

    public function install($expectedVersion, $expectedSha256) {
        return $this->locked(function() use ($expectedVersion, $expectedSha256) {
            $feed = $this->check();
            self::validateFeed($feed, $this->currentVersion, $this->opencartVersion, $this->phpVersion, true);
            if (!is_string($expectedVersion) || !is_string($expectedSha256) || $feed['version'] !== $expectedVersion
                || !hash_equals($feed['sha256'], $expectedSha256)) {
                throw new RuntimeException('Выпуск изменился. Проверьте обновления и выберите текущую версию.');
            }
            $archive = $this->storage.'/download-'.bin2hex(random_bytes(12)).'.zip';
            try {
                $this->download($feed['package_url'], self::MAX_ZIP, $archive);
                return $this->applyArchive($archive, $feed);
            } finally {
                if (is_file($archive)) {
                    @unlink($archive);
                }
            }
        });
    }

    /** Also used by offline tests; never exposed as an HTTP controller action. */
    public function installArchive($archive, $feed) {
        return $this->locked(function() use ($archive, $feed) {
            self::validateFeed($feed, $this->currentVersion, $this->opencartVersion, $this->phpVersion, true);
            return $this->applyArchive($archive, $feed);
        });
    }

    private function applyArchive($archive, $feed) {
        $previous = $this->status();
        if ($previous && in_array($previous['state'], array('installing', 'failed'), true)) {
            throw new RuntimeException('Сначала восстановите незавершённое обновление.');
        }
        $package = self::inspectArchive($archive, $feed);
        $id = 'backup-'.bin2hex(random_bytes(12));
        $backup = $this->storage.'/'.$id;
        if (!mkdir($backup, 0700)) {
            throw new RuntimeException('Не удалось создать резервную копию.');
        }
        $record = array('module' => self::MODULE, 'id' => $id, 'from' => $this->currentVersion,
            'to' => $feed['version'], 'created_at' => gmdate('c'), 'state' => 'prepared', 'files' => array());
        foreach ($package['files'] as $path => $data) {
            $target = $this->target($path, false);
            $parent = dirname($target);
            while (!is_dir($parent)) {
                $parent = dirname($parent);
            }
            if (!is_writable($parent) || (is_file($target) && !is_readable($target))) {
                throw new RuntimeException('Недостаточно прав для обновления '.$path.'.');
            }
            $exists = is_file($target);
            $before = $exists ? file_get_contents($target) : null;
            if ($exists && ($before === false || strlen($before) > self::MAX_FILE)) {
                throw new RuntimeException('Не удалось сохранить прежний файл '.$path.'.');
            }
            if ($exists) {
                $this->writeFile($backup.'/'.$path, $before, 0600);
            }
            $record['files'][] = array('path' => $path, 'exists' => $exists,
                'before_sha256' => $exists ? hash('sha256', $before) : null,
                'after_sha256' => hash('sha256', $data),
                'mode' => $exists ? (fileperms($target) & 0777) : 0644);
        }
        $this->writeFile($backup.'/record.json', json_encode($record, JSON_PRETTY_PRINT), 0600);
        $record['state'] = 'installing';
        $this->journal($record);
        $this->writeFile($this->storage.'/busy.json', json_encode(array('id' => $id, 'started' => time())), 0600);
        $changed = array();
        try {
            // Replace the declared version last, once all payload files have arrived.
            $files = $package['files'];
            $versionPath = 'system/library/felice_countertop/config.php';
            $versionData = $files[$versionPath];
            unset($files[$versionPath]);
            $files[$versionPath] = $versionData;
            $modes = array();
            foreach ($record['files'] as $row) {
                $modes[$row['path']] = $row['mode'];
            }
            foreach ($files as $path => $data) {
                $target = $this->target($path, true);
                $changed[$path] = true;
                $this->writeFile($target, $data, $modes[$path]);
                if (!hash_equals(hash('sha256', $data), hash_file('sha256', $target))) {
                    throw new RuntimeException('Проверка установленного файла не прошла: '.$path);
                }
            }
            $record['state'] = 'installed';
            $this->journal($record);
            @unlink($this->storage.'/busy.json');
            return $record;
        } catch (Throwable $e) {
            try {
                $this->restore($record, true, $changed);
                $record['state'] = 'rolled_back';
                $this->journal($record);
                @unlink($this->storage.'/busy.json');
            } catch (Throwable $restoreError) {
                $record['state'] = 'failed';
                $record['error'] = 'Не удалось завершить восстановление файлов.';
                $this->journal($record);
                throw new RuntimeException('Обновление прервано. Требуется восстановление последней копии в разделе обновлений.');
            }
            throw new RuntimeException('Обновление отменено, прежние файлы восстановлены. '.$e->getMessage());
        }
    }

    private function restore($record, $allowBefore, $forcePaths = array()) {
        $this->restoreWritesStarted = false;
        $backup = $this->storage.'/'.$record['id'];
        if (!is_dir($backup) || is_link($backup)) {
            throw new RuntimeException('Резервная копия недоступна.');
        }
        $restore = array();
        foreach ($record['files'] as $row) {
            if (!is_array($row) || !isset($row['path'], $row['exists'], $row['after_sha256'], $row['mode'])
                || !self::allowedPath($row['path']) || !preg_match('/\A[a-f0-9]{64}\z/D', $row['after_sha256'])) {
                throw new RuntimeException('Повреждён паспорт резервной копии.');
            }
            $target = $this->target($row['path'], false);
            $current = is_file($target) ? hash_file('sha256', $target) : null;
            $isBefore = $row['exists'] ? isset($row['before_sha256']) && $current === $row['before_sha256'] : $current === null;
            if ($current !== $row['after_sha256'] && !($allowBefore && $isBefore) && !isset($forcePaths[$row['path']])) {
                throw new RuntimeException('Файл '.$row['path'].' изменён после обновления. Автоматический откат остановлен.');
            }
            $data = null;
            if ($row['exists']) {
                $source = $backup.'/'.$row['path'];
                if (!is_file($source) || is_link($source) || filesize($source) > self::MAX_FILE
                    || !isset($row['before_sha256']) || !hash_equals($row['before_sha256'], hash_file('sha256', $source))) {
                    throw new RuntimeException('Контрольная сумма резервной копии не совпадает.');
                }
                $data = file_get_contents($source);
            }
            $restore[] = array('target' => $target, 'data' => $data, 'mode' => ((int)$row['mode']) & 0777);
        }
        foreach ($restore as $item) {
            $this->restoreWritesStarted = true;
            if ($item['data'] !== null) {
                $this->writeFile($item['target'], $item['data'], $item['mode']);
            } elseif (is_file($item['target']) && !@unlink($item['target'])) {
                throw new RuntimeException('Не удалось убрать новый файл при откате.');
            }
            if (function_exists('opcache_invalidate')) {
                @opcache_invalidate($item['target'], true);
            }
        }
    }

    public function rollback($expectedId) {
        return $this->locked(function() use ($expectedId) {
            $record = $this->status();
            if (!$record || !is_string($expectedId) || !hash_equals($record['id'], $expectedId)
                || !in_array($record['state'], array('installed', 'installing', 'failed'), true)) {
                throw new RuntimeException('Нет выбранной резервной копии для отката.');
            }
            $this->writeFile($this->storage.'/busy.json', json_encode(array('id' => $record['id'], 'started' => time())), 0600);
            try {
                $this->restore($record, $record['state'] !== 'installed');
                $record['state'] = 'rolled_back';
                $this->journal($record);
                @unlink($this->storage.'/busy.json');
                return $record;
            } catch (Throwable $e) {
                if (!$this->restoreWritesStarted && $record['state'] === 'installed') {
                    @unlink($this->storage.'/busy.json');
                } elseif ($this->restoreWritesStarted) {
                    $record['state'] = 'failed';
                    $this->journal($record);
                }
                throw $e;
            }
        });
    }
}
