"""Сканирование карты регистратора Comtec ZDR035: папки, имена, пары FRONT/REAR."""
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

CATEGORIES = ["NORMAL", "GSENSOR", "MANUAL", "P_NORMAL", "P_GSENSOR"]
TYPES = ["P_Gsn", "P_Nor", "Nor", "Man", "Gsn", "Rea"]       # P_ первыми
FLAGS = ["Restore", "SDExit", "Rst", "c", "s"]
PAIR_TOLERANCE_SEC = 3
RX = re.compile(r"^(\d{8})_(\d{6})_([FR])_(.+)\.avi$", re.I)


@dataclass
class Entry:
    category: str
    time: datetime
    kind: str | None
    flags: list = field(default_factory=list)
    front: Path | None = None
    rear: Path | None = None

    @property
    def key(self):
        """Стабильный ключ записи (для пользовательских заметок)."""
        p = self.front or self.rear
        return f"{self.category}/{p.name}"

    @property
    def time_reliable(self):
        return "Rst" not in self.flags      # часы были сброшены


def parse_name(path: Path):
    m = RX.match(path.name)
    if not m:
        return None
    d, t, cam, tail = m.groups()
    try:
        ts = datetime.strptime(d + t, "%Y%m%d%H%M%S")
    except ValueError:
        return None
    kind = next((k for k in TYPES if tail.lower().startswith(k.lower())), None)
    rest = tail[len(kind):] if kind else tail
    flags = [f for f in FLAGS
             if re.search(rf"(?<![A-Za-z]){f}(?![A-Za-z])", rest)]
    return ts, cam.upper(), kind, flags


def _files(folder: Path):
    """Папка FRONT/REAR без учёта регистра."""
    return sorted(folder.glob("*.[aA][vV][iI]")) if folder.is_dir() else []


def _subdir(parent: Path, name: str):
    for p in parent.iterdir():
        if p.is_dir() and p.name.upper() == name:
            return p
    return parent / name


def scan(root: Path):
    root = Path(root)
    entries = []
    if not root.is_dir():
        return entries
    for cat in CATEGORIES:
        cat_dir = next((p for p in root.iterdir()
                        if p.is_dir() and p.name.upper() == cat), None)
        if not cat_dir:
            continue
        rears = []
        for p in _files(_subdir(cat_dir, "REAR")):
            info = parse_name(p)
            if info:
                rears.append((info, p))
        used = set()
        for p in _files(_subdir(cat_dir, "FRONT")):
            info = parse_name(p)
            if not info:
                continue
            ts, _, kind, flags = info
            e = Entry(cat, ts, kind, flags, front=p)
            for i, ((rts, _, _, _), rp) in enumerate(rears):
                if i not in used and abs((rts - ts).total_seconds()) <= PAIR_TOLERANCE_SEC:
                    e.rear = rp
                    used.add(i)
                    break
            entries.append(e)
        for i, ((rts, _, rkind, rflags), rp) in enumerate(rears):   # задняя без пары
            if i not in used:
                entries.append(Entry(cat, rts, rkind, rflags, rear=rp))
    entries.sort(key=lambda e: e.time, reverse=True)
    return entries
