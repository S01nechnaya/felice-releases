<?php
if (!isset($fctPage) || !is_array($fctPage)) {
    http_response_code(403);
    exit;
}
$fctEscape = static fn($value) => htmlspecialchars((string)$value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
// Keep even absolute url_for results on the current CRM front controller.
$fctLocal = static function (string $url, string $module): string {
    $target = 'index.php?module=' . $module;
    $query = parse_url($url, PHP_URL_QUERY);
    return is_string($query) && $query === 'module=' . $module ? 'index.php?' . $query : $target;
};
$fctHere = $fctLocal($fctPage['url'], 'felice_transition/wizard/index');
$fctOpen = $fctLocal($fctPage['open'], 'felice_control/control_center/index');
$fctTitles = [
    'ready' => 'Всё готово к переходу',
    'blocked' => 'Переход приостановлен',
    'applied' => 'Новый Контрол-центр подключён',
    'interrupted' => 'Переход прерван',
    'restored' => 'Прежняя структура восстановлена',
];
$fctStatus = $fctPage['status'] ?? '';
$fctStatus = is_string($fctStatus) && isset($fctTitles[$fctStatus]) ? $fctStatus : 'blocked';
$fctChecks = $fctPage['checks'] ?? [];
$fctPassed = count(array_filter($fctChecks, static fn($check) => $check['ok'] === true));
$fctFlash = $fctPage['flash'] ?? null;
$fctFields = static function (string $operation) use ($fctPage, $fctEscape): void {
    foreach (['csrf' => $fctPage['csrf'], 'ticket' => $fctPage['ticket'], 'operation' => $operation] as $name => $value) {
        echo '<input type="hidden" name="' . $name . '" value="' . $fctEscape($value) . '">';
    }
};
?>
<style>
.fct{--fct-ink:#172e42;--fct-muted:#536979;--fct-line:#dce5eb;--fct-green:#096d65;--fct-rust:#8a371e;max-width:900px;margin:18px auto;color:var(--fct-ink);font:14px/1.5 system-ui,sans-serif;overflow-wrap:anywhere}
.fct *{box-sizing:border-box;min-width:0}
.fct h2,.fct h3,.fct p,.fct form,.fct label{margin:0;color:inherit;font:inherit}
.fct h2{font-size:25px;line-height:1.25;font-weight:650;letter-spacing:-.4px;margin-bottom:6px}
.fct h3{font-size:16px;font-weight:650}
.fct a{color:var(--fct-green);font-weight:600;text-decoration:none}
.fct a:hover,.fct summary:hover{text-decoration:underline}
.fct :focus-visible{outline:3px solid #d48721;outline-offset:3px}
.fct .fct-line,.fct form{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px}
.fct .fct-title{background:#163447;border-radius:12px 12px 0 0;padding:16px 24px;color:#c5e6e2;font-size:13px}
.fct .fct-title b{font-size:20px;letter-spacing:-.4px;color:#fff}
.fct .fct-body{padding:22px 24px;background:#fff;border:1px solid var(--fct-line);border-top:0;border-radius:0 0 12px 12px}
.fct .fct-note,.fct .fct-detail{color:var(--fct-muted)}
.fct .fct-detail{font-size:13px}
.fct .fct-feedback,.fct .fct-plan{margin:0 0 16px;padding:12px 15px;border-radius:7px;background:#eaf7f4;color:#075852}
.fct .fct-warning{color:var(--fct-rust)}
.fct .fct-feedback.fct-warning{background:#fff1ea}
.fct .fct-plan{margin:16px 0 0;background:#f3f7fa;color:var(--fct-ink)}
.fct .fct-checks,.fct .fct-actions,.fct .fct-return{margin-top:18px}
.fct .fct-checks ul{list-style:none;padding:0;margin:8px 0 0}
.fct .fct-checks li{margin:0;padding:9px 0;border-top:1px solid var(--fct-line);display:grid;grid-template-columns:16px minmax(0,1fr) auto;align-items:baseline;gap:10px}
.fct .fct-mark{display:inline-grid;place-items:center;align-self:start;margin-top:3px;width:16px;height:16px;border-radius:50%;background:#e2f5ee;color:var(--fct-green);font:bold 12px/1 system-ui}
.fct .fct-mark.fct-warning{background:#ffeadf;color:var(--fct-rust)}
.fct .fct-checks strong{font-weight:600}
.fct .fct-result{font-size:12px;font-weight:600;color:var(--fct-green)}
.fct .fct-result.fct-warning{color:var(--fct-rust)}
.fct .fct-actions,.fct .fct-return{padding-top:16px;border-top:1px solid var(--fct-line)}
.fct .fct-actions{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px}
.fct .fct-actions p{flex:1 1 245px}
.fct .fct-button{display:inline-flex;align-items:center;justify-content:center;min-height:42px;padding:10px 16px;border:1px solid var(--fct-green);border-radius:7px;background:var(--fct-green);color:#fff;font:600 14px/1.4 system-ui,sans-serif;cursor:pointer;text-align:center;white-space:normal}
.fct .fct-button:hover{background:#07524c;text-decoration:none;color:#fff}
.fct .fct-return h3{margin-bottom:5px}
.fct .fct-return summary{display:list-item;cursor:pointer;font-weight:600;color:var(--fct-rust)}
.fct .fct-return p,.fct .fct-return form{margin-top:10px}
.fct .fct-return label{display:flex;align-items:flex-start;gap:9px;flex:1 1 310px;cursor:pointer}
.fct .fct-return input[type=checkbox]{flex-shrink:0;margin:4px 0 0;accent-color:var(--fct-rust)}
.fct .fct-return button{color:var(--fct-rust);background:#fff;border-color:#daaf9d}
.fct .fct-return button:hover{color:var(--fct-rust);background:#fff1ea}
@media(max-width:600px){
    .fct .fct-body,.fct .fct-title{padding:16px}
    .fct .fct-title{gap:4px}
    .fct h2{font-size:22px}
    .fct .fct-actions form,.fct .fct-button{width:100%}
    .fct .fct-checks li{grid-template-columns:16px minmax(0,1fr);gap:2px 8px}
    .fct .fct-result{grid-column:2}
}
</style>
<div class="fct" lang="ru">
    <div class="fct-line fct-title">
        <b>FELICE Control</b>
        <span>Мастер перехода · Тестовый пакет</span>
    </div>
    <div class="fct-body">
        <?php if ($fctFlash): ?>
            <div class="fct-feedback<?=$fctFlash['ok'] ? '' : ' fct-warning'?>" role="<?=$fctFlash['ok'] ? 'status' : 'alert'?>">
                <?=$fctEscape($fctFlash['message'])?>
            </div>
        <?php endif; ?>
        <h2 class="<?=in_array($fctStatus, ['blocked','interrupted'], true) ? 'fct-warning' : ''?>"><?=$fctTitles[$fctStatus]?></h2>
        <?php if ($fctPage['message'] !== ''): ?><p class="fct-note"><?=$fctEscape($fctPage['message'])?></p><?php endif; ?>
        <div class="fct-plan">
            <?php if ($fctStatus === 'ready'): ?>
                <p>Мастер сохранит копию настроек и изменяемых файлов, подключит «Контрол-центр» и «Мессенджеры» как отдельные плагины и переключит меню ХАБа.</p>
            <?php endif; ?>
            <p>Данные модулей остаются на месте. Версия ХАБа не меняется.</p>
            <?php if (!empty($fctPage['backup'])): ?>
                <p class="fct-detail">Резервная копия · <?=$fctEscape($fctPage['backup'])?></p>
            <?php endif; ?>
        </div>
        <div class="fct-checks">
            <div class="fct-line">
                <h3>Проверки CRM</h3>
                <?php if ($fctChecks): ?>
                    <span class="fct-detail">Пройдено <?=$fctPassed?> из <?=count($fctChecks)?></span>
                <?php endif; ?>
            </div>
            <?php if ($fctChecks): ?>
                <ul>
                    <?php foreach ($fctChecks as $fctRow):
                        $fctOk = $fctRow['ok'] === true;
                        $fctClass = $fctOk ? '' : ' fct-warning'; ?>
                        <li>
                            <span class="fct-mark<?=$fctClass?>" aria-hidden="true"><?=$fctOk ? '&#10003;' : '!'?></span>
                            <div>
                                <strong><?=$fctEscape($fctRow['label'])?></strong>
                                <?php if ($fctRow['detail'] !== ''): ?><p class="fct-detail"><?=$fctEscape($fctRow['detail'])?></p><?php endif; ?>
                            </div>
                            <span class="fct-result<?=$fctClass?>"><?=$fctOk ? 'Пройдено' : 'Нужно проверить'?></span>
                        </li>
                    <?php endforeach; ?>
                </ul>
            <?php endif; ?>
            <p class="fct-detail">Обнаружено дополнительных плагинов — <?=max(0, (int)$fctPage['others'])?>.</p>
        </div>
        <div class="fct-actions">
            <p class="fct-detail">Только для изолированного стенда. Установка на рабочий сервер требует отдельного согласования.</p>
            <?php if ($fctStatus === 'ready'): ?>
                <form action="<?=$fctEscape($fctHere)?>" method="post">
                    <?php $fctFields('apply'); ?>
                    <button class="fct-button" type="submit">Перейти на новую архитектуру</button>
                </form>
            <?php elseif ($fctStatus === 'applied'): ?>
                <a class="fct-button" href="<?=$fctEscape($fctOpen)?>">Открыть Контрол-центр</a>
            <?php elseif (in_array($fctStatus, ['blocked','restored'], true)): ?>
                <a href="<?=$fctEscape($fctHere.($fctStatus==="restored" ? "&retry=1" : ""))?>">Повторить проверку</a>
            <?php endif; ?>
        </div>
        <?php if (in_array($fctStatus, ['applied','interrupted'], true)): ?>
            <details class="fct-return" <?=$fctStatus === 'interrupted' ? 'open' : ''?>>
                <summary>Вернуть прежнюю структуру</summary>
                <p class="fct-note">Мастер проверит резервную копию и вернёт файлы, меню и список подключённых плагинов к состоянию до перехода.</p>
                <form action="<?=$fctEscape($fctHere)?>" method="post">
                    <?php $fctFields('restore'); ?>
                    <label><input type="checkbox" name="confirm" required value="yes">Подтверждаю возврат к прежней структуре</label>
                    <button class="fct-button" type="submit">Восстановить из копии</button>
                </form>
            </details>
        <?php endif; ?>
    </div>
</div>
