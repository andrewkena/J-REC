"""Полоса дня: геометрия шкалы, засечки и поиск ролика по времени (без Qt, чтобы можно было проверять отдельно)."""

# цвета поездок: без красного, синего и оранжевого — они заняты метками событий
PALETTE = ["#26a69a", "#8e24aa", "#8d6e63", "#78909c", "#9e9d24", "#5c6bc0", "#00838f", "#6d4c41"]
MINOR_COLOR = "#f57c00"                                  # «гистограмма» пиков G и торможений
IMPORTANT = ("Gsn", "Man", "SDExit", "c", "s")        # эти метки рисуем высокими, остальные — короткими


def sod(dt):
    """Секунды от полуночи."""
    return dt.hour * 3600 + dt.minute * 60 + dt.second + dt.microsecond / 1e6


def day_layout(trips):
    """Диапазон оси, отрезки поездок и события для поездок одного дня."""
    if not trips:
        return None
    segs = [(sod(t.start), min(sod(t.end) if t.end.date() == t.start.date() else 86400.0, 86400.0), i)
            for i, t in enumerate(trips)]
    t0 = max(0.0, (min(s for s, _, _ in segs) - 300) // 3600 * 3600)
    t1 = min(86400.0, -(-(max(e for _, e, _ in segs) + 300) // 3600) * 3600)
    if t1 - t0 < 3600:
        t1 = min(86400.0, t0 + 3600)
        t0 = max(0.0, t1 - 3600)
    events = []
    for tr in trips:
        for _entry, s in tr.items:
            base = sod(s.start_dt)
            for t, label in s.marks:
                events.append((base + t, label, label in IMPORTANT))
    return {"t0": t0, "t1": t1, "segs": segs, "events": sorted(events)}


def ticks(t0, t1):
    """[(секунда, подписывать_ли)] — засечки шкалы."""
    span = t1 - t0
    minor = 600 if span <= 7200 else 1800 if span <= 21600 else 3600
    major = 3600 if span <= 43200 else 7200
    out, t = [], t0
    while t <= t1 + 1e-6:
        out.append((t, t % major == 0))
        t += minor
    return out


def minor_density(events, t0, t1, width_px, bucket_px=3):
    """Сколько мелких событий (не «важных») попадает в каждый столбик шириной bucket_px пикселей."""
    n = max(1, int(width_px // bucket_px))
    counts, span = [0] * n, (t1 - t0) or 1.0
    for t, _label, important in events:
        if not important and t0 <= t <= t1:
            counts[min(n - 1, int((t - t0) / span * n))] += 1
    return counts


def locate(trips, sec, tol=3.0):
    """Ролик, на который указывает момент sec (секунды от полуночи): (entry, смещение_в_ролике) или None."""
    best, best_d = None, None
    for tr in trips:
        for entry, s in tr.items:
            a = sod(s.start_dt)
            b = a + s.duration
            d = 0.0 if a <= sec <= b else min(abs(sec - a), abs(sec - b))
            if best_d is None or d < best_d:
                best, best_d = (entry, min(max(sec - a, 0.0), s.duration)), d
    return best if best is not None and best_d <= tol else None


def nearest_event(events, sec, tol):
    """Ближайшее событие в пределах tol секунд: (время, метка) или None."""
    best = None
    for t, label, _imp in events:
        d = abs(t - sec)
        if d <= tol and (best is None or d < best[0]):
            best = (d, t, label)
    return (best[1], best[2]) if best else None


def hms(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"
