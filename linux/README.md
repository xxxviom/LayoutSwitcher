# LayoutSwitcher для CachyOS (KDE Plasma) — перша версія

Той самий рушій розпізнавання, що й у Windows-версії. Wayland та X11.

## Встановлення
1. У «Параметри системи → Клавіатура → Розкладки» мають бути English (US), Ukrainian і/або Russian.
2. `bash install_cachyos.sh`
3. Перезавантажтесь.

## Керування
| Дія | Клавіші |
|---|---|
| Конвертувати / скасувати | `Pause` або `ScrollLock` |
| Увімкнути/вимкнути | `Shift+Pause` |
| Вийти | `Ctrl+Pause` |
| Аварійний вихід | обидва `Shift` + `Esc` |

    sudo systemctl stop layoutswitcher        # зупинити
    sudo systemctl restart layoutswitcher     # запустити знову
    journalctl -u layoutswitcher -b           # що пішло не так

## Автовиправлення
Пункт меню значка, типово вимкнений: одна очепятка або пропущений пробіл у словах від 5 малих літер, лише коли
варіант виправлення один. Pause одразу після виправлення скасовує його й запам'ятовує слово.

## Оновлення
Меню значка: «Перевірити оновлення…» або автоперевірка (типово вимкнена). Архів перевіряється за SHA-256,
встановлення відкривається в терміналі, пароль вводите ви. Мережу використовує лише `updater.py`.

## Значок у треї
Клік — пауза/відновлення, правий клік — меню: самонавчання, виправлення «на льоту», слова, документи тощо.
Значок не має доступу до клавіатури, він лише змінює `~/.config/layoutswitcher/settings.json`.
«Вийти» відпускає клавіатуру; повернути — запустити LayoutSwitcher з меню програм.

## Чого тут ще немає
Чорного списку програм, розпізнавання полів пароля.
Перед введенням пароля вимикайте перемикач (`Shift+Pause`).

## Безпека
Ваш користувач **не** додається в групу `input`: її отримує лише служба. Код лежить у `/opt` і належить root,
інші програми не можуть його підмінити чи підчепитися до процесу. Службі дозволені тільки локальні
з'єднання (`RestrictAddressFamilies=AF_UNIX`), тобто виходу в мережу вона не має.
Сама програма бачить усі натискання, інакше вона не може працювати.

## Видалення
    sudo systemctl disable --now layoutswitcher
    sudo rm -r /opt/layoutswitcher /etc/systemd/system/layoutswitcher.service
    sudo rm /etc/udev/rules.d/70-layoutswitcher.rules /etc/modules-load.d/layoutswitcher.conf
    sudo rm /usr/share/applications/layoutswitcher.desktop
    rm -r ~/.local/share/layoutswitcher ~/.local/share/LayoutSwitcher ~/.config/layoutswitcher ~/.config/autostart/layoutswitcher.desktop
