#!/usr/bin/env bash
# Встановлення LayoutSwitcher на CachyOS / Arch (KDE Plasma). Запуск: bash install_cachyos.sh
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
dst="/opt/layoutswitcher"                     # код належить root: інші програми його не підмінять
cache="$HOME/.local/share/layoutswitcher"   # сюди качаються словники
[ "$(id -u)" != 0 ] || { echo "Запускайте без sudo: пароль спитається сам."; exit 1; }

echo "== Пакети"
sudo pacman -S --needed python python-evdev python-pyqt6 libxkbcommon libnotify

echo "== Словники"
mkdir -p "$cache"
engine="$src/layout_switcher.py"; [ -f "$engine" ] || engine="$src/../layout_switcher.py"
fetch="$src/fetch_data.py";       [ -f "$fetch" ]  || fetch="$src/../fetch_data.py"
cp "$fetch" "$cache/fetch_data.py"
(cd "$cache" && python fetch_data.py)

echo "== Програма в $dst"
sudo install -d -m 755 "$dst" "$dst/dictionaries" "$dst/ui"
sudo install -m 644 "$engine" "$src/linux_switcher.py" "$src/control.py" "$src/tray.py" "$cache"/words_*.txt "$dst/"
sudo install -m 644 "$engine" "$dst/ui/"
updater="$src/updater.py"; [ -f "$updater" ] || updater="$src/../updater.py"
sudo install -m 644 "$updater" "$dst/"
if [ -f "$src/_version.py" ]; then sudo install -m 644 "$src/_version.py" "$dst/"; fi
sudo install -m 644 "$cache"/dictionaries/* "$dst/dictionaries/"

echo "== Віртуальна клавіатура"
echo uinput | sudo tee /etc/modules-load.d/layoutswitcher.conf >/dev/null
echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' |
    sudo tee /etc/udev/rules.d/70-layoutswitcher.rules >/dev/null

echo "== Служба"
# прибираємо службу попередньої версії інсталятора, якщо вона є
systemctl --user disable layoutswitcher.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/layoutswitcher.service"
# Служба працює від вашого імені, але групу input отримує ЛИШЕ вона, а не всі ваші програми.
sudo tee /etc/systemd/system/layoutswitcher.service >/dev/null <<UNIT
[Unit]
Description=LayoutSwitcher ($USER)
StartLimitIntervalSec=0

[Service]
User=$USER
SupplementaryGroups=input
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus
ExecStart=/usr/bin/python3 -I $dst/linux_switcher.py
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
RestrictAddressFamilies=AF_UNIX

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable layoutswitcher.service
sudo systemctl restart layoutswitcher.service

echo "== Значок у треї"
entry="[Desktop Entry]
Type=Application
Name=LayoutSwitcher
Exec=/usr/bin/python3 -I $dst/tray.py
Icon=input-keyboard
X-KDE-autostart-after=panel"
mkdir -p "$HOME/.config/autostart"
echo "$entry" > "$HOME/.config/autostart/layoutswitcher.desktop"
echo "$entry" | sudo tee /usr/share/applications/layoutswitcher.desktop >/dev/null
if [ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]; then
    pkill -f "$dst/tray.py" || true
    setsid -f /usr/bin/python3 -I "$dst/tray.py" >/dev/null 2>&1
fi

if id -nG "$USER" | tr ' ' '\n' | grep -qx input; then
    echo
    echo "УВАГА: ваш користувач уже в групі input. Якщо вона вам більше ні для чого не потрібна:"
    echo "    sudo gpasswd -d $USER input"
fi
echo
echo "Готово. Значок має з'явитися в треї. Якщо ні, перезавантажте комп'ютер."
