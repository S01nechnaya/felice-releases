<?php
/**
 * FELICE Control adapter of the existing native HUB updater.
 * Source: C6 native_updater_hardened.php, git 14ef198206fe57fcd1f076e420d1cbd3b4bd0743.
 * Preserve native lock, on-disk receipts and two-stage rollback across migration.
 * This adapter reads the target as data. The separate CLI test in c6.php checks the native handoff.
 * Only the CRM administrator action may invoke install/rollback.
 */
require_once __DIR__.'/storage.php';
function fcc_hub_plugin_root() { return dirname(__DIR__, 2) . '/felice_hub'; }
function fcc_hub_safe_relative($path) {
    if (!is_string($path) || strlen($path)>240 || !preg_match('~\A[a-zA-Z0-9_./-]+\z~D', $path)
      || strpos($path, '//')!==false || strpos($path,'/./')!==false || str_ends_with($path,'/.') || strpos($path, '..')!==false || $path[0]==='/' || strpos($path, '\\')!==false) return false;
    if (str_starts_with($path,'felice_hub/')) {
        $rest=substr($path,strlen('felice_hub/'));
        // Old Control code must not become an alternative update entry point.
        if (preg_match('~\A(?:modules|classes)/control(?:[_-]|center|[./])~i',$rest)) return false;
        if (preg_match('~\Amodules/updates(?:/|\.)~i',$rest)) return false;
        if (strcasecmp($rest,'classes/updater.php')===0 && $rest!=='classes/updater.php') return false;
        if (in_array($rest,['README_RU.md','README_UPDATES_RU.md','installer_cli.php'],true)) return true;
        return (bool)preg_match('~\A(classes|modules)/[a-zA-Z0-9_./-]+\.php\z~D',$rest);
    }
    if (!str_starts_with($path,'felice_private/')) return false;
    $rest=substr($path,strlen('felice_private/'));
    // No writable settings, credentials, runtime DBs, generated media, history or caches.
    if (preg_match('~(^|/)(data|config|logs|backups|\.venv|__pycache__|uploads|media|storage|secrets)(/|$)~i',$rest)) return false;
    if (preg_match('~\.(db|sqlite|sqlite3|pem|key|env|log|bak|tar|gz|zip)$~i',$rest)) return false;
    if (in_array($rest,['module_manifest.json','README_RU.md','TEST_REPORT.md'],true)) return true;
    if (preg_match('~\A(gateway/|tools/)~',$rest)) return (bool)preg_match('~\.(py|sh|txt|md)$~i',$rest);
    if (str_starts_with($rest,'hub/')) {
        return (bool)preg_match('~\A(hub/app/|hub/requirements\.txt$|hub/tests/)~',$rest);
    }
    if (preg_match('~\Amodules/(avito|marketing_center|sales_analytics)/~',$rest)) {
        return (bool)preg_match('~\.(py|php|html|css|js|json|sql|md|txt|toml|yaml|yml|svg|png|jpg|jpeg)$~i',$rest);
    }
    return false;
}
function fcc_hub_target($relative, $private, $plugin) {
    if (str_starts_with($relative, 'felice_hub/')) return $plugin . '/' . substr($relative, strlen('felice_hub/'));
    return dirname($private) . '/' . $relative;
}
function fcc_hub_archive_contents($archive) {
    fcc_store_assert(class_exists('PharData'), 'Требуется расширение PHP Phar');
    fcc_store_assert(!is_link($archive) && is_file($archive) && filesize($archive) <= 30*1024*1024,'Недопустимый размер обновления');
    try { $phar=new PharData($archive); } catch (Exception $e) { throw new RuntimeException('Не удалось открыть tar.gz'); }
    $seen=[];$bytes=0;
    foreach (new RecursiveIteratorIterator($phar,RecursiveIteratorIterator::LEAVES_ONLY) as $info) {
        $uri=$info->getPathname();
        $marker='.tar.gz/';$off=strpos($uri,$marker);
        fcc_store_assert($off!==false, 'Неверная структура tar.gz');
        $name=substr($uri,$off+strlen($marker));
        fcc_store_assert(!isset($seen[$name]),'Повтор файла в tar.gz');
        fcc_store_assert($info->isFile() && !$info->isLink(), 'Архив содержит ссылки или неподдерживаемые объекты');
        // felice-update.sig is accepted only for backward compatibility and is not trusted or required.
        fcc_store_assert(in_array($name,['felice-update.json','felice-update.sig'],true) || (str_starts_with($name,'payload/') && fcc_hub_safe_relative(substr($name,8))), 'Архив содержит запрещённый путь');
        fcc_store_assert($info->getSize()>=0 && $info->getSize()<=12*1024*1024, 'Слишком большой файл внутри архива');
        $bytes+=$info->getSize();fcc_store_assert($bytes<=120*1024*1024 && count($seen)<1500,'Превышен предел распаковки');
        $seen[$name]=$info;
    }
    fcc_store_assert(isset($seen['felice-update.json']),'Нет манифеста обновления');
    $raw=file_get_contents($seen['felice-update.json']->getPathname());
    fcc_store_assert(is_string($raw) && strlen($raw)>0 && strlen($raw)<=2*1024*1024,'Не удалось прочитать манифест');
    $manifest=json_decode($raw,true);
    fcc_store_assert(is_array($manifest) && ($manifest['schema']??'')==='felice.update.v1' && preg_match('~\A[a-zA-Z0-9._-]{3,90}\z~D',$manifest['release']??''), 'Недопустимый манифест');
    fcc_store_assert(isset($manifest['files']) && is_array($manifest['files']) && count($manifest['files'])>0, 'Пустой манифест');
    $metaCount=1+(isset($seen['felice-update.sig'])?1:0);
    fcc_store_assert(count($seen)===count($manifest['files'])+$metaCount,'Неучтённые файлы в архиве');
    foreach($manifest['files'] as $rel=>$spec) {
        fcc_store_assert(fcc_hub_safe_relative($rel) && is_array($spec) && isset($spec['sha256'],$spec['size']),'Недопустимый файл манифеста');
        fcc_store_assert(preg_match('/\A[0-9a-f]{64}\z/D',$spec['sha256']) && is_int($spec['size']) && $spec['size']>=0, 'Неверная контрольная сумма');
        $a='payload/'.$rel;
        fcc_store_assert(isset($seen[$a]),'Манифест ссылается на отсутствующий файл');
        fcc_store_assert($seen[$a]->getSize()===$spec['size'] && hash_file('sha256',$seen[$a]->getPathname())===$spec['sha256'], 'Ошибка проверки целостности файла');
    }
    fcc_hub_validate_package($manifest);
    $module='payload/felice_private/module_manifest.json';
    if(isset($seen[$module])) {
        $raw=file_get_contents($seen[$module]->getPathname());
        fcc_store_assert(is_string($raw) && fcc_hub_release_from_json($raw)===$manifest['release'],
            'Версия или архитектура модуля не соответствует пакету');
    }
    return [$manifest,$seen];
}
function fcc_hub_current_release($private) {
    $path=$private.'/module_manifest.json';
    if(is_link($private) || is_link($path) || !is_file($path)) return null;
    return fcc_hub_release_from_json((string)@file_get_contents($path));
}
function fcc_hub_release_from_json($raw) {
    $data=json_decode($raw,true);
    if(!is_array($data) || !is_string($data['architecture']??null)) return null;
    // Published .84 has the governance descriptor plus named feature tokens.
    // Preserve the short historical discriminator, but reject other families.
    if(!preg_match('~\Aunified-agent(?:-governance-v1(?: \+ [a-z0-9-]+)*)?\z~D',$data['architecture'])) return null;
    $release=$data['release']??($data['modules']['hub']['version']??null);
    return is_string($release)&&preg_match('~\A[0-9][0-9A-Za-z._-]{2,89}\z~D',$release)?$release:null;
}
function fcc_hub_assert_not_downgrade($manifest,$private) {
    $current=fcc_hub_current_release($private);
    $incoming=$manifest['release']??null;
    if($current!==null && is_string($incoming) && version_compare($incoming,$current,'<')) {
        throw new RuntimeException('Отклонено устаревшее обновление '.$incoming.' поверх FELICE HUB '.$current.'. Для возврата используйте штатный откат.');
    }
}
// The .84 updater is a deliberately narrow, pre-reviewed exception.
// These are SHA-256 digests of the ORIGINAL and PREPARED updater bytes,
// never hashes provided by a client or taken on trust from a package.
define('FCC_HUB_NATIVE_084', 'cbe9224ee036a645fe7c94490a57b0de1b6b849b3b0428722f21ede755c93f10');
define('FCC_HUB_PREPARED_084', '2bdf2be6ef7dad416fbc611fb45c1ce6353743b5231e22e1ba98cf5708fc7ebb');
define('FCC_HUB_MANIFEST_084', '17b4b8b1b5bb21c68fc1b17bbd59e7150efe005dac8f44cfd9ce31bfea3a11ca');
function fcc_hub_validate_package($manifest) {
    $release=$manifest['release']??null;
    $version='~\A[0-9]+(?:\.[0-9]+){1,6}\z~D';
    fcc_store_assert(($manifest['component']??null)==='hub'
        && is_string($release) && preg_match($version,$release)
        && is_string($manifest['base_release']??null) && preg_match($version,$manifest['base_release']),
        'Требуется пакет ХАБа с точной исходной версией');
    $files=$manifest['files'];
    foreach($files as $rel=>$spec) {
        fcc_store_assert(array_key_exists('before_sha256',$spec) && ($spec['before_sha256']===null ||
            (is_string($spec['before_sha256']) && preg_match('~\A[0-9a-f]{64}\z~D',$spec['before_sha256']))),
            'Обязательная исходная контрольная сумма отсутствует или неверна: '.$rel);
    }
    $updater='felice_hub/classes/updater.php';
    if(isset($files[$updater])) {
        $spec=$files[$updater];
        fcc_store_assert(count($files)===1 && $release==='0.9.84' && $manifest['base_release']==='0.9.84'
            && $spec['sha256']===FCC_HUB_PREPARED_084 && $spec['before_sha256']===FCC_HUB_NATIVE_084,
            'Разрешена только проверенная подготовка установщика ХАБа 0.9.84');
        return;
    }
    fcc_store_assert(isset($files['felice_private/module_manifest.json'])
        && version_compare($release,$manifest['base_release'],'>'),
        'Обычное обновление ХАБа должно повышать версию и содержать манифест модуля');
    if(version_compare($release,'1.0.0','>=')) {
        fcc_store_assert(is_array($manifest['base_files']??null) && count($manifest['base_files'])>0,
            'Нет полного контракта исходной версии ХАБа');
    }
}
// Called under the update lock or the exclusive offline C6 gate. No writes to the
// installation or its backup area are permitted before successful checks.
function fcc_hub_preflight_base($manifest,$private,$plugin) {
    fcc_hub_validate_package($manifest);
    $module='felice_private/module_manifest.json';
    $updater='felice_hub/classes/updater.php';
    $current=fcc_hub_current_release($private);
    fcc_store_assert($current!==null,'Невозможно определить установленную версию ХАБа');
    if(isset($manifest['files'][$updater])) {
        $target=fcc_hub_target($updater,$private,$plugin);
        fcc_store_parents_safe($target,$plugin);
        $modulePath=fcc_hub_target($module,$private,$plugin);
        fcc_store_parents_safe($modulePath,$private);
        fcc_store_assert($current==='0.9.84' && hash_file('sha256',$modulePath)===FCC_HUB_MANIFEST_084,
            'Для подготовки требуется точная версия ХАБа 0.9.84');
        $actual=is_file($target)?hash_file('sha256',$target):null;
        if($actual===FCC_HUB_PREPARED_084) {
            fcc_hub_preparation_receipt(fcc_hub_last(),$private,$plugin,FCC_HUB_PREPARED_084);
            return true;
        }
        fcc_store_assert($actual===FCC_HUB_NATIVE_084,'Исходный установщик ХАБа отсутствует или изменён');
        return false;
    }
    if(version_compare($manifest['release'],'1.0.0','<')) {
        $repeat=$current===$manifest['release'];
        fcc_store_assert($repeat || $current===$manifest['base_release'],'Не совпадает исходная версия ХАБа');
        foreach($manifest['files'] as $rel=>$spec) {
            $root=str_starts_with($rel,'felice_hub/')?$plugin:$private;
            $target=fcc_hub_target($rel,$private,$plugin);
            fcc_store_parents_safe($target,$root);
            $actual=is_file($target)?hash_file('sha256',$target):null;
            fcc_store_assert($actual===($repeat?$spec['sha256']:$spec['before_sha256']),
                'Файл на сервере отличается от ожидаемой версии: '.$rel);
        }
        return $repeat;
    }
    if($manifest['release']==='1.0.0') {
        fcc_store_assert($manifest['base_release']==='0.9.84'
            && ($manifest['base_files'][$updater]??null)===FCC_HUB_PREPARED_084
            && ($manifest['base_files'][$module]??null)===FCC_HUB_MANIFEST_084,
            'Для 1.0.0 требуется проверенная подготовка ХАБа 0.9.84');
    }
    $base=$manifest['base_files'];$files=$manifest['files'];
    fcc_store_assert(isset($base[$module],$files[$module]),
        'Нет манифеста исходной и целевой версии HUB');
    foreach($files as $rel=>$spec) {
        fcc_store_assert(array_key_exists('before_sha256',$spec)
            && $spec['before_sha256']===($base[$rel]??null)
            && $spec['before_sha256']!==$spec['sha256'],
            'Недопустимый исходный SHA-256: '.$rel);
    }
    foreach($base as $rel=>$hash) {
        fcc_store_assert(fcc_hub_safe_relative($rel)
            && is_string($hash) && preg_match('~\A[0-9a-f]{64}\z~D',$hash),
            'Недопустимый компонент исходной версии HUB');
    }
    $repeat=$current===$manifest['release'];
    fcc_store_assert($repeat || $current===$manifest['base_release'],
        'Не совпадает исходная версия HUB');
    foreach(array_unique(array_merge(array_keys($base),array_keys($files))) as $rel) {
        $root=str_starts_with($rel,'felice_hub/')?$plugin:$private;
        $target=fcc_hub_target($rel,$private,$plugin);
        fcc_store_parents_safe($target,$root);
        $actual=is_file($target)?hash_file('sha256',$target):null;
        $expected=$repeat?($files[$rel]['sha256']??$base[$rel]):($base[$rel]??null);
        fcc_store_assert($actual===$expected,'Файл на сервере отличается от ожидаемой версии: '.$rel);
    }
    return $repeat;
}
// Only the reviewed one-file .84 preparation may be restored as a
// predecessor of 1.0. This is not a general rollback stack.
function fcc_hub_preparation_receipt($pointer,$private,$plugin,$expected) {
    $rel='felice_hub/classes/updater.php';
    fcc_store_assert($expected===FCC_HUB_PREPARED_084
        && is_array($pointer) && ($pointer['release']??null)==='0.9.84'
        && ($pointer['changed']??null)===1
        && preg_match('~\A[0-9]{8}-[0-9]{6}-[a-f0-9]{8}\z~D',$pointer['id']??''),
        'Недопустимая квитанция подготовки HUB');
    $backup=$private.'/backups/updates/'.$pointer['id'];
    $receiptPath=$backup.'/receipt.json';
    $original=$backup.'/originals/'.$rel;
    fcc_store_parents_safe($receiptPath,$private);
    fcc_store_parents_safe($original,$private);
    fcc_store_assert(is_file($receiptPath)&&is_file($original),'Резервная копия подготовки HUB отсутствует');
    $receipt=json_decode(file_get_contents($receiptPath),true);
    $a=$receipt['files'][0]??null;
    fcc_store_assert(($receipt['release']??null)==='0.9.84'
        && is_array($receipt['files']??null) && count($receipt['files'])===1
        && is_array($a) && ($a['rel']??null)===$rel && ($a['previous']??null)===true
        && ($a['sha256']??null)===$expected
        && hash_file('sha256',$original)===FCC_HUB_NATIVE_084
        && hash_file('sha256',fcc_hub_target($rel,$private,$plugin))===$expected,
        'Квитанция или исходный файл подготовки HUB изменены');
    return ['pointer'=>$pointer,'receipt_sha256'=>hash_file('sha256',$receiptPath),'prepared_sha256'=>$expected];
}
function fcc_hub_preparation_predecessor($manifest,$private,$plugin) {
    if(($manifest['release']??null)!=='1.0.0'||($manifest['base_release']??null)!=='0.9.84')return null;
    $last=fcc_hub_last();
    // The first .84 -> 1.0 transition must have a recoverable, exact
    // preparation, not merely the new updater's bytes. A manually
    // preloaded updater or an unrelated/missing receipt is not enough.
    fcc_store_assert(is_array($last) && ($last['release']??null)==='0.9.84'
        && ($last['changed']??null)===1,'Нет обязательной квитанции подготовки HUB');
    return fcc_hub_preparation_receipt($last,$private,$plugin,$manifest['base_files']['felice_hub/classes/updater.php']??null);
}
function fcc_hub_install($archive) {
    $private=fcc_store_private_root();$plugin=fcc_hub_plugin_root();
    fcc_store_parents_safe($private.'/module_manifest.json',$private);
    fcc_store_parents_safe($plugin.'/menu.php',$plugin);
    fcc_store_assert(is_file($private.'/module_manifest.json'),'Защищённая область ХАБ ещё не размещена');
    fcc_store_assert(is_file($plugin.'/menu.php'),'Модуль CRM не обнаружен');
    return fcc_store_with_lock($private,function($work) use($archive,$private,$plugin) {
        [$manifest,$entries]=fcc_hub_archive_contents($archive);
        fcc_hub_assert_not_downgrade($manifest,$private);
        if(fcc_hub_preflight_base($manifest,$private,$plugin)) {
            // A verified no-op must not replace the real rollback pointer.
            $last=fcc_hub_last();
            return ['id'=>$last['id']??null,'release'=>$manifest['release'],'changed'=>0];
        }
        $preparation=fcc_hub_preparation_predecessor($manifest,$private,$plugin);
        $id=date('Ymd-His').'-'.bin2hex(random_bytes(4));
        $backup=$private.'/backups/updates/'.$id;
        fcc_store_parents_safe($backup.'/receipt.json',$private);
        fcc_store_make_dir($backup.'/originals');
        $staging=$work.'/stage-'.$id;fcc_store_make_dir($staging);
        $actions=[];$committed=[];$receiptWritten=false;
        try {
            foreach($manifest['files'] as $rel=>$spec) {
                $root=str_starts_with($rel,'felice_hub/')?$plugin:$private;
                $target=fcc_hub_target($rel,$private,$plugin);
                fcc_store_parents_safe($target,$root);
                if (file_exists($target) && hash_file('sha256',$target)===$spec['sha256']) continue;
                $original=null;
                $oldMode=is_file($target)?(fileperms($target)&0777):null;
                if(is_file($target)) {
                    $original=$backup.'/originals/'.$rel;
                    fcc_store_make_dir(dirname($original));
                    fcc_store_assert(copy($target,$original),'Не удалось создать резервную копию файла');
                    fcc_store_assert(hash_file('sha256',$original)===$spec['before_sha256'],'Исходный файл изменён при копировании: '.$rel);
                    chmod($original,0600);
                }
                $staged=$staging.'/'.$rel;fcc_store_make_dir(dirname($staged));
                $src=fopen($entries['payload/'.$rel]->getPathname(),'rb');
                $dst=fopen($staged,'wb');
                fcc_store_assert($src && $dst,'Ошибка подготовки файла');
                $copied=stream_copy_to_stream($src,$dst);fclose($src);fclose($dst);
                fcc_store_assert($copied===$spec['size'] && hash_file('sha256',$staged)===$spec['sha256'],'Ошибка подготовленного файла');
                $installMode=$oldMode!==null?$oldMode:(preg_match('~^felice_private/tools/[^/]+\.sh$~',$rel)?0755:0644);
                chmod($staged,$installMode);
                $actions[]=['rel'=>$rel,'before_sha256'=>$spec['before_sha256'],'original'=>$original,'old_mode'=>$oldMode,'target'=>$target,'sha256'=>$spec['sha256'],'staged'=>$staged];
            }
            // Legacy no-op updates must likewise preserve the rollback pointer.
            if(!$actions) {
                $last=fcc_hub_last();
                return ['id'=>$last['id']??null,'release'=>$manifest['release'],'changed'=>0];
            }
            // Commit server files first. The .84 updater preparation is a separate single-file package.
            usort($actions,function($a,$b){return (int)str_starts_with($a['rel'],'felice_hub/') <=>(int)str_starts_with($b['rel'],'felice_hub/');});
            // Recheck the full original code set after staging, before the
            // first rename. The updater lock excludes another updater.
            fcc_store_assert(!fcc_hub_preflight_base($manifest,$private,$plugin),'Исходная версия изменилась во время подготовки');
            if($preparation!==null) {
                fcc_store_assert(fcc_hub_preparation_predecessor($manifest,$private,$plugin)===$preparation,
                    'Квитанция подготовки HUB изменена перед установкой');
            }
            foreach($actions as $action) {
                $root=str_starts_with($action['rel'],'felice_hub/')?$plugin:$private;
                fcc_store_parents_safe($action['target'],$root);
                $actual=is_file($action['target'])?hash_file('sha256',$action['target']):null;
                fcc_store_assert($actual===$action['before_sha256'],'Исходный файл изменён перед записью: '.$action['rel']);
                fcc_store_make_dir(dirname($action['target']));
                fcc_store_assert(rename($action['staged'],$action['target']),'Не удалось установить файл');
                $committed[]=$action;
                if (str_ends_with($action['target'],'.php') && function_exists('opcache_invalidate')) @opcache_invalidate($action['target'],true);
            }
            // Verify the complete release on disk before recording success, including files that were already identical.
            foreach($manifest['files'] as $rel=>$spec) {
                $target=fcc_hub_target($rel,$private,$plugin);
                fcc_store_assert(is_file($target) && !is_link($target) && hash_file('sha256',$target)===$spec['sha256'], 'Итоговая проверка установленного файла не пройдена: '.$rel);
            }
            fcc_store_assert(fcc_hub_current_release($private)===$manifest['release'],'Версия после установки не соответствует пакету');
            $history=['release'=>$manifest['release'],'installed_at'=>gmdate('c'),'verification'=>'manifest-sha256+postverify','files'=>array_map(function($x){return ['rel'=>$x['rel'],'before_sha256'=>$x['before_sha256'],'previous'=>is_string($x['original']),'sha256'=>$x['sha256'],'mode'=>$x['old_mode']];},$actions)];
            if($preparation!==null)$history['preparation_rollback']=$preparation;
            fcc_store_write_json($backup.'/receipt.json',$history);
            fcc_store_write_json($work.'/last.json',['id'=>$id,'release'=>$manifest['release'],'at'=>$history['installed_at'],'changed'=>count($actions),'verification'=>'manifest-sha256+postverify']);
            $receiptWritten=true;
            return ['id'=>$id,'release'=>$manifest['release'],'changed'=>count($actions)];
        } catch(Throwable $e) {
            for($i=count($committed)-1;$i>=0;$i--){
                $a=$committed[$i];
                if($a['original']!==null && is_file($a['original'])) { @copy($a['original'],$a['target']); if($a['old_mode']!==null) @chmod($a['target'],$a['old_mode']); }
                elseif($a['original']===null) @unlink($a['target']);
            }
            throw $e;
        } finally {
            fcc_store_remove_tree($staging);
            if (!$receiptWritten) fcc_store_remove_tree($backup);
        }
    });
}
function fcc_hub_last() {
    $f=fcc_store_private_root().'/.felice_updater/last.json';
    if(is_link(fcc_store_private_root()) || is_link(dirname($f)) || is_link($f) || !is_file($f)) return null;
    $d=json_decode(file_get_contents($f),true);
    return is_array($d)?$d:null;
}
function fcc_hub_rollback($expectedId=null) {
    $private=fcc_store_private_root();$plugin=fcc_hub_plugin_root();
    return fcc_store_with_lock($private,function($work)use($private,$plugin,$expectedId){
        $last=fcc_hub_last();
        fcc_store_assert(is_array($last) && preg_match('~\A[0-9]{8}-[0-9]{6}-[a-f0-9]{8}\z~D',$last['id']??''),'Нет сохранённого обновления для отката');
        fcc_store_assert($expectedId===null || $expectedId===$last['id'],
            'Последнее обновление ХАБа изменилось. Обновите страницу перед откатом.');
        $backup=$private.'/backups/updates/'.$last['id'];
        fcc_store_parents_safe($backup.'/receipt.json',$private);
        $receipt=json_decode(file_get_contents($backup.'/receipt.json'),true);
        fcc_store_assert(is_array($receipt)&&isset($receipt['files'])&&is_array($receipt['files']),'Журнал отката отсутствует');
        fcc_store_assert(($receipt['release']??null)===($last['release']??null) && count($receipt['files'])===($last['changed']??null),
            'Журнал отката не соответствует последнему обновлению');
        $preparation=$receipt['preparation_rollback']??null;
        $prior=null;
        if($preparation!==null) {
            fcc_store_assert(($receipt['release']??null)==='1.0.0' && is_array($preparation),'Недопустимая цепочка отката HUB');
            $prior=fcc_hub_preparation_receipt($preparation['pointer']??null,$private,$plugin,$preparation['prepared_sha256']??null);
            fcc_store_assert($prior===$preparation,'Квитанция подготовки HUB изменена');
        }
        foreach($receipt['files'] as $a) {
            $rel=$a['rel']??'';fcc_store_assert(fcc_hub_safe_relative($rel),'Недопустимый путь отката');
            if($rel==='felice_hub/classes/updater.php') {
                fcc_hub_preparation_receipt($last,$private,$plugin,FCC_HUB_PREPARED_084);
            }
            $target=fcc_hub_target($rel,$private,$plugin);
            fcc_store_parents_safe($target,str_starts_with($rel,'felice_hub/')?$plugin:$private);
            fcc_store_assert(is_file($target) && hash_file('sha256',$target)===($a['sha256']??''),'Файлы были изменены после обновления — откат остановлен');
            if(!empty($a['previous'])) {
                $source=$backup.'/originals/'.$rel;
                fcc_store_parents_safe($source,$private);
                fcc_store_assert(is_file($source) && !is_link($source),'Отсутствует резервная копия');
                // Older native receipts have no before_sha256. Maintain that compatibility.
                if(array_key_exists('before_sha256',$a)) {
                    fcc_store_assert(hash_file('sha256',$source)===$a['before_sha256'],'Резервная копия изменена');
                }
            }
        }
        foreach(array_reverse($receipt['files']) as $a) {
            $target=fcc_hub_target($a['rel'],$private,$plugin);
            if(!empty($a['previous'])) {
                $tmp=dirname($target).'/.rollback-'.bin2hex(random_bytes(5));
                fcc_store_assert(copy($backup.'/originals/'.$a['rel'],$tmp),'Ошибка восстановления копии');
                fcc_store_assert(hash_file('sha256',$tmp)===hash_file('sha256',$backup.'/originals/'.$a['rel']),'Ошибка проверки восстановленной копии');
                fcc_store_assert(rename($tmp,$target),'Ошибка возврата файла');
                if(isset($a['mode']) && is_int($a['mode'])) @chmod($target,$a['mode']);
                if(str_ends_with($target,'.php') && function_exists('opcache_invalidate')) @opcache_invalidate($target,true);
            } else {fcc_store_assert(unlink($target),'Не удалось удалить новый файл');}
        }
        fcc_store_write_json($work.'/last.json',$prior!==null?$prior['pointer']:['rolled_back'=>$last['id'],'at'=>gmdate('c')]);
        return ['release'=>$receipt['release'],'restored'=>count($receipt['files'])];
    });
}
