"""Окно экспорта: фото и видео (передняя / задняя / обе), отрезок, папка, наложение данных."""
import shutil
import tempfile
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLineEdit, QMessageBox,
                               QProgressDialog, QPushButton, QRadioButton, QVBoxLayout)

import exporter as X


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
    def __init__(self, parent, entry, tel, get_pos, duration):
        super().__init__(parent)
        self.setWindowTitle("Экспорт")
        self.resize(560, 560)
        self.e, self.tel, self.get_pos = entry, tel, get_pos
        dur = max(duration, 1.0)
        can_overlay = tel is not None
        lay = QVBoxLayout(self)

        # --- фото
        self.photo = QGroupBox("Фото")
        self.photo.setCheckable(True)
        self.photo.setChecked(False)
        pf = QFormLayout(self.photo)
        self.pf, self.pr, row = _cams(entry)
        pf.addRow("Камеры", row)
        self.pt = _spin(get_pos(), dur)
        pf.addRow("Момент", self.pt)
        self.po = QCheckBox("Наложить время, скорость и координаты")
        pf.addRow(self.po)
        self.pdir, row = _folder(QStandardPaths.writableLocation(QStandardPaths.PicturesLocation))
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
        self.v0, self.v1 = _spin(0, dur), _spin(dur, dur)
        for label, spin in (("От", self.v0), ("До", self.v1)):
            b = QPushButton("= позиция")
            b.clicked.connect(lambda _, s=spin: s.setValue(min(self.get_pos(), dur)))
            r = QHBoxLayout()
            r.addWidget(spin, 1)
            r.addWidget(b)
            vf.addRow(label, r)
        self.vo = QCheckBox("Наложить время, скорость и координаты")
        vf.addRow(self.vo)
        self.vdir, row = _folder(QStandardPaths.writableLocation(QStandardPaths.MoviesLocation))
        vf.addRow("Папка", row)
        lay.addWidget(self.video)

        if not can_overlay:
            for cb in (self.po, self.vo):
                cb.setEnabled(False)
                cb.setToolTip("Для этого ролика нет данных GPS/времени")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Экспорт")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.start)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _dir(self, edit):
        text = edit.text().strip()
        if not text:
            raise ValueError("Укажите папку для сохранения.")
        p = Path(text)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def start(self):
        if not (self.photo.isChecked() or self.video.isChecked()):
            QMessageBox.information(self, "Экспорт", "Отметьте «Фото» и/или «Видео».")
            return
        ff = X.find_ffmpeg()
        if not ff:
            QMessageBox.warning(
                self, "ffmpeg не найден",
                "Для экспорта нужен ffmpeg.\nУстановите его командой:\n    winget install Gyan.FFmpeg\n"
                "затем перезапустите PyCharm и приложение.")
            return
        tmp = tempfile.mkdtemp(prefix="zdr035_")
        jobs = []
        try:
            if self.photo.isChecked():
                jobs += X.photo_jobs(ff, self.e, self.tel, self.pf.isChecked(), self.pr.isChecked(),
                                     self.pt.value(), self.po.isChecked(), self._dir(self.pdir), tmp)
            if self.video.isChecked():
                jobs += X.video_jobs(ff, self.e, self.tel, self.vf.isChecked(), self.vr.isChecked(),
                                     self.vtog.isChecked(), self.v0.value(), self.v1.value(),
                                     self.vo.isChecked(), self._dir(self.vdir), tmp)
        except (ValueError, OSError) as ex:
            shutil.rmtree(tmp, ignore_errors=True)
            QMessageBox.warning(self, "Экспорт", str(ex))
            return
        self._tmp, self._jobs = tmp, jobs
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
        box = QMessageBox(QMessageBox.Information, "Готово", f"Сохранено файлов: {len(self._jobs)}", parent=self)
        open_btn = box.addButton("Открыть папку", QMessageBox.AcceptRole)
        box.addButton("Закрыть", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._jobs[0].out.parent)))
        self.accept()
