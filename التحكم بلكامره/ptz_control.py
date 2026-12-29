# -*- coding: utf-8 -*-
"""
PTZ RF STUDIO — منصة التحكم الاحترافية بكاميرات PTZ عبر RF (RCSwitch)
====================================================================
واجهة سطح مكتب فاخرة ومكتفية ذاتياً بنظام تصميم داكن (Obsidian & Brushed Gold)
مستلهم من لوحات التحكم البصرية الدقيقة (Hasselblad / ARRI / DJI Pro).

التشغيل:
    pip install PySide6 pyserial
    python ptz_control.py

البروتوكول الكامل متوافق 100% مع كود الأردوينو:
    PING / PONG | GET_CONFIG | CFG:... | OK:... | ERR:... | PTZ_UNO_READY
    MOVE:UP|DOWN|LEFT|RIGHT | STOP
    SET_ADDR | SET_UP | SET_DOWN | SET_LEFT | SET_RIGHT | SET_PULSE | SET_REPEAT | SET_INTERVAL | RESET_CONFIG
"""

import html
import json
import math
import re
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import serial
from serial.tools import list_ports

from PySide6.QtCore import (
    QEvent,
    QLocale,
    QPointF,
    QRectF,
    Qt,
    QThread,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QFont,
    QKeyEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)


# ============================================================================
# 1) نظام التصميم: Obsidian Precision Studio (لوحة ألوان وهوية موحّدة)
# ============================================================================
PALETTE = {
    # أسطح معمارية متدرّجة
    "canvas": "#09090B",
    "surface_1": "#111115",
    "surface_2": "#17171D",
    "surface_3": "#1F1F27",
    "surface_well": "#0C0C10",
    "hairline": "#23232C",
    "hairline_strong": "#343442",
    # اللون المميز الوحيد: ذهب شامبانيا مصقول (Brushed Champagne Gold)
    "gold": "#C9A461",
    "gold_bright": "#E2C282",
    "gold_dim": "#8C703F",
    "gold_tint": "#211C13",
    "gold_border": "#5D4B2D",
    "on_gold": "#0B0B0E",
    # تدرج الحبر والطباعة
    "ink": "#F4F3EE",
    "ink_secondary": "#AAAAB6",
    "ink_muted": "#727280",
    "ink_disabled": "#494955",
    # ألوان دلالية للحالات فقط (لا تُستخدم للزخرفة)
    "emerald": "#2FC277",
    "emerald_bg": "#0E2318",
    "emerald_border": "#1F5D3E",
    "crimson": "#E05252",
    "crimson_bright": "#F06B6B",
    "crimson_bg": "#251213",
    "crimson_border": "#68282B",
    "amber": "#DDA246",
    "amber_bg": "#241B0E",
    "amber_border": "#5D441B",
}

FONT_UI = '"Segoe UI", "Tahoma", "Arial", sans-serif'
FONT_DISPLAY = '"Bahnschrift", "Segoe UI", "Tahoma", sans-serif'
FONT_MONO = '"Consolas", "Courier New", monospace'

STYLESHEET = f"""
/* ── الأساس العام ─────────────────────────────────────────────── */
QWidget {{
    background-color: transparent;
    color: {PALETTE['ink']};
    font-family: {FONT_UI};
    font-size: 13px;
}}
QMainWindow, QWidget#rootWidget {{
    background-color: {PALETTE['canvas']};
}}
QLabel {{
    background: transparent;
    border: none;
}}

/* ── البطاقات والأسطح ─────────────────────────────────────────── */
QFrame[role="topbar"] {{
    background-color: {PALETTE['surface_1']};
    border-bottom: 1px solid {PALETTE['hairline']};
}}
QFrame[role="bottombar"] {{
    background-color: {PALETTE['surface_1']};
    border-top: 1px solid {PALETTE['hairline']};
}}
QFrame[role="card"] {{
    background-color: {PALETTE['surface_1']};
    border: 1px solid {PALETTE['hairline']};
    border-radius: 14px;
}}
QFrame[role="subcard"] {{
    background-color: {PALETTE['surface_well']};
    border: 1px solid {PALETTE['hairline']};
    border-radius: 10px;
}}
QFrame[role="subcard"][active="true"] {{
    background-color: {PALETTE['gold_tint']};
    border: 1px solid {PALETTE['gold']};
}}
QFrame[role="hairlineV"] {{
    background-color: {PALETTE['hairline']};
    border: none;
    max-width: 1px;
    min-width: 1px;
}}
QFrame[role="hairlineH"] {{
    background-color: {PALETTE['hairline']};
    border: none;
    max-height: 1px;
    min-height: 1px;
}}
QFrame[role="tabrail"] {{
    background-color: {PALETTE['surface_well']};
    border: 1px solid {PALETTE['hairline']};
    border-radius: 11px;
}}

/* ── التسلسل الطباعي ──────────────────────────────────────────── */
QLabel[role="brand"] {{
    font-family: {FONT_DISPLAY};
    font-size: 16px;
    font-weight: 700;
    color: {PALETTE['ink']};
    letter-spacing: 2px;
}}
QLabel[role="brandSub"] {{
    font-size: 11px;
    color: {PALETTE['ink_muted']};
}}
QLabel[role="eyebrow"] {{
    font-family: {FONT_DISPLAY};
    font-size: 10px;
    font-weight: 600;
    color: {PALETTE['gold']};
    letter-spacing: 1.5px;
}}
QLabel[role="section"] {{
    font-size: 14px;
    font-weight: 600;
    color: {PALETTE['ink']};
}}
QLabel[role="hint"] {{
    font-size: 12px;
    color: {PALETTE['ink_muted']};
}}
QLabel[role="fieldLabel"] {{
    font-size: 12px;
    font-weight: 500;
    color: {PALETTE['ink_secondary']};
}}
QLabel[role="metricVal"] {{
    font-family: {FONT_MONO};
    font-size: 13px;
    font-weight: 600;
    color: {PALETTE['ink']};
}}
QLabel[role="metricKey"] {{
    font-family: {FONT_DISPLAY};
    font-size: 10px;
    color: {PALETTE['ink_muted']};
    letter-spacing: 1px;
}}
QLabel[role="badge"] {{
    background-color: {PALETTE['gold_tint']};
    color: {PALETTE['gold_bright']};
    border: 1px solid {PALETTE['gold_border']};
    border-radius: 6px;
    padding: 2px 8px;
    font-family: {FONT_DISPLAY};
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 1px;
}}
QLabel[role="badgeMuted"] {{
    background-color: {PALETTE['surface_2']};
    color: {PALETTE['ink_secondary']};
    border: 1px solid {PALETTE['hairline']};
    border-radius: 6px;
    padding: 2px 8px;
    font-family: {FONT_MONO};
    font-size: 11px;
}}
QLabel[role="badgeWarn"] {{
    background-color: {PALETTE['amber_bg']};
    color: {PALETTE['amber']};
    border: 1px solid {PALETTE['amber_border']};
    border-radius: 6px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel[role="badgeOk"] {{
    background-color: {PALETTE['emerald_bg']};
    color: {PALETTE['emerald']};
    border: 1px solid {PALETTE['emerald_border']};
    border-radius: 6px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel[role="badgeErr"] {{
    background-color: {PALETTE['crimson_bg']};
    color: {PALETTE['crimson_bright']};
    border: 1px solid {PALETTE['crimson_border']};
    border-radius: 6px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel[role="keycap"] {{
    background-color: {PALETTE['surface_2']};
    color: {PALETTE['ink_secondary']};
    border: 1px solid {PALETTE['hairline_strong']};
    border-bottom: 2px solid {PALETTE['hairline_strong']};
    border-radius: 5px;
    padding: 1px 7px;
    font-family: {FONT_MONO};
    font-size: 11px;
    font-weight: 600;
}}
QLabel[role="mono"] {{
    font-family: {FONT_MONO};
    font-size: 12px;
    color: {PALETTE['ink_secondary']};
}}
QLabel[role="activeReadout"] {{
    font-family: {FONT_DISPLAY};
    font-size: 18px;
    font-weight: 600;
    color: {PALETTE['ink']};
    letter-spacing: 0.6px;
}}

/* ── الأزرار ──────────────────────────────────────────────────── */
QPushButton {{
    background-color: {PALETTE['surface_2']};
    color: {PALETTE['ink']};
    border: 1px solid {PALETTE['hairline']};
    border-radius: 8px;
    padding: 6px 14px;
    min-height: 30px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton:hover {{
    background-color: {PALETTE['surface_3']};
    border-color: {PALETTE['hairline_strong']};
}}
QPushButton:pressed {{
    background-color: {PALETTE['surface_well']};
    border-color: {PALETTE['gold_border']};
}}
QPushButton:disabled {{
    background-color: {PALETTE['surface_1']};
    color: {PALETTE['ink_disabled']};
    border-color: #1B1B22;
}}

/* الزر الأساسي (ذهب شامبانيا مصقول) */
QPushButton[role="primary"] {{
    background-color: {PALETTE['gold']};
    color: {PALETTE['on_gold']};
    border: 1px solid {PALETTE['gold']};
    font-weight: 700;
}}
QPushButton[role="primary"]:hover {{
    background-color: {PALETTE['gold_bright']};
    border-color: {PALETTE['gold_bright']};
}}
QPushButton[role="primary"]:pressed {{
    background-color: {PALETTE['gold_dim']};
    border-color: {PALETTE['gold_dim']};
}}
QPushButton[role="primary"]:disabled {{
    background-color: {PALETTE['surface_2']};
    color: {PALETTE['ink_disabled']};
    border-color: {PALETTE['hairline']};
}}

/* زر متصل/قطع الاتصال (متوازن وفاخر) */
QPushButton[role="disconnect"] {{
    background-color: {PALETTE['surface_2']};
    color: {PALETTE['ink']};
    border: 1px solid {PALETTE['hairline_strong']};
    font-weight: 600;
}}
QPushButton[role="disconnect"]:hover {{
    background-color: {PALETTE['crimson_bg']};
    border-color: {PALETTE['crimson_border']};
    color: {PALETTE['crimson_bright']};
}}

/* زر التسجيل (Tally) */
QPushButton[role="record"] {{
    background-color: {PALETTE['surface_2']};
    color: {PALETTE['ink']};
    border: 1px solid {PALETTE['hairline_strong']};
    font-weight: 600;
}}
QPushButton[role="record"]:hover {{
    border-color: {PALETTE['crimson_border']};
    background-color: {PALETTE['crimson_bg']};
    color: {PALETTE['crimson_bright']};
}}
QPushButton[role="recording"] {{
    background-color: {PALETTE['crimson_bg']};
    color: {PALETTE['crimson_bright']};
    border: 1px solid {PALETTE['crimson']};
    font-weight: 700;
}}
QPushButton[role="recording"]:hover {{
    background-color: #311718;
}}

/* زر الحذف / الخطر الخافت */
QPushButton[role="ghostDanger"] {{
    background-color: transparent;
    color: {PALETTE['ink_muted']};
    border: 1px solid transparent;
    padding: 5px 10px;
}}
QPushButton[role="ghostDanger"]:hover {{
    background-color: {PALETTE['crimson_bg']};
    color: {PALETTE['crimson_bright']};
    border-color: {PALETTE['crimson_border']};
}}

/* أزرار رقيقة / Chips */
QPushButton[role="chip"] {{
    background-color: {PALETTE['surface_2']};
    color: {PALETTE['ink_secondary']};
    border: 1px solid {PALETTE['hairline']};
    border-radius: 7px;
    padding: 4px 12px;
    min-height: 24px;
    font-size: 12px;
}}
QPushButton[role="chip"]:hover {{
    background-color: {PALETTE['gold_tint']};
    border-color: {PALETTE['gold_border']};
    color: {PALETTE['gold_bright']};
}}
QPushButton[role="chip"]:checked {{
    background-color: {PALETTE['gold_tint']};
    border-color: {PALETTE['gold']};
    color: {PALETTE['gold_bright']};
    font-weight: 600;
}}

/* أزرار شريط التبويب (Segmented Rail) */
QPushButton[role="tab"] {{
    background-color: transparent;
    color: {PALETTE['ink_muted']};
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 7px 16px;
    min-height: 28px;
    font-size: 13px;
    font-weight: 500;
}}
QPushButton[role="tab"]:hover {{
    color: {PALETTE['ink']};
    background-color: {PALETTE['surface_2']};
}}
QPushButton[role="tab"]:checked {{
    background-color: {PALETTE['surface_3']};
    color: {PALETTE['gold_bright']};
    border: 1px solid {PALETTE['gold_border']};
    font-weight: 600;
}}

/* زر رابط هادئ في الشريط السفلي */
QPushButton[role="link"] {{
    background: transparent;
    border: none;
    color: {PALETTE['gold']};
    padding: 2px 6px;
    min-height: 20px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton[role="link"]:hover {{
    color: {PALETTE['gold_bright']};
}}

/* ── حقول الإدخال والقوائم ─────────────────────────────────────── */
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
    background-color: {PALETTE['surface_well']};
    color: {PALETTE['ink']};
    border: 1px solid {PALETTE['hairline']};
    border-radius: 8px;
    padding: 5px 10px;
    min-height: 30px;
    selection-background-color: {PALETTE['gold']};
    selection-color: {PALETTE['on_gold']};
}}
QComboBox:hover, QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
    border-color: {PALETTE['hairline_strong']};
}}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {PALETTE['gold']};
    background-color: #101014;
}}
QComboBox:disabled, QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    color: {PALETTE['ink_disabled']};
    border-color: #1A1A21;
}}
QLineEdit[invalid="true"] {{
    border: 1px solid {PALETTE['crimson']};
    background-color: {PALETTE['crimson_bg']};
    color: {PALETTE['crimson_bright']};
}}
QLineEdit[role="monoInput"] {{
    font-family: {FONT_MONO};
    font-size: 14px;
    font-weight: 600;
    letter-spacing: 2px;
    padding: 6px 12px;
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox::down-arrow {{
    image: none;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {PALETTE['ink_muted']};
    margin-right: 6px;
}}
QComboBox QAbstractItemView {{
    background-color: {PALETTE['surface_2']};
    color: {PALETTE['ink']};
    border: 1px solid {PALETTE['hairline_strong']};
    border-radius: 8px;
    padding: 4px;
    outline: none;
    selection-background-color: {PALETTE['gold_tint']};
    selection-color: {PALETTE['gold_bright']};
}}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    background-color: {PALETTE['surface_2']};
    border: none;
    border-left: 1px solid {PALETTE['hairline']};
    width: 18px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: 7px;
    border-bottom: 1px solid {PALETTE['hairline']};
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: 7px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: {PALETTE['surface_3']};
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-bottom: 5px solid {PALETTE['ink_secondary']};
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {PALETTE['ink_secondary']};
}}

/* ── قائمة الخطوات ────────────────────────────────────────────── */
QListWidget {{
    background-color: {PALETTE['surface_well']};
    border: 1px solid {PALETTE['hairline']};
    border-radius: 10px;
    padding: 6px;
    outline: none;
    font-size: 13px;
}}
QListWidget::item {{
    background-color: transparent;
    color: {PALETTE['ink']};
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 8px 12px;
    margin: 2px 0px;
}}
QListWidget::item:hover {{
    background-color: {PALETTE['surface_2']};
    border-color: {PALETTE['hairline']};
}}
QListWidget::item:selected {{
    background-color: {PALETTE['gold_tint']};
    color: {PALETTE['gold_bright']};
    border: 1px solid {PALETTE['gold_border']};
}}

/* ── شريط التقدم والمنزلقات ────────────────────────────────────── */
QProgressBar {{
    background-color: {PALETTE['surface_well']};
    border: 1px solid {PALETTE['hairline']};
    border-radius: 4px;
    height: 6px;
    text-align: center;
}}
QProgressBar::chunk {{
    background-color: {PALETTE['gold']};
    border-radius: 3px;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background-color: {PALETTE['surface_3']};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    height: 4px;
    background-color: {PALETTE['gold']};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background-color: {PALETTE['ink']};
    border: 2px solid {PALETTE['gold']};
    width: 14px;
    height: 14px;
    margin: -6px 0px;
    border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{
    background-color: {PALETTE['gold_bright']};
    border-color: {PALETTE['gold_bright']};
}}

/* ── سجل الاتصال والـ ScrollArea ──────────────────────────────── */
QPlainTextEdit {{
    background-color: {PALETTE['surface_well']};
    color: {PALETTE['ink_secondary']};
    border: 1px solid {PALETTE['hairline']};
    border-radius: 10px;
    padding: 10px 12px;
    font-family: {FONT_MONO};
    font-size: 12px;
    selection-background-color: {PALETTE['gold']};
    selection-color: {PALETTE['on_gold']};
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background-color: {PALETTE['hairline_strong']};
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {PALETTE['gold_dim']};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
    height: 0px;
}}

/* ── خانات الاختيار والنوافذ الحوارية ─────────────────────────── */
QCheckBox {{
    color: {PALETTE['ink_secondary']};
    spacing: 8px;
    font-size: 12px;
}}
QCheckBox:hover {{
    color: {PALETTE['ink']};
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    background-color: {PALETTE['surface_well']};
    border: 1px solid {PALETTE['hairline_strong']};
    border-radius: 4px;
}}
QCheckBox::indicator:hover {{
    border-color: {PALETTE['gold']};
}}
QCheckBox::indicator:checked {{
    background-color: {PALETTE['gold']};
    border-color: {PALETTE['gold']};
}}
QMessageBox {{
    background-color: {PALETTE['surface_1']};
    color: {PALETTE['ink']};
}}
QMessageBox QLabel {{
    color: {PALETTE['ink']};
    font-size: 13px;
}}
QToolTip {{
    background-color: {PALETTE['surface_3']};
    color: {PALETTE['ink']};
    border: 1px solid {PALETTE['gold_border']};
    border-radius: 6px;
    padding: 5px 8px;
    font-size: 12px;
}}
"""


# ============================================================================
# 2) الثوابت والقواعد والمسارات الجاهزة
# ============================================================================
BAUD_RATE = 115200
DIRECTIONS = ("UP", "DOWN", "LEFT", "RIGHT")
DIR_GLYPH = {"UP": "▲", "DOWN": "▼", "LEFT": "◀", "RIGHT": "▶", "WAIT": "◷"}
DIR_AR = {
    "UP": "أعلى",
    "DOWN": "أسفل",
    "LEFT": "يسار",
    "RIGHT": "يمين",
    "WAIT": "انتظار",
}
DIR_EN = {
    "UP": "TILT UP",
    "DOWN": "TILT DOWN",
    "LEFT": "PAN LEFT",
    "RIGHT": "PAN RIGHT",
}
DEFAULT_ADDR = "01F00FFF"
DEFAULT_BITS = {"UP": "1000", "DOWN": "0100", "LEFT": "0010", "RIGHT": "0001"}
DEFAULT_PULSE = 350
DEFAULT_REPEAT = 2
DEFAULT_INTERVAL = 25

APP_DIR = Path(__file__).resolve().parent
LIBRARY_PATH = APP_DIR / "sequences.json"

ADDR_RE = re.compile(r"^[0-9A-F]{8}$")
BITS_RE = re.compile(r"^[01F]{4}$")

PRESETS = {
    "مسح أفقي متزن": [
        {"dir": "RIGHT", "duration": 2.0, "gap": 0.3},
        {"dir": "LEFT", "duration": 4.0, "gap": 0.3},
        {"dir": "RIGHT", "duration": 2.0, "gap": 0.3},
    ],
    "كنس عمودي": [
        {"dir": "UP", "duration": 1.5, "gap": 0.3},
        {"dir": "DOWN", "duration": 3.0, "gap": 0.3},
        {"dir": "UP", "duration": 1.5, "gap": 0.3},
    ],
    "استطلاع محيطي": [
        {"dir": "UP", "duration": 1.2, "gap": 0.2},
        {"dir": "RIGHT", "duration": 1.2, "gap": 0.2},
        {"dir": "DOWN", "duration": 1.2, "gap": 0.2},
        {"dir": "LEFT", "duration": 1.2, "gap": 0.2},
    ],
}


def valid_addr(text: str) -> bool:
    return bool(ADDR_RE.match(text.strip().upper()))


def valid_bits(text: str) -> bool:
    return bool(BITS_RE.match(text.strip().upper()))


def step_label(step: dict) -> str:
    d = step["dir"]
    glyph = DIR_GLYPH.get(d, "•")
    name = DIR_AR.get(d, d)
    dur = f"{step['duration']:.1f} ث"
    gap = step.get("gap", 0.0)
    tail = f"   ·   فاصل {gap:.1f} ث" if gap >= 0.1 else ""
    return f"{glyph}  {name}   —   {dur}{tail}"


def sequence_total_duration(steps: list, speed: float = 1.0) -> float:
    if not steps:
        return 0.0
    raw = sum(s["duration"] for s in steps) + sum(
        s.get("gap", 0.0) for s in steps[1:] if s.get("gap", 0.0) > 0.05
    )
    return raw / max(0.25, speed)


def format_steps_count(n: int) -> str:
    if n == 0:
        return "لا توجد خطوات"
    if n == 1:
        return "خطوة واحدة"
    if n == 2:
        return "خطوتان"
    if 3 <= n <= 10:
        return f"{n} خطوات"
    return f"{n} خطوة"


def format_changes_count(n: int) -> str:
    if n == 1:
        return "تغيير واحد معلّق"
    if n == 2:
        return "تغييران معلّقان"
    if 3 <= n <= 10:
        return f"{n} تغييرات معلّقة"
    return f"{n} تغييراً معلّقاً"


def _en_numeric(widget):
    """فرض الأرقام الإنجليزية القياسية والفاصلة العشرية (.) في حقول القياس."""
    widget.setLocale(QLocale(QLocale.English, QLocale.UnitedStates))
    widget.setLayoutDirection(Qt.LeftToRight)
    return widget


def _hairline_v() -> QFrame:
    f = QFrame()
    f.setProperty("role", "hairlineV")
    f.setFixedHeight(26)
    return f


def _hairline_h() -> QFrame:
    f = QFrame()
    f.setProperty("role", "hairlineH")
    return f


# ============================================================================
# 3) مكونات مخصصة مرسومة بـ QPainter (دقة ميكانيكية وبصرية)
# ============================================================================
class BrandEmblem(QWidget):
    """شعار هندسي يرمز لعدسة PTZ وحلقة التوجيه المحورية."""

    def __init__(self, size: int = 34, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        r = min(w, h) / 2.0 - 1.5

        # قاعدة داكنة معدنية
        bg = QRadialGradient(cx, cy - r * 0.35, r * 1.4)
        bg.setColorAt(0.0, QColor("#22222B"))
        bg.setColorAt(1.0, QColor("#0C0C10"))
        p.setBrush(bg)
        p.setPen(QPen(QColor(PALETTE["gold_border"]), 1.2))
        p.drawRoundedRect(QRectF(1.5, 1.5, w - 3, h - 3), 9, 9)

        # حلقة توجيه ذهبية مقسّمة
        ring_r = r * 0.62
        pen = QPen(QColor(PALETTE["gold"]), 1.6, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        arc_rect = QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2)
        for start_deg in (20, 110, 200, 290):
            p.drawArc(arc_rect, start_deg * 16, 50 * 16)

        # بؤرة العدسة المركزية
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(PALETTE["gold_bright"]))
        p.drawEllipse(QPointF(cx, cy), r * 0.20, r * 0.20)


class StatusPill(QFrame):
    """مؤشر حالة اتصال مع LED مرسوم بنبض هادئ."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "offline"  # offline | connecting | ready | recording
        self._text = "غير متصل"
        self._pulse = 0.0
        self._pulse_dir = 1.0
        self.setFixedHeight(32)
        self.setMinimumWidth(134)

        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._tick)
        self.set_state("offline", "غير متصل")

    def set_state(self, state: str, text: str):
        self._state = state
        self._text = text
        if state in ("connecting", "ready", "recording"):
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self._pulse = 0.0
        fm = self.fontMetrics()
        self.setMinimumWidth(max(118, fm.horizontalAdvance(text) + 42))
        self.update()

    def _tick(self):
        step = 0.08 if self._state == "recording" else 0.045
        self._pulse += step * self._pulse_dir
        if self._pulse >= 1.0:
            self._pulse = 1.0
            self._pulse_dir = -1.0
        elif self._pulse <= 0.0:
            self._pulse = 0.0
            self._pulse_dir = 1.0
        self.update()

    def _colors(self):
        if self._state == "ready":
            return PALETTE["emerald_bg"], PALETTE["emerald_border"], PALETTE["emerald"]
        if self._state == "connecting":
            return PALETTE["amber_bg"], PALETTE["amber_border"], PALETTE["amber"]
        if self._state == "recording":
            return PALETTE["crimson_bg"], PALETTE["crimson_border"], PALETTE["crimson_bright"]
        return PALETTE["surface_2"], PALETTE["hairline"], PALETTE["ink_muted"]

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bg, border, dot = self._colors()
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setBrush(QColor(bg))
        p.setPen(QPen(QColor(border), 1))
        p.drawRoundedRect(rect, 15.5, 15.5)

        # موضع النقطة يتبع اتجاه الواجهة (يمين في RTL)
        rtl = self.layoutDirection() == Qt.RightToLeft
        dot_cx = self.width() - 16 if rtl else 16
        dot_cy = self.height() / 2.0

        if self._state != "offline":
            halo_r = 6.0 + self._pulse * 3.5
            halo_c = QColor(dot)
            halo_c.setAlpha(int(95 * (1.0 - self._pulse * 0.5)))
            p.setPen(Qt.NoPen)
            p.setBrush(halo_c)
            p.drawEllipse(QPointF(dot_cx, dot_cy), halo_r, halo_r)

        p.setPen(Qt.NoPen)
        p.setBrush(QColor(dot))
        p.drawEllipse(QPointF(dot_cx, dot_cy), 3.6, 3.6)

        p.setPen(QColor(PALETTE["ink"] if self._state != "offline" else PALETTE["ink_secondary"]))
        font = QFont("Segoe UI", 9)
        font.setWeight(QFont.DemiBold)
        p.setFont(font)
        text_rect = QRectF(12, 0, self.width() - 36, self.height()) if rtl else QRectF(26, 0, self.width() - 36, self.height())
        p.drawText(text_rect, Qt.AlignCenter, self._text)


class PTZCompassPad(QWidget):
    """
    لوحة توجيه محورية مصممة كأداة هاردوير فاخرة:
    حلقات معدنية محفورة، تدريج 360°، أقواس إضاءة ذهبية عند الحركة،
    أزرار اتجاه ملموسة، وزر إيقاف طوارئ مركزي.
    """

    direction_pressed = Signal(str)
    direction_released = Signal(str)
    stop_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setFixedSize(296, 296)
        self.setMouseTracking(True)

        self._enabled = False
        self._active_dir = None
        self._pressed_zone = None
        self._hover_zone = None
        self._recording = False
        self._glow = 0.0

        self._anim = QTimer(self)
        self._anim.setInterval(30)
        self._anim.timeout.connect(self._tick_anim)

    def set_enabled_state(self, enabled: bool):
        self._enabled = enabled
        if not enabled:
            self._pressed_zone = None
            self._hover_zone = None
        self.setCursor(Qt.PointingHandCursor if enabled else Qt.ArrowCursor)
        self.update()

    def set_active_direction(self, direction):
        if self._active_dir != direction:
            self._active_dir = direction
            if direction is not None and not self._anim.isActive():
                self._anim.start()
            self.update()

    def set_recording_state(self, recording: bool):
        self._recording = recording
        if recording and not self._anim.isActive():
            self._anim.start()
        self.update()

    def _tick_anim(self):
        target = 1.0 if self._active_dir is not None else 0.0
        self._glow += (target - self._glow) * 0.25
        if abs(target - self._glow) < 0.02:
            self._glow = target
            if target == 0.0 and not self._recording:
                self._anim.stop()
        self.update()

    def _center(self) -> QPointF:
        return QPointF(self.width() / 2.0, self.height() / 2.0)

    def _zone_at(self, pos: QPointF):
        c = self._center()
        dx = pos.x() - c.x()
        dy = pos.y() - c.y()
        dist = math.hypot(dx, dy)
        if dist <= 40.0:
            return "STOP"
        if 48.0 <= dist <= 116.0:
            angle = math.degrees(math.atan2(dy, dx))  # -180..180
            if -135 <= angle < -45:
                return "UP"
            if -45 <= angle < 45:
                return "RIGHT"
            if 45 <= angle < 135:
                return "DOWN"
            return "LEFT"
        return None

    def mouseMoveEvent(self, event):
        zone = self._zone_at(event.position()) if self._enabled else None
        if zone != self._hover_zone:
            self._hover_zone = zone
            self.update()

    def leaveEvent(self, _event):
        if self._hover_zone is not None:
            self._hover_zone = None
            self.update()

    def mousePressEvent(self, event):
        if not self._enabled or event.button() != Qt.LeftButton:
            return
        zone = self._zone_at(event.position())
        self._pressed_zone = zone
        if zone == "STOP":
            self.stop_clicked.emit()
        elif zone in DIRECTIONS:
            self.direction_pressed.emit(zone)
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        prev = self._pressed_zone
        self._pressed_zone = None
        if prev in DIRECTIONS:
            self.direction_released.emit(prev)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = self._center()
        cx, cy = c.x(), c.y()

        # 1) الإطار الخارجي المحفور (Bezel Ring)
        outer_r = 140.0
        halo = QRadialGradient(cx, cy, outer_r + 6)
        halo.setColorAt(0.0, QColor("#18181F"))
        halo.setColorAt(0.84, QColor("#121217"))
        halo.setColorAt(0.95, QColor("#0A0A0D"))
        halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(c, outer_r + 4, outer_r + 4)

        # حدود الحافة المعدنية
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(PALETTE["hairline_strong"]), 1.2))
        p.drawEllipse(c, outer_r, outer_r)
        p.setPen(QPen(QColor("#1E1E26"), 1.0))
        p.drawEllipse(c, 124.0, 124.0)

        # 2) تدريج البوصلة 360 درجة (72 خطاً دقيقاً)
        for i in range(72):
            deg = i * 5
            rad = math.radians(deg)
            is_cardinal = deg % 90 == 0
            is_major = deg % 30 == 0
            r_in = 127.0 if is_cardinal else (129.0 if is_major else 132.0)
            r_out = 137.0
            color = QColor(PALETTE["gold"] if is_cardinal else (PALETTE["ink_muted"] if is_major else "#2E2E38"))
            if not self._enabled and is_cardinal:
                color = QColor(PALETTE["gold_dim"])
            p.setPen(QPen(color, 1.8 if is_cardinal else 1.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(
                QPointF(cx + math.cos(rad) * r_in, cy + math.sin(rad) * r_in),
                QPointF(cx + math.cos(rad) * r_out, cy + math.sin(rad) * r_out),
            )

        # 3) قرص التحكم الداخلي المطفأ
        disc_r = 117.0
        disc_grad = QRadialGradient(cx, cy - 30, disc_r * 1.4)
        disc_grad.setColorAt(0.0, QColor("#1D1D25"))
        disc_grad.setColorAt(0.65, QColor("#121217"))
        disc_grad.setColorAt(1.0, QColor("#0C0C10"))
        p.setBrush(disc_grad)
        p.setPen(QPen(QColor(PALETTE["hairline"]), 1.2))
        p.drawEllipse(c, disc_r, disc_r)

        # خطوط قطرية دقيقة تفصل الأرباع الـ 4
        p.setPen(QPen(QColor("#23232D"), 1.0))
        for deg in (45, 135, 225, 315):
            rad = math.radians(deg)
            p.drawLine(
                QPointF(cx + math.cos(rad) * 48.0, cy + math.sin(rad) * 48.0),
                QPointF(cx + math.cos(rad) * 114.0, cy + math.sin(rad) * 114.0),
            )

        # 4) أرباع الاتجاهات (UP / RIGHT / DOWN / LEFT)
        arc_specs = {
            "UP": (45, 90, 0, -83, "▲", "W"),
            "LEFT": (135, 90, -83, 0, "◀", "A"),
            "DOWN": (225, 90, 0, 83, "▼", "S"),
            "RIGHT": (315, 90, 83, 0, "▶", "D"),
        }
        ring_outer = 113.0
        ring_inner = 49.0

        for d, (start_qt, span_qt, ox, oy, glyph, keycap) in arc_specs.items():
            is_active = self._active_dir == d
            is_hover = self._hover_zone == d and self._enabled
            is_pressed = self._pressed_zone == d and self._enabled

            path = QPainterPath()
            outer_rect = QRectF(cx - ring_outer, cy - ring_outer, ring_outer * 2, ring_outer * 2)
            inner_rect = QRectF(cx - ring_inner, cy - ring_inner, ring_inner * 2, ring_inner * 2)
            path.arcMoveTo(outer_rect, start_qt + 2.2)
            path.arcTo(outer_rect, start_qt + 2.2, span_qt - 4.4)
            path.arcTo(inner_rect, start_qt + span_qt - 2.2, -(span_qt - 4.4))
            path.closeSubpath()

            if is_active or is_pressed:
                fill = QColor(PALETTE["gold"])
                border = QColor(PALETTE["gold_bright"])
                glyph_color = QColor(PALETTE["on_gold"])
                key_color = QColor("#352916")
            elif is_hover:
                fill = QColor("#25211A")
                border = QColor(PALETTE["gold_border"])
                glyph_color = QColor(PALETTE["gold_bright"])
                key_color = QColor(PALETTE["ink_secondary"])
            else:
                fill = QColor("#14141A") if self._enabled else QColor("#101014")
                border = QColor("#22222B") if self._enabled else QColor("#191920")
                glyph_color = QColor(PALETTE["ink"] if self._enabled else PALETTE["ink_disabled"])
                key_color = QColor(PALETTE["ink_muted"] if self._enabled else "#32323B")

            p.setBrush(fill)
            p.setPen(QPen(border, 1.2))
            p.drawPath(path)

            # قوس إضاءة خارجي ذهبي للاتجاه النشط
            if is_active:
                glow_rect = QRectF(cx - 121.0, cy - 121.0, 242.0, 242.0)
                glow_pen = QPen(QColor(PALETTE["gold_bright"]), 3.2, Qt.SolidLine, Qt.RoundCap)
                p.setBrush(Qt.NoBrush)
                p.setPen(glow_pen)
                p.drawArc(glow_rect, (start_qt + 8) * 16, (span_qt - 16) * 16)

            # رمز الاتجاه + حرف لوحة المفاتيح
            gx, gy = cx + ox, cy + oy
            g_font = QFont("Segoe UI Symbol", 14)
            g_font.setWeight(QFont.Bold)
            p.setFont(g_font)
            p.setPen(glyph_color)
            p.drawText(QRectF(gx - 18, gy - 19, 36, 26), Qt.AlignCenter, glyph)

            k_font = QFont("Consolas", 8)
            k_font.setWeight(QFont.Bold)
            p.setFont(k_font)
            p.setPen(key_color)
            p.drawText(QRectF(gx - 14, gy + 4, 28, 14), Qt.AlignCenter, keycap)

        # 5) حلقة التسجيل الخارجية عند التفعيل (Tally Ring)
        if self._recording:
            p.setBrush(Qt.NoBrush)
            tally_pen = QPen(QColor(PALETTE["crimson"]), 2.2)
            p.setPen(tally_pen)
            p.drawEllipse(c, outer_r - 1.5, outer_r - 1.5)

        # 6) زر STOP المركزي الفاخر
        stop_r = 41.0
        stop_hover = self._hover_zone == "STOP" and self._enabled
        stop_press = self._pressed_zone == "STOP" and self._enabled
        is_moving = self._active_dir is not None

        stop_grad = QRadialGradient(cx, cy - 12, stop_r * 1.4)
        if stop_press or is_moving:
            stop_grad.setColorAt(0.0, QColor("#3B191B"))
            stop_grad.setColorAt(1.0, QColor("#1D0D0E"))
            stop_border = QColor(PALETTE["crimson_bright"] if stop_press else PALETTE["crimson"])
            stop_text = QColor(PALETTE["crimson_bright"])
        elif stop_hover:
            stop_grad.setColorAt(0.0, QColor("#2D181A"))
            stop_grad.setColorAt(1.0, QColor("#171012"))
            stop_border = QColor(PALETTE["crimson_border"])
            stop_text = QColor(PALETTE["ink"])
        else:
            stop_grad.setColorAt(0.0, QColor("#22222A"))
            stop_grad.setColorAt(1.0, QColor("#111115"))
            stop_border = QColor(PALETTE["hairline_strong"] if self._enabled else "#1D1D24")
            stop_text = QColor(PALETTE["ink"] if self._enabled else PALETTE["ink_disabled"])

        p.setBrush(stop_grad)
        p.setPen(QPen(stop_border, 1.8))
        p.drawEllipse(c, stop_r, stop_r)

        s_font = QFont("Bahnschrift", 11)
        s_font.setWeight(QFont.Bold)
        s_font.setLetterSpacing(QFont.AbsoluteSpacing, 2.0)
        p.setFont(s_font)
        p.setPen(stop_text)
        p.drawText(QRectF(cx - stop_r, cy - 11, stop_r * 2, 22), Qt.AlignCenter, "STOP")

        sub_font = QFont("Consolas", 7)
        p.setFont(sub_font)
        p.setPen(QColor(PALETTE["ink_muted"] if self._enabled else "#353540"))
        p.drawText(QRectF(cx - stop_r, cy + 10, stop_r * 2, 14), Qt.AlignCenter, "SPACE")


class RFWaveformWidget(QWidget):
    """راسم إشارة RF حي يعرض موجة ASK/OOK الفعلية حسب قيم Pulse / Repeat / Interval."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setFixedHeight(86)
        self._pulse = DEFAULT_PULSE
        self._repeat = DEFAULT_REPEAT
        self._interval = DEFAULT_INTERVAL
        self._bits = "1000"
        self._flash = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick_flash)

    def set_params(self, pulse: int, repeat: int, interval: int, bits: str = "1000"):
        self._pulse = max(100, int(pulse))
        self._repeat = max(1, min(10, int(repeat)))
        self._interval = max(10, int(interval))
        self._bits = bits if valid_bits(bits) else "1000"
        self.update()

    def trigger_tx_flash(self):
        self._flash = 1.0
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def _tick_flash(self):
        self._flash *= 0.84
        if self._flash < 0.03:
            self._flash = 0.0
            self._timer.stop()
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setLayoutDirection(Qt.LeftToRight)
        w, h = self.width(), self.height()

        # خلفية شاشة الأوسيلوسكوب
        p.setBrush(QColor(PALETTE["surface_well"]))
        p.setPen(QPen(QColor(PALETTE["gold_border"] if self._flash > 0.2 else PALETTE["hairline"]), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 10, 10)

        pad_x, pad_top, pad_bot = 16.0, 24.0, 20.0
        plot_w = max(10.0, w - pad_x * 2)
        plot_h = max(10.0, h - pad_top - pad_bot)
        y_low = pad_top + plot_h - 4.0
        y_high = pad_top + 5.0

        # شبكة معايرة خافتة
        p.setPen(QPen(QColor("#1A1A22"), 1.0))
        for i in range(1, 8):
            gx = pad_x + plot_w * i / 8.0
            p.drawLine(QPointF(gx, pad_top), QPointF(gx, pad_top + plot_h))
        for frac in (0.0, 0.5, 1.0):
            gy = pad_top + plot_h * frac
            p.drawLine(QPointF(pad_x, gy), QPointF(pad_x + plot_w, gy))

        # عنوان علوي للموجة (محاذاة مطلقة بلا تداخل مع RTL)
        p.setFont(QFont("Consolas", 8))
        p.setPen(QColor(PALETTE["gold_bright"] if self._flash > 0.2 else PALETTE["ink_muted"]))
        left_flags = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
        right_flags = Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter
        p.drawText(
            QRectF(pad_x, 5, plot_w * 0.65, 16),
            left_flags,
            f"ASK/OOK SIGNAL PREVIEW  ·  BITS {self._bits}",
        )
        est_frame_ms = (self._pulse * 48 / 1000.0) * self._repeat + self._interval
        p.setPen(QColor(PALETTE["ink_secondary"]))
        p.drawText(
            QRectF(pad_x + plot_w * 0.65, 5, plot_w * 0.35, 16),
            right_flags,
            f"~{est_frame_ms:.1f} ms / cycle",
        )

        # توليد نمط نبضات تمثيلي يعكس Pulse / Repeat / Interval حياً
        shown_repeats = min(self._repeat, 4)
        burst_ratio = min(1.0, max(0.35, self._pulse / 650.0))
        gap_ratio = min(1.6, max(0.25, self._interval / 40.0))

        # عرض نسبي للوحدات
        unit_count = shown_repeats * (4 * 1.0 * burst_ratio + gap_ratio)
        px_per_unit = plot_w / max(1.0, unit_count)

        wave = QPainterPath()
        x = pad_x
        wave.moveTo(x, y_low)

        for r_idx in range(shown_repeats):
            for ch in self._bits:
                duty = 0.72 if ch == "1" else (0.50 if ch == "F" else 0.28)
                seg_w = max(5.0, px_per_unit * burst_ratio)
                high_w = seg_w * duty
                wave.lineTo(x, y_high)
                wave.lineTo(min(pad_x + plot_w, x + high_w), y_high)
                wave.lineTo(min(pad_x + plot_w, x + high_w), y_low)
                x = min(pad_x + plot_w, x + seg_w)
                wave.lineTo(x, y_low)
            if r_idx < shown_repeats - 1:
                x = min(pad_x + plot_w, x + max(4.0, px_per_unit * gap_ratio))
                wave.lineTo(x, y_low)
        wave.lineTo(pad_x + plot_w, y_low)

        # هالة ذهبية خافتة أسفل الموجة
        glow_color = QColor(PALETTE["gold_bright"] if self._flash > 0.2 else PALETTE["gold"])
        glow_color.setAlpha(45 + int(85 * self._flash))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(glow_color, 4.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(wave)

        # خط الإشارة الرئيسي الحاد
        trace_color = QColor(PALETTE["gold_bright"] if self._flash > 0.2 else PALETTE["gold"])
        p.setPen(QPen(trace_color, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(wave)

        # تعليق سفلي للمعلمات
        p.setFont(QFont("Consolas", 8))
        p.setPen(QColor(PALETTE["ink_muted"]))
        rep_note = f"{self._repeat}x" + (" (preview 4)" if self._repeat > 4 else "")
        p.drawText(
            QRectF(pad_x, h - 18, plot_w, 15),
            left_flags,
            f"PULSE {self._pulse} us    ·    REPEAT {rep_note}    ·    INTERVAL {self._interval} ms",
        )


class SequenceTimelineWidget(QWidget):
    """شريط خط زمني بصري لعرض خطوات الحركة متناسبةً مع الزمن + مؤشر تشغيل متحرك."""

    step_clicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setFixedHeight(62)
        self.setCursor(Qt.PointingHandCursor)
        self._steps = []
        self._selected_row = -1
        self._playing = False
        self._play_progress = 0.0  # 0..1
        self._segments = []  # [(index, QRectF)]

    def set_steps(self, steps: list, selected_row: int = -1):
        self._steps = list(steps)
        self._selected_row = selected_row
        self.update()

    def set_playback_state(self, playing: bool, progress: float = 0.0):
        self._playing = playing
        self._play_progress = max(0.0, min(1.0, progress))
        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pt = event.position()
        for idx, rect in self._segments:
            if rect.contains(pt):
                self.step_clicked.emit(idx)
                return

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setLayoutDirection(Qt.LeftToRight)
        w, h = self.width(), self.height()

        p.setBrush(QColor(PALETTE["surface_well"]))
        p.setPen(QPen(QColor(PALETTE["hairline"]), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 10, 10)

        self._segments = []
        if not self._steps:
            p.setPen(QColor(PALETTE["ink_muted"]))
            p.setFont(QFont("Segoe UI", 9))
            p.drawText(QRectF(12, 0, w - 24, h), Qt.AlignCenter, "المخطط الزمني فارغ — ابدأ التسجيل أو أضف خطوة لبناء المسار")
            return

        pad_x = 12.0
        track_y = 22.0
        track_h = 28.0
        usable_w = max(20.0, w - pad_x * 2)

        total = sum(
            s["duration"] + (s.get("gap", 0.0) if i > 0 and s.get("gap", 0.0) > 0.05 else 0.0)
            for i, s in enumerate(self._steps)
        )
        total = max(0.1, total)

        # شريط العنوان الصغير (محاذاة مطلقة بلا تداخل)
        p.setFont(QFont("Consolas", 7))
        p.setPen(QColor(PALETTE["ink_muted"]))
        p.drawText(
            QRectF(pad_x, 5, usable_w * 0.5, 13),
            Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter,
            "MOTION TIMELINE",
        )
        p.drawText(
            QRectF(pad_x + usable_w * 0.5, 5, usable_w * 0.5, 13),
            Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter,
            f"0.0s  —  {total:.1f}s",
        )

        # رسم كل خطوة بنسبة زمنها
        x = pad_x
        min_gap_px = 3.0
        for i, step in enumerate(self._steps):
            if i > 0 and step.get("gap", 0.0) > 0.05:
                gw = max(min_gap_px, usable_w * (step["gap"] / total))
                x += gw
            sw = max(14.0, usable_w * (step["duration"] / total) - 2.0)
            if x + sw > pad_x + usable_w:
                sw = max(6.0, pad_x + usable_w - x)
            rect = QRectF(x, track_y, sw, track_h)
            self._segments.append((i, rect))

            is_sel = i == self._selected_row
            is_wait = step["dir"] == "WAIT"
            if is_sel:
                fill = QColor(PALETTE["gold_tint"])
                border = QColor(PALETTE["gold"])
                fg = QColor(PALETTE["gold_bright"])
            elif is_wait:
                fill = QColor("#15151C")
                border = QColor("#282834")
                fg = QColor(PALETTE["ink_muted"])
            else:
                fill = QColor("#1B1B24")
                border = QColor("#323240")
                fg = QColor(PALETTE["ink"])

            p.setBrush(fill)
            p.setPen(QPen(border, 1.2 if is_sel else 1.0))
            p.drawRoundedRect(rect, 5, 5)

            if sw >= 28:
                p.setPen(fg)
                p.setFont(QFont("Segoe UI", 8, QFont.DemiBold))
                lbl = f"{DIR_GLYPH[step['dir']]} {step['duration']:.1f}s" if sw >= 56 else DIR_GLYPH[step["dir"]]
                p.drawText(rect, Qt.AlignCenter, lbl)
            elif sw >= 14:
                p.setPen(fg)
                p.setFont(QFont("Segoe UI", 8))
                p.drawText(rect, Qt.AlignCenter, DIR_GLYPH[step["dir"]])

            x += sw + 2.0

        # مؤشر التشغيل المتحرك (Playhead)
        if self._playing:
            px = pad_x + usable_w * self._play_progress
            p.setPen(QPen(QColor(PALETTE["gold_bright"]), 2.0))
            p.drawLine(QPointF(px, track_y - 4), QPointF(px, track_y + track_h + 4))
            p.setBrush(QColor(PALETTE["gold_bright"]))
            p.setPen(Qt.NoPen)
            head = QPainterPath()
            head.moveTo(px - 4.5, track_y - 7)
            head.lineTo(px + 4.5, track_y - 7)
            head.lineTo(px, track_y - 1)
            head.closeSubpath()
            p.drawPath(head)


# ============================================================================
# 4) خيط قراءة السيريال (غير محجوب للواجهة)
# ============================================================================
class SerialReader(QThread):
    """يقرأ سطور السيريال في خيط منفصل حتى تبقى الواجهة سلسة 60 FPS."""

    line_received = Signal(str)
    read_error = Signal(str)

    def __init__(self, ser, stop_event):
        super().__init__()
        self._ser = ser
        self._stop = stop_event

    def run(self):
        while not self._stop.is_set():
            try:
                raw = self._ser.readline()
            except (serial.SerialException, OSError) as exc:
                if not self._stop.is_set():
                    self.read_error.emit(str(exc))
                break
            if raw:
                text = raw.decode("utf-8", errors="ignore").strip()
                if text:
                    self.line_received.emit(text)


# ============================================================================
# 5) النافذة الرئيسية (PTZ RF STUDIO)
# ============================================================================
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PTZ RF STUDIO — منصة التحكم الاحترافية")
        self.resize(1300, 810)
        self.setMinimumSize(1080, 720)

        # --- حالة الاتصال ---
        self._ser = None
        self._reader = None
        self._stop_event = threading.Event()
        self._write_lock = threading.Lock()
        self._connected = False
        self._arduino_ready = False

        # --- إعدادات RF المعتمدة من الأردوينو ---
        self.config = {
            "address": DEFAULT_ADDR,
            "bits": dict(DEFAULT_BITS),
            "pulse": DEFAULT_PULSE,
            "repeat": DEFAULT_REPEAT,
            "interval": DEFAULT_INTERVAL,
        }
        self._has_config = False

        # --- التحكم المباشر ---
        self._active_direction = None
        self._active_started_at = None
        self._held_keys = {}
        self._apply_queue = deque()
        self._refresh_after_done = False

        # عدّاد مدة الضغطة الحية
        self._hold_timer = QTimer(self)
        self._hold_timer.setInterval(80)
        self._hold_timer.timeout.connect(self._update_hold_readout)

        # --- وضع التعليم (التسجيل) ---
        self._recording = False
        self._record_press_time = None
        self._record_last_release = None
        self._record_gap = 0.0

        # --- التشغيل التسلسلي التلقائي ---
        self.steps = []
        self._playing = False
        self._play_index = 0
        self._play_phase = "hold"
        self._play_started_at = 0.0
        self._play_total_sec = 0.0
        self._play_timer = QTimer(self)
        self._play_timer.setSingleShot(True)
        self._play_timer.timeout.connect(self._on_play_timer)

        self._playhead_timer = QTimer(self)
        self._playhead_timer.setInterval(40)
        self._playhead_timer.timeout.connect(self._update_playhead)

        # --- السجل والتاريخ ---
        self._log_entries = []  # [(stamp, kind, text)]
        self._log_filter = "all"
        self._cmd_history = []
        self._cmd_history_idx = -1

        # --- المكتبة ---
        self._library = {}
        self._library_path = LIBRARY_PATH
        self._load_library()

        # بناء الواجهة
        self._build_ui()
        self.refresh_ports()
        self._refresh_library_list()
        self.refresh_steps_list()
        self._update_frame_previews()
        self._sync_telemetry_summary()
        self._update_diff_badge()
        self._set_connected_ui(False)

        self._add_log("المنصة جاهزة. اختر منفذ COM ثم اضغط «اتصال».", "info")
        self._add_log("التحكم المباشر: اضغط مع الاستمرار أو استخدم الأسهم / WASD · Space للإيقاف الفوري.", "info")

    # =============================================================== بناء UI
    def _build_ui(self):
        root_widget = QWidget()
        root_widget.setObjectName("rootWidget")
        self.setCentralWidget(root_widget)

        root = QVBoxLayout(root_widget)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_topbar())

        # مساحة العمل الرئيسية
        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(16, 14, 16, 14)
        body_layout.setSpacing(14)

        # العمود الأساسي (يمين في RTL): منصة التوجيه المحورية
        body_layout.addWidget(self._build_command_deck())

        # العمود الموسّع (يسار في RTL): المساحات المبوبة
        body_layout.addWidget(self._build_workspace_tabs(), stretch=1)

        root.addWidget(body, stretch=1)
        root.addWidget(self._build_bottombar())

    # ── الشريط العلوي ────────────────────────────────────────────────────────
    def _build_topbar(self) -> QFrame:
        bar = QFrame()
        bar.setProperty("role", "topbar")
        bar.setFixedHeight(62)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(18, 8, 18, 8)
        layout.setSpacing(12)

        # الهوية والشعار
        emblem = BrandEmblem(36)
        layout.addWidget(emblem)

        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        brand_col.setContentsMargins(0, 0, 0, 0)
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        title = QLabel("PTZ RF STUDIO")
        title.setProperty("role", "brand")
        title.setLayoutDirection(Qt.LeftToRight)
        brand_row.addWidget(title)
        rf_badge = QLabel("RF · 433")
        rf_badge.setProperty("role", "badge")
        rf_badge.setLayoutDirection(Qt.LeftToRight)
        brand_row.addWidget(rf_badge)
        brand_row.addStretch(1)
        brand_col.addLayout(brand_row)

        sub = QLabel("نظام التحكم الدقيق بالكاميرات والتسلسلات الحركية")
        sub.setProperty("role", "brandSub")
        brand_col.addWidget(sub)
        layout.addLayout(brand_col)

        layout.addSpacing(8)
        layout.addWidget(_hairline_v())
        layout.addSpacing(4)

        # مجموعة الاتصال بالمنفذ
        port_lbl = QLabel("المنفذ")
        port_lbl.setProperty("role", "fieldLabel")
        layout.addWidget(port_lbl)

        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(235)
        self.port_combo.setMaximumWidth(285)
        self.port_combo.setFocusPolicy(Qt.NoFocus)
        self.port_combo.setLayoutDirection(Qt.LeftToRight)
        layout.addWidget(self.port_combo)

        self.refresh_ports_btn = QPushButton("تحديث")
        self.refresh_ports_btn.setFocusPolicy(Qt.NoFocus)
        self.refresh_ports_btn.clicked.connect(self.refresh_ports)
        layout.addWidget(self.refresh_ports_btn)

        self.connect_btn = QPushButton("اتصال")
        self.connect_btn.setProperty("role", "primary")
        self.connect_btn.setMinimumWidth(104)
        self.connect_btn.setFocusPolicy(Qt.NoFocus)
        self.connect_btn.clicked.connect(self.toggle_connection)
        layout.addWidget(self.connect_btn)

        self.ping_btn = QPushButton("PING")
        self.ping_btn.setFocusPolicy(Qt.NoFocus)
        self.ping_btn.setToolTip("إرسال نبضة اختبار اتصال إلى الأردوينو")
        self.ping_btn.clicked.connect(lambda: self._send_command("PING"))
        layout.addWidget(self.ping_btn)

        layout.addStretch(1)

        # مؤشر الحالة الحي
        self.status_pill = StatusPill()
        layout.addWidget(self.status_pill)
        return bar

    # ── العمود الأيمن: منصة التوجيه المحورية (Command Deck) ─────────────────
    def _build_command_deck(self) -> QFrame:
        card = QFrame()
        card.setProperty("role", "card")
        card.setFixedWidth(342)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        # رأس البطاقة
        head = QHBoxLayout()
        head_txt = QVBoxLayout()
        head_txt.setSpacing(1)
        eyebrow = QLabel("COMMAND DECK")
        eyebrow.setProperty("role", "eyebrow")
        head_txt.addWidget(eyebrow)
        sec = QLabel("لوحة التوجيه المباشر")
        sec.setProperty("role", "section")
        head_txt.addWidget(sec)
        head.addLayout(head_txt)
        head.addStretch(1)

        self.mode_badge = QLabel("STANDBY")
        self.mode_badge.setProperty("role", "badgeMuted")
        self.mode_badge.setLayoutDirection(Qt.LeftToRight)
        head.addWidget(self.mode_badge)
        layout.addLayout(head)

        # القرص المحوري المخصص
        pad_wrap = QHBoxLayout()
        pad_wrap.addStretch(1)
        self.compass_pad = PTZCompassPad()
        self.compass_pad.direction_pressed.connect(self._press_direction)
        self.compass_pad.direction_released.connect(self._release_direction)
        self.compass_pad.stop_clicked.connect(self._emergency_stop)
        pad_wrap.addWidget(self.compass_pad)
        pad_wrap.addStretch(1)
        layout.addLayout(pad_wrap)

        # بطاقة قراءة الحركة الحية
        live_card = QFrame()
        live_card.setProperty("role", "subcard")
        live_layout = QHBoxLayout(live_card)
        live_layout.setContentsMargins(14, 10, 14, 10)
        live_layout.setSpacing(10)

        dir_col = QVBoxLayout()
        dir_col.setSpacing(1)
        k1 = QLabel("الاتجاه النشط")
        k1.setProperty("role", "hint")
        dir_col.addWidget(k1)
        self.active_label = QLabel("— سكون")
        self.active_label.setProperty("role", "activeReadout")
        dir_col.addWidget(self.active_label)
        live_layout.addLayout(dir_col, stretch=1)

        live_layout.addWidget(_hairline_v())

        dur_col = QVBoxLayout()
        dur_col.setSpacing(1)
        k2 = QLabel("زمن الضغطة")
        k2.setProperty("role", "hint")
        k2.setAlignment(Qt.AlignCenter)
        dur_col.addWidget(k2)
        self.hold_timer_label = QLabel("00.0 ث")
        self.hold_timer_label.setProperty("role", "metricVal")
        self.hold_timer_label.setAlignment(Qt.AlignCenter)
        dur_col.addWidget(self.hold_timer_label)
        live_layout.addLayout(dur_col)
        layout.addWidget(live_card)

        # شريط اختصارات لوحة المفاتيح
        keys_row = QHBoxLayout()
        keys_row.setSpacing(6)
        keys_row.setAlignment(Qt.AlignCenter)
        for text, is_key in (
            ("W A S D", True),
            ("أو الأسهم", False),
            ("·", False),
            ("SPACE", True),
            ("إيقاف فوري", False),
        ):
            lbl = QLabel(text)
            lbl.setProperty("role", "keycap" if is_key else "hint")
            if is_key:
                lbl.setLayoutDirection(Qt.LeftToRight)
            keys_row.addWidget(lbl)
        layout.addLayout(keys_row)

        layout.addStretch(1)
        layout.addWidget(_hairline_h())

        # ملخص معلمات الإشارة الحية (Telemetry Strip)
        tel_title = QLabel("معلمات الإرسال الحالية")
        tel_title.setProperty("role", "hint")
        layout.addWidget(tel_title)

        tel_grid = QGridLayout()
        tel_grid.setSpacing(8)
        self._tel_values = {}
        specs = (
            ("addr", "ADDRESS", DEFAULT_ADDR, 0, 0, 2),
            ("pulse", "PULSE", f"{DEFAULT_PULSE} µs", 1, 0, 1),
            ("repeat", "REPEAT", f"{DEFAULT_REPEAT}×", 1, 1, 1),
        )
        for key, label, val, r, c, span in specs:
            cell = QFrame()
            cell.setProperty("role", "subcard")
            cl = QHBoxLayout(cell)
            cl.setContentsMargins(10, 7, 10, 7)
            kl = QLabel(label)
            kl.setProperty("role", "metricKey")
            kl.setLayoutDirection(Qt.LeftToRight)
            vl = QLabel(val)
            vl.setProperty("role", "metricVal")
            vl.setLayoutDirection(Qt.LeftToRight)
            cl.addWidget(kl)
            cl.addStretch(1)
            cl.addWidget(vl)
            tel_grid.addWidget(cell, r, c, 1, span)
            self._tel_values[key] = vl

        layout.addLayout(tel_grid)

        interval_row = QFrame()
        interval_row.setProperty("role", "subcard")
        il = QHBoxLayout(interval_row)
        il.setContentsMargins(10, 7, 10, 7)
        ik = QLabel("INTERVAL")
        ik.setProperty("role", "metricKey")
        ik.setLayoutDirection(Qt.LeftToRight)
        iv = QLabel(f"{DEFAULT_INTERVAL} ms")
        iv.setProperty("role", "metricVal")
        iv.setLayoutDirection(Qt.LeftToRight)
        il.addWidget(ik)
        il.addStretch(1)
        il.addWidget(iv)
        self._tel_values["interval"] = iv
        layout.addWidget(interval_row)

        return card

    # ── العمود الأيسر: مساحات العمل المبوبة ─────────────────────────────────
    def _build_workspace_tabs(self) -> QWidget:
        wrap = QWidget()
        layout = QVBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # شريط التبويبات المقطعي
        rail = QFrame()
        rail.setProperty("role", "tabrail")
        rail_l = QHBoxLayout(rail)
        rail_l.setContentsMargins(5, 5, 5, 5)
        rail_l.setSpacing(6)

        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self._tab_buttons = []

        tab_defs = (
            "المسارات والتعليم",
            "إعدادات RF والموجة",
            "سجل الاتصال",
        )
        for idx, name in enumerate(tab_defs):
            btn = QPushButton(name)
            btn.setProperty("role", "tab")
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(lambda _=False, i=idx: self._switch_tab(i))
            self._tab_group.addButton(btn, idx)
            self._tab_buttons.append(btn)
            rail_l.addWidget(btn)

        rail_l.addStretch(1)

        # شارة التغييرات غير المطبقة على اليمين/اليسار من شريط التبويبات
        self.unsaved_badge = QLabel("")
        self.unsaved_badge.setProperty("role", "badgeWarn")
        self.unsaved_badge.setVisible(False)
        rail_l.addWidget(self.unsaved_badge)

        layout.addWidget(rail)

        # الصفحات
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_sequence_page())
        self.pages.addWidget(self._build_config_page())
        self.pages.addWidget(self._build_console_page())
        layout.addWidget(self.pages, stretch=1)

        self._tab_buttons[0].setChecked(True)
        self.pages.setCurrentIndex(0)
        return wrap

    def _switch_tab(self, index: int):
        self.pages.setCurrentIndex(index)
        if 0 <= index < len(self._tab_buttons):
            self._tab_buttons[index].setChecked(True)

    # ── الصفحة 1: المسارات والتعليم ──────────────────────────────────────────
    def _build_sequence_page(self) -> QFrame:
        card = QFrame()
        card.setProperty("role", "card")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        scroll.setWidget(inner)
        outer.addWidget(scroll)

        layout = QVBoxLayout(inner)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(9)

        # رأس الصفحة + شريط أزرار التشغيل
        head = QHBoxLayout()
        htxt = QVBoxLayout()
        htxt.setSpacing(1)
        ey = QLabel("MOTION CHOREOGRAPHY")
        ey.setProperty("role", "eyebrow")
        htxt.addWidget(ey)
        title = QLabel("تعليم الحركات والتشغيل التسلسلي")
        title.setProperty("role", "section")
        htxt.addWidget(title)
        head.addLayout(htxt)
        head.addStretch(1)

        self.steps_summary_badge = QLabel("0 خطوة · 0.0 ث")
        self.steps_summary_badge.setProperty("role", "badgeMuted")
        head.addWidget(self.steps_summary_badge)
        layout.addLayout(head)

        # شريط التحكم الرئيسي بالتسجيل والتشغيل
        ctrl_card = QFrame()
        ctrl_card.setProperty("role", "subcard")
        ctrl_l = QHBoxLayout(ctrl_card)
        ctrl_l.setContentsMargins(12, 10, 12, 10)
        ctrl_l.setSpacing(8)

        self.record_btn = QPushButton("●  بدء التسجيل")
        self.record_btn.setProperty("role", "record")
        self.record_btn.setMinimumWidth(142)
        self.record_btn.setFocusPolicy(Qt.NoFocus)
        self.record_btn.clicked.connect(self.toggle_recording)
        ctrl_l.addWidget(self.record_btn)

        self.play_btn = QPushButton("▶  تشغيل المسار")
        self.play_btn.setProperty("role", "primary")
        self.play_btn.setMinimumWidth(138)
        self.play_btn.setFocusPolicy(Qt.NoFocus)
        self.play_btn.clicked.connect(self.start_playback)
        ctrl_l.addWidget(self.play_btn)

        self.stop_play_btn = QPushButton("■  إيقاف")
        self.stop_play_btn.setFocusPolicy(Qt.NoFocus)
        self.stop_play_btn.clicked.connect(lambda: self.stop_playback(manual=True))
        ctrl_l.addWidget(self.stop_play_btn)

        ctrl_l.addSpacing(6)
        ctrl_l.addWidget(_hairline_v())
        ctrl_l.addSpacing(6)

        self.loop_check = QCheckBox("تكرار دوري")
        self.loop_check.setFocusPolicy(Qt.NoFocus)
        ctrl_l.addWidget(self.loop_check)

        ctrl_l.addStretch(1)

        spd_lbl = QLabel("السرعة")
        spd_lbl.setProperty("role", "fieldLabel")
        ctrl_l.addWidget(spd_lbl)

        self.speed_spin = _en_numeric(QDoubleSpinBox())
        self.speed_spin.setRange(0.25, 4.0)
        self.speed_spin.setDecimals(2)
        self.speed_spin.setSingleStep(0.25)
        self.speed_spin.setValue(1.0)
        self.speed_spin.setSuffix("×")
        self.speed_spin.setMinimumWidth(88)
        self.speed_spin.valueChanged.connect(lambda _: self._update_steps_summary())
        ctrl_l.addWidget(self.speed_spin)
        layout.addWidget(ctrl_card)

        # المخطط الزمني المرئي
        self.timeline = SequenceTimelineWidget()
        self.timeline.step_clicked.connect(lambda idx: self.steps_list.setCurrentRow(idx))
        layout.addWidget(self.timeline)

        # صف حالة التشغيل + حركات جاهزة سريعة
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.play_status = QLabel("جاهز لتسجيل حركة جديدة أو تحميل مسار")
        self.play_status.setProperty("role", "hint")
        status_row.addWidget(self.play_status, stretch=1)

        preset_lbl = QLabel("قوالب سريعة:")
        preset_lbl.setProperty("role", "hint")
        status_row.addWidget(preset_lbl)
        for preset_name in PRESETS:
            chip = QPushButton(preset_name)
            chip.setProperty("role", "chip")
            chip.setFocusPolicy(Qt.NoFocus)
            chip.clicked.connect(lambda _=False, n=preset_name: self.load_preset(n))
            status_row.addWidget(chip)
        layout.addLayout(status_row)

        # قائمة الخطوات
        self.steps_list = QListWidget()
        self.steps_list.setMinimumHeight(148)
        self.steps_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.steps_list.currentRowChanged.connect(self._on_step_selected)
        layout.addWidget(self.steps_list, stretch=1)

        # شريط تعديل الخطوة المحددة + إضافة يدوية
        edit_row = QHBoxLayout()
        edit_row.setSpacing(8)

        dur_lbl = QLabel("مدة المحددة:")
        dur_lbl.setProperty("role", "fieldLabel")
        edit_row.addWidget(dur_lbl)

        self.step_duration_spin = _en_numeric(QDoubleSpinBox())
        self.step_duration_spin.setRange(0.1, 300.0)
        self.step_duration_spin.setDecimals(1)
        self.step_duration_spin.setSingleStep(0.1)
        self.step_duration_spin.setValue(1.0)
        self.step_duration_spin.setSuffix(" s")
        self.step_duration_spin.setMinimumWidth(88)
        self.step_duration_spin.valueChanged.connect(self._apply_step_duration)
        edit_row.addWidget(self.step_duration_spin)

        up_btn = QPushButton("▲ تقديم")
        up_btn.setFocusPolicy(Qt.NoFocus)
        up_btn.clicked.connect(lambda: self._move_step(-1))
        edit_row.addWidget(up_btn)

        dn_btn = QPushButton("▼ تأخير")
        dn_btn.setFocusPolicy(Qt.NoFocus)
        dn_btn.clicked.connect(lambda: self._move_step(1))
        edit_row.addWidget(dn_btn)

        del_btn = QPushButton("حذف")
        del_btn.setProperty("role", "ghostDanger")
        del_btn.setFocusPolicy(Qt.NoFocus)
        del_btn.clicked.connect(self._delete_step)
        edit_row.addWidget(del_btn)

        clr_btn = QPushButton("مسح الكل")
        clr_btn.setProperty("role", "ghostDanger")
        clr_btn.setFocusPolicy(Qt.NoFocus)
        clr_btn.clicked.connect(self.clear_steps)
        edit_row.addWidget(clr_btn)

        edit_row.addStretch(1)

        # إضافة يدوية مدمجة
        add_lbl = QLabel("إضافة:")
        add_lbl.setProperty("role", "fieldLabel")
        edit_row.addWidget(add_lbl)

        self.add_dir_combo = QComboBox()
        self.add_dir_combo.setFocusPolicy(Qt.NoFocus)
        self.add_dir_combo.setMinimumWidth(112)
        for d in DIRECTIONS:
            self.add_dir_combo.addItem(f"{DIR_GLYPH[d]}  {DIR_AR[d]}", d)
        self.add_dir_combo.addItem(f"{DIR_GLYPH['WAIT']}  انتظار", "WAIT")
        edit_row.addWidget(self.add_dir_combo)

        self.add_duration_spin = _en_numeric(QDoubleSpinBox())
        self.add_duration_spin.setRange(0.1, 300.0)
        self.add_duration_spin.setDecimals(1)
        self.add_duration_spin.setSingleStep(0.1)
        self.add_duration_spin.setValue(1.5)
        self.add_duration_spin.setSuffix(" s")
        self.add_duration_spin.setMinimumWidth(84)
        edit_row.addWidget(self.add_duration_spin)

        add_btn = QPushButton("+ إدراج")
        add_btn.setFocusPolicy(Qt.NoFocus)
        add_btn.clicked.connect(self.add_step_manual)
        edit_row.addWidget(add_btn)
        layout.addLayout(edit_row)

        layout.addWidget(_hairline_h())

        # مكتبة التسلسلات المحفوظة (JSON)
        lib_head = QHBoxLayout()
        lib_title = QLabel("مكتبة المسارات المحفوظة")
        lib_title.setProperty("role", "section")
        lib_head.addWidget(lib_title)
        lib_head.addStretch(1)
        exp_btn = QPushButton("تصدير JSON")
        exp_btn.setProperty("role", "chip")
        exp_btn.setFocusPolicy(Qt.NoFocus)
        exp_btn.clicked.connect(self.export_sequence)
        lib_head.addWidget(exp_btn)
        imp_btn = QPushButton("استيراد JSON")
        imp_btn.setProperty("role", "chip")
        imp_btn.setFocusPolicy(Qt.NoFocus)
        imp_btn.clicked.connect(self.import_sequence)
        lib_head.addWidget(imp_btn)
        layout.addLayout(lib_head)

        lib_row = QHBoxLayout()
        lib_row.setSpacing(8)
        self.seq_name_edit = QLineEdit()
        self.seq_name_edit.setPlaceholderText("اسم المسار — مثال: جولة مراقبة مسائية")
        lib_row.addWidget(self.seq_name_edit, stretch=1)

        save_btn = QPushButton("حفظ في المكتبة")
        save_btn.setFocusPolicy(Qt.NoFocus)
        save_btn.clicked.connect(self.save_current_to_library)
        lib_row.addWidget(save_btn)

        self.library_combo = QComboBox()
        self.library_combo.setMinimumWidth(190)
        self.library_combo.setFocusPolicy(Qt.NoFocus)
        lib_row.addWidget(self.library_combo, stretch=1)

        load_btn = QPushButton("تحميل")
        load_btn.setFocusPolicy(Qt.NoFocus)
        load_btn.clicked.connect(self.load_from_library)
        lib_row.addWidget(load_btn)

        del_lib_btn = QPushButton("حذف")
        del_lib_btn.setProperty("role", "ghostDanger")
        del_lib_btn.setFocusPolicy(Qt.NoFocus)
        del_lib_btn.clicked.connect(self.delete_from_library)
        lib_row.addWidget(del_lib_btn)
        layout.addLayout(lib_row)

        return card

    # ── الصفحة 2: إعدادات RF والموجة ─────────────────────────────────────────
    def _build_config_page(self) -> QFrame:
        card = QFrame()
        card.setProperty("role", "card")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        scroll.setWidget(inner)
        outer.addWidget(scroll)

        layout = QVBoxLayout(inner)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(8)

        # رأس الصفحة
        head = QHBoxLayout()
        htxt = QVBoxLayout()
        htxt.setSpacing(1)
        ey = QLabel("RF ENGINEERING")
        ey.setProperty("role", "eyebrow")
        htxt.addWidget(ey)
        title = QLabel("هندسة التردد وإعدادات EEPROM")
        title.setProperty("role", "section")
        htxt.addWidget(title)
        head.addLayout(htxt)
        head.addStretch(1)

        self.config_valid_badge = QLabel("✓ القيم سليمة")
        self.config_valid_badge.setProperty("role", "badgeOk")
        head.addWidget(self.config_valid_badge)
        layout.addLayout(head)

        # راسم الإشارة الحي
        self.waveform = RFWaveformWidget()
        layout.addWidget(self.waveform)

        # عمودان متوازنان: الأكواد + معلمات التوقيت
        cols = QHBoxLayout()
        cols.setSpacing(14)

        # العمود 1: كود العنوان والاتجاهات
        codes_card = QFrame()
        codes_card.setProperty("role", "subcard")
        cg = QVBoxLayout(codes_card)
        cg.setContentsMargins(14, 9, 14, 9)
        cg.setSpacing(5)

        ct = QLabel("العنوان وأكواد الاتجاهات (Tri-State)")
        ct.setProperty("role", "section")
        cg.addWidget(ct)

        addr_row = QHBoxLayout()
        al = QLabel("عنوان الجهاز (8 Hex)")
        al.setProperty("role", "fieldLabel")
        addr_row.addWidget(al, stretch=1)
        self.addr_edit = QLineEdit(DEFAULT_ADDR)
        self.addr_edit.setProperty("role", "monoInput")
        self.addr_edit.setLayoutDirection(Qt.LeftToRight)
        self.addr_edit.setAlignment(Qt.AlignCenter)
        self.addr_edit.setMaxLength(8)
        self.addr_edit.setFixedWidth(164)
        self.addr_edit.textChanged.connect(self._on_config_edited)
        addr_row.addWidget(self.addr_edit)
        cg.addLayout(addr_row)

        cg.addWidget(_hairline_h())

        self.bits_edits = {}
        for direction in DIRECTIONS:
            row = QHBoxLayout()
            lbl = QLabel(f"{DIR_GLYPH[direction]}  كود {DIR_AR[direction]} (4 × 0/1/F)")
            lbl.setProperty("role", "fieldLabel")
            row.addWidget(lbl, stretch=1)

            edit = QLineEdit(DEFAULT_BITS[direction])
            edit.setProperty("role", "monoInput")
            edit.setLayoutDirection(Qt.LeftToRight)
            edit.setAlignment(Qt.AlignCenter)
            edit.setMaxLength(4)
            edit.setFixedWidth(164)
            edit.textChanged.connect(self._on_config_edited)
            row.addWidget(edit)
            cg.addLayout(row)
            self.bits_edits[direction] = edit

        cols.addWidget(codes_card, stretch=1)

        # العمود 2: توقيت النبضات والإجراءات
        timing_card = QFrame()
        timing_card.setProperty("role", "subcard")
        tg = QVBoxLayout(timing_card)
        tg.setContentsMargins(14, 9, 14, 9)
        tg.setSpacing(7)

        tt = QLabel("توقيت الإرسال وتكرار الحزم")
        tt.setProperty("role", "section")
        tg.addWidget(tt)

        self.pulse_spin, pulse_slider = self._make_slider_row(tg, "عرض النبضة (Pulse)", 100, 1000, " µs")
        self.repeat_spin, repeat_slider = self._make_slider_row(tg, "عدد التكرارات (Repeat)", 1, 10, "×")
        self.interval_spin, interval_slider = self._make_slider_row(tg, "الفاصل الزمني (Interval)", 10, 100, " ms")

        self.pulse_spin.setValue(DEFAULT_PULSE)
        self.repeat_spin.setValue(DEFAULT_REPEAT)
        self.interval_spin.setValue(DEFAULT_INTERVAL)

        for spin, slider in (
            (self.pulse_spin, pulse_slider),
            (self.repeat_spin, repeat_slider),
            (self.interval_spin, interval_slider),
        ):
            slider.setValue(spin.value())
            spin.valueChanged.connect(slider.setValue)
            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(self._on_config_edited)

        self.config_error = QLabel("")
        self.config_error.setStyleSheet(f"color:{PALETTE['crimson_bright']}; font-size:12px;")
        self.config_error.setWordWrap(True)
        tg.addWidget(self.config_error)

        tg.addStretch(1)

        hint = QLabel("يُرسل أمر «تطبيق» فقط المعلمات التي تغيّرت عن ذاكرة الأردوينو الحالية.")
        hint.setProperty("role", "hint")
        hint.setWordWrap(True)
        tg.addWidget(hint)

        cols.addWidget(timing_card, stretch=1)
        layout.addLayout(cols)

        # بطاقات معاينة الحزم النهائية (Segmented RF Packets)
        pkt_title = QLabel("معاينة الإطارات الكاملة المرسَلة (ADDRESS · DATA)")
        pkt_title.setProperty("role", "fieldLabel")
        layout.addWidget(pkt_title)

        pkt_grid = QGridLayout()
        pkt_grid.setSpacing(10)
        self.frame_cards = {}
        self.frame_addr_labels = {}
        self.frame_bits_labels = {}
        for idx, direction in enumerate(DIRECTIONS):
            fcard = QFrame()
            fcard.setProperty("role", "subcard")
            fcard.setLayoutDirection(Qt.LeftToRight)
            fl = QHBoxLayout(fcard)
            fl.setContentsMargins(12, 8, 12, 8)
            fl.setSpacing(8)

            dl = QLabel(f"{DIR_GLYPH[direction]} {DIR_EN[direction]}")
            dl.setProperty("role", "metricKey")
            fl.addWidget(dl)
            fl.addStretch(1)

            albl = QLabel(DEFAULT_ADDR)
            albl.setStyleSheet(f"font-family:{FONT_MONO}; font-size:12px; color:{PALETTE['ink_secondary']};")
            fl.addWidget(albl)

            sep = QLabel("·")
            sep.setStyleSheet(f"color:{PALETTE['gold']}; font-weight:700;")
            fl.addWidget(sep)

            blbl = QLabel(DEFAULT_BITS[direction])
            blbl.setStyleSheet(f"font-family:{FONT_MONO}; font-size:12px; font-weight:700; color:{PALETTE['gold_bright']};")
            fl.addWidget(blbl)

            pkt_grid.addWidget(fcard, idx // 2, idx % 2)
            self.frame_cards[direction] = fcard
            self.frame_addr_labels[direction] = albl
            self.frame_bits_labels[direction] = blbl
        layout.addLayout(pkt_grid)

        # شريط الإجراءات السفلي
        act_row = QHBoxLayout()
        act_row.setSpacing(10)
        self.apply_btn = QPushButton("تطبيق التغييرات على الأردوينو")
        self.apply_btn.setProperty("role", "primary")
        self.apply_btn.setMinimumWidth(220)
        self.apply_btn.setFocusPolicy(Qt.NoFocus)
        self.apply_btn.clicked.connect(self.apply_config)
        act_row.addWidget(self.apply_btn)

        self.get_config_btn = QPushButton("قراءة الإعدادات الحالية")
        self.get_config_btn.setFocusPolicy(Qt.NoFocus)
        self.get_config_btn.clicked.connect(lambda: self._send_command("GET_CONFIG"))
        act_row.addWidget(self.get_config_btn)

        act_row.addStretch(1)

        self.reset_btn = QPushButton("استعادة ضبط المصنع")
        self.reset_btn.setProperty("role", "ghostDanger")
        self.reset_btn.setFocusPolicy(Qt.NoFocus)
        self.reset_btn.clicked.connect(self.reset_config)
        act_row.addWidget(self.reset_btn)
        layout.addLayout(act_row)

        layout.addStretch(1)
        return card

    def _make_slider_row(self, parent_layout, title: str, low: int, high: int, suffix: str):
        wrap = QVBoxLayout()
        wrap.setSpacing(5)

        top = QHBoxLayout()
        lbl = QLabel(title)
        lbl.setProperty("role", "fieldLabel")
        top.addWidget(lbl)
        top.addStretch(1)

        spin = _en_numeric(QSpinBox())
        spin.setRange(low, high)
        spin.setSuffix(suffix)
        spin.setMinimumWidth(98)
        top.addWidget(spin)
        wrap.addLayout(top)

        slider = QSlider(Qt.Horizontal)
        slider.setLayoutDirection(Qt.LeftToRight)
        slider.setRange(low, high)
        slider.setFocusPolicy(Qt.NoFocus)
        wrap.addWidget(slider)

        parent_layout.addLayout(wrap)
        return spin, slider

    # ── الصفحة 3: سجل الاتصال (Serial Console) ───────────────────────────────
    def _build_console_page(self) -> QFrame:
        card = QFrame()
        card.setProperty("role", "card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        head = QHBoxLayout()
        htxt = QVBoxLayout()
        htxt.setSpacing(1)
        ey = QLabel("SERIAL MONITOR")
        ey.setProperty("role", "eyebrow")
        htxt.addWidget(ey)
        title = QLabel("سجل الاتصال والأوامر المباشرة")
        title.setProperty("role", "section")
        htxt.addWidget(title)
        head.addLayout(htxt)
        head.addStretch(1)

        # فلاتر السجل
        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)
        for key, label in (("all", "الكل"), ("tx", "صادر TX"), ("rx", "وارد RX"), ("err", "أخطاء")):
            btn = QPushButton(label)
            btn.setProperty("role", "chip")
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setChecked(key == "all")
            btn.clicked.connect(lambda _=False, k=key: self._set_log_filter(k))
            self._filter_group.addButton(btn)
            head.addWidget(btn)

        copy_btn = QPushButton("نسخ")
        copy_btn.setProperty("role", "chip")
        copy_btn.setFocusPolicy(Qt.NoFocus)
        copy_btn.clicked.connect(self._copy_log)
        head.addWidget(copy_btn)

        clear_btn = QPushButton("مسح")
        clear_btn.setProperty("role", "ghostDanger")
        clear_btn.setFocusPolicy(Qt.NoFocus)
        clear_btn.clicked.connect(self._clear_log)
        head.addWidget(clear_btn)
        layout.addLayout(head)

        self.log_edit = QPlainTextEdit()
        self.log_edit.setLayoutDirection(Qt.LeftToRight)
        opt = self.log_edit.document().defaultTextOption()
        opt.setTextDirection(Qt.LeftToRight)
        opt.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute)
        self.log_edit.document().setDefaultTextOption(opt)
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(2000)
        layout.addWidget(self.log_edit, stretch=1)

        # شريط إرسال أمر يدوي مباشرة إلى الأردوينو (LTR كطرفية احترافية)
        cmd_wrap = QWidget()
        cmd_wrap.setLayoutDirection(Qt.LeftToRight)
        cmd_row = QHBoxLayout(cmd_wrap)
        cmd_row.setContentsMargins(0, 0, 0, 0)
        cmd_row.setSpacing(8)
        prompt = QLabel("CMD >")
        prompt.setProperty("role", "metricKey")
        cmd_row.addWidget(prompt)

        self.cmd_input = QLineEdit()
        self.cmd_input.setProperty("role", "monoInput")
        self.cmd_input.setPlaceholderText("PING  |  GET_CONFIG  |  STOP  |  MOVE:UP")
        self.cmd_input.returnPressed.connect(self._send_manual_command)
        self.cmd_input.installEventFilter(self)
        cmd_row.addWidget(self.cmd_input, stretch=1)

        self.cmd_send_btn = QPushButton("إرسال")
        self.cmd_send_btn.setProperty("role", "primary")
        self.cmd_send_btn.setMinimumWidth(92)
        self.cmd_send_btn.setFocusPolicy(Qt.NoFocus)
        self.cmd_send_btn.clicked.connect(self._send_manual_command)
        cmd_row.addWidget(self.cmd_send_btn)
        layout.addWidget(cmd_wrap)

        return card

    # ── الشريط السفلي الثابت (Live Status & Mini Log) ────────────────────────
    def _build_bottombar(self) -> QFrame:
        bar = QFrame()
        bar.setProperty("role", "bottombar")
        bar.setFixedHeight(42)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(18, 6, 18, 6)
        layout.setSpacing(12)

        self.mini_log_dot = QLabel("●")
        self.mini_log_dot.setStyleSheet(f"color:{PALETTE['ink_muted']}; font-size:10px;")
        self.mini_log_dot.setFixedWidth(14)
        layout.addWidget(self.mini_log_dot)

        self.mini_log_label = QLabel("جاهز للاتصال")
        self.mini_log_label.setProperty("role", "hint")
        self.mini_log_label.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
        layout.addWidget(self.mini_log_label, stretch=1)

        self.play_progress = QProgressBar()
        self.play_progress.setRange(0, 100)
        self.play_progress.setValue(0)
        self.play_progress.setTextVisible(False)
        self.play_progress.setFixedWidth(180)
        self.play_progress.setFixedHeight(6)
        layout.addWidget(self.play_progress)

        jump_btn = QPushButton("فتح السجل ↗")
        jump_btn.setProperty("role", "link")
        jump_btn.setFocusPolicy(Qt.NoFocus)
        jump_btn.clicked.connect(lambda: self._switch_tab(2))
        layout.addWidget(jump_btn)
        return bar

    # =============================================================== الاتصال
    def refresh_ports(self):
        current = self.port_combo.currentData()
        self.port_combo.clear()
        ports = list(list_ports.comports())

        def score(p):
            txt = f"{p.description} {p.manufacturer or ''}".lower()
            return 0 if any(k in txt for k in ("arduino", "ch340", "ch341", "usb serial", "uno")) else 1

        ports.sort(key=lambda p: (score(p), p.device))
        for p in ports:
            label = p.device
            desc = (p.description or "").strip()
            if desc and desc.lower() != "n/a":
                clean_desc = desc.replace(f"({p.device})", "").strip()
                if "bluetooth" in clean_desc.lower():
                    clean_desc = "Bluetooth Serial"
                elif len(clean_desc) > 20:
                    clean_desc = clean_desc[:19].rstrip() + "…"
                label += f" — {clean_desc}"
            self.port_combo.addItem(label, p.device)
        if current:
            idx = self.port_combo.findData(current)
            if idx >= 0:
                self.port_combo.setCurrentIndex(idx)
        if not ports:
            self.port_combo.addItem("لا توجد منافذ متاحة", None)

    def toggle_connection(self):
        if self._connected:
            self.disconnect_serial()
        else:
            self.connect_serial()

    def connect_serial(self):
        port = self.port_combo.currentData()
        if not port:
            self._add_log("لم يُختر منفذ COM. وصّل الأردوينو ثم اضغط «تحديث».", "err")
            return
        try:
            self._ser = serial.Serial(port, BAUD_RATE, timeout=0.2)
        except serial.SerialException as exc:
            self._add_log(f"تعذّر فتح المنفذ {port}: {exc}", "err")
            self._ser = None
            return

        self._stop_event.clear()
        self._reader = SerialReader(self._ser, self._stop_event)
        self._reader.line_received.connect(self._handle_line)
        self._reader.read_error.connect(self._on_read_error)
        self._reader.start()

        self._connected = True
        self._arduino_ready = False
        self._set_connected_ui(True)
        self._add_log(f"تم الاتصال بالمنفذ {port} ({BAUD_RATE} baud).", "ok")
        self._add_log("بانتظار إشارة الجاهزية PTZ_UNO_READY من الأردوينو…", "info")

    def disconnect_serial(self, silent=False):
        self.stop_playback(manual=False)
        if self._recording:
            self.toggle_recording()
        if self._ser is not None and self._connected:
            self._stop_all(manual=False)
        self._connected = False
        self._arduino_ready = False
        self._active_direction = None
        self._active_started_at = None
        self._hold_timer.stop()
        self._held_keys.clear()
        self._apply_queue.clear()
        self._refresh_after_done = False

        self._stop_event.set()
        if self._reader is not None:
            self._reader.wait(600)
            self._reader = None
        if self._ser is not None:
            try:
                self._ser.close()
            except serial.SerialException:
                pass
            self._ser = None

        self._set_connected_ui(False)
        if not silent:
            self._add_log("تم قطع الاتصال بأمان.", "warn")

    def _on_read_error(self, message: str):
        self._add_log(f"خطأ في قناة السيريال: {message}", "err")
        if self._connected:
            self.disconnect_serial(silent=True)
            self._add_log("انقطع الاتصال بالأردوينو.", "err")

    def _set_connected_ui(self, connected: bool):
        self.connect_btn.setText("قطع الاتصال" if connected else "اتصال")
        self.connect_btn.setProperty("role", "disconnect" if connected else "primary")
        self._repolish(self.connect_btn)

        self.port_combo.setEnabled(not connected)
        self.refresh_ports_btn.setEnabled(not connected)
        self.ping_btn.setEnabled(connected)
        self.apply_btn.setEnabled(connected)
        self.get_config_btn.setEnabled(connected)
        self.reset_btn.setEnabled(connected)
        self.record_btn.setEnabled(connected)
        self.play_btn.setEnabled(connected)
        self.stop_play_btn.setEnabled(connected)
        self.cmd_send_btn.setEnabled(connected)
        self.compass_pad.set_enabled_state(connected)

        if connected:
            if self._arduino_ready:
                self.status_pill.set_state("ready", "متصل وجاهز")
                self._set_mode_badge("READY", "badgeOk")
            else:
                self.status_pill.set_state("connecting", "جارٍ التهيئة…")
                self._set_mode_badge("LINKED", "badgeWarn")
        else:
            self.status_pill.set_state("offline", "غير متصل")
            self._set_mode_badge("STANDBY", "badgeMuted")
            self.active_label.setText("— سكون")
            self.hold_timer_label.setText("00.0 ث")
            self.compass_pad.set_active_direction(None)
            self._highlight_frame_card(None)

    def _set_mode_badge(self, text: str, role: str):
        self.mode_badge.setText(text)
        self.mode_badge.setProperty("role", role)
        self._repolish(self.mode_badge)

    def _send_command(self, cmd: str) -> bool:
        if not self._connected or self._ser is None:
            self._add_log(f"غير متصل — لم يُرسل: {cmd}", "warn")
            return False
        try:
            with self._write_lock:
                self._ser.write((cmd + "\n").encode("utf-8"))
        except serial.SerialException as exc:
            self._add_log(f"فشل الإرسال ({cmd}): {exc}", "err")
            return False
        self._add_log(f"TX → {cmd}", "tx")
        if cmd.startswith("MOVE:") or cmd == "PING":
            self.waveform.trigger_tx_flash()
        return True

    def _send_manual_command(self):
        cmd = self.cmd_input.text().strip()
        if not cmd:
            return
        if not self._cmd_history or self._cmd_history[-1] != cmd:
            self._cmd_history.append(cmd)
        self._cmd_history_idx = len(self._cmd_history)
        self.cmd_input.clear()
        self._send_command(cmd)

    # ======================================================= استقبال الردود
    def _handle_line(self, line: str):
        line = line.strip()
        if not line:
            return
        if line == "PTZ_UNO_READY":
            self._arduino_ready = True
            self.status_pill.set_state("ready", "متصل وجاهز")
            self._set_mode_badge("READY", "badgeOk")
            self._add_log("RX ← PTZ_UNO_READY (الأردوينو جاهز للعمل)", "ok")
            self._send_command("GET_CONFIG")
        elif line == "PONG":
            self._add_log("RX ← PONG (الاتصال سليم)", "ok")
        elif line.startswith("CFG:"):
            self._add_log(f"RX ← {line}", "cfg")
            self._handle_config_line(line)
        elif line.startswith("OK:"):
            self._add_log(f"RX ← {line}", "ok")
            self._advance_apply_queue()
        elif line.startswith("ERR:"):
            self._add_log(f"RX ← {line}", "err")
            self._advance_apply_queue()
        else:
            self._add_log(f"RX ← {line}", "rx")

    def _handle_config_line(self, line: str):
        parts = line[4:].split(",")
        if len(parts) != 8:
            self._add_log(f"سطر CFG غير مكتمل: {line}", "err")
            return
        addr, up, down, left, right, pulse, repeat, interval = [p.strip() for p in parts]
        try:
            pulse_i, repeat_i, interval_i = int(pulse), int(repeat), int(interval)
        except ValueError:
            self._add_log(f"قيم رقمية غير صالحة في CFG: {line}", "err")
            return

        self.config = {
            "address": addr.upper(),
            "bits": {
                "UP": up.upper(),
                "DOWN": down.upper(),
                "LEFT": left.upper(),
                "RIGHT": right.upper(),
            },
            "pulse": pulse_i,
            "repeat": repeat_i,
            "interval": interval_i,
        }
        self._has_config = True

        self.addr_edit.setText(self.config["address"])
        for direction in DIRECTIONS:
            self.bits_edits[direction].setText(self.config["bits"][direction])
        self.pulse_spin.setValue(pulse_i)
        self.repeat_spin.setValue(repeat_i)
        self.interval_spin.setValue(interval_i)

        self._validate_config_fields()
        self._update_frame_previews()
        self._sync_telemetry_summary()
        self._update_diff_badge()

    def _advance_apply_queue(self):
        if self._apply_queue:
            self._apply_queue.popleft()
        if self._apply_queue:
            self._send_command(self._apply_queue[0])
        elif self._refresh_after_done:
            self._refresh_after_done = False
            self._send_command("GET_CONFIG")

    # =============================================================== التحكم
    def _execute_move(self, direction: str):
        self._active_direction = direction
        self._active_started_at = time.monotonic()
        self._hold_timer.start()
        self.compass_pad.set_active_direction(direction)
        self._highlight_frame_card(direction)
        self.active_label.setText(f"{DIR_GLYPH[direction]}  {DIR_AR[direction]}")
        self.active_label.setStyleSheet(f"color:{PALETTE['gold_bright']}; font-family:{FONT_DISPLAY}; font-size:18px; font-weight:600;")
        bits = self.bits_edits[direction].text().strip().upper()
        self.waveform.set_params(self.pulse_spin.value(), self.repeat_spin.value(), self.interval_spin.value(), bits)
        self._set_mode_badge(f"MOVING · {direction}", "badge")
        self._send_command(f"MOVE:{direction}")

    def _update_hold_readout(self):
        if self._active_direction is not None and self._active_started_at is not None:
            elapsed = max(0.0, time.monotonic() - self._active_started_at)
            self.hold_timer_label.setText(f"{elapsed:04.1f} ث")

    def _press_direction(self, direction: str):
        if not self._connected or direction not in DIRECTIONS:
            return
        if self._playing:
            self.stop_playback(manual=True)
            self._add_log("تم إيقاف التشغيل التلقائي لإعطاء الأولوية للتحكم اليدوي.", "warn")
        if self._active_direction == direction:
            return
        if self._recording:
            now = time.monotonic()
            if self._record_last_release is not None:
                self._record_gap = max(0.0, now - self._record_last_release)
            self._record_press_time = now
        self._execute_move(direction)

    def _release_direction(self, direction: str):
        if self._active_direction != direction:
            return
        if self._recording and self._record_press_time is not None:
            now = time.monotonic()
            duration = max(0.1, now - self._record_press_time)
            self.steps.append({
                "dir": direction,
                "duration": round(duration, 1),
                "gap": round(self._record_gap, 1),
            })
            self._record_press_time = None
            self._record_gap = 0.0
            self._record_last_release = now
            self.refresh_steps_list()
            self._add_log(f"تعليم: سُجّلت حركة {DIR_AR[direction]} لمدة {duration:.1f} ث.", "ok")

        other = next((d for d in self._held_keys.values() if d != direction), None)
        if other is not None and not self._playing:
            self._active_direction = None
            self._press_direction(other)
            return
        self._stop_all(manual=True)

    def _stop_all(self, manual: bool = True):
        was_active = self._active_direction is not None
        self._active_direction = None
        self._active_started_at = None
        self._hold_timer.stop()
        self._held_keys.clear()
        self.compass_pad.set_active_direction(None)
        self._highlight_frame_card(None)
        self.active_label.setText("— سكون")
        self.active_label.setStyleSheet("")
        self.hold_timer_label.setText("00.0 ث")
        if self._connected:
            if self._recording:
                self._set_mode_badge("RECORDING", "badgeErr")
            elif self._playing:
                self._set_mode_badge("PLAYBACK", "badge")
            elif self._arduino_ready:
                self._set_mode_badge("READY", "badgeOk")
            else:
                self._set_mode_badge("LINKED", "badgeWarn")
        if self._connected and (manual or was_active):
            self._send_command("STOP")

    def _emergency_stop(self):
        if self._playing:
            self.stop_playback(manual=True)
        self._stop_all(manual=True)

    # ── أحداث لوحة المفاتيح والنافذة (مع أمان التوقف عند فقدان التركيز) ──────
    def keyPressEvent(self, event: QKeyEvent):
        if event.isAutoRepeat() or self._focus_is_editable():
            return super().keyPressEvent(event)
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Escape):
            if self._connected:
                self._emergency_stop()
            return
        if not self._connected:
            return super().keyPressEvent(event)
        direction = self._key_to_direction(event.key())
        if direction is None:
            return super().keyPressEvent(event)
        self._held_keys[event.key()] = direction
        self._press_direction(direction)

    def keyReleaseEvent(self, event: QKeyEvent):
        direction = self._held_keys.pop(event.key(), None)
        if direction is None:
            return super().keyReleaseEvent(event)
        if self._active_direction == direction:
            other = next(iter(self._held_keys.values()), None)
            if other is not None and not self._playing:
                self._active_direction = None
                self._press_direction(other)
            elif not self._playing:
                self._stop_all(manual=True)

    def changeEvent(self, event):
        # أمان: إيقاف الحركة الفورية عند الخروج من النافذة أثناء الضغط اليدوي
        if event.type() == QEvent.ActivationChange and not self.isActiveWindow():
            if self._connected and not self._playing and self._active_direction is not None:
                self._stop_all(manual=False)
                self._add_log("توقف أمان تلقائي بسبب مغادرة تركيز النافذة.", "warn")
        super().changeEvent(event)

    def eventFilter(self, obj, event):
        if obj is getattr(self, "cmd_input", None) and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key.Key_Up and self._cmd_history:
                self._cmd_history_idx = max(0, self._cmd_history_idx - 1)
                self.cmd_input.setText(self._cmd_history[self._cmd_history_idx])
                return True
            if event.key() == Qt.Key.Key_Down and self._cmd_history:
                self._cmd_history_idx = min(len(self._cmd_history), self._cmd_history_idx + 1)
                if self._cmd_history_idx < len(self._cmd_history):
                    self.cmd_input.setText(self._cmd_history[self._cmd_history_idx])
                else:
                    self.cmd_input.clear()
                return True
        return super().eventFilter(obj, event)

    @staticmethod
    def _key_to_direction(key: int):
        return {
            Qt.Key.Key_Up: "UP",
            Qt.Key.Key_W: "UP",
            Qt.Key.Key_Down: "DOWN",
            Qt.Key.Key_S: "DOWN",
            Qt.Key.Key_Left: "LEFT",
            Qt.Key.Key_A: "LEFT",
            Qt.Key.Key_Right: "RIGHT",
            Qt.Key.Key_D: "RIGHT",
        }.get(key)

    def _focus_is_editable(self) -> bool:
        return isinstance(QApplication.focusWidget(), (QLineEdit, QSpinBox, QDoubleSpinBox, QPlainTextEdit))

    # ======================================================= التسجيل (التعليم)
    def toggle_recording(self):
        if not self._connected:
            return
        if self._playing:
            self.stop_playback(manual=False)
        if self._recording:
            self._stop_recording()
        else:
            self._start_recording()

    def _start_recording(self):
        if self.steps and QMessageBox.question(
            self,
            "بدء تسجيل جديد",
            "سيبدأ تسجيل جديد ويستبدل الخطوات الحالية. هل تريد المتابعة؟",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self.steps = []
        self.refresh_steps_list()
        self._recording = True
        self._record_press_time = None
        self._record_last_release = None
        self._record_gap = 0.0

        self.record_btn.setText("■  إنهاء التسجيل")
        self.record_btn.setProperty("role", "recording")
        self._repolish(self.record_btn)
        self.compass_pad.set_recording_state(True)
        self.status_pill.set_state("recording", "جارٍ التسجيل")
        self._set_mode_badge("RECORDING", "badgeErr")
        self.play_status.setText("التعليم نشط — حرّك الكاميرا الآن وسيُحفظ كل اتجاه مع مدته والفجوة قبله")
        self._add_log("بدأ وضع التعليم (التسجيل).", "warn")

    def _stop_recording(self):
        if self._record_press_time is not None and self._active_direction is not None:
            self._release_direction(self._active_direction)
        self._recording = False
        self.record_btn.setText("●  بدء التسجيل")
        self.record_btn.setProperty("role", "record")
        self._repolish(self.record_btn)
        self.compass_pad.set_recording_state(False)
        if self._connected:
            if self._arduino_ready:
                self.status_pill.set_state("ready", "متصل وجاهز")
                self._set_mode_badge("READY", "badgeOk")
            else:
                self.status_pill.set_state("connecting", "جارٍ التهيئة…")
                self._set_mode_badge("LINKED", "badgeWarn")
        self.play_status.setText(f"اكتمل التسجيل ({len(self.steps)} خطوة) — جاهز للتشغيل أو الحفظ")
        self._add_log(f"انتهى التسجيل: {len(self.steps)} خطوة محفوظة في المسار.", "ok")

    # ======================================================= التشغيل التسلسلي
    def start_playback(self):
        if not self._connected:
            return
        if not self.steps:
            self._add_log("لا توجد خطوات للتشغيل. سجّل حركة أو اختر قالباً سريعاً.", "warn")
            QMessageBox.information(self, "المسار فارغ", "سجّل حركاتك أولاً أو اختر قالباً جاهزاً أو أضف خطوة يدوياً.")
            return
        if self._recording:
            self._stop_recording()
        self._playing = True
        self._play_index = 0
        self._play_phase = "hold"
        self._play_started_at = time.monotonic()
        self._play_total_sec = max(0.1, sequence_total_duration(self.steps, self.speed_spin.value()))
        self.play_progress.setValue(0)
        self.timeline.set_playback_state(True, 0.0)
        self._set_mode_badge("PLAYBACK", "badge")
        self._playhead_timer.start()
        self._add_log(f"بدء التشغيل التسلسلي: {len(self.steps)} خطوة بسرعة ×{self.speed_spin.value():.2f}.", "ok")
        self._run_current_step()

    def _update_playhead(self):
        if not self._playing:
            return
        elapsed = max(0.0, time.monotonic() - self._play_started_at)
        frac = min(1.0, elapsed / max(0.1, self._play_total_sec))
        self.play_progress.setValue(int(frac * 100))
        self.timeline.set_playback_state(True, frac)

    def _run_current_step(self):
        if not self._playing or not self._connected:
            return
        if self._play_index >= len(self.steps):
            self._stop_all(manual=False)
            if self.loop_check.isChecked():
                self._play_index = 0
                self._play_phase = "hold"  # إصلاح مهم: ضمان بدء الدورة الجديدة من طور الحركة
                self._play_started_at = time.monotonic()
                self._play_total_sec = max(0.1, sequence_total_duration(self.steps, self.speed_spin.value()))
                self.play_progress.setValue(0)
                self.timeline.set_playback_state(True, 0.0)
                self._add_log("إعادة الدورة تلقائياً…", "info")
                self._run_current_step()
                return
            self.stop_playback(manual=False, finished=True)
            return

        step = self.steps[self._play_index]
        speed = max(0.25, self.speed_spin.value())
        total = len(self.steps)

        self.steps_list.blockSignals(True)
        self.steps_list.setCurrentRow(self._play_index)
        self.steps_list.blockSignals(False)
        self.timeline.set_steps(self.steps, self._play_index)
        self.play_status.setText(f"تشغيل الخطوة {self._play_index + 1}/{total} — {DIR_GLYPH[step['dir']]} {DIR_AR[step['dir']]} ({step['duration']:.1f} ث)")

        if self._play_phase == "hold":
            if step["dir"] != "WAIT":
                self._execute_move(step["dir"])
            self._play_timer.start(int(step["duration"] * 1000 / speed))
        else:
            self._stop_all(manual=False)
            gap = step.get("gap", 0.0)
            if gap > 0.05:
                self._play_timer.start(int(gap * 1000 / speed))
            else:
                self._play_phase = "hold"
                self._run_current_step()

    def _on_play_timer(self):
        if not self._playing:
            return
        if self._play_phase == "hold":
            self._stop_all(manual=False)
            self._play_phase = "gap"
            self._play_index += 1
            self._run_current_step()
        else:
            self._play_phase = "hold"
            self._run_current_step()

    def stop_playback(self, manual: bool = True, finished: bool = False):
        if not self._playing and not finished:
            if manual and self._connected:
                self._stop_all(manual=True)
            return
        self._playing = False
        self._play_timer.stop()
        self._playhead_timer.stop()
        self._stop_all(manual=False)
        self._play_phase = "hold"
        self._play_index = 0
        self.timeline.set_playback_state(False, 0.0)
        if finished:
            self.play_progress.setValue(100)
            self.play_status.setText("اكتمل تشغيل المسار بنجاح")
            self._add_log("اكتمل التشغيل التسلسلي بنجاح.", "ok")
        elif manual:
            self.play_progress.setValue(0)
            self.play_status.setText("تم إيقاف التشغيل يدوياً")
            self._add_log("تم إيقاف التشغيل التسلسلي يدوياً.", "warn")

    # ======================================================= إدارة الخطوات
    def refresh_steps_list(self):
        current = self.steps_list.currentRow()
        self.steps_list.blockSignals(True)
        self.steps_list.clear()
        for i, step in enumerate(self.steps, 1):
            item = QListWidgetItem(f"{i:02d}    {step_label(step)}")
            item.setData(Qt.UserRole, dict(step))
            self.steps_list.addItem(item)
        if self.steps and 0 <= current < len(self.steps):
            self.steps_list.setCurrentRow(current)
            sel = current
        else:
            sel = -1
        self.steps_list.blockSignals(False)

        self.timeline.set_steps(self.steps, sel)
        self._update_steps_summary()
        if not self._playing and not self._recording:
            self.play_status.setText(
                f"{format_steps_count(len(self.steps))} جاهزة للتشغيل" if self.steps else "جاهز لتسجيل حركة جديدة أو تحميل مسار"
            )

    def _update_steps_summary(self):
        count = len(self.steps)
        eff = sequence_total_duration(self.steps, self.speed_spin.value())
        self.steps_summary_badge.setText(f"{format_steps_count(count)} · {eff:.1f} ث")

    def _on_step_selected(self, row: int):
        if 0 <= row < len(self.steps):
            self.step_duration_spin.blockSignals(True)
            self.step_duration_spin.setValue(self.steps[row]["duration"])
            self.step_duration_spin.blockSignals(False)
        self.timeline.set_steps(self.steps, row)

    def _apply_step_duration(self, value: float):
        row = self.steps_list.currentRow()
        if 0 <= row < len(self.steps):
            self.steps[row]["duration"] = round(float(value), 1)
            self.refresh_steps_list()
            self.steps_list.blockSignals(True)
            self.steps_list.setCurrentRow(row)
            self.steps_list.blockSignals(False)

    def _move_step(self, delta: int):
        row = self.steps_list.currentRow()
        target = row + delta
        if row < 0 or not (0 <= target < len(self.steps)):
            return
        self.steps[row], self.steps[target] = self.steps[target], self.steps[row]
        self.refresh_steps_list()
        self.steps_list.setCurrentRow(target)

    def _delete_step(self):
        row = self.steps_list.currentRow()
        if 0 <= row < len(self.steps):
            removed = self.steps.pop(row)
            self.refresh_steps_list()
            self._add_log(f"حُذفت الخطوة: {DIR_AR[removed['dir']]} ({removed['duration']:.1f} ث).", "warn")

    def clear_steps(self):
        if not self.steps:
            return
        if QMessageBox.question(
            self,
            "مسح المسار",
            "سيتم مسح جميع الخطوات الحالية من المسار. متابعة؟",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) == QMessageBox.Yes:
            self.steps = []
            self.refresh_steps_list()
            self.play_progress.setValue(0)
            self._add_log("تم مسح جميع خطوات المسار.", "warn")

    def add_step_manual(self):
        direction = self.add_dir_combo.currentData()
        duration = round(float(self.add_duration_spin.value()), 1)
        self.steps.append({"dir": direction, "duration": duration, "gap": 0.3})
        self.refresh_steps_list()
        self.steps_list.setCurrentRow(len(self.steps) - 1)
        self.steps_list.scrollToBottom()
        self._add_log(f"أُضيفت خطوة يدوية: {DIR_AR[direction]} ({duration:.1f} ث).", "ok")

    def load_preset(self, name: str):
        preset = PRESETS.get(name)
        if not preset:
            return
        if self.steps and QMessageBox.question(
            self,
            "تحميل قالب جاهز",
            f"سيتم استبدال الخطوات الحالية بقالب «{name}». متابعة؟",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self.steps = [dict(s) for s in preset]
        self.seq_name_edit.setText(name)
        self.refresh_steps_list()
        self._add_log(f"حُمّل القالب «{name}» ({len(self.steps)} خطوات).", "ok")

    # ======================================================= مكتبة المسارات
    def _load_library(self):
        try:
            if self._library_path.exists():
                data = json.loads(self._library_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._library = {
                        str(k): [self._clean_step(s) for s in v]
                        for k, v in data.items()
                        if isinstance(v, list)
                    }
        except (OSError, ValueError, TypeError):
            self._library = {}

    @staticmethod
    def _clean_step(step):
        if not isinstance(step, dict):
            return {"dir": "WAIT", "duration": 1.0, "gap": 0.0}
        direction = str(step.get("dir", "WAIT")).upper()
        if direction not in DIRECTIONS + ("WAIT",):
            direction = "WAIT"
        try:
            duration = min(300.0, max(0.1, float(step.get("duration", 1.0))))
            gap = min(60.0, max(0.0, float(step.get("gap", 0.0))))
        except (TypeError, ValueError):
            duration, gap = 1.0, 0.0
        return {"dir": direction, "duration": round(duration, 1), "gap": round(gap, 1)}

    def _save_library_file(self):
        try:
            self._library_path.write_text(
                json.dumps(self._library, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            self._add_log(f"فشل حفظ المكتبة: {exc}", "err")

    def _refresh_library_list(self):
        self.library_combo.clear()
        names = sorted(self._library.keys())
        if names:
            self.library_combo.addItems(names)
            self.library_combo.setEnabled(True)
        else:
            self.library_combo.addItem("المكتبة فارغة")
            self.library_combo.setEnabled(False)

    def save_current_to_library(self):
        if not self.steps:
            self._add_log("لا توجد خطوات لحفظها في المكتبة.", "warn")
            return
        name = self.seq_name_edit.text().strip() or f"مسار {len(self._library) + 1}"
        self._library[name] = [dict(s) for s in self.steps]
        self._save_library_file()
        self._refresh_library_list()
        idx = self.library_combo.findText(name)
        if idx >= 0:
            self.library_combo.setCurrentIndex(idx)
        self._add_log(f"حُفظ المسار «{name}» في المكتبة ({len(self.steps)} خطوات).", "ok")

    def load_from_library(self):
        name = self.library_combo.currentText()
        steps = self._library.get(name)
        if not steps:
            self._add_log("لا يوجد مسار محفوظ بهذا الاسم.", "warn")
            return
        self.steps = [dict(s) for s in steps]
        self.seq_name_edit.setText(name)
        self.refresh_steps_list()
        self._add_log(f"حُمّل المسار «{name}» ({len(self.steps)} خطوات).", "ok")

    def delete_from_library(self):
        name = self.library_combo.currentText()
        if name not in self._library:
            return
        if QMessageBox.question(
            self,
            "حذف مسار",
            f"حذف «{name}» نهائياً من المكتبة؟",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        del self._library[name]
        self._save_library_file()
        self._refresh_library_list()
        self._add_log(f"حُذف المسار «{name}» من المكتبة.", "warn")

    def export_sequence(self):
        if not self.steps:
            self._add_log("لا توجد خطوات لتصديرها.", "warn")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "تصدير المسار", str(APP_DIR / "sequence.json"), "JSON (*.json)"
        )
        if not path:
            return
        try:
            Path(path).write_text(
                json.dumps(self.steps, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            self._add_log(f"صُدّر المسار إلى: {path}", "ok")
        except OSError as exc:
            self._add_log(f"فشل التصدير: {exc}", "err")

    def import_sequence(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "استيراد مسار", str(APP_DIR), "JSON (*.json)"
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(data, dict) and "steps" in data:
                data = data["steps"]
            if not isinstance(data, list):
                raise ValueError("الملف لا يحتوي قائمة خطوات صالحة.")
            self.steps = [self._clean_step(s) for s in data]
            self.refresh_steps_list()
            self._add_log(f"استُوردت {len(self.steps)} خطوات من: {path}", "ok")
        except (OSError, ValueError) as exc:
            self._add_log(f"فشل الاستيراد: {exc}", "err")

    # ======================================================= إعدادات RF
    def _on_config_edited(self, _value=None):
        sender = self.sender()
        if isinstance(sender, QLineEdit):
            upper = sender.text().upper()
            if sender.text() != upper:
                pos = sender.cursorPosition()
                sender.setText(upper)
                sender.setCursorPosition(pos)
        self._validate_config_fields()
        self._update_frame_previews()
        self._sync_telemetry_summary()
        self._update_diff_badge()

    def _validate_config_fields(self) -> bool:
        addr_ok = valid_addr(self.addr_edit.text())
        self.addr_edit.setProperty("invalid", not addr_ok)
        self._repolish(self.addr_edit)

        all_ok = addr_ok
        for direction in DIRECTIONS:
            edit = self.bits_edits[direction]
            ok = valid_bits(edit.text())
            edit.setProperty("invalid", not ok)
            self._repolish(edit)
            all_ok = all_ok and ok

        if all_ok:
            self.config_error.setText("")
            self.config_valid_badge.setText("✓ القيم سليمة")
            self.config_valid_badge.setProperty("role", "badgeOk")
        else:
            self.config_error.setText("تحقق من الصيغة: العنوان يتكوّن من 8 خانات Hex (0-9, A-F)، وأكواد الاتجاهات 4 خانات من (0/1/F) فقط.")
            self.config_valid_badge.setText("✕ صيغة غير صالحة")
            self.config_valid_badge.setProperty("role", "badgeErr")
        self._repolish(self.config_valid_badge)
        return all_ok

    def _update_frame_previews(self):
        addr = self.addr_edit.text().strip().upper()
        addr_ok = valid_addr(addr)
        for direction in DIRECTIONS:
            bits = self.bits_edits[direction].text().strip().upper()
            bits_ok = valid_bits(bits)
            self.frame_addr_labels[direction].setText(addr if addr_ok else "INVALID")
            self.frame_bits_labels[direction].setText(bits if bits_ok else "----")
        active_bits = self.bits_edits[self._active_direction or "UP"].text().strip().upper()
        self.waveform.set_params(
            self.pulse_spin.value(),
            self.repeat_spin.value(),
            self.interval_spin.value(),
            active_bits,
        )

    def _highlight_frame_card(self, direction):
        for d, card in self.frame_cards.items():
            card.setProperty("active", d == direction)
            self._repolish(card)

    def _sync_telemetry_summary(self):
        addr = self.addr_edit.text().strip().upper() or "--------"
        self._tel_values["addr"].setText(addr)
        self._tel_values["pulse"].setText(f"{self.pulse_spin.value()} µs")
        self._tel_values["repeat"].setText(f"{self.repeat_spin.value()}×")
        self._tel_values["interval"].setText(f"{self.interval_spin.value()} ms")

    def _pending_config_commands(self) -> list:
        addr = self.addr_edit.text().strip().upper()
        bits = {d: self.bits_edits[d].text().strip().upper() for d in DIRECTIONS}
        pulse = self.pulse_spin.value()
        repeat = self.repeat_spin.value()
        interval = self.interval_spin.value()

        cmds = []
        if not self._has_config or addr != self.config["address"]:
            cmds.append(f"SET_ADDR:{addr}")
        for d in DIRECTIONS:
            if not self._has_config or bits[d] != self.config["bits"][d]:
                cmds.append(f"SET_{d}:{bits[d]}")
        if not self._has_config or pulse != self.config["pulse"]:
            cmds.append(f"SET_PULSE:{pulse}")
        if not self._has_config or repeat != self.config["repeat"]:
            cmds.append(f"SET_REPEAT:{repeat}")
        if not self._has_config or interval != self.config["interval"]:
            cmds.append(f"SET_INTERVAL:{interval}")
        return cmds

    def _update_diff_badge(self):
        if not self._has_config:
            self.unsaved_badge.setVisible(False)
            return
        n = len(self._pending_config_commands())
        if n > 0:
            self.unsaved_badge.setText(format_changes_count(n))
            self.unsaved_badge.setVisible(True)
        else:
            self.unsaved_badge.setVisible(False)

    def apply_config(self):
        if not self._connected:
            return
        if not self._validate_config_fields():
            QMessageBox.warning(self, "قيم غير صالحة", "راجع كود العنوان وأكواد الاتجاهات قبل التطبيق.")
            return
        commands = self._pending_config_commands()
        if not commands:
            self._add_log("لا توجد تغييرات — الإعدادات مطابقة تماماً لما في الأردوينو.", "info")
            return
        self._stop_all(manual=False)
        self._apply_queue = deque(commands)
        self._refresh_after_done = True
        self._add_log(f"جارٍ تطبيق {len(commands)} معلمات على الأردوينو…", "info")
        self._send_command(self._apply_queue[0])

    def reset_config(self):
        if not self._connected:
            return
        answer = QMessageBox.question(
            self,
            "استعادة ضبط المصنع",
            f"سيتم استرجاع الإعدادات الافتراضية:\n"
            f"العنوان: {DEFAULT_ADDR}  ·  Pulse: {DEFAULT_PULSE}µs  ·  Repeat: {DEFAULT_REPEAT}  ·  Interval: {DEFAULT_INTERVAL}ms\n\nهل أنت متأكد؟",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._stop_all(manual=False)
        self._apply_queue = deque(["RESET_CONFIG"])
        self._refresh_after_done = True
        self._send_command("RESET_CONFIG")

    # ======================================================= سجل الاتصال
    def _set_log_filter(self, kind: str):
        self._log_filter = kind
        self._render_log()

    def _entry_matches_filter(self, kind: str) -> bool:
        if self._log_filter == "all":
            return True
        if self._log_filter == "tx":
            return kind == "tx"
        if self._log_filter == "rx":
            return kind in ("rx", "cfg", "ok")
        if self._log_filter == "err":
            return kind in ("err", "warn")
        return True

    def _format_log_html(self, stamp: str, kind: str, text: str) -> str:
        colors = {
            "tx": PALETTE["gold_bright"],
            "rx": PALETTE["ink_secondary"],
            "ok": PALETTE["emerald"],
            "err": PALETTE["crimson_bright"],
            "warn": PALETTE["amber"],
            "cfg": "#B7A6F5",
            "info": PALETTE["ink_muted"],
        }
        color = colors.get(kind, PALETTE["ink_secondary"])
        weight = "600" if kind in ("ok", "err", "tx") else "400"
        # عزل اتجاه الفقرة يدوياً لمنع انعكاس الطابع الزمني في السطور العربية
        return (
            f'<div style="text-align:left;">'
            f'<span style="color:{PALETTE["ink_muted"]};">&#8206;[{stamp}]&nbsp;&nbsp;</span>'
            f'<span style="color:{color}; font-weight:{weight};">&#8206;{html.escape(text)}</span>'
            f'</div>'
        )

    def _render_log(self):
        self.log_edit.clear()
        for stamp, kind, text in self._log_entries:
            if self._entry_matches_filter(kind):
                self.log_edit.appendHtml(self._format_log_html(stamp, kind, text))

    def _add_log(self, text: str, kind: str = "rx"):
        stamp = datetime.now().strftime("%H:%M:%S")
        self._log_entries.append((stamp, kind, text))
        if len(self._log_entries) > 2000:
            self._log_entries.pop(0)
        if self._entry_matches_filter(kind):
            self.log_edit.appendHtml(self._format_log_html(stamp, kind, text))

        dot_colors = {
            "ok": PALETTE["emerald"],
            "err": PALETTE["crimson_bright"],
            "warn": PALETTE["amber"],
            "tx": PALETTE["gold_bright"],
        }
        self.mini_log_dot.setStyleSheet(f"color:{dot_colors.get(kind, PALETTE['ink_muted'])}; font-size:10px;")
        short = text if len(text) <= 95 else text[:92] + "…"
        self.mini_log_label.setText(f"[{stamp}]  {short}")

    def _copy_log(self):
        lines = [f"[{s}] {t}" for s, k, t in self._log_entries if self._entry_matches_filter(k)]
        QApplication.clipboard().setText("\n".join(lines))
        self._add_log("تم نسخ السجل إلى الحافظة.", "info")

    def _clear_log(self):
        self._log_entries.clear()
        self.log_edit.clear()
        self.mini_log_label.setText("تم مسح السجل")

    # ======================================================= أدوات مساعدة
    @staticmethod
    def _repolish(widget):
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def closeEvent(self, event):
        if self._connected:
            self.disconnect_serial(silent=True)
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("PTZ RF STUDIO")
    app.setLayoutDirection(Qt.RightToLeft)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)

    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
