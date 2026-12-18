"""Сборка J-REC для Windows.
   pip install pyinstaller
   python build_exe.py              — папка dist\\J-REC\\J-REC.exe и zip рядом
   python build_exe.py --console    — с чёрным окном консоли (чтобы видеть ошибки)
   python build_exe.py --dry-run    — только показать, что будет запущено"""
import re
import shutil
import sys
import tempfile
from pathlib import Path

import app_info

ROOT = Path(__file__).resolve().parent


def version_tuple():
    nums = [int(x) for x in re.findall(r"\d+", app_info.VERSION)][:4]
    return tuple(nums + [0] * (4 - len(nums)))


def version_file_text():
    v = version_tuple()
    s = ".".join(map(str, v))
    return f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', '{app_info.AUTHOR}'),
      StringStruct('FileDescription', '{app_info.NAME}'),
      StringStruct('FileVersion', '{s}'),
      StringStruct('InternalName', '{app_info.NAME}'),
      StringStruct('OriginalFilename', '{app_info.NAME}.exe'),
      StringStruct('ProductName', '{app_info.NAME}'),
      StringStruct('ProductVersion', '{s}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def build_args(version_path, console):
    args = [
        str(ROOT / "main.py"),
        "--name", app_info.NAME,
        "--noconfirm", "--clean",
        "--onedir",                                   # onefile с QtWebEngine медленный и чаще ругается антивирус
        "--console" if console else "--windowed",
        "--version-file", str(version_path),
        "--collect-data", "pyqtgraph",
        "--hidden-import", "PySide6.QtSvg",
        "--hidden-import", "PySide6.QtWebEngineCore",
    ]
    if (ROOT / "icon.ico").exists():
        args += ["--icon", str(ROOT / "icon.ico")]
    return args


def main():
    console, dry = "--console" in sys.argv, "--dry-run" in sys.argv
    vf = Path(tempfile.mkdtemp()) / "version_info.txt"
    vf.write_text(version_file_text(), encoding="utf-8")
    args = build_args(vf, console)
    if dry:
        print("pyinstaller", " ".join(args))
        return
    if sys.platform != "win32":
        print("Внимание: .exe собирается только на Windows.")
    import PyInstaller.__main__ as pyi
    pyi.run(args)
    out = ROOT / "dist" / app_info.NAME
    if out.is_dir():
        zip_base = ROOT / "dist" / f"{app_info.NAME}-{app_info.VERSION}-win64"
        shutil.make_archive(str(zip_base), "zip", root_dir=out.parent, base_dir=out.name)
        print(f"\nГотово: {out / (app_info.NAME + '.exe')}\nАрхив:  {zip_base}.zip")


if __name__ == "__main__":
    main()
