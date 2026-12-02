"""Colour tokens and the Qt style sheet for both themes.

Design notes: a cool, quiet workspace with one bold element, the progress rail in the
sidebar, which runs from Tosca blue at the start to Playwright green at the end.
"""
from __future__ import annotations

from PySide6.QtGui import QColor

SOURCE = "#3D4BDB"   # start of the rail (Tosca side)
TARGET = "#1FA372"   # end of the rail (Playwright side)

LIGHT = dict(
    canvas="#EEF0F4", surface="#FFFFFF", surface2="#F6F7F9", line="#D8DCE4", lineSoft="#E7EAEF",
    ink="#151821", ink2="#4B5262", muted="#7C8496",
    accent="#3340C8", accentHover="#2A36AE", accentInk="#FFFFFF", accentSoft="#E6E8FB",
    ok="#157F58", okBg="#DFF3EA", warn="#96600B", warnBg="#FBEFD3", err="#B4283A", errBg="#FBE3E6",
    info="#2B3FB5", infoBg="#E6E8FB",
    side="#141722", sideInk="#F2F4F8", sideMuted="#8F97AB", sideLine="#2B3040", sideHover="#1E2231",
    barHigh="#1FA372", barMedium="#6C7BEA", barLow="#E0A03A", barNone="#D0495B",
    scroll="#C3C8D2",
)
DARK = dict(
    canvas="#15171D", surface="#1C1F27", surface2="#222630", line="#313745", lineSoft="#282D39",
    ink="#E9EBF0", ink2="#AEB5C2", muted="#7B8392",
    accent="#7F8CFF", accentHover="#96A1FF", accentInk="#0E1124", accentSoft="#262B4D",
    ok="#57D3A2", okBg="#173529", warn="#F0BE5E", warnBg="#3A2E14", err="#F58A97", errBg="#3F1D23",
    info="#9DA7FF", infoBg="#262B4D",
    side="#0F1116", sideInk="#F2F4F8", sideMuted="#838B9D", sideLine="#272C38", sideHover="#191C25",
    barHigh="#3CC592", barMedium="#7F8CFF", barLow="#E7AE4C", barNone="#EE6A7B",
    scroll="#3B4252",
)

UI_FONTS = ["Segoe UI Variable Text", "Segoe UI", "Inter", "Helvetica Neue", "Arial"]
DISPLAY_FONTS = '"Segoe UI Variable Display", "Segoe UI", "Inter Display", "Inter", "Helvetica Neue", "Arial"'
MONO_FONTS = '"Cascadia Mono", "Cascadia Code", "Consolas", "DejaVu Sans Mono", "Menlo", monospace'


def tokens(dark: bool) -> dict:
    return DARK if dark else LIGHT


def color(dark: bool, name: str) -> QColor:
    return QColor(tokens(dark)[name])


QSS = """
* { outline: none; }
QWidget { color: @ink; font-size: 13px; }
QMainWindow, QWidget#content, QWidget#page, QScrollArea, QScrollArea > QWidget > QWidget#page { background: @canvas; }
QScrollArea { border: none; }
QToolTip { background: @ink; color: @canvas; border: none; padding: 5px 8px; }

QLabel { background: transparent; }
QLabel[role="title"] { font-family: @display; font-size: 27px; font-weight: 600; color: @ink; }
QLabel[role="lead"] { font-size: 14px; color: @ink2; }
QLabel[role="heading"] { font-size: 15px; font-weight: 600; color: @ink; }
QLabel[role="hint"] { font-size: 12px; color: @muted; }
QLabel[role="field"] { font-size: 12px; font-weight: 600; color: @ink2; }
QLabel[role="value"] { font-family: @display; font-size: 28px; font-weight: 600; color: @ink; }
QLabel[role="caption"] { font-size: 12px; color: @muted; }
QLabel[role="mono"] { font-family: @mono; font-size: 12px; color: @ink2; }

QLabel[pill] { border-radius: 10px; padding: 2px 10px; min-height: 16px; max-height: 16px; font-size: 11px; font-weight: 600; }
QLabel[pill="ok"] { background: @okBg; color: @ok; }
QLabel[pill="warn"] { background: @warnBg; color: @warn; }
QLabel[pill="err"] { background: @errBg; color: @err; }
QLabel[pill="info"] { background: @infoBg; color: @info; }
QLabel[pill="plain"] { background: @surface2; color: @ink2; border: 1px solid @lineSoft; }

QFrame#panel { background: @surface; border: 1px solid @line; border-radius: 12px; }
QFrame#rule { background: @lineSoft; border: none; max-height: 1px; min-height: 1px; }
QFrame#vrule { background: @lineSoft; border: none; max-width: 1px; min-width: 1px; }

QFrame#choice { background: @surface; border: 1px solid @line; border-radius: 12px; }
QFrame#choice:hover { border-color: @muted; }
QFrame#choice[selected="true"] { border: 2px solid @accent; background: @surface; }

QFrame[banner] { border-radius: 10px; border: none; }
QFrame[banner="ok"] { background: @okBg; }
QFrame[banner="warn"] { background: @warnBg; }
QFrame[banner="err"] { background: @errBg; }
QFrame[banner="info"] { background: @infoBg; }
QFrame[banner="ok"] QLabel { color: @ok; }
QFrame[banner="warn"] QLabel { color: @warn; }
QFrame[banner="err"] QLabel { color: @err; }
QFrame[banner="info"] QLabel { color: @info; }

QPushButton { background: @surface; color: @ink; border: 1px solid @line; border-radius: 8px;
              padding: 8px 16px; font-weight: 600; }
QPushButton:hover { border-color: @muted; }
QPushButton:pressed { background: @surface2; }
QPushButton:disabled { color: @muted; background: @surface2; border-color: @lineSoft; }
QPushButton:focus { border-color: @accent; }
QPushButton[kind="primary"] { background: @accent; color: @accentInk; border: 1px solid @accent; padding: 9px 20px; }
QPushButton[kind="primary"]:hover { background: @accentHover; border-color: @accentHover; }
QPushButton[kind="primary"]:disabled { background: @line; color: @muted; border-color: @line; }
QPushButton[kind="ghost"] { background: transparent; border: 1px solid transparent; color: @ink2; }
QPushButton[kind="ghost"]:hover { background: @lineSoft; color: @ink; }
QPushButton[kind="small"] { padding: 4px 10px; min-height: 18px; font-size: 12px; border-radius: 6px; }
QPushButton[kind="link"] { background: transparent; border: none; color: @accent; padding: 2px 0; text-align: left; }
QPushButton[kind="link"]:hover { color: @accentHover; }

QLineEdit { background: @surface; border: 1px solid @line; border-radius: 8px; padding: 8px 10px;
            selection-background-color: @accent; selection-color: @accentInk; }
QLineEdit:focus { border: 1px solid @accent; }
QLineEdit:disabled { background: @surface2; color: @muted; }
QLineEdit[mono="true"] { font-family: @mono; font-size: 12px; }

QCheckBox { spacing: 9px; }
QCheckBox::indicator, QTreeView::indicator { width: 17px; height: 17px; border-radius: 5px;
    border: 1px solid @muted; background: @surface; }
QCheckBox::indicator:hover, QTreeView::indicator:hover { border-color: @accent; }
QCheckBox::indicator:checked, QTreeView::indicator:checked { background: @accent; border-color: @accent; image: url(@checkIcon); }
QCheckBox::indicator:disabled { border-color: @line; background: @surface2; }

QTreeWidget { background: @surface; border: 1px solid @line; border-radius: 12px; padding: 4px;
              alternate-background-color: @surface; }
QTreeWidget::item { padding: 0 8px; border: none; border-bottom: 1px solid @lineSoft; }
QTreeWidget::item:hover { background: @surface2; }
QTreeWidget::item:selected { background: @accentSoft; color: @ink; }
QHeaderView { background: transparent; }
QHeaderView::section { background: @surface; color: @muted; border: none; border-bottom: 1px solid @line;
                       padding: 8px 8px; font-size: 12px; font-weight: 600; }

QPlainTextEdit#log { background: @surface; color: @ink2; border: none; border-top: 1px solid @line;
                     font-family: @mono; font-size: 12px; padding: 8px 14px; }
QPlainTextEdit#prompt { background: @surface2; color: @ink; border: 1px solid @lineSoft; border-radius: 8px;
                        font-family: @mono; font-size: 12px; padding: 8px; }

QProgressBar { background: transparent; border: none; max-height: 3px; min-height: 3px; }
QProgressBar::chunk { background: @accent; }

QWidget#footer { background: @surface; border-top: 1px solid @line; }

QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: @scroll; border-radius: 4px; min-height: 36px; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }
QScrollBar::handle:horizontal { background: @scroll; border-radius: 4px; min-width: 36px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QWidget#sidebar QPushButton { background: transparent; border: none; color: @sideMuted; text-align: left;
                              padding: 8px 12px; border-radius: 8px; font-weight: 500; }
QWidget#sidebar QPushButton:hover { background: @sideHover; color: @sideInk; }
QMessageBox, QFileDialog { background: @canvas; }
"""


def stylesheet(dark: bool, check_icon_path: str) -> str:
    t = dict(tokens(dark), display=DISPLAY_FONTS, mono=MONO_FONTS, checkIcon=check_icon_path.replace("\\", "/"))
    qss = QSS
    for key in sorted(t, key=len, reverse=True):   # longest first so @lineSoft is not hit by @line
        qss = qss.replace("@" + key, t[key])
    return qss
