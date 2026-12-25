# -*- coding: utf-8 -*-
"""Спільне для служби й значка в треї: налаштування та стан (звичайні JSON-файли, без мережі)."""
import json
import os
import time

DEFAULTS = {"auto": True, "learn": True, "flag": True, "fly": False, "fix": False, "fly_min": 4,
            "autostart": True, "quit": False, "autoupdate": False, "learn_folder": "", "learn_seq": 0}


def config_path():
    return os.path.expanduser("~/.config/layoutswitcher/settings.json")


def runtime(name):
    return os.path.join(f"/run/user/{os.getuid()}", "layoutswitcher-" + name)


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else dict(default)
    except (OSError, ValueError):
        return dict(default)


def write_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


def load():
    data = read_json(config_path(), {})
    out = {k: data[k] if type(data.get(k)) is type(v) else v for k, v in DEFAULTS.items()}
    if out["fly_min"] not in (3, 4, 5):
        out["fly_min"] = 4
    return out


def save(**changes):
    data = load()
    data.update(changes)
    write_json(config_path(), data)
    return data


def tray_alive():
    try:
        return time.time() - os.path.getmtime(runtime("tray")) < 10
    except OSError:
        return False


def wanted(settings):
    """Чи має служба зараз тримати клавіатуру."""
    return not settings["quit"] and (settings["autostart"] or tray_alive())
