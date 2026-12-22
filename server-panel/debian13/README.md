# FELICE Server Panel 0.17.0-pilot для Debian 13 amd64

[Скачать ядро](https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/server-panel/debian13/FELICE_Server_Panel_0.17.0_DEBIAN13_CORE.tar.gz) · [Проверка на Debian](https://github.com/S01nechnaya/felice-releases/actions/runs/51020164784)

Это отдельный канал Test для новой виртуальной машины Debian 13 с systemd. Ядро запускается без дополнительных модулей. Для AlmaLinux сохранён прежний канал. В эту поставку входит только ядро. MariaDB, Hosting, Gitea и перенос сайтов устанавливаются отдельно после проверки каждого модуля.

## Установка ядра с GitHub

На новой VM задайте IP `192.168.0.10`. Прежнюю VM с тем же адресом заранее выключите. Внешний DNS менять не нужно. Проверьте сетевые источники APT и синхронизацию часов. Выполните в интерактивном терминале root. Если какая-либо команда завершилась ошибкой, сначала устраните причину.

```bash
apt-get update &&
apt-get install -y --no-install-recommends python3 openssl ca-certificates iproute2 nftables curl tar &&
ip -br -4 address &&
timedatectl show -p NTPSynchronized --value
```

Дождитесь `yes`. Сверьте SHA-256 с сообщением о выпуске.

```bash
cd /root &&
test ! -e 'felice-panel-0.17.0-debian13' &&
curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 -o felice-core.tar.gz 'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/server-panel/debian13/FELICE_Server_Panel_0.17.0_DEBIAN13_CORE.tar.gz' &&
echo '5791647bbb82b153b98dea1d2d8102511348b9e9ebb74b8804adf045049fac60  felice-core.tar.gz' | sha256sum -c - &&
tar --no-same-owner -xzf felice-core.tar.gz &&
cd 'felice-panel-0.17.0-debian13' &&
echo '0a9d2a523c6d63d1c9a78b7d85d144f94b541e9785d3cf1da9a43de89ad89256  update-public.pem' | sha256sum -c - &&
openssl pkeyutl -verify -pubin -inkey update-public.pem -rawin -in bootstrap-manifest.json -sigfile bootstrap-manifest.sig &&
python3 -I -B deploy/core-install/install.py --plan --listen 192.168.0.10:8443 --allow-cidr 192.168.0.0/24
```

При `"ready": true` и пустом списке `blockers` выполните установку.

```bash
cd /root/felice-panel-0.17.0-debian13 &&
python3 -I -B deploy/core-install/install.py --apply --listen 192.168.0.10:8443 --allow-cidr 192.168.0.0/24
```

Зарегистрируйте TOTP в приложении и сохраните одноразовые коды восстановления отдельно от сервера. Задайте пароль от 14 байт. После статуса `installed` откройте [панель](https://192.168.0.10:8443), сверьте отпечаток HTTPS с `tls_fingerprint` и войдите под именем `admin` с новым кодом TOTP.

## Резервный вход при отказе WAMM

Заранее откройте **Настройки → Каналы входа и сообщений → Резервный вход по почте → Подключить почту**. Используйте независимый почтовый ящик и SMTP с AUTH PLAIN внутри TLS на порту 465 или STARTTLS на 587. Подтвердите пароль администратора, свежий TOTP и код из письма. После смены настроек войдите заново.

Выберите электронную почту при входе или нажмите **Получить код по почте** в окне ожидания WAMM. Старый код WAMM утратит силу. Одноразовый код из письма работает пять минут. При недоступности обоих сервисов остаётся вход по паролю и локальному TOTP или коду восстановления.

## Область применения

На обеих тестовых машинах панель прошла проверку установки без модулей, перезагрузки, входа по почте через локальный стенд SMTP с TLS и подписанного обновления с откатом. Доставку на ваш адрес следует проверить после привязки почты. Перенос с действующего Brainy, работа произвольной CMS с изолированной копией базы и выдача публичных сертификатов ACME в проверку не входят. Карантинное восстановление не запускает PHP. Для отката изменений схемы базы требуется отдельная проверенная копия.
