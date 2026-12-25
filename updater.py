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
import urllib.error
import urllib.request

try:
    from _version import VERSION          # записує GitHub Actions під час збірки релізу
except ImportError:
    VERSION = "0.0.0-dev"

REPO = "xxxviom/LayoutSwitcher"
ASSET = "LayoutSwitcher-Setup.exe"
LINUX_ASSET = "LayoutSwitcher-linux.tar.gz"
PREFIX = f"https://github.com/{REPO}/releases/download/"
LATEST_PAGE = f"https://github.com/{REPO}/releases/latest"   # переадресовує на тег, без ліміту API
MAX_BYTES = 300 * 1024 * 1024


def _open(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": "LayoutSwitcher-updater"})
    return urllib.request.urlopen(req, timeout=timeout)


def as_tuple(version):
    """'v1.2.3' → (1, 2, 3)."""
    parts = version.lstrip("vV").split("-")[0].split(".")
    return tuple(int(p) if p.isdigit() else 0 for p in (parts + ["0", "0"])[:3])


def latest(asset=ASSET):
    """Дані про новіший реліз або None, якщо оновлювати нічого.

    Спершу звичайна сторінка релізів: API GitHub без входу дає лише 60 запитів на годину з однієї
    IP-адреси (спільної з іншими людьми й програмами), тому він тут тільки запасний варіант.
    """
    with _open(LATEST_PAGE, 20) as r:
        final = r.geturl()
    tag = final.rsplit("/tag/", 1)[1] if "/tag/" in final else ""
    if not tag:
        raise RuntimeError("не вдалося визначити останню версію")
    if as_tuple(tag) <= as_tuple(VERSION):
        return None
    url = f"{PREFIX}{tag}/{asset}"
    return {"version": tag.lstrip("vV"), "url": url, "asset": asset, "sha256": _checksum(tag, url, asset)}


def _checksum(tag, url, asset):
    """SHA-256 з файла поруч з інсталятором; для старих релізів без нього — з API."""
    try:
        with _open(url + ".sha256", 20) as r:
            digest = r.read(200).decode("ascii", "replace").split()[0].lower()
        if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
            return digest
    except (urllib.error.HTTPError, IndexError):
        pass
    try:
        with _open(f"https://api.github.com/repos/{REPO}/releases/tags/{tag}", 20) as r:
            assets = json.load(r).get("assets", [])
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise RuntimeError("GitHub тимчасово обмежив запити. Спробуйте за годину.") from e
        raise
    for a in assets:
        digest = a.get("digest") or ""
        if a.get("name") == asset and digest.startswith("sha256:"):
            return digest[7:].lower()
    raise RuntimeError(f"у релізі {tag} поки немає файла {asset}")


def download(found):
    """Завантажує файл релізу в нову тимчасову папку й перевіряє SHA-256."""
    path = os.path.join(tempfile.mkdtemp(prefix="LayoutSwitcher-update-"), found.get("asset", ASSET))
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


def unpack_linux(found):
    """Завантажує й перевіряє архів для Linux, розпаковує в нову папку. Повертає папку з інсталятором."""
    import tarfile
    archive = download(found)
    target = os.path.dirname(archive)
    with tarfile.open(archive) as t:
        t.extractall(target, filter="data")      # без виходу за межі папки й посилань назовні
    folder = os.path.join(target, "LayoutSwitcher-linux")
    if not os.path.isfile(os.path.join(folder, "install_cachyos.sh")):
        raise RuntimeError("в архіві немає інсталятора")
    return folder
