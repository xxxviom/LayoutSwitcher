# -*- coding: utf-8 -*-
"""Оновлення LayoutSwitcher з релізів GitHub. Це ЄДИНИЙ файл програми з мережевими викликами.

Викликається лише з меню трея («Перевірити оновлення…») або якщо користувач увімкнув автоперевірку.
Нічого про вас не надсилає: тільки читає останній реліз і, після вашої згоди, завантажує інсталятор.
Файл запускається, лише якщо його SHA-256 збігся з тим, який повідомляє GitHub.
"""
import hashlib
import json
import os
import subprocess
import tempfile
import urllib.request

try:
    from _version import VERSION          # записує GitHub Actions під час збірки релізу
except ImportError:
    VERSION = "0.0.0-dev"

REPO = "xxxviom/LayoutSwitcher"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET = "LayoutSwitcher-Setup.exe"
PREFIX = f"https://github.com/{REPO}/releases/download/"
MAX_BYTES = 300 * 1024 * 1024


def _open(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": "LayoutSwitcher-updater"})
    return urllib.request.urlopen(req, timeout=timeout)


def as_tuple(version):
    """'v1.2.3' → (1, 2, 3)."""
    parts = version.lstrip("vV").split("-")[0].split(".")
    return tuple(int(p) if p.isdigit() else 0 for p in (parts + ["0", "0"])[:3])


def latest():
    """Дані про новіший реліз або None, якщо оновлювати нічого."""
    with _open(API, 20) as r:
        data = json.load(r)
    tag = data.get("tag_name", "")
    if as_tuple(tag) <= as_tuple(VERSION):
        return None
    for a in data.get("assets", []):
        url, digest = a.get("browser_download_url", ""), a.get("digest") or ""
        if a.get("name") == ASSET and url.startswith(PREFIX) and digest.startswith("sha256:"):
            return {"version": tag.lstrip("vV"), "url": url, "sha256": digest[7:].lower()}
    raise RuntimeError("у релізі немає інсталятора з контрольною сумою")


def download(found):
    """Завантажує інсталятор у нову тимчасову папку й перевіряє SHA-256."""
    path = os.path.join(tempfile.mkdtemp(prefix="LayoutSwitcher-update-"), ASSET)
    h, size = hashlib.sha256(), 0
    with _open(found["url"], 60) as r, open(path, "wb") as f:
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_BYTES:
                raise RuntimeError("файл підозріло великий")
            h.update(chunk)
            f.write(chunk)
    if h.hexdigest() != found["sha256"]:
        os.remove(path)
        raise RuntimeError("контрольна сума не збігається, файл видалено")
    return path


def install(found, silent=True):
    """Запускає перевірений інсталятор. Після цього програма має одразу завершитися."""
    args = [download(found)]
    if silent:
        args += ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"]
    # щоб нова копія (PyInstaller onefile) не успадкувала тимчасову папку старої
    subprocess.Popen(args, env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"), close_fds=True)
