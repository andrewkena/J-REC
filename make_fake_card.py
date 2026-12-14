"""Делает тестовую «карту» с пустыми файлами. Пример:
   python make_fake_card.py FAKE_SD            (пустые файлы, только для списка)
   python make_fake_card.py FAKE_SD ролик.avi  (копии реального AVI, можно играть)"""
import shutil, sys
from datetime import datetime, timedelta
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else "FAKE_SD")
sample = Path(sys.argv[2]) if len(sys.argv) > 2 else None
plan = {"NORMAL": "Nor", "GSENSOR": "Gsn", "MANUAL": "Man",
        "P_NORMAL": "P_Nor", "P_GSENSOR": "P_Gsn"}
t0 = datetime(2021, 10, 30, 17, 23, 45)

def make(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(sample, path) if sample else path.touch()

for i, (cat, kind) in enumerate(plan.items()):
    for n in range(4 if cat == "NORMAL" else 2):
        ts = t0 + timedelta(seconds=30 * n + 3600 * i)
        base = ts.strftime("%Y%m%d_%H%M%S")
        make(root / cat / "FRONT" / f"{base}_F_{kind}.AVI")
        make(root / cat / "REAR" / f"{base}_R_{kind}.AVI")
(root / "UPDATE").mkdir(exist_ok=True)
make(root / "NORMAL" / "FRONT" / "20000101_000000_F_Nor_Rst.AVI")   # сброшенные часы
print("готово:", root.resolve())
