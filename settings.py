"""Настройки J-REC: ~/.zdr035_viewer/settings.json."""
import json
from pathlib import Path

DIR = Path.home() / ".zdr035_viewer"
DEFAULTS = {
    "g_peak": 0.3,          # порог пика ускорения, g (на реальных поездках 0.3 ловит ямы и лежачие полицейские)
    "brake_drop": 15.0,     # падение скорости для «Торм.», км/ч
    "brake_window": 2.0,    # за сколько секунд, с
    "tile_cache_mb": 500.0, # максимальный размер кэша карты, МБ
    "ball_h": "y",          # ось шарика по горизонтали: x / y / z
    "ball_v": "x",          # ось шарика по вертикали
    "ball_sign_h": 1.0,     # -1 — инвертировать
    "ball_sign_v": 1.0,
    "ffmpeg_path": "",      # пусто — искать рядом с программой и в PATH
    "photo_dir": "",        # пусто — стандартная папка «Изображения»
    "video_dir": "",        # пусто — стандартная папка «Видео»
}


def _valid(default, value):
    if isinstance(default, float):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, str)


class Settings:
    def __init__(self, path=None):
        self.path = Path(path) if path else DIR / "settings.json"
        self.data = dict(DEFAULTS)
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            loaded = {}
        for k, v in (loaded.items() if isinstance(loaded, dict) else ()):
            if k in DEFAULTS and _valid(DEFAULTS[k], v):
                self.data[k] = float(v) if isinstance(DEFAULTS[k], float) else v

    def get(self, key):
        return self.data[key]

    def update(self, **kw):
        for k, v in kw.items():
            if k in DEFAULTS and _valid(DEFAULTS[k], v):
                self.data[k] = float(v) if isinstance(DEFAULTS[k], float) else v
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass


SETTINGS = Settings()
