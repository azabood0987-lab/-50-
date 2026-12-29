"""Arduino serial link.

Expected Arduino output (one reading per line), either JSON:
    {"hr":72,"spo2":98,"temp":36.6,"sys":120,"dia":80,"rr":16}
or CSV:
    72,98,36.6,120,80,16        (hr,spo2,temp,sys,dia,rr)
Serial port chosen by the user in the UI; this module only reads/parses.
"""
import json
from PySide6.QtCore import QThread, Signal

KEYS = ["hr", "spo2", "temp", "sys", "dia", "rr"]

def list_ports():
    try:
        from serial.tools.list_ports import comports
        return [p.device for p in comports()]
    except Exception:
        return []

def parse_line(text: str):
    text = text.strip()
    if not text:
        return None
    try:
        if text.startswith("{"):
            d = json.loads(text)
            return {k: float(d[k]) for k in KEYS if k in d and d[k] is not None} or None
        parts = [x.strip() for x in text.split(",")]
        if len(parts) >= 2:
            vals = [float(x) for x in parts]
            return dict(zip(KEYS, vals))
    except Exception:
        return None
    return None

class ArduinoReader(QThread):
    reading = Signal(dict)
    error = Signal(str)
    disconnected = Signal()

    def __init__(self, port: str, baud: int = 9600, parent=None):
        super().__init__(parent)
        self.port, self.baud = port, baud
        self._run = True

    def stop(self):
        self._run = False

    def run(self):
        try:
            import serial
        except Exception as e:
            self.error.emit(f"pyserial غير مثبّت: {e}")
            return
        try:
            with serial.Serial(self.port, self.baud, timeout=1) as ser:
                while self._run:
                    try:
                        line = ser.readline().decode("utf-8", "ignore")
                    except Exception:
                        break
                    d = parse_line(line)
                    if d:
                        self.reading.emit(d)
        except Exception as e:
            self.error.emit(str(e))
        finally:
            if self._run:
                self.disconnected.emit()
