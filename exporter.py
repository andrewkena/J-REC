"""Экспорт фото и видео через ffmpeg. Наложение (время, скорость, координаты) делается
субтитрами ASS: один файл на задачу, кадр-в-кадр подпись по секундам."""
import bisect
import math
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path


@dataclass
class Job:
    cmd: list
    cwd: str
    out: Path


def find_ffmpeg(custom=None):
    """Путь из настроек → ZDR_FFMPEG → ffmpeg(.exe) рядом с программой → PATH."""
    from settings import SETTINGS
    custom = SETTINGS.get("ffmpeg_path") if custom is None else custom
    if custom and Path(custom).is_file():
        return str(custom)
    env = os.environ.get("ZDR_FFMPEG")
    if env and shutil.which(env):
        return shutil.which(env)
    here = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    for name in ("ffmpeg.exe", "ffmpeg"):
        if (here / name).is_file():
            return str(here / name)
    return shutil.which("ffmpeg")


def run(job):
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    return subprocess.run(job.cmd, cwd=job.cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", creationflags=flags)


# ---------------------------------------------------------------- наложение
def overlay_text(tel, entry, t):
    i = min(max(bisect.bisect_left(tel.t, t), 0), len(tel.t) - 1) if tel.t else None
    if i is not None and tel.clock:
        clock = tel.clock[i]
    else:
        clock = (entry.time + timedelta(seconds=t)).strftime("%Y-%m-%d %H:%M:%S")
    p = tel.gps_at(t)
    if p and abs(p[0] - t) <= 2:
        return f"{clock}   {p[3]:.0f} км/ч   {p[1]:.6f}, {p[2]:.6f}"
    return f"{clock}   GPS: нет данных"


def _ts(x):
    x = max(0.0, x)
    return f"{int(x // 3600)}:{int(x % 3600 // 60):02d}:{x % 60:05.2f}"


def write_ass(path, lines, res):
    w, h = res
    head = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, "
        "Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,Arial,{round(h * 0.04)},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
        f"0,0,0,0,100,100,0,0,1,2,1,1,{round(h * 0.02)},20,{round(h * 0.02)},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    body = "".join(f"Dialogue: 0,{_ts(a)},{_ts(b)},Default,,0,0,0,,{txt}\n" for a, b, txt in lines)
    Path(path).write_text(head + body, encoding="utf-8")


def _video_lines(tel, entry, t0, t1):
    out = []
    for s in range(int(t0), int(math.ceil(t1))):
        a, b = max(s, t0), min(s + 1, t1)
        if b > a:
            out.append((a - t0, b - t0, overlay_text(tel, entry, max(s, t0))))
    return out


# ---------------------------------------------------------------- задачи
def _base(entry):
    return entry.time.strftime("%Y%m%d_%H%M%S")


def _cams(entry, front, rear):
    cams = []
    if front:
        if not entry.front:
            raise ValueError("Нет файла передней камеры.")
        cams.append(("F", entry.front))
    if rear:
        if not entry.rear:
            raise ValueError("Нет файла задней камеры.")
        cams.append(("R", entry.rear))
    if not cams:
        raise ValueError("Не выбрана ни одна камера.")
    return cams


def photo_jobs(ff, entry, tel, front, rear, t, overlay, outdir, tmp):
    jobs = []
    outdir = Path(outdir)
    for tag, src in _cams(entry, front, rear):
        out = outdir / f"{_base(entry)}_{tag}_{t:.1f}s.jpg"
        cmd = [ff, "-y", "-hide_banner", "-loglevel", "error"] + (["-ss", f"{t:.3f}"] if t > 0.001 else []) + ["-i", str(src)]
        if overlay and tel:
            ass = Path(tmp) / f"ov_photo_{tag}.ass"
            write_ass(ass, [(0, 36000, overlay_text(tel, entry, t))], (1920, 1080))
            cmd += ["-vf", f"subtitles={ass.name}"]
        jobs.append(Job(cmd + ["-frames:v", "1", "-q:v", "2", str(out)], str(tmp), out))
    return jobs


def video_jobs(ff, entry, tel, front, rear, together, t0, t1, overlay, outdir, tmp):
    if t1 <= t0:
        raise ValueError("Конец отрезка должен быть позже начала.")
    cams, outdir, dur = _cams(entry, front, rear), Path(outdir), t1 - t0
    enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "128k"]
    seek = ["-ss", f"{t0:.3f}"] if t0 > 0.001 else []    # «-ss 0» у входа ломает вывод ffmpeg (картинка замирает)
    length = ["-t", f"{dur:.3f}"]          # длина — опция выхода: у входа при -ss 0 ffmpeg её игнорирует
    base = [ff, "-y", "-hide_banner", "-loglevel", "error"]
    use_ov = bool(overlay and tel)
    ass_name = "ov_video.ass"
    jobs = []
    if together and len(cams) == 2:
        if use_ov:
            write_ass(Path(tmp) / ass_name, _video_lines(tel, entry, t0, t1), (2560, 720))
        chain = "[a][b]hstack=inputs=2" + (f",subtitles={ass_name}" if use_ov else "") + "[v]"
        fc = f"[0:v]scale=1280:720[a];[1:v]scale=1280:720[b];{chain}"
        out = outdir / f"{_base(entry)}_FR_{t0:.0f}-{t1:.0f}s.mp4"
        cmd = (base + seek + ["-i", str(cams[0][1])] + seek + ["-i", str(cams[1][1])]
               + ["-filter_complex", fc, "-map", "[v]", "-map", "0:a?"] + length + enc + [str(out)])
        jobs.append(Job(cmd, str(tmp), out))
        return jobs
    for tag, src in cams:
        out = outdir / f"{_base(entry)}_{tag}_{t0:.0f}-{t1:.0f}s.mp4"
        cmd = base + seek + ["-i", str(src)]
        if use_ov:
            name = f"ov_video_{tag}.ass"
            write_ass(Path(tmp) / name, _video_lines(tel, entry, t0, t1), (1920, 1080))
            cmd += ["-vf", f"subtitles={name}"]
        jobs.append(Job(cmd + length + enc + [str(out)], str(tmp), out))
    return jobs


# ---------------------------------------------------------------- несколько роликов подряд
def _concat_lines(parts, durs, bases, gs, ge):
    """Подписи в общей шкале склейки (обрезка по gs..ge делается уже в ffmpeg, на выходе)."""
    out = []
    for (entry, tel), dur, base in zip(parts, durs, bases):
        for s in range(int(math.ceil(dur))):
            a, b = max(base + s, gs), min(base + s + 1, base + dur, ge)
            if b > a:
                out.append((a, b, overlay_text(tel, entry, s)))
    return out


def video_concat_jobs(ff, parts, front, rear, together, t0, t1, overlay, outdir, tmp):
    """parts: [(entry, tel)] подряд идущих роликов (>= 2). t0 — начало в первом ролике,
    t1 — конец в последнем (секунды от начала соответствующего ролика)."""
    if any(tel is None for _, tel in parts):
        raise ValueError("У одного из роликов нет данных о длительности — склейка невозможна.")
    durs = [tel.duration for _, tel in parts]
    bases = [sum(durs[:i]) for i in range(len(durs))]
    gs, ge = t0, bases[-1] + t1
    if ge <= gs:
        raise ValueError("Конец отрезка должен быть позже начала.")
    n, outdir = len(parts), Path(outdir)
    tags = []
    if front:
        tags.append("F")
    if rear:
        tags.append("R")
    if not tags:
        raise ValueError("Не выбрана ни одна камера.")
    srcs = {}
    for tag in tags:
        files = [(e.front if tag == "F" else e.rear) for e, _ in parts]
        for (e, _), f in zip(parts, files):
            if not f:
                raise ValueError(f"У ролика {e.time:%H:%M:%S} нет файла {'передней' if tag == 'F' else 'задней'} камеры.")
        srcs[tag] = files
    enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "128k"]
    trim = ["-ss", f"{gs:.3f}", "-t", f"{ge - gs:.3f}"]       # обрезка на выходе, шкала подписей не сдвигается
    base_cmd = [ff, "-y", "-hide_banner", "-loglevel", "error"]
    stem = _base(parts[0][0]) + f"_x{n}"
    rng = f"{gs:.0f}-{ge:.0f}s"

    def chain(first, tag, audio):
        ins = "".join(f"[{first + i}:v]" + (f"[{first + i}:a]" if audio else "") for i in range(n))
        return f"{ins}concat=n={n}:v=1:a={1 if audio else 0}[{tag}v]" + (f"[{tag}a]" if audio else "")

    def sub(src_label, ass_name):
        return f";[{src_label}]subtitles={ass_name}[v]" if overlay else f";[{src_label}]null[v]"

    ass_lines = _concat_lines(parts, durs, bases, gs, ge) if overlay else None
    if together and len(tags) == 2:
        if overlay:
            write_ass(Path(tmp) / "ov_cat.ass", ass_lines, (2560, 720))
        fc = (chain(0, "f", True) + ";" + chain(n, "r", False)
              + ";[fv]scale=1280:720[a];[rv]scale=1280:720[b];[a][b]hstack=inputs=2[h]" + sub("h", "ov_cat.ass"))
        cmd = base_cmd[:]
        for f in srcs["F"] + srcs["R"]:
            cmd += ["-i", str(f)]
        out = outdir / f"{stem}_FR_{rng}.mp4"
        cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[fa]"] + trim + enc + [str(out)]
        return [Job(cmd, str(tmp), out)]
    jobs = []
    for tag in tags:
        ass = f"ov_cat_{tag}.ass"
        if overlay:
            write_ass(Path(tmp) / ass, ass_lines, (1920, 1080))
        fc = chain(0, "c", True) + sub("cv", ass)
        cmd = base_cmd[:]
        for f in srcs[tag]:
            cmd += ["-i", str(f)]
        out = outdir / f"{stem}_{tag}_{rng}.mp4"
        cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[ca]"] + trim + enc + [str(out)]
        jobs.append(Job(cmd, str(tmp), out))
    return jobs
