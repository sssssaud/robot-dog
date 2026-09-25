#!/usr/bin/env python3
"""
display.py  -  SH1106 OLED face for RoboDog: expressive eye + stats + boot anims.

1.3" OLEDs use the SH1106 controller -> luma.oled.   Install:  uv add luma.oled

SMOOTHNESS: add  dtparam=i2c_arm_baudrate=400000  to /boot/firmware/config.txt
and reboot (default 100kHz caps the OLED ~10fps).

VERTICAL MOUNT: set ROTATE / pass --rotate N. 1 = 90deg portrait.

EXPRESSIONS (face): neutral happy angry sad tired sparkle(anime) love surprised
MODES: "face" / "stats"
BOOT:  "cute" (eye wakes up) or "terminal" (console boot text)

RUN STANDALONE:
    uv run python display.py                     # calm cute face
    uv run python display.py --expr sparkle       # anime sparkle eyes
    uv run python display.py --boot               # cute boot, then face
    uv run python display.py --boot terminal      # terminal-style boot
    uv run python display.py --cycle --demo       # showcase all expressions, moving
    uv run python display.py --stats --rotate 3

FROM main.py:  display.start(boot="cute")  or  display.start(boot="terminal")
WEB UI:  set_mode("angry") / set_mode("sparkle") also works (switches expression)

INTERFACE: DisplayManager(state_fn, i2c=...) .start(boot=False) .ok .cheer()
           .set_mode(name) .toggle() .set_expression(name) .cycle_expression() .stop()
"""

import math
import random
import threading
import time

try:
    from luma.core.interface.serial import i2c as luma_i2c
    from luma.oled.device import sh1106
    from PIL import Image, ImageDraw, ImageFont, ImageChops
    _LIBS_OK = True
except ImportError:
    _LIBS_OK = False

PANEL_W, PANEL_H = 128, 64
ROTATE = 1
FPS = 20
EASE_TAU = 0.10
STATE_HZ = 10
BOOT_NAME = "KIRO"          # shown by the LDR-style boot intro

MODES = ("face", "stats")
_ALIASES = {"face": "face", "eye": "face", "eyes": "face",
            "stats": "stats", "stat": "stats", "info": "stats",
            "telemetry": "stats", "data": "stats", "status": "stats"}

EXPRESSIONS = ("neutral", "happy", "angry", "sad", "tired", "sparkle", "love", "surprised")
_EXPR_ALIASES = {e: e for e in EXPRESSIONS}
_EXPR_ALIASES.update({"anime": "sparkle", "kawaii": "sparkle", "star": "sparkle",
                      "mad": "angry", "heart": "love", "sleepy": "tired", "wow": "surprised"})


def _load_font(size):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default()
    except Exception:
        return None


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _ease(p):
    return 0.5 - 0.5 * math.cos(math.pi * _clamp(p, 0.0, 1.0))


class DisplayManager:
    def __init__(self, state_fn, i2c=None, addresses=(0x3C, 0x3D), port=1, rotate=None):
        self.state_fn = state_fn
        self.addresses = addresses
        self.port = port
        self.rotate = ROTATE if rotate is None else rotate
        self.devices = []
        self.ok = False
        self.mode = "face"
        self.expression = "neutral"
        self._cheer_until = 0.0
        self._stop = False
        self._boot = False
        self._thread = None
        self._font_sm = _load_font(11) if _LIBS_OK else None
        self._font_kiro = _load_font(30) if _LIBS_OK else None
        self._look_x = 0.0
        self._look_y = 0.0
        self._open = 1.0
        self._blink_start = -10.0
        self._next_blink = 0.0
        self._happy = False
        self._state = {}
        self._last_state_t = 0.0
        self._last_frame = 0.0

    # ---------- lifecycle ----------
    def start(self, boot=False):
        if not _LIBS_OK:
            print("Display libs missing. Run:  uv add luma.oled")
            self.ok = False
            return
        for addr in self.addresses:
            try:
                serial = luma_i2c(port=self.port, address=addr)
                self.devices.append(sh1106(serial, width=PANEL_W, height=PANEL_H,
                                           rotate=self.rotate))
            except Exception:
                pass
        self.ok = len(self.devices) > 0
        if not self.ok:
            print("No OLED responded (expected 0x3C / 0x3D). Check wiring/power.")
            return
        self._boot = boot
        self._next_blink = time.time() + 2.0
        self._last_frame = time.time()
        print(f"OLED: {len(self.devices)} screen(s), canvas {self.devices[0].size}, "
              f"mode={self.mode}, expr={self.expression}, boot={boot}.")
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True

    def cheer(self, seconds=1.2):
        self._cheer_until = time.time() + seconds

    # ---------- mode + expression control ----------
    def set_mode(self, name):
        if not name:
            return
        m = str(name).strip().lower()
        if m in _ALIASES:
            self.mode = _ALIASES[m]
            return self.mode
        if m in _EXPR_ALIASES:               # expression names also accepted
            return self.set_expression(m)
        return self.mode

    def toggle(self):
        i = MODES.index(self.mode) if self.mode in MODES else 0
        self.mode = MODES[(i + 1) % len(MODES)]
        return self.mode

    def set_expression(self, name):
        if not name:
            return
        e = _EXPR_ALIASES.get(str(name).strip().lower())
        if e:
            self.expression = e
            self.mode = "face"
        return self.expression

    def cycle_expression(self):
        i = EXPRESSIONS.index(self.expression) if self.expression in EXPRESSIONS else 0
        self.expression = EXPRESSIONS[(i + 1) % len(EXPRESSIONS)]
        self.mode = "face"
        return self.expression

    # ---------- frame helpers ----------
    def _blit(self, draw_fn):
        for dev in self.devices:
            w, h = dev.size
            img = Image.new("1", dev.size, 0)
            draw_fn(ImageDraw.Draw(img), w, h)
            try:
                dev.display(img)
            except Exception:
                pass

    def _run_phase(self, duration, draw_fn):
        start = time.time()
        period = 1.0 / FPS
        while not self._stop:
            t = time.time() - start
            if t >= duration:
                break
            self._blit(lambda d, w, h: draw_fn(d, w, h, t / duration))
            time.sleep(period)

    def _center(self, w, h):
        return w // 2 + int(round(self._look_x)), h // 2 + int(round(self._look_y))

    # ---------- boot animations ----------
    def _play_boot_cute(self):
        self._run_phase(0.9, lambda d, w, h, p: self._eye(d, w, h, _ease(p), 0, 0))
        self._run_phase(1.1, lambda d, w, h, p: self._eye(d, w, h, 1.0,
                                                          math.sin(p * 2 * math.pi) * 9, 0))
        self._run_phase(0.6, lambda d, w, h, p: self._happy_eye(d, w, h))
        self._run_phase(0.9, self._paw)

    def _play_boot_terminal(self):
        font = self._font_sm
        lines = ["RoboDog", "boot...", "i2c  ok", "servo ok", "imu  ok",
                 "oled ok", "ready :3"]
        shown, cur, li, ci = [], "", 0, 0
        last = time.time()
        cur_on, cur_t = True, time.time()
        while not self._stop and li < len(lines):
            now = time.time()
            if now - last > 0.045:
                tgt = lines[li]
                if ci < len(tgt):
                    ci += 1
                    cur = tgt[:ci]
                    last = now
                else:
                    shown.append(tgt)
                    cur, ci, li = "", 0, li + 1
                    last = now + 0.16
            if now - cur_t > 0.4:
                cur_on = not cur_on
                cur_t = now
            self._blit(lambda d, w, h: self._draw_terminal(d, w, h, font, shown, cur, cur_on))
            time.sleep(1.0 / FPS)
        end = time.time() + 0.8
        while not self._stop and time.time() < end:
            self._blit(lambda d, w, h: self._draw_terminal(d, w, h, font, shown, "", True))
            time.sleep(1.0 / FPS)

    def _draw_terminal(self, d, w, h, font, shown, cur, cur_on):
        if not font:
            return
        line_h = 12
        maxlines = max(1, h // line_h)
        tail = (shown + [cur + ("_" if cur_on else " ")])[-maxlines:]
        for i, ln in enumerate(tail):
            d.text((2, 1 + i * line_h), ln, font=font, fill=1)

    # ---------- KIRO cinematic intro (8s, LDR-style) -----------------------
    def _show(self, draw_fn, invert=False):
        for dev in self.devices:
            img = Image.new("1", dev.size, 0)
            draw_fn(ImageDraw.Draw(img), *dev.size)
            if invert:
                img = ImageChops.invert(img)
            try:
                dev.display(img)
            except Exception:
                pass

    def _play_boot_kiro(self):
        B = {"name": (0.00, 1.00), "inv": (1.00, 1.70), "xbr": (1.70, 2.50),
             "slide": (2.50, 3.20), "xxx": (3.20, 3.80), "hold": (3.80, 4.20),
             "skull": (4.20, 5.10), "bigx": (5.10, 5.80), "reel": (5.80, 7.20),
             "final": (7.20, 8.00)}
        edges = [v[0] for v in B.values()]
        t0 = time.time()
        frame = 0
        while not self._stop:
            t = time.time() - t0
            if t >= 8.0:
                break
            frame += 1
            white_bg = (B["inv"][0] <= t < B["inv"][1]) or (B["bigx"][0] <= t < B["bigx"][1])
            strobe = any(abs(t - e) < 0.07 for e in edges)   # hyper bg flash at cuts
            invert = white_bg ^ (strobe and frame % 2 == 0)
            self._show(lambda d, w, h: self._kiro_frame(d, w, h, t, B), invert=invert)
            time.sleep(1.0 / FPS)

    @staticmethod
    def _eo(p):
        p = 0.0 if p < 0 else 1.0 if p > 1 else p
        return 1.0 - (1.0 - p) ** 3

    def _kiro_frame(self, d, w, h, t, B):
        cx, cy = w // 2, h // 2
        s3 = (h // 4, h // 2, 3 * h // 4)

        def ph(name):
            a, b = B[name]
            return (a <= t < b), ((t - a) / (b - a) if b > a else 1.0)

        on, p = ph("name")
        if on:
            self._draw_name(d, w, h, count=int(p * len(BOOT_NAME)) + 1)
            return
        on, p = ph("inv")
        if on:
            self._draw_name(d, w, h)
            return
        on, p = ph("xbr")
        if on:
            sz = int(18 + 24 * self._eo(p))
            self._bx_x(d, cx, cy, sz)
            self._bx_brackets(d, cx, cy, sz)
            return
        on, p = ph("slide")
        if on:
            xx = cx + int(self._eo(p) * w)
            if xx < w + 12:
                self._bx_x(d, xx, cy, 42)
            for i in range(3):
                cp = self._eo(_clamp((p - i * 0.18) / 0.6, 0, 1))
                bx = int(w + 22 - cp * (cx + 22))
                self._bx_cube(d, bx, s3[i], 24)
            return
        on, p = ph("xxx")
        if on:
            for y in s3:
                self._bx_x(d, cx, y, 22)
            return
        on, p = ph("hold")
        if on:
            for y in s3:
                self._bx_x(d, cx, y, 22)
            return
        on, p = ph("skull")
        if on:
            self._bx_x(d, cx, s3[0], 22)
            self._bx_x(d, cx, s3[2], 22)
            self._skull_spin(d, cx, s3[1], 30, t)
            return
        on, p = ph("bigx")
        if on:
            self._bx_x(d, cx, cy, min(w, h) // 2)
            self._ic_skull(d, cx, cy, 30)
            return
        on, p = ph("reel")
        if on:
            self._bx_x(d, cx, cy, min(w, h) // 2, width=2)   # faint big X behind
            seqs = ([self._ic_heart, self._ic_robot, self._ic_skull, self._ic_eye, self._ic_bone],
                    [self._ic_x, self._ic_skull, self._ic_heart, self._ic_robot, self._ic_gear],
                    [self._ic_robot, self._ic_heart, self._ic_eye, self._ic_skull, self._ic_bolt])
            slot_h = h // 3
            for i in range(3):
                prog = _clamp((p - i * 0.14) / 0.72, 0, 1)
                pos = 6.0 * (1.0 - self._eo(prog))
                self._draw_reel(d, cx, s3[i], pos, seqs[i], 22, slot_h)
            return
        on, p = ph("final")
        if on:
            self._draw_name(d, w, h, count=int(p * len(BOOT_NAME)) + 1)
            return

    def _draw_name(self, d, w, h, count=None):
        font = self._font_kiro or self._font_sm
        letters = BOOT_NAME
        n = len(letters)
        count = n if count is None else min(count, n)
        gap = h // (n + 1)
        for i in range(count):
            ch = letters[i]
            if font:
                bb = d.textbbox((0, 0), ch, font=font)
                tw, th = bb[2] - bb[0], bb[3] - bb[1]
                d.text(((w - tw) // 2 - bb[0], gap * (i + 1) - th // 2 - bb[1]), ch, font=font, fill=1)
            else:
                d.text((w // 2 - 3, gap * (i + 1) - 4), ch, fill=1)

    def _bx_x(self, d, cx, cy, s, width=4):
        r = s // 2
        d.line((cx - r, cy - r, cx + r, cy + r), fill=1, width=width)
        d.line((cx - r, cy + r, cx + r, cy - r), fill=1, width=width)

    def _bx_brackets(self, d, cx, cy, s):
        r = s // 2 + 7
        L = 9
        for sx in (-1, 1):
            for sy in (-1, 1):
                x, y = cx + sx * r, cy + sy * r
                d.line((x, y, x - sx * L, y), fill=1, width=2)
                d.line((x, y, x, y - sy * L), fill=1, width=2)

    def _bx_cube(self, d, cx, cy, s):
        r = s // 2
        self._rounded(d, (cx - r, cy - r, cx + r, cy + r), 4, fill=1)
        d.rectangle((cx - r + 3, cy - r + 3, cx + r - 3, cy + r - 3), fill=0)
        d.rectangle((cx - r + 6, cy - r + 6, cx + r - 6, cy + r - 6), fill=1)

    def _skull_spin(self, d, cx, cy, s, t):
        rw = max(2, int((s // 2) * abs(math.cos(t * 6.0))))   # squash = fake spin
        rh = s // 2
        d.ellipse((cx - rw, cy - rh, cx + rw, cy + rh // 2), fill=1)
        d.rectangle((cx - rw // 2, cy + rh // 4, cx + rw // 2, cy + rh), fill=1)
        if rw > 6:
            d.ellipse((cx - rw // 2, cy - 4, cx - 2, cy + 4), fill=0)
            d.ellipse((cx + 2, cy - 4, cx + rw // 2, cy + 4), fill=0)
        for k in (-5, 5):                                     # blood drips
            dy = cy + rh + int((t * 50) % 12)
            d.line((cx + k, cy + rh - 2, cx + k, dy), fill=1, width=2)
            d.ellipse((cx + k - 2, dy - 2, cx + k + 2, dy + 2), fill=1)

    def _draw_reel(self, d, cx, cy, pos, seq, size, slot_h):
        base = int(math.floor(pos))
        off = int((pos - base) * slot_h)
        seq[base % len(seq)](d, cx, cy - off, size)
        seq[(base + 1) % len(seq)](d, cx, cy - off + slot_h, size)

    # ---------- monochrome pictograms (centered at cx,cy, ~size s) ----------
    def _ic_heart(self, d, cx, cy, s):
        r = s // 4
        d.ellipse((cx - 2 * r, cy - r, cx, cy + r), fill=1)
        d.ellipse((cx, cy - r, cx + 2 * r, cy + r), fill=1)
        d.polygon([(cx - 2 * r + 1, cy), (cx + 2 * r - 1, cy), (cx, cy + s // 2)], fill=1)

    def _ic_skull(self, d, cx, cy, s):
        r = s // 2
        d.ellipse((cx - r, cy - r, cx + r, cy + r // 2), fill=1)
        d.rectangle((cx - r // 2, cy + r // 4, cx + r // 2, cy + r), fill=1)
        d.ellipse((cx - r // 2 - 1, cy - 5, cx - 2, cy + 4), fill=0)
        d.ellipse((cx + 2, cy - 5, cx + r // 2 + 1, cy + 4), fill=0)
        for tx in range(cx - r // 2 + 2, cx + r // 2, 4):
            d.line((tx, cy + r // 4, tx, cy + r), fill=0)

    def _ic_robot(self, d, cx, cy, s):
        r = s // 2
        d.line((cx, cy - r - 6, cx, cy - r), fill=1, width=2)
        d.ellipse((cx - 3, cy - r - 10, cx + 3, cy - r - 4), fill=1)
        self._rounded(d, (cx - r, cy - r, cx + r, cy + r), 5, fill=1)
        d.ellipse((cx - r + 5, cy - 4, cx - r + 12, cy + 4), fill=0)
        d.ellipse((cx + r - 12, cy - 4, cx + r - 5, cy + 4), fill=0)
        d.rectangle((cx - r + 6, cy + r - 9, cx + r - 6, cy + r - 5), fill=0)

    def _ic_paw(self, d, cx, cy, s):
        d.ellipse((cx - 9, cy - 1, cx + 9, cy + 12), fill=1)
        for dx in (-9, -3, 3, 9):
            d.ellipse((cx + dx - 3, cy - 11, cx + dx + 3, cy - 5), fill=1)

    def _ic_bone(self, d, cx, cy, s):
        r = s // 2
        d.line((cx - r + 4, cy, cx + r - 4, cy), fill=1, width=4)
        for ex in (cx - r + 4, cx + r - 4):
            d.ellipse((ex - 4, cy - 7, ex + 4, cy + 1), fill=1)
            d.ellipse((ex - 4, cy - 1, ex + 4, cy + 7), fill=1)

    def _ic_bolt(self, d, cx, cy, s):
        h = s // 2
        d.polygon([(cx + 3, cy - h), (cx - 8, cy + 2), (cx, cy + 2),
                   (cx - 3, cy + h), (cx + 8, cy - 2), (cx, cy - 2)], fill=1)

    def _ic_gear(self, d, cx, cy, s):
        r = s // 2 - 3
        for a in range(0, 360, 45):
            x = cx + int((r + 3) * math.cos(math.radians(a)))
            y = cy + int((r + 3) * math.sin(math.radians(a)))
            d.rectangle((x - 2, y - 2, x + 2, y + 2), fill=1)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=1)
        d.ellipse((cx - r // 2, cy - r // 2, cx + r // 2, cy + r // 2), fill=0)

    def _ic_eye(self, d, cx, cy, s):
        r = s // 2
        d.ellipse((cx - r, cy - r // 2, cx + r, cy + r // 2), fill=1)
        d.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill=0)
        d.ellipse((cx - 2, cy - 2, cx + 2, cy + 2), fill=1)

    def _ic_x(self, d, cx, cy, s):
        self._bx_x(d, cx, cy, s, width=3)

    # ---------- render thread ----------
    def _loop(self):
        if self._boot and self.devices:
            style = self._boot if isinstance(self._boot, str) else "cute"
            try:
                if style == "terminal":
                    self._play_boot_terminal()
                elif style in ("kiro", "ldr"):
                    self._play_boot_kiro()
                else:
                    self._play_boot_cute()
            except Exception:
                pass
        period = 1.0 / FPS
        state_period = 1.0 / STATE_HZ
        while not self._stop:
            now = time.time()
            dt = now - self._last_frame
            self._last_frame = now
            if now - self._last_state_t >= state_period:
                try:
                    self._state = self.state_fn() or {}
                except Exception:
                    self._state = {}
                self._last_state_t = now
            self._advance(now, dt, self._state)
            if self.mode == "stats":
                self._blit(lambda d, w, h: self._render_stats(d, w, h, self._state))
            else:
                self._blit(self._render_face)
            slack = period - (time.time() - now)
            if slack > 0:
                time.sleep(slack)

    def _advance(self, now, dt, state):
        alpha = _clamp(1.0 - math.exp(-dt / EASE_TAU) if dt > 0 else 1.0, 0.0, 1.0)
        roll = float(state.get("roll", 0.0))
        pitch = float(state.get("pitch", 0.0))
        self._look_x += (_clamp(roll * 0.45, -11, 11) - self._look_x) * alpha
        self._look_y += (_clamp(-pitch * 0.45, -11, 11) - self._look_y) * alpha
        if now > self._next_blink:
            self._blink_start = now
            self._next_blink = now + random.uniform(2.5, 5.0)
        dur = 0.26
        if now - self._blink_start < dur:
            p = (now - self._blink_start) / dur
            self._open = 0.5 + 0.5 * math.cos(2.0 * math.pi * p)
        else:
            self._open = 1.0
        self._happy = now < self._cheer_until

    # ---------- expression dispatch ----------
    def _render_face(self, draw, w, h):
        expr = "happy" if self._happy else self.expression
        {
            "happy": self._happy_eye,
            "angry": self._eye_angry,
            "sad": self._eye_sad,
            "tired": self._eye_tired,
            "sparkle": self._eye_sparkle,
            "love": self._eye_love,
            "surprised": self._eye_surprised,
        }.get(expr, self._eye_neutral)(draw, w, h)

    # ---------- eye styles ----------
    def _eye(self, draw, w, h, open_, look_x=0.0, look_y=0.0):
        cx = w // 2 + int(round(look_x))
        cy = h // 2 + int(round(look_y))
        bw, bh = 40, max(3, int(40 * open_))
        self._rounded(draw, (cx - bw // 2, cy - bh // 2, cx + bw // 2, cy + bh // 2),
                      min(15, max(2, bh // 2)), fill=1)
        if open_ > 0.5:
            draw.ellipse((cx - 10, cy - 10, cx - 4, cy - 4), fill=0)
            draw.ellipse((cx + 4, cy + 3, cx + 8, cy + 7), fill=0)

    def _eye_neutral(self, draw, w, h):
        self._eye(draw, w, h, self._open, self._look_x, self._look_y)

    def _happy_eye(self, draw, w, h):
        cx, cy = self._center(w, h)
        ew, eh = 44, 30
        draw.arc((cx - ew // 2, cy - eh // 2, cx + ew // 2, cy + eh // 2 + 10),
                 start=185, end=355, fill=1, width=5)

    def _eye_angry(self, draw, w, h):
        cx, cy = self._center(w, h)
        bw, bh = 40, max(8, int(34 * max(0.6, self._open)))
        self._rounded(draw, (cx - bw // 2, cy - bh // 2 + 4, cx + bw // 2, cy + bh // 2 + 4),
                      8, fill=1)
        # furrowed brow slanting down toward center
        draw.line((cx - bw // 2 - 2, cy - bh // 2 - 6, cx + 6, cy - bh // 2 + 6),
                  fill=1, width=4)

    def _eye_sad(self, draw, w, h):
        cx, cy = self._center(w, h)
        bw, bh = 38, max(8, int(30 * max(0.6, self._open)))
        self._rounded(draw, (cx - bw // 2, cy - bh // 2 + 2, cx + bw // 2, cy + bh // 2 + 2),
                      8, fill=1)
        # brow slanting up-outward (worried)
        draw.line((cx - bw // 2 - 2, cy - bh // 2 + 4, cx + 6, cy - bh // 2 - 6),
                  fill=1, width=3)
        # tear drop
        ty = cy + bh // 2 + 6
        draw.ellipse((cx + bw // 2 - 6, ty, cx + bw // 2 + 2, ty + 10), fill=1)

    def _eye_tired(self, draw, w, h):
        cx, cy = self._center(w, h)
        bw, bh = 40, 34
        self._rounded(draw, (cx - bw // 2, cy - bh // 2, cx + bw // 2, cy + bh // 2), 12, fill=1)
        draw.rectangle((cx - bw // 2 - 1, cy - bh // 2 - 1, cx + bw // 2 + 1, cy - 2), fill=0)
        draw.line((cx - bw // 2, cy - 2, cx + bw // 2, cy - 2), fill=1, width=2)
        draw.arc((cx - 14, cy + bh // 2 - 4, cx + 14, cy + bh // 2 + 10),
                 start=200, end=340, fill=1, width=2)

    def _eye_sparkle(self, draw, w, h):
        cx, cy = self._center(w, h)
        bw, bh = 46, max(4, int(46 * max(0.4, self._open)))
        self._rounded(draw, (cx - bw // 2, cy - bh // 2, cx + bw // 2, cy + bh // 2),
                      min(18, max(2, bh // 2)), fill=1)
        if self._open > 0.5:
            draw.ellipse((cx - 13, cy - 13, cx - 2, cy - 2), fill=0)   # big shine
            draw.ellipse((cx + 4, cy - 2, cx + 10, cy + 4), fill=0)    # mid shine
            draw.ellipse((cx - 2, cy + 6, cx + 3, cy + 11), fill=0)    # small shine
        for sx, sy, r in ((cx - bw // 2 - 6, cy - bh // 2 - 2, 3),
                          (cx + bw // 2 + 5, cy + 2, 2),
                          (cx + bw // 2 - 4, cy + bh // 2 + 6, 2)):
            draw.line((sx - r, sy, sx + r, sy), fill=1)
            draw.line((sx, sy - r, sx, sy + r), fill=1)

    def _eye_love(self, draw, w, h):
        cx, cy = self._center(w, h)
        s = 18
        draw.ellipse((cx - s, cy - s // 2, cx - 1, cy + s // 2), fill=1)
        draw.ellipse((cx + 1, cy - s // 2, cx + s, cy + s // 2), fill=1)
        draw.polygon([(cx - s + 1, cy + 2), (cx + s - 1, cy + 2), (cx, cy + s + 2)], fill=1)
        draw.ellipse((cx - s + 3, cy - s // 2 + 2, cx - s + 9, cy - s // 2 + 8), fill=0)

    def _eye_surprised(self, draw, w, h):
        cx, cy = self._center(w, h)
        r = 24
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=1)
        ox = _clamp(self._look_x * 0.6, -8, 8)
        oy = _clamp(self._look_y * 0.6, -8, 8)
        draw.ellipse((cx - 7 + ox, cy - 7 + oy, cx + 7 + ox, cy + 7 + oy), fill=0)

    def _paw(self, draw, w, h, p):
        bounce = int(-6 * math.sin(_clamp(p, 0, 1) * math.pi))
        cx, cy = w // 2, h // 2 + 4 + bounce
        draw.ellipse((cx - 12, cy - 2, cx + 12, cy + 16), fill=1)
        for dx in (-11, -4, 4, 11):
            draw.ellipse((cx + dx - 4, cy - 14, cx + dx + 4, cy - 6), fill=1)

    @staticmethod
    def _rounded(draw, box, radius, fill=1):
        try:
            draw.rounded_rectangle(box, radius=radius, fill=fill)
        except Exception:
            draw.rectangle(box, fill=fill)

    # ---------- stats ----------
    def _render_stats(self, draw, w, h, state):
        pose = str(state.get("pose", "idle"))[:8]
        roll = float(state.get("roll", 0.0))
        pitch = float(state.get("pitch", 0.0))
        avg = int(state.get("avg", 90))
        imu = "ON" if state.get("imu", False) else "off"
        lines = [f"P:{pose}", f"roll {roll:+.0f}", f"ptch {pitch:+.0f}",
                 f"avg {avg}", f"imu {imu}"]
        if not self._font_sm:
            return
        y = 2
        for ln in lines:
            draw.text((2, y), ln, font=self._font_sm, fill=1)
            y += 12


# ---------- command-line entry ----------
if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="RoboDog OLED face")
    ap.add_argument("--boot", nargs="?", const="cute",
                    choices=["cute", "terminal", "kiro", "ldr"],
                    help="boot anim: cute / terminal / kiro (LDR-style intro)")
    ap.add_argument("--expr", choices=list(_EXPR_ALIASES.keys()),
                    help="start with an expression (e.g. sparkle, angry, sad)")
    ap.add_argument("--stats", action="store_true", help="start on the stats screen")
    ap.add_argument("--demo", action="store_true", help="moving fake-IMU demo")
    ap.add_argument("--cycle", action="store_true", help="auto-cycle all expressions")
    ap.add_argument("--rotate", type=int, choices=[0, 1, 2, 3],
                    help="override screen rotation (1 = vertical mount)")
    args = ap.parse_args()

    t0 = time.time()
    if args.demo:
        def state_fn():
            t = time.time() - t0
            return {"pose": "demo", "imu": True,
                    "roll": math.sin(t) * 22, "pitch": math.cos(t * 0.7) * 14, "avg": 90}
    else:
        def state_fn():
            return {"pose": "idle", "imu": False, "roll": 0.0, "pitch": 0.0, "avg": 90}

    dm = DisplayManager(state_fn=state_fn, rotate=args.rotate)
    if args.expr:
        dm.set_expression(args.expr)
    if args.stats:
        dm.set_mode("stats")
    dm.start(boot=args.boot if args.boot else False)

    if not dm.ok:
        raise SystemExit("No display found - check wiring/power and i2c.")
    print("Running. Ctrl+C to stop." + ("  (cycling expressions)" if args.cycle else ""))
    try:
        while True:
            if args.cycle:
                time.sleep(2.0)
                print("expr ->", dm.cycle_expression())
            else:
                time.sleep(1)
    except KeyboardInterrupt:
        dm.stop()