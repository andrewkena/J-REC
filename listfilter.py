"""Фильтры списка записей (без Qt — чтобы можно было проверять отдельно)."""


def matches(entry, note="", category="Все", kind=None, flag=None, dates=None, query=""):
    """category: «Все» или имя папки; kind: код типа или None; flag: None / «*» (любой флаг) / код флага;
    dates: (с, по) включительно или None; query: подстрока в тексте метки без учёта регистра."""
    if category != "Все" and entry.category != category:
        return False
    if kind and entry.kind != kind:
        return False
    if flag == "*":
        if not entry.flags:
            return False
    elif flag and flag not in entry.flags:
        return False
    if dates and not (dates[0] <= entry.time.date() <= dates[1]):
        return False
    q = query.strip().casefold()
    return not q or q in note.casefold()


def date_bounds(entries):
    """(самая ранняя, самая поздняя) дата; записи со сброшенными часами не учитываются, если есть другие."""
    pool = [e for e in entries if e.time_reliable] or list(entries)
    if not pool:
        return None
    days = [e.time.date() for e in pool]
    return min(days), max(days)
