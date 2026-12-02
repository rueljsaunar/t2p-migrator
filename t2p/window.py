"""Main window: sidebar rail, the current step, activity log and the footer actions."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QMainWindow, QPlainTextEdit, QProgressBar, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import icons, theme
from . import widgets as W
from .pages import CheckPage, GeneratePage, ProtectPage, ResultsPage, ScopePage, SourcePage

STEPS = [("Source", "Load the Tosca tests"), ("Scope", "Choose what to migrate"),
         ("Check", "Repair the export"), ("Protect", "Replace personal data"),
         ("Generate", "Create the project"), ("Results", "Review and next steps")]


class MainWindow(QMainWindow):
    def __init__(self, base_dir: Path | None = None, dark: bool | None = None):
        super().__init__()
        self.settings = QSettings("T2P", "Migrator")
        docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or str(Path.home())
        self.base_dir = Path(base_dir) if base_dir else Path(docs) / "T2P Migrator"
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.project = None
        self.worker = None
        self.current = self.reached = 0
        if dark is None:
            saved = self.settings.value("theme", "")
            system_dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
            dark = saved == "dark" if saved in ("dark", "light") else system_dark
        W.STATE["dark"] = bool(dark)

        self.setWindowTitle("T2P Migrator")
        self.resize(1220, 800)
        self.setMinimumSize(1060, 680)
        root = QWidget()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.rail = W.Rail(STEPS)
        self.rail.stepClicked.connect(self.goto)
        self.b_theme = W.button("", None)
        self.b_theme.clicked.connect(self.toggle_theme)
        self.rail.footer.addWidget(self.b_theme)
        outer.addWidget(self.rail)

        content = QWidget()
        content.setObjectName("content")
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        col.addWidget(self.progress)

        self.stack = QStackedWidget()
        self.pages = [cls(self) for cls in (SourcePage, ScopePage, CheckPage, ProtectPage, GeneratePage, ResultsPage)]
        for page in self.pages:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.stack.addWidget(scroll)
        col.addWidget(self.stack, 1)

        self.error = W.Banner("err", "")
        self.error.hide()
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(44, 0, 44, 12)
        wl.addWidget(self.error)
        self.error_wrap = wrap
        wrap.hide()
        col.addWidget(wrap)

        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log.setFixedHeight(170)
        self.log.hide()
        col.addWidget(self.log)

        footer = QWidget()
        footer.setObjectName("footer")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(24, 12, 24, 12)
        fl.setSpacing(10)
        self.b_log = W.button("Activity log", "ghost", "terminal")
        self.b_log.clicked.connect(lambda: self.log.setVisible(not self.log.isVisible()))
        self.status = W.label("", "hint")
        self.b_back = W.button("Back", "ghost")
        self.b_back.clicked.connect(lambda: self.goto(self.current - 1))
        self.b_primary = W.button("Continue", "primary")
        self.b_primary.setMinimumWidth(150)
        self.b_primary.clicked.connect(lambda: self.pages[self.current].on_primary())
        fl.addWidget(self.b_log)
        fl.addWidget(self.status, 1)
        fl.addWidget(self.b_back)
        fl.addWidget(self.b_primary)
        col.addWidget(footer)
        outer.addWidget(content, 1)

        self.apply_theme()
        self.goto(0, force=True)

    # ------------------------------------------------------------------ theme
    def apply_theme(self):
        dark = W.STATE["dark"]
        t = theme.tokens(dark)
        app = QApplication.instance()
        pal = QPalette()
        for role, key in ((QPalette.Window, "canvas"), (QPalette.Base, "surface"), (QPalette.AlternateBase, "surface2"),
                          (QPalette.Text, "ink"), (QPalette.WindowText, "ink"), (QPalette.Button, "surface"),
                          (QPalette.ButtonText, "ink"), (QPalette.Highlight, "accent"),
                          (QPalette.HighlightedText, "accentInk"), (QPalette.PlaceholderText, "muted"),
                          (QPalette.ToolTipBase, "ink"), (QPalette.ToolTipText, "canvas")):
            pal.setColor(role, QColor(t[key]))
        app.setPalette(pal)
        app.setStyleSheet(theme.stylesheet(dark, icons.check_icon_file(t["accentInk"])))
        self.b_theme.setText("  Light theme" if dark else "  Dark theme")
        self.b_theme.setIcon(icons.icon("sun" if dark else "moon", t["sideMuted"]))
        for w in list(W.THEMED):
            w.retheme()
        self.rail.update()

    def toggle_theme(self):
        W.STATE["dark"] = not W.STATE["dark"]
        self.settings.setValue("theme", "dark" if W.STATE["dark"] else "light")
        self.apply_theme()
        # figures coloured by tone are rebuilt by their pages
        for i in (2, 5):
            page = self.pages[i]
            if i == 2 and page.result:
                page._done(page.result)
            if i == 5 and page.g:
                page.show_result(page.g)

    # ------------------------------------------------------------------ navigation
    def goto(self, index: int, force: bool = False):
        if not force and (index < 0 or index > self.reached or self.worker):
            return
        self.current = index
        self.stack.setCurrentIndex(index)
        self.clear_error()
        self.set_status("")
        self.refresh()
        self.pages[index].enter()
        self.refresh()

    def advance(self):
        self.reached = max(self.reached, self.current + 1)
        self.goto(self.current + 1)

    def invalidate_after(self, index: int):
        """Results of later steps no longer match; they run again when reached."""
        self.reached = min(self.reached, index)
        for page in self.pages[index + 1:]:
            page.dirty = True
        self.refresh()

    def refresh(self):
        page = self.pages[self.current]
        self.rail.set_state(self.current, self.reached)
        self.b_back.setVisible(self.current > 0)
        self.b_back.setEnabled(not self.worker)
        self.b_primary.setText(page.primary_text())
        self.b_primary.setEnabled(not self.worker and page.primary_enabled())

    # ------------------------------------------------------------------ feedback
    def set_status(self, text: str):
        self.status.setText(text)

    def show_error(self, text: str):
        self.error.set("err", text)
        self.error.show()
        self.error_wrap.show()

    def clear_error(self):
        self.error.hide()
        self.error_wrap.hide()

    # ------------------------------------------------------------------ background work
    def run(self, fn, done=None, status: str = "Working"):
        if self.worker:
            return
        self.clear_error()
        self.set_status(status + "...")
        self.log.appendPlainText(f"--- {status} ---")
        self.progress.setRange(0, 0)
        self.worker = W.Worker(fn, self)
        self.worker.line.connect(self.log.appendPlainText)
        self.worker.ok.connect(lambda result: self._finished(done, result))
        self.worker.err.connect(self._failed)
        self.worker.start()
        self.refresh()

    def _end(self):
        self.worker.wait()
        self.worker = None
        self.progress.setRange(0, 1)
        self.progress.reset()

    def _finished(self, done, result):
        self._end()
        self.set_status("")
        if done:
            done(result)
        self.refresh()

    def _failed(self, message: str):
        self._end()
        self.set_status("")
        self.show_error(message)
        self.refresh()


def make_app(argv) -> QApplication:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setStyle("Fusion")
    app.setApplicationName("T2P Migrator")
    font = QFont()
    font.setFamilies(theme.UI_FONTS)
    font.setPixelSize(13)
    app.setFont(font)
    return app
