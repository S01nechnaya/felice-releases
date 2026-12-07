<?php
/**
 * Felice Catalog 0.10.26 — local Dompdf discovery for the authenticated CRM.
 * No downloads, Composer updates, uploaded PHP, arbitrary roots or recursive scans.
 */
class felice_catalog_pdf_runtime
{
    private static $state = null;

    private static function roots()
    {
        // Usual installation: <CRM>/plugins/felice_catalog/includes/this-file.php.
        $roots = array();
        $primary = realpath(dirname(__DIR__, 3));
        if ($primary !== false) $roots[$primary] = $primary;
        // Also support a symlinked plugin. Only already-included native core files
        // and the real front controller can establish an additional CRM root.
        $files = get_included_files();
        if (!empty($_SERVER['SCRIPT_FILENAME'])) $files[] = $_SERVER['SCRIPT_FILENAME'];
        foreach ($files as $file) {
            $file = realpath($file);
            if ($file === false) continue;
            $normalized = str_replace('\\', '/', $file);
            if (preg_match('~/includes/application_(?:core|top)\.php$~D', $normalized)) {
                $root = dirname($file, 2);
            } elseif (basename($file) === 'index.php') {
                $root = dirname($file);
            } else {
                continue;
            }
            if (is_file($root.'/includes/application_core.php') && is_dir($root.'/plugins')) $roots[$root] = $root;
        }
        return array_values($roots);
    }

    private static function candidates($roots)
    {
        $result = array();
        $add = static function ($root, $relative) use (&$result) {
            $file = $root.'/'.$relative;
            if (!is_file($file)) return;
            $real = realpath($file);
            if ($real === false || isset($result[$real])) return;
            $result[$real] = array('file'=>$real, 'label'=>str_replace('\\','/',$relative));
        };
        foreach ($roots as $root) {
            foreach (array('includes/libs', 'plugins/ext/includes/libs') as $base) {
                // Prefer a native unversioned entry point when one is present.
                foreach (array('autoload.inc.php','vendor/autoload.php','autoload.php','dompdf/autoload.inc.php') as $entry) {
                    $add($root, $base.'/dompdf/'.$entry);
                }
                // Missing in 0.10.12: dompdf/<version>/vendor/autoload.php.
                // Limit discovery to immediate version/package directories.
                $dirs = array();
                foreach (array($base.'/dompdf/*', $base.'/dompdf-*', $base.'/dompdf_*') as $pattern) {
                    foreach (glob($root.'/'.$pattern, GLOB_ONLYDIR) ?: array() as $dir) {
                        $name = basename($dir);
                        if (preg_match('/^(?:v?\d[\w.\-]*|dompdf(?:[\w.\-]*)|current|latest)$/iD', $name)) $dirs[$dir] = $dir;
                    }
                }
                $dirs = array_values($dirs);
                usort($dirs, static function ($a,$b) { return strnatcasecmp(basename($b),basename($a)); });
                foreach ($dirs as $dir) {
                    $rel = substr($dir,strlen($root)+1);
                    foreach (array('autoload.inc.php','vendor/autoload.php','autoload.php','dompdf/autoload.inc.php','dompdf/vendor/autoload.php') as $entry) $add($root,$rel.'/'.$entry);
                }
                // A shared Composer loader is relevant only if Dompdf is there.
                if (is_file($root.'/'.$base.'/vendor/dompdf/dompdf/src/Dompdf.php')) $add($root,$base.'/vendor/autoload.php');
            }
            foreach (array('vendor', 'plugins/ext/vendor') as $vendor) {
                if (is_file($root.'/'.$vendor.'/dompdf/dompdf/src/Dompdf.php')) $add($root,$vendor.'/autoload.php');
            }
        }
        return array_values($result);
    }

    private static function failure(&$state, $e, $where)
    {
        $id = substr(hash('sha256', uniqid('', true)),0,10);
        $state['code'] = 'FC_PDF_LOAD_ERROR';
        $state['diagnostic_id'] = $id;
        $state['message'] = 'Dompdf найден, но не удалось подключить библиотеку. Код загрузчика: '.$id.'. При попытке формирования PDF техническая ошибка будет сохранена во вкладке «Ошибки».';
        error_log('Felice PDF '.$id.' ['.$where.']: '.get_class($e).': '.$e->getMessage());
    }

    private static function inspect_loaded(&$state)
    {
        $state['library_loaded'] = true;
        $ref = new ReflectionClass('Dompdf\\Dompdf');
        $version = $ref->getConstant('VERSION');
        if (is_string($version) && preg_match('/^[0-9][0-9a-zA-Z.\-+]{0,40}$/D',$version)) $state['version'] = $version;
        // Class loading alone does not prove that PHP can render HTML.
        $missing = array();
        if (!class_exists('DOMDocument')) $missing[] = 'DOM (php-xml)';
        if (!function_exists('mb_strlen')) $missing[] = 'MBString';
        if ($missing) {
            $state['code'] = 'FC_PDF_PHP_EXTENSIONS';
            $state['message'] = 'Dompdf подключён, но в PHP недоступны расширения: '.implode(', ',$missing).'. Настройки прайса можно сохранить.';
            $state['missing_extensions'] = $missing;
            return;
        }
        $methods = array('getOptions','setOptions','setPaper','loadHtml','render','getCanvas','getFontMetrics','output');
        foreach ($methods as $method) {
            if (!$ref->hasMethod($method)) {
                $state['code'] = 'FC_PDF_API_UNSUPPORTED';
                $state['message'] = 'Подключённая версия Dompdf не поддерживает метод '.$method.'. Требуется библиотека из комплекта вашей версии CRM.';
                return;
            }
        }
        $state['available'] = true;
        $state['code'] = 'FC_PDF_READY';
        $state['message'] = 'Библиотека Dompdf подключена'.($state['version']!==''?' · '.$state['version']:'').'.';
    }

    public static function status()
    {
        if (self::$state !== null) return self::$state;
        $state = array('available'=>false, 'library_loaded'=>false, 'loader'=>'', 'version'=>'',
            'php_version'=>PHP_VERSION, 'code'=>'FC_PDF_NOT_FOUND', 'diagnostic_id'=>'',
            'message'=>'Dompdf не найден в штатных папках CRM, включая вложенные папки версий. Настройки прайса можно сохранить. Откройте «Диагностика PDF» для подробностей.',
            'checked'=>array(), 'missing_extensions'=>array());
        try {
            if (class_exists('Dompdf\\Dompdf')) {
                $state['loader'] = 'Уже подключён CRM';
                self::inspect_loaded($state);
                return self::$state = $state;
            }
        } catch (Throwable $e) {
            self::failure($state,$e,'existing autoloader');
            return self::$state = $state;
        }
        $roots = self::roots();
        foreach (self::candidates($roots) as $candidate) {
            $state['checked'][] = $candidate['label'];
            if (!is_readable($candidate['file'])) {
                $state['loader'] = $candidate['label'];
                $state['code'] = 'FC_PDF_NOT_READABLE';
                $state['message'] = 'Файл подключения Dompdf найден, но PHP не может его прочитать. Проверьте права чтения файла, указанного в диагностике.';
                return self::$state = $state;
            }
            $state['loader'] = $candidate['label'];
            $level = ob_get_level();
            ob_start();
            $noise = ''; $warnings = array();
            set_error_handler(static function ($severity,$message,$file,$line) use (&$warnings) {
                // Preserve JSON/PDF if the native autoloader prints PHP warnings.
                if ($severity === E_USER_ERROR || $severity === E_RECOVERABLE_ERROR) throw new ErrorException($message,0,$severity,$file,$line);
                if (error_reporting() & $severity) $warnings[] = $message.' at '.$file.':'.$line;
                return true;
            });
            try {
                require_once($candidate['file']);
                if (class_exists('Dompdf\\Dompdf')) self::inspect_loaded($state);
            } catch (Throwable $e) {
                self::failure($state,$e,$candidate['label']);
            } finally {
                restore_error_handler();
                while (ob_get_level()>$level) $noise = ob_get_clean().$noise;
                if (trim($noise)!=='') error_log('Felice PDF loader output ['.$candidate['label'].']: '.substr(strip_tags($noise),0,1000));
                foreach (array_slice($warnings,0,4) as $warning) error_log('Felice PDF loader warning ['.$candidate['label'].']: '.$warning);
            }
            // Never mix versions after a partial/erroring load or a loaded class.
            if ($state['library_loaded'] || $state['code']==='FC_PDF_LOAD_ERROR') return self::$state = $state;
        }
        if ($state['checked']) {
            $state['code'] = 'FC_PDF_CLASS_MISSING';
            $state['message'] = 'Файлы автозагрузки найдены, но класс Dompdf\\Dompdf недоступен. Возможно, комплект библиотеки неполный. Список проверенных файлов — в диагностике PDF.';
        }
        return self::$state = $state;
    }

    public static function load($required = true)
    {
        $status = self::status();
        if (!$status['available'] && $required) throw new RuntimeException($status['message']);
        return $status['available'];
    }
}
