"""J-REC — просмотр записей регистратора Comtec ZDR035. Запуск: python main.py [путь_к_карте]"""
import sys
from collections import defaultdict
from pathlib import Path

from PySide6.QtCore import QByteArray, QDate, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QKeySequence, QShortcut
from PySide6.QtMultimedia import QMediaMetaData, QMediaPlayer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox,
                               QDateEdit, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QPushButton, QSplitter, QTabWidget, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

import app_info
from appicon import app_icon
from clips import scan
from icons import icon
from events import detect
from export_dialog import ExportDialog
from datafmt import sample_at, write_events_csv
from labels import COLOR, FLAG, KIND, describe_mark
from listfilter import date_bounds, matches
from settings import SETTINGS
from backup_dialog import BackupDialog
from daystrip import PALETTE
from stats_dialog import StatsDialog
from store import Notes, Session
from telemetry import end_markers, load_telemetry
from settings_dialog import SettingsDialog
from widgets import DataHud, EventsPanel, InfoPanel, MapPanel, Pane, Timeline

NOTE_COL = 4
BTN, BTN_ICON = 22, 13            # обычные кнопки плеера: размер и иконка, px
PLAY, PLAY_ICON = 26, 15          # главная кнопка «play/пауза»
STYLE = """
QPushButton#toolBtn { background: transparent; border: none; border-radius: 6px; }
QPushButton#toolBtn:hover { background: rgba(128, 128, 128, 0.22); }
QPushButton#toolBtn:pressed { background: rgba(128, 128, 128, 0.38); }
QPushButton#toolBtn:checked { background: rgba(47, 128, 237, 0.35); }
QPushButton#playBtn { background: #2f80ed; border: none; border-radius: 13px; }
QPushButton#playBtn:hover { background: #4a93f5; }
QPushButton#playBtn:pressed { background: #2468c4; }
"""


DAY_COLORS = PALETTE                   # те же цвета, что на полосе дня
PRE_ROLL = 2.0                         # переход к событию: показать за столько секунд до него
SEEK_STEP = 5.0                        # стрелки влево/вправо, секунд


def clamp_ms(base_ms, delta_s, dur_ms=0):
    """Новая позиция в мс: сдвиг на delta_s секунд, но не раньше нуля и не позже конца."""
    new = max(base_ms + delta_s * 1000.0, 0.0)
    return min(new, float(dur_ms)) if dur_ms else new


def _b64(qba):
    return bytes(qba.toBase64()).decode("ascii")


def _unb64(text):
    return QByteArray.fromBase64(text.encode("ascii"))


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
        self.setStyleSheet(STYLE)
        self.resize(1600, 900)
        self.notes = Notes()
        self.session = Session()
        self.entries, self.shown, self.leaves = [], [], []
        self.root = None
        self.setAcceptDrops(True)
        self.cur, self.tel, self.events, self.marks = None, None, [], []
        self.day_mode, self._day_clips, self.pending_seek = False, [], None

        # --- слева: кнопки, фильтр, список по дням
        open_btn = QPushButton("Открыть карту…")
        open_btn.clicked.connect(self.choose)
        settings_btn = QPushButton("⚙ Настройки")
        settings_btn.clicked.connect(self.open_settings)
        top = QHBoxLayout()
        backup_btn = QPushButton("Копия…")
        backup_btn.setToolTip("Скопировать записи с карты на диск")
        backup_btn.clicked.connect(self.open_backup)
        stats_btn = QPushButton("Статистика")
        stats_btn.clicked.connect(self.open_stats)
        top.addWidget(open_btn, 1)
        top.addWidget(backup_btn)
        top.addWidget(stats_btn)
        top.addWidget(settings_btn)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по метке…")
        self.search.setClearButtonEnabled(True)
        reset_btn = QPushButton("Сбросить")
        reset_btn.setToolTip("Сбросить все фильтры")
        reset_btn.clicked.connect(self.reset_filters)
        srow = QHBoxLayout()
        srow.addWidget(self.search, 1)
        srow.addWidget(reset_btn)
        self.type_cb = QComboBox()
        self.type_cb.addItem("Все типы", None)
        for k, text in KIND.items():
            self.type_cb.addItem(f"{k} — {text}", k)
        self.flag_cb = QComboBox()
        self.flag_cb.addItem("Любые флаги", None)
        self.flag_cb.addItem("Есть хоть один флаг", "*")
        for f, text in FLAG.items():
            self.flag_cb.addItem(f"{f} — {text}", f)
        frow = QHBoxLayout()
        frow.addWidget(self.type_cb, 1)
        self.date_on = QCheckBox("Даты")
        self.d0, self.d1 = QDateEdit(), QDateEdit()
        for d in (self.d0, self.d1):
            d.setCalendarPopup(True)
            d.setDisplayFormat("dd.MM.yyyy")
            d.setEnabled(False)
        drow = QHBoxLayout()
        drow.addWidget(self.date_on)
        drow.addWidget(self.d0)
        drow.addWidget(QLabel("—"))
        drow.addWidget(self.d1)
        drow.addStretch(1)
        self.count_lbl = QLabel("")
        self.date_on.toggled.connect(lambda on: (self.d0.setEnabled(on), self.d1.setEnabled(on)))
        for sig in (self.search.textChanged, self.type_cb.currentIndexChanged,
                    self.flag_cb.currentIndexChanged, self.date_on.toggled, self.d0.dateChanged,
                    self.d1.dateChanged):
            sig.connect(lambda *_: self.refill())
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
        lv.addLayout(srow)
        lv.addLayout(frow)
        lv.addWidget(self.flag_cb)
        lv.addLayout(drow)
        lv.addWidget(self.count_lbl)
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
        self.hud_btn = QPushButton("Данные")
        self.hud_btn.setCheckable(True)
        self.hud_btn.setChecked(True)
        self.hud_btn.setToolTip("Время, скорость, координаты и шарик перегрузки под камерами")
        self.hud = DataHud()
        self.hud_btn.toggled.connect(self.hud.setVisible)
        modebar.addSpacing(16)
        modebar.addWidget(self.hud_btn)
        modebar.addStretch(1)
        screens = QWidget()
        sv = QVBoxLayout(screens)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.addWidget(videos, 1)
        sv.addWidget(self.hud)
        sv.addLayout(modebar)

        self.prev_btn = self.tool_button("prev", "Предыдущий (более старый) ролик")
        self.next_btn = self.tool_button("next", "Следующий ролик")
        self.fb_btn = self.tool_button("frame_back", "Кадр назад (клавиша «,»)")
        self.ff_btn = self.tool_button("frame_fwd", "Кадр вперёд (клавиша «.»)")
        self.rev_btn = self.tool_button("reverse", "Просмотр назад (рывками, без звука)", checkable=True)
        self.play_btn = self.tool_button("play", "Воспроизведение / пауза", big=True)
        self.ic_play, self.ic_pause = icon("play", "#ffffff", PLAY_ICON), icon("pause", "#ffffff", PLAY_ICON)
        self.prev_btn.clicked.connect(lambda: self.step(+1))      # к более старому
        self.next_btn.clicked.connect(lambda: self.step(-1))      # к более новому
        self.play_btn.clicked.connect(self.toggle)
        self.fb_btn.clicked.connect(lambda: self.step_frame(-1))
        self.ff_btn.clicked.connect(lambda: self.step_frame(+1))
        self.rev_btn.clicked.connect(self.toggle_reverse)
        for key, d in ((",", -1), (".", +1)):
            QShortcut(QKeySequence(key), self).activated.connect(lambda d=d: self.step_frame(d))
        self.last_pos_ms = 0.0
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
        # кнопки плеера — строго по центру под экранами камер; слева время, справа скорость и экспорт
        bar_left, bar_center, bar_right = QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
        bar_left.addWidget(self.time)
        bar_left.addStretch(1)
        bar_center.setSpacing(4)
        for w in (self.prev_btn, self.rev_btn, self.fb_btn, self.play_btn, self.ff_btn, self.next_btn):
            bar_center.addWidget(w)
        bar_right.addStretch(1)
        bar_right.addWidget(self.speed)
        bar_right.addWidget(export_btn)
        bar = QGridLayout()
        bar.addLayout(bar_left, 0, 0)
        bar.addLayout(bar_center, 0, 1)
        bar.addLayout(bar_right, 0, 2)
        bar.setColumnStretch(0, 1)                    # равные боковые колонки => центр точно посередине
        bar.setColumnStretch(2, 1)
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
        self.events_panel = EventsPanel()
        self.events_panel.jump.connect(self.jump_to_event)
        self.map.clip_clicked.connect(self.open_day_clip)
        self.map.day_closed.connect(self.close_day_map)
        self.events_panel.export.connect(self.export_events)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.info, "Информация")
        self.tabs.addTab(self.events_panel, "События")
        right = QSplitter(Qt.Vertical)
        right.addWidget(self.map)
        right.addWidget(self.tabs)
        right.setSizes([480, 380])

        main = QSplitter(Qt.Horizontal)
        for w in (left, center, right):
            main.addWidget(w)
        main.setSizes([420, 780, 400])
        self.sp_main, self.sp_center, self.sp_right = main, center, right
        self.setCentralWidget(main)

        self.mode_btns["FR"].setChecked(True)
        self.view = "FR"
        for pl in (self.front.player, self.rear.player):
            pl.positionChanged.connect(lambda ms, pl=pl: self.on_pos(pl, ms))
            pl.durationChanged.connect(lambda d, pl=pl: self.on_dur(pl))
            pl.mediaStatusChanged.connect(lambda st, pl=pl: self.on_status(pl, st))
            pl.metaDataChanged.connect(self.update_info)
            pl.playbackStateChanged.connect(self.update_play_icon)
        for seq, fn in (("Space", self.toggle), ("Left", lambda: self.seek_by(-SEEK_STEP)),
                        ("Right", lambda: self.seek_by(SEEK_STEP)), ("F", self.toggle_fullscreen),
                        ("Esc", self.exit_fullscreen)):
            QShortcut(QKeySequence(seq), self).activated.connect(fn)
        self.restore_session()
        if root:
            self.load_root(root)
        else:
            last = self.session.get("last_root")
            if last and Path(last).is_dir():            # карта, открытая в прошлый раз, всё ещё на месте
                self.load_root(last)

    # --- кнопки плеера
    def tool_button(self, name, tip, checkable=False, big=False):
        b = QPushButton()
        b.setObjectName("playBtn" if big else "toolBtn")
        px, side = (PLAY_ICON, PLAY) if big else (BTN_ICON, BTN)
        b.setIcon(icon(name, "#ffffff" if big else None, px))
        b.setIconSize(QSize(px, px))
        b.setFixedSize(side, side)
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setCursor(Qt.PointingHandCursor)
        b.setFocusPolicy(Qt.NoFocus)
        return b

    def update_play_icon(self, *_):
        playing = self.front.player.isPlaying() or self.rear.player.isPlaying()
        self.play_btn.setIcon(self.ic_pause if playing else self.ic_play)

    # --- настройки и экспорт
    def open_settings(self):
        if SettingsDialog(self).exec() == QDialog.Accepted and self.cur and self.tel:
            self.events = detect(self.tel, self.cur.kind)         # новые пороги
            self.refresh_timeline()
            self.update_info()

    def open_export(self):
        if not self.cur:
            return
        dur = max(self.master.duration() / 1000, self.tel.duration if self.tel else 0)
        ExportDialog(self, self.cur, self.tel, lambda: self.master.position() / 1000, dur,
                     self.following()).exec()

    def following(self, limit=10, max_gap=120.0):
        """Следующие по времени ролики той же папки без больших разрывов — кандидаты на склейку."""
        item = self.tree.currentItem()
        if item not in self.leaves:
            return []
        k, out, prev = self.leaves.index(item), [], self.cur
        while k > 0 and len(out) < limit:                      # список идёт от новых к старым
            k -= 1
            e = self.shown[self.leaves[k].data(0, Qt.UserRole)]
            if e.category != prev.category or not 0 < (e.time - prev.time).total_seconds() <= max_gap:
                break
            out.append(e)
            prev = e
        return out

    # --- режим показа камер
    def set_view(self, mode):
        self.view = mode
        self.front.setVisible(mode in ("F", "FR"))
        self.rear.setVisible(mode in ("R", "FR"))
        self.front.audio.setVolume(0.0 if mode == "R" else 1.0)
        self.rear.audio.setVolume(1.0 if mode == "R" else 0.0)

    # --- копия карты и перетаскивание папки
    def open_backup(self):
        if not self.entries or self.root is None:
            QMessageBox.information(self, "Копия карты", "Сначала откройте карту памяти с записями.")
            return
        dlg = BackupDialog(self, self.root, self.entries, self.shown, self.session.get("backup_dir"))
        dlg.exec()
        if dlg.chosen_dir:
            self.session.set(backup_dir=dlg.chosen_dir)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        """Папку с картой (или копией) можно перетащить прямо в окно."""
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.is_dir():
                self.load_root(str(p))
                break

    # --- статистика и карта дня
    def open_stats(self):
        entries = [e for e in self.entries if e.time_reliable]
        if not entries:
            QMessageBox.information(self, "Статистика", "Сначала откройте карту памяти с записями.")
            return
        StatsDialog(self, entries, self.select_entry, self.show_day_tracks).exec()

    def select_entry(self, entry, offset=None):
        """Выбрать ролик в списке (при необходимости сбросив фильтры) и выйти из карты дня.
        offset — секунда внутри ролика, к которой перейти после загрузки."""
        self.pending_seek = offset
        already = entry is self.cur
        def find():
            return next((it for it in self.leaves if self.shown[it.data(0, Qt.UserRole)] is entry), None)

        item = find()
        if item is None:
            self.reset_filters()
            item = find()
        if item is not None:
            if item.parent():
                item.parent().setExpanded(True)
            self.tree.setCurrentItem(item)
            self.tree.scrollToItem(item)
        self.close_day_map()
        if already and offset is not None:               # ролик уже открыт — переходим сразу
            self.pending_seek = None
            self.seek(offset)
            self.show_pos(offset)

    def show_day_tracks(self, trips, caption):
        self._day_clips, tracks = [], []
        for ti, trip in enumerate(trips):
            color = DAY_COLORS[ti % len(DAY_COLORS)]
            for entry, summ in trip.items:
                if summ.track:
                    tracks.append({"id": len(self._day_clips), "color": color,
                                   "label": f"{entry.time:%d.%m %H:%M:%S}", "pts": summ.track})
                    self._day_clips.append(entry)
        self.day_mode = True
        self.map.set_tracks(tracks, caption)

    def open_day_clip(self, idx):
        if 0 <= idx < len(self._day_clips):
            self.select_entry(self._day_clips[idx])

    def close_day_map(self):
        if not self.day_mode:
            return
        self.day_mode = False
        self.map.set_track([(p[1], p[2]) for p in self.tel.gps] if self.tel else [])
        self.refresh_timeline()

    # --- клавиатура
    def seek_by(self, sec):
        if not self.cur:
            return
        reverse = self.rev_timer.isActive()
        new = clamp_ms(self.rev_pos if reverse else self.last_pos_ms, sec, self.master.duration())
        if reverse:
            self.rev_pos = new
        self.seek(new / 1000)
        self.show_pos(new / 1000)

    def toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def exit_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()

    # --- запоминание интерфейса
    def restore_session(self):
        s = self.session
        if s.get("geometry"):
            self.restoreGeometry(_unb64(s.get("geometry")))
        for key, sp in (("sp_main", self.sp_main), ("sp_center", self.sp_center), ("sp_right", self.sp_right)):
            if s.get(key):
                sp.restoreState(_unb64(s.get(key)))
        mode = s.get("view_mode", "FR")
        if mode in self.mode_btns:
            self.mode_btns[mode].setChecked(True)
            self.set_view(mode)
        try:
            idx = self.speed.findData(float(s.get("speed", "1")))
            if idx >= 0:
                self.speed.setCurrentIndex(idx)
        except ValueError:
            pass
        self.map.set_base_mode(s.get("base_map", "map"))
        self.hud_btn.setChecked(s.get("hud", "1") != "0")

    def closeEvent(self, event):
        self.session.set(geometry=_b64(self.saveGeometry()), sp_main=_b64(self.sp_main.saveState()),
                         sp_center=_b64(self.sp_center.saveState()), sp_right=_b64(self.sp_right.saveState()),
                         view_mode=self.view, speed=str(self.speed.currentData()),
                         base_map=self.map.current_base(), hud="1" if self.hud_btn.isChecked() else "0")
        super().closeEvent(event)

    # --- события
    def event_rows(self, marks):
        rows = []
        for t, label in sorted(marks):
            smp = sample_at(self.tel, t) if self.tel else {}
            parts = []
            if smp.get("g") is not None:
                parts.append(f"{smp['g']:.2f} g")
            if smp.get("speed") is not None:
                parts.append(f"{smp['speed']:.0f} км/ч")
            rows.append((t, label, describe_mark(label), " · ".join(parts)))
        return rows

    def jump_to_event(self, t):
        self.stop_reverse()
        new = max(t - PRE_ROLL, 0.0)
        self.seek(new)
        self.show_pos(new)

    def export_events(self):
        if not (self.cur and self.tel and self.marks):
            return
        folder = SETTINGS.get("video_dir") or str(Path.home())
        name = f"{self.cur.time:%Y%m%d_%H%M%S}_events.csv"
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить события", str(Path(folder) / name), "CSV (*.csv)")
        if path:
            write_events_csv(path, self.cur, self.tel, self.marks)

    # --- список записей
    def choose(self):
        d = QFileDialog.getExistingDirectory(self, "Корень SD-карты")
        if d:
            self.load_root(d)

    def load_root(self, root):
        self.root = Path(root)
        self.entries = scan(Path(root))
        self.setWindowTitle(f"{app_info.TITLE} — {root} ({len(self.entries)} записей)")
        if self.entries:
            self.session.set(last_root=str(root))
        self.reset_filters(refill=False)
        self.refill(select_first=True)

    def reset_filters(self, refill=True):
        bounds = date_bounds(self.entries)
        widgets = (self.search, self.type_cb, self.flag_cb, self.date_on, self.d0, self.d1)
        for w in widgets:
            w.blockSignals(True)
        self.search.clear()
        self.type_cb.setCurrentIndex(0)
        self.flag_cb.setCurrentIndex(0)
        self.date_on.setChecked(False)
        if bounds:
            self.d0.setDate(QDate(bounds[0].year, bounds[0].month, bounds[0].day))
            self.d1.setDate(QDate(bounds[1].year, bounds[1].month, bounds[1].day))
        for d in (self.d0, self.d1):
            d.setEnabled(False)
        for w in widgets:
            w.blockSignals(False)
        if refill:
            self.refill()

    def filters_active(self):
        return bool(self.search.text().strip() or self.type_cb.currentIndex()
                    or self.flag_cb.currentIndex() or self.date_on.isChecked())

    def passes(self, e):
        dates = (self.d0.date().toPython(), self.d1.date().toPython()) if self.date_on.isChecked() else None
        return matches(e, self.notes.get(e.key), "Все", self.type_cb.currentData(),
                       self.flag_cb.currentData(), dates, self.search.text())

    def refill(self, select_first=False):
        self.shown = [e for e in self.entries if self.passes(e)]
        self.count_lbl.setText(f"Показано {len(self.shown)} из {len(self.entries)}")
        expand_all = self.filters_active()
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
            head.setExpanded(expand_all or k == 0)
        self.tree.blockSignals(False)
        for col in range(NOTE_COL):
            self.tree.resizeColumnToContents(col)
        self.tree.setColumnWidth(NOTE_COL, 170)
        keep = next((it for it in self.leaves if self.shown[it.data(0, Qt.UserRole)] is self.cur), None)
        if keep:                                    # тот же ролик остаётся выбранным, воспроизведение не прерывается
            self.tree.setCurrentItem(keep)
        elif select_first and self.leaves:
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
        e = self.shown[item.data(0, Qt.UserRole)]
        if e is self.cur:
            return
        self.stop_reverse()
        self.cur, self.tel = e, load_telemetry(e)
        self.events = detect(self.tel, e.kind) if self.tel else []
        self.master = self.front.player if e.front else self.rear.player
        self.front.load(e.front)
        self.rear.load(e.rear)
        self.map.set_track([(p[1], p[2]) for p in self.tel.gps] if self.tel else [])
        self.day_mode = False
        self.hud.update_from(e, self.tel, 0.0)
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
        self.marks = marks
        self.events_panel.set_events(self.event_rows(marks))
        self.tabs.setTabText(1, f"События ({len(marks)})" if marks else "События")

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

    def frame_ms(self):
        try:
            fps = float(self.master.metaData().value(QMediaMetaData.Key.VideoFrameRate) or 0)
        except Exception:
            fps = 0.0
        return 1000.0 / (fps if 5 < fps < 120 else 27.5)      # у ZDR035 ~27,5 к/с

    def step_frame(self, direction):
        """Один кадр вперёд/назад: пауза и перемотка на длительность кадра."""
        if not self.cur:
            return
        self.stop_reverse()
        for p in (self.front.player, self.rear.player):
            p.pause()
        dur = self.master.duration()
        new = max(self.last_pos_ms + direction * self.frame_ms(), 0.0)
        if dur:
            new = min(new, float(dur))
        self.seek(new / 1000)
        self.show_pos(new / 1000)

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
        self.last_pos_ms = sec * 1000
        self.timeline.set_cursor(sec)
        f = lambda s: f"{int(s) // 60}:{int(s) % 60:02d}"
        self.time.setText(f"{f(sec)} / {f(self.master.duration() / 1000)}")
        pt = self.tel.gps_at(sec) if self.tel else None
        if pt:
            self.map.set_pos(pt[1], pt[2])
        if self.hud_btn.isChecked():
            self.hud.update_from(self.cur, self.tel, sec)

    def on_dur(self, pl):
        if pl is self.master:
            self.refresh_timeline()
            self.update_info()
            if self.pending_seek is not None and pl.duration() > 0:      # переход из «Статистики» к моменту
                off, self.pending_seek = self.pending_seek, None
                self.seek(off)
                self.show_pos(off)

    def on_status(self, pl, st):
        if pl is self.master and st == QMediaPlayer.EndOfMedia:
            self.step(-1)                         # авто-переход к следующему по времени


if __name__ == "__main__":
    if sys.platform == "win32":                 # свой значок в панели задач, а не значок Python
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("andrewkena.J-REC")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setWindowIcon(app_icon())
    app.setApplicationName(app_info.NAME)
    app.setApplicationVersion(app_info.VERSION)
    app.setOrganizationName(app_info.AUTHOR)
    w = Main(sys.argv[1] if len(sys.argv) > 1 else None)
    w.show()
    sys.exit(app.exec())
