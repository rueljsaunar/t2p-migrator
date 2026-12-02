"""Reusable interface pieces: the progress rail, stat ledger, banners, pills and helpers."""
from __future__ import annotations

import traceback
import weakref

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QPushButton, QSizePolicy, QTreeWidget, QVBoxLayout, QWidget)

from . import icons, theme
from .engine import EngineError

STATE = {"dark": False}
THEMED: "weakref.WeakSet" = weakref.WeakSet()   # widgets with a retheme() method


def tok(name: str) -> str:
    return theme.tokens(STATE["dark"])[name]


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


# ----------------------------------------------------------------------------- helpers
def label(text: str = "", role: str | None = None, wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if role:
        lb.setProperty("role", role)
    lb.setWordWrap(wrap)
    if wrap:
        lb.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
    return lb


def pill(text: str, kind: str = "plain") -> QLabel:
    lb = QLabel(text)
    lb.setProperty("pill", kind)
    lb.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Maximum)
    return lb


def rule(vertical: bool = False) -> QFrame:
    f = QFrame()
    f.setObjectName("vrule" if vertical else "rule")
    return f


def button(text: str, kind: str | None = None, icon_name: str | None = None) -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    b.setCursor(Qt.PointingHandCursor)
    if icon_name:
        b._icon_name = icon_name
        b._icon_tone = "accentInk" if kind == "primary" else "ink2"
        b.setIcon(icons.icon(icon_name, tok(b._icon_tone)))
        b.setIconSize(QSize(16, 16))
        b.retheme = lambda b=b: b.setIcon(icons.icon(b._icon_name, tok(b._icon_tone)))
        THEMED.add(b)
    return b


def panel(margins=(20, 16, 20, 16), spacing: int = 12) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("panel")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return f, lay


def clear_layout(lay) -> None:
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif item.layout():
            clear_layout(item.layout())


def make_tree(headers: list[str], stretch: int = 0, widths: dict | None = None) -> QTreeWidget:
    t = QTreeWidget()
    t.setHeaderLabels(headers)
    t.setRootIsDecorated(False)
    t.setSelectionMode(QAbstractItemView.NoSelection)
    t.setFocusPolicy(Qt.NoFocus)
    t.setUniformRowHeights(False)
    t.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    h = t.header()
    h.setStretchLastSection(False)
    h.setSectionsMovable(False)
    h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    for i in range(len(headers)):
        h.setSectionResizeMode(i, QHeaderView.Stretch if i == stretch else QHeaderView.Fixed)
        if widths and i in widths:
            t.setColumnWidth(i, widths[i])
    return t


ROW_H = 44


def add_row(tree: QTreeWidget, texts: list[str], cell: QWidget | list | None = None, col: int = -1,
            data=None, checked: bool | None = None) -> "QTreeWidgetItem":
    """Add one row. `cell` is a widget (or list of widgets) placed in column `col`."""
    from PySide6.QtWidgets import QTreeWidgetItem
    it = QTreeWidgetItem([str(t) for t in texts])
    it.setSizeHint(0, QSize(0, ROW_H))
    if data is not None:
        it.setData(0, Qt.UserRole, data)
    if checked is not None:
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
        it.setCheckState(0, Qt.Checked if checked else Qt.Unchecked)
    tree.addTopLevelItem(it)
    if cell is not None:
        holder = QWidget()
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(4, 0, 4, 0)
        hl.setSpacing(6)
        for w in (cell if isinstance(cell, list) else [cell]):
            hl.addWidget(w, 0, Qt.AlignVCenter)
        hl.addStretch(1)
        tree.setItemWidget(it, col if col >= 0 else tree.columnCount() - 1, holder)
    return it


def fit_tree(tree: QTreeWidget, max_rows: int = 7) -> None:
    """Size the list to its rows, scrolling only past max_rows, so pages have no empty boxes."""
    rows = max(1, min(tree.topLevelItemCount(), max_rows))
    tree.setFixedHeight(tree.header().sizeHint().height() + rows * ROW_H + 12)


# ----------------------------------------------------------------------------- background work
class Worker(QThread):
    line = Signal(str)
    ok = Signal(object)
    err = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.ok.emit(self.fn(self.line.emit))
        except EngineError as e:
            self.err.emit(str(e))
        except Exception as e:  # unexpected: keep the detail in the log
            self.line.emit(traceback.format_exc())
            self.err.emit(f"Something went wrong: {e}. The activity log has the details.")


# ----------------------------------------------------------------------------- progress rail
class Rail(QWidget):
    """Sidebar with the app mark and the step rail. The rail colour runs from Tosca blue
    to Playwright green as the migration moves forward."""
    stepClicked = Signal(int)
    TOP, GAP, CX, R = 132, 68, 36, 13

    def __init__(self, steps: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.steps, self.current, self.reached, self.hover = steps, 0, 0, -1
        self.setFixedWidth(272)
        self.setMouseTracking(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 0, 14, 14)
        lay.setSpacing(2)
        lay.addStretch(1)
        self.footer = lay

    def set_state(self, current: int, reached: int) -> None:
        self.current, self.reached = current, reached
        self.update()

    def _mix(self, t: float) -> QColor:
        a, b = QColor(theme.SOURCE), QColor(theme.TARGET)
        return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                      int(a.blue() + (b.blue() - a.blue()) * t))

    def _y(self, i: int) -> int:
        return self.TOP + i * self.GAP

    def _index_at(self, pos) -> int:
        for i in range(len(self.steps)):
            if abs(pos.y() - self._y(i)) <= self.GAP / 2 - 4 and pos.x() < self.width():
                return i
        return -1

    def mouseMoveEvent(self, e):
        i = self._index_at(e.position())
        can = 0 <= i <= self.reached and i != self.current
        self.setCursor(Qt.PointingHandCursor if can else Qt.ArrowCursor)
        if (i if can else -1) != self.hover:
            self.hover = i if can else -1
            self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        i = self._index_at(e.position())
        if 0 <= i <= self.reached and i != self.current:
            self.stepClicked.emit(i)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(tok("side")))
        ink, muted, line = QColor(tok("sideInk")), QColor(tok("sideMuted")), QColor(tok("sideLine"))

        # app mark
        mark = QRectF(22, 26, 38, 38)
        g = QLinearGradient(mark.topLeft(), mark.bottomRight())
        g.setColorAt(0, QColor(theme.SOURCE))
        g.setColorAt(1, QColor(theme.TARGET))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(mark, 11, 11)
        pen = QPen(QColor("#FFFFFF"), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.drawLine(QPointF(32, 45), QPointF(49, 45))
        arrow = QPainterPath(QPointF(43.5, 39))
        arrow.lineTo(49.5, 45)
        arrow.lineTo(43.5, 51)
        p.setBrush(Qt.NoBrush)
        p.drawPath(arrow)
        f = QFont(self.font())
        f.setPixelSize(16)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(ink)
        p.drawText(QRectF(72, 25, 190, 22), Qt.AlignLeft | Qt.AlignVCenter, "T2P Migrator")
        f.setPixelSize(12)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(muted)
        p.drawText(QRectF(72, 46, 190, 18), Qt.AlignLeft | Qt.AlignVCenter, "Tosca to Playwright")

        # rail
        n = len(self.steps)
        top, bottom = self._y(0), self._y(n - 1)
        p.setPen(QPen(line, 2))
        p.drawLine(QPointF(self.CX, top), QPointF(self.CX, bottom))
        done_to = self._y(max(self.reached, self.current))
        if done_to > top:
            g = QLinearGradient(0, top, 0, bottom)
            g.setColorAt(0, QColor(theme.SOURCE))
            g.setColorAt(1, QColor(theme.TARGET))
            p.setPen(QPen(g, 2.5))
            p.drawLine(QPointF(self.CX, top), QPointF(self.CX, done_to))

        for i, (title, hint) in enumerate(self.steps):
            y, c = self._y(i), self._mix(i / max(1, n - 1))
            is_current, is_done = i == self.current, i < self.reached and i != self.current
            if i == self.hover:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(tok("sideHover")))
                p.drawRoundedRect(QRectF(10, y - 26, self.width() - 20, 52), 10, 10)
            centre = QPointF(self.CX, y)
            if is_current:
                halo = QColor(c)
                halo.setAlpha(60)
                p.setPen(Qt.NoPen)
                p.setBrush(halo)
                p.drawEllipse(centre, self.R + 5, self.R + 5)
                p.setBrush(c)
                p.drawEllipse(centre, self.R, self.R)
            else:
                p.setBrush(QColor(tok("sideHover") if i == self.hover else tok("side")))
                p.setPen(QPen(c if is_done else line, 2))
                p.drawEllipse(centre, self.R, self.R)
            if is_done:
                p.setPen(QPen(c, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                tick = QPainterPath(QPointF(self.CX - 5.5, y + 0.5))
                tick.lineTo(self.CX - 1.5, y + 4.5)
                tick.lineTo(self.CX + 5.5, y - 4)
                p.setBrush(Qt.NoBrush)
                p.drawPath(tick)
            else:
                f.setPixelSize(12)
                f.setWeight(QFont.DemiBold)
                p.setFont(f)
                p.setPen(QColor("#FFFFFF") if is_current else muted)
                p.drawText(QRectF(self.CX - self.R, y - self.R, 2 * self.R, 2 * self.R), Qt.AlignCenter, str(i + 1))
            f.setPixelSize(14)
            f.setWeight(QFont.DemiBold if is_current else QFont.Medium)
            p.setFont(f)
            p.setPen(ink if (is_current or is_done) else muted)
            p.drawText(QRectF(64, y - 20, 196, 20), Qt.AlignLeft | Qt.AlignVCenter, title)
            f.setPixelSize(12)
            f.setWeight(QFont.Normal)
            p.setFont(f)
            p.setPen(muted)
            p.drawText(QRectF(64, y + 1, 196, 18), Qt.AlignLeft | Qt.AlignVCenter, hint)
        p.end()


# ----------------------------------------------------------------------------- ledger
class Ledger(QFrame):
    """One strip of figures separated by hairlines (instead of a row of separate cards)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(4, 14, 4, 14)
        self.lay.setSpacing(0)

    def set(self, items: list[tuple]) -> None:
        """items: (value, caption) or (value, caption, tone) with tone ok/warn/err."""
        clear_layout(self.lay)
        for i, item in enumerate(items):
            value, caption, tone = (*item, None)[:3]
            if i:
                self.lay.addWidget(rule(vertical=True))
            cell = QVBoxLayout()
            cell.setContentsMargins(20, 0, 20, 0)
            cell.setSpacing(0)
            v = label(str(value), "value")
            if tone:
                v.setStyleSheet(f"color: {tok(tone)};")
            cell.addWidget(v)
            cell.addWidget(label(caption, "caption"))
            self.lay.addLayout(cell, 1)


# ----------------------------------------------------------------------------- banner
class Banner(QFrame):
    def __init__(self, kind: str = "info", text: str = "", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 11, 14, 11)
        lay.setSpacing(10)
        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        self.text = label("", wrap=True)
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        lay.addWidget(self.text, 1)
        self.kind = kind
        THEMED.add(self)
        self.set(kind, text)

    def set(self, kind: str, text: str) -> None:
        self.kind = kind
        self.setProperty("banner", kind)
        self.text.setText(text)
        self.retheme()
        repolish(self)
        repolish(self.text)

    def retheme(self) -> None:
        name = {"ok": "ok", "warn": "alert", "err": "alert", "info": "info"}[self.kind]
        self.icon.setPixmap(icons.pixmap(name, tok(self.kind), 18))


# ----------------------------------------------------------------------------- choice card
class ChoiceCard(QFrame):
    clicked = Signal()

    def __init__(self, icon_name: str, title: str, text: str, parent=None):
        super().__init__(parent)
        self.setObjectName("choice")
        self.setCursor(Qt.PointingHandCursor)
        self.icon_name, self.selected = icon_name, False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(14)
        self.icon = QLabel()
        self.icon.setFixedSize(24, 24)
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(3)
        col.addWidget(label(title, "heading"))
        col.addWidget(label(text, "hint", wrap=True))
        lay.addLayout(col, 1)
        THEMED.add(self)
        self.retheme()

    def set_selected(self, on: bool) -> None:
        self.selected = on
        self.setProperty("selected", "true" if on else "false")
        self.retheme()
        repolish(self)

    def retheme(self) -> None:
        self.icon.setPixmap(icons.pixmap(self.icon_name, tok("accent" if self.selected else "muted"), 24))

    def mouseReleaseEvent(self, e):
        if self.rect().contains(e.position().toPoint()):
            self.clicked.emit()


# ----------------------------------------------------------------------------- path field
class PathField(QWidget):
    changed = Signal(str)

    def __init__(self, mode: str = "file", caption: str = "Choose", filt: str = "", placeholder: str = "", parent=None):
        super().__init__(parent)
        self.mode, self.caption, self.filt = mode, caption, filt
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.edit = QLineEdit()
        self.edit.setProperty("mono", "true")
        self.edit.setPlaceholderText(placeholder)
        self.edit.textChanged.connect(self.changed)
        self.browse = button("Browse")
        self.browse.clicked.connect(self._pick)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.browse)

    def text(self) -> str:
        return self.edit.text().strip()

    def set_text(self, text: str) -> None:
        self.edit.setText(text)

    def _pick(self) -> None:
        start = self.text()
        if self.mode == "dir":
            path = QFileDialog.getExistingDirectory(self, self.caption, start)
        else:
            path, _ = QFileDialog.getOpenFileName(self, self.caption, start, self.filt)
        if path:
            self.edit.setText(path)


# ----------------------------------------------------------------------------- locator confidence
class ConfidenceBar(QWidget):
    LABELS = (("high", "Reliable", "barHigh"), ("medium", "Usable", "barMedium"),
              ("low", "Fragile", "barLow"), ("none", "Missing", "barNone"))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values: dict = {}
        self.setFixedHeight(54)

    def set(self, values: dict) -> None:
        self.values = values
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        total = sum(self.values.get(k, 0) for k, _, _ in self.LABELS)
        w, bar_h = self.width(), 12
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, bar_h), 6, 6)
        p.setClipPath(clip)
        p.fillRect(QRectF(0, 0, w, bar_h), QColor(tok("lineSoft")))
        x = 0.0
        for key, _, tone in self.LABELS:
            n = self.values.get(key, 0)
            if total and n:
                seg = w * n / total
                p.fillRect(QRectF(x, 0, seg, bar_h), QColor(tok(tone)))
                # hairline gap between segments so the bar does not rely on colour alone
                p.fillRect(QRectF(x + seg - 1, 0, 2, bar_h), QColor(tok("surface")))
                x += seg
        p.setClipping(False)
        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        fm = p.fontMetrics()
        x = 0
        for key, text, tone in self.LABELS:
            n = self.values.get(key, 0)
            share = f"{round(100 * n / total)}%" if total else "0%"
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(tok(tone)))
            p.drawRoundedRect(QRectF(x, 32, 10, 10), 3, 3)
            p.setPen(QColor(tok("ink2")))
            caption = f"{text}  {n}  ({share})"
            p.drawText(QRectF(x + 16, 26, 240, 22), Qt.AlignLeft | Qt.AlignVCenter, caption)
            x += 16 + fm.horizontalAdvance(caption) + 28
        p.end()
