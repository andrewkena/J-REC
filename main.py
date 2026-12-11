"""J-REC — просмотр записей регистратора Comtec ZDR035. Запуск: python main.py [путь_к_карте]"""
import sys
from collections import defaultdict
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor
from PySide6.QtMultimedia import QMediaMetaData, QMediaPlayer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QComboBox, QFileDialog,
                               QHBoxLayout, QLabel, QMainWindow, QPushButton, QSplitter, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

import app_info
from clips import CATEGORIES, scan
from events import detect
from export_dialog import ExportDialog
from labels import COLOR, FLAG, KIND
from store import Notes
from telemetry import end_markers, load_telemetry
from settings_dialog import SettingsDialog
from widgets import InfoPanel, MapPanel, Pane, Timeline

NOTE_COL = 4


def media_info(player):
    md, K = player.metaData(), QMediaMetaData.Key
    out = {}
    try:
        res = md.value(K.Resolution)
        if res:
            out["res"] = f"{res.width()}×{res.height()}"
        if md.value(K.VideoFrameRate):
            out["fps"] = f"{float(md.value(K.VideoFrameRate)):.0f} к/с"
        if md.value(K.VideoCodec) is not None:
            out["codec"] = str(md.value(K.VideoCodec)).split(".")[-1]
    except Exception:
        pass
    if player.duration() > 0:
        out["dur"] = f"{player.duration() / 1000:.0f} с"
    return out


class Main(QMainWindow):
    def __init__(self, root=None):
        super().__init__()
        self.setWindowTitle(app_info.TITLE)
        self.resize(1600, 900)
        self.notes = Notes()
        self.entries, self.shown, self.leaves = [], [], []
        self.cur, self.tel, self.events = None, None, []

        # --- слева: кнопки, фильтр, список по дням
        open_btn = QPushButton("Открыть карту…")
        open_btn.clicked.connect(self.choose)
        settings_btn = QPushButton("⚙ Настройки")
        settings_btn.clicked.connect(self.open_settings)
        top = QHBoxLayout()
        top.addWidget(open_btn, 1)
        top.addWidget(settings_btn)
        self.cat = QComboBox()
        self.cat.addItem("Все")
        self.cat.addItems(CATEGORIES)
        self.cat.currentIndexChanged.connect(self.refill)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(5)
        self.tree.setHeaderLabels(["Время", "Тип", "Кам.", "Флаги", "Метка"])
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tree.currentItemChanged.connect(self.on_select)
        self.tree.itemDoubleClicked.connect(self.on_dbl)
        self.tree.itemChanged.connect(self.on_item_changed)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addLayout(top)
        lv.addWidget(self.cat)
        lv.addWidget(self.tree, 1)

        # --- центр: два экрана, кнопки режима, управление, таймлайн
        self.front, self.rear = Pane("Передняя камера"), Pane("Задняя камера", sound=False)
        self.master = self.front.player
        videos = QWidget()
        sh = QHBoxLayout(videos)
        sh.setContentsMargins(0, 0, 0, 0)
        sh.addWidget(self.front, 1)
        sh.addWidget(self.rear, 1)

        modebar = QHBoxLayout()
        modebar.addStretch(1)
        group = QButtonGroup(self)
        self.mode_btns = {}
        for key, text in (("F", "Только передняя"), ("R", "Только задняя"), ("FR", "Обе")):
            b = QPushButton(text)
            b.setCheckable(True)
            group.addButton(b)
            b.clicked.connect(lambda _=False, k=key: self.set_view(k))
            modebar.addWidget(b)
            self.mode_btns[key] = b
        modebar.addStretch(1)
        screens = QWidget()
        sv = QVBoxLayout(screens)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.addWidget(videos, 1)
        sv.addLayout(modebar)

        self.prev_btn, self.play_btn, self.next_btn = QPushButton("⏮"), QPushButton("▶ / ⏸"), QPushButton("⏭")
        self.prev_btn.clicked.connect(lambda: self.step(+1))      # к более старому
        self.next_btn.clicked.connect(lambda: self.step(-1))      # к более новому
        self.play_btn.clicked.connect(self.toggle)
        self.rev_btn = QPushButton("◀ Назад")
        self.rev_btn.setCheckable(True)
        self.rev_btn.setToolTip("Просмотр в обратную сторону (рывками, без звука)")
        self.rev_btn.clicked.connect(self.toggle_reverse)
        self.rev_timer = QTimer(self)
        self.rev_timer.setInterval(80)
        self.rev_timer.timeout.connect(self.rev_tick)
        self.rev_pos = 0.0
        self.speed = QComboBox()
        for s in (0.5, 1, 2, 4):
            self.speed.addItem(f"x{s:g}", float(s))
        self.speed.setCurrentIndex(1)
        self.speed.currentIndexChanged.connect(self.set_speed)
        self.time = QLabel("0:00 / 0:00")
        export_btn = QPushButton("Экспорт…")
        export_btn.clicked.connect(self.open_export)
        bar = QHBoxLayout()
        for w in (self.prev_btn, self.rev_btn, self.play_btn, self.next_btn, self.speed, self.time):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(export_btn)
        self.timeline = Timeline()
        self.timeline.seek_requested.connect(self.seek)
        bottom = QWidget()
        bv = QVBoxLayout(bottom)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.addLayout(bar)
        bv.addWidget(self.timeline, 1)
        center = QSplitter(Qt.Vertical)
        center.addWidget(screens)
        center.addWidget(bottom)
        center.setSizes([520, 340])

        # --- справа: карта и информация
        self.map, self.info = MapPanel(), InfoPanel()
        right = QSplitter(Qt.Vertical)
        right.addWidget(self.map)
        right.addWidget(self.info)
        right.setSizes([480, 380])

        main = QSplitter(Qt.Horizontal)
        for w in (left, center, right):
            main.addWidget(w)
        main.setSizes([420, 780, 400])
        self.setCentralWidget(main)

        self.statusBar().showMessage(f"{app_info.NAME} {app_info.VERSION}  ·  автор: {app_info.AUTHOR}")
        self.mode_btns["FR"].setChecked(True)
        self.view = "FR"
        for pl in (self.front.player, self.rear.player):
            pl.positionChanged.connect(lambda ms, pl=pl: self.on_pos(pl, ms))
            pl.durationChanged.connect(lambda d, pl=pl: self.on_dur(pl))
            pl.mediaStatusChanged.connect(lambda st, pl=pl: self.on_status(pl, st))
            pl.metaDataChanged.connect(self.update_info)
        if root:
            self.load_root(root)

    # --- настройки и экспорт
    def open_settings(self):
        SettingsDialog(self).exec()

    def open_export(self):
        if not self.cur:
            return
        dur = max(self.master.duration() / 1000, self.tel.duration if self.tel else 0)
        ExportDialog(self, self.cur, self.tel, lambda: self.master.position() / 1000, dur).exec()

    # --- режим показа камер
    def set_view(self, mode):
        self.view = mode
        self.front.setVisible(mode in ("F", "FR"))
        self.rear.setVisible(mode in ("R", "FR"))
        self.front.audio.setVolume(0.0 if mode == "R" else 1.0)
        self.rear.audio.setVolume(1.0 if mode == "R" else 0.0)

    # --- список записей
    def choose(self):
        d = QFileDialog.getExistingDirectory(self, "Корень SD-карты")
        if d:
            self.load_root(d)

    def load_root(self, root):
        self.entries = scan(Path(root))
        self.setWindowTitle(f"{app_info.TITLE} — {root} ({len(self.entries)} записей)")
        self.refill()

    def refill(self):
        c = self.cat.currentText()
        self.shown = [e for e in self.entries if c == "Все" or e.category == c]
        days = defaultdict(list)
        for i, e in enumerate(self.shown):
            days[e.time.date()].append(i)
        self.tree.blockSignals(True)
        self.tree.clear()
        self.leaves = []
        for k, day in enumerate(sorted(days, reverse=True)):
            idxs = days[day]
            head = QTreeWidgetItem([f"{day:%Y-%m-%d}   ({len(idxs)})"])
            font = head.font(0)
            font.setBold(True)
            head.setFont(0, font)
            if all(not self.shown[i].time_reliable for i in idxs):
                head.setToolTip(0, "Часы регистратора были сброшены: дата недостоверна")
            self.tree.addTopLevelItem(head)
            for i in idxs:
                e = self.shown[i]
                cams = ("F" if e.front else "") + ("R" if e.rear else "")
                it = QTreeWidgetItem([f"{e.time:%H:%M:%S}", e.kind or "?", cams,
                                      " ".join(e.flags), self.notes.get(e.key)])
                it.setData(0, Qt.UserRole, i)
                it.setFlags(it.flags() | Qt.ItemIsEditable)
                if e.kind in COLOR:
                    it.setForeground(1, QBrush(QColor(COLOR[e.kind])))
                it.setToolTip(1, KIND.get(e.kind, "неизвестный тип"))
                if e.flags:
                    it.setForeground(3, QBrush(QColor("#8e24aa")))
                    it.setToolTip(3, "\n".join(f"{f}: {FLAG.get(f, '?')}" for f in e.flags))
                it.setToolTip(NOTE_COL, "Двойной щелчок — написать метку")
                head.addChild(it)
                self.leaves.append(it)
            head.setExpanded(k == 0)
        self.tree.blockSignals(False)
        for col in range(NOTE_COL):
            self.tree.resizeColumnToContents(col)
        self.tree.setColumnWidth(NOTE_COL, 170)
        if self.leaves:
            self.tree.setCurrentItem(self.leaves[0])

    def on_dbl(self, item, col):
        if col == NOTE_COL and item.data(0, Qt.UserRole) is not None:
            self.tree.editItem(item, NOTE_COL)

    def on_item_changed(self, item, col):
        idx = item.data(0, Qt.UserRole)
        if col == NOTE_COL and idx is not None:
            self.notes.set(self.shown[idx].key, item.text(NOTE_COL))
            self.update_info()

    def step(self, delta):
        cur = self.tree.currentItem()
        if cur in self.leaves:
            k = self.leaves.index(cur) + delta
            if 0 <= k < len(self.leaves):
                self.tree.setCurrentItem(self.leaves[k])

    # --- выбор записи
    def on_select(self, item, _prev):
        if item is None or item.data(0, Qt.UserRole) is None:      # заголовок дня
            return
        self.stop_reverse()
        e = self.shown[item.data(0, Qt.UserRole)]
        self.cur, self.tel = e, load_telemetry(e)
        self.events = detect(self.tel, e.kind) if self.tel else []
        self.master = self.front.player if e.front else self.rear.player
        self.front.load(e.front)
        self.rear.load(e.rear)
        self.map.set_track([(p[1], p[2]) for p in self.tel.gps] if self.tel else [])
        self.refresh_timeline()
        self.update_info()
        self.set_speed()
        for p in (self.front.player, self.rear.player):
            p.play()

    def refresh_timeline(self):
        dur = max(self.master.duration() / 1000, self.tel.duration if self.tel else 0)
        marks = (list(self.tel.events) if self.tel else []) + self.events
        if self.cur and dur:
            marks += end_markers(self.cur, dur)
        self.timeline.set_data(self.tel, dur, marks)
        self.map.set_events(self.map_events(marks))

    def map_events(self, marks):
        out = []
        for t, label in marks if self.tel else []:
            p = self.tel.gps_at(t)
            if p:
                out.append((p[1], p[2], label, COLOR.get(label, "#cccccc")))
        return out

    def update_info(self):
        e = self.cur
        self.info.show_entry(
            e, media_info(self.front.player) if e and e.front else None,
            media_info(self.rear.player) if e and e.rear else None, self.tel,
            self.events, self.notes.get(e.key) if e else "")

    # --- плеер
    def toggle(self):
        if self.rev_timer.isActive():              # из реверса — сразу вперёд
            self.stop_reverse()
            for p in (self.front.player, self.rear.player):
                p.play()
            return
        for p in (self.front.player, self.rear.player):
            p.pause() if p.isPlaying() else p.play()

    def toggle_reverse(self, on):
        if not on:
            self.stop_reverse()
            return
        for p in (self.front.player, self.rear.player):
            p.pause()
        self.front.audio.setVolume(0.0)
        self.rear.audio.setVolume(0.0)
        self.rev_pos = float(self.master.position())
        self.rev_timer.start()

    def stop_reverse(self):
        self.rev_timer.stop()
        self.rev_btn.setChecked(False)
        self.set_view(self.view)                    # вернуть звук выбранной камеры

    def rev_tick(self):
        self.rev_pos -= self.rev_timer.interval() * self.speed.currentData()
        if self.rev_pos <= 0:
            self.seek(0)
            self.show_pos(0.0)
            self.stop_reverse()
            return
        self.seek(self.rev_pos / 1000)
        self.show_pos(self.rev_pos / 1000)

    def seek(self, sec):
        for p in (self.front.player, self.rear.player):
            p.setPosition(int(sec * 1000))

    def set_speed(self):
        for p in (self.front.player, self.rear.player):
            p.setPlaybackRate(self.speed.currentData())

    def on_pos(self, pl, ms):
        if pl is not self.master or self.rev_timer.isActive():   # в реверсе позицию ведёт таймер
            return
        self.show_pos(ms / 1000)

    def show_pos(self, sec):
        self.timeline.set_cursor(sec)
        f = lambda s: f"{int(s) // 60}:{int(s) % 60:02d}"
        self.time.setText(f"{f(sec)} / {f(self.master.duration() / 1000)}")
        pt = self.tel.gps_at(sec) if self.tel else None
        if pt:
            self.map.set_pos(pt[1], pt[2])

    def on_dur(self, pl):
        if pl is self.master:
            self.refresh_timeline()
            self.update_info()

    def on_status(self, pl, st):
        if pl is self.master and st == QMediaPlayer.EndOfMedia:
            self.step(-1)                         # авто-переход к следующему по времени


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName(app_info.NAME)
    app.setApplicationVersion(app_info.VERSION)
    app.setOrganizationName(app_info.AUTHOR)
    w = Main(sys.argv[1] if len(sys.argv) > 1 else None)
    w.show()
    sys.exit(app.exec())
