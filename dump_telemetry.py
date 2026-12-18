"""Выгрузка записей из текстового потока роликов в CSV — чтобы разобрать поля E, M, EM, SA, V, S.
   python dump_telemetry.py E:\\GSENSOR\\FRONT                  (папка целиком или отдельные файлы)
   python dump_telemetry.py ролик.avi другой.avi --out dump.csv
По умолчанию координаты в CSV НЕ попадают (--with-gps добавляет их).
Работает и с обрезками файлов (head/tail): тогда время t не определено."""
import argparse
import csv
import re
import sys
from pathlib import Path

import telemetry as T

COLS = ["file", "n", "t", "stamp", "x", "y", "z", "temp", "volt", "fix", "kmh",
        "E", "M", "EM", "SA", "V", "S", "lat", "lon", "raw"]
WATCH = ("E", "M", "EM", "SA", "V")          # поля, которые в обычной записи постоянны
RAW_RX = re.compile(rb"ZDR035:[\x20-\x7e]{40,200}")


def collect(paths):
    out = []
    for p in map(Path, paths):
        if p.is_dir():
            out += sorted(f for f in p.rglob("*") if f.suffix.lower() == ".avi")
        elif p.exists():
            out.append(p)
        else:
            print("нет такого пути:", p)
    return out


def records(path):
    """[(t или None, сырые байты записи)]"""
    res = T.read_avi_text(path)
    if res:
        fps, _, chunks = res
        return [(fr / fps, raw) for fr, raw in chunks]
    return [(None, m.group()) for m in RAW_RX.finditer(Path(path).read_bytes())]   # обрезок файла


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--out", default="dump.csv")
    ap.add_argument("--with-gps", action="store_true")
    a = ap.parse_args()
    files = collect(a.paths)
    if not files:
        sys.exit("файлы не найдены")
    with open(a.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, COLS, extrasaction="ignore")
        w.writeheader()
        for f in files:
            recs = records(f)
            prev, changes, bad, s_vals = {}, [], 0, []
            for n, (t, raw) in enumerate(recs):
                r = T.parse_record(raw)
                row = {"file": f.name, "n": n, "t": "" if t is None else f"{t:.3f}"}
                if r is None:
                    bad += 1
                    row["raw"] = raw.decode("latin-1").strip("\x00 ")
                else:
                    row.update(stamp=r["stamp"], x=r["x"], y=r["y"], z=r["z"], temp=r["temp"], volt=r["volt"],
                               fix=r["fix"], kmh=r["kmh"], E=r["e"], M=r["m"], EM=r["em"], SA=r["sa"],
                               V=r["v"], S=r["s"])
                    if a.with_gps:
                        row.update(lat=r["lat"], lon=r["lon"])
                    for k in WATCH:
                        v = row[k]
                        if k in prev and prev[k] != v:
                            changes.append((row["t"] or f"#{n}", k, prev[k], v))
                        prev[k] = v
                    s_vals.append(r["s"])
                w.writerow(row)
            ok = len(recs) - bad
            print(f"{f.name}: записей {len(recs)}, разобрано {ok}, не разобрано {bad}")
            if ok:
                print("  постоянные поля:", {k: prev[k] for k in WATCH if k not in {c[1] for c in changes}})
                print("  S: от", min(s_vals), "до", max(s_vals))
            for t, k, old, new in changes[:12]:
                print(f"  изменение {k}: {old} -> {new} (t={t})")
            if len(changes) > 12:
                print(f"  … ещё изменений: {len(changes) - 12}")
    print("CSV:", a.out)


if __name__ == "__main__":
    main()
