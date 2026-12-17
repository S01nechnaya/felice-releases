<?php
declare(strict_types=1);
require_once __DIR__.'/config.php';

/**
 * One-shot, local transition. No database or network calls and no installer
 * from the target HUB. An immutable plan and private copies precede mutation.
 */
final class FctTransition
{
    private const MENU = 'felice_hub/menu.php';
    private const LEGACY = 'felice_hub/modules/control_center/actions/index.php';
    private const UPDATES = 'felice_hub/modules/updates/actions/index.php';
    private const TOP = 'felice_hub/modules/updates/module_top.php';
    private const SETTINGS = 'config/server.php';
    private const NEW_ROOTS = ['felice_control','felice_messengers'];
    // CRM 3.7.2 snapshot before the embedded Control plugin appeared.
    private const ORIGINAL_MENU = 'e8319f5c36a8a419b702630b1b539fc232a9984ab2d438beaff5d225ee7b65e1';
    private const PATCHED_MENU = 'f23fb3baadd570a85e26b7660378cb42bc60d7db065c20c80802d7e64ec1c5c8';
    private string $site;
    private string $plugins;
    private string $private;
    private string $work;
    private string $store;
    private string $bundle;
    private string $runtime;
    private array $payload;
    private array $assets = [];
    private array $checks = [];
    private string $step = 'Подготовка';

    public function __construct()
    {
        $this->site = dirname(__DIR__,3);
        $this->plugins = $this->site.'/plugins';
        $this->private = dirname($this->site).'/felice_private';
        $this->work = $this->private.'/.felice_updater';
        $this->store = $this->work.'/transition-'.substr(hash('sha256',$this->site),0,16);
        $this->runtime = AVAILABLE_PLUGINS;
    }

    private static function check($ok, string $message): void
    {
        if (!$ok) throw new RuntimeException($message);
    }

    private function passed(string $description): void
    {
        $this->checks[] = ['label'=>$this->step, 'detail'=>$description,'ok'=>true];
    }

    private static function digest(string $bytes): string { return hash('sha256',$bytes); }

    private static function exists(string $path): bool { return is_link($path) || file_exists($path); }

    // Reject links (also in intermediate directories) and aliases of existing files.
    private static function directory(string $path, bool $write=false): void
    {
        self::check(!is_link($path) && is_dir($path) && realpath($path)===$path && is_readable($path)
            && (!$write || is_writable($path)), 'Нужен обычный доступный каталог без ссылок'.($write ? ' с правом записи.' : '.'));
    }

    private static function read(string $path): string
    {
        self::check(!is_link($path) && is_file($path) && realpath($path)===$path && is_readable($path)
            && ($info=@stat($path)) && $info['nlink']===1 && $info['size']<=2097152,
            'Отсутствует обычный читаемый файл или обнаружена ссылка.');
        $bytes = @file_get_contents($path, false, null, 0, 2097153);
        self::check(is_string($bytes) && strlen($bytes)===$info['size'], 'Ошибка чтения файла.');
        return $bytes;
    }

    private static function php(string $bytes): void
    {
        try { @PhpToken::tokenize($bytes,TOKEN_PARSE); }
        catch (Throwable $e) { throw new RuntimeException('Обнаружен несовместимый PHP-код.'); }
    }

    private static function unpack(array $item): string
    {
        $raw = base64_decode($item['data'],true);
        self::check(is_string($raw) && self::digest($raw)===$item['sha256'], 'Повреждён файл внутри пакета.');
        return $raw;
    }

    private static function pinnedCache(): bool
    {
        return filter_var(ini_get('opcache.enable'),FILTER_VALIDATE_BOOLEAN)
            && (PHP_SAPI!=='cli' || filter_var(ini_get('opcache.enable_cli'),FILTER_VALIDATE_BOOLEAN))
            && !filter_var(ini_get('opcache.validate_timestamps'),FILTER_VALIDATE_BOOLEAN);
    }

    private static function cacheCheck(array $paths): void
    {
        if (!self::pinnedCache()) return;
        // Only on a confirmed POST. Verify the API is usable before activating any files.
        foreach ($paths as $path) {
            self::check(function_exists('opcache_invalidate') && @opcache_invalidate($path,true),
                'PHP не разрешил обновить кеш старых файлов. Переход не начат.');
        }
    }

    private function environment(): void
    {
        $this->step = 'Среда CRM';
        self::check(PHP_VERSION_ID>=80000 && class_exists('PhpToken',false), 'Нужен PHP 8 с расширением tokenizer.');
        self::check(!self::pinnedCache() || function_exists('opcache_invalidate'),
            'Включён постоянный кеш OPcache без доступа к его обновлению.');
        self::directory($this->site);
        self::directory($this->plugins,true);
        self::directory($this->plugins.'/felice_transition/classes');
        self::directory($this->site.'/config',true);
        self::directory($this->private,true);
        $doc = realpath($_SERVER['DOCUMENT_ROOT'] ?? '') ?: $this->site;
        self::check(!str_starts_with($this->private.'/',rtrim($doc,'/').'/'),
            'Резервная копия должна находиться вне публичного каталога сайта.');
        foreach ([$this->work,$this->store] as $dir) {
            if (self::exists($dir)) self::directory($dir,true);
        }
        foreach (['control.lock','lock'] as $name) {
            $lock = $this->work.'/'.$name;
            if (self::exists($lock)) {
                self::read($lock);
                self::check(is_writable($lock), 'Не удаётся получить блокировку обновлений.');
            }
        }
        $this->passed('PHP '.PHP_VERSION.' · Настройки, плагины и закрытое хранилище доступны.');
        $this->step = 'Состав переходного пакета';
        $file = __DIR__.'/payload.php';
        // Read as inert bytes. Never execute the PHP wrapper or payload on the target.
        $wrapper = self::read($file);
        $this->bundle = self::digest($wrapper);
        $prefix = "<?php\nreturn json_decode(base64_decode('";
        $suffix = "', true), true, 64, JSON_THROW_ON_ERROR);\n";
        self::check(str_starts_with($wrapper,$prefix) && str_ends_with($wrapper,$suffix),
            'Повреждена оболочка пакета. Используйте исходный ZIP.');
        $data = base64_decode(substr($wrapper,strlen($prefix),-strlen($suffix)),true);
        self::check(is_string($data) && is_array($decoded=json_decode($data,true,64)), 'Повреждено описание пакета.');
        $this->payload = $decoded;
        self::check(($this->payload['schema'] ?? '')==='felice.transition.v1'
            && count($this->payload['files'])===17 && count($this->payload['before'])===6,
            'Состав пакета не соответствует версии мастера.');
        foreach ($this->payload['files'] as $path=>$spec) {
            self::check(preg_match('~\Afelice_(control|messengers)/(?:[a-z0-9_]+/)*[a-z0-9_]+\.(php|json)\z~D',$path)
                && $path!=='felice_control/classes/c6.php','Недопустимый путь в пакете.');
            $raw = self::unpack($spec);
            if (str_ends_with($path,'.php')) self::php($raw);
            else self::check(is_array(json_decode($raw,true)), 'Недопустимый файл описания модуля.');
            $this->assets[$path]=$raw;
        }
        foreach (self::NEW_ROOTS as $name) {
            $manifest = json_decode($this->assets[$name.'/module_manifest.json'] ?? '',true);
            self::check(($manifest['module'] ?? null)===substr($name,7) && isset($this->assets[$name.'/menu.php']),
                'Описание нового плагина не соответствует папке.');
        }
        $this->passed('Проверены файлы Контрол-центра и Мессенджеров. Пакетов обновления ХАБа нет.');
    }

    private static function meta(string $path): array
    {
        $info = @stat($path);
        self::check($info!==false, 'Не удалось прочитать права файла.');
        return [$info['mode'] & 0777,$info['uid'],$info['gid']];
    }

    private function checkDevice(string $parent): void
    {
        self::directory($parent,true);
        $root = self::exists($this->store) ? $this->store : (self::exists($this->work) ? $this->work : $this->private);
        self::check(stat($parent)['dev']===stat($root)['dev'],
            'Для безопасного переключения файлы и закрытая копия должны быть на одном разделе диска.');
    }

    private function profile(bool $early): array
    {
        $rules = $this->payload['before'];
        if ($early) {
            // No Control files may be present in this earlier layout.
            foreach (['felice_hub/classes/control_v0975.php','felice_hub/modules/control_center'] as $path) {
                self::check(!self::exists($this->plugins.'/'.$path), 'Обнаружена неполная старая установка центра.');
            }
            $rules = [self::MENU=>[self::ORIGINAL_MENU],self::TOP=>[$rules[self::TOP][1]],self::UPDATES=>[$rules[self::UPDATES][1]]];
        }
        return $rules;
    }

    private function original(bool $early, ?string $backup): array
    {
        $this->step = 'Исходные файлы ХАБа';
        $rules = $this->profile($early);
        $original = [];
        foreach ($rules as $name=>$accepted) {
            self::check(preg_match('~\Afelice_hub/(?:[a-z0-9_]+/)*[a-z0-9_]+\.php\z~D',$name), 'Недопустимый путь ХАБа.');
            $path = 'plugins/'.$name;
            $this->step = 'Проверка '.$name;
            $raw = self::read(($backup ?? $this->site).'/'.$path);
            self::check(in_array(self::digest($raw),$accepted,true), 'Эта версия отличается от проверенной. Файлы не заменены.');
            $original[$path] = $raw;
        }
        $this->step = 'Исходные файлы ХАБа';
        $this->passed($early ? 'Ранний вариант с разделом «Обновления».' : 'Сверены шесть файлов меню и встроенного центра.');
        $this->step = 'Регистрация плагинов';
        $original[self::SETTINGS] = self::read(($backup ?? $this->site).'/'.self::SETTINGS);
        return $original;
    }

    private function replacements(array $original, string $runtime, bool $early): array
    {
        $settings = fct_configure($original[self::SETTINGS],$runtime);
        $this->passed('Список действующих плагинов сохранён. Различаются только две новые записи.');
        $this->step = 'Совместимость меню и адресов';
        $old = $original['plugins/'.self::MENU];
        $condition = <<<'GUARD'
defined('AVAILABLE_PLUGINS') && is_string(AVAILABLE_PLUGINS)
    && in_array('felice_control', explode(',', AVAILABLE_PLUGINS), true)
    && is_file(dirname(__DIR__) . '/felice_control/modules/control_center/actions/index.php')
GUARD;
        $menu = str_replace('    if($admin)$sub[]=', '    if($admin && !('.$condition.'))$sub[]=', $old, $matches);
        self::check($matches===($early ? 1 : 2), 'Неизвестный формат меню.');
        // Settings are activated only after both complete plugin trees are in place.
        $after = [self::SETTINGS=>$settings];
        foreach ([self::TOP,self::UPDATES,self::LEGACY,self::MENU] as $path) {
            if ($early && $path===self::LEGACY) continue;
            $raw = $path===self::MENU ? $menu : self::unpack($this->payload['replacements'][$path]);
            $expected = $early && $path===self::MENU ? self::PATCHED_MENU : $this->payload['after'][$path];
            self::check(self::digest($raw)===$expected, 'Не совпадает контрольная сумма маршрута.');
            self::php($raw);
            $after['plugins/'.$path] = $raw;
        }
        $this->passed('Проверены перенаправления из ХАБа в новый центр.');
        return $after;
    }

    private function checkAssets(string $root, string $name): void
    {
        self::directory($root.'/'.$name);
        $expected = [];
        foreach ($this->assets as $path=>$bytes) {
            if (!str_starts_with($path,$name.'/')) continue;
            self::check(self::read($root.'/'.$path)===$bytes, 'В новом модуле есть изменения. Автоматический возврат остановлен.');
            for ($part=$path; $part!==$name; $part=dirname($part)) $expected[$part]=true;
        }
        $items = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($root.'/'.$name,FilesystemIterator::SKIP_DOTS),
            RecursiveIteratorIterator::SELF_FIRST);
        foreach ($items as $item) {
            $relative = substr($item->getPathname(),strlen($root)+1);
            self::check(!$item->isLink() && isset($expected[$relative]), 'В новом модуле появились дополнительные файлы. Нужна сверка.');
        }
    }

    private function state(): ?array
    {
        $path=$this->store.'/state.json';
        if (!self::exists($path)) return null;
        $row = json_decode(self::read($path),true);
        self::check(is_array($row) && is_string($row['id'] ?? null)
            && preg_match('~\A[0-9]{8}-[0-9]{6}-[a-f0-9]{16}\z~D',$row['id'])
            && in_array($row['stage'] ?? null,['prepared','applied','restoring','restored'],true)
            && ($row['bundle'] ?? '')===$this->bundle && is_bool($row['early'] ?? null)
            && is_string($row['runtime'] ?? null), 'Журнал перехода относится к другому пакету или повреждён.');
        return $row;
    }

    private function validate(array $original, array $after, array $row, bool $runtime=true): array
    {
        $this->step = 'Целостность настроек и файлов';
        $stage = $row['stage'];
        $fingerprint = [];
        foreach ($original as $rel=>$old) {
            $actual = self::read($this->site.'/'.$rel);
            $new = $after[$rel] ?? $old;
            $meta = self::meta($this->site.'/'.$rel);
            self::check(($row['old'][$rel] ?? '')===self::digest($old) && ($row['meta'][$rel] ?? [])===$meta,
                'Изменилась резервная копия, владелец или права файла. Автоматический возврат остановлен.');
            self::check(match ($stage) {
                'applied' => $actual===$new,
                'restored' => $actual===$old,
                default => $actual===$new || $actual===$old,
            }, 'Файл '.$rel.' изменён отдельно. Перезапись остановлена.');
            $fingerprint[$rel] = self::digest($actual);
            if (isset($after[$rel])) $this->checkDevice(dirname($this->site.'/'.$rel));
            if ($runtime && $rel===self::SETTINGS) {
                $active = $actual===$old ? $row['runtime'] : rtrim($row['runtime'],',').',felice_control,felice_messengers';
                self::check($active===$this->runtime, 'Загруженные настройки отличаются от файла. Сбросьте кеш PHP и откройте мастер заново.');
            }
        }
        $this->checkDevice($this->plugins);
        foreach (self::NEW_ROOTS as $name) {
            $present = self::exists($this->plugins.'/'.$name);
            self::check($present ? $stage!=='restored' : $stage!=='applied', 'Папка '.$name.' уже занята или перемещена.');
            if ($present) $this->checkAssets($this->plugins,$name);
            $fingerprint[$name] = $present;
        }
        $this->passed('Проверены настройки, права, папки плагинов и расположение резервной копии.');
        return $fingerprint;
    }

    private function plan(bool $retry=false): array
    {
        clearstatcache(true);
        $this->checks = [];
        $this->assets = [];
        $this->environment();
        $this->step = 'Журнал перехода';
        $state = $this->state();
        $fresh = $state===null || ($state['stage']==='restored' && $retry);
        if ($fresh) {
            $early = self::digest(self::read($this->plugins.'/'.self::MENU))===self::ORIGINAL_MENU;
            $original = $this->original($early,null);
            $row = ['stage'=>'restored', 'runtime'=>$this->runtime, 'bundle'=>$this->bundle, 'early'=>$early];
            foreach ($original as $rel=>$bytes) {
                $row['old'][$rel]=self::digest($bytes);
                $row['meta'][$rel]=self::meta($this->site.'/'.$rel);
            }
        } else {
            $row = $state;
            $original = $this->original($row['early'],$this->store.'/'.$row['id'].'/original');
        }
        $after = $this->replacements($original,$row['runtime'],$row['early']);
        $fingerprint = $this->validate($original,$after,$row);
        $status = $fresh ? 'ready' : (in_array($row['stage'],['prepared','restoring'],true) ? 'interrupted' : $row['stage']);
        $seal = self::digest(serialize([$this->site,$row,$status,$state['id'] ?? '',$fingerprint]));
        return compact('row','original','after','status','seal');
    }

    public function preview(bool $retry=false): array
    {
        $backup = null;
        $seal = '';
        try {
            $plan = $this->plan($retry);
            $status = $plan['status'];
            $backup = $plan['row']['id'] ?? null;
            $seal = $plan['seal'];
            $message = match ($status) {
                'ready' => 'Проверка завершена. Рабочие файлы ещё не менялись.',
                'applied' => 'Прежние ссылки на обновления теперь ведут в новый центр.',
                'interrupted' => 'Обнаружена незавершённая операция. Сначала восстановите прежнюю структуру.',
                'restored' => 'Настройки и файлы совпадают с исходными.',
            };
        } catch (Throwable $e) {
            $status='blocked';
            $message = self::explain($e);
            $this->checks[]=['label'=>$this->step,'detail'=>$message,'ok'=>false];
        }
        return compact('status','message','backup','seal') + ['checks'=>$this->checks,'others'=>$this->others()];
    }

    public static function explain(Throwable $e): string
    {
        return get_class($e)===RuntimeException::class ? $e->getMessage() : 'Проверка не завершена. Проверьте состав пакета и права файлов.';
    }

    private function others(): int
    {
        $count = 0;
        if (!is_dir($this->plugins) || is_link($this->plugins)) return 0;
        foreach (@scandir($this->plugins) ?: [] as $name) {
            if (!preg_match('~\A[A-Za-z0-9_][A-Za-z0-9_-]*\z~D',$name) || in_array($name,
                ['felice_hub','felice_mail','felice_finance','felice_catalog','felice_control','felice_messengers','felice_transition'],true)) continue;
            $path=$this->plugins.'/'.$name;
            if (is_link($path) || !is_dir($path)) continue;
            foreach (['modules','includes','menu.php','application_top.php','bootstrap.php','module_manifest.json','plugin.php','plugin.json'] as $marker) {
                if (!is_link($path.'/'.$marker) && file_exists($path.'/'.$marker)) { ++$count; break; }
            }
        }
        return $count;
    }

    private static function mkdir(string $path, int $mode=0700): void
    {
        if (!self::exists($path)) {
            self::check(@mkdir($path,$mode) && @chmod($path,$mode), 'Не удалось создать каталог перехода.');
        }
        self::directory($path,true);
    }

    private function locked(callable $fn): void
    {
        $handles=[];
        try {
            self::mkdir($this->work);
            // Same order as the standalone center. The old updater holds the inner lock.
            foreach (['control.lock','lock'] as $name) {
                $path=$this->work.'/'.$name;
                if (self::exists($path)) self::read($path);
                $h=@fopen($path,'c');
                self::check($h!==false,'Не удалось открыть блокировку обновлений.');
                $handles[]=$h;
                self::check(flock($h,LOCK_EX|LOCK_NB), 'Уже идёт обновление. Повторите проверку позже.');
                $opened=fstat($h);
                $current=@lstat($path);
                self::check($current && $opened && $opened['ino']===$current['ino'] && $opened['dev']===$current['dev']
                    && $opened['nlink']===1 && !is_link($path),'Файл блокировки был заменён.');
            }
            self::mkdir($this->store);
            self::check((fileperms($this->store)&0077)===0,'Закройте общий доступ к каталогу резервных копий.');
            $fn();
        } finally {
            foreach (array_reverse($handles) as $h) { flock($h,LOCK_UN); fclose($h); }
        }
    }

    /** Create fresh files in the private area. Never use temporary public PHP/config paths. */
    private static function put(string $path, string $bytes, int $mode=0600): void
    {
        $h=@fopen($path,'xb');
        self::check($h!==false,'Не удалось создать закрытый файл перехода.');
        try {
            self::check(@chmod($path,$mode) && @fwrite($h,$bytes)===strlen($bytes) && @fflush($h)
                && (!function_exists('fsync') || @fsync($h)), 'Проверьте свободное место и права на запись.');
        } finally { fclose($h); }
        self::check(self::read($path)===$bytes, 'Не прошла контрольная сверка записи.');
    }

    private static function putTree(string $root, string $rel, string $bytes, bool $public): void
    {
        $parts=explode('/',$rel);
        $name=array_pop($parts);
        foreach ($parts as $part) {
            $root.='/'.$part;
            self::mkdir($root,$public ? 0755 : 0700);
        }
        self::put($root.'/'.$name,$bytes,$public ? 0644 : 0600);
    }

    private function save(array $row): void
    {
        $path=$this->store.'/state.json';
        $temp=$this->store.'/journal-'.bin2hex(random_bytes(12));
        self::put($temp,json_encode($row,JSON_THROW_ON_ERROR|JSON_UNESCAPED_SLASHES));
        self::check(@rename($temp,$path),'Не удалось зафиксировать состояние перехода.');
    }

    private static function stageFile(string $path, string $bytes, array $meta): void
    {
        self::put($path,$bytes);
        [$mode,$uid,$gid]=$meta;
        $actual=self::meta($path);
        if ($actual[1]!==$uid) self::check(function_exists('chown') && @chown($path,$uid),'Невозможно сохранить владельца файла.');
        if ($actual[2]!==$gid) self::check(function_exists('chgrp') && @chgrp($path,$gid),'Невозможно сохранить группу файла.');
        self::check(@chmod($path,$mode),'Не удалось сохранить права.');
        clearstatcache(true,$path);
        self::check(self::meta($path)===$meta && self::read($path)===$bytes,'Невозможно воспроизвести права или содержимое файла.');
    }

    private function swap(string $rel, string $expected, string $source, string $new, array $meta): void
    {
        $path=$this->site.'/'.$rel;
        clearstatcache(true);
        self::check(self::read($source)===$new && self::meta($source)===$meta && self::read($path)===$expected
            && self::meta($path)===$meta,'Файл изменился после проверки. Перезапись остановлена.');
        self::check(@rename($source,$path),'Не удалось переключить файл '.$rel.'.');
        if (function_exists('opcache_invalidate')) @opcache_invalidate($path,true);
        clearstatcache(true);
        self::check(self::read($path)===$new && self::meta($path)===$meta,'Изменённый файл не прошёл сверку.');
    }

    private function apply(array $plan): void
    {
        $row=$plan['row'];
        $original=$plan['original'];
        $after=$plan['after'];
        $id=gmdate('Ymd-His').'-'.bin2hex(random_bytes(8));
        $base=$this->store.'/'.$id;
        self::check(!self::exists($base),'Папка резервной копии уже существует.');
        self::mkdir($base);
        self::mkdir($base.'/original');
        self::mkdir($base.'/new');
        foreach ($original as $rel=>$bytes) self::putTree($base.'/original',$rel,$bytes,false);
        foreach ($this->assets as $rel=>$bytes) self::putTree($base.'/new',$rel,$bytes,true);
        foreach (self::NEW_ROOTS as $name) $this->checkAssets($base.'/new',$name);
        foreach ($after as $rel=>$new) {
            self::stageFile($base.'/next-'.self::digest($rel),$new,$row['meta'][$rel]);
        }
        $row['id']=$id;
        // Final preflight includes backup bytes and all before images while holding both locks.
        self::check($original===$this->original($row['early'],$base.'/original'),'Ошибка проверки закрытой копии.');
        $this->validate($original,$after,$row);
        self::cacheCheck(array_map(fn($rel)=>$this->site.'/'.$rel,array_keys($after)));
        $row['stage']='prepared';
        $this->save($row);
        try {
            foreach (self::NEW_ROOTS as $name) {
                $target=$this->plugins.'/'.$name;
                self::check(!self::exists($target) && @rename($base.'/new/'.$name,$target),
                    'Не удалось подключить каталог '.$name.'.');
                $this->checkAssets($this->plugins,$name);
            }
            foreach ($after as $rel=>$new) {
                $this->swap($rel,$original[$rel],$base.'/next-'.self::digest($rel),$new,$row['meta'][$rel]);
            }
            self::cacheCheck(array_map(fn($rel)=>$this->site.'/'.$rel,array_keys($after)));
            $row['stage']='applied';
            $this->validate($original,$after,$row,false);
            $this->save($row);
        } catch (Throwable $e) {
            try {
                $row['stage']='prepared';
                $this->restore($row);
            } catch (Throwable $recovery) {
                throw new RuntimeException('Переход прерван. Копия '.$id.' сохранена. Повторите проверку для восстановления. '.self::explain($recovery));
            }
            throw new RuntimeException('Прежняя структура автоматически восстановлена. '.self::explain($e));
        }
    }

    /** Recover only known old/new states, including after a stopped PHP process. */
    private function restore(array $row): void
    {
        $base=$this->store.'/'.$row['id'];
        $original=$this->original($row['early'],$base.'/original');
        $after=$this->replacements($original,$row['runtime'],$row['early']);
        $this->validate($original,$after,$row,false);
        $undo=$base.'/return-'.bin2hex(random_bytes(8));
        self::mkdir($undo);
        $pending=[];
        foreach (array_reverse($after,true) as $rel=>$new) {
            if (self::read($this->site.'/'.$rel)===$original[$rel]) continue;
            $target=$undo.'/old-'.self::digest($rel);
            self::stageFile($target,$original[$rel],$row['meta'][$rel]);
            $pending[$rel]=$target;
        }
        if ($row['stage']==='applied') {
            self::cacheCheck(array_map(fn($rel)=>$this->site.'/'.$rel,array_keys($pending)));
        }
        $row['stage']='restoring';
        $this->save($row);
        foreach ($pending as $rel=>$source) {
            $this->swap($rel,$after[$rel],$source,$original[$rel],$row['meta'][$rel]);
        }
        // Move the verified new plugin trees out of the web root. No recursive deletion.
        foreach (array_reverse(self::NEW_ROOTS) as $name) {
            $target=$this->plugins.'/'.$name;
            if (!self::exists($target)) continue;
            $this->checkAssets($this->plugins,$name);
            self::check(@rename($target,$undo.'/'.$name),'Не удалось вернуть папку '.$name.' в закрытое хранилище.');
            foreach ($this->assets as $rel=>$unused) {
                if (str_starts_with($rel,$name.'/') && str_ends_with($rel,'.php') && function_exists('opcache_invalidate')) {
                    @opcache_invalidate($this->plugins.'/'.$rel,true);
                }
            }
        }
        clearstatcache(true);
        $row['stage']='restored';
        $this->validate($original,$after,$row,false);
        $this->save($row);
    }

    public function execute(string $operation, string $seal, bool $retry=false): void
    {
        self::check($seal!=='' && in_array($operation,['apply','restore'],true),'Нужна новая проверка.');
        $this->environment();
        $this->locked(function () use ($operation,$seal,$retry) {
            $plan=$this->plan($retry);
            self::check(hash_equals($plan['seal'],$seal),'Состояние изменилось. Повторите проверку.');
            if ($operation==='apply') {
                self::check($plan['status']==='ready','Эта установка не готова к переходу.');
                $this->apply($plan);
            } else {
                self::check(in_array($plan['status'],['interrupted','applied'],true),'Нет активной точки возврата.');
                $this->restore($plan['row']);
            }
        });
    }
}
