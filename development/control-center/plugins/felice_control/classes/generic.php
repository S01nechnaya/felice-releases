<?php
/** Package format felice.control.v1, retained from Control 0.9.80.1. */
 function fcc_relative_ok($path,$module) {
   if (!is_string($path)||strlen($path)>220||strpos($path,'..')!==false||strpos($path,'/./')!==false||str_ends_with($path,'/.')||strpos($path,'//')!==false||str_starts_with($path,'/')||strpos($path,'\\')!==false||!preg_match('~\A[a-zA-Z0-9_./-]+\z~D',$path))return false;
   if(preg_match('~(?:^|/)(?:\.|runtime/|cache/|uploads/|storage/|backups/|config/|data/|logs/)~i',$path))return false;
   if($module==='finance') return (bool)preg_match('~\Afelice_finance/[a-zA-Z0-9_./-]+\.(?:php|css|js|json|html|svg|png|txt)\z~D',$path);
   if($module==='mail') return $path==='crm_cron/felice_mail.php' || (bool)preg_match('~\Afelice_mail/(?!runtime/)[a-zA-Z0-9_./-]+\.(?:php|css|js|json|html|svg|png|txt)\z~D',$path);
   if(in_array($module,['catalog','messengers'],true)) return (bool)preg_match('~\Afelice_'.$module.'/(?!runtime/|cache/|uploads/|backups/)[a-zA-Z0-9_./-]+\.(?:php|css|js|json|html|svg|png|txt)\z~D',$path);
   return false;
 }
 function fcc_generic_target($relative,$module) {
   fcc_store_assert(fcc_relative_ok($relative,$module),'Запрещённый путь установки');
   $plugins=dirname(__DIR__,2);
   if($relative==='crm_cron/felice_mail.php')return dirname($plugins).'/cron/felice_mail.php';
   return $plugins.'/'.$relative;
 }
 function fcc_generic_root($relative,$module) {
   fcc_store_assert(in_array($module,fcc_generic_modules(),true),'Неподдерживаемый модуль');
   $target=fcc_generic_target($relative,$module);
   return $relative==='crm_cron/felice_mail.php'?dirname($target):dirname(__DIR__,2).'/felice_'.$module;
 }
 function fcc_catalog_version_from_source($source) {
   // Read only the literal; do not include Catalog code or open the CRM database.
   if(!is_string($source) || strlen($source)>4*1024*1024)return null;
   if(!preg_match('~(?:^|\n)\s*const\s+VERSION\s*=\s*([\'\"])([0-9][0-9A-Za-z._-]{2,79})\1\s*;~',$source,$match))return null;
   return $match[2];
 }
 function fcc_read_generic_archive($archive) {
   fcc_store_assert(class_exists('PharData') && !is_link($archive) && is_file($archive) && filesize($archive)<=30*1024*1024,'Невозможно открыть архив');
   $tar=new PharData($archive);$entries=[];$total=0;
   foreach(new RecursiveIteratorIterator($tar,RecursiveIteratorIterator::LEAVES_ONLY) as $entry){
     $p=$entry->getPathname();$pos=strpos($p,'.tar.gz/');fcc_store_assert($pos!==false,'Неверный путь в архиве');
     $name=substr($p,$pos+8);
     fcc_store_assert(!isset($entries[$name]) && $entry->isFile() && !$entry->isLink() && $entry->getSize()<=12*1024*1024,'Недопустимые файлы в архиве');
     $entries[$name]=$entry;$total+=$entry->getSize();
     fcc_store_assert(count($entries)<=300 && $total<=70*1024*1024,'Слишком большой архив');
   }
   fcc_store_assert(isset($entries['felice-control.json']),'Нет felice-control.json');
   $meta=json_decode((string)file_get_contents($entries['felice-control.json']->getPathname()),true);
   fcc_store_assert(is_array($meta) && ($meta['schema']??'')==='felice.control.v1' && in_array($meta['module']??'',fcc_generic_modules(),true),'Неподдерживаемый модуль');
   $module=$meta['module'];
   fcc_store_assert(is_string($meta['release']??null) && preg_match('~\A[0-9A-Za-z._-]{3,80}\z~D',$meta['release']),'Неверная версия');
   $files=$meta['files']??null;
   fcc_store_assert(is_array($files) && count($files)>0 && count($files)<=299 && count($files)+1===count($entries),'Неверный список файлов');
   foreach($files as $rel=>$spec){
     fcc_store_assert(fcc_relative_ok($rel,$module)&&is_array($spec)&&isset($spec['sha256'],$spec['size'])&&array_key_exists('before_sha256',$spec),'Неверный манифест файлов');
     fcc_store_assert(preg_match('~\A[0-9a-f]{64}\z~D',$spec['sha256']) && is_int($spec['size']) && $spec['size']>=0,'Неверная контрольная сумма');
     $before=$spec['before_sha256'];
     fcc_store_assert($before===null || (is_string($before)&&preg_match('~\A[0-9a-f]{64}\z~D',$before)),'Отсутствует контроль исходной версии');
     $member='payload/'.$rel;
     fcc_store_assert(isset($entries[$member]) && $entries[$member]->getSize()===$spec['size'] && hash_file('sha256',$entries[$member]->getPathname())===$spec['sha256'],'Контрольная сумма файла не совпадает');
   }
   fcc_verify_module_identity($meta,$entries);
   return [$meta,$entries];
 }

function fcc_verify_module_identity(array $meta, array $entries): void
{
    $key = $meta['module'];
    $files = ['catalog'=>'includes/catalog.php', 'mail'=>'bootstrap.php',
              'finance'=>'module_manifest.json', 'messengers'=>'module_manifest.json'];
    $path = 'payload/felice_'.$key.'/'.$files[$key];
    fcc_store_assert(isset($entries[$path]) && fcc_inventory_version($meta['base_release'] ?? null)
        && fcc_inventory_version($meta['release']) && version_compare($meta['release'], $meta['base_release'], '>='),
        'Нужны файл версии и точная исходная версия модуля');
    $raw = file_get_contents($entries[$path]->getPathname());
    if ($key === 'mail') {
        preg_match('~^\h*(?:if\h*\(!defined\([\'"]FELICE_MAIL_VERSION[\'"]\)\)\h*)?define\([\'"]FELICE_MAIL_VERSION[\'"],\h*([\'"])([^\'"]+)\1\);~m', $raw, $m);
        $version = $m[2] ?? null;
    } elseif ($key === 'catalog') {
        $version = fcc_catalog_version_from_source($raw);
    } else {
        $descriptor = json_decode($raw, true);
        $version = $descriptor['release'] ?? $descriptor['version'] ?? null;
        fcc_store_assert(($descriptor['module'] ?? $key) === $key &&
            ($descriptor['slug'] ?? 'felice_'.$key) === 'felice_'.$key, 'Неверный модуль в файле версии');
    }
    fcc_store_assert($version === $meta['release'], 'Файл версии не соответствует манифесту');
}

function fcc_generic_base(array $meta): void
{
    $current = fcc_inventory_plugin_version('felice_'.$meta['module']);
    fcc_store_assert($current !== null && ($current === $meta['base_release'] || $current === $meta['release']),
        'Для этого обновления требуется версия '.$meta['base_release'].'. Найдена '.($current ?? 'неизвестная версия').'.');
}

function fcc_checked_target(string $relative, string $key): string
{
    $dest = fcc_generic_target($relative, $key);
    fcc_store_assert(!is_link(dirname(__DIR__,2)), 'Недопустимый каталог плагинов');
    fcc_store_parents_safe($dest, fcc_generic_root($relative, $key));
    return $dest;
}

function fcc_copy_checked(string $source, string $dest, string $hash): void
{
    fcc_store_make_dir(dirname($dest));
    fcc_store_assert(!file_exists($dest) && !is_link($dest) && copy($source, $dest)
        && hash_file('sha256', $dest) === $hash, 'Не удалось подготовить копию файла');
}

/** Save a same-directory temporary file, verify bytes and atomically replace a single target. */
function fcc_replace(string $dest, ?string $source, ?string $hash, int $mode): void
{
    if ($source === null) {
        fcc_store_assert(unlink($dest), 'Не удалось удалить добавленный файл');
    } else {
        $temp = $dest.'.fcc-'.bin2hex(random_bytes(10));
        try {
            fcc_copy_checked($source, $temp, $hash);
            fcc_store_assert(chmod($temp, $mode & 0777) && rename($temp, $dest), 'Ошибка замены файла');
        } finally { if (is_file($temp)) @unlink($temp); }
    }
    if (str_ends_with($dest, '.php') && function_exists('opcache_invalidate')) @opcache_invalidate($dest,true);
}

/** All input and recovery bytes must be prepared before the first live change. */
function fcc_apply(array $rows, string $key, callable $commit): void
{
    $written = [];
    try {
        foreach ($rows as $item) {
            $dest = fcc_checked_target($item['rel'], $key);
            $current = is_file($dest) ? hash_file('sha256',$dest) : null;
            fcc_store_assert($current === $item['old_hash'], 'Исходный файл изменился. Операция прервана.');
            fcc_replace($dest, $item['stage'], $item['new_hash'], $item['mode']);
            $written[] = $item;
        }
        foreach ($written as $item) {
            $dest = fcc_checked_target($item['rel'], $key);
            fcc_store_assert((is_file($dest) ? hash_file('sha256',$dest) : null) === $item['new_hash'],
                'Контроль установленного файла не пройден');
        }
        $commit();
    } catch (Throwable $e) {
        $failed = false;
        foreach (array_reverse($written) as $item) {
            try {
                fcc_replace(fcc_checked_target($item['rel'], $key), $item['old'], $item['old_hash'], $item['mode']);
            } catch (Throwable $restoreError) { $failed = true; }
        }
        if ($failed) throw new RuntimeException('Часть файлов не удалось вернуть. Сохранены копии для ручного восстановления.', 0, $e);
        throw $e;
    }
}

function fcc_install_generic(string $archive): array
{
    [$meta, $entries] = fcc_read_generic_archive($archive);
    $key = $meta['module'];
    return fcc_store_with_lock(fcc_store_private_root(), static function () use ($meta,$entries,$key) {
        fcc_generic_base($meta);
        $work = fcc_work(true);
        $id = gmdate('Ymd-His').'-'.bin2hex(random_bytes(5));
        $base = $work.'/backups/'.$id;
        fcc_store_parents_safe($base.'/receipt.json', $work);
        fcc_store_assert(!file_exists($base), 'Каталог копии уже существует');
        $rows = [];
        foreach ($meta['files'] as $rel => $spec) {
            $dest = fcc_checked_target($rel, $key);
            $current = is_file($dest) ? hash_file('sha256', $dest) : null;
            if ($current === $spec['sha256']) continue;
            fcc_store_assert($current === $spec['before_sha256'], 'Файл отличается от исходной версии — '.$rel);
            $rows[] = ['rel'=>$rel, 'mode'=>$current === null ? 0644 : (fileperms($dest) & 0777),
                'old'=>$current === null ? null : $base.'/originals/'.$rel, 'old_hash'=>$current,
                'stage'=>$base.'/stage/'.$rel,'new_hash'=>$spec['sha256']];
        }
        if (!$rows) return ['kind'=>$key, 'changed'=>0];
        $pointer = ['id'=>$id, 'module'=>$key, 'release'=>$meta['release'], 'at'=>gmdate('c')];
        foreach ($rows as $item) {
            $rel = $item['rel'];
            fcc_copy_checked($entries['payload/'.$rel]->getPathname(), $item['stage'], $item['new_hash']);
            if ($item['old'] !== null) fcc_copy_checked(fcc_checked_target($rel, $key), $item['old'], $item['old_hash']);
        }
        $files = array_map(static function ($item) { unset($item['stage']); return $item; }, $rows);
        fcc_store_write_json($base.'/receipt.json', $pointer + ['files'=>$files]);
        fcc_apply($rows, $key, static function () use ($work,$key,$pointer) {
            fcc_store_write_json($work.'/last_'.$key.'.json', $pointer);
        });
        fcc_store_remove_tree($base.'/stage');
        return ['kind'=>$key, 'changed'=>count($rows)];
    });
}

function fcc_rollback_generic(string $key, string $id): array
{
    fcc_store_assert(in_array($key,fcc_generic_modules(),true), 'Недопустимый модуль отката');
    return fcc_store_with_lock(fcc_store_private_root(), static function () use ($key,$id) {
        $work = fcc_work();
        $last = fcc_last($key);
        fcc_store_assert(($last['id'] ?? null) === $id, 'Нужна актуальная точка отката выбранного модуля');
        $base = $work.'/backups/'.$id;
        $receipt = fcc_json($work, 'backups/'.$id.'/receipt.json');
        fcc_store_assert(($receipt['module'] ?? null) === $key && ($receipt['id'] ?? null) === $id
            && ($receipt['release'] ?? null) === $last['release'] && !empty($receipt['files'])
            && is_array($receipt['files']) && count($receipt['files']) <= 299, 'Нет подходящей резервной копии');
        $recovery = $base.'/recovery-'.bin2hex(random_bytes(6));
        $rows = [];
        foreach (array_reverse($receipt['files']) as $item) {
            $rel = $item['rel'];
            $dest = fcc_checked_target($rel, $key);
            fcc_store_assert(!isset($rows[$rel]) && is_file($dest) && hash_file('sha256',$dest) === $item['new_hash']
                && array_key_exists('old', $item) && array_key_exists('old_hash', $item) && is_int($item['mode']),
                'Файл изменён после установки. Откат остановлен.');
            $from = null;
            if ($item['old'] !== null) {
                // Older receipts contain an absolute path. Never use a receipt to select a source outside its own backup.
                $from = $base.'/originals/'.$rel;
                fcc_store_parents_safe($from, $base);
                fcc_store_assert(is_file($from) && hash_file('sha256',$from) === $item['old_hash'], 'Резервная копия повреждена');
            } else {
                fcc_store_assert($item['old_hash'] === null, 'Запись о новом файле повреждена');
            }
            $rows[$rel] = ['rel'=>$rel,'old'=>$recovery.'/'.$rel,'old_hash'=>$item['new_hash'],
                'stage'=>$from,'new_hash'=>$item['old_hash'],'mode'=>$item['mode']];
        }
        foreach ($rows as $row) fcc_copy_checked(fcc_checked_target($row['rel'],$key), $row['old'], $row['old_hash']);
        fcc_apply($rows, $key, static function () use ($work,$key,$id) {
            // A tombstone prevents fallback to a stale legacy last_generic.json.
            fcc_store_write_json($work.'/last_'.$key.'.json', ['module'=>$key, 'rolled_back'=>$id, 'at'=>gmdate('c')]);
        });
        fcc_store_remove_tree($recovery);
        return ['kind'=>$key,'restored'=>count($rows)];
    });
}
