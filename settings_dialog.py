import html

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QToolButton, QVBoxLayout)

import app_info
import updater


class UpdateWorker(QThread):
    done = Signal(object, str)          # ((метка, ссылка) или None, текст ошибки)

    def run(self):
        try:
            self.done.emit(updater.fetch_latest(app_info.GITHUB_REPO), "")
        except updater.UpdateError as ex:
            self.done.emit(None, str(ex))


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.resize(520, 360)
        lay = QVBoxLayout(self)

        row = QHBoxLayout()
        row.addWidget(QLabel(f"Версия: <b>{app_info.VERSION}</b>"))
        q = QToolButton()
        q.setText("?")
        q.setToolTip("Что есть в этой версии")
        q.clicked.connect(self.about)
        row.addWidget(q)
        row.addStretch(1)
        lay.addLayout(row)

        self.upd_btn = QPushButton("Проверить обновление")
        self.upd_btn.clicked.connect(self.check)
        self.upd_status = QLabel("")
        self.upd_status.setWordWrap(True)
        self.upd_status.setOpenExternalLinks(True)
        lay.addWidget(self.upd_btn, alignment=Qt.AlignLeft)
        lay.addWidget(self.upd_status)

        lay.addStretch(1)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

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
