"""Отметки событий по данным ролика: флаги регистратора (поля E, M, EM) и пороги по G и скорости.
Пороги берутся из настроек (формат полей E/M/EM пока не расшифрован)."""
import math

from settings import SETTINGS

MIN_GAP = 2.0         # минимум между однотипными отметками, с


DEVICE_FIELDS = ((0, "Gsn"), (1, "Man"), (2, "EM"))      # индекс в tel.aux: E, M, EM; 255 = «нет события»


def device_events(tel):
    """Отметки самого регистратора: поле E ≠ 255 — удар (Gsn), M ≠ 255 — ручная запись (Man), EM — пока неясно.
    Подряд идущие и близкие импульсы объединяются в одну отметку."""
    out = []
    for idx, label in DEVICE_FIELDS:
        last = -1e9
        for t, a in zip(tel.t, tel.aux):
            if a[idx] != 255:
                if t - last >= MIN_GAP:
                    out.append((t, label))
                last = t
    return out


def detect(tel, kind=None):
    """Возвращает [(время_с, метка)]: «Gsn», «Man», «EM» (регистратор), «Gпик», «Торм.» (пороги),
    «Gmax» (запись по удару, где нет ни того ни другого)."""
    out = []
    if not tel or not tel.t:
        return out
    dev = device_events(tel) if tel.aux else []
    g_peak, brake_drop = SETTINGS.get("g_peak"), SETTINGS.get("brake_drop")
    brake_window = SETTINGS.get("brake_window")
    mags = [math.sqrt(a * a + b * b + c * c) for a, b, c in zip(tel.gx, tel.gy, tel.gz)]
    i, last = 0, -1e9
    while i < len(mags):
        if mags[i] >= g_peak:
            j, best = i, i
            while j < len(mags) and mags[j] >= g_peak:
                if mags[j] > mags[best]:
                    best = j
                j += 1
            near_dev = any(lbl == "Gsn" and abs(t - tel.t[best]) <= 1.5 for t, lbl in dev)
            if tel.t[best] - last >= MIN_GAP and not near_dev:     # удар уже отмечен регистратором
                out.append((tel.t[best], "Gпик"))
                last = tel.t[best]
            i = j
        else:
            i += 1
    sp, last = [(p[0], p[3]) for p in tel.gps], -1e9
    for k, (t, v) in enumerate(sp):
        if t - last < MIN_GAP:
            continue
        j = k + 1
        while j < len(sp) and sp[j][0] - t <= brake_window:
            if v - sp[j][1] >= brake_drop:
                out.append((t, "Торм."))
                last = t
                break
            j += 1
    if kind in ("Gsn", "P_Gsn") and not any(lbl in ("Gпик", "Gsn") for _, lbl in out + dev):
        k = max(range(len(mags)), key=mags.__getitem__)
        out.append((tel.t[k], "Gmax"))
    return sorted(dev + out)
