"""Small line icons drawn in code (24x24 grid), so the app ships no image files."""
from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _poly(*pts):
    p = QPainterPath(QPointF(*pts[0]))
    for pt in pts[1:]:
        p.lineTo(*pt)
    return p


def _closed(*pts):
    p = _poly(*pts)
    p.closeSubpath()
    return p


def _circle(cx, cy, r):
    p = QPainterPath()
    p.addEllipse(QPointF(cx, cy), r, r)
    return p


def _rrect(x, y, w, h, r):
    p = QPainterPath()
    p.addRoundedRect(QRectF(x, y, w, h), r, r)
    return p


def _shield():
    p = QPainterPath(QPointF(12, 3))
    p.lineTo(19, 6)
    p.lineTo(19, 11.5)
    p.cubicTo(19, 16, 16, 19.3, 12, 21)
    p.cubicTo(8, 19.3, 5, 16, 5, 11.5)
    p.lineTo(5, 6)
    p.closeSubpath()
    return p


def _moon():
    return _circle(12, 12, 8.5).subtracted(_circle(16.5, 8.5, 7))


def _sun():
    import math
    paths = [_circle(12, 12, 4)]
    for i in range(8):
        a = i * math.pi / 4
        paths.append(_poly((12 + 6.7 * math.cos(a), 12 + 6.7 * math.sin(a)),
                           (12 + 9 * math.cos(a), 12 + 9 * math.sin(a))))
    return paths


# name -> (stroked paths, filled paths)
ICONS = {
    "check": ([_poly((5, 12.5), (10, 17.5), (19, 7.5))], []),
    "chevron": ([_poly((9.5, 6), (15.5, 12), (9.5, 18))], []),
    "folder": ([_closed((3, 6.5), (9.5, 6.5), (11.5, 9), (21, 9), (21, 18.5), (3, 18.5))], []),
    "file": ([_closed((6.5, 3), (14, 3), (18.5, 7.5), (18.5, 21), (6.5, 21)), _poly((14, 3), (14, 7.5), (18.5, 7.5))], []),
    "download": ([_poly((12, 4), (12, 15)), _poly((7.5, 10.5), (12, 15), (16.5, 10.5)), _poly((5, 19.5), (19, 19.5))], []),
    "sun": (_sun(), []),
    "moon": ([], [_moon()]),
    "alert": ([_closed((12, 4), (21, 19.5), (3, 19.5)), _poly((12, 10), (12, 14))], [_circle(12, 16.8, 1.1)]),
    "info": ([_circle(12, 12, 9), _poly((12, 11), (12, 16.5))], [_circle(12, 7.8, 1.1)]),
    "ok": ([_circle(12, 12, 9), _poly((8, 12.3), (11, 15.3), (16.2, 9.2))], []),
    "play": ([], [_closed((8, 5.5), (19, 12), (8, 18.5))]),
    "copy": ([_rrect(9, 9, 11, 11, 2), _poly((15, 8.5), (15, 5), (5, 5), (5, 15), (8.5, 15))], []),
    "open": ([_poly((10, 5), (5, 5), (5, 19), (19, 19), (19, 14)), _poly((13, 5), (19, 5), (19, 11)), _poly((19, 5), (11, 13))], []),
    "shield": ([_shield()], []),
    "bolt": ([_closed((13, 3), (5, 13.5), (11.5, 13.5), (10.5, 21), (19, 10), (12.5, 10))], []),
    "terminal": ([_rrect(3, 5, 18, 14, 2.5), _poly((7, 10), (10, 12.5), (7, 15)), _poly((12.5, 15), (16.5, 15))], []),
}


def pixmap(name: str, color, size: int = 18, scale: float = 2.0, width: float = 1.9) -> QPixmap:
    px = QPixmap(int(size * scale), int(size * scale))
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size * scale / 24, size * scale / 24)
    stroked, filled = ICONS[name]
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    for path in stroked:
        p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    for path in filled:
        p.drawPath(path)
    p.end()
    px.setDevicePixelRatio(scale)
    return px


def icon(name: str, color, size: int = 18) -> QIcon:
    return QIcon(pixmap(name, color, size))


def check_icon_file(color: str) -> str:
    """The style sheet needs the checkbox tick as a file."""
    folder = Path(tempfile.gettempdir()) / "t2p-migrator"
    folder.mkdir(exist_ok=True)
    path = folder / f"check-{color.strip('#')}.png"
    if not path.exists():
        px = pixmap("check", color, 17, scale=2.0, width=3.0)
        px.setDevicePixelRatio(1.0)
        px.scaled(17, 17, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(str(path), "PNG")
    return str(path)
