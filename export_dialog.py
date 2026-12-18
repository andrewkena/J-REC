"""Окно экспорта: фото, видео (одна/обе камеры, отрезок, склейка роликов) и данные (GPX/CSV)."""
import shutil
import tempfile
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QProgressDialog, QPushButton, QRadioButton, QSpinBox, QVBoxLayout)

import datafmt
import exporter as X
from settings import SETTINGS
from telemetry import load_telemetry


class Worker(QThread):
    done = Signal(bool, str)

    def __init__(self, jobs):
        super().__init__()
        self.jobs = jobs

    def run(self):
        for j in self.jobs:
            try:
                r = X.run(j)
            except OSError as ex:
                self.done.emit(False, str(ex))
                return
            if r.returncode != 0:
                self.done.emit(False, f"{j.out.name}:\n{r.stderr[-1200:]}")
                return
        self.done.emit(True, "")


def _cams(entry):
    f, r = QCheckBox("Передняя"), QCheckBox("Задняя")
    for box, path in ((f, entry.front), (r, entry.rear)):
        box.setEnabled(bool(path))
        box.setChecked(bool(path))
    row = QHBoxLayout()
    row.addWidget(f)
    row.addWidget(r)
    row.addStretch(1)
    return f, r, row


def _folder(default):
    edit, btn, row = QLineEdit(default), QPushButton("Обзор…"), QHBoxLayout()

    def pick():
        d = QFileDialog.getExistingDirectory(btn, "Папка для сохранения", edit.text())
        if d:
            edit.setText(d)

    btn.clicked.connect(pick)
    row.addWidget(edit, 1)
    row.addWidget(btn)
    return edit, row


def _spin(value, hi):
    s = QDoubleSpinBox()
    s.setRange(0, hi)
    s.setDecimals(1)
    s.setSuffix(" с")
    s.setValue(min(max(value, 0), hi))
    return s


class ExportDialog(QDialog):
    def __init__(self, parent, entry, tel, get_pos, duration, following=()):
        """following — следующие по времени ролики (для склейки)."""
        super().__init__(parent)
        self.setWindowTitle("Экспорт")
        self.resize(580, 760)
        self.e, self.tel, self.get_pos = entry, tel, get_pos
        self.following = list(following)
        self._tels = {entry.key: tel}
        self.dur = max(duration, 1.0)
        movies = QStandardPaths.writableLocation(QStandardPaths.MoviesLocation)
        lay = QVBoxLayout(self)

        # --- склейка (видео и данные)
        top = QHBoxLayout()
        top.addWidget(QLabel("Склеить с следующими роликами (видео и данные):"))
        self.cat = QSpinBox()
        self.cat.setRange(0, len(self.following))
        self.cat.setEnabled(bool(self.following))
        self.cat.valueChanged.connect(self._cat_changed)
        top.addWidget(self.cat)
        top.addStretch(1)
        lay.addLayout(top)

        # --- фото
        self.photo = QGroupBox("Фото")
        self.photo.setCheckable(True)
        self.photo.setChecked(False)
        pf = QFormLayout(self.photo)
        self.pf, self.pr, row = _cams(entry)
        pf.addRow("Камеры", row)
        self.pt = _spin(get_pos(), self.dur)
        pf.addRow("Момент", self.pt)
        self.po = QCheckBox("Наложить время, скорость и координаты")
        pf.addRow(self.po)
        self.pdir, row = _folder(SETTINGS.get("photo_dir") or
                                 QStandardPaths.writableLocation(QStandardPaths.PicturesLocation))
        pf.addRow("Папка", row)
        lay.addWidget(self.photo)

        # --- видео
        self.video = QGroupBox("Видео")
        self.video.setCheckable(True)
        self.video.setChecked(True)
        vf = QFormLayout(self.video)
        self.vf, self.vr, row = _cams(entry)
        vf.addRow("Камеры", row)
        self.vsep = QRadioButton("Каждая камера отдельным файлом")
        self.vtog = QRadioButton("Обе вместе (рядом, один файл)")
        self.vsep.setChecked(True)
        vf.addRow(self.vsep)
        vf.addRow(self.vtog)
        self.v0, self.v1 = _spin(0, self.dur), _spin(self.dur, self.dur)
        self.v1_label = QLabel("До")
        for label, spin in (("От", self.v0), (self.v1_label, self.v1)):
            b = QPushButton("= позиция")
            b.clicked.connect(lambda _, s=spin: s.setValue(min(self.get_pos(), s.maximum())))
            r = QHBoxLayout()
            r.addWidget(spin, 1)
            r.addWidget(b)
            vf.addRow(label, r)
        self.vo = QCheckBox("Наложить время, скорость и координаты")
        vf.addRow(self.vo)
        self.vdir, row = _folder(SETTINGS.get("video_dir") or movies)
        vf.addRow("Папка", row)
        lay.addWidget(self.video)

        # --- данные
        self.data = QGroupBox("Данные")
        self.data.setCheckable(True)
        self.data.setChecked(False)
        df = QFormLayout(self.data)
        self.dg = QCheckBox("Трек GPX (с событиями)")
        self.dc = QCheckBox("Таблица CSV (G-сенсор, скорость, T, V, поля E/M/EM/SA/V/S)")
        self.dcg = QCheckBox("В CSV — с координатами")
        self.dg.setChecked(True)
        self.dc.setChecked(True)
        self.dcg.setChecked(True)
        for w in (self.dg, self.dc, self.dcg):
            df.addRow(w)
        self.ddir, row = _folder(SETTINGS.get("video_dir") or movies)
        df.addRow("Папка", row)
        df.addRow(QLabel("<small>Данные выгружаются целиком по ролику (или по склеенным роликам).</small>"))
        lay.addWidget(self.data)

        if tel is None:
            for cb in (self.po, self.vo):
                cb.setEnabled(False)
                cb.setToolTip("Для этого ролика нет данных GPS/времени")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Экспорт")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.start)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    # --- склейка
    def _tel_of(self, e):
        if e.key not in self._tels:
            self._tels[e.key] = load_telemetry(e)
        return self._tels[e.key]

    def _parts(self):
        return [(self.e, self.tel)] + [(f, self._tel_of(f)) for f in self.following[:self.cat.value()]]

    def _cat_changed(self, n):
        if n == 0:
            self.v1_label.setText("До")
            last_dur = self.dur
        else:
            tel = self._tel_of(self.following[n - 1])
            last_dur = tel.duration if tel else self.dur
            self.v1_label.setText(f"До (в последнем из {n + 1} роликов)")
        self.v1.setRange(0, last_dur)
        self.v1.setValue(last_dur)

    # --- запуск
    def _dir(self, edit):
        text = edit.text().strip()
        if not text:
            raise ValueError("Укажите папку для сохранения.")
        p = Path(text)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def start(self):
        if not (self.photo.isChecked() or self.video.isChecked() or self.data.isChecked()):
            QMessageBox.information(self, "Экспорт", "Отметьте «Фото», «Видео» и/или «Данные».")
            return
        need_ffmpeg = self.photo.isChecked() or self.video.isChecked()
        ff = X.find_ffmpeg() if need_ffmpeg else None
        if need_ffmpeg and not ff:
            QMessageBox.warning(
                self, "ffmpeg не найден",
                "Для экспорта фото и видео нужен ffmpeg.\nУстановите его командой:\n    winget install Gyan.FFmpeg\n"
                "или укажите путь в «Настройках».")
            return
        tmp = tempfile.mkdtemp(prefix="zdr035_")
        jobs, written = [], []
        try:
            parts = self._parts()
            if self.photo.isChecked():
                jobs += X.photo_jobs(ff, self.e, self.tel, self.pf.isChecked(), self.pr.isChecked(),
                                     self.pt.value(), self.po.isChecked(), self._dir(self.pdir), tmp)
            if self.video.isChecked():
                args = (self.vf.isChecked(), self.vr.isChecked(), self.vtog.isChecked(),
                        self.v0.value(), self.v1.value(), self.vo.isChecked(), self._dir(self.vdir), tmp)
                if len(parts) > 1:
                    jobs += X.video_concat_jobs(ff, parts, *args)
                else:
                    jobs += X.video_jobs(ff, self.e, self.tel, *args)
            if self.data.isChecked():
                written += datafmt.write_files(parts, self._dir(self.ddir), self.dg.isChecked(),
                                               self.dc.isChecked(), self.dcg.isChecked())
        except (ValueError, OSError) as ex:
            shutil.rmtree(tmp, ignore_errors=True)
            QMessageBox.warning(self, "Экспорт", str(ex))
            return
        self._tmp, self._jobs, self._written = tmp, jobs, written
        if not jobs:                                   # только данные — ffmpeg не нужен
            shutil.rmtree(tmp, ignore_errors=True)
            self._done_box()
            return
        self.prog = QProgressDialog("Экспорт…", None, 0, 0, self)
        self.prog.setWindowModality(Qt.WindowModal)
        self.prog.setMinimumDuration(0)
        self.prog.setCancelButton(None)
        self.prog.show()
        self.worker = Worker(jobs)
        self.worker.done.connect(self._finished)
        self.worker.start()

    def _finished(self, ok, msg):
        self.prog.close()
        shutil.rmtree(self._tmp, ignore_errors=True)
        if not ok:
            QMessageBox.critical(self, "Ошибка ffmpeg", msg)
            return
        self._done_box()

    def _done_box(self):
        files = self._written + [j.out for j in self._jobs]
        box = QMessageBox(QMessageBox.Information, "Готово", f"Сохранено файлов: {len(files)}", parent=self)
        open_btn = box.addButton("Открыть папку", QMessageBox.AcceptRole)
        box.addButton("Закрыть", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(files[0].parent)))
        self.accept()
