"""Телеметрия ролика: G-сенсор, GPS, события.
Формат данных регистратора пока неизвестен: load_real() — заглушка.
Пока DEMO=True подставляются синтетические данные (в интерфейсе помечены «ДЕМО»)."""
import math
import os
import random
import re
import struct
from dataclasses import dataclass, field
from datetime import datetime

from labels import END_FLAGS

DEMO = os.environ.get("ZDR_DEMO") == "1"      # демо-данные только по запросу: ZDR_DEMO=1


@dataclass
class Telemetry:
    duration: float
    t: list = field(default_factory=list)       # время отсчётов G, сек от начала ролика
    gx: list = field(default_factory=list)
    gy: list = field(default_factory=list)
    gz: list = field(default_factory=list)
    gps: list = field(default_factory=list)     # (t, lat, lon, км/ч)
    events: list = field(default_factory=list)  # (t, метка)
    demo: bool = False
    temp: list = field(default_factory=list)    # поле «…T» из записи
    volt: list = field(default_factory=list)    # поле «…V» из записи
    clock: list = field(default_factory=list)   # время из записи, по отсчётам
    gps_clock: list = field(default_factory=list)   # время из записи для каждой точки gps
    aux: list = field(default_factory=list)         # (E, M, EM, SA, V, S) по отсчётам — пока не расшифровано
    stamps: tuple = ()                          # (первое, последнее) время из данных

    def gps_at(self, sec):
        return min(self.gps, key=lambda p: abs(p[0] - sec)) if self.gps else None

    def max_g(self):
        return max((math.sqrt(a * a + b * b + c * c)
                    for a, b, c in zip(self.gx, self.gy, self.gz)), default=0.0)


# Формат найден по образцам: в AVI есть третий поток (fourcc «02tx», текстовый), по одной
# ASCII-записи на видеокадр (~27 Гц). Пример (координаты заменены):
# ZDR035:2026-12-02 14:15:33 X:-0.01 Y:-0.00 Z: 0.00 027.0T 14.6V G  <lat> N  <lon> E 0km/hE:255 M:255 EM:255 SA:0 V:102 S:31489k
RECORD_RX = re.compile(
    rb"ZDR035:(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) "
    rb"X:\s*(-?\d+\.\d+) Y:\s*(-?\d+\.\d+) Z:\s*(-?\d+\.\d+) "
    rb"(\d+\.\d)T (\d+\.\d)V (\S)\s+(\d+(?:\.\d+)?|-+\.-+)\s+([NS-])\s+(\d+(?:\.\d+)?|-+\.-+)\s+([EW-])\s+"
    rb"(\d+(?:\.\d+)?|-+\.-)km/h\s*"
    rb"E:(\d+) M:(\d+) EM:(\d+) SA:(\d+) V:(\d+) S:(\d+)k")
# Без GPS-фиксации вместо координат и скорости стоят прочерки: «- --.------ - ---.------ - ---.-km/h».


def _read_idx(f, size, movi_pos):
    """Текстовые записи по индексу idx1 (один блок в конце файла + чтение самих записей), без прохода по кадрам.
    Возвращает (число_видеокадров, [(номер_кадра, байты)]) или None — тогда читаем медленным путём."""
    try:
        window = min(size, 4_000_000)
        f.seek(size - window)
        tail = f.read(window)
        k = tail.rfind(b"idx1")
        if k < 0 or k + 8 > len(tail):
            return None
        n = struct.unpack_from("<I", tail, k + 4)[0]
        data = tail[k + 8:k + 8 + n]
        if n == 0 or len(data) < n or n % 16:
            return None
        entries = [struct.unpack_from("<4sIII", data, i) for i in range(0, n, 16)]
        first = next((e for e in entries if e[0][:2].isdigit()), None)
        if first is None:
            return None
        base = None
        for cand in (0, movi_pos):                      # смещения бывают от начала файла или от метки «movi»
            f.seek(cand + first[2])
            if f.read(4) == first[0]:
                base = cand
                break
        if base is None:
            return None
        frames, out = 0, []
        for ck, _flags, off, sz in entries:
            kind = ck[2:]
            if not ck[:2].isdigit():
                continue
            if kind in (b"dc", b"db"):
                frames += 1
            elif kind == b"tx":
                f.seek(base + off)
                hdr = f.read(8)
                if hdr[:4] != ck or struct.unpack("<I", hdr[4:])[0] != sz:
                    return None                         # индекс не совпал с файлом — доверять нельзя
                out.append((frames, f.read(sz)))
        return (frames, out) if out else None
    except (OSError, struct.error):
        return None


def read_avi_text(path):
    """Идёт по чанкам movi (индекс idx1 не нужен: файлы после обрыва питания его не имеют).
    Возвращает (fps, число_видеокадров, [(номер_кадра, байты_записи), ...]) или None."""
    try:
        with open(path, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            head = f.read(65536)
            if head[:4] != b"RIFF" or head[8:12] != b"AVI ":
                return None
            usec = struct.unpack_from("<I", head, 0x20)[0]
            fps = 1e6 / usec if usec else 30.0
            m = head.find(b"movi")
            if m < 0:
                return None
            fast = _read_idx(f, size, m)                    # быстрый путь: по индексу в конце файла
            if fast:
                return fps, fast[0], fast[1]
            pos, frames, out = m + 4, 0, []
            while pos + 8 <= size:
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                fcc, sz = hdr[:4], struct.unpack("<I", hdr[4:])[0]
                if fcc == b"LIST":
                    pos += 12
                    continue
                if not fcc[:2].isdigit() or pos + 8 + sz > size:
                    break                                   # idx1, мусор или обрезанный конец
                if fcc[2:] in (b"dc", b"db"):
                    frames += 1
                elif fcc[2:] == b"tx":
                    out.append((frames, f.read(sz)))
                pos += 8 + sz + (sz & 1)
            return fps, frames, out
    except OSError:
        return None


def _num(text):
    try:
        return float(text)
    except ValueError:
        return None                                   # «--.------»: нет фиксации


def parse_record(raw):
    m = RECORD_RX.search(raw)
    if not m:
        return None
    g = [x.decode() for x in m.groups()]
    lat, lon = _num(g[7]), _num(g[9])
    if lat is not None and g[8] == "S":
        lat = -lat
    if lon is not None and g[10] == "W":
        lon = -lon
    return {
        "stamp": g[0], "x": float(g[1]), "y": float(g[2]), "z": float(g[3]),
        "temp": float(g[4]), "volt": float(g[5]), "fix": g[6],
        "lat": lat, "lon": lon, "kmh": _num(g[11]),            # None, если GPS не поймал спутники
        "e": int(g[12]), "m": int(g[13]), "em": int(g[14]),
        "sa": int(g[15]), "v": int(g[16]), "s": int(g[17]),
    }


def _from_avi(path):
    res = read_avi_text(path)
    if not res:
        return None
    fps, frames, chunks = res
    recs = [(fr, parse_record(b)) for fr, b in chunks]
    recs = [(fr, r) for fr, r in recs if r]
    if not recs:
        return None
    tel = Telemetry(duration=frames / fps if frames else len(recs) / 27.0)
    for fr, r in recs:
        t = fr / fps
        tel.t.append(t)
        tel.gx.append(r["x"]); tel.gy.append(r["y"]); tel.gz.append(r["z"])
        tel.temp.append(r["temp"]); tel.volt.append(r["volt"]); tel.clock.append(r["stamp"])
        tel.aux.append((r["e"], r["m"], r["em"], r["sa"], r["v"], r["s"]))
        if r["lat"] is not None and r["lon"] is not None and r["kmh"] is not None and (r["lat"] or r["lon"]):
            tel.gps.append((t, r["lat"], r["lon"], r["kmh"]))
            tel.gps_clock.append(r["stamp"])
    tel.stamps = (recs[0][1]["stamp"], recs[-1][1]["stamp"])
    return tel


def load_real(entry):
    for p in (entry.front, entry.rear):          # данные дублируются в обоих файлах
        tel = _from_avi(p) if p else None
        if tel:
            return tel
    return None


def load_telemetry(entry):
    real = load_real(entry)
    if real:
        return real
    return _demo(entry) if DEMO else None


def end_markers(entry, duration):
    """Метки, привязанные к концу ролика (обрыв питания, температурный стоп...)."""
    return [(duration, f) for f in entry.flags if f in END_FLAGS]


def _demo(entry):
    rng = random.Random(int(entry.time.timestamp()))
    dur, hz = 30.0, 10
    t = [i / hz for i in range(int(dur * hz) + 1)]
    gx = [rng.gauss(0, 0.03) for _ in t]
    gy = [rng.gauss(0, 0.03) for _ in t]
    gz = [rng.gauss(0, 0.03) for _ in t]
    events = []
    if entry.kind in ("Gsn", "P_Gsn"):
        k = 12 * hz
        for j in range(k, k + 6):
            decay = math.exp(-(j - k) / 2)
            gx[j] += 1.4 * decay * rng.choice((-1, 1))
            gz[j] += 0.8 * decay
        events.append((12.0, "Gsn"))
    elif entry.kind == "Rea":
        events.append((6.0, "Rea"))
    elif entry.kind == "Man":
        events.append((2.0, "Man"))
    parked = (entry.kind or "").startswith("P_")
    lat, lon = 35.6812, 139.7671
    heading = rng.uniform(0, 2 * math.pi)
    speed = 0.0 if parked else rng.uniform(25, 50)
    gps = []
    for s in range(int(dur) + 1):
        gps.append((float(s), lat, lon, speed))
        heading += rng.gauss(0, 0.08)
        if not parked:
            speed = max(5.0, speed + rng.gauss(0, 3))
        d = speed / 3.6
        lat += d * math.cos(heading) / 111320
        lon += d * math.sin(heading) / (111320 * math.cos(math.radians(lat)))
    return Telemetry(dur, t, gx, gy, gz, gps, events, demo=True)
