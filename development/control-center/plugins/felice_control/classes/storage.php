<?php
/** Shared paths, private files and the existing process-wide update lock. */
function fcc_store_sites_root() { return dirname(__DIR__, 4); }
function fcc_store_private_root() { return fcc_store_sites_root() . '/felice_private'; }
function fcc_store_assert($yes, $message) { if (!$yes) throw new RuntimeException($message); }
function fcc_store_write_json($path, $value) {
    $json = json_encode($value, JSON_UNESCAPED_UNICODE|JSON_PRETTY_PRINT|JSON_UNESCAPED_SLASHES);
    fcc_store_assert(is_string($json), 'Ошибка формирования записи обновления');
    $tmp = $path . '.tmp.' . bin2hex(random_bytes(5));
    fcc_store_assert(file_put_contents($tmp, $json, LOCK_EX) === strlen($json), 'Не удалось сохранить журнал обновления');
    chmod($tmp, 0600);
    fcc_store_assert(rename($tmp, $path), 'Не удалось зафиксировать журнал обновления');
}
function fcc_store_parents_safe($target, $root) {
    $root = rtrim($root,'/');
    fcc_store_assert(is_dir($root) && !is_link($root), 'Каталог установки отсутствует либо является ссылкой');
    $part = dirname($target);
    fcc_store_assert(str_starts_with($part.'/', $root.'/'), 'Попытка выхода за каталог установки');
    $cur=$part;
    while(strlen($cur)>=strlen($root)) {
        if (file_exists($cur) || is_link($cur)) fcc_store_assert(!is_link($cur) && is_dir($cur),'Небезопасная ссылка или файл в пути установки');
        if ($cur===$root) break;
        $next=dirname($cur);fcc_store_assert($next!==$cur,'Ошибка пути установки');$cur=$next;
    }
    fcc_store_assert(!is_link($target) && (!file_exists($target) || is_file($target)), 'Целевой файл является ссылкой или не обычным файлом');
}
function fcc_store_make_dir($path) {
    fcc_store_assert(!is_link($path),'Небезопасная ссылка в каталоге обновлений');
    if (!is_dir($path) && !mkdir($path, 0700, true) && !is_dir($path)) throw new RuntimeException('Не удалось создать каталог обновления');
}
function fcc_store_remove_tree($path) {
    if (!is_dir($path) || is_link($path)) return;
    foreach(new FilesystemIterator($path,FilesystemIterator::SKIP_DOTS) as $item) {
        $p=$item->getPathname(); if($item->isDir() && !$item->isLink()) fcc_store_remove_tree($p); else @unlink($p);
    }
    @rmdir($path);
}
// Every Control writer takes this outer lock, including the native C6 test path.
// The original updater itself owns the inner 'lock' during a native install.
function fcc_store_exclusive($private, $callback) {
    return fcc_store_lock_file($private, 'control.lock', $callback);
}
function fcc_store_with_lock($private, $callback) {
    return fcc_store_exclusive($private, static function () use ($private, $callback) {
        return fcc_store_lock_file($private, 'lock', $callback);
    });
}
function fcc_store_lock_file($private, $name, $callback) {
    fcc_store_assert(!is_link($private),'Небезопасный каталог данных');
    $work=$private.'/.felice_updater';fcc_store_make_dir($work);
    fcc_store_assert(!is_link($work),'Небезопасная папка обновления');
    fcc_store_parents_safe($work.'/'.$name,$private);
    $lock=fopen($work.'/'.$name,'c');fcc_store_assert($lock!==false,'Не удалось открыть блокировку');
    try {
        fcc_store_assert(flock($lock, LOCK_EX|LOCK_NB),'Другое обновление уже выполняется');
        return $callback($work);
    } finally { flock($lock,LOCK_UN);fclose($lock); }
}
