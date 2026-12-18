"""Окно «Копия карты»: сохранить записи с карты памяти на диск."""
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QUrl, Qt, QThread, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QProgressBar, QPushButton, QRadioButton, QVBoxLayout)

import backup as B


def fmt_size(n):
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if n < 1024 or unit == "ГБ":
            return f"{n:.0f} {unit}" if unit == "Б" else f"{n:.1f} {unit}"
        n /= 1024


class CopyWorker(QThread):
    progress = Signal(object, object, str)
    done = Signal(object)

    def __init__(self, plan, verify):
        super().__init__()
        self.plan, self.verify, self._cancel = plan, verify, False

    def cancel(self):
        self._cancel = True

    def run(self):
        stats = B.copy_plan(self.plan, progress=lambda d, t, n: self.progress.emit(d, t, n),
                            cancelled=lambda: self._cancel, verify_hash=self.verify)
        self.done.emit(stats)


class BackupDialog(QDialog):
    def __init__(self, parent, root, all_entries, shown_entries, default_dir=""):
        super().__init__(parent)
        self.setWindowTitle("Копия карты на диск")
        self.resize(560, 420)
        self.root, self.worker, self.chosen_dir = Path(root), None, default_dir
        events = [e for e in all_entries if e.kind in B.EVENT_KINDS]
        self.scopes = [("shown", "Показанные в списке сейчас", shown_entries),
                       ("events", "Только события и ручные записи (удар, кнопка, сзади)", events),
                       ("all", "Всё с карты", list(all_entries))]
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Что копировать</b>"))
        self.radios = []
        for key, title, ents in self.scopes:
            r = QRadioButton(f"{title} — {len(ents)}")
            r.setEnabled(bool(ents))
            r.toggled.connect(self.refresh)
            lay.addWidget(r)
            self.radios.append(r)
        next((r for r, s in zip(self.radios, self.scopes) if s[2]), self.radios[0]).setChecked(True)

        lay.addWidget(QLabel("<b>Куда</b>"))
        row = QHBoxLayout()
        self.dir_edit = QLineEdit(default_dir or QStandardPaths.writableLocation(QStandardPaths.MoviesLocation))
        self.dir_edit.textChanged.connect(self.refresh)
        pick = QPushButton("Обзор…")
        pick.clicked.connect(self.pick_dir)
        row.addWidget(self.dir_edit, 1)
        row.addWidget(pick)
        lay.addLayout(row)
        self.verify = QCheckBox("Проверять контрольную сумму после копирования (надёжнее, но дольше)")
        lay.addWidget(self.verify)
        lay.addWidget(QLabel("<small>Структура папок карты сохраняется, поэтому копию можно открыть в J-REC как обычную карту. "
                             "Уже скопированные файлы пропускаются, так что копирование можно прервать и продолжить.</small>"))
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setVisible(False)
        self.status = QLabel("")
        lay.addWidget(self.bar)
        lay.addWidget(self.status)
        lay.addStretch(1)
        buttons = QHBoxLayout()
        self.start_btn = QPushButton("Копировать")
        self.close_btn = QPushButton("Закрыть")
        self.start_btn.clicked.connect(self.start)
        self.close_btn.clicked.connect(self.reject)
        buttons.addStretch(1)
        buttons.addWidget(self.start_btn)
        buttons.addWidget(self.close_btn)
        lay.addLayout(buttons)
        self.refresh()

    # --- выбор и проверка
    def current(self):
        for r, (_key, _title, ents) in zip(self.radios, self.scopes):
            if r.isChecked():
                return ents
        return []

    def dest(self):
        return Path(self.dir_edit.text().strip()) if self.dir_edit.text().strip() else None

    def pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Папка для копии", self.dir_edit.text())
        if d:
            self.dir_edit.setText(d)

    def refresh(self, *_):
        dest, ents = self.dest(), self.current()
        ok, msg = False, ""
        if not ents:
            msg = "Нечего копировать."
        elif dest is None:
            msg = "Укажите папку для копии."
        elif B.inside(dest, self.root):
            msg = "<span style='color:#c62828'>Нельзя копировать на саму карту — выберите папку на диске.</span>"
        else:
            plan = B.build_plan(ents, self.root, dest)
            size, free = B.plan_size(plan), B.free_space(dest)
            msg = f"Файлов: {len(plan)}, объём {fmt_size(size)}, свободно на диске {fmt_size(free)}."
            if size > free:
                msg += " <span style='color:#c62828'>Места не хватает.</span>"
            else:
                ok = True
        self.info.setText(msg)
        self.start_btn.setEnabled(ok and self.worker is None)

    # --- копирование
    def start(self):
        dest, ents = self.dest(), self.current()
        plan = B.build_plan(ents, self.root, dest)
        self.chosen_dir = str(dest)
        for w in (self.start_btn, self.dir_edit, self.verify):
            w.setEnabled(False)
        for r in self.radios:
            r.setEnabled(False)
        self.close_btn.setText("Остановить")
        self.bar.setValue(0)
        self.bar.setVisible(True)
        self.worker = CopyWorker(plan, self.verify.isChecked())
        self.worker.progress.connect(self.on_progress)
        self.worker.done.connect(self.on_done)
        self.worker.start()

    def on_progress(self, done, total, name):
        self.bar.setValue(int(done * 1000 / total) if total else 0)
        self.status.setText(f"Копируется: {name}")

    def on_done(self, stats):
        self.worker = None
        self.bar.setVisible(False)
        text = (f"Скопировано файлов: {stats['copied']} ({fmt_size(stats['bytes'])}), "
                f"уже были: {stats['skipped']}, ошибок: {len(stats['failed'])}.")
        if stats["cancelled"]:
            text = "Остановлено. " + text + " Запустите копирование снова, чтобы продолжить."
        if stats["failed"]:
            text += "\n\n" + "\n".join(f"{n}: {m}" for n, m in stats["failed"][:5])
        self.status.setText("")
        box = QMessageBox(QMessageBox.Warning if stats["failed"] else QMessageBox.Information,
                          "Копия карты", text, parent=self)
        open_btn = box.addButton("Открыть папку", QMessageBox.AcceptRole)
        box.addButton("Закрыть", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.chosen_dir))
        self.accept()

    def done(self, result):
        if self.worker is not None:                      # «Остановить»: прерываем, окно закроется по завершении
            self.worker.cancel()
            return
        super().done(result)
