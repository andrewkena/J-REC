"""Проверка последней версии на GitHub (релиз, а если релизов нет — самый новый тег)."""
import json
import re
import urllib.error
import urllib.request

API = "https://api.github.com"


class UpdateError(Exception):
    pass


def vtuple(s):
    return tuple(int(x) for x in re.findall(r"\d+", s))


def is_newer(latest, current):
    return vtuple(latest) > vtuple(current)


def _get(url, timeout):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "J-REC"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def fetch_latest(repo, api=API, timeout=8):
    """Возвращает (метка_версии, ссылка)."""
    base = f"{api}/repos/{repo}"
    try:
        try:
            d = _get(f"{base}/releases/latest", timeout)
            return d["tag_name"], d.get("html_url") or f"https://github.com/{repo}/releases"
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
        tags = _get(f"{base}/tags", timeout)           # релизов нет — смотрим теги
        if not tags:
            raise UpdateError("в репозитории нет ни релизов, ни тегов версий")
        best = max(tags, key=lambda t: vtuple(t["name"]))
        return best["name"], f"https://github.com/{repo}/releases/tag/{best['name']}"
    except UpdateError:
        raise
    except urllib.error.HTTPError as e:
        raise UpdateError("репозиторий не найден или закрыт" if e.code == 404
                          else f"GitHub ответил кодом {e.code}")
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        raise UpdateError(f"нет связи с GitHub ({e})")
