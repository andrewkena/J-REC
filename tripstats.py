"""Статистика поездок: сводка по каждому ролику (с кэшем на диске) и группировка роликов в поездки. Без Qt."""
import csv
import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import telemetry as T
from events import detect
from labels import END_FLAGS
from settings import DIR, SETTINGS

ALGO = 2                # менять при изменении расчёта — кэш пересчитается
GAP_S = 120.0           # разрыв между роликами, после которого начинается новая поездка
MOVING_KMH = 2.0        # быстрее — считаем, что едем
TRACK_STEP_S = 3.0      # точка трека для карты дня раз в столько секунд
FMT = "%Y-%m-%d %H:%M:%S"


@dataclass
class ClipSummary:
    key: str
    start: str
    duration: float = 30.0
    km: float = 0.0
    max_kmh: float = 0.0
    moving_s: float = 0.0
    max_g: float = 0.0
    max_g_t: float = 0.0
    events: dict = field(default_factory=dict)
    has_gps: bool = False
    has_data: bool = True
    track: list = field(default_factory=list)
    marks: list = field(default_factory=list)      # [[секунда_в_ролике, метка]] — для полосы дня

    @property
    def start_dt(self):
        return datetime.strptime(self.start, FMT)

    @property
    def end_dt(self):
        return self.start_dt + timedelta(seconds=self.duration)


def summarize(entry, tel):
    s = ClipSummary(entry.key, entry.time.strftime(FMT), has_data=tel is not None)
    if tel is None:
        return s
    s.duration = tel.duration or 30.0
    if tel.t:
        mags = [(a * a + b * b + c * c) ** 0.5 for a, b, c in zip(tel.gx, tel.gy, tel.gz)]
        k = max(range(len(mags)), key=mags.__getitem__)
        s.max_g, s.max_g_t = mags[k], tel.t[k]
    prev, last_track_t = None, -1e9
    for t, lat, lon, kmh in tel.gps:
        s.has_gps = True
        s.max_kmh = max(s.max_kmh, kmh)
        if prev is not None and 0 < t - prev[0] <= 2.5:           # внутри одной серии отсчётов с GPS
            v = (kmh + prev[1]) / 2
            s.km += v / 3.6 * (t - prev[0]) / 1000.0
            if v > MOVING_KMH:
                s.moving_s += t - prev[0]
        prev = (t, kmh)
        if t - last_track_t >= TRACK_STEP_S:
            s.track.append([round(lat, 6), round(lon, 6)])
            last_track_t = t
    if tel.gps and s.track and [round(tel.gps[-1][1], 6), round(tel.gps[-1][2], 6)] != s.track[-1]:
        s.track.append([round(tel.gps[-1][1], 6), round(tel.gps[-1][2], 6)])
    marks = list(detect(tel, entry.kind)) + [(s.duration, f) for f in entry.flags if f in END_FLAGS]
    s.marks = [[round(t, 1), label] for t, label in sorted(marks)]
    s.events = dict(Counter(label for _, label in marks))
    return s


class StatsCache:
    """~/.zdr035_viewer/stats_cache.json: чтобы второй раз не читать десятки роликов с карты."""
    def __init__(self, path=None):
        self.path = Path(path) if path else DIR / "stats_cache.json"
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.data = data if isinstance(data, dict) else {}

    @staticmethod
    def _sig(entry):
        p = entry.front or entry.rear
        try:
            st = p.stat()
            size, mtime = st.st_size, int(st.st_mtime)
        except OSError:
            size = mtime = 0
        return [ALGO, size, mtime, SETTINGS.get("g_peak"), SETTINGS.get("brake_drop"), SETTINGS.get("brake_window")]

    def get(self, entry):
        rec = self.data.get(entry.key)
        if not rec or rec.get("sig") != self._sig(entry):
            return None
        try:
            return ClipSummary(**rec["s"])
        except TypeError:
            return None

    def put(self, entry, summary):
        self.data[entry.key] = {"sig": self._sig(entry), "s": asdict(summary)}

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


def scan(entries, cache, progress=None, cancelled=lambda: False):
    """[(entry, ClipSummary)] для переданных записей; уже посчитанные берутся из кэша."""
    out = []
    for i, e in enumerate(entries):
        if cancelled():
            break
        s = cache.get(e)
        if s is None:
            try:
                tel = T.load_real(e)
            except Exception:
                tel = None
            s = summarize(e, tel)
            cache.put(e, s)
        out.append((e, s))
        if progress:
            progress(i + 1, len(entries))
    cache.save()
    return out


class Trip:
    def __init__(self, items):
        self.items = items                                           # [(entry, ClipSummary)] по порядку времени
        sums = [s for _, s in items]
        self.start = sums[0].start_dt
        self.end = sums[-1].end_dt
        self.duration_s = sum(s.duration for s in sums)
        self.km = sum(s.km for s in sums)
        self.moving_s = sum(s.moving_s for s in sums)
        self.max_kmh = max(s.max_kmh for s in sums)
        self.avg_moving_kmh = self.km / (self.moving_s / 3600) if self.moving_s else 0.0
        self.events = Counter()
        for s in sums:
            self.events.update(s.events)
        best = max(items, key=lambda it: it[1].max_g)
        self.max_g, self.max_g_entry, self.max_g_t = best[1].max_g, best[0], best[1].max_g_t
        self.has_gps = any(s.has_gps for s in sums)

    @property
    def day(self):
        return self.start.date()


def build_trips(items, gap_s=GAP_S):
    """Подряд идущие ролики (разрыв не больше gap_s) — одна поездка. Ролики со сброшенными часами пропускаются."""
    items = sorted((it for it in items if it[0].time_reliable), key=lambda it: it[1].start_dt)
    trips, cur = [], []
    for it in items:
        if cur and (it[1].start_dt - cur[-1][1].end_dt).total_seconds() > gap_s:
            trips.append(Trip(cur))
            cur = []
        cur.append(it)
    if cur:
        trips.append(Trip(cur))
    return trips


def totals(trips):
    out = {"trips": len(trips), "km": 0.0, "duration_s": 0.0, "moving_s": 0.0, "max_kmh": 0.0,
           "avg_moving_kmh": 0.0, "events": Counter(), "max_g": 0.0, "max_g_entry": None, "max_g_t": 0.0}
    for tr in trips:
        out["km"] += tr.km
        out["duration_s"] += tr.duration_s
        out["moving_s"] += tr.moving_s
        out["max_kmh"] = max(out["max_kmh"], tr.max_kmh)
        out["events"].update(tr.events)
        if tr.max_g > out["max_g"]:
            out["max_g"], out["max_g_entry"], out["max_g_t"] = tr.max_g, tr.max_g_entry, tr.max_g_t
    if out["moving_s"]:
        out["avg_moving_kmh"] = out["km"] / (out["moving_s"] / 3600)
    return out


def fmt_hms(sec):
    sec = int(round(sec))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def fmt_events(events):
    return ", ".join(f"{k} ×{v}" for k, v in sorted(events.items())) or "—"


def write_trips_csv(path, trips):
    cols = ["start", "end", "clips", "duration_s", "km", "moving_s", "avg_moving_kmh", "max_kmh", "max_g", "events"]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        for tr in trips:
            w.writerow({"start": tr.start.strftime(FMT), "end": tr.end.strftime(FMT), "clips": len(tr.items),
                        "duration_s": round(tr.duration_s), "km": f"{tr.km:.2f}", "moving_s": round(tr.moving_s),
                        "avg_moving_kmh": f"{tr.avg_moving_kmh:.1f}", "max_kmh": f"{tr.max_kmh:.0f}",
                        "max_g": f"{tr.max_g:.2f}", "events": fmt_events(tr.events)})
