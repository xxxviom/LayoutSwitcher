#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LayoutSwitcher для Linux (CachyOS / Arch, KDE Plasma, Wayland або X11).

Рушій розпізнавання той самий, що й у Windows-версії: layout_switcher.py завантажується як є,
а все системне замінено тут:
  * клавіатура: evdev (читаємо й «захоплюємо») + uinput (віддаємо натискання далі);
  * розкладка: D-Bus KDE (org.kde.keyboard /Layouts);
  * символи клавіш: libxkbcommon з ваших налаштувань KDE.
Мережі немає. Натискання нікуди не записуються.

Керування: Pause або ScrollLock — конвертувати/скасувати; Shift+Pause — увімк./вимк.;
Ctrl+Pause — вийти; обидва Shift + Esc — аварійний вихід.
"""
import argparse
import ctypes
import importlib.util
import os
import re
import select
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)                    # python -I не додає папку скрипта сам
import control  # noqa: E402
UINPUT_NAME = "LayoutSwitcher virtual keyboard"

# коди evdev (linux/input-event-codes.h)
K_ESC, K_BKSP, K_TAB, K_ENTER, K_LSHIFT, K_RSHIFT, K_RALT = 1, 14, 15, 28, 42, 54, 100
LED_CAPSL = 1
# evdev → віртуальні коди Windows, які розуміє рушій
VK = {K_ESC: 0x1B, K_BKSP: 0x08, K_TAB: 0x09, K_ENTER: 0x0D, 96: 0x0D, 57: 0x20,
      K_LSHIFT: 0xA0, K_RSHIFT: 0xA1, 29: 0xA2, 97: 0xA3, 56: 0xA4, K_RALT: 0xA5, 125: 0x5B, 126: 0x5C,
      58: 0x14, 69: 0x90, 119: 0x13, 70: 0x13,
      102: 0x24, 103: 0x26, 104: 0x21, 105: 0x25, 106: 0x27, 107: 0x23, 108: 0x28, 109: 0x22,
      110: 0x2D, 111: 0x2E}
TRACKED_MODS = (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C)
KEYPAD = {55, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 98}
LAYOUT_LANG = {"us": "en", "gb": "en", "ua": "uk", "ru": "ru"}


# ───────────────────────────── Рушій ────────────────────────────────────
class _Stub:
    """Порожня заглушка для WinAPI: будь-який виклик повертає 0."""
    def __getattr__(self, name):
        value = _Stub()
        object.__setattr__(self, name, value)
        return value

    def __call__(self, *a, **k):
        return 0


def load_engine(path=None):
    path = path or os.path.join(HERE, "layout_switcher.py")
    if not os.path.exists(path):
        path = os.path.join(HERE, "..", "layout_switcher.py")
    ctypes.WinDLL = lambda *a, **k: _Stub()
    ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE
    if not hasattr(ctypes, "get_last_error"):
        ctypes.get_last_error = lambda: 0
    sys.modules.setdefault("winreg", _Stub())
    sys.modules.setdefault("winsound", _Stub())
    spec = importlib.util.spec_from_file_location("ls_engine", os.path.abspath(path))
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    engine.USE_WINDOWS_SPELLCHECK = False
    engine.spell_valid = lambda *a, **k: None
    return engine


# ───────────────────────────── Розкладки ────────────────────────────────
def kde_config():
    """(розкладки, варіанти, модель) з ~/.config/kxkbrc."""
    values = {}
    try:
        with open(os.path.expanduser("~/.config/kxkbrc"), encoding="utf-8") as f:
            for line in f:
                key, sep, val = line.strip().partition("=")
                if sep:
                    values[key] = val
    except OSError:
        pass
    return values.get("LayoutList", ""), values.get("VariantList", ""), values.get("Model", "")


class Keymap:
    """Таблиці «клавіша → символ» і назад для кожної мови, з libxkbcommon."""

    def __init__(self, layouts, variants="", model=""):
        xkb = ctypes.CDLL("libxkbcommon.so.0")

        class Names(ctypes.Structure):
            _fields_ = [(n, ctypes.c_char_p) for n in ("rules", "model", "layout", "variant", "options")]

        xkb.xkb_context_new.restype = ctypes.c_void_p
        xkb.xkb_keymap_new_from_names.restype = ctypes.c_void_p
        xkb.xkb_keymap_new_from_names.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
        xkb.xkb_keymap_key_get_syms_by_level.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
            ctypes.POINTER(ctypes.POINTER(ctypes.c_uint32))]
        xkb.xkb_keysym_to_utf32.restype = ctypes.c_uint32
        names = Names(None, model.encode() or None, ",".join(layouts).encode(), variants.encode() or None, None)
        keymap = xkb.xkb_keymap_new_from_names(xkb.xkb_context_new(0), ctypes.byref(names), 0)
        if not keymap:
            raise RuntimeError(f"libxkbcommon не зміг зібрати розкладки {layouts}")
        self.chars, self.keys = {}, {}
        for index, name in enumerate(layouts):
            lang = LAYOUT_LANG.get(name)
            if not lang or lang in self.chars:
                continue
            chars, keys = {}, {}
            for level in range(4):                       # 0 звичайний, 1 Shift, 2 AltGr, 3 обидва
                for code in range(1, 128):
                    if code in KEYPAD:
                        continue
                    syms = ctypes.POINTER(ctypes.c_uint32)()
                    if xkb.xkb_keymap_key_get_syms_by_level(keymap, code + 8, index, level, ctypes.byref(syms)) != 1:
                        continue
                    cp = xkb.xkb_keysym_to_utf32(syms[0])
                    ch = chr(cp) if cp else ""
                    if not ch or not ch.isprintable():
                        continue
                    if level < 2:
                        chars[(code, level == 1)] = ch
                    keys.setdefault(ch, (code, bool(level & 1), level >= 2))
            self.chars[lang], self.keys[lang] = chars, keys

    def char(self, code, shift, caps, lang):
        table = self.chars.get(lang, {})
        ch = table.get((code, shift), "")
        if caps and ch.isalpha():
            ch = table.get((code, not shift), ch)
        return ch


class KdeLayouts:
    """Поточна розкладка й перемикання через D-Bus KDE."""
    BASE = ["busctl", "--user", "call", "org.kde.keyboard", "/Layouts", "org.kde.KeyboardLayouts"]

    def _call(self, *args):
        return subprocess.run(self.BASE + list(args), capture_output=True, text=True, timeout=0.5,
                              check=True).stdout.strip()

    def names(self):
        """Коди розкладок по порядку: ['us', 'ua', 'ru']."""
        return re.findall(r'"((?:[^"\\]|\\.)*)"', self._call("getLayoutsList"))[::3]

    def get(self):
        return int(self._call("getLayout").split()[-1])

    def set(self, index):
        self._call("setLayout", "u", str(index))


# ───────────────────────────── З'єднання з рушієм ───────────────────────
class Adapter:
    """out(code, value) — віддати клавішу в систему; layouts — names()/get()/set()."""

    def __init__(self, engine, keymap, layouts, out):
        self.e, self.km, self.layouts, self.out = engine, keymap, layouts, out
        self.names = layouts.names()
        self.caps = False
        self.held = set()                    # фізично натиснуті клавіші (коди evdev)
        self.quit = threading.Event()
        e = engine
        e.HKL = {lang: lang for lang in e.KLID}
        e.vk_to_char = lambda vk, sc, shift, caps, lang: keymap.char(sc, shift, caps, lang)
        e.focus_hwnd = lambda: 1
        e.lang_of = lambda lang: lang
        e.layout_of = lambda hwnd: self.current_lang()
        e.is_password_field = lambda hwnd: False
        e.app_excluded = lambda hwnd: False
        e.user32.GetKeyState = lambda vk: int(self.caps)
        e.to_events = lambda batch: [(sc, flags) for _vk, sc, flags, _up, _m in batch]
        e.send_events = self.send
        e.run_plan = self.run_plan
        e.sep_events = lambda vk: self.tap_events({0x20: 57, 0x0D: K_ENTER, 0x09: K_TAB}[vk])
        e.tray_refresh = lambda: None
        e.toggle_auto = self.toggle
        e.quit_app = self.quit.set

    def current_lang(self):
        try:
            return LAYOUT_LANG.get(self.names[self.layouts.get()])
        except Exception:
            return None                      # немає відповіді KDE: не виправляємо

    def send(self, events):
        for code, value in events:
            self.out(code, value)

    @staticmethod
    def tap_events(code):
        return [(code, 1), (code, 0)]

    def toggle(self):
        self.e.S.auto = not self.e.S.auto
        control.save(auto=self.e.S.auto)      # щоб значок у треї показав те саме
        state = "увімкнено" if self.e.S.auto else "вимкнено"
        try:
            subprocess.Popen(["notify-send", "-t", "1500", "LayoutSwitcher", f"Автоперемикання {state}"])
        except OSError:
            pass

    def switch(self, lang):
        if self.current_lang() == lang:
            return True
        for index, name in enumerate(self.names):
            if LAYOUT_LANG.get(name) == lang:
                self.layouts.set(index)
                for _ in range(30):
                    if self.current_lang() == lang:
                        time.sleep(0.03)      # даємо компонувальнику застосувати розкладку
                        return True
                    time.sleep(0.005)
        return False

    def type_char(self, ch, lang):
        """Друкує символ клавішами; якщо в мові lang його немає — тимчасово бере іншу розкладку."""
        for use in [lang] + [x for x in self.km.keys if x != lang]:
            if ch in self.km.keys.get(use, {}):
                break
        else:
            return
        if not self.switch(use):
            return
        code, shift, altgr = self.km.keys[use][ch]
        if self.caps and ch.isalpha():
            shift = not shift
        wrap = ([K_LSHIFT] if shift else []) + ([K_RALT] if altgr else [])
        for c in wrap:
            self.out(c, 1)
        self.send(self.tap_events(code))
        for c in reversed(wrap):
            self.out(c, 0)
        time.sleep(self.e.KEY_DELAY)

    def run_plan(self, plan):
        e = self.e
        e.BUSY_T[0] = time.time()
        time.sleep(0.01)
        shifts = [c for c in (K_LSHIFT, K_RSHIFT) if c in self.held]
        for c in shifts:                      # відпускаємо Shift, щоб не заважав набору
            self.out(c, 0)
        try:
            for _ in range(plan.bs):
                self.send(self.tap_events(K_BKSP))
                time.sleep(e.KEY_DELAY)
            time.sleep(0.03)
            for ch in plan.text:
                self.type_char(ch, plan.tgt)
            self.switch(plan.tgt)
            if plan.sep in (0x0D, 0x09):
                self.send(e.sep_events(plan.sep))
        finally:
            for c in shifts:
                if c in self.held:
                    self.out(c, 1)
        if plan.tgt in ("uk", "ru"):
            e.S.cyr = plan.tgt

    def on_event(self, code, value):
        """Фізична клавіша: value 1 натиснута, 0 відпущена, 2 повтор."""
        e = self.e
        (self.held.discard if value == 0 else self.held.add)(code)
        if value == 1 and code == K_ESC and {K_LSHIFT, K_RSHIFT} <= self.held:
            self.quit.set()
        vk = VK.get(code, 1000 + code)
        is_up = value == 0
        if vk in TRACKED_MODS:
            (e.DOWN.discard if is_up else e.DOWN.add)(vk)
        m = e.mods()
        try:
            with e.LOCK:
                if e.BUSY[0] > 0 and time.time() - e.BUSY_T[0] > e.HOLD_LIMIT:
                    e.BUSY[0] = 0             # аварійне відпускання затриманих клавіш
                    lost = e.PENDING[:]
                    del e.PENDING[:]
                    self.send(e.to_events(lost))
                if e.BUSY[0] > 0:
                    e.PENDING.append((vk, code, value, is_up, m))
                    return
            if not is_up and e.on_key(vk, code, m):
                return
        except Exception as ex:
            e.dbg("помилка:", ex)             # клавішу ніколи не губимо
        self.out(code, value)


# ───────────────────────────── Налаштування з трея ──────────────────────
def apply_settings(engine, s):
    engine.S.auto, engine.S.learn = s["auto"], s["learn"]
    engine.S.fly, engine.S.fly_min, engine.S.fix = s["fly"], s["fly_min"], s["fix"]


def learn_folder(engine, folder, result):
    try:
        counts, nfiles = engine.scan_documents(folder)
        added = engine.learn_from_counts(counts)
        result.update(seq=result["seq"], text=f"Проскановано файлів: {nfiles}. Нових слів: "
                      f"українських {added.get('uk', 0)}, російських {added.get('ru', 0)}, "
                      f"англійських {added.get('en', 0)}.")
    except Exception as ex:
        result.update(text=f"Не вдалося завершити навчання: {ex}")
    result["done"] = True


def status_line(engine):
    files = [l for l in engine.ORDER if len(engine.WORDS[l]) >= 1000]
    return (f"Hunspell [{' '.join(l for l in engine.ORDER if l in engine.HUN) or '-'}], "
            f"файли [{' '.join(files) or '-'}], моделі [{' '.join(l for l in engine.ORDER if l in engine.NGRAM) or '-'}], "
            f"вивчено {engine.learned_total()}")


# ───────────────────────────── Пристрої ─────────────────────────────────
KEY_A, KEY_SPACE, BTN_LEFT = 30, 57, 0x110
BUTTONS = {*range(0x100, 0x160), *range(0x220, 0x224), *range(0x2c0, 0x2e8)}   # кнопки миші та джойстиків
REL_WHEELS = [6, 8, 11, 12]                      # коліщатка на клавіатурах (REL_HWHEEL, REL_WHEEL, *_HI_RES)


def classify(keys, has_rel):
    """'keyboard' — захоплюємо; 'mouse' — лише слухаємо кнопки; None — не наш пристрій.
    Клавіатура перевіряється першою: багато клавіатур (Logitech K270) мають і «відносні осі»."""
    if {KEY_A, KEY_SPACE, K_ENTER} <= keys and BTN_LEFT not in keys:
        return "keyboard"
    if has_rel or BTN_LEFT in keys:
        return "mouse"
    return None


def serve(engine, args):
    try:
        import evdev
        from evdev import ecodes as ec
    except ImportError:
        sys.exit("Немає python-evdev: sudo pacman -S python-evdev")
    # інші програми того самого користувача не зможуть підчепитися до цього процесу й забрати доступ
    ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)          # PR_SET_DUMPABLE = 0
    layouts = KdeLayouts()
    for attempt in range(30):                 # після входу в систему KDE може ще стартувати
        try:
            names = layouts.names()
            break
        except Exception as ex:
            if attempt == 29:
                sys.exit(f"Не вдалося отримати розкладки з KDE (потрібна KDE Plasma): {ex}")
            time.sleep(1)
    _cfg_layouts, variants, model = kde_config()
    if _cfg_layouts.split(",") != names:
        variants = ""
    keymap = Keymap(names, variants, model)
    if "en" not in keymap.chars or not {"uk", "ru"} & set(keymap.chars):
        sys.exit(f"Потрібні англійська та українська або російська розкладки, зараз: {names}")

    try:
        all_keys = [c for c in range(1, 0x2ff) if c not in BUTTONS]      # разом з медіаклавішами
        ui = evdev.UInput({ec.EV_KEY: all_keys, ec.EV_REL: REL_WHEELS,
                           ec.EV_LED: [ec.LED_CAPSL, ec.LED_NUML]}, name=UINPUT_NAME)
    except Exception as ex:
        sys.exit(f"Немає доступу до /dev/uinput (запустіть install_cachyos.sh і перезавантажтесь): {ex}")

    def out(code, value):
        ui.write(ec.EV_KEY, code, value)
        ui.syn()

    adapter = Adapter(engine, keymap, layouts, out)
    keyboards, mice = {}, {}

    def rescan():
        for path in evdev.list_devices():
            if path in keyboards or path in mice:
                continue
            try:
                dev = evdev.InputDevice(path)
                caps = dev.capabilities()
                keys = set(caps.get(ec.EV_KEY, ()))
                if dev.name == UINPUT_NAME:
                    continue
                kind = classify(keys, ec.EV_REL in caps)
                if kind == "mouse":
                    mice[path] = dev          # лише слухаємо кнопки
                elif kind == "keyboard":
                    if dev.active_keys():     # чекаємо, доки все відпустять, інакше клавіша «залипне»
                        dev.close()
                        continue
                    dev.grab()
                    keyboards[path] = dev
                    if ec.LED_CAPSL in dev.leds():
                        adapter.caps = True
                    print("клавіатура:", dev.name, flush=True)
            except OSError:
                pass

    print("розкладки:", ", ".join(names), flush=True)
    signal.signal(signal.SIGTERM, lambda *a: adapter.quit.set())
    engine.load_learned()
    threading.Thread(target=engine.worker, daemon=True).start()
    threading.Thread(target=engine.build_models, daemon=True).start()
    def release():
        for dev in keyboards.values():
            try:
                dev.ungrab()
                dev.close()
            except OSError:
                pass
        keyboards.clear()
        engine.reset()
        engine.DOWN.clear()
        adapter.held.clear()

    last_scan = last_control = 0.0
    active, settings_seen, learn_seq = True, None, control.load()["learn_seq"]
    learning = {"seq": 0, "text": "", "done": False}
    try:
        while not adapter.quit.is_set():
            if time.time() - last_control > 1:
                last_control = time.time()
                s = control.load()
                if s != settings_seen:
                    apply_settings(engine, s)
                    settings_seen = s
                if s["learn_seq"] != learn_seq:
                    learn_seq = s["learn_seq"]
                    learning = {"seq": learn_seq, "text": "", "done": False}
                    threading.Thread(target=learn_folder, args=(engine, s["learn_folder"], learning),
                                     daemon=True).start()
                want = control.wanted(s) or args.no_control
                if active and not want and not adapter.held:     # відпускаємо, коли нічого не натиснуто
                    release()
                    active = False
                elif want and not active:
                    active, last_scan = True, 0.0
                control.write_json(control.runtime("status.json"), {
                    "time": time.time(), "keyboards": len(keyboards), "status": status_line(engine),
                    "learned": learning})
            if active and time.time() - last_scan > 3:
                rescan()
                engine.reload_learned_if_changed()
                last_scan = time.time()
            fds = {d.fd: (p, d) for group in (keyboards, mice) for p, d in group.items()}
            ready, _, _ = select.select(list(fds) + [ui.fd], [], [], 1.0)
            for fd in ready:
                if fd == ui.fd:               # KDE вмикає/вимикає Caps Lock на віртуальній клавіатурі
                    for event in ui.read():
                        if event.type == ec.EV_LED:
                            if event.code == ec.LED_CAPSL:
                                adapter.caps = bool(event.value)
                            for dev in keyboards.values():
                                try:
                                    dev.set_led(event.code, event.value)
                                except OSError:
                                    pass
                    continue
                path, dev = fds[fd]
                try:
                    for event in dev.read():
                        if event.type == ec.EV_REL and path in keyboards and event.code in REL_WHEELS:
                            ui.write(ec.EV_REL, event.code, event.value)    # коліщатко на клавіатурі
                            ui.syn()
                        if event.type != ec.EV_KEY:
                            continue
                        if path in keyboards:
                            adapter.on_event(event.code, event.value)
                        elif event.value == 1 and event.code >= ec.BTN_LEFT:
                            engine.reset()    # клік: курсор міг переміститися
                except OSError:               # пристрій від'єднали
                    keyboards.pop(path, None)
                    mice.pop(path, None)
    finally:
        for dev in keyboards.values():
            try:
                dev.ungrab()
            except OSError:
                pass
        ui.close()


def main():
    ap = argparse.ArgumentParser(description="LayoutSwitcher для KDE Plasma")
    ap.add_argument("--add", nargs="+", metavar="СЛОВО", help="додати слова у learned.txt і вийти")
    ap.add_argument("--fly", action="store_true", help="виправляти посеред слова")
    ap.add_argument("--no-learn", action="store_true", help="без самонавчання")
    ap.add_argument("--debug", action="store_true", help="друкувати виправлення в термінал")
    ap.add_argument("--no-control", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    # learned.txt: код стоїть у /opt (лише для читання), тому свої слова тримаємо в домашній папці
    os.environ.setdefault("APPDATA", os.path.expanduser("~/.local/share"))
    engine = load_engine()
    engine.DEBUG = args.debug
    if args.fly:
        control.save(fly=True)
    if args.no_learn:
        control.save(learn=False)
    if args.add:
        engine.load_learned()
        good, bad = engine.parse_words(" ".join(args.add))
        print("додано:", engine.add_words(good), "| не прийнято:", " ".join(bad) or "-")
        return
    serve(engine, args)


if __name__ == "__main__":
    main()
