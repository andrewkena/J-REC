"""Автоматические отметки событий по данным ролика.
Пороги подобраны на глаз (формат полей E/M/EM пока не расшифрован) — позже вынесем в настройки."""
import math

G_PEAK = 0.6          # порог |a|, g
BRAKE_DROP = 15.0     # падение скорости, км/ч
BRAKE_WINDOW = 2.0    # за сколько секунд
MIN_GAP = 2.0         # минимум между однотипными отметками, с


def detect(tel, kind=None):
    """Возвращает [(время_с, метка)]: «Gпик», «Торм.», а для записей по удару ещё «Gmax»."""
    out = []
    if not tel or not tel.t:
        return out
    mags = [math.sqrt(a * a + b * b + c * c) for a, b, c in zip(tel.gx, tel.gy, tel.gz)]
    i, last = 0, -1e9
    while i < len(mags):
        if mags[i] >= G_PEAK:
            j, best = i, i
            while j < len(mags) and mags[j] >= G_PEAK:
                if mags[j] > mags[best]:
                    best = j
                j += 1
            if tel.t[best] - last >= MIN_GAP:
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
        while j < len(sp) and sp[j][0] - t <= BRAKE_WINDOW:
            if v - sp[j][1] >= BRAKE_DROP:
                out.append((t, "Торм."))
                last = t
                break
            j += 1
    if kind in ("Gsn", "P_Gsn") and not any(lbl == "Gпик" for _, lbl in out):
        k = max(range(len(mags)), key=mags.__getitem__)
        out.append((tel.t[k], "Gmax"))
    return sorted(out)
