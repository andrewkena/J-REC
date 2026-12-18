"""Копирование записей с карты на диск: структура папок сохраняется (копию можно открыть в J-REC как обычную карту),
уже скопированное пропускается (можно прервать и продолжить), после копирования проверяется размер, а по желанию — SHA-256."""
import hashlib
import shutil
from pathlib import Path

CHUNK = 1 << 20
EVENT_KINDS = ("Gsn", "Man", "Rea", "P_Gsn")          # записи по событию и ручные


class _Cancel(Exception):
    pass


def dest_path(src, root, dest):
    try:
        rel = Path(src).relative_to(root)
    except ValueError:                                # файл вне корня карты — берём «папка/камера/файл»
        src = Path(src)
        rel = Path(src.parent.parent.name) / src.parent.name / src.name
    return Path(dest) / rel


def build_plan(entries, root, dest):
    """[(источник, назначение)] для передней и задней камер каждой записи, без повторов."""
    plan, seen = [], set()
    for e in entries:
        for src in (e.front, e.rear):
            if src and src not in seen:
                seen.add(src)
                plan.append((Path(src), dest_path(src, root, dest)))
    return plan


def plan_size(plan):
    total = 0
    for src, _ in plan:
        try:
            total += src.stat().st_size
        except OSError:
            pass
    return total


def free_space(path):
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def inside(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def _file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_plan(plan, progress=None, cancelled=lambda: False, verify_hash=False):
    """Копирует по плану. progress(сделано_байт, всего_байт, имя_файла). Возвращает словарь с итогами."""
    stats = {"copied": 0, "skipped": 0, "failed": [], "cancelled": False, "bytes": 0}
    total, done = plan_size(plan), 0

    def report(n, name):
        if progress:
            progress(n, total, name)

    for src, dst in plan:
        if cancelled():
            stats["cancelled"] = True
            break
        base, tmp = done, dst.with_name(dst.name + ".part")
        try:
            size = src.stat().st_size
            if dst.exists() and dst.stat().st_size == size:           # уже скопирован раньше
                stats["skipped"] += 1
                done = base + size
                report(done, src.name)
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            h, got = (hashlib.sha256() if verify_hash else None), 0
            with open(src, "rb") as fi, open(tmp, "wb") as fo:
                for chunk in iter(lambda: fi.read(CHUNK), b""):
                    if cancelled():
                        raise _Cancel
                    fo.write(chunk)
                    got += len(chunk)
                    if h:
                        h.update(chunk)
                    report(base + got, src.name)
            if tmp.stat().st_size != size:
                raise OSError("размер копии не совпал с оригиналом")
            if h and _file_hash(tmp) != h.hexdigest():
                raise OSError("контрольная сумма не совпала")
            tmp.replace(dst)
            shutil.copystat(src, dst)                                  # время файла сохраняем
            stats["copied"] += 1
            stats["bytes"] += size
            done = base + size
        except _Cancel:
            stats["cancelled"] = True
            tmp.unlink(missing_ok=True)
            break
        except OSError as ex:
            stats["failed"].append((src.name, str(ex)))
            tmp.unlink(missing_ok=True)
            try:
                done = base + src.stat().st_size
            except OSError:
                done = base
    return stats
