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


def find_ffmpeg():
    return os.environ.get("ZDR_FFMPEG") or shutil.which("ffmpeg")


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
