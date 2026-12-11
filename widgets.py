import html
import json

import pyqtgraph as pg
from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLabel, QPushButton, QStackedWidget,
                               QTextBrowser, QVBoxLayout, QWidget)

from labels import COLOR, FLAG, KIND

# ---------------------------------------------------------------- видео
class Pane(QWidget):
    """Одинаковые панели для передней и задней камеры."""
    def __init__(self, title, sound=True):
        super().__init__()
        self.video = QVideoWidget()
        self.empty = QLabel("нет записи")
        self.empty.setAlignment(Qt.AlignCenter)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.video)
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(1.0 if sound else 0.0)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel(f"<b>{title}</b>"))
        lay.addWidget(self.stack, 1)

    def load(self, path):
        self.stack.setCurrentIndex(1 if path else 0)
        self.player.setSource(QUrl.fromLocalFile(str(path)) if path else QUrl())


# ---------------------------------------------------------------- карта
MAP_HTML = """<!doctype html><html><head><meta charset='utf-8'>
<link rel='stylesheet' href='https://unpkg.com/leaflet@1.9.4/dist/leaflet.css'/>
<script src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js'></script>
<style>html,body,#m{height:100%;margin:0}
.ev{background:rgba(0,0,0,.72);color:#fff;border:0;box-shadow:none;font:12px sans-serif;padding:1px 6px}
.ev:before{display:none}</style></head><body><div id='m'></div><script>
var map=L.map('m',{attributionControl:false}).setView([35.68,139.76],13);
var osm=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19});
var sat=L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',{maxZoom:19,maxNativeZoom:17});
var lab=L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}',{maxZoom:19,maxNativeZoom:17});
var BASE={map:[osm],sat:[sat],hyb:[sat,lab]},cur=[];
function setBase(m){cur.forEach(function(l){map.removeLayer(l)});cur=BASE[m]||BASE.map;cur.forEach(function(l){l.addTo(map)});}
var line=null,dot=null,evLayer=L.layerGroup().addTo(map);
function setTrack(pts){
  if(line){map.removeLayer(line);line=null}
  if(dot){map.removeLayer(dot);dot=null}
  evLayer.clearLayers();
  if(!pts.length)return;
  line=L.polyline(pts,{color:'#d33',weight:4}).addTo(map);
  map.fitBounds(line.getBounds(),{padding:[30,30]});
  dot=L.circleMarker(pts[0],{radius:7,color:'#fff',weight:2,fillColor:'#17f',fillOpacity:1}).addTo(map);
}
function setPos(a,b){if(dot)dot.setLatLng([a,b]);}
function setEvents(list){
  evLayer.clearLayers();
  list.forEach(function(e){
    var m=L.circleMarker([e[0],e[1]],{radius:8,color:'#fff',weight:2,fillColor:e[3],fillOpacity:1}).addTo(evLayer);
    m.bindTooltip(e[2],{permanent:true,direction:'top',offset:[0,-6],className:'ev'});
  });
}
setBase('map');
</script></body></html>"""


class MapView(QWebEngineView):
    def __init__(self):
        super().__init__()
        self._ready, self._pending, self._events, self._base = False, None, [], "map"
        self.loadFinished.connect(self._loaded)
        self.setHtml(MAP_HTML, QUrl("https://zdr035-viewer.local/"))

    def _js(self, code):
        if self._ready:
            self.page().runJavaScript(code)

    def _loaded(self, ok):
        self._ready = ok
        if ok:
            self._js(f"setBase({json.dumps(self._base)})")
            if self._pending is not None:
                self.set_track(self._pending)
            if self._events:
                self.set_events(self._events)

    def set_track(self, pts):
        self._pending, self._events = pts, []
        self._js(f"setTrack({json.dumps([[a, b] for a, b in pts])})")

    def set_events(self, events):
        """events: [(lat, lon, подпись, цвет)]"""
        self._events = events
        self._js(f"setEvents({json.dumps([list(e) for e in events], ensure_ascii=False)})")

    def set_pos(self, lat, lon):
        self._js(f"setPos({lat},{lon})")

    def set_base(self, mode):
        self._base = mode
        self._js(f"setBase({json.dumps(mode)})")


class MapPanel(QWidget):
    """Карта + переключатель подложки под ней."""
    def __init__(self):
        super().__init__()
        self.view = MapView()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        group, self.btns = QButtonGroup(self), {}
        for key, text in (("map", "Карта"), ("sat", "Спутник"), ("hyb", "Гибрид")):
            b = QPushButton(text)
            b.setCheckable(True)
            group.addButton(b)
            b.clicked.connect(lambda _=False, k=key: self.view.set_base(k))
            row.addWidget(b)
            self.btns[key] = b
        row.addStretch(1)
        lay.addLayout(row)
        self.btns["map"].setChecked(True)

    def set_track(self, pts):
        self.view.set_track(pts)

    def set_events(self, events):
        self.view.set_events(events)

    def set_pos(self, lat, lon):
        self.view.set_pos(lat, lon)


# ---------------------------------------------------------------- таймлайн
class Timeline(QWidget):
    seek_requested = Signal(float)          # секунды от начала ролика

    def __init__(self):
        super().__init__()
        self.glw = pg.GraphicsLayoutWidget()
        self.gplot = self.glw.addPlot(row=0, col=0)
        self.splot = self.glw.addPlot(row=1, col=0)
        self.splot.setXLink(self.gplot)
        self.gplot.setLabel("left", "G")
        self.splot.setLabel("left", "км/ч")
        self.splot.setLabel("bottom", "сек от начала ролика")
        self.gplot.addLegend(offset=(10, 5))
        for p in (self.gplot, self.splot):
            p.setMouseEnabled(x=False, y=False)
            p.setMenuEnabled(False)
            p.hideButtons()
            p.showGrid(x=True, y=True, alpha=0.25)
        self._items, self._busy = [], False
        self.cursors = []
        for p in (self.gplot, self.splot):
            c = pg.InfiniteLine(pos=0, angle=90, movable=True, pen=pg.mkPen("w", width=2))
            c.sigPositionChanged.connect(self._dragged)
            p.addItem(c)
            self.cursors.append(c)
        self.glw.scene().sigMouseClicked.connect(self._clicked)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.glw)

    # курсор и перемотка
    def _dragged(self, line):
        if self._busy:
            return
        self._busy = True
        for c in self.cursors:
            if c is not line:
                c.setPos(line.value())
        self._busy = False
        self.seek_requested.emit(max(0.0, line.value()))

    def _clicked(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        for p in (self.gplot, self.splot):
            if p.sceneBoundingRect().contains(ev.scenePos()):
                x = max(0.0, p.vb.mapSceneToView(ev.scenePos()).x())
                self.set_cursor(x)
                self.seek_requested.emit(x)
                return

    def set_cursor(self, sec):
        self._busy = True
        for c in self.cursors:
            c.setPos(sec)
        self._busy = False

    # данные
    def set_data(self, tel, duration, markers):
        for plot, item in self._items:
            plot.removeItem(item)
        self._items.clear()
        demo = " — ДЕМО-ДАННЫЕ" if tel and tel.demo else ""
        self.gplot.setTitle(("G-сенсор" + demo) if tel else "G-сенсор: нет данных")
        self.splot.setTitle(("Скорость (GPS)" + demo) if tel and tel.gps else "Скорость: нет данных")
        if tel:
            for name, ys, col in (("X", tel.gx, "#e53935"), ("Y", tel.gy, "#43a047"),
                                  ("Z", tel.gz, "#1e88e5")):
                self._add(self.gplot, self.gplot.plot(tel.t, ys, pen=pg.mkPen(col, width=1.5), name=name))
            if tel.gps:
                self._add(self.splot, self.splot.plot([p[0] for p in tel.gps], [p[3] for p in tel.gps],
                                                     pen=pg.mkPen("#fbc02d", width=2)))
        for t, label in markers:
            col = COLOR.get(label, "#cccccc")
            for plot in (self.gplot, self.splot):
                ln = pg.InfiniteLine(
                    pos=t, angle=90, movable=False,
                    pen=pg.mkPen(col, width=2, style=Qt.DashLine),
                    label=label,
                    labelOpts={"position": 0.92 if plot is self.gplot else 0.12, "color": col,
                               "fill": (0, 0, 0, 160), "movable": False})
                plot.addItem(ln)
                self._add(plot, ln)
        if duration > 0:
            self.gplot.setXRange(0, duration, padding=0.01)

    def _add(self, plot, item):
        self._items.append((plot, item))


# ---------------------------------------------------------------- информация
def _size(p):
    try:
        return f"{p.stat().st_size / 1e6:.1f} МБ"
    except OSError:
        return "?"


class InfoPanel(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.setOpenLinks(False)
        self.setPlaceholderText("Выберите запись в списке")

    def show_entry(self, e, front_media, rear_media, tel, events=(), note=""):
        if e is None:
            self.clear()
            return
        esc = html.escape
        rows = []

        def row(k, v):
            rows.append(f"<tr><td style='padding-right:10px'><b>{k}</b></td><td>{v}</td></tr>")

        if note:
            row("Метка", f"<b>{esc(note)}</b>")
        row("Папка", e.category)
        col = COLOR.get(e.kind, "inherit")
        row("Тип", f"<span style='color:{col}'><b>{esc(e.kind or '?')}</b></span> — "
                   f"{KIND.get(e.kind, 'неизвестный тип')}")
        row("Время (из имени)", f"{e.time:%Y-%m-%d %H:%M:%S}"
            + ("" if e.time_reliable else " <b style='color:#c62828'>⚠ недостоверно</b>"))
        for f in e.flags:
            row(f"Метка <span style='color:{COLOR.get(f, 'inherit')}'>{esc(f)}</span>", FLAG.get(f, "?"))
        for title, path, media in (("Передняя", e.front, front_media), ("Задняя", e.rear, rear_media)):
            if not path:
                row(title, "<i>нет файла</i>")
                continue
            row(title, f"{esc(path.name)} ({_size(path)})")
            m = media or {}
            row("&nbsp;&nbsp;видео", ", ".join(str(m[k]) for k in ("res", "codec", "fps", "dur") if m.get(k)) or "—")
            row("&nbsp;&nbsp;путь", f"<small>{esc(str(path.parent))}</small>")
        if tel is None:
            row("Телеметрия", "не найдена")
        else:
            src = "<b style='color:#c62828'>ДЕМО (синтетические данные)</b>" if tel.demo else "из файла"
            row("Телеметрия", src)
            row("GPS-точек", len(tel.gps))
            row("Макс. G", f"{tel.max_g():.2f}")
            if events:
                cnt = {}
                for _, lbl in events:
                    cnt[lbl] = cnt.get(lbl, 0) + 1
                row("События (авто)", ", ".join(
                    f"<span style='color:{COLOR.get(k, 'inherit')}'>{esc(k)}</span> ×{v}" for k, v in cnt.items())
                    + "<br><small>по порогам: G ≥ 0.6, падение скорости ≥ 15 км/ч за 2 с</small>")
            if tel.stamps:
                row("Время в данных", f"{tel.stamps[0]} … {tel.stamps[1][11:]}")
            if tel.temp:
                row("Поле T", f"{min(tel.temp):g} … {max(tel.temp):g}")
            if tel.volt:
                row("Поле V (В)", f"{min(tel.volt):g} … {max(tel.volt):g}")
        self.setHtml(f"<table>{''.join(rows)}</table>")
