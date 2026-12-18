"""Генератор иконки J-REC (вид на дорогу + красная точка REC).
Нужен только для разработки (matplotlib, Pillow): python tools/make_icon.py
Создаёт: icon.ico (в корне, его берёт build_exe.py), icon/icon.png и appicon.py (иконка окна, встроена в код)."""
import base64
import io
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Circle, FancyBboxPatch, PathPatch, Polygon, Rectangle
from matplotlib.path import Path as MPath
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
PT = 72 / 256 * 4                 # единица рисунка (из 256) в пунктах при figsize=4in, dpi=256
RED = "#ff3b30"


def render(simple=False):
    """Иконка 1024x1024 RGBA. simple=True — упрощённая версия для размеров до 32 px."""
    fig = plt.figure(figsize=(4, 4), dpi=256)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 256)
    ax.set_ylim(256, 0)
    ax.axis("off")
    fig.patch.set_alpha(0)
    sq = FancyBboxPatch((10, 10), 236, 236, boxstyle="round,pad=0,rounding_size=54", fc="none", ec="none")
    ax.add_patch(sq)
    top, bot = np.array(matplotlib.colors.to_rgb("#1b2f57")), np.array(matplotlib.colors.to_rgb("#4a8be0"))
    t = np.linspace(0, 1, 256)[:, None, None]
    im = ax.imshow(np.repeat(top * (1 - t) + bot * t, 256, axis=1), extent=[0, 256, 256, 0], zorder=1)
    im.set_clip_path(sq)
    horizon = 124 if simple else 130
    ax.add_patch(Rectangle((0, horizon), 256, 256 - horizon, fc="#1d2a3a", ec="none", zorder=2, clip_path=sq))
    half = 122 if simple else 108                                        # половина ширины дороги внизу
    ax.add_patch(Polygon([(128, horizon), (128 + half, 256), (128 - half, 256)], closed=True,
                         fc="#3b4252", ec="none", zorder=3, clip_path=sq))
    dashes = ((152, 176), (196, 246)) if simple else ((140, 150), (160, 180), (194, 232))
    for y0, y1 in dashes:                                                # штрихи разметки: ближе — крупнее
        k0, k1 = (y0 - horizon) / (256 - horizon), (y1 - horizon) / (256 - horizon)
        w0, w1 = (3 + 12 * k0, 3 + 12 * k1) if simple else (2 + 9 * k0, 2 + 9 * k1)
        ax.add_patch(Polygon([(128 - w0, y0), (128 + w0, y0), (128 + w1, y1), (128 - w1, y1)], closed=True,
                             fc="white", ec="none", zorder=4, clip_path=sq))
    for sign in (-1, 1):                                                 # края дороги
        ln = PathPatch(MPath([(128, horizon), (128 + sign * half, 256)], [MPath.MOVETO, MPath.LINETO]), fc="none",
                       ec="#f2f2f2", lw=(10 if simple else 5) * PT, capstyle="butt", zorder=4)
        ax.add_patch(ln)
        ln.set_clip_path(sq)
    r = 23 if simple else 18
    cx, cy = (200, 60) if simple else (202, 62)
    ax.add_patch(Circle((cx, cy), r + (7 if simple else 6), fc="white", ec="none", zorder=20))   # красная точка REC
    ax.add_patch(Circle((cx, cy), r, fc=RED, ec="none", zorder=21))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", transparent=True, dpi=256)
    plt.close(fig)
    return Image.open(buf).convert("RGBA")


def main():
    full, simple = render(False), render(True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    frames = {s: (simple if s <= 32 else full).resize((s, s), Image.LANCZOS) for s in sizes}
    big = frames[256]
    big.save(ROOT / "icon.ico", format="ICO", sizes=[(s, s) for s in sizes], append_images=[frames[s] for s in sizes if s != 256])
    (ROOT / "icon").mkdir(exist_ok=True)
    full.resize((512, 512), Image.LANCZOS).save(ROOT / "icon" / "icon.png", optimize=True)
    buf = io.BytesIO()
    full.resize((128, 128), Image.LANCZOS).save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    lines = "\n".join(f'    "{b64[i:i + 100]}"' for i in range(0, len(b64), 100))
    (ROOT / "appicon.py").write_text(
        '"""Иконка окна J-REC (PNG 128x128, встроена в код — рядом с программой отдельные файлы не нужны).\n'
        'Создаётся командой: python tools/make_icon.py"""\nimport base64\n\n_PNG = (\n' + lines + "\n)\n\n\n"
        "def app_icon():\n"
        "    from PySide6.QtCore import QByteArray, Qt\n"
        "    from PySide6.QtGui import QIcon, QPixmap\n"
        "    px = QPixmap()\n"
        "    px.loadFromData(QByteArray(base64.b64decode(_PNG)), \"PNG\")\n"
        "    icon = QIcon()\n"
        "    for size in (16, 24, 32, 48, 64, 128):\n"
        "        icon.addPixmap(px.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))\n"
        "    return icon\n", encoding="utf-8")
    print("готово: icon.ico, icon/icon.png, appicon.py")


if __name__ == "__main__":
    main()
