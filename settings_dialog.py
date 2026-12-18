import html
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QToolButton, QVBoxLayout)
from PySide6.QtWidgets import QCheckBox, QComboBox, QTabWidget, QWidget

import app_info
import exporter
import tileserver
import updater
from settings import DEFAULTS, SETTINGS


class UpdateWorker(QThread):
    done = Signal(object, str)          # ((метка, ссылка) или None, текст ошибки)

    def run(self):
        try:
            self.done.emit(updater.fetch_latest(app_info.GITHUB_REPO), "")
        except updater.UpdateError as ex:
            self.done.emit(None, str(ex))


def _spin(value, lo, hi, step, decimals, suffix):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setSingleStep(step)
    s.setDecimals(decimals)
    s.setSuffix(suffix)
    s.setValue(value)
    return s


def _path_row(edit, pick):
    btn, row = QPushButton("Обзор…"), QHBoxLayout()
    btn.clicked.connect(pick)
    row.addWidget(edit, 1)
    row.addWidget(btn)
    return row


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.resize(600, 640)
        lay = QVBoxLayout(self)

        # --- версия и обновление
        row = QHBoxLayout()
        row.addWidget(QLabel(f"Версия: <b>{app_info.VERSION}</b>"))
        q = QToolButton()
        q.setText("?")
        q.setToolTip("Что есть в этой версии")
        q.clicked.connect(self.about)
        row.addWidget(q)
        self.upd_btn = QPushButton("Проверить обновление")
        self.upd_btn.clicked.connect(self.check)
        row.addWidget(self.upd_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.upd_status = QLabel("")
        self.upd_status.setWordWrap(True)
        self.upd_status.setOpenExternalLinks(True)
        lay.addWidget(self.upd_status)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)

        # --- пороги событий
        ev = QGroupBox("Автоматические события")
        f = QFormLayout(ev)
        self.g = _spin(SETTINGS.get("g_peak"), 0.1, 20, 0.05, 2, " g")
        self.drop = _spin(SETTINGS.get("brake_drop"), 1, 200, 1, 0, " км/ч")
        self.win = _spin(SETTINGS.get("brake_window"), 0.5, 10, 0.5, 1, " с")
        reset = QPushButton("Пороги по умолчанию")
        reset.clicked.connect(self.reset_thresholds)
        f.addRow("Пик G — от", self.g)
        f.addRow("Торможение — падение скорости на", self.drop)
        f.addRow("за", self.win)
        f.addRow(reset)

        ball = QGroupBox("Индикатор перегрузки (шарик под камерами)")
        bf = QFormLayout(ball)
        self.bh, self.bv = QComboBox(), QComboBox()
        for cb in (self.bh, self.bv):
            cb.addItems(["X", "Y", "Z"])
        self.bh.setCurrentIndex(max(0, "xyz".find(SETTINGS.get("ball_h"))))
        self.bv.setCurrentIndex(max(0, "xyz".find(SETTINGS.get("ball_v"))))
        self.bih, self.biv = QCheckBox("инвертировать"), QCheckBox("инвертировать")
        self.bih.setChecked(SETTINGS.get("ball_sign_h") < 0)
        self.biv.setChecked(SETTINGS.get("ball_sign_v") < 0)
        for label, cb, inv in (("По горизонтали — ось", self.bh, self.bih), ("По вертикали — ось", self.bv, self.biv)):
            r = QHBoxLayout()
            r.addWidget(cb)
            r.addWidget(inv)
            r.addStretch(1)
            bf.addRow(label, r)
        bf.addRow(QLabel("<small>Какая ось датчика куда смотрит, по данным определить не удалось. "
                         "Если шарик при торможении или повороте уходит не в ту сторону, "
                         "поменяйте ось или поставьте «инвертировать».</small>"))
        self.add_tab("События и G", ev, ball)

        # --- карта: кэш для работы без интернета
        mp = QGroupBox("Карта")
        mf = QFormLayout(mp)
        self.cache_lbl = QLabel("")
        clear = QPushButton("Очистить кэш")
        clear.clicked.connect(self.clear_cache)
        crow = QHBoxLayout()
        crow.addWidget(self.cache_lbl, 1)
        crow.addWidget(clear)
        mf.addRow("Кэш карты", crow)
        self.cache_mb = _spin(SETTINGS.get("tile_cache_mb"), 50, 20000, 50, 0, " МБ")
        mf.addRow("Максимальный размер", self.cache_mb)
        mf.addRow(QLabel("<small>Просмотренные места показываются без интернета. Если сети нет совсем, "
                         "а карта ещё ни разу не загружалась, виден только трек.</small>"))
        self.add_tab("Карта", mp)
        self.update_cache_label()

        # --- экспорт
        ex = QGroupBox("Экспорт")
        ef = QFormLayout(ex)
        self.ff = QLineEdit(SETTINGS.get("ffmpeg_path"))
        self.ff.setPlaceholderText("пусто — искать рядом с программой и в PATH")
        self.ff.textChanged.connect(self.check_ffmpeg)
        ef.addRow("ffmpeg", _path_row(self.ff, self.pick_ffmpeg))
        self.ff_status = QLabel("")
        self.ff_status.setWordWrap(True)
        ef.addRow("", self.ff_status)
        self.pdir = QLineEdit(SETTINGS.get("photo_dir"))
        self.pdir.setPlaceholderText("пусто — «Изображения»")
        self.vdir = QLineEdit(SETTINGS.get("video_dir"))
        self.vdir.setPlaceholderText("пусто — «Видео»")
        ef.addRow("Папка для фото", _path_row(self.pdir, lambda: self.pick_dir(self.pdir)))
        ef.addRow("Папка для видео", _path_row(self.vdir, lambda: self.pick_dir(self.vdir)))
        self.add_tab("Экспорт", ex)
        self.check_ffmpeg()

        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Save).setText("Сохранить")
        box.button(QDialogButtonBox.Cancel).setText("Отмена")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    # --- настройки
    def reset_thresholds(self):
        self.g.setValue(DEFAULTS["g_peak"])
        self.drop.setValue(DEFAULTS["brake_drop"])
        self.win.setValue(DEFAULTS["brake_window"])

    def pick_ffmpeg(self):
        p, _ = QFileDialog.getOpenFileName(self, "ffmpeg", self.ff.text(), "ffmpeg (ffmpeg.exe ffmpeg);;Все файлы (*)")
        if p:
            self.ff.setText(p)

    def pick_dir(self, edit):
        d = QFileDialog.getExistingDirectory(self, "Папка", edit.text())
        if d:
            edit.setText(d)

    def check_ffmpeg(self):
        text = self.ff.text().strip()
        if text and not Path(text).is_file():
            self.ff_status.setText("✘ по указанному пути файла нет")
            return
        found = exporter.find_ffmpeg(text)
        self.ff_status.setText(f"✔ найден: {found}" if found else
                               "✘ ffmpeg не найден. Установите: winget install Gyan.FFmpeg или укажите путь")

    def update_cache_label(self):
        self.cache_lbl.setText(f"{tileserver.cache_size() / 1e6:.1f} МБ")

    def clear_cache(self):
        tileserver.clear_cache()
        self.update_cache_label()

    def add_tab(self, title, *groups):
        page = QWidget()
        v = QVBoxLayout(page)
        for g in groups:
            v.addWidget(g)
        v.addStretch(1)
        self.tabs.addTab(page, title)

    def accept(self):
        SETTINGS.update(ball_h="xyz"[self.bh.currentIndex()], ball_v="xyz"[self.bv.currentIndex()],
                        ball_sign_h=-1.0 if self.bih.isChecked() else 1.0,
                        ball_sign_v=-1.0 if self.biv.isChecked() else 1.0, tile_cache_mb=self.cache_mb.value(), g_peak=self.g.value(), brake_drop=self.drop.value(), brake_window=self.win.value(),
                        ffmpeg_path=self.ff.text().strip(), photo_dir=self.pdir.text().strip(),
                        video_dir=self.vdir.text().strip())
        super().accept()

    # --- версия
    def about(self):
        QMessageBox.information(self, f"{app_info.TITLE}", app_info.DESCRIPTION)

    def check(self):
        if not app_info.GITHUB_REPO:
            self.upd_status.setText("Репозиторий GitHub не указан. Впишите в app_info.py: "
                                    "GITHUB_REPO = \"владелец/репозиторий\".")
            return
        self.upd_btn.setEnabled(False)
        self.upd_status.setText("Проверяю…")
        self.worker = UpdateWorker()
        self.worker.done.connect(self.on_result)
        self.worker.start()

    def on_result(self, info, err):
        self.upd_btn.setEnabled(True)
        if err:
            self.upd_status.setText(f"Не удалось проверить: {html.escape(err)}")
            return
        tag, url = info
        if updater.is_newer(tag, app_info.VERSION):
            link = html.escape(url) if url.startswith("https://github.com/") else ""
            self.upd_status.setText(f"Доступна новая версия <b>{html.escape(tag)}</b> "
                                    f"(у вас {app_info.VERSION}). <a href='{link}'>Открыть страницу</a>")
        else:
            self.upd_status.setText(f"У вас последняя версия ({app_info.VERSION}).")
