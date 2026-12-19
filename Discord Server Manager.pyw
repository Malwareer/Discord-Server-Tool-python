"""
Bytebeat-Knaller + beat-synchrone GDI-Effekte (nur Windows, pip install pywin32)

- 6 Formeln x 9 s, 8 kHz, Loop. Jede Formel bekommt Kick + Hi-Hat (reine Mathe).
- Die Optik hängt am Beat (Kick alle 4000 Samples = 0,5 s) und liest sogar die
  echten Sample-Werte der Formel aus (Oszilloskop-Effekt).
- Progressiv: Mit jeder Formel kommen mehr Zusatzeffekte dazu
  (Shake -> Pixelate -> Invert-Bänder).

  F8  = Pause / Weiter      ESC = Beenden

Achtung: starke Blitze/Farbwechsel -> nichts für photosensitive Epilepsie.
Lautstärke vorher runterdrehen, das hier ist laut!
"""
import math, os, time, wave, ctypes, random, tempfile, threading, colorsys
from contextlib import contextmanager
from types import SimpleNamespace
import winsound
import win32gui, win32api, win32con

ctypes.windll.user32.SetProcessDPIAware()
SW = win32api.GetSystemMetrics(0)
SH = win32api.GetSystemMetrics(1)
CX, CY = SW // 2, SH // 2

RATE = 8000                     # Abtastrate in Hz
PHASE = 9                       # Sekunden pro Formel
BEAT = 4000                     # Samples pro Kick (0,5 s = 120 BPM)
VOLUME = 0.85

# ================================================================ SOUND ====
# Roh-Formeln (klassischer Bytebeat-Stil)
BASES = [
    lambda t: (t >> 7 | t | t >> 6) * 10 + 4 * (t & t >> 13 | t >> 6),
    lambda t: (t * (42 & t >> 10)) ^ (t >> 5),
    lambda t: ((t & t >> 12) * (t >> 4 | t >> 8)) ^ (t >> 6),
    lambda t: t * (((t >> 9 & 10) | (t >> 11 & 24) ^ (t >> 10 & 15 & t >> 15)) & 63),
    lambda t: 128 + int(90 * math.sin(t * 0.03 * (1 + (t >> 12 & 7))
                                      + 6 * math.sin(t * 0.002 * (1 + (t >> 13 & 3))))),
    lambda t: (t * (t >> 8 | t >> 9) & 46 & t >> 8) ^ (t & t >> 13 | t >> 6),
]


def kick(t):
    """Fallender Sinus-Sweep: sin(4*sqrt(x)) mit quadratischer Hüllkurve."""
    x = t % BEAT
    return 120 * (1 - x / BEAT) ** 2 * math.sin(4 * math.sqrt(x))


def hat(t):
    """Hi-Hat auf der Offbeat: kurzes, schnell abklingendes Rauschen."""
    x = t % 2000
    if (t // 2000) & 1 and x < 300:
        noise = ((t * 2654435761) >> 11 & 255) - 128
        return noise * 0.35 * (1 - x / 300)
    return 0


def mix(base, gain=0.6):
    def f(t):
        v = ((int(base(t)) & 255) - 128) * gain + kick(t) + hat(t)
        return 128 + max(-128, min(127, int(v)))
    return f


FORMELN = [mix(b) for b in BASES]
SOUND_SECONDS = PHASE * len(FORMELN)


def render_wav():
    buf = bytearray()
    for t in range(RATE * SOUND_SECONDS):
        f = FORMELN[(t // (RATE * PHASE)) % len(FORMELN)]
        buf.append(128 + int((f(t) - 128) * VOLUME))
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(1)
        wf.setframerate(RATE)
        wf.writeframes(bytes(buf))
    return path


stop_event = threading.Event()
paused = threading.Event()


def sound_thread(path):
    playing = False
    try:
        while not stop_event.is_set():
            if paused.is_set():
                if playing:
                    winsound.PlaySound(None, winsound.SND_PURGE)
                    playing = False
            elif not playing:
                winsound.PlaySound(path, winsound.SND_FILENAME |
                                   winsound.SND_ASYNC | winsound.SND_LOOP)
                playing = True
            time.sleep(0.05)
    finally:
        winsound.PlaySound(None, winsound.SND_PURGE)


# ============================================================== HELFER ====
HUES = 36
PENS, BRUSHES = [], []
PW, PH = SW // 12, SH // 12                 # Pixelate-Auflösung
MEM = SimpleNamespace(dc=None, bmp=None, old=None)
RINGS = []                                  # Startzeiten der Shockwaves

gdi32 = ctypes.windll.gdi32
gdi32.SetStretchBltMode.argtypes = [ctypes.c_void_p, ctypes.c_int]


def rgb_hue(h):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, 1, 1)
    return win32api.RGB(int(r * 255), int(g * 255), int(b * 255))


def init_gdi(dc):
    for i in range(HUES):
        c = rgb_hue(i / HUES)
        PENS.append(win32gui.CreatePen(win32con.PS_SOLID, 5, c))
        BRUSHES.append(win32gui.CreateSolidBrush(c))
    MEM.dc = win32gui.CreateCompatibleDC(dc)
    MEM.bmp = win32gui.CreateCompatibleBitmap(dc, PW, PH)
    MEM.old = win32gui.SelectObject(MEM.dc, MEM.bmp)
    gdi32.SetStretchBltMode(dc, 3)          # COLORONCOLOR: harte Pixel
    gdi32.SetStretchBltMode(MEM.dc, 3)


def free_gdi():
    if MEM.dc:
        win32gui.SelectObject(MEM.dc, MEM.old)
        win32gui.DeleteObject(MEM.bmp)
        win32gui.DeleteDC(MEM.dc)
    for o in PENS + BRUSHES:
        win32gui.DeleteObject(o)


def pen(h):
    return PENS[int(h * HUES) % HUES]


def brush(h):
    return BRUSHES[int(h * HUES) % HUES]


@contextmanager
def selected(dc, p=None, b=None):
    old_p = win32gui.SelectObject(dc, p) if p else None
    old_b = win32gui.SelectObject(dc, b) if b else None
    try:
        yield
    finally:
        if old_b:
            win32gui.SelectObject(dc, old_b)
        if old_p:
            win32gui.SelectObject(dc, old_p)


def redraw_desktop():
    win32gui.RedrawWindow(0, None, None,
                          win32con.RDW_INVALIDATE | win32con.RDW_ERASE |
                          win32con.RDW_ALLCHILDREN | win32con.RDW_UPDATENOW)


def tint(dc, h):
    with selected(dc, b=brush(h)):
        win32gui.PatBlt(dc, 0, 0, SW, SH, win32con.PATINVERT)


def pixelate(dc):
    win32gui.StretchBlt(MEM.dc, 0, 0, PW, PH, dc, 0, 0, SW, SH, win32con.SRCCOPY)
    win32gui.StretchBlt(dc, 0, 0, SW, SH, MEM.dc, 0, 0, PW, PH, win32con.SRCCOPY)


# ============================================================== EFFEKTE ====
def fx_warp(dc, c):
    """Bass-Warp: Amplitude pumpt mit dem Kick."""
    amp = 15 + c.pulse * 60
    for y in range(0, SH, 4):
        off = int(amp * math.sin(y / 33 + c.T * 8))
        win32gui.BitBlt(dc, off, y, SW, 4, dc, 0, y, win32con.SRCCOPY)
    for x in range(0, SW, 6):
        dy = int((8 + c.pulse * 20) * math.sin(x / 45 + c.T * 6))
        win32gui.BitBlt(dc, x, dy, 6, SH, dc, x, 0, win32con.SRCCOPY)
    if c.hit:
        tint(dc, c.beat * 0.11)


def fx_tunnel(dc, c):
    """Zoom-Tunnel + Shockwave-Ringe, die bei jedem Kick vom Zentrum starten."""
    d = int(5 + c.pulse * 16)
    ox, oy = int(10 * math.sin(c.T * 3)), int(10 * math.cos(c.T * 2.3))
    win32gui.StretchBlt(dc, d + ox, d + oy, SW - 2 * d, SH - 2 * d,
                        dc, 0, 0, SW, SH, win32con.SRCCOPY)
    diag = int(math.hypot(SW, SH))
    with selected(dc, b=win32gui.GetStockObject(win32con.NULL_BRUSH)):
        for th in RINGS:
            r = int((c.T - th) * 800)
            if 5 < r < diag:
                for k in range(3):
                    with selected(dc, p=pen(th * 0.3 + k * 0.05)):
                        rr = r - k * 7
                        win32gui.Ellipse(dc, CX - rr, CY - rr, CX + rr, CY + rr)


def fx_mirror(dc, c):
    """Kaleidoskop: Spiegelungen + Farbbalken, bei Hit Invert-Streifen."""
    win32gui.StretchBlt(dc, SW, 0, -SW // 2, SH, dc, 0, 0, SW // 2, SH,
                        win32con.SRCCOPY)
    if int(c.T * 2) % 2:
        win32gui.StretchBlt(dc, 0, SH, SW, -SH // 2, dc, 0, 0, SW, SH // 2,
                            win32con.SRCCOPY)
    win32gui.StretchBlt(dc, 3, 3, SW - 6, SH - 6, dc, 0, 0, SW, SH,
                        win32con.SRCCOPY)
    x = int((c.T * 300) % SW)
    with selected(dc, b=brush(c.T * 0.3)):
        win32gui.PatBlt(dc, x, 0, 40 + int(c.pulse * 60), SH, win32con.PATINVERT)
    if c.hit:
        w = random.randint(60, 240)
        win32gui.BitBlt(dc, random.randrange(SW - w), 0, w, SH, dc, 0, 0,
                        win32con.DSTINVERT)


def fx_melt(dc, c):
    """Melt + Glitch-Slices (verschobene Streifen wie kaputtes Video)."""
    w = 8
    for x in range(0, SW, w):
        dy = int(abs(math.sin(x * 0.04 + c.T * 2.5)) * (4 + c.pulse * 10)) + 1
        win32gui.BitBlt(dc, x, dy, w, SH, dc, x, 0, win32con.SRCCOPY)
    for _ in range(3 + c.level + int(c.pulse * 6)):
        sy, h = random.randrange(SH), random.randint(8, 70)
        dx = random.randint(-150, 150)
        win32gui.BitBlt(dc, dx, sy, SW, h, dc, 0, sy, win32con.SRCCOPY)
    if c.hit:
        tint(dc, random.random())


def fx_scope(dc, c):
    """Oszilloskop: zeichnet die ECHTEN Sample-Werte der aktuellen Formel."""
    base = BASES[c.idx]
    s0 = int(c.T * RATE)
    d = 5
    win32gui.StretchBlt(dc, d, d, SW - 2 * d, SH - 2 * d, dc, 0, 0, SW, SH,
                        win32con.SRCCOPY)                       # Nachleuchten
    scale = SH * (0.18 + c.pulse * 0.22)
    top, bot = [], []
    for i in range(0, SW + 1, 4):
        v = (int(base(s0 + i * 3)) & 255) - 128
        top.append((i, int(CY - v / 128 * scale)))
        bot.append((i, int(CY + v / 128 * scale)))
    with selected(dc, p=pen(c.T * 0.4)):
        win32gui.Polyline(dc, top)
    with selected(dc, p=pen(c.T * 0.4 + 0.5)):
        win32gui.Polyline(dc, bot)
    if c.hit:
        win32gui.BitBlt(dc, 0, CY - 30, SW, 60, dc, 0, CY - 30, win32con.DSTINVERT)


def fx_sierpinski(dc, c):
    """Sierpinski-Raster (i & j == 0) mit Pixelate auf dem Beat."""
    cell = 48
    a, b = int(c.T * 3), int(c.T * 2)
    for i in range(SW // cell + 1):
        for j in range(SH // cell + 1):
            if ((i + a) & (j + b)) == 0:
                with selected(dc, b=brush((i ^ j) / 24 + c.T * 0.1)):
                    win32gui.PatBlt(dc, i * cell, j * cell, cell, cell,
                                    win32con.PATINVERT)
    win32gui.StretchBlt(dc, 4, 4, SW - 8, SH - 8, dc, 0, 0, SW, SH,
                        win32con.SRCCOPY)
    if c.pulse > 0.5:
        pixelate(dc)


EFFECTS = [fx_warp, fx_tunnel, fx_mirror, fx_melt, fx_scope, fx_sierpinski]


def progressive_overlays(dc, c):
    """Je höher das Level (= je weiter im Stück), desto mehr Zusatzeffekte."""
    if c.level >= 1 and c.pulse > 0.3:                  # Shake
        a = int(c.pulse * (6 + c.level * 5))
        win32gui.BitBlt(dc, random.randint(-a, a), random.randint(-a, a),
                        SW, SH, dc, 0, 0, win32con.SRCCOPY)
    if c.level >= 3 and c.hit:                          # Pixelate-Hit
        pixelate(dc)
    if c.level >= 4 and c.hit:                          # Invert-Band
        half = SH // 2
        win32gui.BitBlt(dc, 0, (c.beat % 2) * half, SW, half, dc, 0,
                        (c.beat % 2) * half, win32con.DSTINVERT)


# ================================================================= MAIN ====
def key_down(vk):
    return bool(win32api.GetAsyncKeyState(vk) & 0x8000)


def main():
    path = render_wav()
    dc = win32gui.GetDC(0)
    init_gdi(dc)
    threading.Thread(target=sound_thread, args=(path,), daemon=True).start()

    T, last_idx, last_beat = 0.0, -1, -1
    last = time.perf_counter()
    f8_prev = False
    try:
        while not stop_event.is_set():
            if key_down(win32con.VK_ESCAPE):
                break
            f8 = key_down(win32con.VK_F8)
            if f8 and not f8_prev:
                if paused.is_set():
                    paused.clear()
                    T, last_idx, last_beat = 0.0, -1, -1   # Ton startet neu
                    RINGS.clear()
                    redraw_desktop()
                else:
                    paused.set()
            f8_prev = f8

            now = time.perf_counter()
            dt, last = now - last, now
            if paused.is_set():
                time.sleep(0.05)
                continue

            T += dt
            s = int(T * RATE)
            beat = s // BEAT
            hit = beat != last_beat
            if hit:
                last_beat = beat
                RINGS.append(T)
                del RINGS[:-4]
            idx = int(T // PHASE) % len(EFFECTS)
            if idx != last_idx:
                redraw_desktop()
                RINGS.clear()
                last_idx = idx
            c = SimpleNamespace(
                T=T, idx=idx, level=idx, beat=beat, hit=hit,
                pulse=1 - (s % BEAT) / BEAT)               # 1 beim Kick -> 0

            try:
                EFFECTS[idx](dc, c)
                progressive_overlays(dc, c)
            except Exception:
                pass                                       # GDI-Hickser egal
            time.sleep(0.005)
    finally:
        stop_event.set()
        time.sleep(0.1)
        winsound.PlaySound(None, winsound.SND_PURGE)
        free_gdi()
        win32gui.ReleaseDC(0, dc)
        redraw_desktop()
        try:
            os.remove(path)
        except OSError:
            pass


if __name__ == "__main__":
    main()
