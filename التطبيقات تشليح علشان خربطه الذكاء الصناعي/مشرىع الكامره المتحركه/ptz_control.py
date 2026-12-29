# -*- coding: utf-8 -*-
"""
PTZ RF Control - واجهة تحكم Python لأردوينو يتحكم بكاميرا PTZ عبر RF (RCSwitch)

التشغيل:
    pip install PySide6 pyserial
    python ptz_control.py

المزايا:
- تحكم مباشر بالكاميرا (ضغط مستمر) من اللوحة أو الأسهم / WASD
- تعليم الحركات: سجّل حركاتك بنفسك ثم شغّلها تلقائياً بشكل تسلسلي
- مكتبة تسلسلات محفوظة في ملف JSON + حركات دورية جاهزة
- إعدادات RF تُحفظ في EEPROM الأردوينو
"""

import html
import json
import re
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import serial
from serial.tools import list_ports

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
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
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

BAUD_RATE = 115200
DIRECTIONS = ("UP", "DOWN", "LEFT", "RIGHT")
DIR_AR = {"UP": "▲ أعلى", "DOWN": "▼ أسفل", "LEFT": "◀ يسار", "RIGHT": "▶ يمين"}
DEFAULT_ADDR = "01F00FFF"
DEFAULT_BITS = {"UP": "1000", "DOWN": "0100", "LEFT": "0010", "RIGHT": "0001"}
APP_DIR = Path(__file__).resolve().parent
LIBRARY_PATH = APP_DIR / "sequences.json"

ADDR_RE = re.compile(r"^[0-9A-F]{8}$")
BITS_RE = re.compile(r"^[01F]{4}$")

STYLESHEET = """
QWidget { background-color:#0d1420; color:#d7e6f5; font-family:"Segoe UI",Tahoma,sans-serif; font-size:14px; }
QMainWindow { background-color:#0d1420; }
QFrame[class="card"] { background-color:#16213a; border:1px solid #26395e; border-radius:12px; }
QLabel[class="title"] { font-size:20px; font-weight:bold; color:#7ee7ff; }
QLabel[class="hint"] { color:#8fa6c2; font-size:12px; }
QLabel[class="mono"] { font-family:"Consolas",monospace; color:#9fd8ff; }
QLabel[class="section"] { font-size:15px; font-weight:bold; color:#7ee7ff; }
QPushButton {
    background-color:#1d2d4d; border:1px solid #33507f; border-radius:9px;
    padding:7px 12px; font-weight:bold; min-height:34px;
}
QPushButton:hover { background-color:#27406b; border-color:#4da3ff; }
QPushButton:pressed { background-color:#123a5e; }
QPushButton:disabled { color:#5d718c; background-color:#131f33; border-color:#22354f; }
QPushButton[class="primary"] { background-color:#0b6e8a; border-color:#17b6dd; color:#fff; }
QPushButton[class="primary"]:hover { background-color:#0d87a8; }
QPushButton[class="danger"] { background-color:#8a1420; border-color:#e63946; color:#fff; font-size:16px; border-radius:14px; }
QPushButton[class="danger"]:hover { background-color:#b01c2c; }
QPushButton[class="record"] { background-color:#8a1420; border-color:#e63946; color:#fff; }
QPushButton[class="dirbtn"] { font-size:21px; border-radius:14px; background-color:#1b2c4e; }
QPushButton[class="dirbtn"][active="true"] { background-color:#0e9bc4; border:2px solid #8ff2ff; color:#fff; }
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox, QListWidget {
    background-color:#0b1220; border:1px solid #33507f; border-radius:8px; padding:6px 8px;
    selection-background-color:#0e9bc4; min-height:30px;
}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color:#17b6dd; }
QLineEdit[invalid="true"] { border:2px solid #e63946; }
QListWidget::item:selected { background-color:#0e9bc4; color:#fff; }
QCheckBox { spacing:6px; }
QProgressBar { background-color:#0b1220; border:1px solid #33507f; border-radius:8px; height:18px; text-align:center; }
QProgressBar::chunk { background-color:#0e9bc4; border-radius:7px; }
QPlainTextEdit {
    background-color:#080d17; border:1px solid #26395e; border-radius:10px;
    font-family:"Consolas",monospace; font-size:12px; padding:6px;
}
QMessageBox { background-color:#16213a; }
"""


def valid_addr(text: str) -> bool:
    return bool(ADDR_RE.match(text.strip().upper()))


def valid_bits(text: str) -> bool:
    return bool(BITS_RE.match(text.strip().upper()))


def step_label(step: dict) -> str:
    if step["dir"] == "WAIT":
        main = f"انتظار {step['duration']:.1f} ث"
    else:
        main = f"{DIR_AR[step['dir']]} لمدة {step['duration']:.1f} ث"
    gap = step.get("gap", 0.0)
    return f"{main}" + (f"  ← فجوة {gap:.1f} ث قبلها" if gap >= 0.1 else "")


# حركات دورية جاهزة — تُحمّل في قائمة الخطوات قابلة للتعديل قبل التشغيل
PRESETS = {
    "مسح أفقي": [
        {"dir": "RIGHT", "duration": 2.0, "gap": 0.3},
        {"dir": "LEFT", "duration": 4.0, "gap": 0.3},
        {"dir": "RIGHT", "duration": 2.0, "gap": 0.3},
    ],
    "كنس عمودي": [
        {"dir": "UP", "duration": 1.5, "gap": 0.3},
        {"dir": "DOWN", "duration": 3.0, "gap": 0.3},
        {"dir": "UP", "duration": 1.5, "gap": 0.3},
    ],
    "بحث دائري": [
        {"dir": "UP", "duration": 1.2, "gap": 0.2},
        {"dir": "RIGHT", "duration": 1.2, "gap": 0.2},
        {"dir": "DOWN", "duration": 1.2, "gap": 0.2},
        {"dir": "LEFT", "duration": 1.2, "gap": 0.2},
    ],
}


class SerialReader(QThread):
    """يقرأ سطور السيريال في خيط منفصل حتى لا تتجمد الواجهة."""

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


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PTZ RF — لوحة التحكم بالأردوينو")
        self.resize(1260, 1000)
        self.setMinimumSize(1120, 940)

        # --- حالة الاتصال ---
        self._ser = None
        self._reader = None
        self._stop_event = threading.Event()
        self._write_lock = threading.Lock()
        self._connected = False

        # --- آخر إعدادات معروفة من الأردوينو ---
        self.config = {
            "address": DEFAULT_ADDR,
            "bits": dict(DEFAULT_BITS),
            "pulse": 350,
            "repeat": 2,
            "interval": 25,
        }
        self._has_config = False

        # --- التحكم المباشر ---
        self._active_direction = None
        self._held_keys = {}
        self._apply_queue = deque()
        self._refresh_after_done = False

        # --- وضع التعلم/التسجيل ---
        self._recording = False
        self._record_press_time = None   # زمن بداية الضغطة الحالية
        self._record_last_release = None  # زمن نهاية آخر خطوة (لحساب الفجوات)
        self._record_gap = 0.0

        # --- التشغيل التسلسلي التلقائي ---
        self.steps = []  # [{dir, duration, gap}]
        self._playing = False
        self._play_index = 0
        self._play_phase = "hold"  # hold ثم gap
        self._play_timer = QTimer(self)
        self._play_timer.setSingleShot(True)
        self._play_timer.timeout.connect(self._on_play_timer)

        self._library = {}  # الاسم -> الخطوات، تُحفظ في sequences.json
        self._load_library()

        self._build_ui()
        self.refresh_ports()
        self._refresh_library_list()
        self.refresh_steps_list()
        self._set_connected_ui(False)
        self._add_log("الواجهة جاهزة. اختر منفذ COM ثم اضغط «اتصال».", "info")
        self._add_log("التحكم الفوري: ضغط مستمر على اتجاه أو الأسهم/WASD — الإفلات يوقف الحركة.", "info")
        self._add_log("للتعليم: اضغط «بدء التسجيل» ثم حرّك الكاميرا بنفسك، وسيتعلمها الجهاز ويعيد تشغيلها.", "info")

    # ================================================================== UI
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)

        root.addWidget(self._build_header())

        middle = QHBoxLayout()
        middle.setSpacing(12)
        middle.addWidget(self._build_ptz_panel())            # عرض ثابت متناسق
        middle.addWidget(self._build_sequence_panel(), stretch=1)
        root.addLayout(middle, stretch=1)

        root.addWidget(self._build_config_panel())
        root.addWidget(self._build_log_panel())

    def _card(self) -> QFrame:
        card = QFrame()
        card.setProperty("class", "card")
        return card

    @staticmethod
    def _section(text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("class", "section")
        return label

    @staticmethod
    def _hint(text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("class", "hint")
        label.setWordWrap(True)
        return label

    def _build_header(self) -> QFrame:
        card = self._card()
        layout = QHBoxLayout(card)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(10)

        title = QLabel("PTZ RF — التحكم بالكاميرا")
        title.setProperty("class", "title")
        layout.addWidget(title)
        layout.addSpacing(8)
        layout.addWidget(QLabel("المنفذ:"))

        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(220)
        self.port_combo.setFocusPolicy(Qt.NoFocus)
        layout.addWidget(self.port_combo)

        self.refresh_ports_btn = QPushButton("تحديث")
        self.refresh_ports_btn.setFocusPolicy(Qt.NoFocus)
        self.refresh_ports_btn.clicked.connect(self.refresh_ports)
        layout.addWidget(self.refresh_ports_btn)

        self.connect_btn = QPushButton("اتصال")
        self.connect_btn.setProperty("class", "primary")
        self.connect_btn.setFocusPolicy(Qt.NoFocus)
        self.connect_btn.clicked.connect(self.toggle_connection)
        layout.addWidget(self.connect_btn)

        self.ping_btn = QPushButton("PING")
        self.ping_btn.setFocusPolicy(Qt.NoFocus)
        self.ping_btn.clicked.connect(lambda: self._send_command("PING"))
        layout.addWidget(self.ping_btn)

        layout.addStretch(1)

        self.status_lamp = QLabel(" ● غير متصل ")
        layout.addWidget(self.status_lamp)
        self.active_label = QLabel("ACTIVE: —")
        self.active_label.setProperty("class", "mono")
        layout.addWidget(self.active_label)
        return card

    def _dir_btn(self, text: str, direction: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setProperty("class", "dirbtn")
        btn.setProperty("active", False)
        btn.setFocusPolicy(Qt.NoFocus)
        btn.setFixedSize(88, 60)
        btn.pressed.connect(lambda d=direction: self._press_direction(d))
        btn.released.connect(lambda d=direction: self._release_direction(d))
        return btn

    def _build_ptz_panel(self) -> QFrame:
        card = self._card()
        card.setFixedWidth(330)
        card.setMinimumHeight(360)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        layout.addWidget(self._section("لوحة توجيه PTZ"))
        layout.addWidget(self._hint("اضغط مع الاستمرار على أي اتجاه للحركة، وأفلت للإيقاف. الأسهم وWASD تعمل أيضاً."))

        up = self._dir_btn("▲", "UP")
        down = self._dir_btn("▼", "DOWN")
        left = self._dir_btn("◀", "LEFT")
        right = self._dir_btn("▶", "RIGHT")
        self.dir_buttons = {"UP": up, "DOWN": down, "LEFT": left, "RIGHT": right}

        stop_btn = QPushButton("STOP")
        stop_btn.setProperty("class", "danger")
        stop_btn.setFocusPolicy(Qt.NoFocus)
        stop_btn.setFixedSize(88, 60)
        stop_btn.clicked.connect(lambda: self._emergency_stop())

        grid = QGridLayout()
        grid.setSpacing(10)
        grid.setAlignment(Qt.AlignCenter)
        grid.addWidget(up, 0, 1)
        grid.addWidget(left, 1, 0)
        grid.addWidget(stop_btn, 1, 1)
        grid.addWidget(right, 1, 2)
        grid.addWidget(down, 2, 1)
        layout.addLayout(grid)

        layout.addWidget(self._hint("زر STOP الأوسط يوقف أي حركة أو تشغيل فوراً."))
        layout.addStretch(1)
        return card

    def _build_sequence_panel(self) -> QFrame:
        card = self._card()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(6, 6, 6, 6)

        # محتوى التسلسل داخل منطقة تمرير حتى لا يتداخل أي عنصر مهما صغرت النافذة
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{background:transparent;}")
        inner = QWidget()
        scroll.setWidget(inner)
        card_layout.addWidget(scroll)

        layout = QVBoxLayout(inner)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(10)

        layout.addWidget(self._section("تعليم الحركات وتشغيلها التلقائي"))
        layout.addWidget(self._hint(
            "علّم الجهاز بنفسك: اضغط «بدء التسجيل» ثم حرّك الكاميرا من اللوحة أو الأسهم — "
            "سيُحفظ كل اتجاه مع مدة ضغطته والفجوة قبله. عدّل الخطوات إن شئت ثم اضغط «تشغيل»."
        ))

        # صف التسجيل والتشغيل
        ctrl = QHBoxLayout()
        ctrl.setSpacing(8)
        self.record_btn = QPushButton("● بدء التسجيل (تعليم)")
        self.record_btn.setFocusPolicy(Qt.NoFocus)
        self.record_btn.setMinimumWidth(190)
        self.record_btn.clicked.connect(self.toggle_recording)
        ctrl.addWidget(self.record_btn)

        self.play_btn = QPushButton("▶ تشغيل التسلسل")
        self.play_btn.setProperty("class", "primary")
        self.play_btn.setFocusPolicy(Qt.NoFocus)
        self.play_btn.clicked.connect(self.start_playback)
        ctrl.addWidget(self.play_btn)

        self.stop_play_btn = QPushButton("■ إيقاف التشغيل")
        self.stop_play_btn.setFocusPolicy(Qt.NoFocus)
        self.stop_play_btn.clicked.connect(lambda: self.stop_playback(manual=True))
        ctrl.addWidget(self.stop_play_btn)
        layout.addLayout(ctrl)

        # صف خيارات التشغيل + التقدم
        opts = QHBoxLayout()
        opts.setSpacing(10)
        self.loop_check = QCheckBox("تكرار مستمر (دورية)")
        self.loop_check.setFocusPolicy(Qt.NoFocus)
        opts.addWidget(self.loop_check)
        opts.addWidget(QLabel("سرعة التشغيل ×:"))
        self.speed_spin = QDoubleSpinBox()
        self.speed_spin.setRange(1, 4)
        self.speed_spin.setDecimals(1)
        self.speed_spin.setSingleStep(0.25)
        self.speed_spin.setValue(1.0)
        self.speed_spin.setSuffix("×")
        self.speed_spin.setMinimumWidth(84)
        opts.addWidget(self.speed_spin)

        self.play_status = QLabel("الحالة: لا يوجد تشغيل")
        self.play_status.setProperty("class", "mono")
        opts.addWidget(self.play_status, stretch=1)
        layout.addLayout(opts)

        self.play_progress = QProgressBar()
        self.play_progress.setRange(0, 100)
        self.play_progress.setValue(0)
        self.play_progress.setFormat("%p%")
        layout.addWidget(self.play_progress)

        # قائمة الخطوات
        steps_head = QHBoxLayout()
        steps_head.addWidget(QLabel("خطوات التسلسل:"))
        steps_head.addStretch(1)
        self.steps_count_label = QLabel("0 خطوة")
        self.steps_count_label.setProperty("class", "hint")
        steps_head.addWidget(self.steps_count_label)
        layout.addLayout(steps_head)

        self.steps_list = QListWidget()
        self.steps_list.setFixedHeight(132)
        self.steps_list.currentRowChanged.connect(self._on_step_selected)
        layout.addWidget(self.steps_list)

        # تحرير الخطوة المحددة + ترتيبها
        edit_row = QHBoxLayout()
        edit_row.setSpacing(8)
        edit_row.addWidget(QLabel("مدة الخطوة المحددة (ث):"))
        self.step_duration_spin = QDoubleSpinBox()
        self.step_duration_spin.setRange(1, 300)
        self.step_duration_spin.setDecimals(1)
        self.step_duration_spin.setSingleStep(0.1)
        self.step_duration_spin.setValue(1.0)
        self.step_duration_spin.setMinimumWidth(84)
        self.step_duration_spin.valueChanged.connect(self._apply_step_duration)
        edit_row.addWidget(self.step_duration_spin)

        for text, slot in (
            ("▲ تقديم", lambda: self._move_step(-1)),
            ("▼ تأخير", lambda: self._move_step(1)),
            ("حذف الخطوة", self._delete_step),
            ("مسح الكل", self.clear_steps),
        ):
            btn = QPushButton(text)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(slot)
            edit_row.addWidget(btn)
        layout.addLayout(edit_row)

        # إضافة خطوة يدوياً (بديل دقيق للتسجيل)
        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        add_row.addWidget(QLabel("إضافة يدوية:"))
        self.add_dir_combo = QComboBox()
        self.add_dir_combo.setFocusPolicy(Qt.NoFocus)
        for d in DIRECTIONS:
            self.add_dir_combo.addItem(DIR_AR[d], d)
        self.add_dir_combo.addItem("انتظار (بدون حركة)", "WAIT")
        add_row.addWidget(self.add_dir_combo)
        add_row.addWidget(QLabel("المدة (ث):"))
        self.add_duration_spin = QDoubleSpinBox()
        self.add_duration_spin.setRange(1, 300)
        self.add_duration_spin.setDecimals(1)
        self.add_duration_spin.setSingleStep(0.1)
        self.add_duration_spin.setValue(1.0)
        self.add_duration_spin.setMinimumWidth(80)
        add_row.addWidget(self.add_duration_spin)
        add_btn = QPushButton("إضافة خطوة")
        add_btn.setFocusPolicy(Qt.NoFocus)
        add_btn.clicked.connect(self.add_step_manual)
        add_row.addWidget(add_btn)
        layout.addLayout(add_row)

        # حركات دورية جاهزة
        presets_row = QHBoxLayout()
        presets_row.setSpacing(8)
        presets_row.addWidget(QLabel("حركات جاهزة:"))
        self.preset_combo = QComboBox()
        self.preset_combo.setFocusPolicy(Qt.NoFocus)
        self.preset_combo.addItems(list(PRESETS.keys()))
        presets_row.addWidget(self.preset_combo)
        load_preset_btn = QPushButton("تحميل الحركة")
        load_preset_btn.setFocusPolicy(Qt.NoFocus)
        load_preset_btn.clicked.connect(self.load_preset)
        presets_row.addWidget(load_preset_btn)
        layout.addLayout(presets_row)

        # مكتبة التسلسلات المحفوظة
        layout.addWidget(self._section("مكتبة التسلسلات المحفوظة"))
        lib_row = QHBoxLayout()
        lib_row.setSpacing(8)
        lib_row.addWidget(QLabel("اسم التسلسل:"))
        self.seq_name_edit = QLineEdit()
        self.seq_name_edit.setPlaceholderText("مثال: جولة مراقبة ليلية")
        lib_row.addWidget(self.seq_name_edit, stretch=1)
        save_btn = QPushButton("حفظ في المكتبة")
        save_btn.setProperty("class", "primary")
        save_btn.setFocusPolicy(Qt.NoFocus)
        save_btn.clicked.connect(self.save_current_to_library)
        lib_row.addWidget(save_btn)
        layout.addLayout(lib_row)

        lib_row2 = QHBoxLayout()
        lib_row2.setSpacing(8)
        self.library_combo = QComboBox()
        self.library_combo.setFocusPolicy(Qt.NoFocus)
        lib_row2.addWidget(self.library_combo, stretch=1)
        for text, slot in (
            ("تحميل", self.load_from_library),
            ("حذف من المكتبة", self.delete_from_library),
            ("تصدير JSON", self.export_sequence),
            ("استيراد JSON", self.import_sequence),
        ):
            btn = QPushButton(text)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(slot)
            lib_row2.addWidget(btn)
        layout.addLayout(lib_row2)

        return card

    def _build_config_panel(self) -> QFrame:
        card = self._card()
        outer = QVBoxLayout(card)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)
        layout = QHBoxLayout()
        layout.setSpacing(26)
        outer.addLayout(layout)

        # المجموعة 1: العنوان + الأكواد
        group1 = QVBoxLayout()
        group1.setSpacing(8)
        group1.addWidget(self._section("أكواد RF"))
        addr_row = QHBoxLayout()
        addr_row.addWidget(QLabel("كود العنوان (8 Hex):"))
        self.addr_edit = QLineEdit(DEFAULT_ADDR)
        self.addr_edit.setMaxLength(8)
        self.addr_edit.setFont(QFont("Consolas", 12))
        self.addr_edit.setMinimumWidth(150)
        self.addr_edit.textChanged.connect(self._on_config_edited)
        addr_row.addWidget(self.addr_edit, stretch=1)
        group1.addLayout(addr_row)

        self.bits_edits = {}
        for direction in DIRECTIONS:
            row = QHBoxLayout()
            row.addWidget(QLabel(f"كود {DIR_AR[direction]} (4 × 0/1/F):"))
            edit = QLineEdit(DEFAULT_BITS[direction])
            edit.setMaxLength(4)
            edit.setFont(QFont("Consolas", 12))
            edit.setMinimumWidth(150)
            edit.textChanged.connect(self._on_config_edited)
            row.addWidget(edit, stretch=1)
            group1.addLayout(row)
            self.bits_edits[direction] = edit
        layout.addLayout(group1, stretch=2)

        # المجموعة 2: إعدادات الإرسال
        group2 = QVBoxLayout()
        group2.setSpacing(8)
        group2.addWidget(self._section("إعدادات الإرسال"))
        self.pulse_spin, pulse_slider = self._make_slider_row(group2, "Pulse ‏(100–1000):", 100, 1000)
        self.repeat_spin, repeat_slider = self._make_slider_row(group2, "Repeat ‏(1–10):", 1, 10)
        self.interval_spin, interval_slider = self._make_slider_row(group2, "Interval ‏(10–100ms):", 10, 100)
        self.pulse_spin.setValue(350)
        self.repeat_spin.setValue(2)
        self.interval_spin.setValue(25)
        for spin, slider in ((self.pulse_spin, pulse_slider), (self.repeat_spin, repeat_slider), (self.interval_spin, interval_slider)):
            spin.valueChanged.connect(slider.setValue)
            slider.valueChanged.connect(spin.setValue)
        self.config_error = QLabel("")
        self.config_error.setStyleSheet("color:#ff8fa3;")
        self.config_error.setWordWrap(True)
        group2.addWidget(self.config_error)
        layout.addLayout(group2, stretch=2)

        # المجموعة 3: أزرار الإعدادات
        group3 = QVBoxLayout()
        group3.setSpacing(8)
        group3.addWidget(self._section("إجراءات"))
        self.apply_btn = QPushButton("تطبيق الإعدادات")
        self.apply_btn.setProperty("class", "primary")
        self.apply_btn.setFocusPolicy(Qt.NoFocus)
        self.apply_btn.clicked.connect(self.apply_config)
        group3.addWidget(self.apply_btn)

        self.get_config_btn = QPushButton("قراءة من الأردوينو")
        self.get_config_btn.setFocusPolicy(Qt.NoFocus)
        self.get_config_btn.clicked.connect(lambda: self._send_command("GET_CONFIG"))
        group3.addWidget(self.get_config_btn)

        self.reset_btn = QPushButton("إعادة الافتراضي")
        self.reset_btn.setFocusPolicy(Qt.NoFocus)
        self.reset_btn.clicked.connect(self.reset_config)
        group3.addWidget(self.reset_btn)
        group3.addWidget(self._hint("«تطبيق» يرسل فقط ما تغيّر مقارنة بما هو في الأردوينو."))
        group3.addStretch(1)
        layout.addLayout(group3, stretch=1)

        # شريط معاينة إطار RF الكامل لكل اتجاه (نُقل من لوحة PTZ لتخفيف الازدحام)
        frame_row = QHBoxLayout()
        frame_row.setSpacing(14)
        frame_row.addWidget(self._section("إطار RF:"))
        self.frame_labels = {}
        for direction in DIRECTIONS:
            cell = QHBoxLayout()
            cell.addWidget(QLabel(DIR_AR[direction] + ":"))
            value = QLabel("—")
            value.setProperty("class", "mono")
            cell.addWidget(value)
            frame_row.addLayout(cell)
            frame_row.addSpacing(6)
            self.frame_labels[direction] = value
        outer.addLayout(frame_row)
        return card

    def _make_slider_row(self, parent_layout, label_text, low, high):
        from PySide6.QtWidgets import QSlider

        row = QHBoxLayout()
        row.addWidget(QLabel(label_text))
        slider = QSlider(Qt.Horizontal)
        slider.setRange(low, high)
        slider.setFocusPolicy(Qt.NoFocus)
        spin = QSpinBox()
        spin.setRange(low, high)
        spin.setMinimumWidth(84)
        row.addWidget(slider, stretch=1)
        row.addWidget(spin)
        parent_layout.addLayout(row)
        return spin, slider

    def _build_log_panel(self) -> QFrame:
        card = self._card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 10, 16, 12)
        layout.setSpacing(8)

        head = QHBoxLayout()
        head.addWidget(self._section("سجل الاتصال (Serial Monitor)"))
        head.addStretch(1)
        clear_btn = QPushButton("مسح السجل")
        clear_btn.setFocusPolicy(Qt.NoFocus)
        clear_btn.clicked.connect(lambda: self.log_edit.clear())
        head.addWidget(clear_btn)
        layout.addLayout(head)

        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(2000)
        self.log_edit.setFixedHeight(150)
        layout.addWidget(self.log_edit)
        return card

    # ------------------------------------------------------------- الاتصال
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
                label += f" — {desc}"
            self.port_combo.addItem(label, p.device)
        if current:
            idx = self.port_combo.findData(current)
            if idx >= 0:
                self.port_combo.setCurrentIndex(idx)
        if not ports:
            self.port_combo.addItem("— لا توجد منافذ —", None)

    def toggle_connection(self):
        if self._connected:
            self.disconnect_serial()
        else:
            self.connect_serial()

    def connect_serial(self):
        port = self.port_combo.currentData()
        if not port:
            self._add_log("لا يوجد منفذ مختار. وصّل الأردوينو ثم حدّث المنافذ.", "err")
            return
        try:
            self._ser = serial.Serial(port, BAUD_RATE, timeout=0.2)
        except serial.SerialException as exc:
            self._add_log(f"فشل فتح {port}: {exc}", "err")
            self._ser = None
            return

        self._stop_event.clear()
        self._reader = SerialReader(self._ser, self._stop_event)
        self._reader.line_received.connect(self._handle_line)
        self._reader.read_error.connect(self._on_read_error)
        self._reader.start()

        self._connected = True
        self._set_connected_ui(True)
        self._add_log(f"تم الاتصال على {port} بسرعة {BAUD_RATE}.", "ok")
        self._add_log("بانتظار PTZ_UNO_READY من الأردوينو…", "info")

    def disconnect_serial(self, silent=False):
        # أمان أولاً: أوقف التسجيل/التشغيل وأي حركة قبل الإغلاق
        self.stop_playback(manual=False)
        if self._recording:
            self.toggle_recording()
        if self._ser is not None and self._connected:
            self._stop_all(manual=False)
        self._connected = False
        self._active_direction = None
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
            self._add_log("تم قطع الاتصال.", "warn")

    def _on_read_error(self, message):
        self._add_log(f"خطأ في القراءة: {message}", "err")
        if self._connected:
            self.disconnect_serial(silent=True)
            self._add_log("انقطع الاتصال بالأردوينو.", "err")

    def _set_connected_ui(self, connected: bool):
        self.connect_btn.setText("قطع الاتصال" if connected else "اتصال")
        self.port_combo.setEnabled(not connected)
        self.refresh_ports_btn.setEnabled(not connected)
        self.ping_btn.setEnabled(connected)
        self.apply_btn.setEnabled(connected)
        self.get_config_btn.setEnabled(connected)
        self.reset_btn.setEnabled(connected)
        self.record_btn.setEnabled(connected)
        self.play_btn.setEnabled(connected)
        self.stop_play_btn.setEnabled(connected)
        for btn in self.dir_buttons.values():
            btn.setEnabled(connected)
        if connected:
            self.status_lamp.setText(" ● متصل ")
            self.status_lamp.setStyleSheet(
                "background-color:#0d2b23;color:#5eead4;border:1px solid #1f7a5c;"
                "border-radius:10px;padding:6px 14px;font-weight:bold;"
            )
        else:
            self.status_lamp.setText(" ● غير متصل ")
            self.status_lamp.setStyleSheet(
                "background-color:#3a1220;color:#ff8fa3;border:1px solid #7a2333;"
                "border-radius:10px;padding:6px 14px;font-weight:bold;"
            )
            self.active_label.setText("ACTIVE: —")
            self._mark_active_button(None)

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
        self._add_log(f"← {cmd}", "tx")
        return True

    # ------------------------------------------------------- استقبال الردود
    def _handle_line(self, line: str):
        line = line.strip()
        if not line:
            return
        if line == "PTZ_UNO_READY":
            self._add_log("← PTZ_UNO_READY (الأردوينو جاهز)", "ok")
            self.status_lamp.setText(" ● الأردوينو جاهز ")
            self._send_command("GET_CONFIG")
        elif line == "PONG":
            self._add_log("← PONG", "ok")
        elif line.startswith("CFG:"):
            self._add_log(f"← {line}", "cfg")
            self._handle_config_line(line)
        elif line.startswith("OK:"):
            self._add_log(f"← {line}", "ok")
            self._advance_apply_queue()
        elif line.startswith("ERR:"):
            self._add_log(f"← {line}", "err")
            self._advance_apply_queue()
        else:
            self._add_log(f"← {line}", "rx")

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
            "bits": {"UP": up.upper(), "DOWN": down.upper(), "LEFT": left.upper(), "RIGHT": right.upper()},
            "pulse": pulse_i, "repeat": repeat_i, "interval": interval_i,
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

    def _advance_apply_queue(self):
        if self._apply_queue:
            self._apply_queue.popleft()
        if self._apply_queue:
            self._send_command(self._apply_queue[0])
        elif self._refresh_after_done:
            self._refresh_after_done = False
            self._send_command("GET_CONFIG")

    # ------------------------------------------------------------ التحكم
    def _execute_move(self, direction: str):
        """تنفيذ حركة فعلياً (يُستخدم في اليدوي والتسلسلي معاً)."""
        self._active_direction = direction
        self._mark_active_button(direction)
        self.active_label.setText(f"ACTIVE: {direction}")
        self._send_command(f"MOVE:{direction}")

    def _press_direction(self, direction: str):
        if not self._connected or direction not in DIRECTIONS:
            return
        if self._playing:
            # التحكم اليدوي يوقف التشغيل التلقائي فوراً (أولوية الأمان)
            self.stop_playback(manual=True)
            self._add_log("تم إيقاف التشغيل التلقائي بالتحكم اليدوي.", "warn")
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
            self.steps.append({"dir": direction, "duration": round(duration, 1), "gap": round(self._record_gap, 1)})
            self._record_press_time = None
            self._record_gap = 0.0
            self._record_last_release = now
            self.refresh_steps_list()
            self._add_log(f"تعليم: سُجّل «{DIR_AR[direction]}» لمدة {duration:.1f} ث", "ok")
        other = next((d for k, d in self._held_keys.items() if d != direction), None)
        if other is not None and not self._playing:
            self._active_direction = None
            self._press_direction(other)
            return
        self._stop_all(manual=True)

    def _stop_all(self, manual: bool = True):
        was_active = self._active_direction is not None
        self._active_direction = None
        self._held_keys.clear()
        self._mark_active_button(None)
        self.active_label.setText("ACTIVE: —")
        if self._connected and (manual or was_active):
            self._send_command("STOP")

    def _emergency_stop(self):
        """زر STOP الكبير: يوقف التشغيل التلقائي وأي حركة فوراً."""
        if self._playing:
            self.stop_playback(manual=True)
        self._stop_all(manual=True)

    def _mark_active_button(self, direction):
        for name, btn in self.dir_buttons.items():
            btn.setProperty("active", name == direction)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def keyPressEvent(self, event: QKeyEvent):
        if event.isAutoRepeat() or not self._connected:
            return super().keyPressEvent(event)
        if self._focus_is_editable():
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

    @staticmethod
    def _key_to_direction(key: int):
        return {
            Qt.Key.Key_Up: "UP", Qt.Key.Key_W: "UP",
            Qt.Key.Key_Down: "DOWN", Qt.Key.Key_S: "DOWN",
            Qt.Key.Key_Left: "LEFT", Qt.Key.Key_A: "LEFT",
            Qt.Key.Key_Right: "RIGHT", Qt.Key.Key_D: "RIGHT",
        }.get(key)

    def _focus_is_editable(self) -> bool:
        return isinstance(QApplication.focusWidget(), (QLineEdit, QSpinBox, QDoubleSpinBox))

    # ---------------------------------------------------- التسجيل (التعليم)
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
            self, "بدء تسجيل جديد",
            "سيبدأ تسجيل جديد وسيتم مسح الخطوات الحالية. متابعة؟",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self.steps = []
        self.refresh_steps_list()
        self._recording = True
        self._record_press_time = None
        self._record_last_release = None
        self._record_gap = 0.0
        self.record_btn.setText("■ إيقاف التسجيل وحفظ الخطوات")
        self.record_btn.setProperty("class", "record")
        self.record_btn.style().unpolish(self.record_btn)
        self.record_btn.style().polish(self.record_btn)
        self.play_status.setText("الحالة: جارٍ التسجيل (التعليم)… حرّك الكاميرا الآن")
        self._add_log("بدأ التسجيل — حرّك الكاميرا من اللوحة أو الأسهم، وكل ضغطة ستُحفظ بخطوتها.", "warn")

    def _stop_recording(self):
        if self._record_press_time is not None and self._active_direction is not None:
            self._release_direction(self._active_direction)
        self._recording = False
        self.record_btn.setText("● بدء التسجيل (تعليم)")
        self.record_btn.setProperty("class", "")
        self.record_btn.style().unpolish(self.record_btn)
        self.record_btn.style().polish(self.record_btn)
        self.play_status.setText(f"الحالة: اكتمل التسجيل ({len(self.steps)} خطوة) — جاهز للتشغيل")
        self._add_log(f"انتهى التسجيل: {len(self.steps)} خطوة. احفظها في المكتبة أو شغّلها الآن.", "ok")

    # ------------------------------------------------- التشغيل التسلسلي
    def start_playback(self):
        if not self._connected:
            return
        if not self.steps:
            self._add_log("لا توجد خطوات. سجّل حركات أولاً أو أضِف خطوة يدوياً أو حمّل حركة جاهزة.", "warn")
            QMessageBox.information(self, "لا توجد خطوات", "سجّل حركاتك بالتعليم أو أضِف خطوات يدوياً أولاً.")
            return
        if self._recording:
            self._stop_recording()
        self._playing = True
        self._play_index = 0
        self._play_phase = "hold"
        self.play_progress.setValue(0)
        self._add_log(f"بدء التشغيل التسلسلي: {len(self.steps)} خطوة بسرعة ×{self.speed_spin.value():.2f}", "ok")
        self._run_current_step()

    def _run_current_step(self):
        if not self._playing or not self._connected:
            return
        if self._play_index >= len(self.steps):
            self._stop_all(manual=False)
            if self.loop_check.isChecked():
                self._play_index = 0
                self.play_progress.setValue(0)
                self._add_log("إعادة الدورة (تكرار مستمر)…", "info")
                self.play_status.setText("الحالة: تشغيل — دورة جديدة")
                self._run_current_step()
                return
            self.stop_playback(manual=False, finished=True)
            return

        step = self.steps[self._play_index]
        speed = max(0.25, self.speed_spin.value())
        total = len(self.steps)
        self.play_progress.setValue(int(self._play_index / total * 100))
        self.steps_list.setCurrentRow(self._play_index)
        self.play_status.setText(
            f"الحالة: خطوة {self._play_index + 1}/{total} — {step_label(step)}"
        )

        if self._play_phase == "hold":
            if step["dir"] != "WAIT":
                self._execute_move(step["dir"])
            self._play_timer.start(int(step["duration"] * 1000 / speed))
        else:  # فجوة الانتظار بين الخطوات
            self._stop_all(manual=False)
            gap = step.get("gap", 0.0)
            if gap > 0.05:
                self._play_timer.start(int(gap * 1000 / speed))
            else:
                # لا فجوة: نفّذ نفس الخطوة مباشرة دون تخطيها
                self._play_phase = "hold"
                self._run_current_step()

    def _on_play_timer(self):
        if not self._playing:
            return
        if self._play_phase == "hold":
            # انتهت مدة الحركة: أوقف ثم ادخل فجوة الخطوة التالية (إن بقيت خطوات)
            self._stop_all(manual=False)
            self._play_phase = "gap"
            self._play_index += 1
            if self._play_index >= len(self.steps):
                self._run_current_step()  # يعالج النهاية/التكرار
            else:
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
        self._stop_all(manual=False)
        self._play_phase = "hold"
        self._play_index = 0
        if finished:
            self.play_progress.setValue(100)
            self.play_status.setText("الحالة: اكتمل التشغيل ✓")
            self._add_log("اكتمل التشغيل التسلسلي بنجاح.", "ok")
        elif manual:
            self.play_progress.setValue(0)
            self.play_status.setText("الحالة: تم إيقاف التشغيل يدوياً")
            self._add_log("تم إيقاف التشغيل التسلسلي.", "warn")

    # ------------------------------------------------ إدارة الخطوات
    def refresh_steps_list(self):
        current = self.steps_list.currentRow()
        self.steps_list.clear()
        for i, step in enumerate(self.steps, 1):
            item = QListWidgetItem(f"{i}.  {step_label(step)}")
            item.setData(Qt.UserRole, dict(step))
            self.steps_list.addItem(item)
        if self.steps and 0 <= current < len(self.steps):
            self.steps_list.setCurrentRow(current)
        self.steps_count_label.setText(f"{len(self.steps)} خطوة")
        if not self._playing:
            self.play_status.setText(
                f"الحالة: {len(self.steps)} خطوة جاهزة للتشغيل" if self.steps else "الحالة: لا يوجد تشغيل"
            )

    def _on_step_selected(self, row: int):
        if 0 <= row < len(self.steps):
            self.step_duration_spin.blockSignals(True)
            self.step_duration_spin.setValue(self.steps[row]["duration"])
            self.step_duration_spin.blockSignals(False)

    def _apply_step_duration(self, value: float):
        row = self.steps_list.currentRow()
        if 0 <= row < len(self.steps):
            self.steps[row]["duration"] = round(float(value), 1)
            self.refresh_steps_list()
            self.steps_list.setCurrentRow(row)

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
            self._add_log(f"حُذفت الخطوة: {step_label(removed)}", "warn")

    def clear_steps(self):
        if not self.steps:
            return
        if QMessageBox.question(
            self, "مسح الخطوات", "سيتم مسح كل الخطوات الحالية. متابعة؟",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) == QMessageBox.Yes:
            self.steps = []
            self.refresh_steps_list()
            self.play_progress.setValue(0)
            self._add_log("تم مسح كل الخطوات.", "warn")

    def add_step_manual(self):
        direction = self.add_dir_combo.currentData()
        duration = round(float(self.add_duration_spin.value()), 1)
        self.steps.append({"dir": direction, "duration": duration, "gap": 0.3})
        self.refresh_steps_list()
        self.steps_list.setCurrentRow(len(self.steps) - 1)
        self.steps_list.scrollToBottom()
        self._add_log(f"أُضيفت خطوة يدوية: {step_label(self.steps[-1])}", "ok")

    def load_preset(self):
        name = self.preset_combo.currentText()
        preset = PRESETS.get(name)
        if not preset:
            return
        if self.steps and QMessageBox.question(
            self, "تحميل حركة جاهزة",
            f"سيتم استبدال الخطوات الحالية بـ«{name}». متابعة؟",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self.steps = [dict(s) for s in preset]
        self.seq_name_edit.setText(name)
        self.refresh_steps_list()
        self._add_log(f"حُمّلت الحركة الجاهزة: {name} ({len(self.steps)} خطوة)", "ok")

    # ------------------------------------------------ مكتبة التسلسلات
    def _load_library(self):
        self._library_path = LIBRARY_PATH
        try:
            if self._library_path.exists():
                data = json.loads(self._library_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._library = {
                        str(k): [self._clean_step(s) for s in v if isinstance(v, list)]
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
                json.dumps(self._library, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            self._add_log(f"فشل حفظ المكتبة: {exc}", "err")

    def _refresh_library_list(self):
        self.library_combo.clear()
        names = sorted(self._library.keys())
        self.library_combo.addItems(names)
        if names:
            self.library_combo.setEnabled(True)
        else:
            self.library_combo.addItem("— المكتبة فارغة —")
            self.library_combo.setEnabled(False)

    def save_current_to_library(self):
        if not self.steps:
            self._add_log("لا توجد خطوات لحفظها. سجّل أو أضِف خطوات أولاً.", "warn")
            return
        name = self.seq_name_edit.text().strip() or f"تسلسل {len(self._library) + 1}"
        self._library[name] = [dict(s) for s in self.steps]
        self._save_library_file()
        self._refresh_library_list()
        idx = self.library_combo.findText(name)
        if idx >= 0:
            self.library_combo.setCurrentIndex(idx)
        self._add_log(f"حُفظ التسلسل «{name}» في المكتبة ({len(self.steps)} خطوة).", "ok")

    def load_from_library(self):
        name = self.library_combo.currentText()
        steps = self._library.get(name)
        if not steps:
            self._add_log("لا يوجد تسلسل محفوظ بهذا الاسم.", "warn")
            return
        self.steps = [dict(s) for s in steps]
        self.seq_name_edit.setText(name)
        self.refresh_steps_list()
        self._add_log(f"حُمّل التسلسل «{name}» ({len(self.steps)} خطوة).", "ok")

    def delete_from_library(self):
        name = self.library_combo.currentText()
        if name not in self._library:
            return
        if QMessageBox.question(
            self, "حذف من المكتبة", f"حذف «{name}» نهائياً من المكتبة؟",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        del self._library[name]
        self._save_library_file()
        self._refresh_library_list()
        self._add_log(f"حُذف «{name}» من المكتبة.", "warn")

    def export_sequence(self):
        if not self.steps:
            self._add_log("لا توجد خطوات لتصديرها.", "warn")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "تصدير التسلسل", str(APP_DIR / "sequence.json"), "JSON (*.json)"
        )
        if not path:
            return
        try:
            Path(path).write_text(
                json.dumps(self.steps, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self._add_log(f"صُدّر التسلسل إلى {path}", "ok")
        except OSError as exc:
            self._add_log(f"فشل التصدير: {exc}", "err")

    def import_sequence(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "استيراد تسلسل", str(APP_DIR), "JSON (*.json)"
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(data, dict) and "steps" in data:
                data = data["steps"]
            if not isinstance(data, list):
                raise ValueError("الملف لا يحتوي قائمة خطوات.")
            self.steps = [self._clean_step(s) for s in data]
            self.refresh_steps_list()
            self._add_log(f"استُورد {len(self.steps)} خطوة من {path}", "ok")
        except (OSError, ValueError) as exc:
            self._add_log(f"فشل الاستيراد: {exc}", "err")

    # ----------------------------------------------------------- الإعدادات
    def _on_config_edited(self, _text=""):
        sender = self.sender()
        if isinstance(sender, QLineEdit):
            upper = sender.text().upper()
            if sender.text() != upper:
                pos = sender.cursorPosition()
                sender.setText(upper)
                sender.setCursorPosition(pos)
        self._validate_config_fields()
        self._update_frame_previews()

    def _validate_config_fields(self) -> bool:
        addr_ok = valid_addr(self.addr_edit.text())
        self.addr_edit.setProperty("invalid", not addr_ok)
        self.addr_edit.style().unpolish(self.addr_edit)
        self.addr_edit.style().polish(self.addr_edit)
        all_ok = addr_ok
        for direction in DIRECTIONS:
            edit = self.bits_edits[direction]
            ok = valid_bits(edit.text())
            edit.setProperty("invalid", not ok)
            edit.style().unpolish(edit)
            edit.style().polish(edit)
            all_ok = all_ok and ok
        self.config_error.setText(
            "" if all_ok else "تحقق: العنوان 8 أحرف Hex، وأكواد الاتجاهات 4 أحرف من 0/1/F فقط."
        )
        return all_ok

    def _update_frame_previews(self):
        addr = self.addr_edit.text().strip().upper()
        for direction in DIRECTIONS:
            bits = self.bits_edits[direction].text().strip().upper()
            self.frame_labels[direction].setText(
                f"{addr} + {bits} = {addr}{bits}" if valid_addr(addr) and valid_bits(bits)
                else "— إدخال غير صالح —"
            )

    def apply_config(self):
        if not self._connected or not self._validate_config_fields():
            if self._connected:
                QMessageBox.warning(self, "قيم غير صالحة", "راجع كود العنوان وأكواد الاتجاهات قبل التطبيق.")
            return
        addr = self.addr_edit.text().strip().upper()
        bits = {d: self.bits_edits[d].text().strip().upper() for d in DIRECTIONS}
        pulse, repeat, interval = self.pulse_spin.value(), self.repeat_spin.value(), self.interval_spin.value()

        commands = []
        if not self._has_config or addr != self.config["address"]:
            commands.append(f"SET_ADDR:{addr}")
        for direction in DIRECTIONS:
            if not self._has_config or bits[direction] != self.config["bits"][direction]:
                commands.append(f"SET_{direction}:{bits[direction]}")
        if not self._has_config or pulse != self.config["pulse"]:
            commands.append(f"SET_PULSE:{pulse}")
        if not self._has_config or repeat != self.config["repeat"]:
            commands.append(f"SET_REPEAT:{repeat}")
        if not self._has_config or interval != self.config["interval"]:
            commands.append(f"SET_INTERVAL:{interval}")

        if not commands:
            self._add_log("لا توجد تغييرات — الإعدادات مطابقة لما في الأردوينو.", "info")
            return
        self._stop_all(manual=False)
        self._apply_queue = deque(commands)
        self._refresh_after_done = True
        self._add_log(f"تطبيق {len(commands)} إعدادات…", "info")
        self._send_command(self._apply_queue[0])

    def reset_config(self):
        if not self._connected:
            return
        answer = QMessageBox.question(
            self, "إعادة تعيين الإعدادات",
            f"استرجاع الافتراضي:\nالعنوان {DEFAULT_ADDR}، نبضة 350، تكرار 2، فاصل 25ms.\nهل أنت متأكد؟",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._stop_all(manual=False)
        self._apply_queue = deque(["RESET_CONFIG"])
        self._refresh_after_done = True
        self._send_command("RESET_CONFIG")

    # ---------------------------------------------------------------- سجل
    def _add_log(self, text: str, kind: str = "rx"):
        colors = {"tx": "#7ee7ff", "rx": "#d7e6f5", "ok": "#5eead4", "err": "#ff8fa3",
                  "warn": "#fcd34d", "cfg": "#93c5fd", "info": "#8fa6c2"}
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_edit.appendHtml(
            f'<span style="color:#5d718c">[{stamp}]</span> '
            f'<span style="color:{colors.get(kind, "#d7e6f5")}">{html.escape(text)}</span>'
        )

    def closeEvent(self, event):
        if self._connected:
            self.disconnect_serial(silent=True)
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
