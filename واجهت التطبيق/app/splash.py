"""Cinematic opening splash built on the supplied opening artwork
(assets/splash.jpg — 'الايقونه الافتتاحية.jpg').

The artwork already contains the university shield, grid, frame and the
LOADING plate. On top of it we animate, over ~6.5s:
 0.0-1.2s  fade from black + slow zoom-out settle; frame corners glow in sequence,
           a light pulse travels top edge -> side edges; radar ticks drift
 0.8-3.0s  grid intersections sparkle in a travelling wave; a vertical scan
           passes the grid; light pulses travel between grid points
 1.4-3.8s  blue back-glow breathes up behind the shield
 2.5-6.2s  loading fill 0 -> 100% inside the LOADING plate, inner pulses,
           circuit lines grow from the plate sides, % + status text (AR/EN)
 3.0-4.8s  laser sweep left -> right across the whole screen
 3.4-5.4s  metallic (silver) shine sweeps diagonally across shield + plate
"""
import random
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, Signal
from PySide6.QtGui import QPainter, QColor, QPen, QLinearGradient, QRadialGradient, QFont, QPixmap, QPainterPath
from PySide6.QtWidgets import QWidget

def _clamp01(v): return max(0.0, min(1.0, v))
def _ease(t):
    t = _clamp01(t); return 1 - (1 - t) ** 3
def _seg(t, a, b):
    return _ease((t - a) / (b - a)) if b > a else (1.0 if t >= b else 0.0)

W, H = 1280, 720

class Splash(QWidget):
    finished = Signal()

    def __init__(self, splash_path: str, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setFixedSize(W, H)
        self.art = QPixmap(splash_path)
        self.t0 = 0
        self.duration = 6500
        self._done = False
        random.seed(42)
        self.pulses = [(random.random(), random.random(), random.random(), random.random(), random.random()*2)
                       for _ in range(24)]
        self.timer = QTimer(self); self.timer.timeout.connect(self._tick); self.timer.start(16)

    def _tick(self):
        self.t0 += 16
        if self.t0 >= self.duration and not self._done:
            self._done = True; self.timer.stop(); self.finished.emit(); return
        self.update()

    # artwork is 1918x1079 (16:9) -> fits 1280x720 exactly
    def _artwork(self, p: QPainter, t: float):
        if self.art.isNull():
            p.fillRect(self.rect(), QColor(9, 22, 34)); return
        zoom = 1.07 - 0.07 * _seg(t, 0, 2600)          # slow settle zoom
        fade = _seg(t, 0, 900)
        dw, dh = W * zoom, H * zoom
        p.setOpacity(fade)
        p.drawPixmap(QRectF((W-dw)/2, (H-dh)/2, dw, dh), self.art,
                     QRectF(0, 0, self.art.width(), self.art.height()))
        p.setOpacity(1.0)
        if fade < 1:                                    # fade from black
            p.fillRect(self.rect(), QColor(0, 0, 0, int(255 * (1 - fade))))

    def _frame_light(self, p: QPainter, t: float):
        m = 34
        rect = QRectF(m, m, W - 2*m, H - 2*m)
        # corners glow in sequence
        corners = [rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft()]
        signs = [(1, 1), (-1, 1), (-1, -1), (1, -1)]
        for i, c in enumerate(corners):
            a = _seg(t, 200 + i*260, 800 + i*260)
            if a <= 0: continue
            sx, sy = signs[i]
            p.setPen(QPen(QColor(190, 230, 255, int(235*a)), 2.6))
            p.drawLine(c, QPointF(c.x() + 52*sx, c.y()))
            p.drawLine(c, QPointF(c.x(), c.y() + 52*sy))
        # travelling pulse: top edge, then both sides
        pt = _seg(t, 1000, 2300)
        if 0 < pt < 1:
            p.setPen(QPen(QColor(150, 220, 255, 230), 2.6))
            if pt < 0.45:
                x = rect.x() + rect.width() * (pt / 0.45)
                p.drawLine(QPointF(max(rect.x(), x-90), rect.y()), QPointF(min(rect.right(), x), rect.y()))
            else:
                q = (pt - 0.45) / 0.55
                y = rect.y() + rect.height() * q
                p.drawLine(QPointF(rect.x(), max(rect.y(), y-50)), QPointF(rect.x(), y))
                p.drawLine(QPointF(rect.right(), max(rect.y(), y-50)), QPointF(rect.right(), y))
        # radar ticks creeping on left/right inner edges
        p.setPen(QPen(QColor(170, 210, 240, 120), 1.0))
        for i in range(22):
            y = m + 26 + i * ((H - 2*m - 52) / 21)
            ln = 13 if i % 6 == 0 else 6
            off = ((i * 5 + int(t / 45)) % 3) - 1
            p.drawLine(QPointF(m + 6 + off, y), QPointF(m + 6 + ln + off, y))
            p.drawLine(QPointF(W - m - 6 - ln - off, y), QPointF(W - m - 6 - off, y))

    def _grid_life(self, p: QPainter, t: float):
        a = _seg(t, 800, 2200)
        if a <= 0: return
        m, step = 70, 78
        # intersection wave sparkle (soft, sits over the baked grid)
        gx, col = m, 0
        while gx < W - m:
            gy, row = m, 0
            while gy < H - m:
                phase = ((gx + gy) / 850.0 - t / 1500.0) % 1.0
                glow = max(0.0, 1 - phase * 5) * a
                if glow > 0.15:
                    rg = QRadialGradient(gx, gy, 13)
                    rg.setColorAt(0, QColor(170, 225, 255, int(110 * glow)))
                    rg.setColorAt(1, QColor(170, 225, 255, 0))
                    p.fillRect(QRectF(gx-13, gy-13, 26, 26), rg)
                gy += step; row += 1
            gx += step; col += 1
        # vertical scan across the grid
        st = _seg(t, 1500, 2900)
        if 0 < st < 1:
            sx = m + (W - 2*m) * st
            g = QLinearGradient(sx-45, 0, sx+45, 0)
            g.setColorAt(0, QColor(130, 205, 255, 0)); g.setColorAt(0.5, QColor(150, 220, 255, 80)); g.setColorAt(1, QColor(130, 205, 255, 0))
            p.fillRect(QRectF(sx-45, m, 90, H - 2*m), g)
        # pulses travelling point -> point
        p.setPen(Qt.NoPen)
        for (fx, fy, tx, ty, ph) in self.pulses:
            cyc = ((t / 2700.0) + ph) % 1.0
            if cyc > 0.5: continue
            tt = cyc / 0.5
            x0, y0 = m + fx*(W-2*m), m + fy*(H-2*m)
            x1, y1 = m + tx*(W-2*m), m + ty*(H-2*m)
            px, py = x0 + (x1-x0)*tt, y0 + (y1-y0)*tt
            p.setBrush(QColor(160, 225, 255, int(190*a)))
            p.drawEllipse(QPointF(px, py), 2.3, 2.3)

    def _shield_glow_and_shine(self, p: QPainter, t: float):
        cx, cy = W/2, H/2 - 145     # shield centre in the artwork
        glow = _seg(t, 1600, 3600)
        if glow > 0:
            rg = QRadialGradient(cx, cy, 300)
            rg.setColorAt(0, QColor(80, 165, 230, int(70 * glow)))
            rg.setColorAt(1, QColor(80, 165, 230, 0))
            p.fillRect(QRectF(cx-300, cy-300, 600, 600), rg)
        # metallic shine: diagonal silver band across shield + loading plate
        st = (t - 3400) / 2000.0
        if 0 <= st <= 1:
            region = QRectF(cx-300, cy-260, 600, 470)
            p.save()
            clip = QPainterPath(); clip.addRect(region); p.setClipPath(clip)
            sx = region.left() - 220 + (region.width() + 440) * st
            path = QPainterPath()
            path.moveTo(sx, region.bottom()); path.lineTo(sx + 200, region.top())
            path.lineTo(sx + 310, region.top()); path.lineTo(sx + 110, region.bottom()); path.closeSubpath()
            g = QLinearGradient(sx, 0, sx + 300, 0)
            g.setColorAt(0, QColor(255,255,255,0)); g.setColorAt(0.5, QColor(235,245,255,105)); g.setColorAt(1, QColor(255,255,255,0))
            p.fillPath(path, g)
            p.restore()

    def _laser(self, p: QPainter, t: float):
        st = (t - 2950) / 1700.0
        if not (0 <= st <= 1): return
        x = W * st
        g = QLinearGradient(x-80, 0, x+80, 0)
        g.setColorAt(0, QColor(150, 220, 255, 0)); g.setColorAt(0.5, QColor(175, 235, 255, 115)); g.setColorAt(1, QColor(150, 220, 255, 0))
        p.fillRect(QRectF(x-80, 0, 160, H), g)
        p.setPen(QPen(QColor(195, 242, 255, 230), 1.7))
        p.drawLine(QPointF(x, 0), QPointF(x, H))

    def _loading(self, p: QPainter, t: float):
        prog = _seg(t, 2500, 6200)
        # LOADING plate baked in the artwork (fractions of 1280x720)
        plate = QRectF(W*0.405, H*0.862, W*0.197, H*0.064)
        cx, cy = plate.center().x(), plate.center().y()
        # circuit lines growing from both sides of the plate
        side = _seg(t, 2800, 4400)
        if side > 0:
            p.setPen(QPen(QColor(160, 210, 240, int(200*side)), 1.4))
            for s in (-1, 1):
                x0 = cx + s*(plate.width()/2 + 10)
                p.drawLine(QPointF(x0, cy-9), QPointF(x0 + s*92*side, cy-9))
                p.drawLine(QPointF(x0, cy+9), QPointF(x0 + s*58*side, cy+9))
                p.setBrush(QColor(170, 225, 255, int(230*side))); p.setPen(Qt.NoPen)
                p.drawEllipse(QPointF(x0 + s*92*side, cy-9), 2.6, 2.6)
                p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor(160, 210, 240, int(200*side)), 1.4))
        # fill inside the plate (covers the baked "LOADING" text with our own)
        inner = QRectF(plate.x()+7, plate.y()+4, plate.width()-14, plate.height()-8)
        # clean silver plate face (covers baked LOADING text) under the blue fill
        p.save()
        _clip = QPainterPath(); _clip.addRoundedRect(inner, 7, 7); p.setClipPath(_clip)
        _sg = QLinearGradient(0, inner.top(), 0, inner.bottom())
        _sg.setColorAt(0, QColor(205, 220, 232)); _sg.setColorAt(0.5, QColor(165, 185, 202)); _sg.setColorAt(1, QColor(130, 152, 172))
        p.fillRect(inner, _sg)
        p.restore()
        fw = inner.width() * prog
        if fw > 2:
            fr = QRectF(inner.x(), inner.y(), fw, inner.height())
            p.save()
            clip = QPainterPath(); clip.addRoundedRect(fr, 7, 7); p.setClipPath(clip)
            g = QLinearGradient(0, inner.top(), 0, inner.bottom())
            g.setColorAt(0, QColor(165, 215, 245)); g.setColorAt(0.5, QColor(80, 150, 205)); g.setColorAt(1, QColor(45, 105, 165))
            p.fillRect(fr, g)
            p.setPen(Qt.NoPen); p.setBrush(QColor(230, 248, 255, 130))
            for i in range(3):
                px = inner.x() + fw * (((t/650.0) + i/3.0) % 1.0)
                p.drawRect(QRectF(px, inner.y()+3, 20, inner.height()-6))
            st = (t - 3700) / 1700.0
            if 0 <= st <= 1:
                sx = inner.x() + (inner.width()+120)*st - 60
                sg = QLinearGradient(sx-26, 0, sx+26, 0)
                sg.setColorAt(0, QColor(255,255,255,0)); sg.setColorAt(0.5, QColor(255,255,255,160)); sg.setColorAt(1, QColor(255,255,255,0))
                p.fillRect(QRectF(sx-26, inner.y(), 52, inner.height()), sg)
            p.restore()
        # repaint a clean plate face above the fill's left edge so text stays readable:
        p.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        p.setPen(QColor(22, 48, 74, 250))
        p.drawText(plate, Qt.AlignmentFlag.AlignCenter, f"LOADING  {int(prog*100)}%")
        # status text (left of plate, over the baked small text)
        statuses = [(0.0, "INITIALIZING…"),
                    (0.35, "SCANNING…"),
                    (0.65, "LOADING MODULES…"),
                    (0.93, "SYSTEM READY")]
        cur = statuses[0][1]
        for th, s in statuses:
            if prog >= th: cur = s
        # status sits left of the small baked text next to the plate
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold)); p.setPen(QColor(175, 210, 230, 225))
        p.drawText(QRectF(plate.x()-315, cy-17, 200, 34),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, cur)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self.t0
        self._artwork(p, t)
        self._grid_life(p, t)
        self._shield_glow_and_shine(p, t)
        self._frame_light(p, t)
        self._laser(p, t)
        self._loading(p, t)
        # final frame flash when complete
        if t > 6100:
            a = _seg(t, 6100, 6500)
            p.fillRect(self.rect(), QColor(190, 230, 255, int(38*a)))
        p.end()
