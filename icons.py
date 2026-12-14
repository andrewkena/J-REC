"""Иконки кнопок плеера. Векторные (SVG), рисуются в нужный цвет и в чёткости экрана."""

_TRI = "M7.5 5.2v13.6L19 12z"
SHAPES = {
    "play": f'<path d="{_TRI}"/>',
    "pause": '<rect x="6" y="5" width="4.2" height="14" rx="1.3"/><rect x="13.8" y="5" width="4.2" height="14" rx="1.3"/>',
    "reverse": f'<g transform="translate(24 0) scale(-1 1)"><path d="{_TRI}"/></g>',
    "frame_fwd": '<path d="M5 5.4v13.2L15.5 12z"/><rect x="17.4" y="5.4" width="2.8" height="13.2" rx="1.2"/>',
    "next": '<path d="M3 6v12l7.2-6z"/><path d="M10.4 6v12l7.2-6z"/><rect x="19" y="5.6" width="2.6" height="12.8" rx="1.1"/>',
}
SHAPES["frame_back"] = f'<g transform="translate(24 0) scale(-1 1)">{SHAPES["frame_fwd"]}</g>'
SHAPES["prev"] = f'<g transform="translate(24 0) scale(-1 1)">{SHAPES["next"]}</g>'


def svg_text(name, color="#000000"):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" '
            f'fill="{color}" stroke="{color}" stroke-width="1.6" stroke-linejoin="round">{SHAPES[name]}</svg>')


def pixmap(name, color, size=24):
    from PySide6.QtCore import QByteArray, QRectF, Qt
    from PySide6.QtGui import QGuiApplication, QPainter, QPixmap
    from PySide6.QtSvg import QSvgRenderer
    screen = QGuiApplication.primaryScreen()
    dpr = screen.devicePixelRatio() if screen else 1.0
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.transparent)
    painter = QPainter(px)
    QSvgRenderer(QByteArray(svg_text(name, color).encode("utf-8"))).render(painter, QRectF(0, 0, size, size))
    painter.end()
    return px


def icon(name, color=None, size=24):
    """QIcon цвета текста кнопок текущей темы (или заданного цвета)."""
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication
    color = color or QApplication.palette().buttonText().color().name()
    ic = QIcon()
    ic.addPixmap(pixmap(name, color, size), QIcon.Normal)
    ic.addPixmap(pixmap(name, "#8a8a8a", size), QIcon.Disabled)
    return ic
