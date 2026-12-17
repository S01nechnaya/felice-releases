<?php
if (!isset($fccCurrent, $fccState) || !fcc_admin($app_user ?? null)) { http_response_code(403); exit; }
$fccEsc = static fn($value) => htmlspecialchars((string)$value, ENT_QUOTES|ENT_SUBSTITUTE, 'UTF-8');
$fccFields = static function (string $operation) use ($fccKey,$fccState,$fccEsc) {
    foreach (['channel'=>$fccKey, 'csrf'=>$fccState['csrf'], 'operation'=>$operation] as $name=>$value) {
        echo '<input type="hidden" name="'.$name.'" value="'.$fccEsc($value).'">';
    }
};
$fccStatus = static function ($row) use ($fccOthers) {
    if (!$row['plugin']) return 'Найдено папок — '.count($fccOthers);
    if (!$row['installed']) return 'Не обнаружен';
    if (!fcc_enabled($row['plugin'])) return 'Отключён в CRM';
    return $row['version'] ?? 'Включён в CRM';
};
$fccOpen = $fccCurrent['installed'] && $fccCurrent['plugin'] && fcc_enabled($fccCurrent['plugin']);
?>
<style>
.fcc{--ink:#172e42;--muted:#536979;--line:#dce5eb;--sea:#096d65;--pale:#eaf7f4;max-width:1180px;margin:18px auto;color:var(--ink);font:14px/1.5 system-ui,sans-serif;overflow-wrap:anywhere}
.fcc *{box-sizing:border-box;min-width:0}
.fcc a{color:var(--sea);font-weight:600;text-decoration:none}
.fcc a:hover,.fcc summary:hover{text-decoration:underline}
.fcc a:focus-visible,.fcc button:focus-visible,.fcc summary:focus-visible{outline:3px solid #d48721;outline-offset:3px}
.fcc header,.fcc .fc-row,.fcc .fc-heading,.fcc form{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.fcc header,.fcc .fc-row,.fcc .fc-heading{justify-content:space-between}
.fcc header{padding:18px 24px;color:white;background:#163447;border-radius:12px 12px 0 0}
.fcc header b{font-size:21px;letter-spacing:-.4px}.fcc header span,.fcc header a{color:#bbdfdb;font-size:13px}
.fcc .fc-layout{display:grid;grid-template-columns:220px minmax(0,1fr);border:1px solid var(--line);border-radius:0 0 12px 12px;overflow:hidden;background:white}
.fcc nav{padding:16px 10px;background:#f4f8fa;border-right:1px solid var(--line)}
.fcc nav a{display:block;color:var(--ink);padding:11px 14px;border:1px solid transparent;border-radius:8px;margin-bottom:4px}
.fcc nav a[aria-current],.fcc nav a:hover{background:white;border-color:#bdd9d4;color:var(--sea);text-decoration:none}
.fcc nav a[aria-current]{box-shadow:inset 3px 0 var(--sea)}
.fcc small,.fcc .fc-muted{display:block;color:var(--muted);font-size:13px;font-weight:400}
.fcc .fc-main{padding:24px 28px}.fcc h2,.fcc h3,.fcc p,.fcc form{margin:0}
.fcc h2{color:var(--ink);font-size:26px;font-weight:650;line-height:1.25}
.fcc h3{color:var(--ink);font-size:16px;font-weight:650;margin-bottom:6px}
.fcc section,.fcc details.fc-area{display:block;padding:18px 0;border-top:1px solid var(--line)}
.fcc .fc-heading{padding-bottom:20px}.fcc .fc-heading small{margin-top:5px}
.fcc .fc-btn{display:inline-flex;justify-content:center;align-items:center;min-height:38px;border:1px solid #b5c8cd;padding:8px 14px;border-radius:7px;color:var(--ink);background:white;cursor:pointer;font:600 14px system-ui}
.fcc .fc-btn:hover{background:#edf5f5;text-decoration:none}.fcc .fc-primary{background:var(--sea);color:white;border-color:var(--sea)}
.fcc .fc-primary:hover{background:#07524c}.fcc .fc-danger{color:#963f27;border-color:#e4bfb1}
.fcc .fc-ok,.fcc .fc-error,.fcc .fc-package{padding:14px 16px;margin-bottom:16px;border-radius:7px;background:var(--pale);color:#075852}
.fcc .fc-error{background:#fff1ea;color:#903914}.fcc .fc-package{background:#f4f8fa;color:var(--ink);margin:14px 0 0}
.fcc summary{display:list-item;cursor:pointer;color:var(--sea);font-weight:600}
.fcc .fc-settings{margin-top:12px;font-size:13px}.fcc details>form,.fcc .fc-package form,.fcc details>p{margin-top:12px}
.fcc label{font-weight:400;margin:0}.fcc input[type=url]{flex:1 1 270px;width:100%;border:1px solid #bdcdd5;border-radius:6px;padding:8px;font:inherit}
.fcc .fc-record{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr) minmax(0,1fr);gap:10px;padding:11px 0;border-bottom:1px solid #e6edf0}
.fcc .fc-record:last-child{border:0}.fcc .fc-record>div:last-child{text-align:right}
.fcc .fc-record .fc-all{grid-column:1/-1;text-align:left;font-size:13px}
.fcc .fc-list{margin-top:8px;max-height:355px;overflow:auto;padding-right:6px}
.fcc .fc-code{font:12px/1.6 ui-monospace,monospace;overflow-wrap:anywhere;color:var(--muted)}
.fcc .fc-signals{display:flex;gap:12px;flex-wrap:wrap;margin-top:12px}
@media(max-width:760px){.fcc .fc-layout{grid-template-columns:1fr}.fcc nav{display:grid;grid-template-columns:1fr 1fr;border:0;gap:3px;padding:9px}.fcc nav a{margin:0;padding:7px}.fcc .fc-main,.fcc header{padding:16px}.fcc h2{font-size:23px}.fcc .fc-record{grid-template-columns:1fr 1fr}.fcc .fc-record>div:last-child{grid-column:1/-1;text-align:left}.fcc .fc-row,.fcc .fc-heading{align-items:flex-start}.fcc header{gap:4px}}
</style>
<div class="fcc">
<header>
    <div><a href="<?=$fccEsc(url_for(FCC_ROUTE))?>" style="color:white;font-size:21px"><b>FELICE Control</b></a> &nbsp; <span><?=$fccEsc(FCC_VERSION)?></span></div>
    <a rel="noopener noreferrer" target="_blank" href="https://github.com/S01nechnaya/felice-releases">Версии на GitHub</a>
</header>
<div class="fc-layout">
<nav aria-label="Модули CRM">
    <?php foreach ($fccModules as $fccSlug=>$fccItem): ?>
    <a href="<?=$fccEsc(url_for(FCC_ROUTE,'section='.$fccSlug))?>" <?=$fccSlug === $fccKey ? 'aria-current="page"' : ''?>>
        <?=$fccEsc($fccItem['label'])?><small><?=$fccEsc($fccStatus($fccItem))?></small>
    </a>
    <?php endforeach; ?>
</nav>
<div class="fc-main">
    <div class="fc-heading">
        <div>
            <h2><?=$fccEsc($fccCurrent['label'])?></h2>
            <?php if ($fccKey === 'overview'): ?>
            <small>Выберите раздел для управления версиями и перехода к работе.</small>
            <?php elseif ($fccKey !== 'other'): ?>
            <small><?=$fccEsc($fccCurrent['plugin'])?> · <?=$fccEsc($fccStatus($fccCurrent))?></small>
            <?php endif; ?>
        </div>
        <?php if ($fccOpen): ?>
        <a class="fc-btn" href="<?=$fccEsc(url_for($fccCurrent['route'],$fccCurrent['params']))?>">Открыть модуль →</a>
        <?php endif; ?>
    </div>
    <?php if ($fccFlash): ?>
    <div role="status" class="fc-<?=$fccEsc($fccFlash[0])?>"><?=$fccEsc($fccFlash[1])?></div>
    <?php endif; ?>
    <?php if ($fccKey === 'overview'): ?>
    <section>
        <?php foreach ($fccModules as $fccSlug=>$fccRow):
            $fccCount = count(fcc_history($fccSlug)); ?>
            <div class="fc-record">
                <div><a href="<?=$fccEsc(url_for(FCC_ROUTE,'section='.$fccSlug))?>"><?=$fccEsc($fccRow['label'])?> →</a>
                    <small><?=$fccEsc($fccStatus($fccRow))?></small>
                </div>
                <div><?=$fccCount ? 'Архивов — '.$fccCount : ($fccSlug === 'other' ? 'Проверка состава' : 'Канал не опубликован')?></div>
                <div><?php if ($fccRow['installed'] && $fccRow['plugin'] && fcc_enabled($fccRow['plugin'])): ?>
                    <a href="<?=$fccEsc(url_for($fccRow['route']))?>">Открыть модуль</a>
                <?php endif; ?></div>
            </div>
        <?php endforeach; ?>
    </section>
    <?php elseif ($fccKey === 'other'): ?>
    <section>
        <h3>Плагины, найденные в CRM</h3>
        <p class="fc-muted">Статус определён по списку включённых плагинов CRM. Здесь могут быть резервные копии. Для обновления каждого плагина нужен проверенный канал GitHub.</p>
        <?php if (!$fccOthers): ?><p>Дополнительные плагины не найдены.</p><?php endif; ?>
        <?php foreach ($fccOthers as $fccExtra):
            $fccName = $fccExtra['plugin'];
            [$fccTitle,$fccDest] = fcc_extra_info($fccName); ?>
            <div class="fc-record">
                <div><b><?=$fccEsc($fccTitle)?></b><?php if ($fccTitle !== $fccName): ?><small><?=$fccEsc($fccName)?></small><?php endif; ?></div>
                <div><?=$fccEsc($fccExtra['version'] ?? 'Версия неизвестна')?></div>
                <div><?=fcc_enabled($fccName) ? 'Включён' : 'Не включён'?>
                    <?php if ($fccDest): ?><a href="<?=$fccEsc(url_for($fccDest))?>">Открыть →</a><?php endif; ?>
                </div>
            </div>
        <?php endforeach; ?>
    </section>
    <?php else: ?>
    <section>
        <div class="fc-row">
            <div>
                <h3>Обновления из GitHub</h3>
                <p class="fc-muted"><?php if (!$fccReady): ?>Хранилище недоступно.<?php elseif (!$fccFeed): ?>Канал обновлений не настроен.<?php elseif (!$fccOpen): ?>Для обновления нужен включённый модуль.<?php else: ?>Проверка загрузит пакет без установки.<?php endif; ?></p>
            </div>
            <?php if ($fccReady && $fccFeed && $fccOpen): ?>
            <form action="<?=$fccEsc($fccURL)?>" method="post"><?php $fccFields('check'); ?><button class="fc-btn fc-primary">Проверить обновления</button></form>
            <?php endif; ?>
        </div>
        <?php if ($fccReady): ?>
        <details class="fc-settings">
            <summary>Источник обновлений</summary>
            <form action="<?=$fccEsc($fccURL)?>" method="post">
                <?php $fccFields('save_feed'); ?>
                <input type="url" aria-label="Ссылка на список версий JSON" name="feed" maxlength="1024" value="<?=$fccEsc($fccFeed)?>" placeholder="Адрес JSON в репозитории FELICE">
                <button class="fc-btn">Сохранить</button>
            </form>
            <small>Пустое поле вернёт исходную настройку этого модуля.</small>
        </details>
        <?php endif; ?>
        <?php if ($fccCandidate && $fccReady): ?>
        <div class="fc-package">
            <h3>Подготовлена версия <?=$fccEsc($fccCandidate['release'])?></h3>
            <p>Исходная версия <?=$fccEsc($fccCandidate['base'])?> · Файлов в пакете — <?=(int)$fccCandidate['count']?></p>
            <p class="fc-code">SHA-256 <?=$fccEsc($fccCandidate['sha256'])?></p>
            <?php if ($fccOpen && $fccCandidate['at'] > time()-3600 && $fccFeed === $fccCandidate['feed']): ?>
            <form action="<?=$fccEsc($fccURL)?>" method="post">
                <?php $fccFields('install'); ?>
                <input type="hidden" name="candidate" value="<?=$fccEsc($fccCandidate['id'])?>">
                <label><input type="checkbox" required name="confirm" value="yes"> Подтверждаю установку версии <?=$fccEsc($fccCandidate['release'])?></label>
                <button class="fc-btn fc-primary">Установить</button>
            </form>
            <?php else: ?><p>Для установки повторите проверку.</p><?php endif; ?>
            <form action="<?=$fccEsc($fccURL)?>" method="post">
                <?php $fccFields('cancel'); ?>
                <input type="hidden" name="candidate" value="<?=$fccEsc($fccCandidate['id'])?>">
                <button class="fc-btn">Отменить подготовку</button>
            </form>
        </div>
        <?php endif; ?>
    </section>
    <section>
        <h3>Откат файлов модуля</h3>
        <?php if ($fccLast && $fccReady): ?>
        <details>
            <summary>Вернуться к состоянию до установки <?=$fccEsc($fccLast['release'])?></summary>
            <p>Перед возвратом проверяются файлы модуля и локальная копия. Данные в БД остаются без изменений.</p>
            <form action="<?=$fccEsc($fccURL)?>" method="post">
                <?php $fccFields('rollback'); ?>
                <input type="hidden" name="receipt" value="<?=$fccEsc($fccLast['id'])?>">
                <label><input type="checkbox" required name="confirm" value="yes"> Подтверждаю возврат файлов</label>
                <button class="fc-btn fc-danger">Выполнить откат</button>
            </form>
        </details>
        <?php else: ?><p class="fc-muted">Нет доступной точки отката для этого модуля.</p><?php endif; ?>
    </section>
    <section>
        <h3>История версий · <?=count($fccRows)?></h3>
        <p class="fc-muted"><?=$fccRows ? 'Снимок архивов GitHub на момент сборки центра. Для отката нужна локальная резервная копия.' : 'В этом разделе пока нет архивов GitHub.'?></p>
        <?php if ($fccRows): ?>
        <div class="fc-list" tabindex="0" aria-label="Архивы GitHub">
            <?php foreach ($fccRows as $fccRow): ?>
            <div class="fc-record">
                <div><b><?=$fccEsc($fccRow['release'])?></b>
                    <small class="fc-code"><?=$fccEsc(substr($fccRow['sha256'],0,12))?></small></div>
                <div><small>С версии <?=$fccEsc($fccRow['base_release'])?></small></div>
                <div><details><summary>Архив и SHA-256</summary>
                    <a target="_blank" rel="noopener noreferrer" href="<?=$fccEsc($fccRow['url'])?>"><?=$fccEsc($fccRow['archive'])?></a>
                    <p class="fc-code"><?=$fccEsc($fccRow['sha256'])?></p>
                </details></div>
            </div>
            <?php endforeach; ?>
        </div>
        <?php endif; ?>
    </section>
    <?php endif; ?>
    <section>
        <?php if ($fccHealth): ?>
        <h3>Диагностика сервера</h3>
        <div class="fc-signals">
            <div>PHP <?=$fccEsc($fccHealth['php_version'])?></div>
            <div>Доступно памяти · <?=$fccEsc(isset($fccHealth['memory_mb']['MemAvailable']) ? $fccHealth['memory_mb']['MemAvailable'].' МБ' : 'нет данных')?></div>
            <div>Соединений с БД · <?=$fccEsc($fccHealth['database']['global']['Threads_connected'] ?? 'нет данных')?></div>
        </div>
        <details class="fc-settings"><summary>Подробные показатели</summary>
            <p class="fc-code"><?=$fccEsc(json_encode($fccHealth, JSON_UNESCAPED_SLASHES|JSON_UNESCAPED_UNICODE))?></p>
        </details>
        <a href="<?=$fccEsc($fccURL)?>">Скрыть диагностику</a>
        <?php else: ?>
        <a href="<?=$fccEsc(url_for(FCC_ROUTE,'section='.$fccKey.'&diagnostics=1'))?>">Диагностика сервера</a>
        <?php endif; ?>
    </section>
</div>
</div>
</div>
