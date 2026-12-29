import csv
import ctypes
import json
import math
import os
import queue
import random
import statistics
import threading
import time
import tkinter as tk
from collections import deque
from dataclasses import dataclass, asdict
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

try:
    import serial
    import serial.tools.list_ports
    HAS_SERIAL = True
except ImportError:
    serial = None
    HAS_SERIAL = False

try:
    from PIL import Image, ImageDraw, ImageFont
    HAS_PIL = True
except ImportError:
    Image = ImageDraw = ImageFont = None
    HAS_PIL = False

try:
    import winsound
    HAS_WINSOUND = True
except ImportError:
    winsound = None
    HAS_WINSOUND = False


# ==========================================
# CONSTANTS & THEMES
# ==========================================

APP_NAME = "SMART ULTRASONIC LAB | HC-SR04"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(SCRIPT_DIR, "smart_ultrasonic_config.json")
RECORDINGS_DIR = os.path.join(SCRIPT_DIR, "recordings")

MAX_STORAGE = 4000
BAUD_OPTIONS = ["9600", "19200", "38400", "57600", "115200", "230400"]
WINDOW_SAMPLES_OPTIONS = ["50", "100", "150", "300", "500", "1000", "All"]
WINDOW_TIME_OPTIONS = ["5s", "10s", "20s", "30s", "60s", "All"]

UNITS = {
    "cm": (1.0, 2),
    "mm": (10.0, 1),
    "m": (0.01, 4),
    "in": (1.0 / 2.54, 2),
}

THEMES = {
    "dark": {
        "bg": "#0B1220",
        "panel": "#131D2E",
        "card": "#19263B",
        "card_alt": "#1E2D45",
        "canvas": "#0E1726",
        "border": "#26354D",
        "grid_major": "#233249",
        "grid_minor": "#182436",
        "text": "#F1F5F9",
        "muted": "#94A3B8",
        "dim": "#64748B",
        "accent": "#38BDF8",
        "accent_dark": "#0284C7",
        "green": "#10B981",
        "green_dark": "#059669",
        "amber": "#F59E0B",
        "red": "#EF4444",
        "red_dark": "#DC2626",
        "purple": "#A78BFA",
        "pink": "#F472B6",
        "input_bg": "#0F172A",
        "tooltip_bg": "#1E293B",
    },
    "light": {
        "bg": "#E2E8F0",
        "panel": "#F8FAFC",
        "card": "#FFFFFF",
        "card_alt": "#F1F5F9",
        "canvas": "#FFFFFF",
        "border": "#CBD5E1",
        "grid_major": "#CBD5E1",
        "grid_minor": "#E2E8F0",
        "text": "#0F172A",
        "muted": "#475569",
        "dim": "#64748B",
        "accent": "#0284C7",
        "accent_dark": "#0369A1",
        "green": "#059669",
        "green_dark": "#047857",
        "amber": "#D97706",
        "red": "#DC2626",
        "red_dark": "#B91C1C",
        "purple": "#7C3AED",
        "pink": "#DB2777",
        "input_bg": "#FFFFFF",
        "tooltip_bg": "#0F172A",
    },
}


# ==========================================
# COLOR & MATH HELPERS
# ==========================================

def hex_to_rgb(hx):
    hx = hx.lstrip("#")
    return tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))


def blend_color(fg_hex, bg_hex, alpha):
    """Simulate translucency cleanly on Tkinter Canvas without stipple noise."""
    fr, fg, fb = hex_to_rgb(fg_hex)
    br, bg, bb = hex_to_rgb(bg_hex)
    r = int(round(fr * alpha + br * (1.0 - alpha)))
    g = int(round(fg * alpha + bg * (1.0 - alpha)))
    b = int(round(fb * alpha + bb * (1.0 - alpha)))
    return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"


def nice_step(span, target_ticks=7):
    """Return human-friendly tick spacing for any positive span."""
    if span <= 0 or not math.isfinite(span):
        return 1.0
    raw = span / max(2, target_ticks)
    mag = 10 ** math.floor(math.log10(raw))
    norm = raw / mag
    if norm <= 1.0:
        nice = 1.0
    elif norm <= 2.0:
        nice = 2.0
    elif norm <= 2.5:
        nice = 2.5
    elif norm <= 5.0:
        nice = 5.0
    else:
        nice = 10.0
    return nice * mag


def generate_ticks(lo, hi, target_ticks=7):
    if hi <= lo:
        return [lo]
    step = nice_step(hi - lo, target_ticks)
    start = math.ceil((lo - 1e-12) / step) * step
    ticks = []
    val = start
    safety = 0
    while val <= hi + 1e-9 and safety < 60:
        ticks.append(round(val, 6))
        val += step
        safety += 1
    if not ticks:
        ticks = [lo, hi]
    return ticks


def format_num(val, decimals=2):
    if val is None or not math.isfinite(val):
        return "---"
    return f"{val:.{decimals}f}"


def format_tick(val, span):
    if span < 0.2:
        return f"{val:.3f}"
    if span < 2.0:
        return f"{val:.2f}"
    if span < 20.0:
        return f"{val:.1f}".rstrip("0").rstrip(".") if abs(val - round(val)) < 1e-6 else f"{val:.1f}"
    return f"{val:.0f}"


def linear_regression(xs, ys):
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    denom = sum((x - mx) ** 2 for x in xs)
    if denom < 1e-12:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom
    intercept = my - slope * mx
    return slope, intercept


def speed_of_sound_m_s(temp_c):
    """Approximate speed of sound in dry air (m/s)."""
    return 331.3 + 0.606 * temp_c


# ==========================================
# DATA STRUCTURES
# ==========================================

@dataclass
class SamplePoint:
    seq: int
    wall_time: str
    elapsed_s: float
    ts_ms: int
    echo_us: int
    raw_cm: float
    filtered_cm: float
    ma_cm: float
    velocity_cm_s: float
    in_range: bool
    alarm_active: bool
    arduino_valid: bool
    is_spike: bool = False


@dataclass
class MarkerPin:
    seq: int
    elapsed_s: float
    value_cm: float
    label: str
    wall_time: str


# ==========================================
# MAIN APPLICATION
# ==========================================

class SmartUltrasonicApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_NAME)
        self.root.geometry("1400x860")
        self.root.minsize(1020, 680)

        self.theme_name = "dark"
        self.t = THEMES[self.theme_name]
        self.root.configure(bg=self.t["bg"])

        # Connection / acquisition state
        self.ser = None
        self.connected = False
        self.simulating = False
        self.paused = False
        self.auto_reconnect = tk.BooleanVar(value=False)
        self.last_port = ""
        self.data_queue = queue.Queue()
        self.reader_thread = None
        self.sim_thread = None
        self.stop_event = threading.Event()
        self.reconnect_scheduled = False

        # Live CSV recording
        self.recording = False
        self.rec_file = None
        self.rec_writer = None
        self.rec_path = ""
        self.rec_rows = 0
        self.rec_start_time = 0.0

        # Data buffers
        self.session_start = time.monotonic()
        self.seq_counter = 0
        self.packet_timestamps = deque(maxlen=40)
        self.total_packets = 0
        self.invalid_packets = 0
        self.spike_count = 0
        self.alarm_count = 0
        self.prev_alarm_state = False
        self.last_beep_time = 0.0
        self.last_packet_mono = 0.0

        self.median_buf = deque(maxlen=5)
        self.ma_buf = deque(maxlen=7)
        self.ema_value = None
        self.last_raw_cm = None
        self.last_echo_us = 0
        self.last_arduino_valid = True
        self.last_velocity = 0.0
        self.last_point = None

        self.history = deque(maxlen=MAX_STORAGE)
        self.markers = []
        self.events = deque(maxlen=300)

        # Running stats
        self.stats_min = None
        self.stats_max = None
        self.stats_sum = 0.0
        self.stats_count = 0
        self.in_range_count = 0

        # Interactive graph state
        self.hover_pos = None
        self.hover_sample = None
        self.graph_geom = None  # stores plot box & bounds for hit testing
        self.dragging_limit = None  # "min" or "max"
        self.panning = False
        self.pan_start_y = 0
        self.pan_orig_bounds = (0.0, 15.0)
        self.measure_mode = tk.BooleanVar(value=False)
        self.measure_pts = []  # up to 2 SamplePoints
        self.sidebar_visible = True
        self.focus_mode = False
        self.dirty_graph = True
        self.dirty_table = False
        self.dirty_hist = False
        self.table_update_counter = 0
        self.pulse_phase = 0.0

        # Configuration Variables (Tk vars)
        self.baud_var = tk.StringVar(value="115200")
        self.unit_var = tk.StringVar(value="cm")

        # Distance Limits (Start / End in cm internally, displayed via entry strings in active unit)
        self.min_limit_cm = 2.5
        self.max_limit_cm = 14.0
        self.min_limit_var = tk.StringVar(value="2.5")
        self.max_limit_var = tk.StringVar(value="14.0")
        self.oor_mode_var = tk.StringVar(value="highlight")  # highlight | ignore | expand
        self.enforce_ard_valid_var = tk.BooleanVar(value=False)

        # Graph Y-scale
        self.y_mode_var = tk.StringVar(value="limits")  # auto | limits | manual
        self.y_padding_var = tk.IntVar(value=12)
        self.y_manual_min_var = tk.StringVar(value="0.0")
        self.y_manual_max_var = tk.StringVar(value="20.0")
        self.manual_y_bounds_cm = None  # set when user zooms/pans manually

        # Graph X-axis window
        self.x_axis_mode_var = tk.StringVar(value="samples")  # samples | time
        self.window_samples_var = tk.StringVar(value="150")
        self.window_time_var = tk.StringVar(value="15s")

        # Graph Display Layers
        self.show_raw_var = tk.BooleanVar(value=True)
        self.show_filtered_var = tk.BooleanVar(value=True)
        self.show_ma_var = tk.BooleanVar(value=False)
        self.show_fill_var = tk.BooleanVar(value=True)
        self.show_avg_var = tk.BooleanVar(value=True)
        self.show_minmax_var = tk.BooleanVar(value=True)
        self.show_limits_var = tk.BooleanVar(value=True)
        self.show_zones_var = tk.BooleanVar(value=True)
        self.show_dots_var = tk.BooleanVar(value=False)
        self.show_grid_var = tk.BooleanVar(value=True)
        self.show_trend_var = tk.BooleanVar(value=False)
        self.show_smooth_var = tk.BooleanVar(value=False)
        self.show_markers_var = tk.BooleanVar(value=True)
        self.show_alarm_lines_var = tk.BooleanVar(value=True)

        # Alarm settings
        self.alarm_enabled_var = tk.BooleanVar(value=True)
        self.alarm_mode_var = tk.StringVar(value="outside")  # outside | low | high | inside
        self.alarm_low_var = tk.StringVar(value="4.0")
        self.alarm_high_var = tk.StringVar(value="12.0")
        self.alarm_sound_var = tk.BooleanVar(value=False)
        self.alarm_flash_var = tk.BooleanVar(value=True)
        self.alarm_low_cm = 4.0
        self.alarm_high_cm = 12.0

        # Filtering & calibration
        self.median_size_var = tk.IntVar(value=5)
        self.ema_alpha_var = tk.DoubleVar(value=0.22)
        self.ma_enabled_var = tk.BooleanVar(value=False)
        self.ma_size_var = tk.IntVar(value=7)
        self.spike_reject_var = tk.BooleanVar(value=False)
        self.spike_thresh_var = tk.DoubleVar(value=25.0)
        self.offset_cm_var = tk.DoubleVar(value=0.0)
        self.scale_var = tk.DoubleVar(value=1.0)
        self.temp_comp_var = tk.BooleanVar(value=False)
        self.temp_c_var = tk.DoubleVar(value=20.0)

        # Simulation settings
        self.sim_wave_var = tk.StringVar(value="Hand Sweep")
        self.sim_speed_var = tk.DoubleVar(value=1.0)
        self.sim_noise_var = tk.DoubleVar(value=0.18)
        self.sim_allow_oor_var = tk.BooleanVar(value=True)

        # Font selection
        self.font_ui = "Segoe UI"
        self.font_mono = "Consolas"

        # Load saved settings before building widgets
        self.load_config(silent=True)

        # Build UI
        self.setup_ttk_styles()
        self.build_ui()
        self.refresh_ports()
        self.bind_shortcuts()
        self.log_event("System initialized. Connect Arduino or click SIM to test.")
        if not HAS_SERIAL:
            self.log_event("WARNING: pyserial is not installed (Simulation still works).")

        # Start UI loop
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(30, self.update_loop)

    # ==========================================
    # UNIT CONVERSION
    # ==========================================

    def unit_factor(self):
        return UNITS[self.unit_var.get()][0]

    def unit_decimals(self):
        return UNITS[self.unit_var.get()][1]

    def unit_label(self):
        return self.unit_var.get()

    def cm_to_unit(self, cm):
        if cm is None:
            return None
        return cm * self.unit_factor()

    def unit_to_cm(self, val):
        return val / self.unit_factor()

    def fmt_cm(self, cm, with_unit=True):
        if cm is None or not math.isfinite(cm):
            return f"--- {self.unit_label()}" if with_unit else "---"
        v = self.cm_to_unit(cm)
        d = self.unit_decimals()
        return f"{v:.{d}f} {self.unit_label()}" if with_unit else f"{v:.{d}f}"

    def sync_limit_entries_from_cm(self):
        d = self.unit_decimals()
        self.min_limit_var.set(f"{self.cm_to_unit(self.min_limit_cm):.{d}f}")
        self.max_limit_var.set(f"{self.cm_to_unit(self.max_limit_cm):.{d}f}")
        self.alarm_low_var.set(f"{self.cm_to_unit(self.alarm_low_cm):.{d}f}")
        self.alarm_high_var.set(f"{self.cm_to_unit(self.alarm_high_cm):.{d}f}")
        if self.manual_y_bounds_cm:
            self.y_manual_min_var.set(f"{self.cm_to_unit(self.manual_y_bounds_cm[0]):.{d}f}")
            self.y_manual_max_var.set(f"{self.cm_to_unit(self.manual_y_bounds_cm[1]):.{d}f}")
        if hasattr(self, "min_slider"):
            self._updating_sliders = True
            self.min_slider.set(max(0.0, min(400.0, self.min_limit_cm)))
            self.max_slider.set(max(0.0, min(400.0, self.max_limit_cm)))
            self._updating_sliders = False

    # ==========================================
    # CONFIG PERSISTENCE
    # ==========================================

    def get_config_dict(self):
        return {
            "theme": self.theme_name,
            "baud": self.baud_var.get(),
            "unit": self.unit_var.get(),
            "min_limit_cm": self.min_limit_cm,
            "max_limit_cm": self.max_limit_cm,
            "oor_mode": self.oor_mode_var.get(),
            "enforce_ard_valid": self.enforce_ard_valid_var.get(),
            "y_mode": self.y_mode_var.get(),
            "y_padding": self.y_padding_var.get(),
            "x_axis_mode": self.x_axis_mode_var.get(),
            "window_samples": self.window_samples_var.get(),
            "window_time": self.window_time_var.get(),
            "show_raw": self.show_raw_var.get(),
            "show_filtered": self.show_filtered_var.get(),
            "show_ma": self.show_ma_var.get(),
            "show_fill": self.show_fill_var.get(),
            "show_avg": self.show_avg_var.get(),
            "show_minmax": self.show_minmax_var.get(),
            "show_limits": self.show_limits_var.get(),
            "show_zones": self.show_zones_var.get(),
            "show_dots": self.show_dots_var.get(),
            "show_grid": self.show_grid_var.get(),
            "show_trend": self.show_trend_var.get(),
            "show_smooth": self.show_smooth_var.get(),
            "show_markers": self.show_markers_var.get(),
            "show_alarm_lines": self.show_alarm_lines_var.get(),
            "alarm_enabled": self.alarm_enabled_var.get(),
            "alarm_mode": self.alarm_mode_var.get(),
            "alarm_low_cm": self.alarm_low_cm,
            "alarm_high_cm": self.alarm_high_cm,
            "alarm_sound": self.alarm_sound_var.get(),
            "alarm_flash": self.alarm_flash_var.get(),
            "median_size": self.median_size_var.get(),
            "ema_alpha": self.ema_alpha_var.get(),
            "ma_enabled": self.ma_enabled_var.get(),
            "ma_size": self.ma_size_var.get(),
            "spike_reject": self.spike_reject_var.get(),
            "spike_thresh": self.spike_thresh_var.get(),
            "offset_cm": self.offset_cm_var.get(),
            "scale": self.scale_var.get(),
            "temp_comp": self.temp_comp_var.get(),
            "temp_c": self.temp_c_var.get(),
            "sim_wave": self.sim_wave_var.get(),
            "sim_speed": self.sim_speed_var.get(),
            "sim_noise": self.sim_noise_var.get(),
            "sim_allow_oor": self.sim_allow_oor_var.get(),
        }

    def save_config(self, silent=False):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.get_config_dict(), f, indent=2)
            if not silent:
                self.log_event(f"Configuration saved to {os.path.basename(CONFIG_PATH)}.")
                messagebox.showinfo("Settings Saved", f"Saved to:\n{CONFIG_PATH}")
        except Exception as exc:
            if not silent:
                messagebox.showerror("Save Error", str(exc))

    def load_config(self, silent=False):
        if not os.path.exists(CONFIG_PATH):
            return
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception as exc:
            if not silent:
                messagebox.showerror("Load Error", str(exc))
            return

        if cfg.get("theme") in THEMES:
            self.theme_name = cfg["theme"]
            self.t = THEMES[self.theme_name]
        if cfg.get("baud") in BAUD_OPTIONS:
            self.baud_var.set(cfg["baud"])
        if cfg.get("unit") in UNITS:
            self.unit_var.set(cfg["unit"])
        self.min_limit_cm = float(cfg.get("min_limit_cm", 2.5))
        self.max_limit_cm = float(cfg.get("max_limit_cm", 14.0))
        if self.min_limit_cm >= self.max_limit_cm:
            self.min_limit_cm, self.max_limit_cm = 2.5, 14.0
        self.oor_mode_var.set(cfg.get("oor_mode", "highlight"))
        self.enforce_ard_valid_var.set(bool(cfg.get("enforce_ard_valid", False)))
        self.y_mode_var.set(cfg.get("y_mode", "limits"))
        self.y_padding_var.set(int(cfg.get("y_padding", 12)))
        self.x_axis_mode_var.set(cfg.get("x_axis_mode", "samples"))
        if cfg.get("window_samples") in WINDOW_SAMPLES_OPTIONS:
            self.window_samples_var.set(cfg["window_samples"])
        if cfg.get("window_time") in WINDOW_TIME_OPTIONS:
            self.window_time_var.set(cfg["window_time"])

        for key, var in [
            ("show_raw", self.show_raw_var),
            ("show_filtered", self.show_filtered_var),
            ("show_ma", self.show_ma_var),
            ("show_fill", self.show_fill_var),
            ("show_avg", self.show_avg_var),
            ("show_minmax", self.show_minmax_var),
            ("show_limits", self.show_limits_var),
            ("show_zones", self.show_zones_var),
            ("show_dots", self.show_dots_var),
            ("show_grid", self.show_grid_var),
            ("show_trend", self.show_trend_var),
            ("show_smooth", self.show_smooth_var),
            ("show_markers", self.show_markers_var),
            ("show_alarm_lines", self.show_alarm_lines_var),
            ("alarm_enabled", self.alarm_enabled_var),
            ("alarm_sound", self.alarm_sound_var),
            ("alarm_flash", self.alarm_flash_var),
            ("ma_enabled", self.ma_enabled_var),
            ("spike_reject", self.spike_reject_var),
            ("temp_comp", self.temp_comp_var),
            ("sim_allow_oor", self.sim_allow_oor_var),
        ]:
            if key in cfg:
                var.set(bool(cfg[key]))

        self.alarm_mode_var.set(cfg.get("alarm_mode", "outside"))
        self.alarm_low_cm = float(cfg.get("alarm_low_cm", 4.0))
        self.alarm_high_cm = float(cfg.get("alarm_high_cm", 12.0))
        self.median_size_var.set(max(1, min(15, int(cfg.get("median_size", 5)))))
        self.ema_alpha_var.set(max(0.02, min(1.0, float(cfg.get("ema_alpha", 0.22)))))
        self.ma_size_var.set(max(2, min(30, int(cfg.get("ma_size", 7)))))
        self.spike_thresh_var.set(max(1.0, float(cfg.get("spike_thresh", 25.0))))
        self.offset_cm_var.set(float(cfg.get("offset_cm", 0.0)))
        self.scale_var.set(float(cfg.get("scale", 1.0)))
        self.temp_c_var.set(float(cfg.get("temp_c", 20.0)))
        self.sim_wave_var.set(cfg.get("sim_wave", "Hand Sweep"))
        self.sim_speed_var.set(float(cfg.get("sim_speed", 1.0)))
        self.sim_noise_var.set(float(cfg.get("sim_noise", 0.18)))

        self.median_buf = deque(maxlen=self.median_size_var.get())
        self.ma_buf = deque(maxlen=self.ma_size_var.get())
        self.sync_limit_entries_from_cm()
        if not silent:
            self.log_event("Configuration loaded.")
            self.dirty_graph = True

    def reset_defaults(self):
        if not messagebox.askyesno("Reset Defaults", "Reset all limits, filters, and graph options to defaults?"):
            return
        self.unit_var.set("cm")
        self.min_limit_cm = 2.5
        self.max_limit_cm = 14.0
        self.alarm_low_cm = 4.0
        self.alarm_high_cm = 12.0
        self.oor_mode_var.set("highlight")
        self.enforce_ard_valid_var.set(False)
        self.y_mode_var.set("limits")
        self.y_padding_var.set(12)
        self.manual_y_bounds_cm = None
        self.x_axis_mode_var.set("samples")
        self.window_samples_var.set("150")
        self.window_time_var.set("15s")
        self.median_size_var.set(5)
        self.ema_alpha_var.set(0.22)
        self.ma_enabled_var.set(False)
        self.ma_size_var.set(7)
        self.spike_reject_var.set(False)
        self.spike_thresh_var.set(25.0)
        self.offset_cm_var.set(0.0)
        self.scale_var.set(1.0)
        self.temp_comp_var.set(False)
        self.temp_c_var.set(20.0)
        self.show_raw_var.set(True)
        self.show_filtered_var.set(True)
        self.show_ma_var.set(False)
        self.show_fill_var.set(True)
        self.show_avg_var.set(True)
        self.show_minmax_var.set(True)
        self.show_limits_var.set(True)
        self.show_zones_var.set(True)
        self.show_dots_var.set(False)
        self.show_grid_var.set(True)
        self.show_trend_var.set(False)
        self.show_smooth_var.set(False)
        self.show_markers_var.set(True)
        self.show_alarm_lines_var.set(True)
        self.alarm_enabled_var.set(True)
        self.alarm_mode_var.set("outside")
        self.median_buf = deque(maxlen=5)
        self.ma_buf = deque(maxlen=7)
        self.sync_limit_entries_from_cm()
        self.update_filter_labels()
        self.log_event("All settings reset to defaults.")
        self.dirty_graph = True

    # ==========================================
    # STYLING & WIDGET HELPERS
    # ==========================================

    def setup_ttk_styles(self):
        t = self.t
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure(".", background=t["panel"], foreground=t["text"], font=(self.font_ui, 9))
        style.configure("TFrame", background=t["panel"])
        style.configure("TLabel", background=t["panel"], foreground=t["text"])
        style.configure("Card.TFrame", background=t["card"])
        style.configure("Card.TLabel", background=t["card"], foreground=t["text"])
        style.configure("Muted.TLabel", background=t["card"], foreground=t["muted"], font=(self.font_ui, 8))

        style.configure(
            "TNotebook",
            background=t["panel"],
            borderwidth=0,
            tabmargins=[2, 4, 2, 0],
        )
        style.configure(
            "TNotebook.Tab",
            background=t["card_alt"],
            foreground=t["muted"],
            padding=[10, 5],
            borderwidth=0,
            font=(self.font_ui, 9, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", t["accent_dark"]), ("active", t["border"])],
            foreground=[("selected", "#FFFFFF"), ("active", t["text"])],
        )

        style.configure(
            "TCombobox",
            fieldbackground=t["input_bg"],
            background=t["card_alt"],
            foreground=t["text"],
            arrowcolor=t["text"],
            bordercolor=t["border"],
            padding=3,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", t["input_bg"])],
            foreground=[("readonly", t["text"])],
            selectbackground=[("readonly", t["accent_dark"])],
            selectforeground=[("readonly", "#FFFFFF")],
        )

        style.configure(
            "Treeview",
            background=t["canvas"],
            fieldbackground=t["canvas"],
            foreground=t["text"],
            bordercolor=t["border"],
            rowheight=22,
            font=(self.font_mono, 8),
        )
        style.configure(
            "Treeview.Heading",
            background=t["card_alt"],
            foreground=t["text"],
            bordercolor=t["border"],
            font=(self.font_ui, 8, "bold"),
        )
        style.map(
            "Treeview",
            background=[("selected", t["accent_dark"])],
            foreground=[("selected", "#FFFFFF")],
        )

        style.configure(
            "Vertical.TScrollbar",
            background=t["card_alt"],
            troughcolor=t["panel"],
            bordercolor=t["panel"],
            arrowcolor=t["muted"],
        )

    def make_btn(self, parent, text, command, bg=None, fg="#FFFFFF", padx=10, pady=4, font_size=8, width=None):
        t = self.t
        bg = bg or t["card_alt"]
        active_bg = blend_color("#FFFFFF", bg, 0.16)
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=active_bg,
            activeforeground=fg,
            relief="flat",
            bd=0,
            padx=padx,
            pady=pady,
            cursor="hand2",
            font=(self.font_ui, font_size, "bold"),
            highlightthickness=0,
        )
        if width is not None:
            btn.config(width=width)
        return btn

    def make_section_card(self, parent, title):
        t = self.t
        outer = tk.Frame(parent, bg=t["card"], highlightbackground=t["border"], highlightthickness=1)
        outer.pack(fill="x", padx=6, pady=(6, 0))
        tk.Label(
            outer,
            text=title,
            bg=t["card"],
            fg=t["accent"],
            font=(self.font_ui, 8, "bold"),
            anchor="w",
        ).pack(fill="x", padx=10, pady=(7, 3))
        tk.Frame(outer, bg=t["border"], height=1).pack(fill="x", padx=10, pady=(0, 6))
        body = tk.Frame(outer, bg=t["card"])
        body.pack(fill="x", padx=10, pady=(0, 8))
        return body

    def make_entry(self, parent, var, width=8, justify="center"):
        t = self.t
        return tk.Entry(
            parent,
            textvariable=var,
            width=width,
            justify=justify,
            bg=t["input_bg"],
            fg=t["text"],
            insertbackground=t["text"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=t["border"],
            highlightcolor=t["accent"],
            font=(self.font_mono, 9),
        )

    def make_check(self, parent, text, var, command=None, bg=None, fg=None, font_size=8):
        t = self.t
        bg = bg or t["card"]
        fg = fg or t["text"]
        return tk.Checkbutton(
            parent,
            text=text,
            variable=var,
            command=command or self.mark_graph_dirty,
            bg=bg,
            fg=fg,
            selectcolor=t["input_bg"],
            activebackground=bg,
            activeforeground=fg,
            highlightthickness=0,
            bd=0,
            font=(self.font_ui, font_size),
            cursor="hand2",
            anchor="w",
        )

    def make_radio(self, parent, text, var, value, command=None, bg=None, font_size=8):
        t = self.t
        bg = bg or t["card"]
        return tk.Radiobutton(
            parent,
            text=text,
            variable=var,
            value=value,
            command=command or self.mark_graph_dirty,
            bg=bg,
            fg=t["text"],
            selectcolor=t["input_bg"],
            activebackground=bg,
            activeforeground=t["text"],
            highlightthickness=0,
            bd=0,
            font=(self.font_ui, font_size),
            cursor="hand2",
            anchor="w",
        )

    def make_slider(self, parent, var, from_, to, resolution=0.1, command=None, bg=None):
        t = self.t
        bg = bg or t["card"]
        return tk.Scale(
            parent,
            variable=var,
            from_=from_,
            to=to,
            resolution=resolution,
            orient="horizontal",
            showvalue=False,
            bg=bg,
            troughcolor=t["input_bg"],
            activebackground=t["accent"],
            highlightthickness=0,
            bd=0,
            sliderlength=14,
            width=10,
            command=command,
        )

    # ==========================================
    # BUILD UI
    # ==========================================

    def build_ui(self):
        # Clear existing children when rebuilding theme
        for w in self.root.winfo_children():
            w.destroy()

        t = self.t
        self.root.configure(bg=t["bg"])
        self._updating_sliders = False

        # 1. HEADER BAR
        self.build_header()

        # 2. KPI TELEMETRY STRIP
        self.build_kpi_strip()

        # 3. MAIN BODY (Graph left/center + Tabbed Sidebar right)
        self.main_body = tk.Frame(self.root, bg=t["bg"])
        self.main_body.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        # Left/Center: Graph Area + Live Beam Gauge + Status Bar
        self.graph_column = tk.Frame(self.main_body, bg=t["bg"])
        self.graph_column.pack(side="left", fill="both", expand=True)

        self.build_graph_section(self.graph_column)
        self.build_gauge_strip(self.graph_column)
        self.build_status_bar(self.graph_column)

        # Right: Collapsible Tabbed Control Sidebar
        self.sidebar = tk.Frame(
            self.main_body,
            bg=t["panel"],
            width=336,
            highlightbackground=t["border"],
            highlightthickness=1,
        )
        if self.sidebar_visible:
            self.sidebar.pack(side="right", fill="y", padx=(10, 0))
        self.sidebar.pack_propagate(False)
        self.build_sidebar(self.sidebar)

        self.sync_limit_entries_from_cm()
        self.update_filter_labels()
        self.dirty_graph = True
        self.dirty_table = True
        self.dirty_hist = True
        self.root.after(20, self.refresh_all_views)

    def build_header(self):
        t = self.t
        header = tk.Frame(
            self.root,
            bg=t["panel"],
            height=52,
            highlightbackground=t["border"],
            highlightthickness=1,
        )
        header.pack(fill="x", side="top")
        header.pack_propagate(False)

        # Brand
        brand = tk.Frame(header, bg=t["panel"])
        brand.pack(side="left", padx=(12, 10))
        tk.Label(
            brand,
            text="SMART ULTRASONIC LAB",
            bg=t["panel"],
            fg=t["text"],
            font=(self.font_ui, 12, "bold"),
        ).pack(side="left")
        tk.Label(
            brand,
            text="HC-SR04",
            bg=t["accent_dark"],
            fg="#FFFFFF",
            font=(self.font_ui, 7, "bold"),
            padx=5,
            pady=2,
        ).pack(side="left", padx=(7, 0))

        # Divider
        tk.Frame(header, bg=t["border"], width=1).pack(side="left", fill="y", pady=10, padx=6)

        # Serial Port controls
        conn = tk.Frame(header, bg=t["panel"])
        conn.pack(side="left", padx=2)
        tk.Label(conn, text="PORT", bg=t["panel"], fg=t["muted"], font=(self.font_ui, 7, "bold")).pack(side="left", padx=(0, 3))
        self.port_combo = ttk.Combobox(conn, width=11, state="readonly")
        self.port_combo.pack(side="left", padx=2)

        tk.Label(conn, text="BAUD", bg=t["panel"], fg=t["muted"], font=(self.font_ui, 7, "bold")).pack(side="left", padx=(6, 3))
        self.baud_combo = ttk.Combobox(conn, width=7, state="readonly", textvariable=self.baud_var, values=BAUD_OPTIONS)
        self.baud_combo.pack(side="left", padx=2)

        self.make_btn(conn, "Refresh", self.refresh_ports, bg=t["card_alt"], fg=t["text"], padx=7, pady=4).pack(side="left", padx=3)
        self.connect_btn = self.make_btn(
            conn,
            "DISCONNECT" if self.connected else "CONNECT",
            self.toggle_connect,
            bg=t["red"] if self.connected else t["green"],
            padx=10,
            pady=4,
        )
        self.connect_btn.pack(side="left", padx=3)

        # Divider
        tk.Frame(header, bg=t["border"], width=1).pack(side="left", fill="y", pady=10, padx=6)

        # Quick Actions
        actions = tk.Frame(header, bg=t["panel"])
        actions.pack(side="left", padx=2)
        self.sim_btn = self.make_btn(
            actions,
            "STOP SIM" if self.simulating else "SIM",
            self.toggle_simulation,
            bg=t["amber"] if self.simulating else t["purple"],
            padx=9,
            pady=4,
        )
        self.sim_btn.pack(side="left", padx=2)

        self.pause_btn = self.make_btn(
            actions,
            "RESUME" if self.paused else "PAUSE",
            self.toggle_pause,
            bg=t["amber"] if self.paused else t["card_alt"],
            fg="#FFFFFF" if self.paused else t["text"],
            padx=8,
            pady=4,
        )
        self.pause_btn.pack(side="left", padx=2)

        self.make_btn(actions, "CLEAR", self.clear_data, bg=t["card_alt"], fg=t["text"], padx=8, pady=4).pack(side="left", padx=2)
        self.make_btn(actions, "CSV", self.export_csv, bg=t["accent_dark"], padx=8, pady=4).pack(side="left", padx=2)
        self.make_btn(actions, "PNG", self.export_png, bg=t["accent_dark"], padx=8, pady=4).pack(side="left", padx=2)

        # Right status & theme/panel toggles
        right = tk.Frame(header, bg=t["panel"])
        right.pack(side="right", padx=10)

        self.panel_toggle_btn = self.make_btn(
            right,
            "Hide Panel" if self.sidebar_visible else "Show Panel",
            self.toggle_sidebar,
            bg=t["card_alt"],
            fg=t["text"],
            padx=8,
            pady=4,
        )
        self.panel_toggle_btn.pack(side="right", padx=(6, 0))

        self.theme_btn = self.make_btn(
            right,
            "Light" if self.theme_name == "dark" else "Dark",
            self.toggle_theme,
            bg=t["card_alt"],
            fg=t["text"],
            padx=7,
            pady=4,
        )
        self.theme_btn.pack(side="right", padx=3)

        self.rec_badge = tk.Label(
            right,
            text="REC 0",
            bg=t["red"] if self.recording else t["panel"],
            fg="#FFFFFF" if self.recording else t["dim"],
            font=(self.font_ui, 7, "bold"),
            padx=6,
            pady=2,
        )
        self.rec_badge.pack(side="right", padx=4)

        self.rate_label = tk.Label(
            right,
            text="0.0 Hz",
            bg=t["panel"],
            fg=t["muted"],
            font=(self.font_mono, 8, "bold"),
        )
        self.rate_label.pack(side="right", padx=6)

        self.status_pill = tk.Label(
            right,
            text="SIMULATION" if self.simulating else ("CONNECTED" if self.connected else "DISCONNECTED"),
            bg=t["purple"] if self.simulating else (t["green"] if self.connected else t["red"]),
            fg="#FFFFFF",
            font=(self.font_ui, 7, "bold"),
            padx=8,
            pady=3,
        )
        self.status_pill.pack(side="right", padx=4)

    def build_kpi_strip(self):
        t = self.t
        strip = tk.Frame(self.root, bg=t["bg"])
        strip.pack(fill="x", padx=10, pady=8)
        for i in range(6):
            strip.grid_columnconfigure(i, weight=1, uniform="kpi")

        def make_kpi(col, title, default_val, sub_default, accent_color):
            card = tk.Frame(
                strip,
                bg=t["card"],
                highlightbackground=t["border"],
                highlightthickness=1,
            )
            card.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 4, 0 if col == 5 else 4))
            bar = tk.Frame(card, bg=accent_color, height=3)
            bar.pack(fill="x", side="top")
            top = tk.Frame(card, bg=t["card"])
            top.pack(fill="x", padx=10, pady=(5, 0))
            tk.Label(top, text=title, bg=t["card"], fg=t["muted"], font=(self.font_ui, 7, "bold")).pack(side="left")
            val_lbl = tk.Label(
                card,
                text=default_val,
                bg=t["card"],
                fg=accent_color,
                font=(self.font_mono, 15, "bold"),
                anchor="w",
            )
            val_lbl.pack(fill="x", padx=10, pady=(1, 0))
            sub_lbl = tk.Label(
                card,
                text=sub_default,
                bg=t["card"],
                fg=t["dim"],
                font=(self.font_ui, 7),
                anchor="w",
            )
            sub_lbl.pack(fill="x", padx=10, pady=(0, 6))
            return card, bar, val_lbl, sub_lbl

        self.kpi_live_card, self.kpi_live_bar, self.kpi_live_val, self.kpi_live_sub = make_kpi(
            0, "LIVE DISTANCE", "--- cm", "Waiting for signal...", t["green"]
        )
        _, _, self.kpi_minmax_val, self.kpi_minmax_sub = make_kpi(
            1, "SESSION MIN / MAX", "--- / ---", "Span: ---", t["accent"]
        )
        _, _, self.kpi_avg_val, self.kpi_avg_sub = make_kpi(
            2, "AVERAGE (MEAN)", "--- cm", "Target mid: ---", t["amber"]
        )
        _, _, self.kpi_std_val, self.kpi_std_sub = make_kpi(
            3, "STD DEV (JITTER σ)", "--- cm", "Stability: ---", t["purple"]
        )
        _, _, self.kpi_echo_val, self.kpi_echo_sub = make_kpi(
            4, "ECHO / RAW", "--- µs", "Raw: --- | ARD: ---", t["accent"]
        )
        self.kpi_zone_card, self.kpi_zone_bar, self.kpi_zone_val, self.kpi_zone_sub = make_kpi(
            5, "LIMIT STATUS", "IDLE", "Range: ---", t["green"]
        )

    def build_graph_section(self, parent):
        t = self.t
        panel = tk.Frame(
            parent,
            bg=t["panel"],
            highlightbackground=t["border"],
            highlightthickness=1,
        )
        panel.pack(fill="both", expand=True)

        # Toolbar Row 1: Axes, Window, Zoom, Tools
        tb1 = tk.Frame(panel, bg=t["card"], height=36)
        tb1.pack(fill="x", side="top")
        tb1.pack_propagate(False)

        tk.Label(tb1, text="VIEW:", bg=t["card"], fg=t["muted"], font=(self.font_ui, 7, "bold")).pack(side="left", padx=(10, 4))
        self.xmode_combo = ttk.Combobox(
            tb1,
            width=8,
            state="readonly",
            textvariable=self.x_axis_mode_var,
            values=["samples", "time"],
        )
        self.xmode_combo.pack(side="left", padx=2)
        self.xmode_combo.bind("<<ComboboxSelected>>", self._on_x_mode_change)

        self.win_samples_combo = ttk.Combobox(
            tb1,
            width=6,
            state="readonly",
            textvariable=self.window_samples_var,
            values=WINDOW_SAMPLES_OPTIONS,
        )
        self.win_samples_combo.bind("<<ComboboxSelected>>", lambda _e: self.mark_graph_dirty())

        self.win_time_combo = ttk.Combobox(
            tb1,
            width=5,
            state="readonly",
            textvariable=self.window_time_var,
            values=WINDOW_TIME_OPTIONS,
        )
        self.win_time_combo.bind("<<ComboboxSelected>>", lambda _e: self.mark_graph_dirty())

        if self.x_axis_mode_var.get() == "samples":
            self.win_samples_combo.pack(side="left", padx=2)
        else:
            self.win_time_combo.pack(side="left", padx=2)

        tk.Frame(tb1, bg=t["border"], width=1).pack(side="left", fill="y", pady=7, padx=7)

        tk.Label(tb1, text="Y-SCALE:", bg=t["card"], fg=t["muted"], font=(self.font_ui, 7, "bold")).pack(side="left", padx=(0, 4))
        self.make_btn(tb1, "Fit Limits", lambda: self.set_y_mode("limits"), bg=t["card_alt"], fg=t["text"], padx=7, pady=2, font_size=7).pack(side="left", padx=2)
        self.make_btn(tb1, "Auto Data", lambda: self.set_y_mode("auto"), bg=t["card_alt"], fg=t["text"], padx=7, pady=2, font_size=7).pack(side="left", padx=2)
        self.make_btn(tb1, "+", lambda: self.zoom_y(0.75), bg=t["card_alt"], fg=t["text"], padx=7, pady=2, font_size=8).pack(side="left", padx=2)
        self.make_btn(tb1, "−", lambda: self.zoom_y(1.33), bg=t["card_alt"], fg=t["text"], padx=7, pady=2, font_size=8).pack(side="left", padx=2)
        self.make_btn(tb1, "Reset", self.reset_graph_view, bg=t["card_alt"], fg=t["text"], padx=7, pady=2, font_size=7).pack(side="left", padx=2)

        # Right side tools
        self.focus_btn = self.make_btn(
            tb1,
            "Exit Full" if self.focus_mode else "Full Graph",
            self.toggle_focus_mode,
            bg=t["accent_dark"] if self.focus_mode else t["card_alt"],
            fg="#FFFFFF" if self.focus_mode else t["text"],
            padx=8,
            pady=2,
            font_size=7,
        )
        self.focus_btn.pack(side="right", padx=(3, 8))

        self.measure_btn = self.make_btn(
            tb1,
            "Measure Δ",
            self.toggle_measure_mode,
            bg=t["amber"] if self.measure_mode.get() else t["card_alt"],
            fg="#FFFFFF" if self.measure_mode.get() else t["text"],
            padx=8,
            pady=2,
            font_size=7,
        )
        self.measure_btn.pack(side="right", padx=2)

        self.make_btn(tb1, "Pin Marker", self.add_marker_now, bg=t["card_alt"], fg=t["text"], padx=8, pady=2, font_size=7).pack(side="right", padx=2)
        self.make_btn(tb1, "Clear Pins", self.clear_markers, bg=t["card_alt"], fg=t["text"], padx=6, pady=2, font_size=7).pack(side="right", padx=2)

        # Toolbar Row 2: Layer Toggles
        tb2 = tk.Frame(panel, bg=t["panel"], height=28)
        tb2.pack(fill="x", side="top", padx=8, pady=(2, 0))
        tk.Label(tb2, text="LAYERS:", bg=t["panel"], fg=t["muted"], font=(self.font_ui, 7, "bold")).pack(side="left", padx=(2, 4))

        for label, var in [
            ("Raw", self.show_raw_var),
            ("Filtered", self.show_filtered_var),
            ("MA", self.show_ma_var),
            ("Fill", self.show_fill_var),
            ("Limits", self.show_limits_var),
            ("Zones", self.show_zones_var),
            ("Alarm", self.show_alarm_lines_var),
            ("Avg", self.show_avg_var),
            ("Min/Max", self.show_minmax_var),
            ("Trend", self.show_trend_var),
            ("Dots", self.show_dots_var),
            ("Smooth", self.show_smooth_var),
            ("Grid", self.show_grid_var),
            ("Pins", self.show_markers_var),
        ]:
            self.make_check(tb2, label, var, bg=t["panel"], font_size=7).pack(side="left", padx=3)

        # Subtle live range readout on right of tb2
        self.range_chip = tk.Label(
            tb2,
            text="",
            bg=t["panel"],
            fg=t["green"],
            font=(self.font_mono, 7, "bold"),
        )
        self.range_chip.pack(side="right", padx=6)

        # Main Canvas
        self.canvas = tk.Canvas(
            panel,
            bg=t["canvas"],
            highlightthickness=0,
            cursor="crosshair",
        )
        self.canvas.pack(fill="both", expand=True, padx=6, pady=(4, 6))

        # Bind canvas interactions
        self.canvas.bind("<Configure>", lambda _e: self.mark_graph_dirty())
        self.canvas.bind("<Motion>", self.on_canvas_motion)
        self.canvas.bind("<Leave>", self.on_canvas_leave)
        self.canvas.bind("<ButtonPress-1>", self.on_canvas_down)
        self.canvas.bind("<B1-Motion>", self.on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_canvas_up)
        self.canvas.bind("<Double-Button-1>", lambda _e: self.reset_graph_view())
        self.canvas.bind("<MouseWheel>", self.on_canvas_wheel)
        self.canvas.bind("<Button-3>", self.on_canvas_right_click)

        # Context menu
        self.graph_menu = tk.Menu(self.root, tearoff=0, bg=t["card"], fg=t["text"], activebackground=t["accent_dark"], activeforeground="#FFFFFF")
        self.graph_menu.add_command(label="Pin Marker Here", command=self.add_marker_at_hover)
        self.graph_menu.add_command(label="Clear All Markers", command=self.clear_markers)
        self.graph_menu.add_separator()
        self.graph_menu.add_command(label="Fit to Limits", command=lambda: self.set_y_mode("limits"))
        self.graph_menu.add_command(label="Auto-Fit Data", command=lambda: self.set_y_mode("auto"))
        self.graph_menu.add_command(label="Reset View", command=self.reset_graph_view)
        self.graph_menu.add_separator()
        self.graph_menu.add_command(label="Save Graph PNG...", command=self.export_png)
        self.graph_menu.add_command(label="Export CSV...", command=self.export_csv)
        self.graph_menu.add_command(label="Copy Stats Summary", command=self.copy_stats_clipboard)
        self.graph_menu.add_separator()
        self.graph_menu.add_command(label="Clear Session Data", command=self.clear_data)

    def build_gauge_strip(self, parent):
        t = self.t
        frame = tk.Frame(
            parent,
            bg=t["panel"],
            height=58,
            highlightbackground=t["border"],
            highlightthickness=1,
        )
        frame.pack(fill="x", pady=(6, 0))
        frame.pack_propagate(False)
        self.gauge_canvas = tk.Canvas(frame, bg=t["canvas"], highlightthickness=0)
        self.gauge_canvas.pack(fill="both", expand=True, padx=4, pady=4)
        self.gauge_canvas.bind("<Configure>", lambda _e: self.draw_gauge())

    def build_status_bar(self, parent):
        t = self.t
        bar = tk.Frame(parent, bg=t["bg"], height=22)
        bar.pack(fill="x", pady=(3, 0))
        bar.pack_propagate(False)

        self.status_left = tk.Label(
            bar,
            text="Ready  |  Tip: Drag START / END limit lines directly on the graph, scroll wheel to zoom Y, Space to pause.",
            bg=t["bg"],
            fg=t["muted"],
            font=(self.font_ui, 7),
            anchor="w",
        )
        self.status_left.pack(side="left", fill="x", expand=True)

        self.status_right = tk.Label(
            bar,
            text="Samples: 0  |  Invalid: 0  |  Spikes: 0",
            bg=t["bg"],
            fg=t["muted"],
            font=(self.font_mono, 7),
            anchor="e",
        )
        self.status_right.pack(side="right")

    # ==========================================
    # SIDEBAR TABS
    # ==========================================

    def build_sidebar(self, parent):
        t = self.t
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill="both", expand=True, padx=2, pady=2)

        def make_scrollable_tab(tab_title):
            outer = tk.Frame(self.notebook, bg=t["panel"])
            self.notebook.add(outer, text=tab_title)
            cv = tk.Canvas(outer, bg=t["panel"], highlightthickness=0)
            sb = ttk.Scrollbar(outer, orient="vertical", command=cv.yview)
            inner = tk.Frame(cv, bg=t["panel"])
            win_id = cv.create_window((0, 0), window=inner, anchor="nw")

            def _on_inner(_e):
                cv.configure(scrollregion=cv.bbox("all"))

            def _on_cv(e):
                cv.itemconfigure(win_id, width=e.width)

            inner.bind("<Configure>", _on_inner)
            cv.bind("<Configure>", _on_cv)
            cv.configure(yscrollcommand=sb.set)
            cv.pack(side="left", fill="both", expand=True)
            sb.pack(side="right", fill="y")

            def _wheel(e):
                cv.yview_scroll(int(-1 * (e.delta / 120)), "units")

            cv.bind("<Enter>", lambda _e: cv.bind_all("<MouseWheel>", _wheel))
            cv.bind("<Leave>", lambda _e: cv.unbind_all("<MouseWheel>"))
            # Re-bind canvas wheel cleanly when leaving sidebar
            return inner

        tab_limits = make_scrollable_tab("Limits")
        tab_signal = make_scrollable_tab("Signal")
        tab_record = make_scrollable_tab("Record")
        tab_log = tk.Frame(self.notebook, bg=t["panel"])
        self.notebook.add(tab_log, text="Log")

        self.build_limits_tab(tab_limits)
        self.build_signal_tab(tab_signal)
        self.build_record_tab(tab_record)
        self.build_log_tab(tab_log)

    def build_limits_tab(self, parent):
        t = self.t

        # 1. Start / End Distance Range
        b = self.make_section_card(parent, "DISTANCE LIMITS (START → END)")

        tk.Label(
            b,
            text="Set where measurement starts & ends (or drag lines on graph):",
            bg=t["card"],
            fg=t["muted"],
            font=(self.font_ui, 7),
            wraplength=280,
            justify="left",
        ).pack(fill="x", pady=(0, 6))

        # Min (Start)
        r_min = tk.Frame(b, bg=t["card"])
        r_min.pack(fill="x", pady=2)
        tk.Label(r_min, text="Start (Min):", bg=t["card"], fg=t["green"], font=(self.font_ui, 8, "bold"), width=10, anchor="w").pack(side="left")
        self.make_btn(r_min, "−", lambda: self.nudge_limit("min", -1), bg=t["card_alt"], fg=t["text"], padx=6, pady=1, font_size=8).pack(side="left", padx=2)
        e_min = self.make_entry(r_min, self.min_limit_var, width=8)
        e_min.pack(side="left", padx=2)
        e_min.bind("<Return>", lambda _e: self.apply_limits_from_entries())
        self.make_btn(r_min, "+", lambda: self.nudge_limit("min", 1), bg=t["card_alt"], fg=t["text"], padx=6, pady=1, font_size=8).pack(side="left", padx=2)
        self.min_unit_lbl = tk.Label(r_min, text=self.unit_label(), bg=t["card"], fg=t["muted"], font=(self.font_ui, 8))
        self.min_unit_lbl.pack(side="left", padx=3)

        self.min_slider = tk.Scale(
            b,
            from_=0.0,
            to=400.0,
            resolution=0.5,
            orient="horizontal",
            showvalue=False,
            bg=t["card"],
            troughcolor=t["input_bg"],
            activebackground=t["green"],
            highlightthickness=0,
            bd=0,
            sliderlength=14,
            width=10,
            command=self._on_min_slider,
        )
        self.min_slider.pack(fill="x", pady=(0, 5))

        # Max (End)
        r_max = tk.Frame(b, bg=t["card"])
        r_max.pack(fill="x", pady=2)
        tk.Label(r_max, text="End (Max):", bg=t["card"], fg=t["accent"], font=(self.font_ui, 8, "bold"), width=10, anchor="w").pack(side="left")
        self.make_btn(r_max, "−", lambda: self.nudge_limit("max", -1), bg=t["card_alt"], fg=t["text"], padx=6, pady=1, font_size=8).pack(side="left", padx=2)
        e_max = self.make_entry(r_max, self.max_limit_var, width=8)
        e_max.pack(side="left", padx=2)
        e_max.bind("<Return>", lambda _e: self.apply_limits_from_entries())
        self.make_btn(r_max, "+", lambda: self.nudge_limit("max", 1), bg=t["card_alt"], fg=t["text"], padx=6, pady=1, font_size=8).pack(side="left", padx=2)
        self.max_unit_lbl = tk.Label(r_max, text=self.unit_label(), bg=t["card"], fg=t["muted"], font=(self.font_ui, 8))
        self.max_unit_lbl.pack(side="left", padx=3)

        self.max_slider = tk.Scale(
            b,
            from_=1.0,
            to=400.0,
            resolution=0.5,
            orient="horizontal",
            showvalue=False,
            bg=t["card"],
            troughcolor=t["input_bg"],
            activebackground=t["accent"],
            highlightthickness=0,
            bd=0,
            sliderlength=14,
            width=10,
            command=self._on_max_slider,
        )
        self.max_slider.pack(fill="x", pady=(0, 6))

        btn_row = tk.Frame(b, bg=t["card"])
        btn_row.pack(fill="x", pady=(2, 4))
        self.make_btn(btn_row, "Apply Limits", self.apply_limits_from_entries, bg=t["green"], padx=10, pady=4).pack(side="left", fill="x", expand=True, padx=(0, 3))
        self.make_btn(btn_row, "Fit Graph", lambda: self.set_y_mode("limits"), bg=t["accent_dark"], padx=8, pady=4).pack(side="left", padx=(3, 0))

        self.limit_error_lbl = tk.Label(b, text="", bg=t["card"], fg=t["red"], font=(self.font_ui, 7), anchor="w")
        self.limit_error_lbl.pack(fill="x")

        # Presets
        tk.Label(b, text="Quick Range Presets (cm):", bg=t["card"], fg=t["muted"], font=(self.font_ui, 7, "bold"), anchor="w").pack(fill="x", pady=(4, 2))
        pg = tk.Frame(b, bg=t["card"])
        pg.pack(fill="x")
        for idx, (lbl, lo, hi) in enumerate([
            ("2.5–14", 2.5, 14.0),
            ("2–30", 2.0, 30.0),
            ("2–50", 2.0, 50.0),
            ("5–150", 5.0, 150.0),
            ("10–250", 10.0, 250.0),
            ("2–400", 2.0, 400.0),
        ]):
            r, c = divmod(idx, 3)
            pg.grid_columnconfigure(c, weight=1)
            self.make_btn(
                pg, lbl, lambda a=lo, z=hi: self.set_limits_cm(a, z, fit=True),
                bg=t["card_alt"], fg=t["text"], padx=4, pady=3, font_size=7,
            ).grid(row=r, column=c, sticky="ew", padx=2, pady=2)

        # Out-of-range behavior
        b2 = self.make_section_card(parent, "OUT-OF-RANGE & ARDUINO VALID")
        self.make_radio(b2, "Highlight & Keep (show red markers)", self.oor_mode_var, "highlight").pack(fill="x", pady=1)
        self.make_radio(b2, "Auto-Expand Graph to show full wave", self.oor_mode_var, "expand").pack(fill="x", pady=1)
        self.make_radio(b2, "Ignore / Drop samples outside limits", self.oor_mode_var, "ignore").pack(fill="x", pady=1)
        tk.Frame(b2, bg=t["border"], height=1).pack(fill="x", pady=5)
        self.make_check(b2, "Enforce Arduino VALID flag (<= 15 cm)", self.enforce_ard_valid_var).pack(fill="x")
        tk.Label(
            b2,
            text="Note: Your .ino sets VALID=0 above 15 cm. Leave unchecked to use any custom range up to 400 cm.",
            bg=t["card"],
            fg=t["dim"],
            font=(self.font_ui, 7),
            wraplength=275,
            justify="left",
        ).pack(fill="x", pady=(2, 0))

        # Y-Axis Graph Bounds
        b3 = self.make_section_card(parent, "GRAPH Y-AXIS SCALE")
        ym_row = tk.Frame(b3, bg=t["card"])
        ym_row.pack(fill="x")
        self.make_radio(ym_row, "Limits", self.y_mode_var, "limits", command=lambda: self.set_y_mode("limits")).pack(side="left")
        self.make_radio(ym_row, "Auto", self.y_mode_var, "auto", command=lambda: self.set_y_mode("auto")).pack(side="left", padx=8)
        self.make_radio(ym_row, "Manual", self.y_mode_var, "manual", command=self.apply_manual_y).pack(side="left")

        man_row = tk.Frame(b3, bg=t["card"])
        man_row.pack(fill="x", pady=(5, 2))
        tk.Label(man_row, text="Y Min:", bg=t["card"], fg=t["muted"], font=(self.font_ui, 8)).pack(side="left")
        self.make_entry(man_row, self.y_manual_min_var, width=6).pack(side="left", padx=(3, 8))
        tk.Label(man_row, text="Y Max:", bg=t["card"], fg=t["muted"], font=(self.font_ui, 8)).pack(side="left")
        self.make_entry(man_row, self.y_manual_max_var, width=6).pack(side="left", padx=(3, 6))
        self.make_btn(man_row, "Set", self.apply_manual_y, bg=t["accent_dark"], padx=6, pady=2, font_size=7).pack(side="left")

        pad_row = tk.Frame(b3, bg=t["card"])
        pad_row.pack(fill="x", pady=(4, 0))
        self.pad_lbl = tk.Label(pad_row, text=f"Padding: {self.y_padding_var.get()}%", bg=t["card"], fg=t["muted"], font=(self.font_ui, 7))
        pad_row.pack_configure()
        self.pad_lbl.pack(side="left")
        self.make_slider(pad_row, self.y_padding_var, 0, 35, 1, command=self._on_pad_change).pack(side="right", fill="x", expand=True, padx=(8, 0))

        # Alarm / Threshold Zone
        b4 = self.make_section_card(parent, "ALERT / ALARM ZONE")
        ar1 = tk.Frame(b4, bg=t["card"])
        ar1.pack(fill="x")
        self.make_check(ar1, "Enable Alarm", self.alarm_enabled_var).pack(side="left")
        self.make_check(ar1, "Beep", self.alarm_sound_var).pack(side="left", padx=8)
        self.make_check(ar1, "Flash", self.alarm_flash_var).pack(side="left")

        mode_row = tk.Frame(b4, bg=t["card"])
        mode_row.pack(fill="x", pady=(4, 2))
        tk.Label(mode_row, text="Condition:", bg=t["card"], fg=t["muted"], font=(self.font_ui, 8)).pack(side="left")
        am = ttk.Combobox(
            mode_row,
            width=16,
            state="readonly",
            textvariable=self.alarm_mode_var,
            values=["outside", "low", "high", "inside"],
        )
        am.pack(side="left", padx=6)
        am.bind("<<ComboboxSelected>>", lambda _e: self.mark_graph_dirty())

        th_row = tk.Frame(b4, bg=t["card"])
        th_row.pack(fill="x", pady=(4, 2))
        tk.Label(th_row, text="Low:", bg=t["card"], fg=t["amber"], font=(self.font_ui, 8, "bold")).pack(side="left")
        self.make_entry(th_row, self.alarm_low_var, width=6).pack(side="left", padx=(3, 8))
        tk.Label(th_row, text="High:", bg=t["card"], fg=t["amber"], font=(self.font_ui, 8, "bold")).pack(side="left")
        self.make_entry(th_row, self.alarm_high_var, width=6).pack(side="left", padx=(3, 6))
        self.make_btn(th_row, "Apply", self.apply_alarm_thresholds, bg=t["amber"], padx=6, pady=2, font_size=7).pack(side="left")

        cnt_row = tk.Frame(b4, bg=t["card"])
        cnt_row.pack(fill="x", pady=(4, 0))
        self.alarm_count_lbl = tk.Label(cnt_row, text="Triggers: 0", bg=t["card"], fg=t["muted"], font=(self.font_mono, 8, "bold"))
        self.alarm_count_lbl.pack(side="left")
        self.make_btn(cnt_row, "Reset Counter", self.reset_alarm_counter, bg=t["card_alt"], fg=t["text"], padx=6, pady=2, font_size=7).pack(side="right")

    def build_signal_tab(self, parent):
        t = self.t

        # Unit selection
        bu = self.make_section_card(parent, "DISPLAY UNIT")
        ug = tk.Frame(bu, bg=t["card"])
        ug.pack(fill="x")
        for u in ["cm", "mm", "m", "in"]:
            self.make_radio(ug, u, self.unit_var, u, command=self.on_unit_change, font_size=9).pack(side="left", expand=True)

        # Filtering
        bf = self.make_section_card(parent, "NOISE FILTERING")

        # Presets
        fp = tk.Frame(bf, bg=t["card"])
        fp.pack(fill="x", pady=(0, 6))
        for name, med, ema, ma_on, spike_on in [
            ("Raw", 1, 1.0, False, False),
            ("Fast", 3, 0.45, False, False),
            ("Balanced", 5, 0.22, False, False),
            ("Smooth", 9, 0.12, True, True),
        ]:
            self.make_btn(
                fp, name,
                lambda m=med, e=ema, ma=ma_on, sp=spike_on: self.apply_filter_preset(m, e, ma, sp),
                bg=t["card_alt"], fg=t["text"], padx=5, pady=3, font_size=7,
            ).pack(side="left", expand=True, fill="x", padx=2)

        self.med_lbl = tk.Label(bf, text="", bg=t["card"], fg=t["text"], font=(self.font_ui, 8), anchor="w")
        self.med_lbl.pack(fill="x")
        self.make_slider(bf, self.median_size_var, 1, 15, 2, command=self._on_median_change).pack(fill="x", pady=(0, 5))

        self.ema_lbl = tk.Label(bf, text="", bg=t["card"], fg=t["text"], font=(self.font_ui, 8), anchor="w")
        self.ema_lbl.pack(fill="x")
        self.make_slider(bf, self.ema_alpha_var, 0.04, 1.0, 0.02, command=lambda _v: self.update_filter_labels()).pack(fill="x", pady=(0, 5))

        ma_top = tk.Frame(bf, bg=t["card"])
        ma_top.pack(fill="x")
        self.make_check(ma_top, "Moving Average", self.ma_enabled_var, command=self._on_ma_toggle).pack(side="left")
        self.ma_lbl = tk.Label(ma_top, text="", bg=t["card"], fg=t["muted"], font=(self.font_mono, 8))
        self.ma_lbl.pack(side="right")
        self.make_slider(bf, self.ma_size_var, 2, 30, 1, command=self._on_ma_size_change).pack(fill="x", pady=(0, 5))

        sp_top = tk.Frame(bf, bg=t["card"])
        sp_top.pack(fill="x")
        self.make_check(sp_top, "Spike Rejector", self.spike_reject_var).pack(side="left")
        self.spike_lbl = tk.Label(sp_top, text="", bg=t["card"], fg=t["muted"], font=(self.font_mono, 8))
        self.spike_lbl.pack(side="right")
        self.make_slider(bf, self.spike_thresh_var, 1.0, 100.0, 1.0, command=lambda _v: self.update_filter_labels()).pack(fill="x")

        # Calibration & Temperature Compensation
        bc = self.make_section_card(parent, "CALIBRATION & SPEED OF SOUND")
        off_r = tk.Frame(bc, bg=t["card"])
        off_r.pack(fill="x", pady=2)
        tk.Label(off_r, text="Zero Offset (cm):", bg=t["card"], fg=t["muted"], font=(self.font_ui, 8), width=15, anchor="w").pack(side="left")
        self.make_entry(off_r, self.offset_cm_var, width=8).pack(side="left", padx=3)
        self.make_btn(off_r, "Tare", self.tare_current, bg=t["accent_dark"], padx=6, pady=2, font_size=7).pack(side="left", padx=3)

        sc_r = tk.Frame(bc, bg=t["card"])
        sc_r.pack(fill="x", pady=2)
        tk.Label(sc_r, text="Scale Factor:", bg=t["card"], fg=t["muted"], font=(self.font_ui, 8), width=15, anchor="w").pack(side="left")
        self.make_entry(sc_r, self.scale_var, width=8).pack(side="left", padx=3)
        self.make_btn(sc_r, "1.0", lambda: self.scale_var.set(1.0), bg=t["card_alt"], fg=t["text"], padx=6, pady=2, font_size=7).pack(side="left", padx=3)

        tk.Frame(bc, bg=t["border"], height=1).pack(fill="x", pady=5)
        self.make_check(bc, "Ambient Temp Compensation", self.temp_comp_var, command=self.update_filter_labels).pack(fill="x")
        tc_r = tk.Frame(bc, bg=t["card"])
        tc_r.pack(fill="x", pady=(2, 0))
        tk.Label(tc_r, text="Temp (°C):", bg=t["card"], fg=t["muted"], font=(self.font_ui, 8)).pack(side="left")
        self.make_entry(tc_r, self.temp_c_var, width=6).pack(side="left", padx=4)
        self.sos_lbl = tk.Label(tc_r, text="c = 343.4 m/s", bg=t["card"], fg=t["accent"], font=(self.font_mono, 8))
        self.sos_lbl.pack(side="right")

        # Connection extras
        bx = self.make_section_card(parent, "CONNECTION OPTIONS")
        self.make_check(bx, "Auto-reconnect if USB drops", self.auto_reconnect).pack(fill="x")
        self.make_btn(bx, "Reset Session Statistics", self.reset_stats, bg=t["card_alt"], fg=t["text"], pady=4).pack(fill="x", pady=(6, 0))

    def build_record_tab(self, parent):
        t = self.t

        # Live CSV recording
        br = self.make_section_card(parent, "LIVE CSV RECORDING")
        self.rec_btn = self.make_btn(
            br,
            "Stop Recording" if self.recording else "Start Live Recording",
            self.toggle_recording,
            bg=t["red"] if self.recording else t["green"],
            pady=6,
        )
        self.rec_btn.pack(fill="x")
        self.rec_status_lbl = tk.Label(
            br,
            text="Not recording",
            bg=t["card"],
            fg=t["muted"],
            font=(self.font_mono, 7),
            wraplength=280,
            justify="left",
            anchor="w",
        )
        self.rec_status_lbl.pack(fill="x", pady=(5, 0))

        # Snapshots & Reports
        be = self.make_section_card(parent, "EXPORT & REPORTS")
        self.make_btn(be, "Export Full Session CSV", self.export_csv, bg=t["accent_dark"], pady=5).pack(fill="x", pady=2)
        self.make_btn(be, "Export Graph Image (PNG)", self.export_png, bg=t["accent_dark"], pady=5).pack(fill="x", pady=2)
        self.make_btn(be, "Export Statistics Report (TXT)", self.export_stats_report, bg=t["card_alt"], fg=t["text"], pady=5).pack(fill="x", pady=2)
        self.make_btn(be, "Copy Summary to Clipboard", self.copy_stats_clipboard, bg=t["card_alt"], fg=t["text"], pady=4).pack(fill="x", pady=2)

        # Simulation Lab
        bs = self.make_section_card(parent, "SIMULATION GENERATOR")
        wr = tk.Frame(bs, bg=t["card"])
        wr.pack(fill="x", pady=2)
        tk.Label(wr, text="Waveform:", bg=t["card"], fg=t["muted"], font=(self.font_ui, 8)).pack(side="left")
        ttk.Combobox(
            wr,
            width=15,
            state="readonly",
            textvariable=self.sim_wave_var,
            values=["Hand Sweep", "Sine Wave", "Step Response", "Ramp Saw", "Noisy Glitch", "Static + Drift"],
        ).pack(side="right")

        sr = tk.Frame(bs, bg=t["card"])
        sr.pack(fill="x", pady=(4, 0))
        tk.Label(sr, text="Speed:", bg=t["card"], fg=t["muted"], font=(self.font_ui, 8), width=7, anchor="w").pack(side="left")
        self.make_slider(sr, self.sim_speed_var, 0.2, 3.0, 0.1).pack(side="right", fill="x", expand=True)

        nr = tk.Frame(bs, bg=t["card"])
        nr.pack(fill="x", pady=(2, 2))
        tk.Label(nr, text="Noise:", bg=t["card"], fg=t["muted"], font=(self.font_ui, 8), width=7, anchor="w").pack(side="left")
        self.make_slider(nr, self.sim_noise_var, 0.0, 2.0, 0.05).pack(side="right", fill="x", expand=True)

        self.make_check(bs, "Occasionally exceed limits (test alarm)", self.sim_allow_oor_var).pack(fill="x", pady=(2, 4))
        self.make_btn(bs, "Start / Stop Simulation", self.toggle_simulation, bg=t["purple"], pady=5).pack(fill="x")

        # Settings persistence
        bp = self.make_section_card(parent, "PREFERENCES & THEME")
        r1 = tk.Frame(bp, bg=t["card"])
        r1.pack(fill="x", pady=2)
        self.make_btn(r1, "Save Config", lambda: self.save_config(False), bg=t["green"], pady=4).pack(side="left", fill="x", expand=True, padx=(0, 2))
        self.make_btn(r1, "Load Config", lambda: self.load_config(False), bg=t["card_alt"], fg=t["text"], pady=4).pack(side="left", fill="x", expand=True, padx=(2, 0))
        r2 = tk.Frame(bp, bg=t["card"])
        r2.pack(fill="x", pady=(4, 0))
        self.make_btn(r2, "Toggle Dark/Light", self.toggle_theme, bg=t["card_alt"], fg=t["text"], pady=4).pack(side="left", fill="x", expand=True, padx=(0, 2))
        self.make_btn(r2, "Reset Defaults", self.reset_defaults, bg=t["red_dark"], pady=4).pack(side="left", fill="x", expand=True, padx=(2, 0))

    def build_log_tab(self, parent):
        t = self.t

        # Live Data Table
        tk.Label(parent, text="RECENT READINGS", bg=t["panel"], fg=t["accent"], font=(self.font_ui, 8, "bold"), anchor="w").pack(fill="x", padx=8, pady=(8, 3))
        tbl_frame = tk.Frame(parent, bg=t["panel"])
        tbl_frame.pack(fill="both", expand=True, padx=6)

        cols = ("seq", "time", "dist", "raw", "echo", "status")
        self.tree = ttk.Treeview(tbl_frame, columns=cols, show="headings", height=10)
        for col, heading, w in [
            ("seq", "#", 38),
            ("time", "Time", 60),
            ("dist", "Dist", 56),
            ("raw", "Raw", 52),
            ("echo", "µs", 46),
            ("status", "State", 52),
        ]:
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=w, anchor="center", stretch=True)

        self.tree.tag_configure("ok", foreground=t["green"])
        self.tree.tag_configure("alarm", foreground=t["amber"])
        self.tree.tag_configure("out", foreground=t["red"])
        self.tree.tag_configure("spike", foreground=t["purple"])

        tsb = ttk.Scrollbar(tbl_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        tsb.pack(side="right", fill="y")

        # Distribution Histogram
        tk.Label(parent, text="DISTRIBUTION HISTOGRAM", bg=t["panel"], fg=t["accent"], font=(self.font_ui, 8, "bold"), anchor="w").pack(fill="x", padx=8, pady=(8, 3))
        self.hist_canvas = tk.Canvas(
            parent,
            bg=t["canvas"],
            height=120,
            highlightbackground=t["border"],
            highlightthickness=1,
        )
        self.hist_canvas.pack(fill="x", padx=6)
        self.hist_canvas.bind("<Configure>", lambda _e: self.draw_histogram())

        # Event / Alarm Log
        ev_hdr = tk.Frame(parent, bg=t["panel"])
        ev_hdr.pack(fill="x", padx=8, pady=(8, 3))
        tk.Label(ev_hdr, text="EVENT LOG", bg=t["panel"], fg=t["accent"], font=(self.font_ui, 8, "bold")).pack(side="left")
        self.make_btn(ev_hdr, "Clear", self.clear_events, bg=t["card_alt"], fg=t["text"], padx=6, pady=1, font_size=7).pack(side="right")

        ev_frame = tk.Frame(parent, bg=t["panel"])
        ev_frame.pack(fill="x", padx=6, pady=(0, 6))
        self.event_list = tk.Listbox(
            ev_frame,
            height=7,
            bg=t["canvas"],
            fg=t["muted"],
            selectbackground=t["accent_dark"],
            highlightbackground=t["border"],
            highlightthickness=1,
            relief="flat",
            font=(self.font_mono, 7),
        )
        self.event_list.pack(fill="x")
        for msg in list(self.events)[-80:]:
            self.event_list.insert("end", msg)
        self.event_list.see("end")

    # ==========================================
    # SHORTCUTS & VIEW ACTIONS
    # ==========================================

    def bind_shortcuts(self):
        self.root.bind("<space>", self._kb_space)
        self.root.bind("<Control-s>", lambda _e: self.export_csv())
        self.root.bind("<Control-S>", lambda _e: self.export_csv())
        self.root.bind("<Control-p>", lambda _e: self.export_png())
        self.root.bind("<Control-P>", lambda _e: self.export_png())
        self.root.bind("<Control-l>", lambda _e: self.clear_data())
        self.root.bind("<Control-L>", lambda _e: self.clear_data())
        self.root.bind("<F11>", lambda _e: self.toggle_focus_mode())
        self.root.bind("<Escape>", self._kb_escape)
        self.root.bind("m", self._kb_measure)
        self.root.bind("M", self._kb_measure)
        self.root.bind("r", self._kb_reset)
        self.root.bind("R", self._kb_reset)

    def _typing_in_entry(self):
        return isinstance(self.root.focus_get(), (tk.Entry, ttk.Entry, ttk.Combobox))

    def _kb_space(self, _e):
        if not self._typing_in_entry():
            self.toggle_pause()

    def _kb_measure(self, _e):
        if not self._typing_in_entry():
            self.toggle_measure_mode()

    def _kb_reset(self, _e):
        if not self._typing_in_entry():
            self.reset_graph_view()

    def _kb_escape(self, _e):
        if self.measure_mode.get():
            self.measure_mode.set(False)
            self.measure_pts.clear()
            self.measure_btn.config(bg=self.t["card_alt"], fg=self.t["text"])
            self.dirty_graph = True
        elif self.focus_mode:
            self.toggle_focus_mode()

    def toggle_theme(self):
        self.theme_name = "light" if self.theme_name == "dark" else "dark"
        self.t = THEMES[self.theme_name]
        self.setup_ttk_styles()
        self.build_ui()
        self.refresh_ports()
        self.save_config(silent=True)

    def toggle_sidebar(self):
        self.sidebar_visible = not self.sidebar_visible
        if self.sidebar_visible:
            self.sidebar.pack(side="right", fill="y", padx=(10, 0))
            self.panel_toggle_btn.config(text="Hide Panel")
        else:
            self.sidebar.pack_forget()
            self.panel_toggle_btn.config(text="Show Panel")
        self.mark_graph_dirty()

    def toggle_focus_mode(self):
        self.focus_mode = not self.focus_mode
        if self.focus_mode:
            self.sidebar.pack_forget()
            self.focus_btn.config(text="Exit Full", bg=self.t["accent_dark"], fg="#FFFFFF")
            self.panel_toggle_btn.config(text="Show Panel")
            self.sidebar_visible = False
        else:
            self.sidebar.pack(side="right", fill="y", padx=(10, 0))
            self.focus_btn.config(text="Full Graph", bg=self.t["card_alt"], fg=self.t["text"])
            self.panel_toggle_btn.config(text="Hide Panel")
            self.sidebar_visible = True
        self.mark_graph_dirty()

    def toggle_measure_mode(self):
        new_state = not self.measure_mode.get()
        self.measure_mode.set(new_state)
        self.measure_pts.clear()
        if new_state:
            self.measure_btn.config(bg=self.t["amber"], fg="#FFFFFF")
            self.log_event("Measure Δ tool ON: Click two points on the graph.")
        else:
            self.measure_btn.config(bg=self.t["card_alt"], fg=self.t["text"])
        self.mark_graph_dirty()

    def _on_x_mode_change(self, _e=None):
        if self.x_axis_mode_var.get() == "samples":
            self.win_time_combo.pack_forget()
            self.win_samples_combo.pack(side="left", padx=2, after=self.xmode_combo)
        else:
            self.win_samples_combo.pack_forget()
            self.win_time_combo.pack(side="left", padx=2, after=self.xmode_combo)
        self.mark_graph_dirty()

    def mark_graph_dirty(self):
        self.dirty_graph = True

    def log_event(self, message):
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        self.events.append(line)
        if hasattr(self, "event_list"):
            self.event_list.insert("end", line)
            if self.event_list.size() > 200:
                self.event_list.delete(0)
            self.event_list.see("end")

    def clear_events(self):
        self.events.clear()
        if hasattr(self, "event_list"):
            self.event_list.delete(0, "end")

    # ==========================================
    # LIMITS, SCALE & SIGNAL HANDLERS
    # ==========================================

    def set_limits_cm(self, lo_cm, hi_cm, fit=False, log=True):
        lo_cm = max(0.0, min(499.0, float(lo_cm)))
        hi_cm = max(lo_cm + 0.5, min(500.0, float(hi_cm)))
        self.min_limit_cm = lo_cm
        self.max_limit_cm = hi_cm
        # Keep alarm thresholds sensible when switching range drastically
        span = hi_cm - lo_cm
        if self.alarm_low_cm < lo_cm or self.alarm_low_cm > hi_cm:
            self.alarm_low_cm = round(lo_cm + 0.15 * span, 2)
        if self.alarm_high_cm < lo_cm or self.alarm_high_cm > hi_cm:
            self.alarm_high_cm = round(hi_cm - 0.15 * span, 2)
        self.sync_limit_entries_from_cm()
        self.limit_error_lbl.config(text="")
        if fit:
            self.y_mode_var.set("limits")
            self.manual_y_bounds_cm = None
        if log:
            self.log_event(f"Limits set: {self.fmt_cm(lo_cm)} → {self.fmt_cm(hi_cm)}")
        self.dirty_graph = True
        self.dirty_hist = True
        self.draw_gauge()

    def apply_limits_from_entries(self):
        try:
            lo_u = float(self.min_limit_var.get().strip())
            hi_u = float(self.max_limit_var.get().strip())
        except ValueError:
            self.limit_error_lbl.config(text="Enter valid numeric values for Start & End.")
            return
        lo_cm = self.unit_to_cm(lo_u)
        hi_cm = self.unit_to_cm(hi_u)
        if lo_cm < 0 or hi_cm > 600:
            self.limit_error_lbl.config(text="Values must be between 0 and 600 cm.")
            return
        if hi_cm - lo_cm < 0.2:
            self.limit_error_lbl.config(text="End (Max) must be greater than Start (Min).")
            return
        self.set_limits_cm(lo_cm, hi_cm, fit=(self.y_mode_var.get() == "limits"))

    def nudge_limit(self, which, delta_cm):
        step = delta_cm if (self.max_limit_cm - self.min_limit_cm) < 60 else delta_cm * 5
        if which == "min":
            new_lo = max(0.0, min(self.max_limit_cm - 0.5, self.min_limit_cm + step))
            self.set_limits_cm(new_lo, self.max_limit_cm, log=False)
        else:
            new_hi = max(self.min_limit_cm + 0.5, min(500.0, self.max_limit_cm + step))
            self.set_limits_cm(self.min_limit_cm, new_hi, log=False)

    def _on_min_slider(self, val):
        if getattr(self, "_updating_sliders", False):
            return
        v = float(val)
        if v >= self.max_limit_cm - 0.5:
            v = max(0.0, self.max_limit_cm - 0.5)
        self.min_limit_cm = v
        d = self.unit_decimals()
        self.min_limit_var.set(f"{self.cm_to_unit(v):.{d}f}")
        self.limit_error_lbl.config(text="")
        self.dirty_graph = True
        self.draw_gauge()

    def _on_max_slider(self, val):
        if getattr(self, "_updating_sliders", False):
            return
        v = float(val)
        if v <= self.min_limit_cm + 0.5:
            v = min(400.0, self.min_limit_cm + 0.5)
        self.max_limit_cm = v
        d = self.unit_decimals()
        self.max_limit_var.set(f"{self.cm_to_unit(v):.{d}f}")
        self.limit_error_lbl.config(text="")
        self.dirty_graph = True
        self.draw_gauge()

    def apply_alarm_thresholds(self):
        try:
            lo_cm = self.unit_to_cm(float(self.alarm_low_var.get().strip()))
            hi_cm = self.unit_to_cm(float(self.alarm_high_var.get().strip()))
        except ValueError:
            messagebox.showwarning("Alarm Thresholds", "Enter valid numeric values for Low and High thresholds.")
            return
        if hi_cm < lo_cm:
            lo_cm, hi_cm = hi_cm, lo_cm
        self.alarm_low_cm = max(0.0, lo_cm)
        self.alarm_high_cm = max(self.alarm_low_cm, hi_cm)
        self.sync_limit_entries_from_cm()
        self.log_event(f"Alarm thresholds: Low={self.fmt_cm(self.alarm_low_cm)}, High={self.fmt_cm(self.alarm_high_cm)}")
        self.dirty_graph = True

    def reset_alarm_counter(self):
        self.alarm_count = 0
        self.alarm_count_lbl.config(text="Triggers: 0")
        self.log_event("Alarm counter reset.")

    def set_y_mode(self, mode):
        self.y_mode_var.set(mode)
        self.manual_y_bounds_cm = None
        self.dirty_graph = True

    def apply_manual_y(self):
        try:
            lo_cm = self.unit_to_cm(float(self.y_manual_min_var.get().strip()))
            hi_cm = self.unit_to_cm(float(self.y_manual_max_var.get().strip()))
        except ValueError:
            messagebox.showwarning("Y-Axis Scale", "Enter valid numbers for Y Min and Y Max.")
            return
        if hi_cm <= lo_cm:
            messagebox.showwarning("Y-Axis Scale", "Y Max must be greater than Y Min.")
            return
        self.y_mode_var.set("manual")
        self.manual_y_bounds_cm = (lo_cm, hi_cm)
        self.dirty_graph = True

    def zoom_y(self, factor):
        lo, hi = self.compute_y_bounds_cm(self.get_visible_samples())
        mid = (lo + hi) / 2.0
        half = max(0.25, ((hi - lo) / 2.0) * factor)
        new_lo = max(-5.0, mid - half)
        new_hi = mid + half
        self.y_mode_var.set("manual")
        self.manual_y_bounds_cm = (new_lo, new_hi)
        d = self.unit_decimals()
        self.y_manual_min_var.set(f"{self.cm_to_unit(new_lo):.{d}f}")
        self.y_manual_max_var.set(f"{self.cm_to_unit(new_hi):.{d}f}")
        self.dirty_graph = True

    def reset_graph_view(self):
        self.manual_y_bounds_cm = None
        self.y_mode_var.set("limits")
        self.measure_pts.clear()
        self.dirty_graph = True

    def _on_pad_change(self, _v=None):
        self.pad_lbl.config(text=f"Padding: {self.y_padding_var.get()}%")
        self.dirty_graph = True

    def on_unit_change(self):
        u = self.unit_label()
        self.min_unit_lbl.config(text=u)
        self.max_unit_lbl.config(text=u)
        self.sync_limit_entries_from_cm()
        self.dirty_graph = True
        self.dirty_table = True
        self.dirty_hist = True
        self.update_kpis()
        self.draw_gauge()

    def apply_filter_preset(self, med, ema, ma_on, spike_on):
        self.median_size_var.set(med)
        self.ema_alpha_var.set(ema)
        self.ma_enabled_var.set(ma_on)
        self.spike_reject_var.set(spike_on)
        self.median_buf = deque(list(self.median_buf), maxlen=med)
        self.update_filter_labels()
        self.log_event(f"Filter preset: Median={med}, EMA α={ema:.2f}, MA={'ON' if ma_on else 'OFF'}")

    def _on_median_change(self, val):
        v = max(1, int(float(val)))
        if v % 2 == 0:
            v += 1
        self.median_size_var.set(v)
        self.median_buf = deque(list(self.median_buf), maxlen=v)
        self.update_filter_labels()

    def _on_ma_toggle(self):
        self.show_ma_var.set(self.ma_enabled_var.get())
        self.dirty_graph = True

    def _on_ma_size_change(self, val):
        v = max(2, int(float(val)))
        self.ma_buf = deque(list(self.ma_buf), maxlen=v)
        self.update_filter_labels()

    def update_filter_labels(self):
        if hasattr(self, "med_lbl"):
            m = self.median_size_var.get()
            self.med_lbl.config(text=f"Median Window: {m} {'(OFF)' if m == 1 else 'samples'}")
        if hasattr(self, "ema_lbl"):
            a = self.ema_alpha_var.get()
            self.ema_lbl.config(text=f"EMA Smoothing α: {a:.2f}  ({'Raw' if a >= 0.99 else ('Very Smooth' if a <= 0.15 else 'Balanced')})")
        if hasattr(self, "ma_lbl"):
            self.ma_lbl.config(text=f"N = {self.ma_size_var.get()}")
        if hasattr(self, "spike_lbl"):
            self.spike_lbl.config(text=f"Max Δ {self.spike_thresh_var.get():.0f} cm")
        if hasattr(self, "sos_lbl"):
            c = speed_of_sound_m_s(self.temp_c_var.get())
            self.sos_lbl.config(text=f"c = {c:.1f} m/s")

    def tare_current(self):
        if self.last_raw_cm is None:
            messagebox.showinfo("Tare", "No measurement available yet to zero.")
            return
        try:
            scale = float(self.scale_var.get())
        except ValueError:
            scale = 1.0
        comp_scale = scale
        if self.temp_comp_var.get():
            comp_scale *= speed_of_sound_m_s(self.temp_c_var.get()) / 343.0
        # New offset makes current reading equal 0 cm (relative)
        self.offset_cm_var.set(round(-(self.last_raw_cm * comp_scale), 3))
        self.log_event(f"Tared sensor at {self.last_raw_cm:.2f} cm (offset = {self.offset_cm_var.get():+.3f} cm).")

    # ==========================================
    # SERIAL & SIMULATION
    # ==========================================

    def refresh_ports(self):
        if not HAS_SERIAL:
            self.port_combo["values"] = []
            return
        ports = list(serial.tools.list_ports.comports())
        devices = [p.device for p in ports]
        self.port_combo["values"] = devices
        if devices:
            cur = self.port_combo.get()
            if cur not in devices:
                # Prefer Arduino/CH340/USB-serial descriptions
                pick = 0
                for i, p in enumerate(ports):
                    desc = (p.description or "").lower()
                    if any(k in desc for k in ("arduino", "ch340", "usb serial", "cp210", "ftdi")):
                        pick = i
                        break
                self.port_combo.current(pick)
        else:
            self.port_combo.set("")

    def toggle_connect(self):
        if self.connected:
            self.disconnect()
        else:
            self.connect()

    def connect(self, quiet=False):
        if not HAS_SERIAL:
            if not quiet:
                messagebox.showerror("Missing Dependency", "pyserial is not installed.\nInstall with: pip install pyserial\n\nYou can still use SIM mode!")
            return
        selected = self.port_combo.get().strip()
        if not selected:
            if not quiet:
                messagebox.showwarning("Serial Port", "Select an Arduino COM port first (or click SIM to test without hardware).")
            return
        if self.simulating:
            self.stop_simulation()
        try:
            baud = int(self.baud_var.get())
            self.ser = serial.Serial(selected, baud, timeout=0.25)
            time.sleep(1.6)  # Allow UNO reset
            self.ser.reset_input_buffer()
            self.connected = True
            self.last_port = selected
            self.stop_event.clear()
            self.connect_btn.config(text="DISCONNECT", bg=self.t["red"])
            self.status_pill.config(text=f"CONNECTED • {selected}", bg=self.t["green"])
            self.log_event(f"Connected to {selected} @ {baud} baud.")
            self.reader_thread = threading.Thread(target=self.serial_reader, daemon=True)
            self.reader_thread.start()
        except Exception as exc:
            self.ser = None
            if not quiet:
                messagebox.showerror("Serial Error", f"Could not open {selected}:\n{exc}")
            self.log_event(f"Connection failed ({selected}): {exc}")

    def disconnect(self, unexpected=False):
        was_connected = self.connected
        self.connected = False
        self.stop_event.set()
        ser = self.ser
        self.ser = None
        if ser:
            try:
                ser.close()
            except Exception:
                pass
        if hasattr(self, "connect_btn"):
            self.connect_btn.config(text="CONNECT", bg=self.t["green"])
        if hasattr(self, "status_pill") and not self.simulating:
            self.status_pill.config(text="DISCONNECTED", bg=self.t["red"])
        if was_connected:
            self.log_event("Serial disconnected unexpectedly." if unexpected else "Serial disconnected.")
        if unexpected and self.auto_reconnect.get() and self.last_port and not self.reconnect_scheduled:
            self.reconnect_scheduled = True
            self.log_event("Auto-reconnect scheduled in 3s...")
            self.root.after(3000, self._try_reconnect)

    def _try_reconnect(self):
        self.reconnect_scheduled = False
        if not self.connected and not self.simulating and self.auto_reconnect.get():
            self.refresh_ports()
            if self.last_port in list(self.port_combo["values"]):
                self.port_combo.set(self.last_port)
                self.connect(quiet=True)

    def serial_reader(self):
        while self.connected and not self.stop_event.is_set():
            try:
                ser = self.ser
                if not ser:
                    break
                line = ser.readline()
                if not line:
                    continue
                row = line.decode("utf-8", errors="ignore").strip()
                if not row or row.upper().startswith("TIME_MS"):
                    continue

                parts = row.split(",")
                if len(parts) == 4:
                    try:
                        timestamp = int(parts[0])
                        echo_us = int(parts[1])
                        distance_cm = float(parts[2])
                        valid = int(parts[3]) == 1
                        self.data_queue.put(("DATA", timestamp, echo_us, distance_cm, valid))
                    except ValueError:
                        continue
                elif len(parts) == 1:
                    # Fallback for simple single-value sketches
                    try:
                        distance_cm = float(parts[0])
                        now_ms = int((time.monotonic() - self.session_start) * 1000)
                        echo_us = max(0, int(distance_cm * 2.0 / 0.0343))
                        self.data_queue.put(("DATA", now_ms, echo_us, distance_cm, distance_cm > 0))
                    except ValueError:
                        continue
            except Exception as exc:
                if self.connected:
                    self.data_queue.put(("ERROR", str(exc)))
                break

    def toggle_simulation(self):
        if self.simulating:
            self.stop_simulation()
        else:
            self.start_simulation()

    def start_simulation(self):
        if self.connected:
            self.disconnect()
        self.simulating = True
        self.stop_event.clear()
        self.sim_btn.config(text="STOP SIM", bg=self.t["amber"])
        self.status_pill.config(text="SIMULATION", bg=self.t["purple"])
        self.log_event(f"Simulation started ({self.sim_wave_var.get()}).")
        self.sim_thread = threading.Thread(target=self.sim_worker, daemon=True)
        self.sim_thread.start()

    def stop_simulation(self):
        self.simulating = False
        self.stop_event.set()
        if hasattr(self, "sim_btn"):
            self.sim_btn.config(text="SIM", bg=self.t["purple"])
        if hasattr(self, "status_pill") and not self.connected:
            self.status_pill.config(text="DISCONNECTED", bg=self.t["red"])
        self.log_event("Simulation stopped.")

    def sim_worker(self):
        t0 = time.monotonic()
        while self.simulating and not self.stop_event.is_set():
            dt = time.monotonic() - t0
            speed = max(0.1, float(self.sim_speed_var.get()))
            noise = max(0.0, float(self.sim_noise_var.get()))
            wave = self.sim_wave_var.get()
            lo = self.min_limit_cm
            hi = self.max_limit_cm
            span = max(2.0, hi - lo)
            mid = (lo + hi) / 2.0
            amp = span * (0.58 if self.sim_allow_oor_var.get() else 0.42)

            p = dt * speed
            if wave == "Sine Wave":
                val = mid + amp * math.sin(p * 1.4)
            elif wave == "Hand Sweep":
                val = mid + amp * (0.7 * math.sin(p * 1.1) + 0.3 * math.sin(p * 2.9 + 0.6))
            elif wave == "Step Response":
                phase = int(p * 0.6) % 4
                targets = [lo + 0.2 * span, hi - 0.18 * span, mid, hi + (0.12 * span if self.sim_allow_oor_var.get() else -0.05 * span)]
                val = targets[phase]
            elif wave == "Ramp Saw":
                frac = (p * 0.35) % 1.0
                val = (lo - 0.12 * span if self.sim_allow_oor_var.get() else lo) + frac * (span * (1.24 if self.sim_allow_oor_var.get() else 1.0))
            elif wave == "Noisy Glitch":
                val = mid + amp * 0.6 * math.sin(p * 1.2)
                if random.random() < 0.08:
                    val += random.choice([-1, 1]) * span * 0.9
            else:  # Static + Drift
                val = mid + span * 0.05 * math.sin(p * 0.5)

            val += random.gauss(0.0, noise * (span / 11.5))
            val = max(0.5, val)
            echo_us = int(val * 2.0 / 0.0343)
            now_ms = int(dt * 1000)
            ard_valid = 2.0 <= val <= 15.0
            self.data_queue.put(("DATA", now_ms, echo_us, val, ard_valid))
            time.sleep(0.05)  # 20 Hz matching Arduino SAMPLE_INTERVAL_MS = 50

    def toggle_pause(self):
        self.paused = not self.paused
        if self.paused:
            self.pause_btn.config(text="RESUME", bg=self.t["amber"], fg="#FFFFFF")
            self.log_event("Display paused.")
        else:
            self.pause_btn.config(text="PAUSE", bg=self.t["card_alt"], fg=self.t["text"])
            self.log_event("Display resumed.")

    # ==========================================
    # DATA PROCESSING
    # ==========================================

    def evaluate_alarm(self, dist_cm):
        if not self.alarm_enabled_var.get():
            return False
        mode = self.alarm_mode_var.get()
        if mode == "outside":
            return dist_cm < self.min_limit_cm or dist_cm > self.max_limit_cm
        if mode == "low":
            return dist_cm < self.alarm_low_cm
        if mode == "high":
            return dist_cm > self.alarm_high_cm
        if mode == "inside":
            return self.alarm_low_cm <= dist_cm <= self.alarm_high_cm
        return False

    def process_sample(self, ts_ms, echo_us, raw_cm, ard_valid):
        self.total_packets += 1
        now_mono = time.monotonic()
        self.last_packet_mono = now_mono
        self.packet_timestamps.append(now_mono)

        if self.paused:
            return

        # Basic hardware sanity check (no echo or negative reading)
        if echo_us <= 0 or raw_cm <= 0 or not math.isfinite(raw_cm):
            self.invalid_packets += 1
            return

        # Optional strict Arduino VALID check
        if self.enforce_ard_valid_var.get() and not ard_valid:
            self.invalid_packets += 1
            return

        # Calibration & ambient temperature speed-of-sound compensation
        try:
            scale = float(self.scale_var.get())
        except ValueError:
            scale = 1.0
        try:
            offset = float(self.offset_cm_var.get())
        except ValueError:
            offset = 0.0

        cal_cm = raw_cm * scale
        if self.temp_comp_var.get():
            c_actual = speed_of_sound_m_s(self.temp_c_var.get())
            cal_cm *= (c_actual / 343.0)
        cal_cm += offset

        if cal_cm <= 0:
            self.invalid_packets += 1
            return

        in_range = (self.min_limit_cm <= cal_cm <= self.max_limit_cm)

        # Out-of-range handling
        if not in_range and self.oor_mode_var.get() == "ignore":
            self.invalid_packets += 1
            return

        # Spike rejection
        is_spike = False
        if self.spike_reject_var.get() and self.last_raw_cm is not None:
            if abs(cal_cm - self.ema_value if self.ema_value is not None else self.last_raw_cm) > self.spike_thresh_var.get():
                self.spike_count += 1
                is_spike = True
                return

        self.last_raw_cm = cal_cm
        self.last_echo_us = echo_us
        self.last_arduino_valid = ard_valid

        # Median filter
        self.median_buf.append(cal_cm)
        ordered = sorted(self.median_buf)
        med = ordered[len(ordered) // 2]

        # EMA filter
        alpha = max(0.02, min(1.0, float(self.ema_alpha_var.get())))
        if self.ema_value is None or alpha >= 0.999:
            filt = med
        else:
            filt = alpha * med + (1.0 - alpha) * self.ema_value
        self.ema_value = filt

        # Moving average overlay
        self.ma_buf.append(filt)
        ma_val = sum(self.ma_buf) / len(self.ma_buf)

        # Velocity calculation (cm/s)
        elapsed_s = now_mono - self.session_start
        vel = 0.0
        if self.last_point is not None:
            dt = elapsed_s - self.last_point.elapsed_s
            if dt > 0.005:
                inst_vel = (filt - self.last_point.filtered_cm) / dt
                vel = 0.35 * inst_vel + 0.65 * self.last_velocity
        self.last_velocity = vel

        # Re-check range & alarm on filtered value
        in_range = (self.min_limit_cm <= filt <= self.max_limit_cm)
        alarm = self.evaluate_alarm(filt)

        if alarm and not self.prev_alarm_state:
            self.alarm_count += 1
            self.alarm_count_lbl.config(text=f"Triggers: {self.alarm_count}")
            self.log_event(f"ALARM triggered at {self.fmt_cm(filt)} ({self.alarm_mode_var.get()}).")
            if self.alarm_sound_var.get() and (now_mono - self.last_beep_time) > 1.2:
                self.last_beep_time = now_mono
                threading.Thread(target=self._beep_async, daemon=True).start()
        self.prev_alarm_state = alarm

        self.seq_counter += 1
        wall_time = datetime.now().strftime("%H:%M:%S")

        sp = SamplePoint(
            seq=self.seq_counter,
            wall_time=wall_time,
            elapsed_s=elapsed_s,
            ts_ms=ts_ms,
            echo_us=echo_us,
            raw_cm=cal_cm,
            filtered_cm=filt,
            ma_cm=ma_val,
            velocity_cm_s=vel,
            in_range=in_range,
            alarm_active=alarm,
            arduino_valid=ard_valid,
            is_spike=is_spike,
        )
        self.history.append(sp)
        self.last_point = sp

        # Running stats
        self.stats_count += 1
        self.stats_sum += filt
        if self.stats_min is None or filt < self.stats_min:
            self.stats_min = filt
        if self.stats_max is None or filt > self.stats_max:
            self.stats_max = filt
        if in_range:
            self.in_range_count += 1

        # Live CSV recording
        if self.recording and self.rec_writer:
            try:
                self.rec_writer.writerow([
                    sp.seq, sp.wall_time, sp.ts_ms, f"{sp.elapsed_s:.3f}",
                    sp.echo_us, f"{sp.raw_cm:.3f}", f"{sp.filtered_cm:.3f}",
                    f"{self.cm_to_unit(sp.filtered_cm):.{self.unit_decimals()}f}",
                    self.unit_label(), f"{sp.velocity_cm_s:.2f}",
                    1 if sp.in_range else 0, 1 if sp.alarm_active else 0,
                    1 if sp.arduino_valid else 0,
                ])
                self.rec_rows += 1
                if self.rec_rows % 20 == 0 and self.rec_file:
                    self.rec_file.flush()
            except Exception as exc:
                self.stop_recording()
                self.log_event(f"Recording error: {exc}")

        self.dirty_graph = True
        self.dirty_table = True
        self.dirty_hist = True

    def _beep_async(self):
        try:
            if HAS_WINSOUND:
                winsound.Beep(1100, 120)
            else:
                self.root.bell()
        except Exception:
            pass

    def reset_stats(self):
        self.stats_min = None
        self.stats_max = None
        self.stats_sum = 0.0
        self.stats_count = 0
        self.in_range_count = 0
        if self.history:
            vals = [p.filtered_cm for p in self.history]
            self.stats_min = min(vals)
            self.stats_max = max(vals)
            self.stats_sum = sum(vals)
            self.stats_count = len(vals)
            self.in_range_count = sum(1 for p in self.history if p.in_range)
        self.log_event("Session statistics recalculated.")
        self.update_kpis()
        self.dirty_graph = True

    def clear_data(self):
        self.history.clear()
        self.median_buf.clear()
        self.ma_buf.clear()
        self.markers.clear()
        self.measure_pts.clear()
        self.ema_value = None
        self.last_raw_cm = None
        self.last_point = None
        self.last_velocity = 0.0
        self.seq_counter = 0
        self.total_packets = 0
        self.invalid_packets = 0
        self.spike_count = 0
        self.stats_min = None
        self.stats_max = None
        self.stats_sum = 0.0
        self.stats_count = 0
        self.in_range_count = 0
        self.session_start = time.monotonic()
        self.prev_alarm_state = False
        if hasattr(self, "tree"):
            self.tree.delete(*self.tree.get_children())
        self.dirty_graph = True
        self.dirty_hist = True
        self.update_kpis()
        self.draw_gauge()
        self.draw_histogram()
        self.log_event("Session data cleared.")

    # ==========================================
    # GRAPH BOUNDS & VISIBLE WINDOW
    # ==========================================

    def get_visible_samples(self):
        if not self.history:
            return []
        if self.x_axis_mode_var.get() == "samples":
            w = self.window_samples_var.get()
            if w == "All":
                return list(self.history)
            n = int(w)
            return list(self.history)[-n:]
        else:
            w = self.window_time_var.get()
            if w == "All":
                return list(self.history)
            sec = float(w.rstrip("s"))
            latest_t = self.history[-1].elapsed_s
            cutoff = latest_t - sec
            return [p for p in self.history if p.elapsed_s >= cutoff]

    def compute_y_bounds_cm(self, vis):
        mode = self.y_mode_var.get()
        pad_frac = max(0.0, self.y_padding_var.get() / 100.0)

        if mode == "manual" and self.manual_y_bounds_cm is not None:
            return self.manual_y_bounds_cm

        vals = []
        for p in vis:
            if self.show_filtered_var.get():
                vals.append(p.filtered_cm)
            if self.show_raw_var.get():
                vals.append(p.raw_cm)
            if self.show_ma_var.get():
                vals.append(p.ma_cm)

        if mode == "auto" and vals:
            lo = min(vals)
            hi = max(vals)
            if self.show_limits_var.get() and self.oor_mode_var.get() == "expand":
                lo = min(lo, self.min_limit_cm)
                hi = max(hi, self.max_limit_cm)
        else:
            # Fit cleanly around user's Start & End limits
            lo = self.min_limit_cm
            hi = self.max_limit_cm
            if self.oor_mode_var.get() == "expand" and vals:
                lo = min(lo, min(vals))
                hi = max(hi, max(vals))

        span = hi - lo
        if span < 0.5:
            mid = (lo + hi) / 2.0
            lo = mid - 1.0
            hi = mid + 1.0
            span = 2.0

        pad = span * max(0.03, pad_frac)
        return (lo - pad, hi + pad)

    # ==========================================
    # GRAPH DRAWING (HIGH DETAIL & CLEAN)
    # ==========================================

    def draw_graph(self):
        canvas = self.canvas
        t = self.t
        canvas.delete("all")
        w = canvas.winfo_width()
        h = canvas.winfo_height()
        if w < 180 or h < 140:
            return

        vis = self.get_visible_samples()
        y_lo_cm, y_hi_cm = self.compute_y_bounds_cm(vis)
        y_lo_u = self.cm_to_unit(y_lo_cm)
        y_hi_u = self.cm_to_unit(y_hi_cm)
        y_span_cm = max(1e-6, y_hi_cm - y_lo_cm)
        y_span_u = max(1e-6, y_hi_u - y_lo_u)

        # Dynamic margins so ticks, unit title, and right-side value badges never clip
        left = 68
        right = w - 88
        top = 34
        bottom = h - 46
        plot_w = max(40, right - left)
        plot_h = max(40, bottom - top)

        # Determine X range
        x_mode = self.x_axis_mode_var.get()
        if not vis:
            x_min, x_max = 0.0, 10.0
        elif x_mode == "samples":
            w_str = self.window_samples_var.get()
            if w_str == "All":
                x_min = vis[0].seq
                x_max = max(x_min + 1, vis[-1].seq)
            else:
                win_n = int(w_str)
                if len(vis) < win_n:
                    x_min = vis[0].seq
                    x_max = x_min + max(1, win_n - 1)
                else:
                    x_min = vis[0].seq
                    x_max = vis[-1].seq
        else:
            w_str = self.window_time_var.get()
            if w_str == "All":
                x_min = vis[0].elapsed_s
                x_max = max(x_min + 1.0, vis[-1].elapsed_s)
            else:
                sec = float(w_str.rstrip("s"))
                x_max = vis[-1].elapsed_s
                x_min = max(0.0, x_max - sec)
                if x_max - x_min < sec:
                    x_max = x_min + sec

        x_span = max(1e-6, x_max - x_min)

        def to_x(val):
            return left + ((val - x_min) / x_span) * plot_w

        def to_y(cm_val):
            ratio = (cm_val - y_lo_cm) / y_span_cm
            return bottom - ratio * plot_h

        def sample_x(sp):
            return to_x(sp.seq if x_mode == "samples" else sp.elapsed_s)

        # Save geometry for mouse interaction
        self.graph_geom = {
            "left": left, "right": right, "top": top, "bottom": bottom,
            "plot_w": plot_w, "plot_h": plot_h,
            "y_lo_cm": y_lo_cm, "y_hi_cm": y_hi_cm, "y_span_cm": y_span_cm,
            "x_min": x_min, "x_max": x_max, "x_mode": x_mode,
            "vis": vis,
        }

        # Plot background frame
        canvas.create_rectangle(left, top, right, bottom, fill=t["canvas"], outline=t["border"], width=1)

        # Shaded Safe & Out-of-Range Zones
        if self.show_zones_var.get():
            y_lim_min = max(top, min(bottom, to_y(self.min_limit_cm)))
            y_lim_max = max(top, min(bottom, to_y(self.max_limit_cm)))

            # Above Max Limit (subtle red tint)
            if y_lim_max > top:
                canvas.create_rectangle(left + 1, top + 1, right - 1, y_lim_max, fill=blend_color(t["red"], t["canvas"], 0.08), outline="")
            # Inside Operating Range (subtle emerald tint)
            if y_lim_min > y_lim_max:
                canvas.create_rectangle(left + 1, y_lim_max, right - 1, y_lim_min, fill=blend_color(t["green"], t["canvas"], 0.07), outline="")
            # Below Min Limit (subtle red tint)
            if bottom > y_lim_min:
                canvas.create_rectangle(left + 1, y_lim_min, right - 1, bottom - 1, fill=blend_color(t["red"], t["canvas"], 0.08), outline="")

        # Grid lines & Ticks
        y_ticks_u = generate_ticks(y_lo_u, y_hi_u, target_ticks=max(4, min(10, int(plot_h / 48))))
        x_ticks = generate_ticks(x_min, x_max, target_ticks=max(4, min(10, int(plot_w / 105))))

        for val_u in y_ticks_u:
            cm_v = self.unit_to_cm(val_u)
            y = to_y(cm_v)
            if top <= y <= bottom:
                if self.show_grid_var.get():
                    canvas.create_line(left + 1, y, right - 1, y, fill=t["grid_major"], dash=(3, 4))
                canvas.create_line(left - 5, y, left, y, fill=t["muted"])
                canvas.create_text(
                    left - 9, y,
                    text=format_tick(val_u, y_span_u),
                    anchor="e",
                    fill=t["muted"],
                    font=(self.font_mono, 8),
                )

        # Minor Y grid
        if self.show_grid_var.get() and len(y_ticks_u) >= 2:
            minor_step = (y_ticks_u[1] - y_ticks_u[0]) / 2.0
            v = y_ticks_u[0] - minor_step
            while v <= y_hi_u + 1e-9:
                y = to_y(self.unit_to_cm(v))
                if top + 2 < y < bottom - 2:
                    canvas.create_line(left + 1, y, right - 1, y, fill=t["grid_minor"])
                v += minor_step * 2.0

        for xv in x_ticks:
            x = to_x(xv)
            if left <= x <= right:
                if self.show_grid_var.get():
                    canvas.create_line(x, top + 1, x, bottom - 1, fill=t["grid_major"], dash=(2, 5))
                canvas.create_line(x, bottom, x, bottom + 5, fill=t["muted"])
                lbl = f"#{int(round(xv))}" if x_mode == "samples" else f"{xv:.1f}s"
                canvas.create_text(x, bottom + 15, text=lbl, anchor="n", fill=t["muted"], font=(self.font_mono, 8))

        # Axis titles
        canvas.create_text(
            18, (top + bottom) / 2,
            text=f"Distance ({self.unit_label()})",
            angle=90, fill=t["text"], font=(self.font_ui, 9, "bold"),
        )
        canvas.create_text(
            (left + right) / 2, h - 13,
            text="Sample Index (#)" if x_mode == "samples" else "Elapsed Session Time (seconds)",
            fill=t["text"], font=(self.font_ui, 8, "bold"),
        )

        # Legend Bar (top header inside canvas)
        self._draw_legend(canvas, left, top - 16, right)

        # Limit lines (Draggable Start & End)
        if self.show_limits_var.get():
            for lim_cm, name, col in [
                (self.max_limit_cm, "END", t["accent"]),
                (self.min_limit_cm, "START", t["green"]),
            ]:
                if y_lo_cm <= lim_cm <= y_hi_cm:
                    y = to_y(lim_cm)
                    canvas.create_line(left, y, right, y, fill=col, width=2, dash=(7, 4))
                    # Right-edge pill
                    self._draw_edge_badge(canvas, right + 4, y, f"{name} {self.fmt_cm(lim_cm, False)}", col, "#FFFFFF")

        # Alarm threshold lines (when mode uses Low/High)
        if self.show_alarm_lines_var.get() and self.alarm_enabled_var.get() and self.alarm_mode_var.get() in ("low", "high", "inside"):
            al_list = []
            if self.alarm_mode_var.get() in ("low", "inside"):
                al_list.append((self.alarm_low_cm, "AL-LO"))
            if self.alarm_mode_var.get() in ("high", "inside"):
                al_list.append((self.alarm_high_cm, "AL-HI"))
            for a_cm, a_lbl in al_list:
                if y_lo_cm <= a_cm <= y_hi_cm:
                    y = to_y(a_cm)
                    canvas.create_line(left, y, right, y, fill=t["amber"], width=1.5, dash=(4, 4))
                    canvas.create_text(left + 6, y - 7, text=f"{a_lbl}: {self.fmt_cm(a_cm)}", anchor="w", fill=t["amber"], font=(self.font_mono, 7, "bold"))

        # Session Average & Min/Max reference lines
        if self.stats_count > 0:
            avg_cm = self.stats_sum / self.stats_count
            if self.show_avg_var.get() and y_lo_cm <= avg_cm <= y_hi_cm:
                y = to_y(avg_cm)
                canvas.create_line(left, y, right, y, fill=t["amber"], width=1.5, dash=(6, 5))
                self._draw_edge_badge(canvas, right + 4, y, f"AVG {self.fmt_cm(avg_cm, False)}", blend_color(t["amber"], t["canvas"], 0.28), t["amber"])

            if self.show_minmax_var.get() and self.stats_min is not None and self.stats_max is not None:
                for val, lbl in [(self.stats_min, "MIN"), (self.stats_max, "MAX")]:
                    if y_lo_cm <= val <= y_hi_cm:
                        y = to_y(val)
                        canvas.create_line(left, y, right, y, fill=t["dim"], width=1, dash=(2, 4))
                        canvas.create_text(right - 6, y - 6, text=f"{lbl} {self.fmt_cm(val)}", anchor="e", fill=t["muted"], font=(self.font_mono, 7))

        # Helper to clamp Y to visible plot rectangle so curves never draw outside axes
        def clamp_y(y):
            return max(top + 1, min(bottom - 1, y))

        # Empty state message
        if not vis:
            canvas.create_text(
                (left + right) / 2, (top + bottom) / 2 - 10,
                text="Waiting for HC-SR04 data...",
                fill=t["muted"], font=(self.font_ui, 14, "bold"),
            )
            canvas.create_text(
                (left + right) / 2, (top + bottom) / 2 + 16,
                text="Select a COM port and click CONNECT — or click SIM in the header to test all features live.",
                fill=t["dim"], font=(self.font_ui, 9),
            )
            return

        # Precompute coordinates
        pts_filt = []
        pts_raw = []
        pts_ma = []
        oor_dots = []
        for sp in vis:
            x = sample_x(sp)
            if x < left - 1 or x > right + 1:
                continue
            yf = clamp_y(to_y(sp.filtered_cm))
            yr = clamp_y(to_y(sp.raw_cm))
            ym = clamp_y(to_y(sp.ma_cm))
            pts_filt.append((x, yf, sp))
            pts_raw.append((x, yr))
            pts_ma.append((x, ym))
            if not sp.in_range or sp.alarm_active:
                oor_dots.append((x, yf, sp))

        smooth = self.show_smooth_var.get()

        # Area Fill under filtered curve
        if self.show_fill_var.get() and self.show_filtered_var.get() and len(pts_filt) >= 2:
            poly = [pts_filt[0][0], bottom - 1]
            for x, y, _ in pts_filt:
                poly.extend((x, y))
            poly.extend((pts_filt[-1][0], bottom - 1))
            canvas.create_polygon(
                *poly,
                fill=blend_color(t["accent"], t["canvas"], 0.14),
                outline="",
            )

        # Raw signal
        if self.show_raw_var.get() and len(pts_raw) >= 2:
            coords = [c for xy in pts_raw for c in xy]
            canvas.create_line(*coords, fill=blend_color(t["purple"], t["canvas"], 0.65), width=1.2)

        # Moving average line
        if self.show_ma_var.get() and len(pts_ma) >= 2:
            coords = [c for xy in pts_ma for c in xy]
            canvas.create_line(*coords, fill=t["amber"], width=1.8, smooth=smooth)

        # Linear trend line
        if self.show_trend_var.get() and len(vis) >= 5:
            xs = [p.elapsed_s for p in vis]
            ys = [p.filtered_cm for p in vis]
            reg = linear_regression(xs, ys)
            if reg is not None:
                slope, intercept = reg
                y0 = clamp_y(to_y(slope * xs[0] + intercept))
                y1 = clamp_y(to_y(slope * xs[-1] + intercept))
                x0 = sample_x(vis[0])
                x1 = sample_x(vis[-1])
                canvas.create_line(x0, y0, x1, y1, fill=t["pink"], width=2, dash=(8, 4))
                canvas.create_text(
                    left + 8, top + 14,
                    text=f"TREND: {slope * self.unit_factor():+.2f} {self.unit_label()}/s",
                    anchor="w", fill=t["pink"], font=(self.font_mono, 8, "bold"),
                )

        # Main filtered distance curve
        if self.show_filtered_var.get() and len(pts_filt) >= 2:
            coords = []
            for x, y, _ in pts_filt:
                coords.extend((x, y))
            canvas.create_line(*coords, fill=t["accent"], width=2.6, smooth=smooth, joinstyle="round")

        # Data dots
        if self.show_dots_var.get() and len(pts_filt) <= 350:
            r = 2.8 if len(pts_filt) <= 120 else 1.8
            for x, y, sp in pts_filt:
                col = t["red"] if not sp.in_range else (t["amber"] if sp.alarm_active else t["accent"])
                canvas.create_oval(x - r, y - r, x + r, y + r, fill=col, outline="")
        elif oor_dots:
            # Always highlight out-of-range / alarm points
            for x, y, sp in oor_dots:
                col = t["red"] if not sp.in_range else t["amber"]
                canvas.create_oval(x - 3.2, y - 3.2, x + 3.2, y + 3.2, fill=col, outline=t["canvas"], width=1)

        # User Pinned Markers
        if self.show_markers_var.get() and self.markers:
            for mk in self.markers:
                xv = mk.seq if x_mode == "samples" else mk.elapsed_s
                if x_min <= xv <= x_max:
                    mx = to_x(xv)
                    canvas.create_line(mx, top, mx, bottom, fill=t["pink"], width=1.2, dash=(4, 3))
                    tag_w = max(56, len(mk.label) * 6 + 10)
                    tx = min(right - tag_w - 2, max(left + 2, mx + 3))
                    canvas.create_rectangle(tx, top + 3, tx + tag_w, top + 19, fill=t["pink"], outline="")
                    canvas.create_text(tx + 5, top + 11, text=mk.label, anchor="w", fill="#FFFFFF", font=(self.font_mono, 7, "bold"))

        # Latest live point indicator + right-edge live value badge
        if pts_filt:
            lx, ly, lsp = pts_filt[-1]
            live_col = t["red"] if not lsp.in_range else (t["amber"] if lsp.alarm_active else t["green"])
            canvas.create_line(left, ly, right, ly, fill=blend_color(live_col, t["canvas"], 0.35), width=1, dash=(3, 4))
            # Soft pulse ring
            pulse_r = 7 + 4 * (0.5 + 0.5 * math.sin(self.pulse_phase))
            canvas.create_oval(lx - pulse_r, ly - pulse_r, lx + pulse_r, ly + pulse_r, outline=live_col, width=1.5)
            canvas.create_oval(lx - 4.5, ly - 4.5, lx + 4.5, ly + 4.5, fill=live_col, outline="#FFFFFF", width=1.2)
            self._draw_edge_badge(canvas, right + 4, ly, self.fmt_cm(lsp.filtered_cm, False), live_col, "#FFFFFF", bold=True)

        # Measure Δ overlay
        if self.measure_pts:
            self._draw_measurement(canvas, sample_x, lambda v: clamp_y(to_y(v)), top, bottom)

        # Hover Crosshair & Tooltip
        if self.hover_pos and self.hover_sample:
            hx, hy = self.hover_pos
            if left <= hx <= right and top <= hy <= bottom:
                sx = sample_x(self.hover_sample)
                sy = clamp_y(to_y(self.hover_sample.filtered_cm))
                canvas.create_line(sx, top, sx, bottom, fill=t["dim"], width=1, dash=(3, 3))
                canvas.create_line(left, sy, right, sy, fill=t["dim"], width=1, dash=(3, 3))
                canvas.create_oval(sx - 5, sy - 5, sx + 5, sy + 5, fill=t["text"], outline=t["accent"], width=2)
                self._draw_tooltip(canvas, sx, sy, self.hover_sample, left, right, top, bottom)

        # Re-draw crisp border on top
        canvas.create_rectangle(left, top, right, bottom, outline=t["border"], width=1)

    def _draw_legend(self, canvas, x_start, y_mid, x_limit):
        t = self.t
        items = []
        if self.show_filtered_var.get():
            items.append(("Filtered", t["accent"]))
        if self.show_raw_var.get():
            items.append(("Raw", t["purple"]))
        if self.show_ma_var.get():
            items.append(("Moving Avg", t["amber"]))
        if self.show_limits_var.get():
            items.append(("Start", t["green"]))
            items.append(("End", t["accent"]))
        if self.show_trend_var.get():
            items.append(("Trend", t["pink"]))
        if self.show_avg_var.get():
            items.append(("Avg", t["amber"]))

        cx = x_start
        for label, col in items:
            est = 18 + len(label) * 6.5
            if cx + est > x_limit:
                break
            canvas.create_rectangle(cx, y_mid - 4, cx + 10, y_mid + 4, fill=col, outline="")
            canvas.create_text(cx + 14, y_mid, text=label, anchor="w", fill=t["muted"], font=(self.font_ui, 8))
            cx += est + 6

        # Right side mode indicator
        mode_txt = f"Y: {self.y_mode_var.get().upper()}  |  Unit: {self.unit_label()}"
        if self.measure_mode.get():
            mode_txt = "MEASURE Δ: Click 2 points  |  " + mode_txt
        canvas.create_text(x_limit, y_mid, text=mode_txt, anchor="e", fill=t["dim"], font=(self.font_mono, 7, "bold"))

    def _draw_edge_badge(self, canvas, x, y, text, bg, fg, bold=False):
        bw = 78
        bh = 17
        y0 = max(2, min(canvas.winfo_height() - bh - 2, y - bh / 2))
        canvas.create_rectangle(x, y0, x + bw, y0 + bh, fill=bg, outline="")
        canvas.create_text(
            x + bw / 2, y0 + bh / 2,
            text=text, fill=fg,
            font=(self.font_mono, 7, "bold" if bold else "normal"),
        )

    def _draw_measurement(self, canvas, sample_x, to_y_c, top, bottom):
        t = self.t
        for i, sp in enumerate(self.measure_pts):
            x = sample_x(sp)
            y = to_y_c(sp.filtered_cm)
            canvas.create_oval(x - 6, y - 6, x + 6, y + 6, fill=t["amber"], outline="#FFFFFF", width=1.5)
            canvas.create_text(x, y - 12, text=f"P{i + 1}", fill=t["amber"], font=(self.font_mono, 8, "bold"))

        if len(self.measure_pts) == 2:
            a, b = self.measure_pts
            x1, y1 = sample_x(a), to_y_c(a.filtered_cm)
            x2, y2 = sample_x(b), to_y_c(b.filtered_cm)
            canvas.create_line(x1, y1, x2, y2, fill=t["amber"], width=2, dash=(5, 3))
            dt = abs(b.elapsed_s - a.elapsed_s)
            dd_cm = b.filtered_cm - a.filtered_cm
            spd = abs(dd_cm / dt) if dt > 1e-4 else 0.0
            label = f"Δd: {self.cm_to_unit(dd_cm):+.{self.unit_decimals()}f} {self.unit_label()}   Δt: {dt:.2f} s   Speed: {self.cm_to_unit(spd):.{self.unit_decimals()}f} {self.unit_label()}/s"
            mx = (x1 + x2) / 2
            my = max(top + 18, min(bottom - 20, (y1 + y2) / 2 - 18))
            bw = max(210, len(label) * 6.2)
            canvas.create_rectangle(mx - bw / 2, my - 11, mx + bw / 2, my + 11, fill=t["tooltip_bg"], outline=t["amber"], width=1.5)
            canvas.create_text(mx, my, text=label, fill="#F8FAFC" if self.theme_name == "light" else t["text"], font=(self.font_mono, 7, "bold"))

    def _draw_tooltip(self, canvas, sx, sy, sp, left, right, top, bottom):
        t = self.t
        state = "IN RANGE" if sp.in_range else ("LOW (<MIN)" if sp.filtered_cm < self.min_limit_cm else "HIGH (>MAX)")
        if sp.alarm_active:
            state += " • ALARM"
        lines = [
            f"#{sp.seq}  |  {sp.wall_time} ({sp.elapsed_s:.2f}s)",
            f"Filtered: {self.fmt_cm(sp.filtered_cm)}",
            f"Raw:      {self.fmt_cm(sp.raw_cm)}",
            f"Echo:     {sp.echo_us} µs  |  ARD: {'OK' if sp.arduino_valid else '0'}",
            f"Velocity: {self.cm_to_unit(sp.velocity_cm_s):+.{self.unit_decimals()}f} {self.unit_label()}/s",
            f"Status:   {state}",
        ]
        tw = 212
        th = len(lines) * 14 + 12
        tx = sx + 14 if sx + 14 + tw < right else sx - 14 - tw
        ty = sy - th / 2
        ty = max(top + 4, min(bottom - th - 4, ty))

        fg = "#F8FAFC" if self.theme_name == "light" else t["text"]
        canvas.create_rectangle(tx, ty, tx + tw, ty + th, fill=t["tooltip_bg"], outline=t["accent"], width=1)
        for i, ln in enumerate(lines):
            canvas.create_text(
                tx + 8, ty + 12 + i * 14,
                text=ln, anchor="w",
                fill=t["accent"] if i == 1 else (t["red"] if (i == 5 and not sp.in_range) else fg),
                font=(self.font_mono, 7, "bold" if i in (0, 1) else "normal"),
            )

    # ==========================================
    # CANVAS INTERACTIONS
    # ==========================================

    def _hit_limit_line(self, y):
        if not self.graph_geom or not self.show_limits_var.get():
            return None
        g = self.graph_geom
        tol = 7
        for which, cm_val in [("min", self.min_limit_cm), ("max", self.max_limit_cm)]:
            if g["y_lo_cm"] <= cm_val <= g["y_hi_cm"]:
                ly = g["bottom"] - ((cm_val - g["y_lo_cm"]) / g["y_span_cm"]) * g["plot_h"]
                if abs(y - ly) <= tol:
                    return which
        return None

    def _y_to_cm(self, y):
        g = self.graph_geom
        ratio = (g["bottom"] - y) / g["plot_h"]
        return g["y_lo_cm"] + ratio * g["y_span_cm"]

    def _find_nearest_sample(self, x):
        if not self.graph_geom or not self.graph_geom["vis"]:
            return None
        g = self.graph_geom
        x_span = max(1e-6, g["x_max"] - g["x_min"])
        best = None
        best_dist = 1e18
        for sp in g["vis"]:
            xv = sp.seq if g["x_mode"] == "samples" else sp.elapsed_s
            sx = g["left"] + ((xv - g["x_min"]) / x_span) * g["plot_w"]
            d = abs(sx - x)
            if d < best_dist:
                best_dist = d
                best = sp
        return best

    def on_canvas_motion(self, event):
        if not self.graph_geom:
            return
        hit = self._hit_limit_line(event.y)
        if hit:
            self.canvas.config(cursor="sb_v_double_arrow")
        else:
            self.canvas.config(cursor="crosshair")

        self.hover_pos = (event.x, event.y)
        self.hover_sample = self._find_nearest_sample(event.x)
        self.dirty_graph = True

    def on_canvas_leave(self, _event):
        self.hover_pos = None
        self.hover_sample = None
        self.dragging_limit = None
        self.dirty_graph = True

    def on_canvas_down(self, event):
        if not self.graph_geom:
            return
        # Check draggable limit line first
        hit = self._hit_limit_line(event.y)
        if hit:
            self.dragging_limit = hit
            return

        # Measure Δ tool
        if self.measure_mode.get():
            sp = self._find_nearest_sample(event.x)
            if sp:
                if len(self.measure_pts) >= 2:
                    self.measure_pts.clear()
                self.measure_pts.append(sp)
                self.dirty_graph = True
            return

        # Pan Y-axis
        self.panning = True
        self.pan_start_y = event.y
        self.pan_orig_bounds = (self.graph_geom["y_lo_cm"], self.graph_geom["y_hi_cm"])

    def on_canvas_drag(self, event):
        if not self.graph_geom:
            return
        if self.dragging_limit:
            cm_v = max(0.0, min(500.0, self._y_to_cm(event.y)))
            if self.dragging_limit == "min":
                cm_v = min(cm_v, self.max_limit_cm - 0.5)
                self.min_limit_cm = round(cm_v, 2)
            else:
                cm_v = max(cm_v, self.min_limit_cm + 0.5)
                self.max_limit_cm = round(cm_v, 2)
            self.sync_limit_entries_from_cm()
            self.dirty_graph = True
            self.draw_gauge()
            return

        if self.panning:
            dy = event.y - self.pan_start_y
            if abs(dy) > 3:
                lo, hi = self.pan_orig_bounds
                span = hi - lo
                shift = (dy / self.graph_geom["plot_h"]) * span
                self.y_mode_var.set("manual")
                self.manual_y_bounds_cm = (lo + shift, hi + shift)
                d = self.unit_decimals()
                self.y_manual_min_var.set(f"{self.cm_to_unit(lo + shift):.{d}f}")
                self.y_manual_max_var.set(f"{self.cm_to_unit(hi + shift):.{d}f}")
                self.dirty_graph = True

    def on_canvas_up(self, _event):
        if self.dragging_limit:
            self.log_event(f"Dragged limits: {self.fmt_cm(self.min_limit_cm)} → {self.fmt_cm(self.max_limit_cm)}")
            self.dragging_limit = None
            self.dirty_hist = True
        self.panning = False

    def on_canvas_wheel(self, event):
        factor = 0.85 if event.delta > 0 else 1.18
        # Shift+Wheel adjusts X sample window
        if event.state & 0x0001:
            if self.x_axis_mode_var.get() == "samples":
                opts = WINDOW_SAMPLES_OPTIONS
                idx = opts.index(self.window_samples_var.get()) if self.window_samples_var.get() in opts else 2
                idx = max(0, min(len(opts) - 1, idx + (-1 if event.delta > 0 else 1)))
                self.window_samples_var.set(opts[idx])
            else:
                opts = WINDOW_TIME_OPTIONS
                idx = opts.index(self.window_time_var.get()) if self.window_time_var.get() in opts else 1
                idx = max(0, min(len(opts) - 1, idx + (-1 if event.delta > 0 else 1)))
                self.window_time_var.set(opts[idx])
            self.dirty_graph = True
        else:
            self.zoom_y(factor)

    def on_canvas_right_click(self, event):
        self.hover_sample = self._find_nearest_sample(event.x)
        try:
            self.graph_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.graph_menu.grab_release()

    def add_marker_now(self):
        if not self.last_point:
            return
        self._pin_sample(self.last_point)

    def add_marker_at_hover(self):
        sp = self.hover_sample or self.last_point
        if sp:
            self._pin_sample(sp)

    def _pin_sample(self, sp):
        idx = len(self.markers) + 1
        lbl = f"M{idx}:{self.fmt_cm(sp.filtered_cm, False)}"
        self.markers.append(MarkerPin(sp.seq, sp.elapsed_s, sp.filtered_cm, lbl, sp.wall_time))
        self.log_event(f"Pinned marker {lbl} {self.unit_label()} @ {sp.wall_time}")
        self.dirty_graph = True

    def clear_markers(self):
        self.markers.clear()
        self.dirty_graph = True

    # ==========================================
    # VISUAL ULTRASONIC BEAM GAUGE & HISTOGRAM
    # ==========================================

    def draw_gauge(self):
        c = self.gauge_canvas
        t = self.t
        c.delete("all")
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 200 or h < 30:
            return

        pad_l = 78
        pad_r = 26
        bar_y1 = 16
        bar_y2 = h - 18
        track_w = max(60, w - pad_l - pad_r)

        # HC-SR04 sensor block on the left
        c.create_rectangle(10, 8, 62, h - 8, fill=t["accent_dark"], outline=t["accent"], width=1.5)
        c.create_oval(16, h / 2 - 12, 34, h / 2 + 6, fill=t["input_bg"], outline=t["muted"], width=1.5)
        c.create_oval(38, h / 2 - 12, 56, h / 2 + 6, fill=t["input_bg"], outline=t["muted"], width=1.5)
        c.create_text(36, h - 14, text="HC-SR04", fill="#FFFFFF", font=(self.font_ui, 6, "bold"))

        # Track representing slightly wider than [min_limit, max_limit]
        lo = self.min_limit_cm
        hi = self.max_limit_cm
        span = max(1.0, hi - lo)
        track_lo = max(0.0, lo - span * 0.12)
        track_hi = hi + span * 0.12
        track_span = max(1.0, track_hi - track_lo)

        def to_gx(cm):
            return pad_l + max(0.0, min(1.0, (cm - track_lo) / track_span)) * track_w

        # Full track
        c.create_rectangle(pad_l, bar_y1, pad_l + track_w, bar_y2, fill=blend_color(t["red"], t["canvas"], 0.15), outline=t["border"])
        # Safe zone
        gx_min = to_gx(lo)
        gx_max = to_gx(hi)
        c.create_rectangle(gx_min, bar_y1, gx_max, bar_y2, fill=blend_color(t["green"], t["canvas"], 0.22), outline=t["green"], width=1)

        # Scale labels
        c.create_text(gx_min, bar_y2 + 9, text=f"START {self.fmt_cm(lo)}", fill=t["green"], font=(self.font_mono, 7, "bold"))
        c.create_text(gx_max, bar_y2 + 9, text=f"END {self.fmt_cm(hi)}", fill=t["accent"], font=(self.font_mono, 7, "bold"))

        if self.last_point is None:
            c.create_text(pad_l + track_w / 2, (bar_y1 + bar_y2) / 2, text="ULTRASONIC BEAM IDLE", fill=t["dim"], font=(self.font_mono, 8, "bold"))
            return

        dist = self.last_point.filtered_cm
        tx = to_gx(dist)
        col = t["red"] if not self.last_point.in_range else (t["amber"] if self.last_point.alarm_active else t["green"])

        # Wave cone arcs traveling from sensor to target
        cy = (bar_y1 + bar_y2) / 2
        c.create_polygon(64, cy - 5, tx, bar_y1 + 2, tx, bar_y2 - 2, 64, cy + 5, fill=blend_color(col, t["canvas"], 0.22), outline="")
        wave_spacing = 24
        phase_off = (self.pulse_phase * 8) % wave_spacing
        wx = 74 + phase_off
        while wx < tx - 6:
            c.create_line(wx, cy - 6, wx, cy + 6, fill=col, width=1.2)
            wx += wave_spacing

        # Target reflector block
        c.create_rectangle(tx - 4, bar_y1 - 3, tx + 4, bar_y2 + 3, fill=col, outline="#FFFFFF", width=1)
        lbl_x = tx + 10 if tx < pad_l + track_w - 75 else tx - 10
        anc = "w" if tx < pad_l + track_w - 75 else "e"
        c.create_text(lbl_x, bar_y1 - 7, text=self.fmt_cm(dist), anchor=anc, fill=col, font=(self.font_mono, 8, "bold"))

    def draw_histogram(self):
        if not hasattr(self, "hist_canvas"):
            return
        c = self.hist_canvas
        t = self.t
        c.delete("all")
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 100 or h < 60:
            return
        if len(self.history) < 3:
            c.create_text(w / 2, h / 2, text="Need 3+ samples for histogram", fill=t["dim"], font=(self.font_ui, 8))
            return

        vals = [p.filtered_cm for p in self.history]
        lo = min(vals)
        hi = max(vals)
        if hi - lo < 0.05:
            lo -= 0.5
            hi += 0.5
        bins = 16
        bw = (hi - lo) / bins
        counts = [0] * bins
        for v in vals:
            idx = min(bins - 1, max(0, int((v - lo) / bw)))
            counts[idx] += 1
        max_c = max(counts) or 1

        pad_l, pad_r, pad_t, pad_b = 10, 10, 14, 22
        pw = w - pad_l - pad_r
        ph = h - pad_t - pad_b
        bar_w = pw / bins
        for i, cnt in enumerate(counts):
            x0 = pad_l + i * bar_w + 1
            x1 = pad_l + (i + 1) * bar_w - 1
            bh = (cnt / max_c) * ph
            y0 = pad_t + ph - bh
            mid_cm = lo + (i + 0.5) * bw
            col = t["green"] if (self.min_limit_cm <= mid_cm <= self.max_limit_cm) else t["red"]
            c.create_rectangle(x0, y0, x1, pad_t + ph, fill=col, outline="")

        c.create_line(pad_l, pad_t + ph, pad_l + pw, pad_t + ph, fill=t["border"])
        c.create_text(pad_l, h - 9, text=self.fmt_cm(lo, False), anchor="w", fill=t["muted"], font=(self.font_mono, 7))
        c.create_text(w / 2, h - 9, text=f"Distribution ({self.unit_label()})", anchor="center", fill=t["dim"], font=(self.font_ui, 7))
        c.create_text(w - pad_r, h - 9, text=self.fmt_cm(hi, False), anchor="e", fill=t["muted"], font=(self.font_mono, 7))

    # ==========================================
    # KPI, TABLE & LOOP
    # ==========================================

    def update_kpis(self):
        t = self.t
        sp = self.last_point
        u = self.unit_label()
        d = self.unit_decimals()

        # Live distance card
        if sp is None:
            self.kpi_live_val.config(text=f"--- {u}", fg=t["dim"])
            self.kpi_live_sub.config(text="Waiting for signal...")
            self.kpi_live_bar.config(bg=t["border"])
            self.kpi_zone_val.config(text="IDLE", fg=t["dim"])
            self.kpi_zone_bar.config(bg=t["border"])
        else:
            col = t["red"] if not sp.in_range else (t["amber"] if sp.alarm_active else t["green"])
            self.kpi_live_val.config(text=self.fmt_cm(sp.filtered_cm), fg=col)
            self.kpi_live_bar.config(bg=col)
            v_u = self.cm_to_unit(sp.velocity_cm_s)
            motion = "Approaching ↓" if sp.velocity_cm_s < -0.5 else ("Receding ↑" if sp.velocity_cm_s > 0.5 else "Steady •")
            self.kpi_live_sub.config(text=f"{motion} ({v_u:+.{d}f} {u}/s)")

            if sp.alarm_active:
                if self.alarm_flash_var.get() and int(self.pulse_phase * 2) % 2 == 0:
                    z_txt = "ALERT !"
                    z_col = t["red"]
                else:
                    z_txt = "ALARM"
                    z_col = t["amber"]
            elif not sp.in_range:
                z_txt = "BELOW MIN" if sp.filtered_cm < self.min_limit_cm else "ABOVE MAX"
                z_col = t["red"]
            else:
                z_txt = "IN RANGE"
                z_col = t["green"]
            self.kpi_zone_val.config(text=z_txt, fg=z_col)
            self.kpi_zone_bar.config(bg=z_col)

        # Min / Max
        if self.stats_min is not None and self.stats_max is not None:
            self.kpi_minmax_val.config(text=f"{self.fmt_cm(self.stats_min, False)} / {self.fmt_cm(self.stats_max, False)}")
            self.kpi_minmax_sub.config(text=f"Span: {self.fmt_cm(self.stats_max - self.stats_min)}")
        else:
            self.kpi_minmax_val.config(text="--- / ---")
            self.kpi_minmax_sub.config(text="Span: ---")

        # Average
        if self.stats_count > 0:
            avg_cm = self.stats_sum / self.stats_count
            self.kpi_avg_val.config(text=self.fmt_cm(avg_cm))
        else:
            self.kpi_avg_val.config(text=f"--- {u}")
        mid_cm = (self.min_limit_cm + self.max_limit_cm) / 2.0
        self.kpi_avg_sub.config(text=f"Limit mid: {self.fmt_cm(mid_cm)}")

        # Std Dev / Stability
        if len(self.history) >= 2:
            vals = [p.filtered_cm for p in list(self.history)[-150:]]
            sd = statistics.stdev(vals)
            stab = "Very Stable" if sd < 0.15 else ("Stable" if sd < 0.4 else ("Moderate" if sd < 1.0 else "Noisy"))
            self.kpi_std_val.config(text=f"±{self.fmt_cm(sd)}")
            self.kpi_std_sub.config(text=f"Stability: {stab}")
        else:
            self.kpi_std_val.config(text=f"--- {u}")
            self.kpi_std_sub.config(text="Stability: ---")

        # Echo / Raw
        if self.last_raw_cm is not None:
            self.kpi_echo_val.config(text=f"{self.last_echo_us:,} µs")
            self.kpi_echo_sub.config(text=f"Raw: {self.fmt_cm(self.last_raw_cm)} | ARD: {'VALID' if self.last_arduino_valid else '0'}")
        else:
            self.kpi_echo_val.config(text="--- µs")
            self.kpi_echo_sub.config(text="Raw: --- | ARD: ---")

        # Range summary
        pct = (self.in_range_count / self.stats_count * 100.0) if self.stats_count > 0 else 0.0
        self.kpi_zone_sub.config(text=f"In-range: {pct:.0f}%  |  {self.fmt_cm(self.min_limit_cm, False)}–{self.fmt_cm(self.max_limit_cm)}")
        self.range_chip.config(text=f"LIMITS: {self.fmt_cm(self.min_limit_cm)} → {self.fmt_cm(self.max_limit_cm)}")

        # Sample rate
        now_m = time.monotonic()
        recent = [ts for ts in self.packet_timestamps if now_m - ts <= 2.0]
        hz = (len(recent) / 2.0) if recent else 0.0
        self.rate_label.config(text=f"{hz:.1f} Hz")

        # Recording badge
        if self.recording:
            blink = int(self.pulse_phase * 2) % 2 == 0
            self.rec_badge.config(text=f"● REC {self.rec_rows}", bg=t["red"] if blink else t["red_dark"], fg="#FFFFFF")
            el = time.monotonic() - self.rec_start_time
            self.rec_status_lbl.config(text=f"Recording: {os.path.basename(self.rec_path)}\nRows: {self.rec_rows}  |  Elapsed: {el:.1f}s")
        else:
            self.rec_badge.config(text="REC OFF", bg=t["panel"], fg=t["dim"])

        # Footer status
        age_txt = f"{(now_m - self.last_packet_mono):.1f}s ago" if self.last_packet_mono > 0 else "—"
        self.status_right.config(
            text=f"Last: {age_txt}  |  Samples: {self.stats_count}  |  Invalid: {self.invalid_packets}  |  Spikes: {self.spike_count}"
        )

    def refresh_table(self):
        if not hasattr(self, "tree"):
            return
        self.tree.delete(*self.tree.get_children())
        for sp in reversed(list(self.history)[-70:]):
            if sp.alarm_active:
                st, tag = "ALARM", "alarm"
            elif not sp.in_range:
                st, tag = "OUT", "out"
            else:
                st, tag = "OK", "ok"
            self.tree.insert(
                "", "end",
                values=(
                    sp.seq, sp.wall_time,
                    self.fmt_cm(sp.filtered_cm, False),
                    self.fmt_cm(sp.raw_cm, False),
                    sp.echo_us, st,
                ),
                tags=(tag,),
            )

    def refresh_all_views(self):
        self.update_kpis()
        self.draw_graph()
        self.draw_gauge()
        self.refresh_table()
        self.draw_histogram()

    def update_loop(self):
        # Drain queue
        processed = 0
        while processed < 80:
            try:
                item = self.data_queue.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "ERROR":
                self.disconnect(unexpected=True)
                self.log_event(f"Serial error: {item[1]}")
                break
            elif kind == "DATA":
                _, ts_ms, echo_us, dist_cm, valid = item
                self.process_sample(ts_ms, echo_us, dist_cm, valid)
            processed += 1

        self.pulse_phase += 0.28
        self.update_kpis()

        if self.dirty_graph or self.last_point is not None:
            self.draw_graph()
            self.dirty_graph = False

        self.draw_gauge()

        self.table_update_counter += 1
        if self.table_update_counter >= 6:  # ~4 Hz table/hist refresh for smooth UI
            self.table_update_counter = 0
            if self.dirty_table:
                self.refresh_table()
                self.dirty_table = False
            if self.dirty_hist:
                self.draw_histogram()
                self.dirty_hist = False

        self.root.after(40, self.update_loop)

    # ==========================================
    # RECORDING & EXPORTS
    # ==========================================

    def toggle_recording(self):
        if self.recording:
            self.stop_recording()
        else:
            self.start_recording()

    def start_recording(self):
        os.makedirs(RECORDINGS_DIR, exist_ok=True)
        default_name = f"ultrasonic_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        path = filedialog.asksaveasfilename(
            title="Start Live CSV Recording",
            initialdir=RECORDINGS_DIR,
            initialfile=default_name,
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
        )
        if not path:
            return
        try:
            self.rec_file = open(path, "w", newline="", encoding="utf-8")
            self.rec_writer = csv.writer(self.rec_file)
            self.rec_writer.writerow([
                "Index", "WallTime", "Time_ms", "Elapsed_s", "Echo_us",
                "Raw_cm", "Filtered_cm", "Unit_Value", "Unit",
                "Velocity_cm_s", "In_Range", "Alarm", "Arduino_Valid",
            ])
            self.rec_path = path
            self.rec_rows = 0
            self.rec_start_time = time.monotonic()
            self.recording = True
            self.rec_btn.config(text="Stop Recording", bg=self.t["red"])
            self.log_event(f"Live CSV recording started: {os.path.basename(path)}")
        except Exception as exc:
            self.rec_file = None
            self.rec_writer = None
            messagebox.showerror("Recording Error", str(exc))

    def stop_recording(self):
        self.recording = False
        f = self.rec_file
        self.rec_file = None
        self.rec_writer = None
        if f:
            try:
                f.flush()
                f.close()
            except Exception:
                pass
        if hasattr(self, "rec_btn"):
            self.rec_btn.config(text="Start Live Recording", bg=self.t["green"])
        if hasattr(self, "rec_status_lbl"):
            self.rec_status_lbl.config(text=f"Saved {self.rec_rows} rows to {os.path.basename(self.rec_path)}" if self.rec_path else "Not recording")
        if self.rec_path:
            self.log_event(f"Recording stopped ({self.rec_rows} rows saved).")

    def export_csv(self):
        if not self.history:
            messagebox.showinfo("Export CSV", "No data to export yet.")
            return
        os.makedirs(RECORDINGS_DIR, exist_ok=True)
        default_name = f"ultrasonic_session_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        path = filedialog.asksaveasfilename(
            title="Export Session CSV",
            initialdir=RECORDINGS_DIR,
            initialfile=default_name,
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
        )
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                wr = csv.writer(f)
                wr.writerow([
                    "Index", "WallTime", "Time_ms", "Elapsed_s", "Echo_us",
                    "Raw_cm", "Filtered_cm", "MovingAvg_cm", "Unit_Value", "Unit",
                    "Velocity_cm_s", "In_Range", "Alarm", "Arduino_Valid",
                ])
                for sp in self.history:
                    wr.writerow([
                        sp.seq, sp.wall_time, sp.ts_ms, f"{sp.elapsed_s:.3f}", sp.echo_us,
                        f"{sp.raw_cm:.3f}", f"{sp.filtered_cm:.3f}", f"{sp.ma_cm:.3f}",
                        f"{self.cm_to_unit(sp.filtered_cm):.{self.unit_decimals()}f}", self.unit_label(),
                        f"{sp.velocity_cm_s:.2f}", 1 if sp.in_range else 0,
                        1 if sp.alarm_active else 0, 1 if sp.arduino_valid else 0,
                    ])
            self.log_event(f"Exported {len(self.history)} samples to {os.path.basename(path)}")
            messagebox.showinfo("CSV Exported", f"Saved {len(self.history)} samples to:\n{path}")
        except Exception as exc:
            messagebox.showerror("Export Error", str(exc))

    def build_stats_summary_text(self):
        vals = [p.filtered_cm for p in self.history]
        sd = statistics.stdev(vals) if len(vals) >= 2 else 0.0
        avg = (self.stats_sum / self.stats_count) if self.stats_count else 0.0
        pct = (self.in_range_count / self.stats_count * 100.0) if self.stats_count else 0.0
        lines = [
            "SMART ULTRASONIC LAB | HC-SR04 - SESSION SUMMARY",
            "=" * 50,
            f"Timestamp:        {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Display Unit:     {self.unit_label()}",
            f"Distance Limits:  {self.fmt_cm(self.min_limit_cm)} -> {self.fmt_cm(self.max_limit_cm)}",
            f"Total Samples:    {self.stats_count}",
            f"Invalid Packets:  {self.invalid_packets}",
            f"Rejected Spikes:  {self.spike_count}",
            f"Alarm Triggers:   {self.alarm_count}",
            f"In-Range Ratio:   {pct:.1f}%",
            f"Min Distance:     {self.fmt_cm(self.stats_min)}",
            f"Max Distance:     {self.fmt_cm(self.stats_max)}",
            f"Mean Distance:    {self.fmt_cm(avg)}",
            f"Std Dev (Jitter): ±{self.fmt_cm(sd)}",
            f"Filters:          Median={self.median_size_var.get()}, EMA={self.ema_alpha_var.get():.2f}, MA={self.ma_enabled_var.get()}",
            f"Calibration:      Offset={self.offset_cm_var.get():+.3f} cm, Scale={self.scale_var.get():.3f}, TempComp={self.temp_comp_var.get()} ({self.temp_c_var.get():.1f}°C)",
        ]
        return "\n".join(lines)

    def export_stats_report(self):
        os.makedirs(RECORDINGS_DIR, exist_ok=True)
        default_name = f"ultrasonic_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        path = filedialog.asksaveasfilename(
            title="Export Statistics Report",
            initialdir=RECORDINGS_DIR,
            initialfile=default_name,
            defaultextension=".txt",
            filetypes=[("Text files", "*.txt")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.build_stats_summary_text() + "\n")
            self.log_event(f"Stats report saved: {os.path.basename(path)}")
            messagebox.showinfo("Report Saved", f"Saved report to:\n{path}")
        except Exception as exc:
            messagebox.showerror("Export Error", str(exc))

    def copy_stats_clipboard(self):
        txt = self.build_stats_summary_text()
        self.root.clipboard_clear()
        self.root.clipboard_append(txt)
        self.log_event("Statistics summary copied to clipboard.")

    def export_png(self):
        """Render a crisp 1600x900 PNG directly with Pillow (no screenshot hack)."""
        if not HAS_PIL:
            messagebox.showwarning("Pillow Required", "Pillow is not installed. Install with:\npip install pillow")
            return
        os.makedirs(RECORDINGS_DIR, exist_ok=True)
        default_name = f"ultrasonic_graph_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        path = filedialog.asksaveasfilename(
            title="Save Graph Image (PNG)",
            initialdir=RECORDINGS_DIR,
            initialfile=default_name,
            defaultextension=".png",
            filetypes=[("PNG Image", "*.png")],
        )
        if not path:
            return
        try:
            self._render_graph_png(path)
            self.log_event(f"Graph PNG saved: {os.path.basename(path)}")
            messagebox.showinfo("PNG Saved", f"Saved high-res graph image to:\n{path}")
        except Exception as exc:
            messagebox.showerror("PNG Export Error", str(exc))

    def _render_graph_png(self, path, width=1600, height=900):
        t = self.t
        img = Image.new("RGB", (width, height), hex_to_rgb(t["panel"]))
        dr = ImageDraw.Draw(img)

        try:
            f_title = ImageFont.truetype("segoeui.ttf", 28)
            f_sub = ImageFont.truetype("segoeui.ttf", 18)
            f_tick = ImageFont.truetype("consola.ttf", 16)
            f_bold = ImageFont.truetype("consolab.ttf", 17)
        except Exception:
            f_title = f_sub = f_tick = f_bold = ImageFont.load_default()

        vis = self.get_visible_samples()
        y_lo_cm, y_hi_cm = self.compute_y_bounds_cm(vis)
        y_lo_u, y_hi_u = self.cm_to_unit(y_lo_cm), self.cm_to_unit(y_hi_cm)
        y_span_cm = max(1e-6, y_hi_cm - y_lo_cm)
        y_span_u = max(1e-6, y_hi_u - y_lo_u)

        left, right, top, bottom = 110, width - 135, 110, height - 90
        pw, ph = right - left, bottom - top

        dr.text((left, 26), f"SMART ULTRASONIC LAB  |  HC-SR04  ({self.unit_label()})", fill=hex_to_rgb(t["text"]), font=f_title)
        sub = f"Limits: {self.fmt_cm(self.min_limit_cm)} -> {self.fmt_cm(self.max_limit_cm)}   |   Samples: {self.stats_count}   |   {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        dr.text((left, 64), sub, fill=hex_to_rgb(t["muted"]), font=f_sub)

        dr.rectangle([left, top, right, bottom], fill=hex_to_rgb(t["canvas"]), outline=hex_to_rgb(t["border"]), width=2)

        def to_y(cm_val):
            return bottom - ((cm_val - y_lo_cm) / y_span_cm) * ph

        # Zones
        if self.show_zones_var.get():
            yl_min = max(top, min(bottom, to_y(self.min_limit_cm)))
            yl_max = max(top, min(bottom, to_y(self.max_limit_cm)))
            if yl_max > top:
                dr.rectangle([left + 2, top + 2, right - 2, yl_max], fill=hex_to_rgb(blend_color(t["red"], t["canvas"], 0.08)))
            if yl_min > yl_max:
                dr.rectangle([left + 2, yl_max, right - 2, yl_min], fill=hex_to_rgb(blend_color(t["green"], t["canvas"], 0.08)))
            if bottom > yl_min:
                dr.rectangle([left + 2, yl_min, right - 2, bottom - 2], fill=hex_to_rgb(blend_color(t["red"], t["canvas"], 0.08)))

        # Grid & Y ticks
        for vu in generate_ticks(y_lo_u, y_hi_u, 8):
            y = to_y(self.unit_to_cm(vu))
            if top <= y <= bottom:
                dr.line([(left, y), (right, y)], fill=hex_to_rgb(t["grid_major"]), width=1)
                dr.text((left - 14, y - 9), format_tick(vu, y_span_u), fill=hex_to_rgb(t["muted"]), font=f_tick, anchor="rm")

        # Limits
        if self.show_limits_var.get():
            for cm_v, lbl, col in [(self.max_limit_cm, "END", t["accent"]), (self.min_limit_cm, "START", t["green"])]:
                if y_lo_cm <= cm_v <= y_hi_cm:
                    y = to_y(cm_v)
                    dr.line([(left, y), (right, y)], fill=hex_to_rgb(col), width=3)
                    dr.text((right + 10, y - 8), f"{lbl} {self.fmt_cm(cm_v, False)}", fill=hex_to_rgb(col), font=f_bold)

        # Data
        if len(vis) >= 2:
            x_mode = self.x_axis_mode_var.get()
            xs_val = [p.seq if x_mode == "samples" else p.elapsed_s for p in vis]
            x_min, x_max = xs_val[0], max(xs_val[0] + 1e-6, xs_val[-1])
            x_span = x_max - x_min

            def to_x(v):
                return left + ((v - x_min) / x_span) * pw

            for xv in generate_ticks(x_min, x_max, 8):
                x = to_x(xv)
                if left <= x <= right:
                    dr.line([(x, top), (x, bottom)], fill=hex_to_rgb(t["grid_major"]), width=1)
                    lbl = f"#{int(round(xv))}" if x_mode == "samples" else f"{xv:.1f}s"
                    dr.text((x, bottom + 14), lbl, fill=hex_to_rgb(t["muted"]), font=f_tick, anchor="ma")

            if self.show_raw_var.get():
                pts = [(to_x(xv), max(top, min(bottom, to_y(p.raw_cm)))) for xv, p in zip(xs_val, vis)]
                dr.line(pts, fill=hex_to_rgb(t["purple"]), width=2)

            if self.show_filtered_var.get():
                pts = [(to_x(xv), max(top, min(bottom, to_y(p.filtered_cm)))) for xv, p in zip(xs_val, vis)]
                dr.line(pts, fill=hex_to_rgb(t["accent"]), width=4)

        dr.text(((left + right) / 2, height - 42), "Sample Index (#)" if self.x_axis_mode_var.get() == "samples" else "Elapsed Time (s)", fill=hex_to_rgb(t["text"]), font=f_sub, anchor="ma")
        dr.rectangle([left, top, right, bottom], outline=hex_to_rgb(t["border"]), width=2)
        img.save(path, "PNG")

    # ==========================================
    # SHUTDOWN
    # ==========================================

    def close(self):
        self.save_config(silent=True)
        self.stop_recording()
        self.stop_simulation()
        self.disconnect()
        self.root.destroy()


# ==========================================
# ENTRY POINT
# ==========================================

def enable_windows_dpi():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


if __name__ == "__main__":
    enable_windows_dpi()
    root = tk.Tk()
    app = SmartUltrasonicApp(root)
    root.mainloop()
