"""Локальный сервер карты (127.0.0.1): отдаёт страницу карты, библиотеку Leaflet и плитки.
Плитки и библиотека кэшируются на диск, поэтому однажды просмотренные места работают без интернета.
Запросы к OpenStreetMap идут с понятным User-Agent (этого требуют правила использования плиток)."""
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import app_info
from settings import DIR, SETTINGS

CACHE_DIR = DIR / "map_cache"
PROVIDERS = {
    "osm": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    "sat": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    "lab": "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
}
LIBS = {
    "leaflet.js": "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js",
    "leaflet.css": "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css",
}
UA = f"{app_info.NAME}/{app_info.VERSION.lstrip('v')} (+https://github.com/{app_info.GITHUB_REPO})"
OFFLINE_PAUSE = 20.0        # после обрыва связи столько секунд не ходим в сеть (карта не «зависает»)


def _files(cache_dir):
    root = Path(cache_dir) / "tiles"
    out = []
    for f in root.rglob("*") if root.exists() else []:
        try:
            if f.is_file():
                st = f.stat()
                out.append((st.st_mtime, st.st_size, f))
        except OSError:
            pass
    return out


def cache_size(cache_dir=CACHE_DIR):
    return sum(size for _, size, _ in _files(cache_dir))


def clear_cache(cache_dir=CACHE_DIR):
    shutil.rmtree(Path(cache_dir) / "tiles", ignore_errors=True)       # библиотека Leaflet остаётся


def trim(max_bytes, cache_dir=CACHE_DIR):
    """Удаляет самые давно использованные плитки, пока кэш не станет меньше 90% лимита."""
    files = _files(cache_dir)
    total, removed = sum(size for _, size, _ in files), 0
    if total <= max_bytes:
        return 0
    for _, size, f in sorted(files):
        if total <= max_bytes * 0.9:
            break
        try:
            f.unlink()
            total -= size
            removed += 1
        except OSError:
            pass
    return removed


def _sniff(data):
    if data[:4] == b"\x89PNG":
        return "image/png"
    if data[:2] == b"\xff\xd8":
        return "image/jpeg"
    return "application/octet-stream"


class TileServer:
    def __init__(self, page_html, cache_dir=CACHE_DIR, providers=None, libs=None, max_mb=None):
        self.page = page_html.encode("utf-8")
        self.cache_dir = Path(cache_dir)
        self.providers = PROVIDERS if providers is None else providers
        self.libs = LIBS if libs is None else libs
        self.max_mb = max_mb
        self._offline_until, self._writes = 0.0, 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                outer._handle(self)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        threading.Thread(target=self._trim, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def _trim(self):
        mb = SETTINGS.get("tile_cache_mb") if self.max_mb is None else self.max_mb
        trim(mb * 1e6, self.cache_dir)

    # --- маршруты
    def _handle(self, h):
        path = h.path.split("?")[0]
        if path == "/":
            return self._send(h, 200, self.page, "text/html; charset=utf-8")
        m = re.fullmatch(r"/tiles/(\w+)/(\d{1,2})/(\d{1,8})/(\d{1,8})(?:\.\w+)?", path)
        if m and m.group(1) in self.providers:
            return self._tile(h, *m.groups())
        m = re.fullmatch(r"/lib/([\w.\-]+)", path)
        if m and m.group(1) in self.libs:
            return self._lib(h, m.group(1))
        self._send(h, 404, b"", "text/plain")

    def _tile(self, h, prov, z, x, y):
        f = self.cache_dir / "tiles" / prov / z / x / y
        data = None
        try:
            data = f.read_bytes()
            f.touch()                                   # «использована недавно» — для очистки старых
        except OSError:
            url = self.providers[prov].format(z=z, x=x, y=y)
            data = self._fetch(url)
            if data:
                self._store(f, data)
                self._writes += 1
                if self._writes % 200 == 0:
                    threading.Thread(target=self._trim, daemon=True).start()
        if data:
            self._send(h, 200, data, _sniff(data), cache=True)
        else:
            self._send(h, 404, b"", "text/plain")

    def _lib(self, h, name):
        f = self.cache_dir / "lib" / name
        try:
            data = f.read_bytes()
        except OSError:
            data = self._fetch(self.libs[name])
            if data:
                self._store(f, data)
        ctype = "text/css" if name.endswith(".css") else "application/javascript"
        if data:
            self._send(h, 200, data, ctype, cache=True)
        else:
            self._send(h, 404, b"", "text/plain")

    # --- сеть и диск
    def _fetch(self, url, timeout=6.0):
        if time.time() < self._offline_until:
            return None
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError:
            return None                                 # сервер ответил отказом — связь есть
        except (urllib.error.URLError, OSError):
            self._offline_until = time.time() + OFFLINE_PAUSE
            return None

    @staticmethod
    def _store(f, data):
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_name(f.name + ".part")
            tmp.write_bytes(data)
            tmp.replace(f)
        except OSError:
            pass

    @staticmethod
    def _send(h, code, body, ctype, cache=False):
        try:
            h.send_response(code)
            h.send_header("Content-Type", ctype)
            h.send_header("Content-Length", str(len(body)))
            if cache:
                h.send_header("Cache-Control", "max-age=86400")
            h.end_headers()
            h.wfile.write(body)
        except (BrokenPipeError, ConnectionError):
            pass


_server = None


def get_server(page_html):
    global _server
    if _server is None:
        _server = TileServer(page_html)
    return _server
