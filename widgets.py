import html
import json
from datetime import timedelta

import pyqtgraph as pg
from PySide6.QtCore import QPointF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QStackedWidget,
                               QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import tileserver
import datafmt
from gball import ball_xy, level_color
from labels import COLOR, FLAG, KIND
from settings import SETTINGS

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
<link rel='stylesheet' href='/lib/leaflet.css'/>
<script src='/lib/leaflet.js'></script>
<style>html,body,#m{height:100%;margin:0}#m{position:relative;background:#1e1e1e}
.ev{background:rgba(0,0,0,.72);color:#fff;border:0;box-shadow:none;font:12px sans-serif;padding:1px 6px}
.ev:before{display:none}</style></head><body><div id='m'></div><script>
if (typeof L === 'undefined') {
  /* Leaflet не загрузился (нет интернета и нет кэша): рисуем только трек, события и позицию */
  (function(){
    window.mode='fallback';
    var NS='http://www.w3.org/2000/svg',root=document.getElementById('m');
    var svg=document.createElementNS(NS,'svg');
    svg.setAttribute('width','100%');svg.setAttribute('height','100%');root.appendChild(svg);
    var note=document.createElement('div');
    note.textContent='Нет интернета: карты нет, показан только трек';
    note.style.cssText='position:absolute;left:8px;top:6px;color:#ccc;font:12px sans-serif';
    root.appendChild(note);
    var pts=[],evs=[],cur=null,P=null,dot=null,tracks=[];
    function mk(tag,attrs,text){var e=document.createElementNS(NS,tag);
      for(var k in attrs)e.setAttribute(k,attrs[k]);if(text)e.textContent=text;svg.appendChild(e);return e;}
    function proj(){
      var w=svg.clientWidth||300,h=svg.clientHeight||300,pad=34,all=pts.slice();
      evs.forEach(function(e){all.push([e[0],e[1]])});
      var la=all.map(function(p){return p[0]}),lo=all.map(function(p){return p[1]});
      var a0=Math.min.apply(null,la),a1=Math.max.apply(null,la),o0=Math.min.apply(null,lo),o1=Math.max.apply(null,lo);
      var k=Math.cos((a0+a1)/2*Math.PI/180),dx=Math.max((o1-o0)*k,1e-6),dy=Math.max(a1-a0,1e-6);
      var s=Math.min((w-2*pad)/dx,(h-2*pad)/dy),ox=(w-dx*s)/2,oy=(h-dy*s)/2;
      return function(a,o){return [ox+(o-o0)*k*s,h-(oy+(a-a0)*s)];};
    }
    function draw(){
      while(svg.firstChild)svg.removeChild(svg.firstChild);
      dot=null;P=null;
      if(!pts.length)return;
      P=proj();
      function line(a,color){mk('polyline',{points:a.map(function(p){var q=P(p[0],p[1]);return q[0]+','+q[1]}).join(' '),
        fill:'none',stroke:color,'stroke-width':4,'stroke-linejoin':'round'});}
      if(tracks.length)tracks.forEach(function(t){line(t.pts,t.color);});else line(pts,'#d33');
      evs.forEach(function(e){var q=P(e[0],e[1]);
        mk('circle',{cx:q[0],cy:q[1],r:8,fill:e[3],stroke:'#fff','stroke-width':2});
        mk('text',{x:q[0]+10,y:q[1]-8,fill:'#fff','font-size':12,'font-family':'sans-serif'},e[2]);});
      if(cur){var q=P(cur[0],cur[1]);
        dot=mk('circle',{cx:q[0],cy:q[1],r:7,fill:'#17f',stroke:'#fff','stroke-width':2});}
    }
    window.setBase=function(){};
    window.setTrack=function(p){tracks=[];pts=p;evs=[];cur=p.length?p[0]:null;draw();};
    window.setTracks=function(l){tracks=l.filter(function(t){return t.pts.length});
      pts=[].concat.apply([],tracks.map(function(t){return t.pts}));evs=[];cur=null;draw();};
    window.setEvents=function(l){evs=l;draw();};
    window.setPos=function(a,b){cur=[a,b];
      if(dot&&P){var q=P(a,b);dot.setAttribute('cx',q[0]);dot.setAttribute('cy',q[1]);}else draw();};
    window.addEventListener('resize',draw);
  })();
} else {
  window.mode='leaflet';
  var map=L.map('m',{attributionControl:false}).setView([20,0],2);
  function tl(p,o){return L.tileLayer('/tiles/'+p+'/{z}/{x}/{y}',o);}
  var osm=tl('osm',{maxZoom:19}),sat=tl('sat',{maxZoom:19,maxNativeZoom:17}),lab=tl('lab',{maxZoom:19,maxNativeZoom:17});
  var BASE={map:[osm],sat:[sat],hyb:[sat,lab]},cur=[];
  window.setBase=function(m){cur.forEach(function(l){map.removeLayer(l)});cur=BASE[m]||BASE.map;
    cur.forEach(function(l){l.addTo(map)});};
  var line=null,dot=null,evLayer=L.layerGroup().addTo(map),dayLayer=L.layerGroup().addTo(map);
  window.setTrack=function(pts){
    dayLayer.clearLayers();
    if(line){map.removeLayer(line);line=null}
    if(dot){map.removeLayer(dot);dot=null}
    evLayer.clearLayers();
    if(!pts.length)return;
    line=L.polyline(pts,{color:'#d33',weight:4}).addTo(map);
    map.invalidateSize();
    map.fitBounds(line.getBounds(),{padding:[30,30]});
    dot=L.circleMarker(pts[0],{radius:7,color:'#fff',weight:2,fillColor:'#17f',fillOpacity:1}).addTo(map);
  };
  window.setTracks=function(list){
    dayLayer.clearLayers();
    if(line){map.removeLayer(line);line=null}
    if(dot){map.removeLayer(dot);dot=null}
    evLayer.clearLayers();
    var all=[];
    list.forEach(function(t){
      if(!t.pts.length)return;
      var pl=L.polyline(t.pts,{color:t.color,weight:5,opacity:0.9}).addTo(dayLayer);
      pl.on('click',function(){window.location.href='jrec://clip/'+t.id;});
      pl.bindTooltip(t.label||'',{sticky:true});
      all=all.concat(t.pts);
    });
    if(all.length){map.invalidateSize();map.fitBounds(L.latLngBounds(all),{padding:[30,30]});}
  };
  window.setPos=function(a,b){if(dot)dot.setLatLng([a,b]);};
  window.setEvents=function(list){
    evLayer.clearLayers();
    list.forEach(function(e){
      var m=L.circleMarker([e[0],e[1]],{radius:8,color:'#fff',weight:2,fillColor:e[3],fillOpacity:1}).addTo(evLayer);
      m.bindTooltip(e[2],{permanent:true,direction:'top',offset:[0,-6],className:'ev'});
    });
  };
  window.setBase('map');
}
</script></body></html>"""


class _MapPage(QWebEnginePage):
    """Клик по треку на карте дня уходит в Python как переход на jrec://clip/<номер>."""
    clip_clicked = Signal(int)

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        if url.scheme() == "jrec":
            try:
                self.clip_clicked.emit(int(url.path().strip("/")))
            except ValueError:
                pass
            return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)


class MapView(QWebEngineView):
    """Страница карты отдаётся локальным сервером (tileserver): плитки кэшируются на диск."""
    clip_clicked = Signal(int)

    def __init__(self):
        super().__init__()
        self._ready, self._pending, self._events, self._tracks = False, None, [], None
        self._base, self._mode = "map", "leaflet"
        self._page = _MapPage(self)
        self._page.clip_clicked.connect(self.clip_clicked)
        self.setPage(self._page)
        self.loadFinished.connect(self._loaded)
        self.load(QUrl(tileserver.get_server(MAP_HTML).url))

    def _js(self, code):
        if self._ready:
            self.page().runJavaScript(code)

    def _loaded(self, ok):
        self._ready = ok
        if not ok:
            return
        self._js(f"setBase({json.dumps(self._base)})")
        if self._tracks is not None:
            self._js(f"setTracks({json.dumps(self._tracks, ensure_ascii=False)})")
        elif self._pending is not None:
            self._js(f"setTrack({json.dumps([[a, b] for a, b in self._pending])})")
        if self._events:
            self._js(self._events_js(self._events))
        self.page().runJavaScript("window.mode", lambda m: setattr(self, "_mode", m or "leaflet"))

    @staticmethod
    def _events_js(events):
        return f"setEvents({json.dumps([list(e) for e in events], ensure_ascii=False)})"

    def set_tracks(self, tracks):
        """Карта дня: [{id, color, label, pts}] — все треки сразу, клик по треку = clip_clicked(id)."""
        self._tracks, self._pending, self._events = tracks, None, []
        if self._mode == "fallback" and self._ready:
            self._ready = False
            self.reload()
            return
        self._js(f"setTracks({json.dumps(tracks, ensure_ascii=False)})")

    def set_track(self, pts):
        self._pending, self._events, self._tracks = pts, [], None
        if self._mode == "fallback" and self._ready:        # вдруг связь появилась — пробуем загрузить Leaflet заново
            self._ready = False
            self.reload()
            return
        self._js(f"setTrack({json.dumps([[a, b] for a, b in pts])})")

    def set_events(self, events):
        """events: [(lat, lon, подпись, цвет)]"""
        self._events = events
        self._js(self._events_js(events))

    def set_pos(self, lat, lon):
        self._js(f"setPos({lat},{lon})")

    def set_base(self, mode):
        self._base = mode
        self._js(f"setBase({json.dumps(mode)})")


class MapPanel(QWidget):
    """Карта + переключатель подложки под ней. Пока нет данных GPS — заглушка с текстом."""
    clip_clicked = Signal(int)          # клик по треку на карте дня
    day_closed = Signal()
    def __init__(self):
        super().__init__()
        self.view = MapView()
        self.view.clip_clicked.connect(self.clip_clicked)
        self.day_bar = QWidget()
        hb = QHBoxLayout(self.day_bar)
        hb.setContentsMargins(4, 2, 4, 2)
        self.day_lbl = QLabel()
        close = QPushButton("Закрыть")
        close.clicked.connect(lambda: self.day_closed.emit())
        hb.addWidget(self.day_lbl, 1)
        hb.addWidget(close)
        self.day_bar.setVisible(False)
        self.placeholder = QLabel("Нет данных GPS")
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setStyleSheet("color: #8a8a8a; font-size: 18px;")
        self.stack = QStackedWidget()
        self.stack.addWidget(self.placeholder)      # 0 — нет данных
        self.stack.addWidget(self.view)             # 1 — карта
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.day_bar)
        lay.addWidget(self.stack, 1)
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
        self._show(False)

    def _show(self, has_data):
        self.stack.setCurrentIndex(1 if has_data else 0)
        for b in self.btns.values():
            b.setEnabled(has_data)

    def set_track(self, pts):
        self.day_bar.setVisible(False)
        self._show(bool(pts))                       # нет трека (или карта не открыта) — «Нет данных GPS»
        self.view.set_track(pts)

    def set_tracks(self, tracks, caption=""):
        """Карта дня: все треки сразу; сверху подпись и кнопка «Закрыть»."""
        self.day_lbl.setText(caption)
        self.day_bar.setVisible(True)
        self._show(any(t["pts"] for t in tracks))
        self.view.set_tracks(tracks)

    def set_events(self, events):
        self.view.set_events(events)

    def current_base(self):
        return next((k for k, b in self.btns.items() if b.isChecked()), "map")

    def set_base_mode(self, key):
        if key in self.btns:
            self.btns[key].setChecked(True)
            self.view.set_base(key)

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
                    + f"<br><small>по порогам: G ≥ {SETTINGS.get('g_peak'):g}, падение скорости ≥ "
                    f"{SETTINGS.get('brake_drop'):g} км/ч за {SETTINGS.get('brake_window'):g} с</small>")
            if tel.stamps:
                row("Время в данных", f"{tel.stamps[0]} … {tel.stamps[1][11:]}")
            if tel.temp:
                row("Поле T", f"{min(tel.temp):g} … {max(tel.temp):g}")
            if tel.volt:
                row("Поле V (В)", f"{min(tel.volt):g} … {max(tel.volt):g}")
        self.setHtml(f"<table>{''.join(rows)}</table>")


# ---------------------------------------------------------------- события
class EventsPanel(QWidget):
    """Список отметок ролика: двойной щелчок — перейти к событию, кнопка — выгрузить в CSV."""
    jump = Signal(float)
    export = Signal()

    def __init__(self):
        super().__init__()
        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Время", "Событие", "Данные"])
        self.tree.setRootIsDecorated(False)
        self.tree.itemDoubleClicked.connect(lambda item, _col: self.jump.emit(item.data(0, Qt.UserRole)))
        self.btn = QPushButton("Сохранить CSV…")
        self.btn.clicked.connect(lambda: self.export.emit())
        self.btn.setEnabled(False)
        hint = QLabel("<small>Двойной щелчок — перейти к событию (за 2 с до него).</small>")
        lay = QVBoxLayout(self)
        lay.addWidget(self.tree, 1)
        lay.addWidget(hint)
        lay.addWidget(self.btn)

    def set_events(self, rows):
        """rows: [(время_с, метка, описание, данные_текстом)]"""
        self.tree.clear()
        for t, label, desc, data in rows:
            it = QTreeWidgetItem([f"{int(t) // 60}:{t % 60:04.1f}", label, data])
            it.setData(0, Qt.UserRole, float(t))
            it.setToolTip(1, desc)
            it.setForeground(1, QBrush(QColor(COLOR.get(label, "#9e9e9e"))))
            self.tree.addTopLevelItem(it)
        for col in range(3):
            self.tree.resizeColumnToContents(col)
        self.btn.setEnabled(bool(rows))


# ---------------------------------------------------------------- данные под камерами
class GBall(QWidget):
    """«Шарик» перегрузки: смещение по двум осям датчика, цвет — по суммарному G; край круга = 1 g."""
    SCALE_G = 1.0

    def __init__(self):
        super().__init__()
        self.setMinimumSize(80, 80)
        self._x = self._y = self._mag = 0.0

    def sizeHint(self):
        return QSize(88, 88)

    def set_value(self, x, y, mag):
        self._x, self._y, self._mag = x, y, mag
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = min(self.width(), self.height()) / 2 - 4
        c = QPointF(self.width() / 2, self.height() / 2)
        p.setBrush(QColor(0, 0, 0, 110))
        p.setPen(QPen(QColor(150, 150, 150), 1.5))
        p.drawEllipse(c, r, r)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(150, 150, 150, 130), 1))
        p.drawEllipse(c, r / 2, r / 2)
        p.drawLine(QPointF(c.x() - r, c.y()), QPointF(c.x() + r, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - r), QPointF(c.x(), c.y() + r))
        k = r / self.SCALE_G
        dx, dy = self._x * k, self._y * k
        d = (dx * dx + dy * dy) ** 0.5
        if d > r:                                   # за краем круга — прижимаем к краю
            dx, dy = dx * r / d, dy * r / d
        p.setPen(QPen(QColor(255, 255, 255), 1.5))
        p.setBrush(QColor(level_color(self._mag)))
        p.drawEllipse(QPointF(c.x() + dx, c.y() - dy), 6, 6)
        p.end()


class DataHud(QWidget):
    """Полоса под камерами. Слева: дата и координаты; затем скорость и её максимум; справа: ускорение,
    под ним максимумы, и шарик перегрузки. Блоки разделены чертами. Максимумы — за весь текущий ролик."""
    GREY = "color: #8a8a8a;"

    def __init__(self):
        super().__init__()
        self.time_lbl, self.pos_lbl = QLabel(), QLabel()
        self.speed_lbl, self.smax_lbl = QLabel(), QLabel()
        self.g_lbl, self.gmax_lbl, self.gaxes_lbl = QLabel(), QLabel(), QLabel()
        for lbl, pt, bold, width, grey in ((self.time_lbl, 12, True, 160, False), (self.pos_lbl, 11, False, 160, False),
                                           (self.speed_lbl, 18, True, 110, False), (self.smax_lbl, 9, False, 110, True),
                                           (self.g_lbl, 18, True, 120, False), (self.gmax_lbl, 9, False, 120, True),
                                           (self.gaxes_lbl, 9, False, 120, True)):
            f = lbl.font()
            f.setPointSize(pt)
            f.setBold(bold)
            lbl.setFont(f)
            lbl.setMinimumWidth(width)
            if grey:
                lbl.setStyleSheet(self.GREY)
        self.smax_lbl.setToolTip("Максимальная скорость за текущий ролик")
        self.gmax_lbl.setToolTip("Максимальное ускорение за текущий ролик")
        self.gaxes_lbl.setToolTip("Максимум по каждой оси датчика за текущий ролик")
        self.ball = GBall()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 2, 8, 2)
        lay.setSpacing(12)
        lay.addWidget(self._column(self.time_lbl, self.pos_lbl))
        lay.addWidget(self._separator())
        lay.addWidget(self._column(self.speed_lbl, self.smax_lbl))
        lay.addStretch(1)
        lay.addWidget(self._separator())
        lay.addWidget(self._column(self.g_lbl, self.gmax_lbl, self.gaxes_lbl))
        lay.addWidget(self.ball)
        self.clear()

    @staticmethod
    def _column(*labels):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        for lbl in labels:
            v.addWidget(lbl)
        return box

    @staticmethod
    def _separator():
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setFrameShadow(QFrame.Sunken)
        return line

    def clear(self):
        self.time_lbl.setText("—")
        self.pos_lbl.setText("нет GPS")
        self.speed_lbl.setText("— км/ч")
        self.smax_lbl.setText("макс. — км/ч")
        self.g_lbl.setText("— g")
        self.gmax_lbl.setText("макс. — g")
        self.gaxes_lbl.setText("X — · Y — · Z —")
        self.ball.set_value(0.0, 0.0, 0.0)

    def update_from(self, entry, tel, sec):
        if entry is None or tel is None or not tel.t:
            return self.clear()
        s = datafmt.sample_at(tel, sec)
        mx = datafmt.clip_maxima(tel)
        self.time_lbl.setText(s["clock"] or (entry.time + timedelta(seconds=sec)).strftime("%Y-%m-%d %H:%M:%S"))
        self.pos_lbl.setText(f"{s['lat']:.5f}, {s['lon']:.5f}" if s["lat"] is not None else "нет GPS")
        self.speed_lbl.setText(f"{s['speed']:.0f} км/ч" if s["speed"] is not None else "— км/ч")
        self.smax_lbl.setText(f"макс. {mx['speed']:.0f} км/ч" if mx["speed"] is not None else "макс. — км/ч")
        self.g_lbl.setText(f"{s['g']:.2f} g")
        self.gmax_lbl.setText(f"макс. {mx['g']:.2f} g")
        self.gaxes_lbl.setText(f"X {mx['x']:.2f} · Y {mx['y']:.2f} · Z {mx['z']:.2f}")
        x, y = ball_xy(s["x"], s["y"], s["z"], SETTINGS.get("ball_h"), SETTINGS.get("ball_v"),
                       SETTINGS.get("ball_sign_h"), SETTINGS.get("ball_sign_v"))
        self.ball.set_value(x, y, s["g"])
