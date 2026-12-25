#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Значок LayoutSwitcher у системному треї KDE: те саме меню, що й у Windows.

Працює як звичайна програма користувача і НЕ має доступу до клавіатури: лише змінює файл налаштувань,
який читає служба. Мережі немає.
"""
import math
import os
import shutil
import subprocess
import sys
import threading
import time

from PyQt6.QtCore import QLockFile, QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtDBus import QDBusConnection, QDBusInterface
from PyQt6.QtGui import QAction, QActionGroup, QDesktopServices, QIcon, QImage, QPixmap
from PyQt6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QMenu, QMessageBox,
                             QPlainTextEdit, QPushButton, QRadioButton, QSystemTrayIcon, QVBoxLayout)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)
if not os.path.isfile(os.path.join(HERE, "updater.py")):
    sys.path.append(os.path.dirname(HERE))     # запуск прямо з репозиторію
import control  # noqa: E402
import linux_switcher as ls  # noqa: E402
import updater  # noqa: E402  (єдиний файл із мережею; служба його не імпортує)

AUTOSTART = os.path.expanduser("~/.config/autostart/layoutswitcher.desktop")
DESKTOP = """[Desktop Entry]
Type=Application
Name=LayoutSwitcher
Exec=/usr/bin/python3 -I {tray}
Icon=input-keyboard
X-KDE-autostart-after=panel
"""
HELP_WORDS = """Додати слово: меню → «Додати слова…». Мова визначається за літерами.
Вивчене слово не виправляється, а набране не в тій розкладці — перемикається.

Без меню: Pause (або ScrollLock) конвертує слово й запам'ятовує його; одразу після
автокорекції — скасовує її.

Вивчені слова лежать у звичайному текстовому файлі, по рядку «мова слово».
Рядки можна видаляти: зміни підхоплюються самі.

«Автовиправлення» виправляє одну очепятку або пропущений пробіл. Помилкове виправлення скасовує Pause.

Shift+Pause — увімкнути/вимкнути. Обидва Shift + Esc — аварійний вихід."""
HELP_DICTS = """Слово розпізнається за вивченими словами, частотними списками, словниками Hunspell,
моделлю буквосполучень, пошуком опечаток і мовою попередніх слів.

«Навчити зі своїх документів…» читає файли лише з обраної папки, локально.

Мережа потрібна лише для оновлень: вручну або якщо увімкнено автоперевірку.
Чорного списку програм у Linux-версії поки немає.
Поля паролів не розпізнаються: перед паролем вимикайте перемикач."""


def set_autostart(on):
    if on:
        os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
        with open(AUTOSTART, "w", encoding="utf-8") as f:
            f.write(DESKTOP.format(tray=os.path.join(HERE, "tray.py")))
    elif os.path.exists(AUTOSTART):
        os.remove(AUTOSTART)


class Signals(QObject):
    checked = pyqtSignal(object, str, bool)      # знайдене, помилка, чи перевіряли вручну
    unpacked = pyqtSignal(str, str)              # папка, помилка


def terminal_command(folder):
    """Команда, що відкриває термінал з інсталятором: пароль sudo вводить сам користувач."""
    script = 'bash ./install_cachyos.sh; echo; read -rp "Натисніть Enter, щоб закрити"'
    for term, args in (("konsole", ["--workdir", folder, "-e"]), ("xterm", ["-e"])):
        if shutil.which(term):
            return [term, *args, "bash", "-c", script]
    return None


class Tray:
    def __init__(self, engine):
        self.e = engine
        engine.load_learned()
        self.icons, self.lang, self.shown_learn = {}, None, control.load()["learn_seq"]
        try:
            self.names = ls.KdeLayouts().names()
        except Exception:
            self.names = []
        self.kde = QDBusInterface("org.kde.keyboard", "/Layouts", "org.kde.KeyboardLayouts",
                                  QDBusConnection.sessionBus())
        control.save(quit=False)
        self.heartbeat()
        self.icon = QSystemTrayIcon()
        self.menu = QMenu()
        self.signals = Signals()
        self.signals.checked.connect(self.checked)
        self.signals.unpacked.connect(self.unpacked)
        self.busy, self.next_check = False, time.time() + 60
        self.build_menu()
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self.clicked)
        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)
        self.timer.start(500)
        self.tick()
        self.icon.show()

    # ── меню ──
    def item(self, title, handler, checkable=False, menu=None):
        action = QAction(title, self.menu)
        action.setCheckable(checkable)
        action.triggered.connect(handler)
        (menu or self.menu).addAction(action)
        return action

    def build_menu(self):
        self.status = self.item("…", lambda: None)
        self.status.setEnabled(False)
        self.menu.addSeparator()
        self.checks = {
            "auto": self.item("Автоперемикання", lambda v: control.save(auto=v), True),
            "learn": self.item("Самонавчання", lambda v: control.save(learn=v), True),
            "flag": self.item("Прапор мови в треї", lambda v: control.save(flag=v), True),
            "fly": self.item("Виправляти на льоту", lambda v: control.save(fly=v), True),
        }
        self.checks["fix"] = self.item("Автовиправлення (очепятки, пропущений пробіл)",
                                       lambda v: control.save(fix=v), True)
        sub = self.menu.addMenu("Поріг для режиму «на льоту»")
        group = QActionGroup(self.menu)
        self.fly_min = {}
        for n, title in ((3, "3 літери"), (4, "4 літери"), (5, "5 літер")):
            action = self.item(title, lambda _v, n=n: control.save(fly_min=n), True, sub)
            group.addAction(action)
            self.fly_min[n] = action
        self.checks["autostart"] = self.item("Запускати разом із системою", self.autostart, True)
        self.menu.addSeparator()
        self.checks["autoupdate"] = self.item("Перевіряти оновлення автоматично", self.auto_update, True)
        self.item("Перевірити оновлення…", lambda: self.check_updates(True))
        self.menu.addSeparator()
        self.item("Додати слова…", self.add_words)
        self.item("Відкрити вивчені слова…", self.open_learned)
        self.item("Навчити зі своїх документів…", self.learn_documents)
        self.item("Забути всі вивчені слова", self.forget)
        self.menu.addSeparator()
        helps = self.menu.addMenu("Help")
        self.item("Як додавати слова та керувати", lambda: self.message(HELP_WORDS), menu=helps)
        self.item("Словники, моделі, обмеження", lambda: self.message(HELP_DICTS), menu=helps)
        self.item("Вийти", self.quit)

    def message(self, text):
        QMessageBox.information(None, "LayoutSwitcher", text)

    def autostart(self, on):
        set_autostart(on)
        control.save(autostart=on)

    # ── оновлення ──
    def auto_update(self, on):
        control.save(autoupdate=on)
        if on:
            self.check_updates(False)

    def background(self, signal, work, *extra):
        def run():
            try:
                signal.emit(work(), "", *extra)
            except Exception as ex:
                signal.emit(None if extra else "", str(ex), *extra)
        threading.Thread(target=run, daemon=True).start()

    def check_updates(self, manual):
        self.next_check = time.time() + 24 * 3600
        if not self.busy:
            self.busy = True
            self.background(self.signals.checked, lambda: updater.latest(updater.LINUX_ASSET), manual)

    def checked(self, found, error, manual):
        self.busy = False
        if error:
            if manual:
                self.message(f"Не вдалося перевірити оновлення:\n{error}")
        elif not found:
            if manual:
                self.message(f"У вас остання версія ({updater.VERSION}).")
        elif self.confirm(f"Доступна версія {found['version']} (у вас {updater.VERSION}).\n\n"
                          "Завантажити й установити? Відкриється термінал, де треба ввести пароль."):
            self.busy = True
            self.background(self.signals.unpacked, lambda: updater.unpack_linux(found))

    def unpacked(self, folder, error):
        self.busy = False
        command = None if error else terminal_command(folder)
        if error:
            self.message(f"Не вдалося завантажити оновлення:\n{error}")
        elif command:
            subprocess.Popen(command, cwd=folder, start_new_session=True)
        else:
            self.message(f"Оновлення розпаковано. Виконайте в терміналі:\nbash {folder}/install_cachyos.sh")

    def confirm(self, text):
        answer = QMessageBox.question(None, "LayoutSwitcher", text)
        return answer == QMessageBox.StandardButton.Yes

    def add_words(self):
        box = QDialog()
        box.setWindowTitle("LayoutSwitcher: додати слова")
        layout = QVBoxLayout(box)
        layout.addWidget(QLabel("Слова через пробіл, кому або кожне з нового рядка."))
        field = QPlainTextEdit()
        layout.addWidget(field)
        row = QHBoxLayout()
        radios = []
        for value, title in ((None, "Визначити"), ("uk", "Українська"), ("ru", "Русский"), ("en", "English")):
            radio = QRadioButton(title)
            radio.setChecked(value is None)
            radios.append((value, radio))
            row.addWidget(radio)
        layout.addLayout(row)
        result = QLabel("")
        result.setWordWrap(True)
        layout.addWidget(result)
        button = QPushButton("Додати")
        layout.addWidget(button)

        def submit():
            lang = next(v for v, r in radios if r.isChecked())
            result.setText(self.submit_words(field, lang))

        button.clicked.connect(submit)
        box.exec()

    def submit_words(self, field, lang):
        self.e.reload_learned_if_changed()
        good, bad = self.e.parse_words(field.toPlainText(), lang)
        added = self.e.add_words(good)
        field.setPlainText(" ".join(bad))
        text = f"Додано нових: {added}, уже були: {len(good) - added}."
        return text + (f" Не прийнято: {', '.join(bad[:8])}" if bad else "")

    def open_learned(self):
        if self.e.LEARN_PATH:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.e.LEARN_PATH))

    def learn_documents(self):
        folder = QFileDialog.getExistingDirectory(None, "Оберіть папку зі своїми документами")
        if folder:
            control.save(learn_folder=folder, learn_seq=control.load()["learn_seq"] + 1)

    def forget(self):
        if self.confirm("Забути всі вивчені слова?"):
            self.e.forget_all()

    def quit(self):
        control.save(quit=True)          # служба відпускає клавіатуру
        QApplication.quit()

    def clicked(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            control.save(auto=not control.load()["auto"])
            self.tick()

    # ── стан і значок ──
    def heartbeat(self):
        try:
            with open(control.runtime("tray"), "w"):
                pass
        except OSError:
            pass

    def current_lang(self):
        args = self.kde.call("getLayout").arguments()
        try:
            return ls.LAYOUT_LANG.get(self.names[int(args[0])])
        except (IndexError, ValueError, TypeError):
            return None

    def make_icon(self, lang, auto, flag):
        key = (lang, auto, flag)
        if key not in self.icons:
            if flag and lang:
                data = self.e.flag_bgra(lang, auto)
            else:
                data = self.e.circle_bgra((0, 170, 80) if auto else (200, 60, 60))
            raw = bytes(data)
            side = math.isqrt(len(raw) // 4)
            image = QImage(raw, side, side, QImage.Format.Format_ARGB32).copy()
            self.icons[key] = QIcon(QPixmap.fromImage(image))
        return self.icons[key]

    def tick(self):
        self.heartbeat()
        s = control.load()
        if s["autoupdate"] and time.time() >= self.next_check:
            self.check_updates(False)
        for name, action in self.checks.items():
            action.setChecked(s[name])
        self.fly_min[s["fly_min"]].setChecked(True)
        state = control.read_json(control.runtime("status.json"), {})
        if time.time() - state.get("time", 0) > 10:
            text = "Служба не працює: sudo systemctl restart layoutswitcher"
        elif not state.get("keyboards"):
            text = "Служба працює, але клавіатур не знайдено"
        else:
            text = state.get("status", "")
        self.status.setText(text)
        learned = state.get("learned") or {}
        if learned.get("done") and learned.get("seq", 0) > self.shown_learn:
            self.shown_learn = learned["seq"]
            self.icon.showMessage("LayoutSwitcher", learned.get("text", ""))
        lang = self.current_lang()
        self.icon.setIcon(self.make_icon(lang, s["auto"], s["flag"]))
        self.icon.setToolTip(f"LayoutSwitcher: {self.e.LANG_NAMES.get(lang, '?')}, "
                             f"{'увімкнено' if s['auto'] else 'пауза'}\n{text}")


def main():
    # та сама папка з learned.txt, що й у служби
    os.environ.setdefault("APPDATA", os.path.expanduser("~/.local/share"))
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("LayoutSwitcher")
    lock = QLockFile(control.runtime("tray.lock"))
    if not lock.tryLock(100):
        return
    for _ in range(60):                 # панель може з'явитися трохи пізніше
        if QSystemTrayIcon.isSystemTrayAvailable():
            break
        time.sleep(0.5)
    # копія рушія в ui/ без словників поруч: значку великі списки слів не потрібні
    tray = Tray(ls.load_engine(os.path.join(HERE, "ui", "layout_switcher.py")))  # noqa: F841
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
