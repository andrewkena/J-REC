"""Окно «Статистика»: поездки за день, неделю или всё время; переход к ролику и карта дня."""
from collections import defaultdict
from datetime import timedelta

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QMessageBox, QProgressBar, QPushButton, QToolTip, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

import daystrip as DS
import tripstats as TS
from labels import COLOR

PERIODS = (("day", "День"), ("week", "Неделя (7 дней по выбранный)"), ("all", "Вся карта"))


class ScanWorker(QThread):
    progress = Signal(int, int)
    done = Signal(object)

    def __init__(self, entries):
        super().__init__()
        self.entries = entries
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        items = TS.scan(self.entries, TS.StatsCache(), progress=lambda a, b: self.progress.emit(a, b),
                        cancelled=lambda: self._cancel)
        self.done.emit(items)


class DayStrip(QWidget):
    """Полоса дня: поездки отрезками на шкале времени, события — чёрточками; клик открывает ролик в этот момент."""
    clicked = Signal(object, float)         # (запись, секунда внутри ролика)
    PAD = 14

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(88)
        self.setMouseTracking(True)
        self.trips, self.lay = [], None

    def set_trips(self, trips):
        self.trips, self.lay = trips, DS.day_layout(trips)
        self.update()

    def _x(self, sec):
        t0, t1 = self.lay["t0"], self.lay["t1"]
        return self.PAD + (sec - t0) / (t1 - t0) * (self.width() - 2 * self.PAD)

    def _sec(self, px):
        t0, t1 = self.lay["t0"], self.lay["t1"]
        return t0 + (px - self.PAD) / max(1, self.width() - 2 * self.PAD) * (t1 - t0)

    def _tol(self):
        return 5 * (self.lay["t1"] - self.lay["t0"]) / max(1, self.width() - 2 * self.PAD)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        text = self.palette().text().color()
        if not self.lay:
            p.setPen(text)
            p.drawText(self.rect(), Qt.AlignCenter, "Нет данных за день")
            p.end()
            return
        top, bar = 18, 24
        axis_y = top + bar + 16
        grey = QColor(128, 128, 128)
        p.setPen(QPen(grey, 1))
        p.drawLine(QPointF(self.PAD, axis_y), QPointF(self.width() - self.PAD, axis_y))
        for sec, major in DS.ticks(self.lay["t0"], self.lay["t1"]):
            x = self._x(sec)
            p.setPen(QPen(grey, 1))
            p.drawLine(QPointF(x, axis_y), QPointF(x, axis_y + (6 if major else 3)))
            if major:
                p.setPen(text)
                p.drawText(QPointF(x - 16, axis_y + 20), DS.hms(sec)[:5])
        p.setPen(Qt.NoPen)
        for s, e, i in self.lay["segs"]:
            x0, x1 = self._x(s), self._x(e)
            p.setBrush(QColor(DS.PALETTE[i % len(DS.PALETTE)]))
            p.drawRoundedRect(QRectF(x0, top, max(3.0, x1 - x0), bar), 4, 4)
        for sec, label, important in self.lay["events"]:
            x, color = self._x(sec), QColor(COLOR.get(label, "#9e9e9e"))
            if important:
                p.setPen(QPen(QColor(255, 255, 255), 5))
                p.drawLine(QPointF(x, top - 7), QPointF(x, top + bar + 7))
                p.setPen(QPen(color, 2.5))
                p.drawLine(QPointF(x, top - 7), QPointF(x, top + bar + 7))
        width = self.width() - 2 * self.PAD                      # мелкие события — столбиками под полосой
        step = 3
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(DS.MINOR_COLOR))
        for k, n in enumerate(DS.minor_density(self.lay["events"], self.lay["t0"], self.lay["t1"], width, step)):
            if n:
                hgt = min(9.0, 2.0 + n * 1.5)
                p.drawRect(QRectF(self.PAD + k * step, top + bar + 2, step - 0.6, hgt))
        p.end()

    def mouseMoveEvent(self, e):
        if not self.lay:
            return
        sec = self._sec(e.position().x())
        loc = DS.locate(self.trips, sec, self._tol())
        self.setCursor(Qt.PointingHandCursor if loc else Qt.ArrowCursor)
        ev = DS.nearest_event(self.lay["events"], sec, self._tol())
        if loc:
            tip = DS.hms(sec) + (f" · {ev[1]} {DS.hms(ev[0])}" if ev else "") + "\nКлик — открыть ролик в этот момент"
            QToolTip.showText(e.globalPosition().toPoint(), tip, self)
        else:
            QToolTip.hideText()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.lay:
            loc = DS.locate(self.trips, self._sec(e.position().x()), self._tol())
            if loc:
                self.clicked.emit(loc[0], float(loc[1]))


class StatsDialog(QDialog):
    def __init__(self, parent, entries, open_entry, show_map):
        """entries — записи с достоверным временем; open_entry(entry) открывает ролик в главном окне;
        show_map(trips, подпись) рисует поездки на карте."""
        super().__init__(parent)
        self.setWindowTitle("Статистика")
        self.resize(940, 580)
        self.open_entry, self.show_map = open_entry, show_map
        by_day = defaultdict(list)
        for e in entries:
            by_day[e.time.date()].append(e)
        self.by_day, self.days = by_day, sorted(by_day, reverse=True)
        self.trips, self.items, self.worker, self.totals = [], [], None, None
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.period = QComboBox()
        for key, text in PERIODS:
            self.period.addItem(text, key)
        self.day_cb = QComboBox()
        for d in self.days:
            self.day_cb.addItem(d.strftime("%d.%m.%Y"), d)
        top.addWidget(QLabel("Период:"))
        top.addWidget(self.period)
        top.addWidget(QLabel("день:"))
        top.addWidget(self.day_cb)
        top.addStretch(1)
        lay.addLayout(top)

        self.labels = {}
        form = QFormLayout()
        for key, title in (("trips", "Поездок"), ("km", "Пробег"), ("time", "Время"), ("avg", "Средняя скорость"),
                           ("max", "Максимальная скорость"), ("events", "События"), ("g", "Самый сильный толчок")):
            self.labels[key] = QLabel("—")
            form.addRow(title, self.labels[key])
        lay.addLayout(form)

        self.strip = DayStrip()
        self.strip.clicked.connect(self.open_at)
        self.legend = QLabel("<small>Полоса дня: цветные отрезки — поездки; высокие метки "
                             "<span style='color:#d32f2f'>Gsn</span> (удар) и <span style='color:#1565c0'>Man</span> (кнопка), "
                             "оранжевые столбики под полосой — пики G и торможения (выше — чаще). Клик открывает ролик в этот момент.</small>")
        lay.addWidget(self.strip)
        lay.addWidget(self.legend)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(8)
        self.tree.setHeaderLabels(["Начало", "Конец", "Время", "Пробег, км", "Средняя, км/ч", "Макс., км/ч",
                                   "Макс. G", "События"])
        self.tree.setRootIsDecorated(False)
        self.tree.itemDoubleClicked.connect(self.open_trip)
        lay.addWidget(self.tree, 1)
        lay.addWidget(QLabel("<small>Двойной щелчок по поездке открывает её первый ролик. Поездка — подряд идущие ролики "
                             "с разрывом не больше 2 минут. Скорость и пробег считаются по GPS.</small>"))

        self.progress_box = QWidget()
        pb = QHBoxLayout(self.progress_box)
        pb.setContentsMargins(0, 0, 0, 0)
        self.bar = QProgressBar()
        stop = QPushButton("Остановить")
        stop.clicked.connect(self.stop_scan)
        pb.addWidget(QLabel("Чтение роликов…"))
        pb.addWidget(self.bar, 1)
        pb.addWidget(stop)
        self.progress_box.setVisible(False)
        lay.addWidget(self.progress_box)

        row = QHBoxLayout()
        self.peak_btn = QPushButton("К самому сильному толчку")
        self.map_btn = QPushButton("Показать на карте")
        self.csv_btn = QPushButton("Сохранить CSV…")
        close = QPushButton("Закрыть")
        self.peak_btn.clicked.connect(self.go_peak)
        self.map_btn.clicked.connect(self.on_map)
        self.csv_btn.clicked.connect(self.save_csv)
        close.clicked.connect(self.reject)
        for b in (self.peak_btn, self.map_btn, self.csv_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)

        self.period.currentIndexChanged.connect(self.reload)
        self.day_cb.currentIndexChanged.connect(self.reload)
        self.reload()

    # --- какие записи брать
    def period_entries(self):
        key, day = self.period.currentData(), self.day_cb.currentData()
        self.day_cb.setEnabled(key != "all")
        if key == "all":
            return [e for d in self.days for e in self.by_day[d]]
        if day is None:
            return []
        span = 7 if key == "week" else 1
        return [e for k in range(span) for e in self.by_day.get(day - timedelta(days=k), [])]

    # --- чтение и показ
    def reload(self, *_):
        self.stop_scan()
        ents = self.period_entries()
        self.tree.clear()
        self.trips, self.totals = [], None
        is_day = self.period.currentData() == "day"
        self.strip.setVisible(is_day)
        self.legend.setVisible(is_day)
        self.strip.set_trips([])
        self.show_totals()
        if not ents:
            return
        self.bar.setRange(0, len(ents))
        self.bar.setValue(0)
        self.progress_box.setVisible(True)
        w = ScanWorker(ents)
        w.progress.connect(lambda a, b: self.bar.setValue(a))
        w.done.connect(lambda items, w=w: self.finished(w, items))
        self.worker = w
        w.start()

    def stop_scan(self):
        w, self.worker = self.worker, None
        if w is not None and w.isRunning():
            w.cancel()
            w.wait(5000)
        self.progress_box.setVisible(False)

    def finished(self, w, items):
        if w is not self.worker:                        # устаревший результат (период уже сменили)
            return
        self.worker = None
        self.progress_box.setVisible(False)
        self.items = items
        self.trips = TS.build_trips(items)
        self.totals = TS.totals(self.trips)
        if self.period.currentData() == "day":
            self.strip.set_trips(self.trips)
        with_date = self.period.currentData() != "day"
        for i, tr in enumerate(self.trips):
            fmt = "%d.%m %H:%M:%S" if with_date else "%H:%M:%S"
            it = QTreeWidgetItem([tr.start.strftime(fmt), tr.end.strftime("%H:%M:%S"), TS.fmt_hms(tr.duration_s),
                                  f"{tr.km:.2f}", f"{tr.avg_moving_kmh:.0f}", f"{tr.max_kmh:.0f}",
                                  f"{tr.max_g:.2f}", TS.fmt_events(tr.events)])
            it.setData(0, Qt.UserRole, i)
            self.tree.addTopLevelItem(it)
        for col in range(7):
            self.tree.resizeColumnToContents(col)
        self.show_totals()

    def show_totals(self):
        t, L = self.totals, self.labels
        has = bool(t and t["trips"])
        self.peak_btn.setEnabled(has and t["max_g_entry"] is not None)
        self.map_btn.setEnabled(has)
        self.csv_btn.setEnabled(has)
        if not has:
            for lbl in L.values():
                lbl.setText("—")
            return
        L["trips"].setText(str(t["trips"]))
        L["km"].setText(f"{t['km']:.1f} км")
        L["time"].setText(f"{TS.fmt_hms(t['duration_s'])} записи, {TS.fmt_hms(t['moving_s'])} в движении")
        L["avg"].setText(f"{t['avg_moving_kmh']:.0f} км/ч (только в движении)")
        L["max"].setText(f"{t['max_kmh']:.0f} км/ч")
        L["events"].setText(TS.fmt_events(t["events"]))
        e = t["max_g_entry"]
        when = e.time + timedelta(seconds=t["max_g_t"])
        L["g"].setText(f"{t['max_g']:.2f} g — {when:%d.%m.%Y %H:%M:%S}")

    # --- действия
    def open_trip(self, item, _col=None):
        i = item.data(0, Qt.UserRole)
        if i is not None and 0 <= i < len(self.trips):
            self.open_entry(self.trips[i].items[0][0])
            self.accept()

    def open_at(self, entry, offset):
        self.open_entry(entry, offset)
        self.accept()

    def go_peak(self):
        if self.totals and self.totals["max_g_entry"] is not None:
            self.open_entry(self.totals["max_g_entry"])
            self.accept()

    def on_map(self):
        gps_trips = [t for t in self.trips if t.has_gps]
        if not gps_trips:
            QMessageBox.information(self, "Карта", "В этом периоде нет данных GPS.")
            return
        key = self.period.currentData()
        title = {"day": self.day_cb.currentText(), "week": "неделя по " + self.day_cb.currentText(),
                 "all": "вся карта"}[key]
        km = sum(t.km for t in gps_trips)
        self.show_map(gps_trips, f"{title}: поездок {len(gps_trips)}, {km:.1f} км. Клик по треку открывает ролик.")
        self.accept()

    def save_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить поездки", f"trips_{self.period.currentData()}.csv",
                                              "CSV (*.csv)")
        if path:
            TS.write_trips_csv(path, self.trips)

    def done(self, result):
        self.stop_scan()
        super().done(result)
