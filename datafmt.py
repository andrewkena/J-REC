"""Экспорт данных ролика: трек GPX и таблица CSV (несколько роликов подряд — с общей шкалой времени)."""
import bisect
import csv
from datetime import timedelta
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import app_info
from events import detect
from labels import END_FLAGS, describe_mark

CSV_COLS = ["file", "t_s", "clock", "x", "y", "z", "g_total", "temp", "volt", "speed_kmh",
            "lat", "lon", "E", "M", "EM", "SA", "V", "S"]


def _bases(parts):
    base, out = 0.0, []
    for _, tel in parts:
        out.append(base)
        base += tel.duration
    return out


def _clock(entry, tel, t, stamp=None):
    return stamp or (entry.time + timedelta(seconds=t)).strftime("%Y-%m-%d %H:%M:%S")


def _iso(clock):
    return clock.replace(" ", "T")


def gpx_text(parts, name):
    """parts: [(entry, tel)]. Одна точка в секунду; события — путевыми точками."""
    pts, wpts, last = [], [], None
    for (entry, tel), base in zip(parts, _bases(parts)):
        for i, (t, lat, lon, kmh) in enumerate(tel.gps):
            stamp = tel.gps_clock[i] if i < len(tel.gps_clock) else None
            c = _clock(entry, tel, int(t), stamp)
            if c == last:
                continue
            last = c
            pts.append((lat, lon, kmh, c))
        marks = detect(tel, entry.kind) + [(tel.duration, f) for f in entry.flags if f in END_FLAGS]
        for t, label in marks:
            p = tel.gps_at(t)
            if p:
                stamp = tel.gps_clock[tel.gps.index(p)] if tel.gps_clock and p in tel.gps else None
                wpts.append((p[1], p[2], label, _clock(entry, tel, t, stamp)))
    if not pts:
        raise ValueError("В данных нет GPS-точек.")
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<gpx version="1.1" creator={quoteattr(app_info.TITLE)} xmlns="http://www.topografix.com/GPX/1/1">',
           f"<metadata><name>{escape(name)}</name>"
           "<desc>Время — по часам регистратора, часовой пояс неизвестен.</desc></metadata>"]
    for lat, lon, label, c in wpts:
        out.append(f'<wpt lat="{lat:.7f}" lon="{lon:.7f}"><time>{_iso(c)}</time><name>{escape(label)}</name></wpt>')
    out.append(f"<trk><name>{escape(name)}</name><trkseg>")
    for lat, lon, kmh, c in pts:
        out.append(f'<trkpt lat="{lat:.7f}" lon="{lon:.7f}"><time>{_iso(c)}</time>'
                   f"<extensions><speed>{kmh / 3.6:.2f}</speed></extensions></trkpt>")
    out.append("</trkseg></trk></gpx>")
    return "\n".join(out) + "\n"


def write_csv(path, parts, with_gps=True):
    cols = [c for c in CSV_COLS if with_gps or c not in ("lat", "lon")]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, cols, extrasaction="ignore")
        w.writeheader()
        for (entry, tel), base in zip(parts, _bases(parts)):
            file = (entry.front or entry.rear).name
            gt = [p[0] for p in tel.gps]
            for i, t in enumerate(tel.t):
                row = {"file": file, "t_s": f"{base + t:.3f}", "x": tel.gx[i], "y": tel.gy[i], "z": tel.gz[i],
                       "g_total": f"{(tel.gx[i] ** 2 + tel.gy[i] ** 2 + tel.gz[i] ** 2) ** 0.5:.3f}"}
                row["clock"] = tel.clock[i] if i < len(tel.clock) else _clock(entry, tel, t)
                if i < len(tel.temp):
                    row["temp"], row["volt"] = tel.temp[i], tel.volt[i]
                if i < len(tel.aux):
                    row.update(zip(("E", "M", "EM", "SA", "V", "S"), tel.aux[i]))
                if gt:
                    k = min(max(bisect.bisect_left(gt, t), 0), len(gt) - 1)
                    if k and abs(gt[k - 1] - t) < abs(gt[k] - t):
                        k -= 1
                    if abs(gt[k] - t) <= 2:
                        row["speed_kmh"], row["lat"], row["lon"] = tel.gps[k][3], tel.gps[k][1], tel.gps[k][2]
                w.writerow(row)


def write_files(parts, outdir, gpx=True, csv_=True, csv_gps=True):
    """parts: [(entry, tel)] → список созданных файлов."""
    parts = [(e, t) for e, t in parts if t is not None]
    if not parts:
        raise ValueError("Нет данных для выгрузки (у ролика не найден текстовый поток).")
    outdir = Path(outdir)
    base = parts[0][0].time.strftime("%Y%m%d_%H%M%S") + (f"_x{len(parts)}" if len(parts) > 1 else "")
    out = []
    if gpx:
        p = outdir / f"{base}_track.gpx"
        p.write_text(gpx_text(parts, base), encoding="utf-8")
        out.append(p)
    if csv_:
        p = outdir / f"{base}_data.csv"
        write_csv(p, parts, csv_gps)
        out.append(p)
    return out


def _nearest(times, t):
    """Индекс ближайшего к t элемента отсортированного списка."""
    k = bisect.bisect_left(times, t)
    if k >= len(times) or (k > 0 and abs(times[k - 1] - t) <= abs(times[k] - t)):
        k = max(k - 1, 0)
    return k


def sample_at(tel, t):
    """Значения в момент t: G (суммарное и по осям), скорость и координаты (если есть GPS), время по часам."""
    out = {"g": None, "x": None, "y": None, "z": None, "speed": None, "lat": None, "lon": None, "clock": None}
    if tel.t:
        i = _nearest(tel.t, t)
        out["x"], out["y"], out["z"] = tel.gx[i], tel.gy[i], tel.gz[i]
        out["g"] = (out["x"] ** 2 + out["y"] ** 2 + out["z"] ** 2) ** 0.5
        if i < len(tel.clock):
            out["clock"] = tel.clock[i]
    if tel.gps:
        if getattr(tel, "_gt_n", -1) != len(tel.gps):                 # кэш времён GPS-точек
            tel._gt, tel._gt_n = [p[0] for p in tel.gps], len(tel.gps)
        p = tel.gps[_nearest(tel._gt, t)]
        if abs(p[0] - t) <= 2:
            out["speed"], out["lat"], out["lon"] = p[3], p[1], p[2]
    return out


def write_events_csv(path, entry, tel, marks):
    cols = ["file", "t_s", "clock", "event", "description", "g_total", "speed_kmh"]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        for t, label in sorted(marks):
            s = sample_at(tel, t)
            w.writerow({"file": (entry.front or entry.rear).name, "t_s": f"{t:.3f}",
                        "clock": s["clock"] or _clock(entry, tel, t), "event": label,
                        "description": describe_mark(label),
                        "g_total": "" if s["g"] is None else f"{s['g']:.3f}",
                        "speed_kmh": "" if s["speed"] is None else f"{s['speed']:.0f}"})


def clip_maxima(tel):
    """Максимумы за весь ролик: скорость, суммарное G и модуль ускорения по каждой оси (считаются один раз на ролик)."""
    cached = getattr(tel, "_maxima", None)
    if cached is not None and cached[0] == (len(tel.t), len(tel.gps)):
        return cached[1]
    out = {"speed": max((p[3] for p in tel.gps), default=None), "g": 0.0, "x": 0.0, "y": 0.0, "z": 0.0}
    for x, y, z in zip(tel.gx, tel.gy, tel.gz):
        out["g"] = max(out["g"], (x * x + y * y + z * z) ** 0.5)
        out["x"], out["y"], out["z"] = max(out["x"], abs(x)), max(out["y"], abs(y)), max(out["z"], abs(z))
    tel._maxima = ((len(tel.t), len(tel.gps)), out)
    return out
