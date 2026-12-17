<?php
if (!isset($feliceMessengersInbox) || !is_array($feliceMessengersInbox)
    || !class_exists('FeliceMessengersInbox', false) || !FeliceMessengersInbox::signedIn()) {
    http_response_code(403);
    exit('Нет доступа к разделу.');
}
$fmEscape = static fn($value) => htmlspecialchars((string) $value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
$fmSections = $feliceMessengersInbox;
?>
<style>
#fm-inbox{max-width:1060px;margin:12px auto 28px;color:#152f43;font:15px/1.5 "Segoe UI",Arial,sans-serif}
#fm-inbox *{box-sizing:border-box}
#fm-inbox h1{font:600 27px/1.25 "Segoe UI",Arial,sans-serif;letter-spacing:-.4px;margin:0 0 20px;color:#17364e}
#fm-inbox h2{color:#193951;font-size:19px;line-height:1.35;font-weight:600;margin:0 0 14px}
#fm-inbox p{color:#506678;margin:0 0 16px}
#fm-inbox .fm-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(345px,100%),1fr));gap:16px}
#fm-inbox .fm-panel{min-width:0;background:#fff;border:1px solid #d5e2e8;border-radius:12px;padding:24px}
#fm-inbox .fm-accounts{display:grid;gap:8px}
#fm-inbox .fm-account,#fm-inbox .fm-setting{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:13px 15px;color:#12695e;text-decoration:none;font-weight:600;overflow-wrap:anywhere}
#fm-inbox .fm-account{background:#edf7f4;border-radius:8px}
#fm-inbox .fm-account:hover,#fm-inbox .fm-setting:hover{background:#def1ea;color:#075647}
#fm-inbox .fm-form label{display:block;color:#385264;font-weight:500;margin-bottom:7px}
#fm-inbox .fm-controls{display:flex;flex-wrap:wrap;gap:10px}
#fm-inbox .fm-controls input,#fm-inbox .fm-controls button{border-radius:8px;font:inherit;min-height:44px;padding:10px 14px}
#fm-inbox .fm-controls input{border:1px solid #9aafbd;flex:1 1 124px;width:124px;min-width:0;background:white;color:#132f43}
#fm-inbox .fm-controls button{border:0;background:#076d60;color:#fff;font-weight:600;cursor:pointer}
#fm-inbox .fm-controls button:hover{background:#03584d}
#fm-inbox .fm-settings{margin-top:16px}
#fm-inbox .fm-setting{border-top:1px solid #e1eaef;padding:14px 0}
#fm-inbox .fm-setting:last-child{padding-bottom:8px}
#fm-inbox .fm-setting:hover{text-decoration:underline;background:none}
#fm-inbox :focus-visible{outline:3px solid #20709f;outline-offset:3px}
#fm-inbox .fm-empty p{margin:0}
@media(max-width:560px){#fm-inbox .fm-panel{padding:18px}#fm-inbox h1{font-size:23px;margin-bottom:15px}#fm-inbox .fm-controls button{flex:1 1 120px}#fm-inbox .fm-controls input{font-size:16px}}
</style>
<section id="fm-inbox" aria-labelledby="fm-heading">
    <h1 id="fm-heading">Мессенджеры</h1>
    <div class="fm-grid">
        <?php if ($fmSections['accounts']): ?>
        <section class="fm-panel">
            <h2>Диалоги Авито</h2>
            <div class="fm-accounts">
                <?php foreach ($fmSections['accounts'] as $fmAccount): ?>
                <a class="fm-account" href="<?= $fmEscape($fmAccount['url']) ?>">
                    <span><?= $fmEscape($fmAccount['title']) ?></span><span aria-hidden="true">→</span>
                </a>
                <?php endforeach; ?>
            </div>
        </section>
        <?php endif; ?>
        <?php if ($fmSections['chat']): ?>
        <section class="fm-panel">
            <h2>Чат по заказу</h2>
            <p>Введите ID заказа из CRM. В чате можно выбрать подключённый канал MAX или Telegram.</p>
            <form class="fm-form" id="fm-open-chat" method="get" action="<?= $fmEscape($fmSections['chat']) ?>">
                <input type="hidden" name="module" value="felice_notifications/chat/index">
                <label for="fm-order-id">ID заказа</label>
                <div class="fm-controls">
                    <input type="text" name="order_id" id="fm-order-id" required autocomplete="off" inputmode="numeric" pattern="[1-9][0-9]{0,9}" maxlength="10" title="Введите положительное целое число">
                    <button type="submit">Открыть чат</button>
                </div>
            </form>
            <script>
            (function () {
                var form = document.getElementById('fm-open-chat');
                form.addEventListener('submit', function (event) {
                    var value = form.elements.order_id.value;
                    if (!/^[1-9][0-9]{0,9}$/.test(value)) { event.preventDefault(); return; }
                    if (typeof window.open_dialog !== 'function') return;
                    var target = new URL(form.action, document.baseURI);
                    if (target.origin !== window.location.origin) { event.preventDefault(); return; }
                    target.search += '&order_id=' + encodeURIComponent(value);
                    event.preventDefault();
                    window.open_dialog(target.href);
                });
            })();
            </script>
        </section>
        <?php endif; ?>
        <?php if (!$fmSections['chat'] && !$fmSections['accounts']): ?>
        <section class="fm-panel fm-empty">
            <h2>Чаты пока недоступны</h2>
            <p>Обратитесь к администратору CRM, чтобы проверить подключения и права на переписку.</p>
        </section>
        <?php endif; ?>
    </div>
    <?php if ($fmSections['notifications'] || $fmSections['wamm'] || $fmSections['settings']): ?>
    <section class="fm-panel fm-settings">
        <h2>Оповещения</h2>
        <?php foreach (['notifications'=>'Мои уведомления', 'wamm'=>'Канал уведомлений WAMM', 'settings'=>'Настройка и диагностика WAMM'] as $fmKey=>$fmLabel): ?>
            <?php if ($fmSections[$fmKey]): ?>
            <a class="fm-setting" href="<?= $fmEscape($fmSections[$fmKey]) ?>">
                <span><?= $fmEscape($fmLabel) ?></span><span aria-hidden="true">→</span>
            </a>
            <?php endif; ?>
        <?php endforeach; ?>
    </section>
    <?php endif; ?>
</section>
<?php unset($fmSections, $fmAccount, $fmEscape, $fmKey, $fmLabel); ?>
