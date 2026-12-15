<?php
/**
 * Shared site updater. Packages are reviewed code files, never executable installers.
 * The fixed HTTPS GitHub feed is the trust source; SHA-256 verifies integrity,
 * not a separate digital signature. No database or customer files are migrated.
 * This legacy directory is retained so the 0.2.4 updater can deliver the bridge.
 */
class FeliceSiteUpdater {
    const VERSION = '1.0.1';
    const FEED = 'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/latest-site-v2.json';
    const FEED_SCHEMA = 'felice.site.feed.v1';
    const PACKAGE_SCHEMA = 'felice.site.package.v1';
    const LEGACY_SCHEMA = 'felice.countertop.package.v1';
    const MAX_ZIP = 33554432;
    const MAX_TOTAL = 67108864;
    const MAX_FILE = 8388608;
    const MAX_ENTRIES = 2000;

    private $roots;
    private $storage;
    private $opencartVersion;
    private $phpVersion;
    private $modificationRoot;
    private $restoreWritesStarted = false;

    public function __construct($roots, $storage, $opencartVersion = null, $phpVersion = null, $modificationRoot = null) {
        $this->roots = $roots;
        $this->storage = rtrim($storage, '/\\').'/felice_site_updates';
        $this->opencartVersion = $opencartVersion === null ? (defined('VERSION') ? VERSION : '') : $opencartVersion;
        $this->phpVersion = $phpVersion === null ? PHP_VERSION : $phpVersion;
        $this->modificationRoot = $modificationRoot === null ? (defined('DIR_MODIFICATION') ? DIR_MODIFICATION : rtrim($storage, '/\\').'/modification/') : $modificationRoot;
    }

    private static function version($value) {
        return is_string($value) && (bool)preg_match('/\A[0-9]{1,3}(?:\.[0-9]{1,6}){2,3}\z/D', $value);
    }

    private static function component($value) {
        return is_string($value) && (bool)preg_match('/\A[a-z][a-z0-9_]{2,63}\z/D', $value);
    }

    public static function allowedPackageUrl($url) {
        return is_string($url) && (bool)preg_match(
            '~\Ahttps://raw\.githubusercontent\.com/S01nechnaya/felice-releases/main/releases/[A-Za-z0-9][A-Za-z0-9_.-]{0,180}\.ocmod\.zip\z~D', $url);
    }

    /** Code and theme assets only; configuration, storage and uploaded media stay outside the package. */
    public static function allowedPath($path) {
        if (!is_string($path) || strlen($path) > 240 || !preg_match('~\A[A-Za-z0-9_./-]+\z~D', $path)) return false;
        foreach (explode('/', $path) as $segment) {
            if ($segment === '' || $segment === '.' || $segment === '..' || $segment[0] === '.') return false;
        }
        if (preg_match('~(?:^|/)(?:storage|cache|logs?|download|uploads?|backup|vendor|config)(?:/|$)~i', $path)
            || preg_match('~(?:^|/)(?:install(?:[._-][^/]*)?|config|configure|credentials|secrets)\.php\z~i', $path)) {
            // The module's declarative defaults/version file is the only config.php exception.
            if ($path !== 'system/library/felice_countertop/config.php') return false;
        }
        if (preg_match('~\A(?:admin|catalog)/(?:controller|model)/[A-Za-z0-9_./-]+\.php\z~D', $path)) return true;
        if (preg_match('~\A(?:admin|catalog)/language/[a-z]{2}-[a-z]{2}/[A-Za-z0-9_./-]+\.php\z~D', $path)) return true;
        if (preg_match('~\A(?:admin|catalog)/view/(?:template|theme|javascript|stylesheet|image|fonts)/[A-Za-z0-9_./-]+\.(?:twig|tpl|js|css|json|map|svg|png|jpe?g|webp|gif|ico|woff2?|ttf)\z~D', $path)) return true;
        return (bool)preg_match('~\Asystem/(?:library|engine|helper)/[A-Za-z0-9_./-]+\.php\z~D', $path);
    }

    private static function validateVersions($versions) {
        if (!is_array($versions) || count($versions) > 200) throw new RuntimeException('Повреждён список установленных компонентов.');
        foreach ($versions as $component => $version) {
            if (!self::component($component) || !self::version($version)) throw new RuntimeException('Повреждён список установленных компонентов.');
        }
        return $versions;
    }

    private function storedVersions() {
        $file = $this->storage.'/versions.json';
        if (!file_exists($file)) return array();
        if (!is_file($file) || is_link($file) || filesize($file) > 65536) throw new RuntimeException('Список версий недоступен.');
        return self::validateVersions(json_decode(file_get_contents($file), true));
    }

    public function versions() {
        $versions = $this->storedVersions();
        $versions['felice_site_updater'] = self::VERSION;
        if (isset($this->roots['system'])) {
            foreach (array('felice_countertop' => 'config.php', 'felice_site_updater' => 'site_updater.php') as $component => $name) {
                $file = rtrim($this->roots['system'], '/\\').'/library/felice_countertop/'.$name;
                if (is_file($file) && !is_link($file) && filesize($file) <= 262144) {
                    $bytes = file_get_contents($file);
                    if ($bytes !== false && preg_match('/\bconst\s+VERSION\s*=\s*[\'"]([0-9.]+)[\'"]\s*;/', $bytes, $match) && self::version($match[1])) {
                        // Native/legacy installs and self-updates can precede this request's loaded classes.
                        $versions[$component] = $match[1];
                    }
                }
            }
        }
        return $versions;
    }

    public function currentVersion($component) {
        $versions = $this->versions();
        return isset($versions[$component]) ? $versions[$component] : '0.0.0';
    }

    private function modifiedCopies($paths) {
        $root = realpath($this->modificationRoot);
        if ($root === false || !is_dir($root)) return array();
        $affected = array();
        foreach ($paths as $path) if (self::allowedPath($path) && is_file($root.'/'.$path)) $affected[] = $path;
        return $affected;
    }

    public static function validateRelease($release, $currentVersion, $opencartVersion, $phpVersion, $requireNewer = true) {
        if (!is_array($release) || !isset($release['component'], $release['name'], $release['version'], $release['package_url'],
            $release['sha256'], $release['min_opencart'], $release['max_opencart_exclusive'], $release['min_php'], $release['package_schema'])
            || !self::component($release['component']) || !is_string($release['name']) || trim($release['name']) === '' || strlen($release['name']) > 400
            || !self::version($release['version']) || !self::allowedPackageUrl($release['package_url'])
            || !is_string($release['sha256']) || !preg_match('/\A[a-f0-9]{64}\z/D', $release['sha256'])
            || !self::version($release['min_opencart']) || !self::version($release['max_opencart_exclusive']) || !self::version($release['min_php'])
            || !in_array($release['package_schema'], array(self::PACKAGE_SCHEMA, self::LEGACY_SCHEMA), true)
            || ($release['package_schema'] === self::LEGACY_SCHEMA && $release['component'] !== 'felice_countertop')) {
            throw new RuntimeException('Каталог обновлений имеет неверный формат или источник пакета.');
        }
        if (!preg_match('/^[0-9]+(?:\.[0-9]+){1,3}/', (string)$opencartVersion, $match)) throw new RuntimeException('Не удалось определить версию OpenCart.');
        if (version_compare($match[0], '3.0.0.0', '<') || version_compare($match[0], '4.0.0.0', '>=')
            || version_compare($match[0], $release['min_opencart'], '<') || version_compare($match[0], $release['max_opencart_exclusive'], '>=')) {
            throw new RuntimeException('Обновление несовместимо с установленной версией OpenCart.');
        }
        if (version_compare((string)$phpVersion, '7.3.0', '<') || version_compare((string)$phpVersion, $release['min_php'], '<')) {
            throw new RuntimeException('Для обновления нужна PHP '.$release['min_php'].' или новее (не ниже 7.3).');
        }
        if (!self::version($currentVersion) || ($requireNewer && version_compare($release['version'], $currentVersion, '<='))) {
            throw new RuntimeException('Пакет должен быть новее установленной версии.');
        }
        $release['name'] = trim($release['name']);
        $release['notes'] = isset($release['notes']) && is_string($release['notes']) ? substr($release['notes'], 0, 12000) : '';
        $release['current_version'] = $currentVersion;
        $release['available'] = version_compare($release['version'], $currentVersion, '>');
        return $release;
    }

    public static function validateFeed($feed, $versions, $opencartVersion, $phpVersion) {
        if (!is_array($feed) || !isset($feed['schema'], $feed['releases']) || $feed['schema'] !== self::FEED_SCHEMA
            || !is_array($feed['releases']) || count($feed['releases']) > 40) throw new RuntimeException('Каталог обновлений сайта имеет неверный формат.');
        self::validateVersions($versions);
        $releases = array();
        $seen = array();
        foreach ($feed['releases'] as $entry) {
            $component = is_array($entry) && isset($entry['component']) && is_string($entry['component']) ? $entry['component'] : '';
            if (isset($seen[$component])) throw new RuntimeException('Компонент повторяется в каталоге обновлений.');
            $seen[$component] = true;
            $releases[] = self::validateRelease($entry, isset($versions[$component]) ? $versions[$component] : '0.0.0', $opencartVersion, $phpVersion, false);
        }
        return array('schema' => self::FEED_SCHEMA, 'releases' => $releases);
    }

    public function check() {
        $feed = json_decode($this->fetch(self::FEED, 262144), true);
        if (json_last_error() !== JSON_ERROR_NONE) throw new RuntimeException('GitHub вернул некорректный каталог обновлений.');
        return self::validateFeed($feed, $this->versions(), $this->opencartVersion, $this->phpVersion);
    }

    /** Protected only so isolated tests can provide fixed HTTPS responses without network or shop access. */
    protected function fetch($url, $limit, $file = null) {
        if ($url !== self::FEED && !self::allowedPackageUrl($url)) throw new RuntimeException('Недопустимый адрес загрузки.');
        if (!function_exists('curl_init')) throw new RuntimeException('Для загрузки обновлений требуется расширение PHP cURL.');
        $handle = $file === null ? null : @fopen($file, 'xb');
        if ($file !== null && $handle === false) throw new RuntimeException('Не удалось создать временный файл пакета.');
        $body = '';
        $bytes = 0;
        $tooLarge = false;
        $curl = curl_init($url);
        curl_setopt_array($curl, array(
            CURLOPT_CONNECTTIMEOUT => 10, CURLOPT_TIMEOUT => 60, CURLOPT_FOLLOWLOCATION => false, CURLOPT_MAXREDIRS => 0,
            CURLOPT_SSL_VERIFYPEER => true, CURLOPT_SSL_VERIFYHOST => 2, CURLOPT_PROTOCOLS => CURLPROTO_HTTPS,
            CURLOPT_USERAGENT => 'FELICE-Site-Updater/'.self::VERSION,
            CURLOPT_WRITEFUNCTION => function($request, $chunk) use (&$body, &$bytes, &$tooLarge, $limit, $handle) {
                $bytes += strlen($chunk);
                if ($bytes > $limit) { $tooLarge = true; return 0; }
                if ($handle !== null) { $written = fwrite($handle, $chunk); return $written === false ? 0 : $written; }
                $body .= $chunk;
                return strlen($chunk);
            }
        ));
        $ok = curl_exec($curl);
        $status = (int)curl_getinfo($curl, CURLINFO_HTTP_CODE);
        curl_close($curl);
        if ($handle !== null) fclose($handle);
        if ($ok === false || $status !== 200 || $tooLarge) {
            if ($file !== null && is_file($file)) @unlink($file);
            throw new RuntimeException($tooLarge ? 'Пакет превышает разрешённый размер.' : 'Не удалось скачать обновление с GitHub (HTTP '.$status.').');
        }
        return $body;
    }

    private function selectedRelease($component, $expectedVersion, $expectedSha256) {
        if (!self::component($component) || !self::version($expectedVersion) || !is_string($expectedSha256)
            || !preg_match('/\A[a-f0-9]{64}\z/D', $expectedSha256)) throw new RuntimeException('Выберите выпуск из каталога обновлений.');
        $feed = $this->check();
        foreach ($feed['releases'] as $release) {
            if ($release['component'] !== $component) continue;
            if ($release['version'] !== $expectedVersion || !hash_equals($release['sha256'], $expectedSha256)) break;
            return self::validateRelease($release, $this->currentVersion($component), $this->opencartVersion, $this->phpVersion, true);
        }
        throw new RuntimeException('Выпуск изменился. Проверьте обновления и выберите текущую версию.');
    }

    public static function inspectArchive($archive, $release) {
        if (!class_exists('ZipArchive')) throw new RuntimeException('Для установки требуется расширение PHP ZipArchive.');
        if (!is_file($archive) || is_link($archive) || filesize($archive) > self::MAX_ZIP || !isset($release['sha256'])
            || !hash_equals($release['sha256'], hash_file('sha256', $archive))) throw new RuntimeException('Контрольная сумма SHA-256 пакета не совпадает.');
        $legacy = isset($release['package_schema']) && $release['package_schema'] === self::LEGACY_SCHEMA;
        $manifestName = $legacy ? 'felice-countertop-package.json' : 'felice-site-package.json';
        $zip = new ZipArchive();
        if ($zip->open($archive, ZipArchive::CHECKCONS) !== true) throw new RuntimeException('Не удалось открыть ZIP-пакет.');
        try {
            if ($zip->numFiles < 2 || $zip->numFiles > self::MAX_ENTRIES) throw new RuntimeException('Неверное количество файлов в пакете.');
            $entries = array(); $seen = array(); $total = 0;
            for ($i = 0; $i < $zip->numFiles; $i++) {
                $stat = $zip->statIndex($i);
                if (!$stat || !isset($stat['name'], $stat['size'], $stat['comp_size'])) throw new RuntimeException('Повреждённая запись ZIP.');
                $name = $stat['name'];
                if (!is_string($name) || strlen($name) > 250 || !preg_match('~\A[A-Za-z0-9_./-]+\z~D', $name)) throw new RuntimeException('Архив содержит запрещённый путь.');
                foreach (explode('/', rtrim($name, '/')) as $part) {
                    if ($part === '' || $part === '.' || $part === '..' || $part[0] === '.') throw new RuntimeException('Архив содержит запрещённый путь.');
                }
                $canonical = strtolower(rtrim($name, '/'));
                if (isset($seen[$canonical])) throw new RuntimeException('Архив содержит повторяющиеся пути.');
                $seen[$canonical] = true;
                $opsys = 0; $attributes = 0;
                if ($zip->getExternalAttributesIndex($i, $opsys, $attributes)) {
                    $type = ($attributes >> 16) & 0170000;
                    if ($type !== 0 && $type !== 0100000 && $type !== 0040000) throw new RuntimeException('Ссылки и специальные файлы в ZIP запрещены.');
                }
                if (!empty($stat['encryption_method']) || $stat['size'] < 0 || $stat['size'] > self::MAX_FILE
                    || ($stat['size'] > 0 && ($stat['comp_size'] <= 0 || $stat['size'] / $stat['comp_size'] > 200))) throw new RuntimeException('Недопустимый размер или сжатие файла в ZIP.');
                $total += $stat['size'];
                if ($total > self::MAX_TOTAL) throw new RuntimeException('Распакованный пакет слишком большой.');
                if (substr($name, -1) === '/') {
                    if (strpos($name, 'upload/') !== 0) throw new RuntimeException('Неизвестный каталог в ZIP.');
                    continue;
                }
                if ($name !== $manifestName && $name !== 'install.xml' && $name !== 'README_RU.md'
                    && (strpos($name, 'upload/') !== 0 || !self::allowedPath(substr($name, 7)))) throw new RuntimeException('Пакет содержит файл вне разрешённых каталогов кода сайта.');
                if (!$legacy && $name === 'install.xml') throw new RuntimeException('Пакеты сайта содержат только перечисленные файлы кода. Установочные сценарии OCMOD не выполняются.');
                $entries[$name] = $stat;
            }
            if (!isset($entries[$manifestName]) || $entries[$manifestName]['size'] > 262144) throw new RuntimeException('В ZIP нет паспорта пакета.');
            $manifest = json_decode($zip->getFromName($manifestName), true);
            $componentKey = $legacy ? 'module' : 'component';
            if (!is_array($manifest) || !isset($manifest['schema'], $manifest[$componentKey], $manifest['version'], $manifest['files'])
                || !isset($release['component'], $release['package_schema'], $release['version'])
                || $manifest['schema'] !== $release['package_schema'] || $manifest[$componentKey] !== $release['component']
                || $manifest['version'] !== $release['version'] || !is_array($manifest['files']) || !count($manifest['files']) || count($manifest['files']) > 1500
                || ($legacy && $release['component'] !== 'felice_countertop')) throw new RuntimeException('Паспорт пакета не соответствует выбранному выпуску.');
            $files = array(); $manifestSeen = array();
            foreach ($manifest['files'] as $entry) {
                if (!is_array($entry) || !isset($entry['path'], $entry['sha256']) || !self::allowedPath($entry['path'])
                    || !is_string($entry['sha256']) || !preg_match('/\A[a-f0-9]{64}\z/D', $entry['sha256'])
                    || isset($manifestSeen[strtolower($entry['path'])]) || !isset($entries['upload/'.$entry['path']])) throw new RuntimeException('Неверный список файлов в паспорте пакета.');
                if ($legacy && !self::legacyPath($entry['path'])) throw new RuntimeException('Пакет калькулятора содержит посторонние файлы.');
                $manifestSeen[strtolower($entry['path'])] = true;
                $size = $entries['upload/'.$entry['path']]['size'];
                // PHP reserves the requested length even for a shorter entry. Keep each
                // retained buffer near its validated size, with one byte to detect excess.
                $data = $zip->getFromName('upload/'.$entry['path'], $size + 1);
                if ($data === false || strlen($data) !== $size || !hash_equals($entry['sha256'], hash('sha256', $data))) throw new RuntimeException('Повреждён файл пакета: '.$entry['path']);
                $files[$entry['path']] = $data;
            }
            foreach ($entries as $name => $unused) {
                if (strpos($name, 'upload/') === 0 && !array_key_exists(substr($name, 7), $files)) throw new RuntimeException('В ZIP есть файл без контрольной суммы.');
            }
            if ($release['component'] === 'felice_countertop') {
                $path = 'system/library/felice_countertop/config.php';
                if (!isset($files[$path]) || !preg_match('/\bconst\s+VERSION\s*=\s*[\'"]'.preg_quote($release['version'], '/').'[\'"]\s*;/', $files[$path])) throw new RuntimeException('Версия кода калькулятора не соответствует паспорту.');
            }
            if ($release['component'] === 'felice_site_updater') {
                $path = 'system/library/felice_countertop/site_updater.php';
                if (!isset($files[$path]) || !preg_match('/\bconst\s+VERSION\s*=\s*[\'"]'.preg_quote($release['version'], '/').'[\'"]\s*;/', $files[$path])) throw new RuntimeException('Версия центра обновлений не соответствует паспорту.');
            }
            return array('manifest' => $manifest, 'files' => $files);
        } finally { $zip->close(); }
    }

    /** Keep the bridge compatible without making its legacy package schema a whole-site wildcard. */
    private static function legacyPath($path) {
        $exact = array('admin/controller/extension/module/felice_countertop.php', 'admin/view/template/extension/module/felice_countertop.twig',
            'admin/view/javascript/felice_countertop_admin.js', 'catalog/controller/extension/module/felice_countertop.php',
            'catalog/view/theme/default/template/extension/module/felice_countertop.twig', 'catalog/view/theme/default/template/extension/module/felice_countertop_disabled.twig',
            'catalog/view/javascript/felice_countertop/style.css');
        return in_array($path, $exact, true) || (bool)preg_match('~\A(?:(?:admin|catalog)/language/[a-z]{2}-[a-z]{2}/extension/module/felice_countertop\.php'
            .'|catalog/view/javascript/felice_countertop/[A-Za-z0-9_-]+\.js|catalog/view/stylesheet/felice_countertop/[A-Za-z0-9_-]+\.css'
            .'|system/library/felice_countertop/(?!install(?:\.|_))[A-Za-z0-9_-]+\.php)\z~D', $path);
    }

    private function ensureStorage() {
        $parent = dirname($this->storage);
        if (!is_dir($parent) || !is_writable($parent) || is_link($this->storage)) throw new RuntimeException('Каталог storage недоступен для резервной копии.');
        if (!is_dir($this->storage) && !mkdir($this->storage, 0700)) throw new RuntimeException('Не удалось создать каталог обновления.');
    }

    private function locked($callback, $guardLegacy = true) {
        $this->ensureStorage();
        $path = $this->storage.'/update.lock';
        if (is_link($path)) throw new RuntimeException('Недопустимый файл блокировки.');
        $lock = @fopen($path, 'c+');
        if (!$lock || !flock($lock, LOCK_EX | LOCK_NB)) {
            if ($lock) fclose($lock);
            throw new RuntimeException('Другое обновление уже выполняется.');
        }
        $legacyLock = null;
        try {
            // A request running 0.2.4 may still hold its older lock while this bridge arrives.
            $legacy = dirname($this->storage).'/felice_countertop_updates';
            if ($guardLegacy && is_dir($legacy)) {
                if (is_link($legacy) || is_link($legacy.'/update.lock')) throw new RuntimeException('Недопустимый каталог прежнего обновления.');
                $legacyLock = @fopen($legacy.'/update.lock', 'c+');
                if (!$legacyLock || !flock($legacyLock, LOCK_EX | LOCK_NB)) throw new RuntimeException('Прежний установщик ещё выполняет обновление. Повторите после его завершения.');
            }
            return call_user_func($callback);
        } finally {
            if (is_resource($legacyLock)) { flock($legacyLock, LOCK_UN); fclose($legacyLock); }
            flock($lock, LOCK_UN); fclose($lock);
        }
    }

    /** Compatibility rollback takes the site lock first; its old engine acquires the legacy lock itself. */
    public function withLegacyRollback($callback) { return $this->locked($callback, false); }

    protected function writeFile($path, $data, $mode = 0644) {
        $dir = dirname($path);
        if (!is_dir($dir) && !mkdir($dir, 0755, true)) throw new RuntimeException('Не удалось создать папку для файла.');
        $temporary = $dir.'/.felice-site-'.bin2hex(random_bytes(8)).'.tmp';
        $handle = @fopen($temporary, 'xb');
        if (!$handle) throw new RuntimeException('Нет доступа для записи файла.');
        $offset = 0;
        try {
            while ($offset < strlen($data)) {
                $written = fwrite($handle, substr($data, $offset));
                if ($written === false || $written === 0) throw new RuntimeException('Не удалось полностью записать файл.');
                $offset += $written;
            }
            fflush($handle); fclose($handle); $handle = null;
            @chmod($temporary, $mode);
            if (!@rename($temporary, $path)) throw new RuntimeException('Не удалось заменить файл.');
        } finally {
            if (is_resource($handle)) fclose($handle);
            if (is_file($temporary)) @unlink($temporary);
        }
        if (function_exists('opcache_invalidate')) @opcache_invalidate($path, true);
    }

    private function target($path, $createParents = false) {
        if (!self::allowedPath($path)) throw new RuntimeException('Файл находится вне разрешённых каталогов кода сайта.');
        $parts = explode('/', $path); $kind = array_shift($parts);
        $root = isset($this->roots[$kind]) ? realpath($this->roots[$kind]) : false;
        if ($root === false || !is_dir($root)) throw new RuntimeException('Не найден каталог установки '.$kind.'.');
        $current = $root; $last = count($parts) - 1;
        foreach ($parts as $index => $part) {
            $current .= DIRECTORY_SEPARATOR.$part;
            if (is_link($current)) throw new RuntimeException('Символическая ссылка в пути установки запрещена.');
            if ($index < $last) {
                if (file_exists($current) && !is_dir($current)) throw new RuntimeException('Папка обновления занята файлом.');
                if (!file_exists($current) && $createParents && !mkdir($current, 0755)) throw new RuntimeException('Не удалось создать папку обновления.');
            } elseif (file_exists($current) && !is_file($current)) throw new RuntimeException('Путь обновляемого файла занят каталогом.');
        }
        return $current;
    }

    private function journal($record) {
        $this->writeFile($this->storage.'/last-backup.json', json_encode($record, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT), 0600);
    }

    public function status() {
        $file = $this->storage.'/last-backup.json';
        if (!is_file($file) || is_link($file) || filesize($file) > 1048576) return null;
        $record = json_decode(file_get_contents($file), true);
        if (!is_array($record) || !isset($record['id'], $record['component'], $record['files'], $record['state'], $record['from'], $record['to'])
            || !is_string($record['id']) || !preg_match('/\Abackup-[a-f0-9]{24}\z/D', $record['id']) || !self::component($record['component'])
            || !self::version($record['from']) || !self::version($record['to']) || !is_array($record['files']) || count($record['files']) > 1500) return null;
        return $record;
    }

    public function staged() {
        $file = $this->storage.'/staged.json';
        if (!is_file($file) || is_link($file) || filesize($file) > 524288) return null;
        $stage = json_decode(file_get_contents($file), true);
        if (!is_array($stage) || !isset($stage['id'], $stage['component'], $stage['version'], $stage['sha256'], $stage['release'], $stage['files_count'])
            || !is_string($stage['id']) || !preg_match('/\Apackage-[a-f0-9]{24}\z/D', $stage['id']) || !self::component($stage['component'])
            || !self::version($stage['version']) || !is_string($stage['sha256']) || !preg_match('/\A[a-f0-9]{64}\z/D', $stage['sha256'])
            || !is_int($stage['files_count']) || $stage['files_count'] < 1 || $stage['files_count'] > 1500) return null;
        try {
            $release = self::validateRelease($stage['release'], $this->currentVersion($stage['component']), $this->opencartVersion, $this->phpVersion, false);
            if ($release['component'] !== $stage['component'] || $release['version'] !== $stage['version'] || $release['sha256'] !== $stage['sha256']) return null;
            $stage['release'] = $release;
        } catch (Throwable $e) { return null; }
        if (!isset($stage['modification_files'])) $stage['modification_files'] = array();
        if (!is_array($stage['modification_files']) || count($stage['modification_files']) > 1500) return null;
        foreach ($stage['modification_files'] as $path) if (!self::allowedPath($path)) return null;
        $archive = $this->storage.'/'.$stage['id'].'.zip';
        if (!is_file($archive) || is_link($archive) || filesize($archive) > self::MAX_ZIP) return null;
        return $stage;
    }

    public function download($component, $expectedVersion, $expectedSha256) {
        return $this->locked(function() use ($component, $expectedVersion, $expectedSha256) {
            $release = $this->selectedRelease($component, $expectedVersion, $expectedSha256);
            $id = 'package-'.bin2hex(random_bytes(12));
            $archive = $this->storage.'/'.$id.'.zip';
            $keep = false;
            try {
                $this->fetch($release['package_url'], self::MAX_ZIP, $archive);
                $package = self::inspectArchive($archive, $release);
                $old = $this->staged();
                $stage = array('id' => $id, 'component' => $component, 'version' => $release['version'], 'sha256' => $release['sha256'],
                    'release' => $release, 'files_count' => count($package['files']), 'downloaded_at' => gmdate('c'),
                    'modification_files' => $this->modifiedCopies(array_keys($package['files'])));
                $this->writeFile($this->storage.'/staged.json', json_encode($stage, JSON_UNESCAPED_UNICODE), 0600);
                $keep = true;
                if ($old && $old['id'] !== $id) @unlink($this->storage.'/'.$old['id'].'.zip');
                return $stage;
            } finally { if (!$keep && is_file($archive)) @unlink($archive); }
        });
    }

    public function install($component, $expectedVersion, $expectedSha256, $stageId) {
        return $this->locked(function() use ($component, $expectedVersion, $expectedSha256, $stageId) {
            $release = $this->selectedRelease($component, $expectedVersion, $expectedSha256);
            $stage = $this->staged();
            if (!$stage || !is_string($stageId) || !hash_equals($stage['id'], $stageId) || $stage['component'] !== $component
                || $stage['version'] !== $release['version'] || !hash_equals($stage['sha256'], $release['sha256'])) throw new RuntimeException('Сначала скачайте выбранный выпуск в этом разделе.');
            $archive = $this->storage.'/'.$stage['id'].'.zip';
            $record = $this->applyArchive($archive, $release);
            @unlink($archive); @unlink($this->storage.'/staged.json');
            return $record;
        });
    }

    /** Offline regression entry point. There is deliberately no admin action accepting an arbitrary file or URL. */
    public function installArchive($archive, $release) {
        return $this->locked(function() use ($archive, $release) {
            $component = isset($release['component']) && is_string($release['component']) ? $release['component'] : '';
            $release = self::validateRelease($release, $this->currentVersion($component), $this->opencartVersion, $this->phpVersion, true);
            return $this->applyArchive($archive, $release);
        });
    }

    private function applyArchive($archive, $release) {
        if (file_exists(dirname($this->storage).'/felice_countertop_updates/busy.json')) throw new RuntimeException('Сначала завершите откат незавершённого прежнего обновления.');
        $previous = $this->status();
        if ($previous && in_array($previous['state'], array('installing', 'failed'), true)) throw new RuntimeException('Сначала восстановите незавершённое обновление.');
        $package = self::inspectArchive($archive, $release);
        $id = 'backup-'.bin2hex(random_bytes(12)); $backup = $this->storage.'/'.$id;
        if (!mkdir($backup, 0700)) throw new RuntimeException('Не удалось создать резервную копию.');
        $beforeVersions = $this->storedVersions();
        $afterVersions = $beforeVersions; $afterVersions[$release['component']] = $release['version'];
        $record = array('component' => $release['component'], 'name' => $release['name'], 'id' => $id, 'from' => $this->currentVersion($release['component']),
            'to' => $release['version'], 'created_at' => gmdate('c'), 'state' => 'prepared', 'versions_before' => $beforeVersions,
            'versions_after' => $afterVersions, 'modification_files' => $this->modifiedCopies(array_keys($package['files'])), 'files' => array());
        foreach ($package['files'] as $path => $data) {
            $target = $this->target($path, false); $parent = dirname($target);
            while (!is_dir($parent)) $parent = dirname($parent);
            if (!is_writable($parent) || (is_file($target) && !is_readable($target))) throw new RuntimeException('Недостаточно прав для обновления '.$path.'.');
            $exists = is_file($target); $before = $exists ? file_get_contents($target) : null;
            if ($exists && ($before === false || strlen($before) > self::MAX_FILE)) throw new RuntimeException('Не удалось сохранить прежний файл '.$path.'.');
            if ($exists) $this->writeFile($backup.'/'.$path, $before, 0600);
            $record['files'][] = array('path' => $path, 'exists' => $exists, 'before_sha256' => $exists ? hash('sha256', $before) : null,
                'after_sha256' => hash('sha256', $data), 'mode' => $exists ? (fileperms($target) & 0777) : 0644);
        }
        $this->writeFile($backup.'/record.json', json_encode($record, JSON_PRETTY_PRINT), 0600);
        $record['state'] = 'installing'; $this->journal($record);
        $this->writeFile($this->storage.'/busy.json', json_encode(array('id' => $id, 'started' => time())), 0600);
        $changed = array();
        try {
            $files = $package['files'];
            foreach (array('system/library/felice_countertop/config.php', 'system/library/felice_countertop/site_updater.php') as $path) {
                if (isset($files[$path])) { $data = $files[$path]; unset($files[$path]); $files[$path] = $data; }
            }
            $modes = array(); foreach ($record['files'] as $row) $modes[$row['path']] = $row['mode'];
            foreach ($files as $path => $data) {
                $target = $this->target($path, true); $changed[$path] = true;
                $this->writeFile($target, $data, $modes[$path]);
                if (!hash_equals(hash('sha256', $data), hash_file('sha256', $target))) throw new RuntimeException('Проверка установленного файла не прошла: '.$path);
            }
            $this->writeFile($this->storage.'/versions.json', json_encode($afterVersions, JSON_PRETTY_PRINT), 0600);
            $record['state'] = 'installed'; $this->journal($record); @unlink($this->storage.'/busy.json');
            return $record;
        } catch (Throwable $e) {
            try {
                $this->restore($record, true, $changed);
                $record['state'] = 'rolled_back'; $this->journal($record); @unlink($this->storage.'/busy.json');
            } catch (Throwable $restoreError) {
                $record['state'] = 'failed'; $record['error'] = 'Не удалось завершить восстановление файлов.'; $this->journal($record);
                throw new RuntimeException('Обновление прервано. Восстановите последнюю копию в центре обновлений сайта.');
            }
            throw new RuntimeException('Обновление отменено, прежние файлы восстановлены. '.$e->getMessage());
        }
    }

    private function restore($record, $allowBefore, $forcePaths = array()) {
        $this->restoreWritesStarted = false;
        if (!isset($record['versions_before'], $record['versions_after'])) throw new RuntimeException('В резервной копии нет списка версий.');
        self::validateVersions($record['versions_before']); self::validateVersions($record['versions_after']);
        $versions = $this->storedVersions();
        if ($versions !== $record['versions_after'] && !($allowBefore && $versions === $record['versions_before'])) throw new RuntimeException('Список версий изменился после обновления. Автоматический откат остановлен.');
        $backup = $this->storage.'/'.$record['id'];
        if (!is_dir($backup) || is_link($backup)) throw new RuntimeException('Резервная копия недоступна.');
        $restore = array(); $seen = array();
        foreach ($record['files'] as $row) {
            if (!is_array($row) || !isset($row['path'], $row['exists'], $row['after_sha256'], $row['mode'])
                || !self::allowedPath($row['path']) || !is_string($row['after_sha256']) || !preg_match('/\A[a-f0-9]{64}\z/D', $row['after_sha256'])
                || isset($seen[strtolower($row['path'])])) throw new RuntimeException('Повреждён паспорт резервной копии.');
            $seen[strtolower($row['path'])] = true;
            $target = $this->target($row['path'], false); $current = is_file($target) ? hash_file('sha256', $target) : null;
            $isBefore = $row['exists'] ? isset($row['before_sha256']) && $current === $row['before_sha256'] : $current === null;
            if ($current !== $row['after_sha256'] && !($allowBefore && $isBefore) && !isset($forcePaths[$row['path']])) throw new RuntimeException('Файл '.$row['path'].' изменён после обновления. Автоматический откат остановлен.');
            $data = null;
            if ($row['exists']) {
                $source = $backup.'/'.$row['path'];
                $relative = ''; foreach (explode('/', $row['path']) as $part) { $relative .= '/'.$part; if (is_link($backup.$relative)) throw new RuntimeException('Ссылка в резервной копии запрещена.'); }
                if (!is_file($source) || filesize($source) > self::MAX_FILE || !isset($row['before_sha256'])
                    || !is_string($row['before_sha256']) || !hash_equals($row['before_sha256'], hash_file('sha256', $source))) throw new RuntimeException('Контрольная сумма резервной копии не совпадает.');
                $data = file_get_contents($source);
                if ($data === false || !hash_equals($row['before_sha256'], hash('sha256', $data))) throw new RuntimeException('Не удалось прочитать проверенную резервную копию.');
            }
            $restore[] = array('target' => $target, 'data' => $data, 'mode' => ((int)$row['mode']) & 0777);
        }
        foreach ($restore as $item) {
            $this->restoreWritesStarted = true;
            if ($item['data'] !== null) $this->writeFile($item['target'], $item['data'], $item['mode']);
            elseif (is_file($item['target']) && !@unlink($item['target'])) throw new RuntimeException('Не удалось убрать новый файл при откате.');
            if (function_exists('opcache_invalidate')) @opcache_invalidate($item['target'], true);
        }
        $this->writeFile($this->storage.'/versions.json', json_encode($record['versions_before'], JSON_PRETTY_PRINT), 0600);
    }

    public function rollback($expectedId) {
        return $this->locked(function() use ($expectedId) {
            $record = $this->status();
            if (!$record || !is_string($expectedId) || !hash_equals($record['id'], $expectedId)
                || !in_array($record['state'], array('installed', 'installing', 'failed'), true)) throw new RuntimeException('Нет выбранной резервной копии для отката.');
            $this->writeFile($this->storage.'/busy.json', json_encode(array('id' => $record['id'], 'started' => time())), 0600);
            try {
                $this->restore($record, $record['state'] !== 'installed');
                $record['modification_files'] = $this->modifiedCopies(array_column($record['files'], 'path'));
                $record['state'] = 'rolled_back'; $this->journal($record); @unlink($this->storage.'/busy.json');
                return $record;
            } catch (Throwable $e) {
                if (!$this->restoreWritesStarted && $record['state'] === 'installed') @unlink($this->storage.'/busy.json');
                elseif ($this->restoreWritesStarted) { $record['state'] = 'failed'; $this->journal($record); }
                throw $e;
            }
        });
    }
}
