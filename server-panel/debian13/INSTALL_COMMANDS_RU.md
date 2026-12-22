## Установка ядра с GitHub

Установщик предназначен для чистой Debian 13 amd64 с systemd. На новой VM задайте IP `192.168.0.10`. Прежнюю VM с тем же адресом заранее выключите. Внешний DNS менять не нужно. Проверьте сетевые источники APT и синхронизацию часов. Выполните в интерактивном терминале root. Если какая-либо команда завершилась ошибкой, сначала устраните причину.

```bash
apt-get update &&
apt-get install -y --no-install-recommends python3 openssl ca-certificates iproute2 nftables curl tar util-linux mount udev lvm2 e2fsprogs &&
ip -br -4 address &&
timedatectl show -p NTPSynchronized --value
```

Дождитесь `yes`. Если уже скачали архив из чата, используйте его вместо команды curl, положив в `/root/felice-core-0172.tar.gz` и сохранив проверку контрольной суммы. Сверьте SHA-256 с сообщением о выпуске.

```bash
cd /root &&
test ! -e 'felice-panel-0.17.2-debian13' &&
curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 -o felice-core-0172.tar.gz 'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/server-panel/debian13/FELICE_Server_Panel_0.17.2_DEBIAN13_CORE.tar.gz' &&
echo 'b4074b633bb10524b10499cb9b2ea9b5b9405da3bfb93fc3a80a98148a2d8c68  felice-core-0172.tar.gz' | sha256sum -c - &&
tar --no-same-owner -xzf felice-core-0172.tar.gz &&
cd 'felice-panel-0.17.2-debian13' &&
echo '0a9d2a523c6d63d1c9a78b7d85d144f94b541e9785d3cf1da9a43de89ad89256  update-public.pem' | sha256sum -c - &&
openssl pkeyutl -verify -pubin -inkey update-public.pem -rawin -in bootstrap-manifest.json -sigfile bootstrap-manifest.sig &&
python3 -I -B deploy/core-install/install.py --plan --listen 192.168.0.10:8443 --allow-cidr 192.168.0.0/24
```

При `"ready": true` и пустом списке `blockers` выполните установку.

```bash
cd /root/felice-panel-0.17.2-debian13 &&
python3 -I -B deploy/core-install/install.py --apply --listen 192.168.0.10:8443 --allow-cidr 192.168.0.0/24
```

Зарегистрируйте TOTP в приложении и сохраните одноразовые коды восстановления отдельно от сервера. Задайте пароль от 14 байт. После статуса `installed` откройте [панель](https://192.168.0.10:8443), сверьте отпечаток HTTPS с `tls_fingerprint` и войдите под именем `admin` с новым кодом TOTP.

## Резервный вход при отказе WAMM

Заранее откройте **Настройки → Каналы входа и сообщений → Резервный вход по почте → Подключить почту**. Используйте независимый почтовый ящик и SMTP с AUTH PLAIN внутри TLS на порту 465 или STARTTLS на 587. Подтвердите пароль администратора, свежий TOTP и код из письма. После смены настроек войдите заново.

Выберите электронную почту при входе или нажмите **Получить код по почте** в окне ожидания WAMM. Старый код WAMM утратит силу. Одноразовый код из письма работает пять минут. При недоступности обоих сервисов остаётся вход по паролю и локальному TOTP или коду восстановления.

