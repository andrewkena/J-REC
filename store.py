"""Пользовательские заметки к записям: ~/.zdr035_viewer/notes.json (на карту ничего не пишется)."""
import json
from pathlib import Path

DIR = Path.home() / ".zdr035_viewer"


class Notes:
    def __init__(self):
        self.path = DIR / "notes.json"
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def get(self, key):
        return self.data.get(key, "")

    def set(self, key, text):
        text = text.strip()
        if text:
            self.data[key] = text
        else:
            self.data.pop(key, None)
        try:
            DIR.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass
