"""Перевірка без клавіатури й KDE: віртуальне «текстове поле» приймає клавіші, які віддає програма.
Потрібні words_*.txt поруч із layout_switcher.py (або LS_ENGINE=шлях)."""
import os, threading, time
import linux_switcher as ls

engine = ls.load_engine(os.environ.get("LS_ENGINE"))
NAMES = ["us", "ua", "ru"]
km = ls.Keymap(NAMES, ",,")


class Layouts:
    index = 0
    def names(self): return NAMES
    def get(self): return self.index
    def set(self, i): self.index = i


layouts, text, down = Layouts(), [], set()


def out(code, value):
    if value == 0:
        down.discard(code)
        return
    down.add(code)
    if code == ls.K_BKSP:
        if text: text.pop()
    elif code == ls.K_ENTER:
        text.append("\n")
    else:
        lang = ls.LAYOUT_LANG[NAMES[layouts.index]]
        ch = km.char(code, bool({ls.K_LSHIFT, ls.K_RSHIFT} & down), False, lang)
        if ch:
            text.append(ch)


a = ls.Adapter(engine, km, layouts, out)
engine.build_models()
threading.Thread(target=engine.worker, daemon=True).start()


def press(code, shift=False):
    if shift: a.on_event(ls.K_LSHIFT, 1)
    a.on_event(code, 1); a.on_event(code, 0)
    if shift: a.on_event(ls.K_LSHIFT, 0)
    time.sleep(0.004)


def typing(word, lang):
    """Натискає фізичні клавіші, якими набирається word у розкладці lang."""
    for ch in word:
        if ch == " ": press(57)
        elif ch == "\n": press(ls.K_ENTER)
        else:
            code, shift, _ = km.keys[lang][ch]
            press(code, shift)


def run(word, lang, active, fly=False, after="", fix=False):
    time.sleep(0.3)
    text.clear(); engine.reset(); engine.S.fly, engine.S.fix = fly, fix; layouts.index = NAMES.index(active)
    typing(word, lang)
    if after == "pause": time.sleep(0.6); press(119)
    time.sleep(0.8)
    return "".join(text), ls.LAYOUT_LANG[NAMES[layouts.index]]


CASES = [
    ("привіт світ ", "uk", "us", "привіт світ ", "uk"),
    ("Привіт, як справи ", "uk", "us", "Привіт, як справи ", "uk"),
    ("hello world ", "en", "ua", "hello world ", "en"),
    ("это тип ", "ru", "us", "это тип ", "ru"),
    ("їжак ґанок ", "uk", "us", "їжак ґанок ", "uk"),
    ("объект\n", "ru", "us", "объект\n", "ru"),
    ("мій. ", "uk", "us", "мій. ", "uk"),
    ("hello world ", "en", "us", "hello world ", "en"),
    ("привіт світ ", "uk", "ua", "привіт світ ", "uk"),
]
failed = 0
for word, lang, active, want, want_layout in CASES:
    got = run(word, lang, active)
    ok = got == (want, want_layout)
    failed += not ok
    print("OK " if ok else "ERR", repr(word), active, "->", got)
got = run("привіт мандрівник ", "uk", "us", fly=True)
ok = got == ("привіт мандрівник ", "uk"); failed += not ok
print("OK " if ok else "ERR", "на льоту", got)
got = run("привіт ", "uk", "us", after="pause")
ok = got == ("ghbdsn ", "en"); failed += not ok
print("OK " if ok else "ERR", "скасування Pause", got)

for word, lang, active, fix, after, want in [
        ("wrold ", "en", "us", False, "", "wrold "),                 # типово вимкнено
        ("wrold ", "en", "us", True, "", "world "),
        ("якщоти ", "uk", "ua", True, "", "якщо ти "),
        ("якщоти ", "uk", "us", True, "", "zrojnb "),                 # і розкладка, і пробіл: не вгадуємо
        ("wrold ", "en", "us", True, "pause", "wrold "),             # Pause скасовує
        ("wrold ", "en", "us", True, "", "wrold ")]:                 # і слово запам'ятовано
    got = run(word, lang, active, fix=fix, after=after)
    ok = got[0] == want; failed += not ok
    print("OK " if ok else "ERR", "автовиправлення", repr(word), fix, after, "->", got)


def bits(mask):
    """Бітова карта з /proc/bus/input/devices → множина кодів."""
    words = [int(w, 16) for w in mask.split()][::-1]
    return {i * 64 + b for i, w in enumerate(words) for b in range(64) if w >> b & 1}


KBD = ("3f00733fff 0 0 483ffff17aff32d bfd4444600000000 1 130ff38b17d007 ffff7bfad941dfff "
       "ffbeffdfffefffff fffffffffffffffe")
for name, mask, rel, want in [("Logitech K270 / Rapoo Keyboard", KBD, True, "keyboard"),
                              ("Logitech M510", "ffff0000 0 0 0 0", True, "mouse"),
                              ("Rapoo Gaming Device", "1f0000 0 0 0 0", True, "mouse"),
                              ("Power Button", "8000 10000000000000 0", False, None),
                              ("Video Bus", "3e000b00000000 0 0 0", False, None)]:
    got = ls.classify(bits(mask), rel); ok = got == want; failed += not ok
    print("OK " if ok else "ERR", name, "->", got)
raise SystemExit(failed)
