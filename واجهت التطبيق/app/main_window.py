"""Main dashboard — medical diagnostics hub (Arduino-ready)."""
import random
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap, QFont
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QFrame, QComboBox, QGridLayout, QMessageBox)
from arduino_link import ArduinoReader, list_ports

CSS = """
QWidget{background:#0a1826;color:#dbeaf6;font-family:'Segoe UI',Tahoma;}
QFrame#card{background:#102a40;border:1px solid #2b5878;border-radius:14px;}
QFrame#topbar{background:#0d2136;border-bottom:1px solid #2b5878;}
QPushButton{background:#14324e;color:#dbeaf6;border:1px solid #35709c;border-radius:9px;padding:8px 14px;}
QPushButton:hover{background:#1c4a6e;}
QPushButton#primary{background:#1f6fb2;border-color:#5fb0e8;font-weight:bold;}
QComboBox{background:#102a40;border:1px solid #35709c;border-radius:8px;padding:6px;}
QLabel#title{font-size:19px;font-weight:bold;color:#eef6fd;}
QLabel#sub{font-size:11px;color:#9dbfd6;}
QLabel#val{font-size:30px;font-weight:bold;color:#7fd0ff;}
QLabel#unit{font-size:12px;color:#9dbfd6;}
QLabel#cap{font-size:13px;color:#cfe5f5;font-weight:bold;}
QLabel#st{font-size:11px;color:#ffb454;}
QLabel{background:transparent;border:none;}
"""

VITALS = [("hr", "نبض القلب", "BPM", "♥"), ("spo2", "تشبع الأكسجين", "SpO₂ %", "◉"),
          ("temp", "درجة الحرارة", "°C", "°"), ("sys", "الضغط الانقباضي", "mmHg", "♥"),
          ("dia", "الضغط الانبساطي", "mmHg", "♥"), ("rr", "معدل التنفس", "/min", "≈")]

class MainWindow(QWidget):
    def __init__(self, logo_path, parent=None):
        super().__init__(parent)
        self.setMinimumSize(1100, 680)
        self.setWindowTitle("منصة التشخيص الطبي — الجامعة الإماراتية الدولية AL-ARABIA")
        self.setStyleSheet(CSS)
        self.reader = None
        self.demo_timer = QTimer(self); self.demo_timer.timeout.connect(self._demo_tick)
        self.cards = {}
        self._build(logo_path)

    def _build(self, logo_path):
        root = QVBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        # top bar
        bar = QFrame(objectName="topbar"); bl = QHBoxLayout(bar)
        logo = QLabel(); pm = QPixmap(logo_path)
        if not pm.isNull():
            logo.setPixmap(pm.scaled(54, 54, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        bl.addWidget(logo)
        t = QVBoxLayout()
        t.addWidget(QLabel("منصة التشخيص الطبي الذكي", objectName="title"))
        t.addWidget(QLabel("الجامعة الإماراتية الدولية  •  AL-ARABIA ACADEMICS INTERNATIONAL UNIVERSITY", objectName="sub"))
        bl.addLayout(t); bl.addStretch()
        self.conn_lbl = QLabel("● غير متصل", objectName="st"); bl.addWidget(self.conn_lbl)
        root.addWidget(bar)

        body = QVBoxLayout(); body.setContentsMargins(22, 18, 22, 18); body.setSpacing(16)
        head = QLabel("لوحة القياسات الحيوية — بانتظار الاتصال بالأردوينو"); head.setStyleSheet("font-size:16px;font-weight:bold;")
        body.addWidget(head)

        grid = QGridLayout(); grid.setSpacing(14)
        for i, (key, cap, unit, icon) in enumerate(VITALS):
            card = QFrame(objectName="card"); v = QVBoxLayout(card)
            v.addWidget(QLabel(f"{icon}  {cap}", objectName="cap"))
            row = QHBoxLayout()
            val = QLabel("--", objectName="val"); row.addWidget(val)
            row.addWidget(QLabel(unit, objectName="unit")); row.addStretch(); v.addLayout(row)
            st = QLabel("لا توجد قراءة بعد", objectName="st"); v.addWidget(st)
            grid.addWidget(card, i // 3, i % 3)
            self.cards[key] = (val, st)
        body.addLayout(grid)

        # connection panel
        panel = QFrame(objectName="card"); pl = QHBoxLayout(panel)
        pl.addWidget(QLabel("الاتصال بالأردوينو:"))
        self.ports = QComboBox(); self._refresh_ports(); pl.addWidget(self.ports)
        ref = QPushButton("تحديث المنافذ"); ref.clicked.connect(self._refresh_ports); pl.addWidget(ref)
        self.baud = QComboBox(); self.baud.addItems(["9600", "115200", "57600"]); pl.addWidget(self.baud)
        self.connect_btn = QPushButton("اتصال", objectName="primary"); self.connect_btn.clicked.connect(self._toggle_connect); pl.addWidget(self.connect_btn)
        self.demo_btn = QPushButton("وضع تجريبي (محاكاة)"); self.demo_btn.clicked.connect(self._toggle_demo); pl.addWidget(self.demo_btn)
        body.addWidget(panel)

        note = QLabel("بروتوكول الأردوينو المتوقع: سطر JSON أو CSV لكل قراءة — مثال:  {\"hr\":72,\"spo2\":98,\"temp\":36.6,\"sys\":120,\"dia\":80,\"rr\":16}")
        note.setStyleSheet("color:#7ea6c2;font-size:11px;"); body.addWidget(note)
        body.addStretch()
        root.addLayout(body)
        self.status = QLabel("جاهز"); self.status.setStyleSheet("background:#0d2136;padding:7px 14px;color:#9dbfd6;font-size:11px;")
        root.addWidget(self.status)

    # ---------- connection ----------
    def _refresh_ports(self):
        cur = self.ports.currentText(); self.ports.clear()
        ports = list_ports(); self.ports.addItems(ports)
        if cur in ports: self.ports.setCurrentText(cur)
        if hasattr(self, "status"):
            self.status.setText(f"المنافذ المتاحة: {', '.join(ports) if ports else 'لا شيء — وصّل الأردوينو ثم اضغط تحديث المنافذ'}")

    def _toggle_connect(self):
        if self.reader and self.reader.isRunning():
            self.reader.stop(); self.reader.wait(600); self._on_disconnect(); return
        port = self.ports.currentText().strip()
        if not port:
            QMessageBox.warning(self, "لا يوجد منفذ", "اختر منفذ COM بعد توصيل الأردوينو (أو جرّب الوضع التجريبي).")
            return
        self.demo_timer.stop()
        self.reader = ArduinoReader(port, int(self.baud.currentText()))
        self.reader.reading.connect(self._on_reading)
        self.reader.error.connect(lambda m: (self.status.setText(f"خطأ اتصال: {m}"), self._on_disconnect()))
        self.reader.disconnected.connect(self._on_disconnect)
        self.reader.start()
        self.connect_btn.setText("قطع الاتصال")
        self.conn_lbl.setText("● جارٍ الاتصال…")

    def _on_disconnect(self):
        self.connect_btn.setText("اتصال"); self.conn_lbl.setText("● غير متصل")

    def _toggle_demo(self):
        if self.demo_timer.isActive():
            self.demo_timer.stop(); self.demo_btn.setText("وضع تجريبي (محاكاة)"); self._on_disconnect()
        else:
            if self.reader and self.reader.isRunning():
                self.reader.stop(); self.reader.wait(600); self._on_disconnect()
            self.demo_timer.start(1200); self.demo_btn.setText("إيقاف المحاكاة")
            self.conn_lbl.setText("● وضع تجريبي"); self.status.setText("محاكاة قراءات حية — نفس مسار بيانات الأردوينو")

    def _demo_tick(self):
        d = {"hr": random.randint(68, 86), "spo2": random.randint(96, 99),
             "temp": round(random.uniform(36.3, 37.1), 1), "sys": random.randint(112, 128),
             "dia": random.randint(72, 84), "rr": random.randint(13, 18)}
        self._on_reading(d)

    def _on_reading(self, d: dict):
        for k, v in d.items():
            if k not in self.cards: continue
            val, st = self.cards[k]
            val.setText(f"{v:.0f}" if k != "temp" else f"{v:.1f}")
            st.setText("قراءة حية ✓"); st.setStyleSheet("color:#5fe08a;font-size:11px;")
        self.conn_lbl.setText("● متصل — قراءات حية")
        self.conn_lbl.setStyleSheet("color:#5fe08a;font-size:12px;font-weight:bold;")
        self.status.setText("آخر قراءة: " + "  •  ".join(f"{k}={v}" for k, v in d.items()))
