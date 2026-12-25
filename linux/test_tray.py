"""Значок і меню без екрана: QT_QPA_PLATFORM=offscreen HOME=/тимчасова python3 test_tray.py"""
import os
from PyQt6.QtWidgets import QApplication, QPlainTextEdit
import control
import tray

app = QApplication([])
t = tray.Tray(tray.ls.load_engine(os.environ.get("LS_ENGINE")))
failed = 0


def check(name, ok):
    global failed
    failed += not ok
    print("OK " if ok else "ERR", name)


titles = [a.text() for a in t.menu.actions() if a.text()]
print(titles)
for key in ("learn", "flag", "fly", "fix"):
    before = control.load()[key]
    t.checks[key].trigger()
    check(f"пункт {key}", control.load()[key] is (not before))
t.fly_min[5].trigger()
check("поріг 5", control.load()["fly_min"] == 5)
t.checks["autostart"].trigger()
check("автозапуск вимкнено", not control.load()["autostart"] and not os.path.exists(tray.AUTOSTART))
check("значок тримає службу активною", control.wanted(control.load()))
t.checks["autostart"].trigger()
check("автозапуск увімкнено", os.path.exists(tray.AUTOSTART))
field = QPlainTextEdit("kubectl кібербулінг 123")
print(t.submit_words(field, None))
check("слова збережено", "кібербулінг" in open(t.e.LEARN_PATH, encoding="utf-8").read())
for lang in ("uk", "ru", "en", None):
    check(f"значок {lang}", not t.make_icon(lang, True, True).isNull())
control.save(quit=True)
check("«Вийти» відпускає клавіатуру", not control.wanted(control.load()))
raise SystemExit(failed)
