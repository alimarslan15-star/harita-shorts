"""Harita Shorts render engine.

Usage:  python -m engine.render episodes/001-sili.json [--out out] [--fake-tts] [--preview 1.0,5.0]

An episode is a list of beats. Each beat is one narrated sentence: the voice is
generated with Edge TTS, and the beat lasts exactly as long as its audio, so the
camera, highlights, effects and captions always stay in sync with the voice.
"""
import argparse, asyncio, json, math, os, re, subprocess, sys, tempfile, wave
from multiprocessing import Pool
import numpy as np
import skia

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H, FPS = 1080, 1920, 30
CX, CY = 540, 880
SR = 44100

# ---------------------------------------------------------------- style
PALETTE = {
    "red": "#ff5a3c", "teal": "#3be3a6", "yellow": "#f4c542", "purple": "#a77bff",
    "green": "#4cd37a", "blue": "#4ea8ff", "orange": "#ff9f1c", "white": "#e8eef8",
    "pink": "#ff6fb1", "sand": "#d9b26f", "gray": "#8a9bb8",
}
BG1, BG2, OCEAN, LAND, BORDER = "#0d1b3a", "#040812", "#10264a", "#2a3d5e", "#4f6b94"
KEY = "#ffd23f"

def hexc(h, a=255):
    h = PALETTE.get(h, h).lstrip("#")
    return skia.Color(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), max(0, min(255, int(a))))

def P(color=None, stroke=0, blur=0, cap=False):
    p = skia.Paint(AntiAlias=True)
    if color is not None: p.setColor(color)
    if stroke: p.setStyle(skia.Paint.kStroke_Style); p.setStrokeWidth(stroke)
    if blur: p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
    if cap or stroke:
        p.setStrokeCap(skia.Paint.kRound_Cap); p.setStrokeJoin(skia.Paint.kRound_Join)
    return p

FONTS = {}
def font(kind, size):
    if kind not in FONTS:
        fn = {"b": "Poppins-Bold.ttf", "m": "Poppins-Medium.ttf", "i": "Poppins-MediumItalic.ttf", "k": "Poppins-Black.ttf"}[kind]
        if not os.path.exists(os.path.join(ROOT, "fonts", fn)): fn = "Poppins-Bold.ttf"   # Black is fetched by the workflow
        FONTS[kind] = skia.Typeface.MakeFromFile(os.path.join(ROOT, "fonts", fn))
    return skia.Font(FONTS[kind], size)

def clamp(x, a=0.0, b=1.0): return max(a, min(b, x))
def ease(t): t = clamp(t); return t * t * (3 - 2 * t)
def eio(t): t = clamp(t); return 4 * t ** 3 if t < .5 else 1 - (-2 * t + 2) ** 3 / 2
def lerp(a, b, t): return a + (b - a) * t
def win(t, a, b): return clamp((t - a) / (b - a)) if b > a else float(t >= a)

# ---------------------------------------------------------------- data
class Geo:
    """Rings stored in radians plus a bounding cap (centre unit vector + angular radius) for culling."""
    def __init__(self, rings, closed=True):
        self.items = []
        for r in rings:
            a = np.array(r, dtype=float)
            if len(a) < 2: continue
            a = densify(a)
            ll = np.radians(a)
            v = unit(ll)
            c = v.mean(0); n = np.linalg.norm(c)
            c = c / n if n > 1e-9 else v[0]
            rad = float(np.arccos(np.clip(v @ c, -1, 1)).max())
            self.items.append((ll, c, rad))
        self.closed = closed

def densify(a, step=1.0):
    out = [a[0]]
    for p, q in zip(a[:-1], a[1:]):
        d = np.abs(q - p).max()
        if d > step:
            n = int(d / step) + 1
            for k in range(1, n): out.append(p + (q - p) * k / n)
        out.append(q)
    return np.array(out)

def unit(ll):
    lam, phi = ll[:, 0], ll[:, 1]
    return np.stack([np.cos(phi) * np.cos(lam), np.cos(phi) * np.sin(lam), np.sin(phi)], 1)

WORLD = None
def world():
    global WORLD
    if WORLD is None:
        d = json.load(open(os.path.join(ROOT, "data", "world.json"), encoding="utf-8"))
        ap = os.path.join(ROOT, "data", "tr_admin.json")   # provinces ("TR-61") and İstanbul districts ("ILCE-ESENYURT")
        if os.path.exists(ap):
            adm = json.load(open(ap, encoding="utf-8"))
            for code, v in adm.get("provinces", {}).items(): d["countries"][code] = {"tr": v["tr"], "rings": v["rings"]}
            for name, v in adm.get("districts", {}).items():
                key = "ILCE-" + name.replace("ı", "i").replace("İ", "I").replace("ş", "s").replace("Ş", "S").replace("ğ", "g").replace("ü", "u").replace("Ü", "U").replace("ö", "o").replace("Ö", "O").replace("ç", "c").replace("Ç", "C").upper()
                d["countries"][key] = {"tr": name, "rings": v["rings"]}
        WORLD = {
            "countries": {k: Geo(v["rings"]) for k, v in d["countries"].items()},
            "names": {k: v["tr"] for k, v in d["countries"].items()},
            "rivers": {k: Geo(v, closed=False) for k, v in d["rivers"].items()},
            "lakes": {k: Geo(v) for k, v in d["lakes"].items()},
            "raw": d,
        }
        grat = []
        for lon in range(-180, 180, 15): grat.append([[lon, la] for la in range(-84, 85, 2)])
        for la in range(-75, 90, 15): grat.append([[lo, la] for lo in range(-180, 181, 2)])
        WORLD["grat"] = Geo(grat, closed=False)
    return WORLD

# ---------------------------------------------------------------- satellite texture
def grade(im, land_sat=1.18, warm=(1.03, 0.98, 0.90), contrast=1.06):
    """Map-style colour grade (in place, row blocks to keep memory low): water -> calm teal,
    land -> slightly warmer and punchier, so highlights and captions pop."""
    im = np.array(im, dtype=np.uint8, order="C", copy=True) if not (im.flags.writeable and im.flags.c_contiguous) else im
    for y in range(0, im.shape[0], 256):
        blk = im[y:y + 256].astype(np.float32)
        r, g, b = blk[..., 0], blk[..., 1], blk[..., 2]
        w = np.maximum(np.clip((b - r - 12) / 30.0, 0, 1) * (b >= g - 6),
                       np.clip((50 - np.maximum(np.maximum(r, g), b)) / 15.0, 0, 1) * (b >= r - 2) * (g <= b + 8))[..., None]   # very dark lakes too
        sea = np.stack([r * 0.55 + 6, g * 0.62 + b * 0.42 + 8, b * 0.72 + g * 0.12 + 6], -1)
        lum = (0.3 * r + 0.59 * g + 0.11 * b)[..., None]
        land = (lum + (blk - lum) * land_sat) * np.array(warm, np.float32)
        land = (land - 128) * contrast + 122
        im[y:y + 256] = (sea * w + land * (1 - w)).clip(0, 255).astype(np.uint8)
    return im

TEX = None
def texture():
    global TEX
    if TEX is None:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        for name in ("bathy_10800.jpg", "plain_10800.jpg", "earth_day_4096.jpg"):
            p = os.path.join(ROOT, "data", "tex", name)
            if os.path.exists(p):
                im = np.array(Image.open(p).convert("RGB"))
                TEX = grade(im); break
        else:
            TEX = False
    return TEX

HIRES = None
def hires():
    """High-res Sentinel-2 cloudless patches fetched by scripts/hires.py (equirectangular, lon/lat bounds)."""
    global HIRES
    if HIRES is None:
        HIRES = []
        mp = os.path.join(ROOT, "data", "hires", "patches.json")
        if os.path.exists(mp):
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = None
            for m in sorted(json.load(open(mp)), key=lambda m: m["z"]):
                import cv2
                im = np.ascontiguousarray(np.asarray(Image.open(os.path.join(ROOT, "data", "hires", m["file"])).convert("RGB")))
                im = grade(im, land_sat=0.92, warm=(1.0, 1.0, 0.97), contrast=1.0)   # Sentinel is already vivid: only the teal water, no extra warmth
                HIRES.append((m, im))
    return HIRES

def _remap(img, u, v, border):
    import cv2
    return cv2.remap(img, u, v, cv2.INTER_LINEAR, borderMode=border)

def hires_blend(c, lon, lat, R):
    """Blend high-res patches over base colours c (uint8 HxWx3) in place; returns True if used."""
    if R < 1200: return False
    import cv2
    used = False
    lond = np.degrees(lon); latd = np.degrees(lat)
    zoomw = clamp((R - 1200) / 1500, 0, 1)   # fade in as we zoom (avoids aliasing)
    for m, im in hires():
        if latd.max() < m["lat0"] or latd.min() > m["lat1"]: continue
        lo = (lond - m["lon0"] + 180) % 360 - 180 + m["lon0"]
        ph, pw = im.shape[:2]
        fx = (lo - m["lon0"]) / (m["lon1"] - m["lon0"]); fy = (m["lat1"] - latd) / (m["lat1"] - m["lat0"])
        e = np.minimum(np.minimum(fx, 1 - fx), np.minimum(fy, 1 - fy))
        w = np.clip(e / 0.06, 0, 1).astype(np.float32) * zoomw
        if w.max() <= 0: continue
        px = _remap(im, (fx * pw - 0.5).astype(np.float32), (fy * ph - 0.5).astype(np.float32), cv2.BORDER_REPLICATE)
        w3 = cv2.merge([w, w, w])
        c[:] = (c * (1 - w3) + px * w3).astype(np.uint8)
        used = True
    return used

_DEM = None
def dem():
    global _DEM
    if _DEM is None:
        _DEM = []
        mp = os.path.join(ROOT, "data", "dem", "patches.json")
        if os.path.exists(mp):
            for m in json.load(open(mp)):
                _DEM.append((m, np.load(os.path.join(ROOT, "data", "dem", m["file"])).astype(np.float32)))
    return _DEM

def flood_blend(c, lon, lat, level, al):
    """Paints land between 0 m and `level` m as sea (soft shoreline)."""
    import cv2
    lond = np.degrees(lon); latd = np.degrees(lat)
    water = np.array([28, 78, 128], np.float32)
    for m, e in dem():
        ph, pw = e.shape
        fx = ((lond - m["lon0"]) / (m["lon1"] - m["lon0"]) * pw - 0.5).astype(np.float32)
        fy = ((m["lat1"] - latd) / (m["lat1"] - m["lat0"]) * ph - 0.5).astype(np.float32)
        h = cv2.remap(e, fx, fy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=-9999)
        if level >= 0:
            w = np.clip((level - h) / 4.0, 0, 1) * (h > 0) * al; col = water
        else:   # sea drops: shallow seafloor becomes dry land
            w = np.clip((h - level) / 4.0, 0, 1) * (h <= 0) * (h > -9000) * al; col = np.array([150, 132, 92], np.float32)
        if w.max() <= 0: continue
        w3 = w[..., None].astype(np.float32)
        c[:] = (c * (1 - 0.88 * w3) + col * 0.88 * w3).astype(np.uint8)

def globe_image(cam):
    """Orthographic render of the satellite texture, RGBA uint8 W x H (transparent outside the disk)."""
    import cv2
    tex = texture()
    out = np.zeros((H, W, 4), np.uint8)
    R = cam.R
    x0, x1 = max(0, int(CX - R) - 1), min(W, int(CX + R) + 2)
    y0, y1 = max(0, int(CY - R) - 1), min(H, int(CY + R) + 2)
    if x1 <= x0 or y1 <= y0: return out
    ys, xs = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    X = (xs + 0.5 - CX) / R; Y = (CY - ys - 0.5) / R
    rho2 = X * X + Y * Y
    Z = np.sqrt(np.clip(1 - rho2, 0, 1))
    sp, cp = math.sin(cam.p0), math.cos(cam.p0)
    lat = np.arcsin(np.clip(Z * sp + Y * cp, -1, 1))
    lon = cam.l0 + np.arctan2(X, Z * cp - Y * sp)
    th, tw = tex.shape[:2]
    u = (((lon / (2 * math.pi) + 0.5) % 1.0) * tw - 0.5).astype(np.float32)
    v = ((0.5 - lat / math.pi) * th - 0.5).astype(np.float32)
    c = _remap(tex, u, v, cv2.BORDER_WRAP)
    if hires(): cam.hires = hires_blend(c, lon, lat, R) or getattr(cam, "hires", False)
    fl = getattr(cam, "flood", None)
    if fl and abs(fl[0]) > 0 and dem(): flood_blend(c, lon, lat, fl[0], fl[1])
    # soft lighting: limb darkening + light from upper-left
    light = np.clip(0.62 + 0.38 * Z + 0.10 * (-X * 0.5 + Y * 0.6), 0.35, 1.15).astype(np.float32)
    c = cv2.multiply(c, cv2.merge([light, light, light]), dtype=cv2.CV_8U)
    # antialiased disk edge
    a = (np.clip((1 - np.sqrt(rho2)) * R, 0, 1) * 255).astype(np.uint8)
    out[y0:y1, x0:x1, :3] = c
    out[y0:y1, x0:x1, 3] = a
    # premultiply for skia
    out[..., :3] = cv2.multiply(out[..., :3], cv2.merge([out[..., 3]] * 3), scale=1 / 255)
    return out

# ---------------------------------------------------------------- camera
class Cam:
    def __init__(self, lon, lat, R):
        self.l0, self.p0, self.R = math.radians(lon), math.radians(lat), R
        self.cvec = unit(np.array([[self.l0, self.p0]]))[0]
        self.view = math.asin(min(1.0, 1500.0 / R)) if R > 0 else math.pi / 2

    def proj(self, ll):
        lam, phi = ll[:, 0], ll[:, 1]
        dl = lam - self.l0
        cp, sp0, cp0 = np.cos(phi), math.sin(self.p0), math.cos(self.p0)
        x = cp * np.sin(dl)
        y = cp0 * np.sin(phi) - sp0 * cp * np.cos(dl)
        vis = sp0 * np.sin(phi) + cp0 * cp * np.cos(dl) >= 0
        n = np.hypot(x, y); n[n == 0] = 1
        x = np.where(vis, x, x / n); y = np.where(vis, y, y / n)
        return np.stack([CX + self.R * x, CY - self.R * y], 1), vis

    def pt(self, lon, lat):
        p, _ = self.proj(np.radians(np.array([[lon, lat]], dtype=float))); return float(p[0, 0]), float(p[0, 1])

    def culled(self, c, rad):
        ang = math.acos(clamp(float(c @ self.cvec), -1, 1))
        return ang - rad > min(math.pi / 2, self.view) + 0.02

def make_path(cam, geo, closed=None):
    closed = geo.closed if closed is None else closed
    path = skia.Path(); any_ = False
    for ll, c, rad in geo.items:
        if cam.culled(c, rad): continue
        xy, vis = cam.proj(ll)
        if not vis.any(): continue
        r = np.round(xy)
        keep = np.ones(len(r), bool); keep[1:] = np.any(r[1:] != r[:-1], axis=1)
        xy = xy[keep]
        if len(xy) < 2: continue
        path.addPoly([skia.Point(float(a), float(b)) for a, b in xy], closed); any_ = True
    return path if any_ else None

# ---------------------------------------------------------------- tts
def strip_marks(s): return s.replace("*", "")

_VOW = set("aeıioöuüâîûAEIİOÖUÜ")
def _syl(w): return max(1, sum(ch in _VOW for ch in w)) + 0.4 * sum(ch.isdigit() for ch in w)

def _norm(w):
    w = w.replace("I", "ı").replace("İ", "i").lower()
    w = w.split("'")[0].split("’")[0]
    return "".join(ch for ch in w if ch.isalnum())

_ASR = None
def asr_words(clip):
    """Real word timings for a voiced beat with faster-whisper (word_timestamps). None if unavailable."""
    global _ASR
    if len(clip) < SR * 0.4: return None
    try:
        if _ASR is None:
            from faster_whisper import WhisperModel
            _ASR = WhisperModel(os.environ.get("ASR_MODEL", "small"), device="cpu", compute_type="int8")
        n16 = int(len(clip) * 16000 / SR)
        a16 = np.interp(np.linspace(0, len(clip) - 1, n16), np.arange(len(clip)), clip).astype(np.float32)
        segs, _ = _ASR.transcribe(a16, language="tr", word_timestamps=True, beam_size=1, vad_filter=False,
                                  condition_on_previous_text=False)
        out = [(w.start, w.end, w.word.strip()) for sg in segs for w in (sg.words or []) if w.word.strip()]
        return out or None
    except Exception as e:
        print("::warning::kelime zamanlaması alınamadı:", e)
        _ASR = False if _ASR is None else _ASR
        return None

def text_word_times(beat):
    """Start time (relative to the beat's voice) of every word of the on-screen text.
    Matches text words to spoken words; words that differ (numbers etc.) are spread between matched anchors."""
    import difflib
    tw = [strip_marks(w) for w in beat["text"].split()]
    sp = beat.get("words") or []
    L = beat["voice_len"]
    if not tw: return []
    a, b = [_norm(w) for w in tw], [_norm(x[2]) for x in sp]
    times = [None] * len(tw)
    for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(blk.size): times[blk.a + k] = sp[blk.b + k][0]
    # anchors: start 0, end L
    known = [(-1, 0.0)] + [(i, t) for i, t in enumerate(times) if t is not None] + [(len(tw), L)]
    for (i0, t0), (i1, t1) in zip(known, known[1:]):
        if i1 - i0 <= 1: continue
        if i0 >= 0: t0 = t0 + (sp_end(sp, t0) - t0)   # unmatched run starts after the matched word ends
        span = [_syl(tw[i]) + 0.35 for i in range(i0 + 1, i1)]; tot = sum(span) or 1; acc = 0.0
        for k, i in enumerate(range(i0 + 1, i1)):
            times[i] = t0 + (t1 - t0) * acc / tot; acc += span[k]
    # monotonic
    for i in range(1, len(times)): times[i] = max(times[i], times[i - 1])
    return times

def sp_end(sp, st):
    for x in sp:
        if abs(x[0] - st) < 1e-6: return x[1]
    return st

async def _tts(text, voice, rate, mp3):
    import edge_tts
    try:
        com = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    except TypeError:
        com = edge_tts.Communicate(text, voice, rate=rate)
    words = []
    with open(mp3, "wb") as f:
        async for ch in com.stream():
            if ch["type"] == "audio": f.write(ch["data"])
            elif ch["type"] == "WordBoundary":
                words.append((ch["offset"] / 1e7, (ch["offset"] + ch["duration"]) / 1e7, ch["text"]))
    return words

def decode(path):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
                         check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768

# Spoken-text fixes, applied to every episode automatically (so a phrase that sounded robotic once
# can never slip back in). Pattern -> replacement, regex, applied in order.
SPEECH_FIXES = [
    (r"(?<![\w,])(Peki,? )?[Ee]fsane mi,? gerçek mi\?", "Peki bu bir efsane mi, yoksa gerçek mi?"),
    # TTS stretches "kefali" into "kefaaale"; "kefal balığı" is read cleanly (measured with Whisper)
    (r"\b([İi])nci kefali\b", lambda m: m.group(1) + "nci kefal balığı"),
    # "ABD" is read letter by letter and sounds clumsy; say "Amerika" (screen text keeps ABD)
    (r"\bABD['’]?(ye|ya|yi|yı|de|da|den|dan|nin|nın|ne|na|le|la)?\b",
     lambda m: "Amerika" + ("" if not m.group(1) else "'" + {"ye": "ya", "yi": "yı", "de": "da", "den": "dan", "nin": "nın", "ne": "na", "le": "la"}.get(m.group(1), m.group(1)))),
]
def speech_fix(s):
    for pat, rep in SPEECH_FIXES: s = re.sub(pat, rep, s)
    return s

def _say(b): return "" if b.get("countdown") else speech_fix(b.get("say") or strip_marks(b["text"]))
def _silence(b): return float(b["countdown"]) + 0.35 if b.get("countdown") else 0.0

BEAT_PAUSE = 0.32

def _rms(a, win=0.02):
    m = max(1, int(win * SR)); k = len(a) // m
    return np.sqrt((a[:k * m].reshape(k, m) ** 2).mean(1) + 1e-12), m

def _trim(a):
    """Trim leading/trailing silence and quiet murmur (TTS 'long tails'): threshold relative to the loudest part."""
    if len(a) < SR * 0.1: return a
    r, m = _rms(a)
    thr = max(0.008, float(np.percentile(r, 95)) * 0.10)    # ~ -20 dB under the speech level
    on = np.nonzero(r > thr)[0]
    if not len(on): return a
    return a[max(0, on[0] * m - int(0.04 * SR)): min(len(a), (on[-1] + 1) * m + int(0.10 * SR))]

def _squash(a, keep=0.28, longest=0.45):
    """Shorten silent gaps inside a take to `keep` seconds when they are longer than `longest`."""
    if len(a) < SR * 0.5: return a
    r, m = _rms(a)
    thr = max(0.006, float(np.percentile(r, 95)) * 0.06)
    quiet = r < thr; out = []; i = 0; n = len(r)
    while i < n:
        j = i
        while j < n and quiet[j] == quiet[i]: j += 1
        seg = a[i * m:j * m]
        if quiet[i] and (j - i) * m / SR > longest and i > 0 and j < n:
            h = int(keep * SR / 2); seg = np.concatenate([seg[:h], seg[-h:]])
        out.append(seg); i = j
    out.append(a[n * m:])
    return np.concatenate(out)

def clips_yazgi(ep, work, says):
    """yazgı-tts (Apache-2.0, Turkish-only)."""
    voice = ep.get("yazgi_voice", "male-01")
    clips = []
    for i, text in enumerate(says):
        if not text:
            clips.append(np.zeros(int(_silence(ep["beats"][i]) * SR), np.float32)); continue
        wav = os.path.join(work, f"y{i:02d}.wav")
        for attempt in range(3):
            r = subprocess.run([sys.executable, "-m", "yazgi_tts", text, "-o", wav, "--voice", voice])
            if r.returncode == 0 and os.path.exists(wav): break
        else:
            raise RuntimeError(f"yazgi failed on beat {i}")
        clips.append(_trim(decode(wav)))
    return clips

def _liven(a, speed, light=False):
    """Slight speed-up + presence: highpass and gentle compression (keeps pitch). light=True skips denoise/gate,
    which can make the cloned voice sound metallic."""
    chain = (f"atempo={speed},highpass=f=70,acompressor=threshold=-22dB:ratio=2:attack=10:release=120" if light else
             f"atempo={speed},highpass=f=80,afftdn=nr=14:nf=-45:tn=1,agate=threshold=0.008:ratio=3:attack=5:release=150:range=0.06,"
             "acompressor=threshold=-20dB:ratio=3:attack=5:release=80,lowpass=f=11000")
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
                        "-af", chain,
                        "-f", "f32le", "-ar", str(SR), "-ac", "1", "pipe:1"], input=a.astype(np.float32).tobytes(), capture_output=True)
    return np.frombuffer(r.stdout, np.float32).copy() if r.returncode == 0 and r.stdout else a

def _sentences(text):
    """Split for TTS, but keep very short sentences attached to a neighbour: alone they come out flat."""
    out = []
    for x in [x for x in re.split(r"(?<=[.?!…])\s+", text) if x.strip()]:
        if out and (len(x.split()) < 5 or len(out[-1].split()) < 4) and len((out[-1] + " " + x).split()) <= 24:
            out[-1] += " " + x
        else:
            out.append(x)
    return out

def _fix_chatterbox_cutoff():
    """chatterbox-tts (all versions up to 0.1.7) forces end-of-speech whenever two identical speech tokens follow
    each other, even mid-sentence (the `self.complete and` guard is commented out upstream). That cuts sentences
    short and makes words sound clipped. Re-enable the guard so the check only applies after the text is finished."""
    try:
        import inspect, textwrap
        from chatterbox.models.t3.inference import alignment_stream_analyzer as asa
        cls = asa.AlignmentStreamAnalyzer
        if getattr(cls, "_hs_fixed", False): return
        src = textwrap.dedent(inspect.getsource(cls.step))
        if "# self.complete and" not in src: return
        ns = {}
        exec(compile(src.replace("# self.complete and", "self.complete and"), asa.__file__, "exec"), asa.__dict__, ns)
        cls.step = ns["step"]; cls._hs_fixed = True
        print("chatterbox: erken kesme düzeltmesi uygulandı", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"::warning::chatterbox düzeltmesi uygulanamadı: {e}", file=sys.stderr)

def clips_clone(ep, work, says):
    """Owner's cloned voice (Chatterbox Multilingual, MIT). Reference is decrypted into voice/ref.wav by the workflow."""
    import re, gc, torch, torchaudio
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS
    ref = os.path.join(ROOT, "voice", "ref.wav")
    _fix_chatterbox_cutoff()
    m = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
    ex, cfg = ep.get("clone_exaggeration", 0.5), ep.get("clone_cfg", 0.5)   # "C" setting, chosen by owner (Dec 2026): most natural
    clips = []
    for i, text in enumerate(says):
        if not text:
            clips.append(np.zeros(int(_silence(ep["beats"][i]) * SR), np.float32)); continue
        parts = []
        chunks = [text] if ep.get("clone_whole", True) else _sentences(text)   # whole beat in one take: more natural intonation
        for sent in chunks:
            # length sanity check: a sentence that comes out far too short was cut off, far too long has a
            # hallucinated tail -> regenerate (max 3 takes) and keep the take closest to the expected length
            exp = 0.20 * sum(_syl(x) for x in sent.split())   # ~0.2 s per syllable for this voice (measured)
            best = None
            for take in range(3):
                w = m.generate(sent, language_id="tr", audio_prompt_path=ref, exaggeration=ex, cfg_weight=cfg)
                w = _trim(torchaudio.functional.resample(w, m.sr, SR)[0].numpy().astype(np.float32))
                r = (len(w) / SR) / max(0.3, exp)
                score = abs(math.log(max(r, 1e-3)))
                if best is None or score < best[0]: best = (score, w)
                if 0.65 <= r <= 1.6: break
                print(f"::warning::ses uzunluğu şüpheli (oran {r:.2f}), yeniden: {sent[:40]}", file=sys.stderr, flush=True)
            parts += [best[1], np.zeros(int(0.16 * SR), np.float32)]
        clips.append(_liven(_squash(np.concatenate(parts[:-1])), ep.get("clone_speed", 1.04), ep.get("clone_light", True)))
        print(f"clone beat {i+1}/{len(says)}", file=sys.stderr, flush=True)
    del m; gc.collect()
    return clips

def make_voice_yazgi(ep, work, says, engine="yazgi"):
    if engine == "fake":
        clips = [np.zeros(int((_silence(b) if not x else 0.40 * len(x.split()) + 0.1) * SR), np.float32)
                 for b, x in zip(ep["beats"], says)]
    elif engine == "user":
        d = os.environ["HS_VOICE_DIR"]; clips = []
        for i, (b, x) in enumerate(zip(ep["beats"], says), 1):
            f = os.path.join(d, f"beat{i:02d}.wav")
            clips.append(decode(f) if x and os.path.exists(f) else np.zeros(int(_silence(b) * SR), np.float32))
    else:
        clips = clips_clone(ep, work, says) if engine == "clone" else clips_yazgi(ep, work, says)
    pieces, bounds, t = [], [], 0.0
    for i, (a, text) in enumerate(zip(clips, says)):
        dur = len(a) / SR
        words = asr_words(a) if engine not in ("fake", "user") else None
        if words and engine != "fake":
            print(f"asr beat {i+1}: {' '.join(w[2] for w in words)}", file=sys.stderr, flush=True)
        # trailing murmur after the last word: cut it -- but only when the recogniser heard (almost) every word;
        # whisper often misses unusual names at the end ("Jezero!"), and cutting then drops a real word
        if words and dur - words[-1][1] > 0.6 and len(words) >= 0.85 * len(text.split()):
            a = a[:int((words[-1][1] + 0.25) * SR)]; dur = len(a) / SR
        if not words:   # fallback: spread by syllables (Turkish vowels), a good proxy for speaking time
            ws = text.split(); wt = [_syl(w) + 0.35 for w in ws]; tot = max(1e-6, sum(wt)); acc = 0.0; words = []
            for w, k in zip(ws, wt):
                st = dur * acc / tot; acc += k; words.append((st, dur * acc / tot, w))
        pause = BEAT_PAUSE if i < len(clips) - 1 else 0.0
        bounds.append((t, t + dur + pause, words))
        pieces += [a, np.zeros(int(pause * SR), np.float32)]
        t += dur + pause
    return np.concatenate(pieces), bounds

def make_voice(ep, work, fake):
    """Voices the episode, then finds where each beat starts."""
    says = [_say(b) for b in ep["beats"]]
    default = "clone" if os.path.exists(os.path.join(ROOT, "voice", "ref.wav")) else "yazgi"
    engine = ep.get("tts", default)
    if fake:
        return make_voice_yazgi(ep, work, says, "fake")
    if os.environ.get("HS_VOICE_DIR"):   # the owner's own recording, pre-cut per beat: beatNN.wav (countdowns stay silent)
        return make_voice_yazgi(ep, work, says, "user")
    if engine == "clone":
        try:
            return make_voice_yazgi(ep, work, says, "clone")
        except Exception as e:   # never lose a day's video over the voice: fall back to yazgı
            print(f"::warning::klon ses başarısız ({e}); yazgı sesine geçiliyor", file=sys.stderr)
            engine = "yazgi"
    if engine == "yazgi":
        return make_voice_yazgi(ep, work, says, engine)
    voice, rate = ep.get("voice", "tr-TR-AhmetNeural"), ep.get("rate", "+3%")
    counts = [len(x.split()) for x in says]
    if fake:
        words, t = [], 0.0
        for x in says:
            for w in x.split(): words.append((t, t + 0.36, w)); t += 0.40
            t += 0.35
        audio = np.zeros(int((t + 0.3) * SR), np.float32)
    else:
        mp3 = os.path.join(work, "voice.mp3")
        words = None
        for attempt in range(4):
            try:
                words = asyncio.run(_tts(" ".join(says), voice, rate, mp3)); break
            except Exception as e:
                print("tts retry", attempt, e, file=sys.stderr)
        if words is None: raise RuntimeError("TTS failed")
        audio = decode(mp3)
    total_len = len(audio) / SR
    n_txt, n_tts = sum(counts), len(words)
    print(f"tts words {n_tts} / text words {n_txt}", file=sys.stderr)
    starts, acc = [], 0
    for c in counts:
        starts.append(acc if n_tts == n_txt else min(n_tts - 1, round(acc * n_tts / max(1, n_txt)))); acc += c
    bounds = []
    for i in range(len(says)):
        st = 0.0 if i == 0 else (words[starts[i] - 1][1] + words[starts[i]][0]) / 2
        en = total_len if i == len(says) - 1 else (words[starts[i + 1] - 1][1] + words[starts[i + 1]][0]) / 2
        hi = starts[i + 1] if i + 1 < len(says) else n_tts
        bounds.append((st, en, [(x0 - st, x1 - st, w) for x0, x1, w in words[starts[i]:hi]]))
    return audio, bounds

# ---------------------------------------------------------------- timeline
LEAD, TAIL, JCUT = 0.12, 1.4, 0.2   # voice starts almost immediately: viewers decide in the first second

def build_timeline(ep, voice):
    """Cuts the single take at beat boundaries and inserts optional 'hold' pauses."""
    audio, bounds = voice
    pieces, beats, t = [np.zeros(int(LEAD * SR), np.float32)], [], LEAD
    last = len(bounds) - 1
    for i, (b, (st, en, w)) in enumerate(zip(ep["beats"], bounds)):
        seg = audio[int(st * SR):int(en * SR)]
        hold = b.get("hold", 0) + (TAIL if i == last else 0)
        d = len(seg) / SR + hold
        # J-cut: the new sentence starts ~0.2 s before the picture changes (the ear pulls the eye)
        beats.append(dict(b, start=t + (JCUT if i else 0.0), end=t + d + (JCUT if i < last else 0.0),
                          voice_start=t, voice_len=len(seg) / SR, words=w))
        pieces.append(seg); pieces.append(np.zeros(int(hold * SR), np.float32))
        t += d
    return beats, t, np.concatenate(pieces)

def caption_chunks(beat):
    """Split caption into chunks of <= ~26 chars per line / 2 lines, timed to the voice."""
    words = beat["text"].split()
    lim = 24   # short one-line chunks: fast, punchy subtitles
    chunks, cur = [], []
    for w in words:
        test = " ".join(cur + [w])
        if cur and len(strip_marks(test)) > lim: chunks.append(cur); cur = []
        cur.append(w)
        end = strip_marks(w)[-1:]
        if w is not words[-1] and (end in ".:!?;" or (end == "," and len(strip_marks(" ".join(cur))) >= 10)):
            chunks.append(cur); cur = []
    if cur: chunks.append(cur)
    if len(chunks) > 1 and len(chunks[-1]) == 1:   # never leave a lone word on screen
        lone = chunks.pop(); chunks[-1] += lone
    # keep *highlight* markers balanced inside each chunk
    open_ = False
    for c in chunks:
        if open_: c[0] = "*" + c[0]
        n = sum(x.count("*") for x in c)
        open_ = n % 2 == 1
        if open_: c[-1] = c[-1] + "*"
    # timing: each chunk starts when its first word is spoken; per-word starts drive the highlight
    tt = text_word_times(beat); vs = beat["voice_start"]
    out, wi = [], 0
    starts = []
    for c in chunks:
        starts.append([vs + tt[wi + k] for k in range(len(c))]); wi += len(c)
    for k, c in enumerate(chunks):
        a = beat["start"] if k == 0 else starts[k][0] - 0.08
        b = starts[k + 1][0] - 0.08 if k + 1 < len(chunks) else beat["end"]
        out.append((a, b, " ".join(c), starts[k]))
    return out

# ---------------------------------------------------------------- scene state
def word_time(b, idx):
    """When word idx of the beat's speech starts: spread by syllables over the voiced length (robust to ASR misses)."""
    ws = _say(b).split()
    if not ws: return b["start"]
    wt = [_syl(w) + 0.35 for w in ws]; idx = max(0, min(idx, len(ws) - 1))
    return b["voice_start"] + b["voice_len"] * sum(wt[:idx]) / max(1e-6, sum(wt))

def cam_at(beats, t, ep):
    first = ep.get("start_cam") or beats[0].get("cam")
    prev = first; cur = first; seg_start = None
    for b in beats:
        if b["start"] > t: break
        if "cam" in b:
            prev, cur, seg_start, seg_b = cur, b["cam"], b["start"], b
    if seg_start is None:
        lon, lat, R = first
        return Cam(lon, lat, R * _punch(ep, 0.0, t) * _opening(t))
    dur = seg_b.get("cam_dur") or min(1.8, max(0.8, 0.45 * (seg_b["end"] - seg_b["start"])))   # "cam_dur": land fast (lists)
    k = eio((t - seg_start) / dur)
    lon = lerp(prev[0], cur[0], k); lat = lerp(prev[1], cur[1], k)
    va, vb = unit(np.radians([[prev[0], prev[1]]])), unit(np.radians([[cur[0], cur[1]]]))
    dist = math.degrees(math.acos(clamp(float((va @ vb.T)[0, 0]), -1, 1)))
    dip = clamp(dist / 80.0, 0, 0.55) * (1 if max(prev[2], cur[2]) > 700 else 0.3)
    R = math.exp(lerp(math.log(prev[2]), math.log(cur[2]), k)) * (1 - dip * math.sin(math.pi * k))
    drift = seg_b.get("drift", [0, 0])
    since = max(0.0, t - seg_start - dur)
    lon += drift[0] * since; lat += drift[1] * since
    R *= 1 + 0.025 * since  # steady push-in keeps the frame alive
    return Cam(lon, lat, R * _punch(ep, seg_start + dur, t) * _opening(t))

_CLOUDS = []
def cloud_layers():
    """Two procedural cloud sheets (RGBA, half resolution) used for fly-through transitions."""
    if not _CLOUDS:
        import cv2
        for seed in (3, 11):
            rng = np.random.default_rng(seed); h, w = H // 2, W // 2
            d = np.zeros((h, w), np.float32)
            for o, amp in ((4, 1.0), (8, 0.5), (16, 0.25), (32, 0.12)):
                g = rng.random((o * 2, o)).astype(np.float32)
                d += amp * cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC)
            d = (d - d.min()) / (d.max() - d.min())
            al = np.clip((d - 0.30) / 0.30, 0, 1); al = al * al * (3 - 2 * al)
            shade = 0.80 + 0.20 * np.clip((d - 0.3) / 0.6, 0, 1)
            rgb = np.stack([shade * 255, shade * 252, shade * 248], -1)
            img = np.dstack([rgb * al[..., None], al * 255]).astype(np.uint8)   # premultiplied
            _CLOUDS.append(skia.Image.fromarray(np.ascontiguousarray(img), colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kPremul_AlphaType))
    return _CLOUDS

def draw_clouds(cv, beats, t):
    """Beat option "clouds": true -> fly through a cloud bank while the camera travels to this beat."""
    for b in beats:
        if not b.get("clouds"): continue
        dur = min(1.1, max(0.6, 0.3 * (b["end"] - b["start"])))   # short, light pass (the long dense bank felt like a cut)
        t0, t1 = b["start"] - 0.25, b["start"] + dur
        if not (t0 <= t < t1): continue
        k = (t - t0) / (t1 - t0)
        a = clamp(math.sin(math.pi * k) * 1.1) * 0.6
        for i, img in enumerate(cloud_layers()):
            sc = 2 * (1.15 + (0.9 + 0.5 * i) * k)        # zooming in = flying through
            w, h = W / 2 * sc, H / 2 * sc
            ox = CX - w / 2 + (i - 0.5) * 140 * k; oy = CY - h / 2
            cv.drawImageRect(img, skia.Rect(ox, oy, ox + w, oy + h), skia.SamplingOptions(skia.FilterMode.kLinear),
                             skia.Paint(Alphaf=float(a * (0.95 if i == 0 else 0.8))))

def _opening(t):
    """Fast push-in over the first 0.7 s so the very first frames already move."""
    return 1 - 0.16 * (1 - eio(min(1.0, max(0.0, t) / 0.7)))

def _punch(ep, since, t):
    """Quick 3% zoom step at each new subtitle chunk after the camera settled: gives the frame a cut-like rhythm."""
    k = 1.0
    for s0 in ep.get("_punch", ()):
        if since < s0 <= t: k *= 1 + 0.03 * eio(min(1.0, (t - s0) / 0.22))
    return min(k, 1.16)

def presence(beats, i_has, t, fin=0.5, fout=0.4):
    """Alpha for an item that exists in beats where i_has(i) is True."""
    best = 0.0
    n = len(beats)
    for i, b in enumerate(beats):
        if not i_has(i): continue
        ph = i > 0 and i_has(i - 1); nh = i < n - 1 and i_has(i + 1)
        a, e = b["start"], b["end"]
        if (t < a - 0.01 and i != 0) or t > e + fout: continue
        vin = (1.0 if t >= a else 0.0) if ph else (1.0 if i == 0 else win(t, a, a + fin))   # opening items are there from frame 0 (thumbnail + loop)
        vout = (1.0 if t <= e else 0.0) if nh else 1 - win(t, e, e + fout)
        best = max(best, min(vin, vout))
    return best

# ---------------------------------------------------------------- drawing
FLAG_OF = {"TÜRKİYE": "tr", "RUSYA": "ru", "FAS": "ma", "İSPANYA": "es", "GÜNEY KORE": "kr", "KUZEY KORE": "kp",
           "KANADA": "ca", "MISIR": "eg", "GRÖNLAND": "gl", "SENEGAL": "sn", "GAMBİYA": "gm", "BELARUS": "by",
           "AZERBAYCAN": "az", "ERMENİSTAN": "am", "İRAN": "ir", "NAHÇIVAN": "az", "AFGANİSTAN": "af", "PAKİSTAN": "pk",
           "TACİKİSTAN": "tj", "ÇİN": "cn", "SUDAN": "sd", "BREZİLYA": "br", "SURİNAM": "sr", "FRANSIZ GUYANASI": "gf",
           "ALASKA": "us", "ABD": "us", "AMERİKA": "us", "FRANSA": "fr", "ALMANYA": "de", "POLONYA": "pl", "LİTVANYA": "lt",
           "AVUSTRALYA": "au", "ENDONEZYA": "id", "SAMOA": "ws", "YUNANİSTAN": "gr", "BULGARİSTAN": "bg", "GÜRCİSTAN": "ge",
           "IRAK": "iq", "JAPONYA": "jp", "HİNDİSTAN": "in", "İTALYA": "it", "İNGİLTERE": "gb", "UKRAYNA": "ua",
           "BELÇİKA": "be", "HOLLANDA": "nl", "KAZAKİSTAN": "kz", "BOLİVYA": "bo", "ŞİLİ": "cl", "LESOTHO": "ls", "GÜNEY AFRİKA": "za"}
_FLAGS = {}
def flag_img(code, px=96):
    """Circular-ready raster of a flag-icons 1x1 SVG (MIT, assets/flags)."""
    k = (code, px)
    if k not in _FLAGS:
        fp = os.path.join(ROOT, "assets", "flags", code + ".svg")
        img = None
        if os.path.exists(fp):
            dom = skia.SVGDOM.MakeFromStream(skia.Stream.MakeFromFile(fp))
            if dom is not None:
                surf = skia.Surface(px, px); c = surf.getCanvas()
                dom.setContainerSize(skia.Size(px, px)); dom.render(c)
                img = surf.makeImageSnapshot()
        _FLAGS[k] = img
    return _FLAGS[k]

def draw_flag(cv, code, x, y, r, alpha=1.0):
    img = flag_img(code)
    if img is None or alpha <= 0.01: return
    cv.drawCircle(x, y + 2, r + 5, P(hexc("#000000", 110 * alpha), blur=6))
    cv.save(); p = skia.Path(); p.addCircle(x, y, r); cv.clipPath(p, doAntiAlias=True)
    cv.drawImageRect(img, skia.Rect(x - r, y - r, x + r, y + r), skia.SamplingOptions(skia.FilterMode.kLinear), skia.Paint(Alphaf=alpha))
    cv.restore()
    cv.drawCircle(x, y, r, P(hexc("#ffffff", 240 * alpha), stroke=4))

def pill(cv, s, x, y, color, alpha=1.0, size=40, fg=None, flag=None):
    if alpha <= 0.01: return
    f = font("b", size); w = f.measureText(s)
    if fg is None:
        fg = "#0b1020" if color in ("yellow", "white", "sand", "teal", "green", "orange") else "#ffffff"
    flag = flag or FLAG_OF.get(s)
    if flag and flag_img(flag) is None: flag = None
    fr = size * 0.72
    if flag: x += fr * 0.6   # make room on the left for the flag disc
    rr = skia.RRect.MakeRectXY(skia.Rect(x - w / 2 - 22, y - size * 0.92, x + w / 2 + 22, y + size * 0.38), 22, 22)
    cv.drawRRect(rr, P(hexc("#000000", 100 * alpha), blur=10))
    cv.drawRRect(rr, P(hexc(color, 255 * alpha)))
    cv.drawString(s, x - w / 2, y, f, P(hexc(fg, 255 * alpha)))
    if flag: draw_flag(cv, flag, x - w / 2 - 22 - fr * 0.55, y - size * 0.27, fr, alpha)

def outlined(cv, s, x, y, size, color="#ffffff", alpha=1.0, kind="b", align="c", stroke=8):
    f = font(kind, size); w = f.measureText(s)
    x0 = x - w / 2 if align == "c" else (x - w if align == "r" else x)
    cv.drawString(s, x0, y, f, P(hexc("#000000", 200 * alpha), stroke=stroke))
    cv.drawString(s, x0, y, f, P(hexc(color, 255 * alpha)))
    return w

def fill_geo(cv, cam, geo, color, alpha, glow=0, border=None):
    if alpha <= 0.01: return
    path = make_path(cam, geo)
    if path is None: return
    if glow: cv.drawPath(path, P(hexc(color, 200 * alpha), blur=glow))
    cv.drawPath(path, P(hexc(color, 255 * alpha)))
    if border: cv.drawPath(path, P(hexc(border, 230 * alpha), stroke=2.5))

def raised(cv, cam, geo, color, alpha, t, since, pulse=0.0, fill=1.0):
    """Country that lifts off the globe: shadow, translucent raised fill, glowing traced border."""
    path = make_path(cam, geo)
    if path is None: return
    age = t - since
    lift = 14 * ease(win(age, 0.15, 0.9)) * alpha
    trace = ease(win(age, 0.0, 0.9))
    sh = skia.Path(path); sh.offset(lift * 0.5, lift * 0.9)
    cv.drawPath(sh, P(hexc("#000000", 140 * alpha * min(1, lift / 6 + 0.01)), blur=10))
    up = skia.Path(path); up.offset(0, -lift)
    cv.drawPath(up, P(hexc(color, (135 + 45 * trace) * alpha * fill)))
    glow = 10 + 24 * pulse
    paint = P(hexc(color, 255 * alpha), stroke=4, blur=0)
    if trace < 0.999:
        meas = skia.PathMeasure(up, True)
        total = 0.0
        while True:
            total += meas.getLength()
            if not meas.nextContour(): break
        total = max(total, 1.0)
        paint.setPathEffect(skia.DashPathEffect.Make([total * trace, total + 1], 0))
    gl = P(hexc(color, 220 * alpha), stroke=10, blur=glow)
    if trace < 0.999: gl.setPathEffect(paint.getPathEffect())
    cv.drawPath(up, gl)
    cv.drawPath(up, P(hexc("#ffffff", 235 * alpha), stroke=2.2) if trace >= 0.999 else paint)


def draw_border(cv, cam, geo, color, k, alpha, width=5.0, head=True):
    """Progressively draws a border/line with a glowing pen tip."""
    if k <= 0.001 or alpha <= 0.01: return
    path = make_path(cam, geo)
    if path is None: return
    lens = []
    m = skia.PathMeasure(path, False)
    while True:
        lens.append(m.getLength())
        if not m.nextContour(): break
    total = max(1.0, sum(lens)); target = total * min(1.0, k)
    dash = skia.DashPathEffect.Make([target, total + 10], 0) if k < 0.999 else None
    glow = P(hexc(color, 150 * alpha), stroke=width * 3.2, blur=9)
    main = P(hexc(color, 255 * alpha), stroke=width)
    if dash: glow.setPathEffect(dash); main.setPathEffect(dash)
    cv.drawPath(path, glow); cv.drawPath(path, main)
    if head and k < 0.999:
        m = skia.PathMeasure(path, False); acc = 0.0
        for L in lens:
            if acc + L >= target:
                pos, tan = m.getPosTan(max(0.0, target - acc))
                cv.drawCircle(pos.x(), pos.y(), 22, P(hexc("#ffffff", 120 * alpha), blur=12))
                cv.drawCircle(pos.x(), pos.y(), 8, P(hexc("#ffffff", 255 * alpha)))
                break
            acc += L
            if not m.nextContour(): break

def icon_ship(cv, s=1.0, alpha=1.0):
    hull = skia.Path(); hull.addPoly([skia.Point(-34*s, 0), skia.Point(34*s, 0), skia.Point(24*s, 14*s), skia.Point(-24*s, 14*s)], True)
    cv.drawPath(hull, P(hexc("#8a5a2b", 255*alpha))); cv.drawPath(hull, P(hexc("#2a1a0a", 255*alpha), stroke=2.5))
    for x, h in ((-14, 34), (4, 42), (20, 30)):
        cv.drawLine(x*s, 0, x*s, -h*s, P(hexc("#2a1a0a", 255*alpha), stroke=2.5))
        sail = skia.Path(); sail.addPoly([skia.Point(x*s, -h*s+4*s), skia.Point(x*s+11*s, -h*s/2), skia.Point(x*s, -4*s)], True)
        cv.drawPath(sail, P(hexc("#f4f1e8", 255*alpha))); cv.drawPath(sail, P(hexc("#2a1a0a", 200*alpha), stroke=1.8))

def icon_plane(cv, s=1.0, alpha=1.0):
    pl = skia.Path()
    pts = [(30, 0), (8, 5), (-4, 26), (-12, 26), (-6, 5), (-22, 4), (-28, 14), (-33, 14), (-30, 0),
           (-33, -14), (-28, -14), (-22, -4), (-6, -5), (-12, -26), (-4, -26), (8, -5)]
    pl.addPoly([skia.Point(x*s, y*s) for x, y in pts], True)
    cv.drawPath(pl, P(hexc("#000000", 120*alpha), blur=6))
    cv.drawPath(pl, P(hexc("#ffffff", 255*alpha))); cv.drawPath(pl, P(hexc("#1b2a44", 255*alpha), stroke=2))

def card(cv, x, y, title, sub, alpha, scale=1.0, accent=None):
    accent = accent or KEY
    ft, fs = font("b", 86), font("b", 32)
    wt, ws = ft.measureText(title), fs.measureText(sub) if sub else 0
    w = max(wt, ws) + 64; h = 150 if sub else 112
    cv.save(); cv.translate(x, y); cv.scale(scale, scale)
    rr = skia.RRect.MakeRectXY(skia.Rect(-w/2, -h/2, w/2, h/2), 26, 26)
    cv.drawRRect(rr, P(hexc("#000000", 120 * alpha), blur=16))
    cv.drawRRect(rr, P(hexc("#0b1424", 235 * alpha)))
    cv.drawRRect(rr, P(hexc("#ffffff", 40 * alpha), stroke=2))
    cv.drawString(title, -wt/2, (-h/2 + 92) if sub else 30, ft, P(hexc("#ffffff", 255 * alpha)))
    if sub: cv.drawString(sub, -ws/2, h/2 - 24, fs, P(hexc(accent, 255 * alpha)))
    cv.restore()
    return w * scale, h * scale

def fmt_num(v, dec=0):
    s = f"{v:,.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")

REGION_CACHE = {}
def region_geo(a3, bbox):
    key = (a3, json.dumps(bbox))
    if key not in REGION_CACHE:
        from shapely.geometry import Polygon, box
        clip = Polygon(bbox) if isinstance(bbox[0], (list, tuple)) else box(*bbox)   # rectangle or [[lon,lat],...] polygon
        rings = []
        for r in world()["raw"]["countries"][a3]["rings"]:
            g = Polygon(r).buffer(0).intersection(clip)
            polys = [g] if g.geom_type == "Polygon" else [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon"]
            rings += [list(p.exterior.coords) for p in polys if not p.is_empty]
        REGION_CACHE[key] = Geo(rings)
    return REGION_CACHE[key]

SHAPE_CACHE = {}
def shape_unit(a3, src, bbox=None):
    key = (a3, tuple(src), tuple(bbox) if bbox else None)
    if key not in SHAPE_CACHE:
        cam = Cam(src[0], src[1], 1.0)
        out = []
        geo = region_geo(a3, bbox) if bbox else world()["countries"][a3]
        for ll, c, rad in geo.items:
            xy, _ = cam.proj(ll); out.append(np.stack([xy[:, 0] - CX, xy[:, 1] - CY], 1))
        SHAPE_CACHE[key] = out
    return SHAPE_CACHE[key]

def draw_fx(cv, cam, fx, b, t, alpha):
    if alpha <= 0.01: return
    u = (t - b["start"]) / max(0.01, b["end"] - b["start"])
    typ = fx["type"]
    col = fx.get("color", "yellow")
    if typ == "measure":
        k = ease(win(u, 0.05, 0.7))
        (lo0, la0), (lo1, la1) = fx["from"], fx["to"]
        n = 80
        lls = np.radians(np.stack([np.linspace(lo0, lerp(lo0, lo1, k), n), np.linspace(la0, lerp(la0, la1, k), n)], 1))
        pts, _ = cam.proj(lls)
        path = skia.Path(); path.addPoly([skia.Point(float(a), float(c)) for a, c in pts], False)
        pa = P(hexc(KEY if col == "yellow" else col, 255 * alpha), stroke=6)
        cv.drawPath(path, pa)
        for e in (pts[0], pts[-1]):
            dx, dy = pts[-1] - pts[0]; L = math.hypot(dx, dy) or 1; nx, ny = -dy / L * 22, dx / L * 22
            cv.drawLine(float(e[0] - nx), float(e[1] - ny), float(e[0] + nx), float(e[1] + ny), pa)
        lbl = fmt_num(fx["value"] * k, fx.get("dec", 0)) + " " + fx.get("unit", "km")
        tip = pts[-1]; side = fx.get("side", "left")
        y = min(float(tip[1]), 1300.0) + 16
        if side == "left": outlined(cv, lbl, float(tip[0]) - 36, y, 48, KEY, alpha, align="r")
        else: outlined(cv, lbl, float(tip[0]) + 36, y, 48, KEY, alpha, align="l")
    elif typ == "bracket":
        a = cam.pt(*fx["from"]); c = cam.pt(*fx["to"])
        k = ease(win(u, 0.05, 0.35))
        pa = P(hexc("#ffffff", 255 * alpha * k), stroke=5)
        cv.drawLine(a[0], a[1], c[0], c[1], pa)
        for e in (a, c): cv.drawLine(e[0], e[1] - 16, e[0], e[1] + 16, pa)
        outlined(cv, fx["label"], max(a[0], c[0]) + 24, (a[1] + c[1]) / 2 + 16, 44, "#ffffff", alpha * k, align="l")
    elif typ == "overlay":
        if "_t0" in fx: u = (t - fx["_t0"]) / fx["_dur"]
        k = ease(win(u, 0.0, 0.35))
        d = cam.pt(*fx["dst"])
        if fx.get("dst_from"):   # the shape travels across the map (e.g. a drifting continent)
            m = ease(win(u, fx.get("m0", 0.0), fx.get("m1", 0.9)))
            a0 = cam.pt(*fx["dst_from"]); d = (lerp(a0[0], d[0], m), lerp(a0[1], d[1], m)); k = 1.0
        ang = math.radians(lerp(0, fx.get("rotate", 0), ease(win(u, 0.1, 0.45))))
        slide = (1 - k) * 520
        path = skia.Path()
        for r in shape_unit(fx["country"], fx["src"], fx.get("bbox")):
            pts = r * cam.R
            rx = pts[:, 0] * math.cos(ang) - pts[:, 1] * math.sin(ang)
            ry = pts[:, 0] * math.sin(ang) + pts[:, 1] * math.cos(ang)
            path.addPoly([skia.Point(float(d[0] + x), float(d[1] + y + slide)) for x, y in zip(rx, ry)], True)
        cv.drawPath(path, P(hexc(col, 150 * alpha * k), blur=16))
        cv.drawPath(path, P(hexc(col, 235 * alpha * k)))
        cv.drawPath(path, P(hexc("#ffffff", 220 * alpha * k), stroke=2))
    elif typ == "badge":
        if "from" in fx:
            v = lerp(fx["from"], fx["to"], ease(win(u, fx.get("t0", 0.2), fx.get("t1", 0.8))))
            s = fx.get("prefix", "") + (str(int(round(v))) if fx.get("plain") else fmt_num(v, fx.get("dec", 0))) + fx.get("suffix", "")
        else: s = fx["text"]
        # answer badges ("spoiler") are smaller, lower and arrive late so an auto-picked thumbnail rarely gives the answer away
        sp = fx.get("spoiler", False)
        if sp: alpha *= ease(win(u, 0.25, 0.4))
        sz = fx.get("size", 64 if sp else 92); f = font("b", sz); w = f.measureText(s)
        y0 = fx.get("y", 330 if sp else 190); bh = sz * 1.5
        rr = skia.RRect.MakeRectXY(skia.Rect(CX - w / 2 - sz * .43, y0, CX + w / 2 + sz * .43, y0 + bh), bh * .26, bh * .26)
        cv.drawRRect(rr, P(hexc("#050a18", 210 * alpha)))
        cv.drawRRect(rr, P(hexc(KEY, 255 * alpha), stroke=4))
        cv.drawString(s, CX - w / 2, y0 + bh * .754, f, P(hexc(KEY, 255 * alpha)))
    elif typ == "mountains":
        pts_ll = fx["path"]
        k = ease(win(u, 0.0, 0.5))
        n = max(2, int(len(pts_ll) * k) + 1)
        pts = [cam.pt(lo, la) for lo, la in pts_ll[:n]]
        path = skia.Path(); path.addPoly([skia.Point(*p) for p in pts], False)
        cv.drawPath(path, P(hexc("#c8a27a", 150 * alpha), stroke=34, blur=6))
        for i, p in enumerate(pts):
            s = 20 if i % 2 else 26
            tri = skia.Path(); tri.addPoly([skia.Point(p[0] - s, p[1] + s * .6), skia.Point(p[0], p[1] - s), skia.Point(p[0] + s, p[1] + s * .6)], True)
            cv.drawPath(tri, P(hexc("#8a6a4a", 255 * alpha)))
            cp = skia.Path(); cp.addPoly([skia.Point(p[0] - s * .38, p[1] - s * .2), skia.Point(p[0], p[1] - s), skia.Point(p[0] + s * .38, p[1] - s * .2)], True)
            cv.drawPath(cp, P(hexc("#f2f2f2", 255 * alpha)))
        if fx.get("label"):
            q = cam.pt(*fx["label_at"]); pill(cv, fx["label"], q[0], q[1], "sand", alpha * k, 38)
    elif typ == "arrow":
        a = np.array(cam.pt(*fx["from"])); c = np.array(cam.pt(*fx["to"]))
        k = ease(win(u, 0.05, 0.55))
        mid = (a + c) / 2; d = c - a; nrm = np.array([-d[1], d[0]]) * fx.get("bend", 0.25)
        ctrl = mid + nrm
        ts = np.linspace(0, k, 40)
        pts = [(1 - s) ** 2 * a + 2 * (1 - s) * s * ctrl + s ** 2 * c for s in ts]
        path = skia.Path(); path.addPoly([skia.Point(float(p[0]), float(p[1])) for p in pts], False)
        cv.drawPath(path, P(hexc(col, 120 * alpha), stroke=14, blur=8))
        cv.drawPath(path, P(hexc(col, 255 * alpha), stroke=8))
        if k > 0.05:
            e = pts[-1]; e2 = pts[-3]; ang = math.atan2(e[1] - e2[1], e[0] - e2[0])
            head = skia.Path()
            head.addPoly([skia.Point(float(e[0] + math.cos(ang) * 14), float(e[1] + math.sin(ang) * 14)),
                          skia.Point(float(e[0] + math.cos(ang + 2.5) * 30), float(e[1] + math.sin(ang + 2.5) * 30)),
                          skia.Point(float(e[0] + math.cos(ang - 2.5) * 30), float(e[1] + math.sin(ang - 2.5) * 30))], True)
            cv.drawPath(head, P(hexc(col, 255 * alpha)))
        if fx.get("label") and k > 0.6:
            q = cam.pt(*fx["label_at"]) if "label_at" in fx else (float(ctrl[0]), float(ctrl[1]))
            pill(cv, fx["label"], q[0], q[1], col, alpha * win(k, 0.6, 1.0), 38)
    elif typ == "waves":
        q = cam.pt(*fx["at"])
        for i in range(4):
            yy = q[1] - 120 + i * 70; xx = q[0] - 60 + (i % 2) * 40 + math.sin(t * 2 + i) * 10
            path = skia.Path(); path.moveTo(xx - 60, yy)
            path.cubicTo(xx - 30, yy - 22, xx - 10, yy - 22, xx, yy); path.cubicTo(xx + 10, yy + 22, xx + 30, yy + 22, xx + 60, yy)
            cv.drawPath(path, P(hexc("#7cc4ff", 220 * alpha), stroke=5))
        for j, line in enumerate(fx.get("label", "").split("\n")):
            outlined(cv, line, q[0], q[1] + 200 + j * 52, 44, "#9fd4ff", alpha, kind="i", stroke=6)
    elif typ == "point":
        q = cam.pt(*fx["at"])
        pr = 14 + 10 * (0.5 + 0.5 * math.sin(t * 5))
        cv.drawCircle(q[0], q[1], pr * 2.2, P(hexc(col, 90 * alpha), blur=12))
        cv.drawCircle(q[0], q[1], 13, P(hexc("#ffffff", 255 * alpha)))
        cv.drawCircle(q[0], q[1], 9, P(hexc(col, 255 * alpha)))
        if fx.get("label"):
            dx, dy = fx.get("offset", [0, -40])
            pill(cv, fx["label"], q[0] + dx, q[1] + dy, col, alpha, fx.get("size", 40))
    elif typ == "river":
        geo = world()["rivers"][fx["name"]]
        path = make_path(cam, geo, closed=False)
        if path is not None:
            k = ease(win(u, 0.0, 0.4))
            cv.drawPath(path, P(hexc(col, 160 * alpha * k), stroke=fx.get("width", 9) * 2.2, blur=8))
            cv.drawPath(path, P(hexc(col, 255 * alpha * k), stroke=fx.get("width", 9)))
    elif typ == "bands":
        geo = world()["countries"][fx["country"]]
        clip = make_path(cam, geo)
        if clip is None: return
        edges = fx["edges"]; n = len(edges) - 1
        shown = n if fx.get("full") else int(n * ease(win(u, 0.05, 0.75))) + (1 if u > 0.05 else 0)
        cv.save(); cv.clipPath(clip, doAntiAlias=True)
        for i in range(min(n, shown)):
            lo0, lo1 = edges[i], edges[i + 1]
            ring = [[lo0, -10]] + [[lo0, la] for la in range(-10, 86, 4)] + [[lo1, la] for la in range(84, -11, -4)]
            g = make_path(cam, Geo([ring]))
            if g is None: continue
            cname = fx.get("colors", ["blue", "purple"])[i % len(fx.get("colors", ["blue", "purple"]))]
            cv.drawPath(g, P(hexc(cname, 210 * alpha)))
            cv.drawPath(g, P(hexc("#ffffff", 160 * alpha), stroke=2))
        cv.restore()
        for i in range(min(n, shown)):
            if fx.get("numbers"):
                q = cam.pt((edges[i] + edges[i + 1]) / 2, fx.get("label_lat", 62))
                outlined(cv, str(i + 1), q[0], q[1] + 16, 40, "#ffffff", alpha)
    elif typ == "meridian":
        k = ease(win(u, 0.0, 0.4))
        la0, la1 = fx["lat"]
        lls = np.radians(np.stack([np.full(60, float(fx["lon"])), np.linspace(la0, lerp(la0, la1, k), 60)], 1))
        pts, _ = cam.proj(lls)
        path = skia.Path(); path.addPoly([skia.Point(float(a), float(c)) for a, c in pts], False)
        pa = P(hexc(col, 255 * alpha), stroke=6)
        pa.setPathEffect(skia.DashPathEffect.Make([26, 16], -t * 40))
        cv.drawPath(path, pa)
        if fx.get("label"):
            q = cam.pt(fx["lon"], fx.get("label_lat", la1))
            pill(cv, fx["label"], q[0], q[1], col, alpha * k, 36)
    elif typ == "draw":
        geo = region_geo(fx["country"], fx["bbox"]) if fx.get("bbox") else (
              Geo([fx["path"]], closed=False) if fx.get("path") else world()["countries"][fx["country"]])
        k = ease(win(u, fx.get("t0", 0.0), fx.get("t1", 0.6)))
        draw_border(cv, cam, geo, fx.get("color", "white"), k, alpha, fx.get("width", 5.0))
    elif typ == "callout":
        q = cam.pt(*fx["at"]); dx, dy = fx.get("offset", [-220, -180])
        k = ease(win(u, 0.0, 0.25)); pop = 0.85 + 0.15 * (1 - (1 - k) ** 3)
        cx, cy = q[0] + dx, q[1] + dy
        cv.drawLine(q[0], q[1], cx, cy, P(hexc("#ffffff", 200 * alpha * k), stroke=3))
        cv.drawCircle(q[0], q[1], 16 + 6 * math.sin(t * 5), P(hexc(KEY, 110 * alpha), blur=8))
        cv.drawCircle(q[0], q[1], 9, P(hexc(KEY, 255 * alpha)))
        card(cv, cx, cy, fx["title"], fx.get("sub", ""), alpha * k, pop)
    elif typ == "place":
        q = cam.pt(*fx["at"]); dx, dy = fx.get("offset", [140, -140])
        k1 = ease(win(u, 0.0, 0.18)); k2 = ease(win(u, 0.12, 0.32))
        ex, ey = q[0] + dx * k1, q[1] + dy * k1
        side = 1 if dx >= 0 else -1
        lp = P(hexc("#ffffff", 230 * alpha), stroke=3.5)
        cv.drawLine(q[0], q[1], ex, ey, lp)
        if k1 > 0.99: cv.drawLine(ex, ey, ex + side * 46 * k2, ey, lp)
        cv.drawCircle(q[0], q[1], 18, P(hexc(fx.get("color", "red"), 120 * alpha), blur=8))
        cv.drawCircle(q[0], q[1], 9, P(hexc("#ffffff", 255 * alpha)))
        if k2 > 0.01:
            fn, fs = font("b", fx.get("size", 62)), font("b", 28)
            wn = fn.measureText(fx["name"]); wsub = fs.measureText(fx.get("sub", ""))
            tx = ex + side * 62 if side > 0 else ex - 62 - max(wn, wsub)
            slide = (1 - k2) * 30 * side
            cv.drawString(fx["name"], tx - slide, ey + 20, fn, P(hexc("#000000", 210 * alpha * k2), stroke=10))
            cv.drawString(fx["name"], tx - slide, ey + 20, fn, P(hexc("#ffffff", 255 * alpha * k2)))
            if fx.get("sub"):
                cv.drawString(fx["sub"], tx - slide, ey + 58, fs, P(hexc("#000000", 200 * alpha * k2), stroke=7))
                cv.drawString(fx["sub"], tx - slide, ey + 58, fs, P(hexc(KEY, 255 * alpha * k2)))
    elif typ == "route":
        k = ease(win(u, fx.get("t0", 0.05), fx.get("t1", 0.85)))
        pts_ll = np.array(fx["path"], float)
        seg = np.linspace(0, 1, 160)
        idx = seg * (len(pts_ll) - 1); i0 = np.minimum(idx.astype(int), len(pts_ll) - 2); f = (idx - i0)[:, None]
        dense = pts_ll[i0] * (1 - f) + pts_ll[i0 + 1] * f
        n = max(2, int(len(dense) * k))
        xy, _ = cam.proj(np.radians(dense[:n]))
        path = skia.Path(); path.addPoly([skia.Point(float(a), float(b)) for a, b in xy], False)
        pa = P(hexc(fx.get("color", "white"), 235 * alpha), stroke=4.5)
        pa.setPathEffect(skia.DashPathEffect.Make([20, 13], 0))
        cv.drawPath(path, pa)
        hx, hy = xy[-1]; px, py = xy[max(0, len(xy) - 4)]
        ang = math.degrees(math.atan2(hy - py, hx - px)) if n > 3 else 0
        cv.save(); cv.translate(float(hx), float(hy))
        ic = fx.get("icon", "plane")
        if ic == "plane":
            cv.rotate(ang); icon_plane(cv, fx.get("scale", 1.6), alpha)
        elif ic == "none":
            cv.drawCircle(0, 0, 11, P(hexc(fx.get("color", "yellow"), 255 * alpha)))
        else:
            if math.cos(math.radians(ang)) < 0: cv.scale(-1, 1)
            icon_ship(cv, fx.get("scale", 1.5), alpha)
        cv.restore()
    elif typ == "lake":
        if "grow" in fx:   # lake fills up (0 -> 1) or dries out (1 -> 0) around its centre
            g0, g1 = fx["grow"]; k = lerp(g0, g1, ease(win(u, fx.get("t0", 0.1), fx.get("t1", 0.8))))
            path = make_path(cam, world()["lakes"][fx["name"]])
            if path is None or k <= 0.01: return
            bb = path.getBounds(); cx_, cy_ = bb.centerX(), bb.centerY()
            m = skia.Matrix(); m.setScale(k, k, cx_, cy_); path.transform(m)
            cv.drawPath(path, P(hexc(col, 150 * alpha), blur=12)); cv.drawPath(path, P(hexc(col, 245 * alpha)))
            cv.drawPath(path, P(hexc("#ffffff", 200 * alpha), stroke=2.5))
        else:
            fill_geo(cv, cam, world()["lakes"][fx["name"]], col, alpha, glow=10)
    elif typ == "focus":   # dim everything outside a country/province/region and outline it
        geo = (world()["lakes"][fx["lake"]] if fx.get("lake") else
               region_geo(fx["country"], fx["bbox"]) if fx.get("bbox") else world()["countries"][fx["country"]])
        path = make_path(cam, geo)
        if path is None: return
        k = ease(win(u, 0.0, 0.3)) if not fx.get("instant") else 1.0
        mask = skia.Path(); mask.addRect(skia.Rect(-W, -H, 2 * W, 2 * H)); mask.addPath(path); mask.setFillType(skia.PathFillType.kEvenOdd)
        cv.drawPath(mask, P(hexc("#050a14", fx.get("dim", 150) * alpha * k)))
        cv.drawPath(path, P(hexc(fx.get("color", "#ffd23f"), 200 * alpha * k), stroke=9, blur=8))
        cv.drawPath(path, P(hexc(fx.get("color", "#ffd23f"), 255 * alpha * k), stroke=4))
    elif typ == "rain":   # falling rain streaks over an area (clipped to a country/lake shape if given)
        if fx.get("country"): clip = make_path(cam, world()["countries"][fx["country"]])
        elif fx.get("lake"): clip = make_path(cam, world()["lakes"][fx["lake"]])
        else:
            lo0, la0, lo1, la1 = fx["bbox"]; clip = make_path(cam, Geo([[[lo0, la0], [lo1, la0], [lo1, la1], [lo0, la1]]]))
        if clip is None: return
        bb = clip.getBounds(); rng = np.random.default_rng(fx.get("seed", 5)); n = fx.get("n", 70)
        xs = rng.random(n); ys = rng.random(n); sp = 0.6 + 0.4 * rng.random(n)
        cv.save(); cv.clipPath(clip, doAntiAlias=True)
        pa = P(hexc(fx.get("color", "#cfe8ff"), 200 * alpha * ease(win(u, 0, 0.15))), stroke=3)
        L = fx.get("len", 46)
        for x0, y0, v in zip(xs, ys, sp):
            yy = bb.top() + ((y0 + t * 0.9 * v) % 1.0) * (bb.height() + L) - L; xx = bb.left() + x0 * bb.width()
            cv.drawLine(float(xx), float(yy), float(xx - 8), float(yy + L), pa)
        cv.restore()
    elif typ == "score": draw_score(cv, fx, b, t, alpha)
    elif typ == "eyes": draw_eyes(cv, cam, fx, b, t, alpha)
    elif typ == "lens": pass   # drawn by Scene.frame (needs the rendered map)
    elif typ == "sea": draw_sea(cv, cam, fx, b, t, alpha)
    elif typ == "icon": draw_icon(cv, cam, fx, b, t, alpha)
    elif typ == "flag": draw_flagpole(cv, cam, fx, b, t, alpha)
    elif typ == "pin": draw_pin(cv, cam, fx, b, t, alpha)
    elif typ == "sticker" and fx.get("emoji") == "🌊":   # the wave emoji looks clumsy on a map: draw water lines instead
        draw_sea(cv, cam, dict(fx, size=1.1, label=fx.get("say")), b, t, alpha)
    elif typ == "sticker": draw_sticker(cv, cam, fx, b, t, alpha)
    elif typ == "stamp": draw_stamp(cv, fx, b, t, alpha)
    elif typ == "boxes": draw_boxes(cv, fx, b, t, alpha)
    elif typ == "extrude": draw_extrude(cv, fx, b, t, alpha)


# ---------------------------------------------------------------- icons, stamps, counters, 3D shapes
_ICONS = {}
def icon_img(name, color="#ffffff", px=160):
    """Tabler icon (MIT, assets/icons) rasterised in one colour."""
    k = (name, color, px)
    if k not in _ICONS:
        img = None
        for sub in ("outline", "filled"):
            fp = os.path.join(ROOT, "assets", "icons", sub, name + ".svg")
            if os.path.exists(fp):
                svg = open(fp, encoding="utf-8").read().replace("currentColor", color)
                dom = skia.SVGDOM.MakeFromStream(skia.MemoryStream.MakeCopy(svg.encode()))
                if dom is not None:
                    surf = skia.Surface(px, px); c = surf.getCanvas()
                    c.scale(px / 24, px / 24); dom.setContainerSize(skia.Size(24, 24)); dom.render(c)
                    img = surf.makeImageSnapshot()
                break
        _ICONS[k] = img
    return _ICONS[k]

def back_out(x):
    x = clamp(x); c = 1.9
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2

def fx_pos(cam, fx):
    if "xy" in fx: return fx["xy"]
    xy, vis = cam.proj(np.radians(np.array([fx["at"]], float)))
    return (float(xy[0, 0]), float(xy[0, 1])) if vis[0] else None

def fx_clock(fx, b, t):
    """Seconds since this element should appear (t0 = fraction of the beat)."""
    return t - (b["start"] + fx.get("t0", 0.0) * (b["end"] - b["start"]))

def draw_icon(cv, cam, fx, b, t, alpha):
    tt = fx_clock(fx, b, t)
    if tt < 0: return
    pos = fx_pos(cam, fx)
    if pos is None: return
    x, y = pos; x += fx.get("offset", [0, 0])[0]; y += fx.get("offset", [0, 0])[1]
    k = back_out(tt / 0.35); a = alpha * clamp(tt / 0.15)
    r = fx.get("size", 140) / 2 * k
    bob = 4 * math.sin(tt * 2.4 + x * 0.01)
    y += bob
    cv.drawCircle(x, y + 6, r + 8, P(hexc("#000000", 120 * a), blur=10))
    cv.drawCircle(x, y, r + 6, P(hexc("#ffffff", 255 * a)))
    cv.drawCircle(x, y, r, P(hexc(fx.get("bg", "#1f6feb"), 255 * a)))
    img = icon_img(fx["icon"], "#ffffff")
    if img is not None:
        s = r * 1.15
        cv.drawImageRect(img, skia.Rect(x - s / 2, y - s / 2, x + s / 2, y + s / 2), skia.SamplingOptions(skia.FilterMode.kLinear), skia.Paint(Alphaf=a))
    if fx.get("crossed"):
        d = r * 0.72
        cv.drawLine(x - d, y + d, x + d, y - d, P(hexc("#ffffff", 255 * a), stroke=16, cap=True))
        cv.drawLine(x - d, y + d, x + d, y - d, P(hexc("#e63946", 255 * a), stroke=9, cap=True))
    if fx.get("label"):
        outlined(cv, fx["label"], x, y + r + 52, 34, "#ffffff", a, kind="b", stroke=8)

_STICKERS = {}
def sticker_img(emoji, px=360):
    """Twemoji (CC BY 4.0, assets/emoji) rendered as a die-cut sticker: thick white border + soft shadow."""
    if emoji in _STICKERS: return _STICKERS[emoji]
    import cv2
    cps = [f"{ord(c):x}" for c in emoji]
    img = None
    for name in ("-".join(cps), "-".join(c for c in cps if c != "fe0f")):
        fp = os.path.join(ROOT, "assets", "emoji", name + ".svg")
        if os.path.exists(fp):
            dom = skia.SVGDOM.MakeFromStream(skia.MemoryStream.MakeCopy(open(fp, "rb").read()))
            pad = px // 6; full = px + 2 * pad
            surf = skia.Surface(full, full); c = surf.getCanvas(); c.clear(skia.ColorTRANSPARENT)
            c.translate(pad, pad); c.scale(px / 36, px / 36); dom.setContainerSize(skia.Size(36, 36)); dom.render(c)
            a = surf.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kUnpremul_AlphaType).astype(np.float32)
            al = a[..., 3] / 255.0
            k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(px * 0.11) * 2 + 1,) * 2)
            border = cv2.GaussianBlur(cv2.dilate((al > 0.05).astype(np.float32), k), (0, 0), 1.2)
            shadow = cv2.GaussianBlur(np.roll(np.roll(border, px // 40, 0), px // 60, 1), (0, 0), px / 40) * 0.45
            out = np.zeros_like(a)
            base_a = np.maximum(border, shadow)
            rgb = np.where(border[..., None] > 0.01, 255.0, 0.0) * (border / np.maximum(base_a, 1e-6))[..., None]
            out[..., :3] = rgb * (1 - al[..., None]) + a[..., :3] * al[..., None]
            out[..., 3] = np.maximum(base_a, al) * 255
            pm = out.copy(); pm[..., :3] *= out[..., 3:4] / 255.0
            img = skia.Image.fromarray(np.ascontiguousarray(pm.astype(np.uint8)), colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kPremul_AlphaType)
            break
    _STICKERS[emoji] = img
    return img

def draw_sticker(cv, cam, fx, b, t, alpha):
    """Colourful emoji sticker that pops onto the map (optional speech bubble "say")."""
    tt = fx_clock(fx, b, t)
    if tt < 0: return
    pos = fx_pos(cam, fx)
    if pos is None: return
    img = sticker_img(fx["emoji"])
    if img is None: return
    x, y = pos; x += fx.get("offset", [0, 0])[0]; y += fx.get("offset", [0, 0])[1]
    k = back_out(min(1.0, tt / 0.32)); a = alpha * clamp(tt / 0.1)
    sz = fx.get("size", 170) * 1.33 * k
    ang = fx.get("rot", 0) + 4 * math.sin(tt * 2.6 + x * 0.01)
    cv.save(); cv.translate(x, y); cv.rotate(ang)
    cv.drawImageRect(img, skia.Rect(-sz / 2, -sz / 2, sz / 2, sz / 2), skia.SamplingOptions(skia.FilterMode.kLinear), skia.Paint(Alphaf=float(a)))
    cv.restore()
    if fx.get("say") and tt > 0.25:
        ka = a * clamp((tt - 0.25) / 0.12); f = font("b", fx.get("say_size", 34))
        tw = f.measureText(fx["say"]); bw, bh = tw + 40, 64
        bx = min(max(x + fx.get("say_dx", 0) - bw / 2, 20), W - 20 - bw); by = y - sz / 2 - bh - 26
        tail = skia.Path(); tx = min(max(x, bx + 30), bx + bw - 30)
        tail.addPoly([skia.Point(tx - 16, by + bh - 2), skia.Point(tx + 2, by + bh + 24), skia.Point(tx + 16, by + bh - 2)], True)
        rr = skia.RRect.MakeRectXY(skia.Rect(bx, by, bx + bw, by + bh), 22, 22)
        cv.drawRRect(rr, P(hexc("#000000", 255 * ka), stroke=8)); cv.drawPath(tail, P(hexc("#000000", 255 * ka), stroke=8))
        cv.drawRRect(rr, P(hexc("#ffffff", 255 * ka))); cv.drawPath(tail, P(hexc("#ffffff", 255 * ka)))
        cv.drawString(fx["say"], bx + 20, by + bh * 0.70, f, P(hexc("#111111", 255 * ka)))

def draw_pin(cv, cam, fx, b, t, alpha):
    """Map pin that drops from above, bounces once and casts a shadow; optional label pill."""
    tt = fx_clock(fx, b, t)
    if tt < 0: return
    pos = fx_pos(cam, fx)
    if pos is None: return
    x, y = pos
    D = 0.32                                          # fall time
    if tt < D: dy = -340 * (1 - (tt / D) ** 2)        # accelerate down
    else:
        u = tt - D; dy = -34 * abs(math.sin(u * 9)) * math.exp(-u * 7)   # small decaying bounces
    a = alpha * clamp(tt / 0.08)
    s = fx.get("size", 1.0); r = 26 * s
    sh = clamp(1 + dy / 340)                          # shadow grows as the pin lands
    cv.drawOval(skia.Rect(x - r * sh, y - r * 0.32 * sh, x + r * sh, y + r * 0.32 * sh), P(hexc("#000000", 110 * a * sh), blur=6))
    py = y + dy; col = hexc(fx.get("color", "#e63946"), 255 * a)
    cy = py - 2.3 * r
    tip = skia.Path()
    tip.addPoly([skia.Point(x - r * 0.78, cy + r * 0.62), skia.Point(x, py), skia.Point(x + r * 0.78, cy + r * 0.62)], True)
    cv.drawCircle(x, cy, r + 4, P(hexc("#ffffff", 255 * a)))
    cv.drawPath(tip, P(hexc("#ffffff", 255 * a), stroke=8))
    cv.drawPath(tip, P(col)); cv.drawCircle(x, cy, r, P(col))
    cv.drawCircle(x, cy, r * 0.38, P(hexc("#ffffff", 255 * a)))
    if fx.get("label") and tt > D:
        dx, ddy = fx.get("offset", [0, -110 * s])
        pill(cv, fx["label"], x + dx, py + ddy, fx.get("label_color", "red"), a * clamp((tt - D) / 0.15), fx.get("label_size", 40))

def draw_flagpole(cv, cam, fx, b, t, alpha):
    """A waving flag on a pole planted at lon/lat (pops up when it appears)."""
    tt = fx_clock(fx, b, t)
    if tt < 0: return
    xy, vis = cam.proj(np.radians(np.array([fx["at"]], float)))
    if not vis[0]: return
    x, y = float(xy[0, 0]), float(xy[0, 1])
    k = back_out(tt / 0.4); a = alpha * clamp(tt / 0.15)
    s = fx.get("size", 100) * k
    if s < 2: return
    img = flag_img(fx["code"], 192)
    ph, fw, fh = s * 1.7, s * 1.33, s
    top = y - ph
    cv.drawOval(skia.Rect(x - 16, y - 6, x + 16, y + 6), P(hexc("#000000", 110 * a), blur=4))
    cv.drawLine(x, y, x, top, P(hexc("#3a3a3a", 255 * a), stroke=7, cap=True))
    cv.drawLine(x - 1.5, y, x - 1.5, top, P(hexc("#d9d9d9", 255 * a), stroke=3, cap=True))
    cv.drawCircle(x, top, 7, P(hexc(KEY, 255 * a)))
    if img is None: return
    n = 16; sw = fw / n; iw = img.width()
    side = -1 if fx.get("left") else 1
    for i in range(n):
        u0, u1 = i / n, (i + 1) / n
        wave = math.sin(tt * 6 - u0 * 5.5) * fh * 0.09 * u0
        shade = 0.82 + 0.18 * math.cos(tt * 6 - u0 * 5.5)
        x0 = x + side * (u0 * fw); x1 = x + side * (u1 * fw + 0.6)
        dst = skia.Rect(min(x0, x1), top + 4 + wave, max(x0, x1), top + 4 + wave + fh)
        srcx = (u0 if side > 0 else 1 - u1) * iw
        cv.drawImageRect(img, skia.Rect(srcx, 0, srcx + iw / n, img.height()), dst,
                         skia.SamplingOptions(skia.FilterMode.kLinear), skia.Paint(Alphaf=a * 1.0, ColorFilter=skia.ColorFilters.Matrix(
                             [shade, 0, 0, 0, 0, 0, shade, 0, 0, 0, 0, 0, shade, 0, 0, 0, 0, 0, 1, 0])))
    cv.drawRect(skia.Rect(min(x, x + side * fw), top + 4, max(x, x + side * fw), top + 4 + fh),
                P(hexc("#000000", 60 * a), stroke=2))

def draw_eyes(cv, cam, fx, b, t, alpha):
    """Cartoon eyes that turn a country/lake/mountain into a character. mood: normal, angry, surprised, happy, sleepy;
    look: [-1..1, -1..1] pupil direction; blinks every few seconds."""
    tt = fx_clock(fx, b, t)
    if tt < 0: return
    pos = fx_pos(cam, fx)
    if pos is None: return
    x, y = pos; x += fx.get("offset", [0, 0])[0]; y += fx.get("offset", [0, 0])[1]
    s = fx.get("size", 1.0) * back_out(min(1.0, tt / 0.3)); a = alpha * clamp(tt / 0.12)
    if s <= 0.01: return
    mood = fx.get("mood", "normal"); lx, ly = fx.get("look", [0, 0])
    rx, ry = 34 * s, (44 if mood == "surprised" else 38) * s; gap = 40 * s
    ph = (t + x * 0.003) % 3.6; blink = 1 - 0.9 * max(0.0, 1 - abs(ph - 0.1) / 0.09) if mood != "sleepy" else 0.25
    cv.drawOval(skia.Rect(x - gap - rx - 6, y - ry + 8, x + gap + rx + 6, y + ry + 16), P(hexc("#000000", 90 * a), blur=10))
    for side in (-1, 1):
        cx_ = x + side * gap; h = ry * blink
        r = skia.Rect(cx_ - rx, y - h, cx_ + rx, y + h)
        cv.drawOval(r, P(hexc("#ffffff", 255 * a))); cv.drawOval(r, P(hexc("#111111", 255 * a), stroke=5 * s))
        if blink > 0.3:
            pr = (13 if mood != "surprised" else 10) * s
            px_ = cx_ + lx * (rx - pr - 6 * s); py_ = y + ly * (h - pr - 6 * s)
            cv.drawCircle(px_, py_, pr, P(hexc("#111111", 255 * a)))
            cv.drawCircle(px_ - pr * 0.35, py_ - pr * 0.35, pr * 0.32, P(hexc("#ffffff", 255 * a)))
        if mood in ("angry", "happy", "surprised", "sad"):
            tilt = {"angry": 14, "sad": -12, "happy": -4, "surprised": 0}[mood] * side
            by = y - ry - (22 if mood == "surprised" else 8) * s
            cv.save(); cv.translate(cx_, by); cv.rotate(tilt)
            cv.drawLine(-rx * 0.9, 0, rx * 0.9, 0, P(hexc("#111111", 255 * a), stroke=9 * s, cap=True)); cv.restore()
    if fx.get("say"):
        f = font("b", 34); tw = f.measureText(fx["say"]); bw, bh = tw + 40, 64
        bx = min(max(x - bw / 2, 20), W - 20 - bw); by = y - ry - 40 * s - bh - 20
        ka = a * clamp((tt - 0.3) / 0.15)
        rr = skia.RRect.MakeRectXY(skia.Rect(bx, by, bx + bw, by + bh), 22, 22)
        cv.drawRRect(rr, P(hexc("#000000", 255 * ka), stroke=8)); cv.drawRRect(rr, P(hexc("#ffffff", 255 * ka)))
        cv.drawString(fx["say"], bx + 20, by + bh * 0.70, f, P(hexc("#111111", 255 * ka)))

def draw_lens(cv, snap, cam, fx, b, t, alpha):
    """Magnifying circle: a zoomed copy of the map around `at`, drawn at screen `xy`."""
    tt = fx_clock(fx, b, t)
    if tt < 0: return
    xy, vis = cam.proj(np.radians(np.array([fx["at"]], float)))
    if not vis[0]: return
    sx, sy = float(xy[0, 0]), float(xy[0, 1]); dx, dy = fx.get("xy", [CX, 640])
    k = back_out(min(1.0, tt / 0.35)); r = fx.get("r", 230) * k; z = fx.get("zoom", 2.5); a = alpha * clamp(tt / 0.12)
    if r < 2: return
    cv.drawLine(sx, sy, dx, dy, P(hexc("#ffffff", 180 * a), stroke=3))
    cv.drawCircle(sx, sy, fx.get("r", 230) / z, P(hexc("#ffffff", 220 * a), stroke=3))
    cv.drawCircle(dx, dy + 8, r + 10, P(hexc("#000000", 130 * a), blur=14))
    cv.save(); cp = skia.Path(); cp.addCircle(dx, dy, r); cv.clipPath(cp, doAntiAlias=True)
    if fx.get("R"):   # a real close-up: render the globe again around `at` at zoom R (sharp imagery, not upscaled pixels)
        sub = globe_image(Cam(fx["at"][0], fx["at"][1], fx["R"]))
        R0 = int(fx.get("r", 230)); crop = np.ascontiguousarray(sub[int(CY) - R0:int(CY) + R0, CX - R0:CX + R0])
        im = skia.Image.fromarray(crop, colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kPremul_AlphaType)
        cv.drawImageRect(im, skia.Rect(dx - r, dy - r, dx + r, dy + r), skia.SamplingOptions(skia.FilterMode.kLinear), skia.Paint(Alphaf=float(a)))
    else:
        sr = r / z
        cv.drawImageRect(snap, skia.Rect(sx - sr, sy - sr, sx + sr, sy + sr), skia.Rect(dx - r, dy - r, dx + r, dy + r),
                         skia.SamplingOptions(skia.FilterMode.kLinear), skia.Paint(Alphaf=float(a)))
    cv.restore()
    cv.drawCircle(dx, dy, r, P(hexc("#ffffff", 255 * a), stroke=8))
    if fx.get("label"): pill(cv, fx["label"], dx, dy + r + 58, fx.get("color", "yellow"), a, 40)

def draw_sea(cv, cam, fx, b, t, alpha):
    """Water marker: three softly glowing wave lines drifting on the sea, with an optional name pill above."""
    tt = fx_clock(fx, b, t)
    if tt < 0: return
    pos = fx_pos(cam, fx)
    if pos is None: return
    x, y = pos; sc = fx.get("size", 1.15); a = alpha * clamp(tt / 0.35)
    for i in range(3):
        k = ease(clamp((tt - 0.12 * i) / 0.5))
        if k <= 0: continue
        w = (150 - 28 * i) * sc; yy = y - 34 * sc + i * 30 * sc; ph = t * 2.2 + i * 1.3
        path = skia.Path(); n = 28
        for j in range(n + 1):
            u = j / n; xx = x - w / 2 + w * u * k
            py = yy + math.sin(u * 2 * math.pi * 1.5 + ph) * 9 * sc
            path.moveTo(xx, py) if j == 0 else path.lineTo(xx, py)
        cv.drawPath(path, P(hexc("#4ea8ff", 170 * a), stroke=13 * sc, blur=7))
        cv.drawPath(path, P(hexc("#e8f6ff", 245 * a), stroke=5 * sc))
    if fx.get("label"):
        pill(cv, fx["label"], x, y - 70 * sc, fx.get("color", "blue"), a * clamp((tt - 0.25) / 0.2), fx.get("label_size", 38))

def draw_score(cv, fx, b, t, alpha):
    """Scoreboard under the headline: [NAME A]  2 – 1  [NAME B]; the number that just changed pops."""
    tt = max(0.0, fx_clock(fx, b, t)); y = fx.get("y", 520)
    fn, fs = font("k", 46), font("k", 84)
    sa, sb = str(fx.get("sa", 0)), str(fx.get("sb", 0))
    mid = f"{sa} – {sb}"; wm = fs.measureText(mid)
    rr = skia.RRect.MakeRectXY(skia.Rect(CX - wm / 2 - 30, y - 78, CX + wm / 2 + 30, y + 22), 24, 24)
    cv.drawRRect(rr, P(hexc("#000000", 110 * alpha), blur=12))
    cv.drawRRect(rr, P(hexc("#0b1424", 235 * alpha)))
    pop = 1 + 0.35 * math.exp(-tt * 7) if fx.get("pop") else 1.0
    x = CX - wm / 2
    for part in (sa, " – ", sb):
        w = fs.measureText(part); hot = fx.get("pop") == ("a" if part is sa else "b" if part is sb else "")
        cv.save(); cv.translate(x + w / 2, y - 26); s_ = pop if hot else 1.0; cv.scale(s_, s_); cv.translate(-(x + w / 2), -(y - 26))
        cv.drawString(part, x, y, fs, P(hexc(KEY if hot else "#ffffff", 255 * alpha)))
        cv.restore(); x += w
    for name, col, side in ((fx["a"], fx.get("ca", "purple"), -1), (fx["b"], fx.get("cb", "orange"), 1)):
        w = fn.measureText(name); px = CX + side * (wm / 2 + 50) + (0 if side > 0 else -w - 40)
        r2 = skia.RRect.MakeRectXY(skia.Rect(px, y - 66, px + w + 40, y + 6), 18, 18)
        cv.drawRRect(r2, P(hexc(col, 245 * alpha)))
        cv.drawString(name, px + 20, y - 12, fn, P(hexc("#0b1020" if col in ("yellow", "teal", "orange", "sand") else "#ffffff", 255 * alpha)))

def draw_stamp(cv, fx, b, t, alpha):
    tt = fx_clock(fx, b, t)
    if tt < 0: return
    k = clamp(tt / 0.22); sc = 1.7 - 0.7 * ease(k) + (0.04 * math.sin(tt * 40) * math.exp(-tt * 9) if k >= 1 else 0)
    a = alpha * k
    txt = fx["text"]; size = fx.get("size", 118); f = font("k", size)
    lines = txt.split("\n"); y0 = fx.get("y", 430)
    col = fx.get("color", "#e63946")
    cv.save(); cv.translate(CX, y0); cv.rotate(fx.get("rot", -7)); cv.scale(sc, sc)
    tw = max(f.measureText(l) for l in lines); lh = size * 0.98
    if fx.get("box", True):
        rr = skia.RRect.MakeRectXY(skia.Rect(-tw / 2 - 34, -size * 0.92, tw / 2 + 34, (len(lines) - 1) * lh + size * 0.3), 18, 18)
        cv.drawRRect(rr, P(hexc(col, 255 * a), stroke=12))
    for i, l in enumerate(lines):
        w = f.measureText(l); yy = i * lh
        cv.drawString(l, -w / 2, yy, f, P(hexc("#000000", 200 * a), stroke=16))
        cv.drawString(l, -w / 2, yy, f, P(hexc(col, 255 * a)))
    cv.restore()

def draw_boxes(cv, fx, b, t, alpha):
    tt = fx_clock(fx, b, t)
    if tt < 0: return
    n = int(fx["n"]); y = fx.get("y", 360); bw = min(84, 900 / n - 10); gap = 10
    x0 = CX - (n * bw + (n - 1) * gap) / 2
    fill = clamp(tt / max(0.6, fx.get("dur", 1.4))) * n
    a = alpha * clamp(tt / 0.2)
    if fx.get("label"):
        lab = fx["label"]; f = font("k", 64); w = f.measureText(lab)
        rr = skia.RRect.MakeRectXY(skia.Rect(CX - w / 2 - 22, y - 120, CX + w / 2 + 22, y - 40), 12, 12)
        cv.drawRRect(rr, P(hexc(KEY, 255 * a)))
        cv.drawString(lab, CX - w / 2, y - 57, f, P(hexc("#0b1020", 255 * a)))
    rr = skia.RRect.MakeRectXY(skia.Rect(x0 - 14, y - 12, x0 + n * (bw + gap) - gap + 14, y + bw + 12), 16, 16)
    cv.drawRRect(rr, P(hexc("#0b1020", 200 * a)))
    f = font("b", int(bw * 0.5))
    for i in range(n):
        x = x0 + i * (bw + gap); on = clamp(fill - i)
        cv.drawRect(skia.Rect(x, y, x + bw, y + bw), P(hexc("#2b3550", 255 * a)))
        if on > 0:
            h = bw * ease(on)
            cv.drawRect(skia.Rect(x, y + bw - h, x + bw, y + bw), P(hexc("#f2a516", 255 * a)))
        s = str(i + 1); w = f.measureText(s)
        cv.drawString(s, x + (bw - w) / 2, y + bw * 0.68, f, P(hexc("#0b1020" if on > 0.5 else "#ffffff", 255 * a)))

def draw_extrude(cv, fx, b, t, alpha):
    """A country as a thick 3D slab on a blueprint grid (covers the map while shown)."""
    tt = fx_clock(fx, b, t)
    if tt < 0: return
    a = alpha * clamp(tt / 0.3)
    cv.drawRect(skia.Rect(0, 0, W, H), P(hexc("#0b3d91", 235 * a)))
    for i in range(0, W, 54): cv.drawLine(i, 0, i, H, P(hexc("#ffffff", 26 * a), stroke=1.5))
    for j in range(0, H, 54): cv.drawLine(0, j, W, j, P(hexc("#ffffff", 26 * a), stroke=1.5))
    geo = world()["countries"][fx["country"]]
    rings = [np.degrees(ll) for ll, _, _ in geo.items]
    big = max(rings, key=len) if fx.get("main_only", True) else None
    use = [big] if big is not None else rings
    allp = np.concatenate(use)
    lon0, lat0 = allp[:, 0].mean(), allp[:, 1].mean(); cl = math.cos(math.radians(lat0))
    xs = (allp[:, 0] - lon0) * cl; ys = -(allp[:, 1] - lat0)
    sc = min(fx.get("w", 820) / (xs.max() - xs.min() + 1e-9), fx.get("h", 560) / (ys.max() - ys.min() + 1e-9))
    cy = fx.get("y", 760); rot = 0.35 * math.sin(tt * 0.8)
    def path(dy):
        p = skia.Path()
        for r in use:
            X = CX + (r[:, 0] - lon0) * cl * sc; Y = cy + (-(r[:, 1] - lat0)) * sc * 0.82 + dy
            p.moveTo(X[0], Y[0])
            for xx, yy in zip(X[1:], Y[1:]): p.lineTo(xx, yy)
            p.close()
        return p
    k = back_out(tt / 0.6); depth = int(26 * k)
    cv.save(); cv.translate(CX, cy); cv.rotate(rot); cv.translate(-CX, -cy)
    cv.drawPath(path(depth + 18), P(hexc("#000000", 110 * a), blur=18))
    for d in range(depth, 0, -2): cv.drawPath(path(d), P(hexc("#9aa4b5", 255 * a)))
    cv.drawPath(path(0), P(hexc("#f4f6fb", 255 * a)))
    cv.drawPath(path(0), P(hexc("#ffffff", 255 * a), stroke=3))
    cv.restore()
    if fx.get("label"):
        outlined(cv, fx["label"], CX, cy + 380, 92, "#ffffff", a, kind="k", stroke=14)

# ---------------------------------------------------------------- captions
def layout(s, f, maxw):
    toks, hl = [], False
    for word in s.split(" "):
        segs = []
        for j, part in enumerate(word.split("*")):
            if j: hl = not hl
            if part: segs.append((part, hl))
        if segs: toks.append(segs)
    lines, cur, cw = [], [], 0.0
    sp = f.measureText(" ")
    for segs in toks:
        ww = sum(f.measureText(p) for p, _ in segs)
        if cur and cw + sp + ww > maxw: lines.append((cur, cw)); cur, cw = [], 0.0
        cw = cw + (sp if cur else 0) + ww; cur.append((segs, ww))
    if cur: lines.append((cur, cw))
    return lines, sp

def draw_caption(cv, text, t, a, b, top=False, speak=None, style="plain"):
    k = win(t, a, a + 0.16); out = win(t, b - 0.08, b)
    alpha = k * (1 - out)
    if alpha <= 0.01: return
    sc = 0.86 + 0.14 * (1 - (1 - k) ** 3)
    size = 70 if top else (86 if style == "plain" else 64)
    f = font("k" if style == "plain" else "b", size)
    lines, sp = layout(text, f, 920)
    lh = size * 1.25
    yc = 300 if top else 1180   # above YouTube's title/channel overlay
    y0 = yc - (len(lines) - 1) * lh / 2
    boxw = max(cw for _, cw in lines) + 72; boxh = len(lines) * lh + 42
    # which word is being spoken (spread by length across the chunk)
    allw = [ww for words, _ in lines for _, ww in words]
    cur = -1
    if speak and not top:
        if isinstance(speak, tuple):   # legacy (start, end) span: spread by width
            s0, s1 = speak; tot = sum(allw) or 1; acc = 0
            for i, ww in enumerate(allw):
                acc += ww
                if t < s0 + (s1 - s0) * acc / tot: cur = i; break
            else: cur = len(allw) - 1
        else:   # real per-word start times; highlight a hair early so it never trails the voice
            for i, st in enumerate(speak[:len(allw)]):
                if t >= st - 0.07: cur = i
    cv.save(); cv.translate(CX, yc); cv.scale(sc, sc); cv.translate(-CX, -yc)
    rr = skia.RRect.MakeRectXY(skia.Rect(CX - boxw / 2, y0 - size * 0.98, CX + boxw / 2, y0 - size * 0.98 + boxh), 30, 30)
    plain = style == "plain"   # subtitle look: no box, heavy outline, current word turns yellow
    if not plain: cv.drawRRect(rr, P(hexc("#050a18", 150 * alpha)))
    wi = 0
    for i, (words, cw) in enumerate(lines):
        x = CX - cw / 2; y = y0 + i * lh
        for segs, ww in words:
            if wi == cur and not plain:
                hr = skia.RRect.MakeRectXY(skia.Rect(x - 10, y - size * 0.82, x + ww + 10, y + size * 0.22), 12, 12)
                cv.drawRRect(hr, P(hexc("#e63946", 235 * alpha)))
            for w, h, in segs:
                cv.drawString(w, x, y, f, P(hexc("#000000", (235 if plain else 200) * alpha), stroke=14 if plain else 8))
                if plain: col = KEY if (wi == cur or h) else "#ffffff"
                else: col = "#ffffff" if wi == cur else (KEY if h else "#ffffff")
                cv.drawString(w, x, y, f, P(hexc(col, 255 * alpha)))
                x += f.measureText(w)
            x += sp; wi += 1
    cv.restore()

def draw_head(cv, lines, t, since):
    """Top headline: small white line + big yellow number; pops when it changes."""
    lines = [lines] if isinstance(lines, str) else lines
    el = t - since
    k = clamp(el / 0.12); pop = 1 + 0.18 * math.exp(-el * 9) * (1 if el > 0.05 else 0)
    y = 290
    for i, line in enumerate(lines):
        segs = [(w, j % 2 == 1) for j, w in enumerate(re.split(r"\*", line))]
        segs = [x for x in segs if x[0]]
        size = 64 if (i == 0 and len(lines) > 1) else 132
        if i > 0: y += size * 0.95
        f = font("k", size); tw = sum(f.measureText(w) for w, _ in segs)
        if tw > 860: size = int(size * 860 / tw); f = font("k", size); tw = sum(f.measureText(w) for w, _ in segs)
        cv.save(); cv.translate(CX, y); cv.scale(pop, pop); cv.translate(-CX, -y)
        x = CX - tw / 2
        for w, hi in segs:
            cv.drawString(w, x + 5, y + 7, f, P(hexc("#000000", 150 * k), blur=6))
            cv.drawString(w, x, y, f, P(hexc("#000000", 255 * k), stroke=20 if size > 90 else 12))
            cv.drawString(w, x, y, f, P(hexc(KEY if hi else "#ffffff", 255 * k)))
            x += f.measureText(w)
        cv.restore()
        y += 14
    return

HOOK_STYLE = "sticker"   # "sticker": white + red label boxes (claim-style hook); "text": outlined yellow/white text
def draw_hook(cv, hook, t, end):
    """Big thumbnail-style hook at the top of the first beat (visible from frame 0)."""
    out = win(t, end - 0.25, end)
    alpha = 1 - out
    if alpha <= 0.01: return
    pop = 1.0 if t < 0.05 else 1 + 0.06 * math.exp(-t * 5) * math.sin(t * 18)
    lines = [hook] if isinstance(hook, str) else hook
    if HOOK_STYLE == "sticker":
        y = 300
        for i, line in enumerate(lines):
            txt = line.replace("*", "")
            size = 104 if i == 0 else 112
            f = font("k", size); tw = f.measureText(txt)
            if tw > 900: size = int(size * 900 / tw); f = font("k", size); tw = f.measureText(txt)
            bg, fg = ("#ffffff", "#111111") if i == 0 else ("#e63946", "#ffffff")
            pi = 1 + 0.08 * math.exp(-max(0, t - 0.08 * i) * 6) * math.sin(max(0, t - 0.08 * i) * 16)
            cv.save(); cv.translate(CX, y); cv.scale(pi, pi); cv.rotate(-3.0); cv.translate(-CX, -y)
            padx, h = 30, size * 1.22
            r = skia.Rect(CX - tw / 2 - padx, y - h * 0.80, CX + tw / 2 + padx, y + h * 0.20)
            cv.drawRect(r.makeOffset(8, 10), P(hexc("#000000", 120 * alpha), blur=8))
            cv.drawRect(r, P(hexc(bg, 255 * alpha)))
            cv.drawString(txt, CX - tw / 2, y - h * 0.12, f, P(hexc(fg, 255 * alpha)))
            cv.restore()
            y += h + 2
        return
    y = 330   # below YouTube's top bar (back arrow, search) on phones
    for i, line in enumerate(lines):
        segs = [(w, i % 2 == 1) for i, w in enumerate(re.split(r"\*", line))]
        segs = [x for x in segs if x[0]]
        size = 132 if i == 0 else 116
        f = font("k", size)
        tw = sum(f.measureText(w) for w, _ in segs)
        if tw > 840: size = int(size * 840 / tw); f = font("k", size); tw = sum(f.measureText(w) for w, _ in segs)
        cv.save(); cv.translate(CX, y); cv.scale(pop, pop); cv.rotate(-2.0); cv.translate(-CX, -y)
        x = CX - tw / 2
        for w, hi in segs:
            cv.drawString(w, x + 6, y + 8, f, P(hexc("#000000", 150 * alpha), blur=6))
            cv.drawString(w, x, y, f, P(hexc("#000000", 255 * alpha), stroke=22))
            cv.drawString(w, x, y, f, P(hexc(KEY if hi else "#ffffff", 255 * alpha)))
            x += f.measureText(w)
        cv.restore()
        y += size * 1.02
    return

def draw_countdown(cv, b, t):
    n = int(b["countdown"]); el = t - b["voice_start"]
    if el < 0 or el >= n + 0.3: return
    num = max(1, n - int(el)); ph = el - int(el)
    a = min(1.0, (b["end"] - t) / 0.25) if t > b["end"] - 0.25 else 1.0
    cv.drawRect(skia.Rect(0, 0, W, H), P(hexc("#020610", 110 * a)))
    cx, cy = CX, 880
    ring = skia.Path(); ring.addArc(skia.Rect(cx - 170, cy - 170, cx + 170, cy + 170), -90, 360 * (1 - ph))
    cv.drawCircle(cx, cy, 170, P(hexc("#ffffff", 40 * a), stroke=14))
    cv.drawPath(ring, P(hexc(KEY, 255 * a), stroke=14))
    pop = 1.0 + 0.35 * (1 - ease(ph / 0.25)) if ph < 0.25 else 1.0
    f = font("b", 230); s_ = str(num); w = f.measureText(s_)
    cv.save(); cv.translate(cx, cy); cv.scale(pop, pop)
    cv.drawString(s_, -w / 2, 80, f, P(hexc("#000000", 160 * a), stroke=14))
    cv.drawString(s_, -w / 2, 80, f, P(hexc("#ffffff", 255 * a)))
    cv.restore()
    if b.get("text"):
        outlined(cv, strip_marks(b["text"]), CX, cy + 290, 56, "#ffffff", a)

def draw_hud(cv, cam, ep, beat, t):
    al = 0.82
    lat, lon = math.degrees(cam.p0), (math.degrees(cam.l0) + 540) % 360 - 180
    alt = 6371 * 1.6 * 470 / max(1.0, cam.R)
    f1, f2 = font("m", 30), font("b", 30)
    right = f"{abs(lat):.2f}° {'K' if lat >= 0 else 'G'}  {abs(lon):.2f}° {'D' if lon >= 0 else 'B'}"
    r2 = f"İRTİFA {fmt_num(alt)} KM"
    # coordinates/altitude removed: clutter, and YouTube's own buttons cover that corner
    tag = (beat.get("hud") if beat else None) or ep.get("hud")
    if tag:
        cv.drawRect(skia.Rect(40, 64, 46, 98), P(hexc("#e63946", 255 * al)))
        cv.drawString(tag.upper(), 60, 92, f2, P(hexc("#ffffff", 230 * al)))

# ---------------------------------------------------------------- 2.5D tilt
TILTED_FX = {"draw", "route", "river", "overlay", "lake", "measure", "meridian", "arrow", "waves", "mountains", "bands", "bracket", "focus", "rain"}

def tilt_amount(R, ep):
    """Perspective strength: 0 for whole-globe views, full once the map fills the frame."""
    base = float(ep.get("tilt", 0.13))
    x = clamp((R - 900) / 900.0)
    return base * x * x * (3 - 2 * x)

def tilt_matrix(k):
    """Looks at the map from a low angle: far (top) edge narrower, near (bottom) edge wider."""
    m = skia.Matrix()
    src = [skia.Point(0, 0), skia.Point(W, 0), skia.Point(W, H), skia.Point(0, H)]
    f = k / 0.13; et, eb = 0.04 * f, 0.62 * f     # top edge a bit wider than the screen, bottom much wider: no empty corners
    dst = [skia.Point(-W * et / 2, 0), skia.Point(W * (1 + et / 2), 0),
           skia.Point(W * (1 + eb / 2), H), skia.Point(-W * eb / 2, H)]
    m.setPolyToPoly(src, dst)
    return m

class TiltCam:
    """Wraps a Cam so screen positions (labels, pins, flags) land on the tilted map while text stays upright."""
    def __init__(self, cam, M, dy=0.0):
        self.__dict__.update(cam.__dict__); self._cam, self._M, self._dy = cam, M, dy
    def proj(self, ll):
        xy, vis = self._cam.proj(ll)
        pts = self._M.mapPoints([skia.Point(float(a), float(b) + self._dy) for a, b in xy])
        return np.array([[p.x(), p.y()] for p in pts], np.float64).reshape(-1, 2), vis
    def pt(self, lon, lat):
        p, _ = self.proj(np.radians(np.array([[lon, lat]], dtype=float))); return float(p[0, 0]), float(p[0, 1])
    def __getattr__(self, n): return getattr(self._cam, n)

# ---------------------------------------------------------------- frame
class Scene:
    def __init__(self, ep, beats, total):
        self.ep, self.beats, self.total = ep, beats, total
        self.caps = []
        for b in beats:
            if b.get("countdown"): continue
            ch = caption_chunks(b)
            for (a, e, s, ws) in ch:
                self.caps.append((a, e, s, bool(b.get("title")), ws))
        ep["_punch"] = [a for (a, e, s, top, ws) in self.caps if not any(abs(a - b["start"]) < 0.3 for b in beats)]
        # highlight keys
        self.hl_keys = sorted({(a3, col) for b in beats for a3, col in b.get("hl", {}).items()},
                              key=lambda k: (2 if k[0].startswith("ILCE-") else 1 if k[0].startswith("TR-") else 0, k))   # provinces/districts on top
        self.lbl_keys = sorted({tuple(l[:4]) for b in beats for l in b.get("labels", [])}, key=str)

    def first_seen(self, a3, col):
        prev = False; st = 0.0
        for b in self.beats:
            has = b.get("hl", {}).get(a3) == col
            if has and not prev: st = b["start"]
            if b["start"] > getattr(self, "_t", 1e9): break
            prev = has
        return st

    @staticmethod
    def fx_key(fx):
        if fx["type"] == "region": return ("region", fx["country"], json.dumps(fx["bbox"]))
        if fx["type"] == "badge": return ("badge",)
        return fx.get("key") or json.dumps(fx, sort_keys=True)

    def active_fx(self, t, only=None, skip=()):
        bt = self.beats
        keys = {}
        for i, b in enumerate(bt):
            for fx in b.get("fx", []):
                if (only and fx["type"] not in only) or fx["type"] in skip: continue
                keys.setdefault(self.fx_key(fx), []).append(i)
        for key, idx in keys.items():
            al = presence(bt, lambda i: i in idx, t)
            if al <= 0: continue
            cur = [i for i in idx if bt[i]["start"] <= t] or idx[:1]
            b = bt[cur[-1]]
            fx = next(f for f in b.get("fx", []) if self.fx_key(f) == key)
            if fx["type"] == "overlay":   # same overlay over consecutive beats: animate in once, then stay put
                k0 = cur[-1]
                while k0 - 1 in idx: k0 -= 1
                fx = dict(fx, _t0=bt[k0]["start"], _dur=max(0.01, bt[k0]["end"] - bt[k0]["start"]))
            yield key, al, b, fx

    def frame(self, t):
        surf = skia.Surface(W, H); out = surf.getCanvas()
        sh = skia.GradientShader.MakeRadial(skia.Point(CX, 820), 1300, [hexc(BG1), hexc(BG2)])
        out.drawRect(skia.Rect(0, 0, W, H), skia.Paint(Shader=sh))
        self._t = t
        cam = cam_at(self.beats, t, self.ep)
        tk = tilt_amount(cam.R, self.ep)
        if tk > 0.002:   # map geometry goes to its own layer and is drawn in perspective
            # the perspective enlarges the middle of the frame ~1.3x: render the map that much wider to keep the framing
            cam = Cam(math.degrees(cam.l0), math.degrees(cam.p0), cam.R / (1 + 2.3 * tk))
            M = tilt_matrix(tk); inv = skia.Matrix(); M.invert(inv)
            tdy = inv.mapXY(CX, CY).y() - CY            # draw the map lower so its centre lands back on CY after tilting
            globals()["CY"] = CY + tdy
            msurf = skia.Surface(W, H); cv = msurf.getCanvas()
            cv.drawRect(skia.Rect(0, 0, W, H), skia.Paint(Shader=sh))
        else:
            msurf, cv = None, out
        wd = world()
        cv.drawCircle(CX, CY, cam.R + 14, P(hexc("#4a90ff", 150), blur=46))
        for _k, fal, fb, ffx in self.active_fx(t, only=("flood",)):
            fu = win(t, fb["start"], fb["end"])
            lvl = lerp(ffx.get("from", 0), ffx.get("to", 0), ease(win(fu, ffx.get("t0", 0), ffx.get("t1", 1))))
            cam.flood = (lvl, fal); self._flood = lvl
        sat = texture() is not False and self.ep.get("style", "satellite") == "satellite"
        if sat:
            img = skia.Image.fromarray(globe_image(cam), colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kPremul_AlphaType)
            cv.drawImage(img, 0, 0)
        else:
            cv.drawCircle(CX, CY, cam.R, P(hexc(OCEAN)))
        cv.save()
        clip = skia.Path(); clip.addCircle(CX, CY, cam.R); cv.clipPath(clip, doAntiAlias=True)
        gp = make_path(cam, wd["grat"])
        if gp: cv.drawPath(gp, P(hexc("#9fc0ff", 28 if sat else 45), stroke=1.2))
        land = skia.Path()
        for geo in wd["countries"].values():
            p = make_path(cam, geo)
            if p is not None: land.addPath(p)
        if sat:
            # 1:50m borders drift by hundreds of metres: fade them out on very close shots
            bal = 70 * clamp(1 - (cam.R - 25000) / 35000, 0, 1)
            if bal > 1: cv.drawPath(land, P(hexc("#ffffff", bal), stroke=1.3))
        else:
            cv.drawPath(land, P(hexc(LAND)))
            cv.drawPath(land, P(hexc(BORDER), stroke=1.6))
        # highlights
        bt = self.beats
        for a3, col in self.hl_keys:
            al = presence(bt, lambda i: bt[i].get("hl", {}).get(a3) == col, t)
            for b in bt:   # "hl_words": {"TR-41": 0} -> this region lights up exactly when word 0 of the beat is spoken
                if b["start"] <= t < b["end"] and a3 in b.get("hl_words", {}):
                    tw = word_time(b, b["hl_words"][a3])
                    al *= ease(win(t, tw - 0.05, tw + 0.2))
            if al > 0:
                pulse = 0
                if any(f.get("type") == "pulse" and f.get("country") == a3 for b in bt if b["start"] <= t < b["end"] for f in b.get("fx", [])):
                    pulse = 0.5 + 0.5 * math.sin(t * 6)
                raised(cv, cam, wd["countries"][a3], col, al, t, self.first_seen(a3, col), pulse,
                       fill=self.ep.get("hl_fill", 0.4) if getattr(cam, "hires", False) else 1.0)   # let sharp imagery show through
        # region floods (inside globe clip)
        for key, al, b, fx in self.active_fx(t, only=("region",)):
            u = (t - b["start"]) / (b["end"] - b["start"])
            k = ease(win(u, fx.get("t0", 0.35), fx.get("t1", 0.7)))
            g = region_geo(fx["country"], fx["bbox"])
            fill_geo(cv, cam, g, fx["from"], al * (1 - k), border="#ffffff")
            if fx.get("to"): fill_geo(cv, cam, g, fx["to"], al * k)
        cv.restore()
        # effects: map geometry (lines, shapes) is tilted with the map; text-like items stay upright
        for key, al, b, fx in self.active_fx(t, skip=("region", "pulse")):
            if fx["type"] in TILTED_FX: draw_fx(cv, cam, fx, b, t, al)
        if msurf is not None:
            globals()["CY"] = CY - tdy
            out.save(); out.concat(M); out.drawImage(msurf.makeImageSnapshot(), 0, 0); out.restore()
            haze = skia.GradientShader.MakeLinear([skia.Point(0, 0), skia.Point(0, H * 0.42)],
                                                  [hexc("#06131c", int(170 * min(1, tk / 0.13))), hexc("#06131c", 0)])
            out.drawRect(skia.Rect(0, 0, W, H * 0.42), skia.Paint(Shader=haze))
            cam = TiltCam(cam, M, tdy)
        cv = out
        lenses = list(self.active_fx(t, only=("lens",)))
        if lenses:
            snap = surf.makeImageSnapshot()
            for key, al, b, fx in lenses: draw_lens(cv, snap, cam, fx, b, t, al)
        for key, al, b, fx in self.active_fx(t, skip=("region", "pulse")):
            if fx["type"] not in TILTED_FX: draw_fx(cv, cam, fx, b, t, al)
        # labels
        for key in self.lbl_keys:
            al = presence(bt, lambda i: key in {tuple(l[:4]) for l in bt[i].get("labels", [])}, t)
            if al > 0:
                txt, lon, lat, col = key
                q = cam.pt(lon, lat); pill(cv, txt, q[0], q[1], col, al, 42)
        vg = skia.GradientShader.MakeRadial(skia.Point(CX, CY), 1250, [hexc("#000000", 0), hexc("#000000", 0), hexc("#000000", 150)], [0, 0.6, 1.0])
        cv.drawRect(skia.Rect(0, 0, W, H), skia.Paint(Shader=vg))
        cur_b = next((b for b in self.beats if b["start"] <= t < b["end"]), self.beats[-1])
        if self.ep.get("show_hud"): draw_hud(cv, cam, self.ep, cur_b, t)   # hidden under YouTube's top bar anyway
        if getattr(cam, "hires", False):
            outlined(cv, "Uydu: Sentinel-2 cloudless – s2maps.eu, EOX (Copernicus 2016)", 24, H - 24, 19, "#ffffff", 0.55, kind="m", align="l", stroke=4)
        for b in self.beats:
            if b.get("countdown") and b["start"] <= t < b["end"]: draw_countdown(cv, b, t)
        draw_clouds(cv, self.beats, t)
        if getattr(cam, "flood", None) and abs(cam.flood[0]) > 0.5:
            outlined(cv, f"DENİZ {'+' if cam.flood[0] > 0 else '-'}{int(round(abs(cam.flood[0])))} M", CX, 1440, 74, KEY, cam.flood[1], kind="b", align="c", stroke=12)
        if self.ep.get("hook"): draw_hook(cv, self.ep["hook"], t, self.beats[0]["end"])
        # persistent headline ("head": ["HARİTADA", "*2,7 TÜRKİYE*"]) that stays on screen and changes with the story
        hd, since = None, 0.0
        for i, b in enumerate(self.beats):
            if b["start"] > t: break
            at = b["start"] + b.get("head_t0", 0.0) * (b["end"] - b["start"])   # e.g. reveal the answer number a bit later
            if "head" in b and t >= at: hd, since = b["head"], at
            if "head" in b and t >= at and b.get("head_n"):   # counting number: "{n}" in the headline runs from -> to
                n0, n1 = b["head_n"][:2]; v = lerp(n0, n1, ease(win(t, at, min(b["end"] - 0.3, at + 1.8))))
                nv = str(int(round(v))) if b.get("head_year") else fmt_num(v, b.get("head_dec", 0))   # years: no thousands dot
                hd = [l.replace("{n}", nv) for l in hd]; since = at
        if hd and not (self.ep.get("hook") and t < self.beats[0]["end"]):
            draw_head(cv, hd, t, since)
        lb = self.beats[-1]
        if self.ep.get("follow_text", True) and t >= lb["start"] + 0.35 * (lb["end"] - lb["start"]):
            el = t - (lb["start"] + 0.35 * (lb["end"] - lb["start"]))
            sc = back_out(min(1.0, el / 0.3)) * (1 + 0.03 * math.sin(el * 7))
            fy = 640; f = font("k", 132); tw = f.measureText("TAKİP ET!")
            cv.save(); cv.translate(CX, fy); cv.scale(sc, sc); cv.rotate(-3); cv.translate(-CX, -fy)
            cv.drawString("TAKİP ET!", CX - tw / 2 + 6, fy + 8, f, P(hexc("#000000", 150), blur=6))
            cv.drawString("TAKİP ET!", CX - tw / 2, fy, f, P(hexc("#000000", 255), stroke=22))
            cv.drawString("TAKİP ET!", CX - tw / 2, fy, f, P(hexc(KEY, 255)))
            cv.restore()
        # captions
        for (a, e, s, top, spk) in self.caps:
            if a - 0.01 <= t < e: draw_caption(cv, s, t, a, e, top and not self.ep.get("hook"), spk)
        cv.drawRect(skia.Rect(0, 0, W * t / self.total, 10), P(hexc(KEY, 230)))
        if not self.ep.get("loop", True):   # looping videos end on the opening shot instead of fading to black
            fa = 1 - win(t, self.total - 0.5, self.total)
            if fa < 1: cv.drawRect(skia.Rect(0, 0, W, H), P(hexc("#000000", 255 * (1 - fa))))
        return surf.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)

    def frame_mb(self, t):
        """Adds motion blur on fast camera moves by averaging sub-frames."""
        c0, c1 = cam_at(self.beats, t, self.ep), cam_at(self.beats, t + 1.0 / FPS, self.ep)
        ang = math.acos(clamp(float(c0.cvec @ c1.cvec), -1, 1))
        speed = ang * c0.R + abs(math.log(c1.R / c0.R)) * 900
        if speed < 14: return self.frame(t)
        acc = None; n = 3
        for i in range(n):
            f = self.frame(t + (i - (n - 1) / 2) / (FPS * n)).astype(np.uint16)
            acc = f if acc is None else acc + f
        return (acc // n).astype(np.uint8)

# ---------------------------------------------------------------- audio mix
def music(total, seed=1):
    n = int(total * SR); t = np.arange(n) / SR
    out = np.zeros(n, np.float32)
    chords = [[220, 261.6, 329.6], [174.6, 220, 261.6], [196, 246.9, 293.7], [164.8, 196, 246.9]]
    seg = 5.5; i = 0; s = 0.0
    while s < total:
        a, b = int(s * SR), int(min(n, (s + seg + 1.2) * SR))
        tt = t[a:b] - t[a]
        env = np.minimum(1, tt / 1.4) * np.minimum(1, (tt[-1] - tt) / 1.4)
        ch = chords[i % 4]
        for f in ch:
            for d in (-0.7, 0.7):
                out[a:b] += 0.02 * env * np.sin(2 * np.pi * (f + d) * tt)
        out[a:b] += 0.025 * env * np.sin(2 * np.pi * ch[0] / 2 * tt)
        # soft pluck arpeggio
        for j, f in enumerate(ch + [ch[1] * 2]):
            st = int((s + j * seg / 4) * SR)
            if st >= n: continue
            m = min(int(1.2 * SR), n - st); kk = np.arange(m) / SR
            out[st:st + m] += 0.03 * np.sin(2 * np.pi * f * 2 * kk) * np.exp(-kk * 4)
        s += seg; i += 1
    return out

def impact(buf, amp=0.22):
    """Short low 'boom' + airy hiss at the very start."""
    m = min(int(0.5 * SR), len(buf)); k = np.arange(m) / SR
    f = 110 * np.exp(-k * 6) + 45
    boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-k * 7)
    hiss = np.random.default_rng(7).normal(0, 1, m) * np.exp(-k * 22) * 0.25
    buf[:m] += (amp * (boom + hiss)).astype(np.float32)

def pop(buf, at, amp=0.16):
    a = int(at * SR); m = min(int(0.09 * SR), len(buf) - a)
    if m <= 0 or amp <= 0: return
    k = np.arange(m) / SR
    f = 950 * np.exp(-k * 18) + 320                       # quick downward chirp
    ph = 2 * np.pi * np.cumsum(f) / SR
    buf[a:a + m] += (amp * np.sin(ph) * np.exp(-k * 38)).astype(np.float32)

def whoosh(buf, at, dur=1.2, amp=0.035, seed=0):
    """Soft airy swish for camera moves: low-passed noise with a gentle rise and fall (no hard hiss)."""
    rng = np.random.default_rng(seed)
    a = int(at * SR); m = min(int(dur * SR), len(buf) - a)
    if m <= 0: return
    x = rng.standard_normal(m).astype(np.float32); k = np.linspace(0, 1, m)
    lo = np.convolve(x, np.ones(140) / 140, "same"); mid = np.convolve(x, np.ones(45) / 45, "same")
    y = (lo * 2.2 * (1 - np.sin(np.pi * k)) + mid * 0.45 * np.sin(np.pi * k)) / 1.6   # less hiss in the middle
    env = np.sin(np.pi * k) ** 3
    buf[a:a + m] += amp * 6 * y * env

def mix(beats, voice_track, total, path):
    n = int(total * SR) + SR
    voice = np.zeros(n, np.float32)
    voice[:min(n, len(voice_track))] = voice_track[:n]
    mus = music(n / SR)[:n]
    if len(mus) < n: mus = np.pad(mus, (0, n - len(mus)))   # float rounding can leave music one sample short
    env = np.convolve((np.abs(voice) > 0.01).astype(np.float32), np.ones(SR // 5) / (SR // 5), "same")
    duck = 1 - 0.55 * np.clip(env * 3, 0, 1)
    # contrast: music drops out for ~0.6 s right before the reveal that follows a countdown, so the answer hits harder
    for i, b in enumerate(beats[1:], 1):
        if beats[i - 1].get("countdown") or b.get("reveal"):
            a0, a1 = int(max(0, b["voice_start"] - 0.5) * SR), int((b["voice_start"] + 0.15) * SR)
            r = int(0.08 * SR); g = np.ones(n, np.float32); g[a0:a1] = 0
            g[max(0, a0 - r):a0] = np.linspace(1, 0, a0 - max(0, a0 - r)); g[a1:a1 + r] = np.linspace(0, 1, len(g[a1:a1 + r]))
            duck = duck * g
    fx = np.zeros(n, np.float32)
    impact(fx)   # hit on frame 0 together with the opening push-in
    for i, b in enumerate(beats):
        if i and "cam" in b: whoosh(fx, max(0, b["start"] - 0.25), seed=i)
        if b.get("countdown"):
            for k in range(int(b["countdown"])):
                a0 = int((b["voice_start"] + k) * SR); m = int(0.09 * SR); kk = np.arange(m) / SR
                fx[a0:a0 + m] += (0.22 * np.sin(2 * np.pi * 1250 * kk) * np.exp(-kk * 55)).astype(np.float32)[: max(0, n - a0)]
    # soft "pop" when labels, badges, stamps and icons appear (keeps the ear engaged; max one per 0.35 s)
    last = -1.0
    pops = sorted(b["start"] + (f.get("t0", 0.3 if f.get("spoiler") else 0.0)) * (b["end"] - b["start"]) + (0.3 if f.get("type") == "pin" else 0.0)
                  for b in beats for f in b.get("fx", []) if f.get("type") in ("badge", "stamp", "callout", "icon", "place", "flag", "pin", "sticker"))
    for at in pops:
        if at - last < 0.35: continue
        last = at; pop(fx, at + 0.03, amp=0.16 if at > 0.5 else 0.0)
    out = voice * 1.0 + mus * duck * 0.9 + fx
    tt = np.arange(n) / SR
    out *= np.minimum(1, np.minimum(tt / 0.3, np.clip((total - tt) / 0.25, 0, 1)))   # short tail: the video loops
    out = out[: int(total * SR)]
    out = out / max(1e-6, np.abs(out).max()) * 0.89
    pcm = (np.stack([out, out], 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())

# ---------------------------------------------------------------- render
_SCENE = None
def _render_chunk(args):
    idx, f0, f1, out = args
    tmp, fin = f"{out}.tmp.mp4", out
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}",
                          "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                          "-pix_fmt", "yuv420p", tmp], stdin=subprocess.PIPE)
    for fr in range(f0, f1): p.stdin.write(_SCENE.frame_mb(fr / FPS).tobytes())
    p.stdin.close()
    if p.wait() != 0: raise RuntimeError("ffmpeg chunk failed")
    os.replace(tmp, fin)
    return fin

def cta_next(ep, path):
    """Closing line gives a reason to follow, decided at render time from the real queue (so it is never stale):
    'Gerçek Boyut' episodes name the next country of the series; others promise a daily map secret."""
    # Dec 2026 retention data: viewers swipe away during a long outro, so the extra "every day a new map secret" line is
    # off by default; the closing beat stays one short question + "takip et" (opt in with "cta_next": true)
    if not ep.get("cta_next") or not ep.get("beats"): return
    last = ep["beats"][-1]
    txt = strip_marks(last.get("say") or last["text"])
    if "takip" not in txt: return
    q = re.split(r"\s*Yorumlara yaz", txt)[0].strip()
    if not q or q == txt: return
    nxt = None
    if "gercek-boyut" in ep["id"]:
        d = os.path.dirname(os.path.abspath(path)); done = set()
        dp = os.path.join(ROOT, "done.txt")
        if os.path.exists(dp): done = {l.strip() for l in open(dp, encoding="utf-8") if l.strip()}
        for f in sorted(os.listdir(d)):
            eid = f[:-5]
            if f.endswith(".json") and "gercek-boyut" in eid and eid > ep["id"] and eid not in done:
                try: nxt = json.load(open(os.path.join(d, f), encoding="utf-8"))["title"].split(" kaç")[0].strip()
                except Exception: nxt = None
                break
    if nxt:
        last["say"] = f"{q} Yorumlara yaz! Sıradaki ülke {nxt}, kaçırmamak için takip et!"
        last["text"] = f"{q} *Yorumlara yaz!* Sıradaki ülke *{nxt}*, takip et!"
        last["head"] = ["SIRADAKİ ÜLKE", "*" + nxt.replace("i", "İ").replace("ı", "I").upper() + "*"]; last["head_t0"] = 0.4
    else:
        last["say"] = f"{q} Yorumlara yaz! Her gün yeni bir harita sırrı için takip et!"
        last["text"] = f"{q} *Yorumlara yaz!* Her gün yeni harita sırrı için *takip et!*"

def make_loop(ep):
    """Seamless loop: the closing beat flies back to the opening shot (same camera + highlights), so the last frame
    flows into the first and replays count as extra watch time."""
    if not ep.get("loop", True) or len(ep["beats"]) < 3: return
    b0, last = ep["beats"][0], ep["beats"][-1]
    c = list(ep.get("start_cam") or b0["cam"]); last["cam"] = [c[0], c[1], c[2] * 0.84]; last.pop("drift", None)   # = frame 0 (see _opening)
    if b0.get("hl"): last["hl"] = dict(b0["hl"])
    last.setdefault("head", [])   # back on the opening shot: drop the story headline
    last["fx"] = [f for f in last.get("fx", []) if f.get("type") in ("draw", "route", "river", "lake")]
    last["fx"] += [dict(f, t0=0, t1=0) if f.get("type") in ("draw", "route") else f for f in b0.get("fx", [])
                   if f.get("type") in ("draw", "route", "river", "lake", "overlay", "eyes")]

def main():
    global _SCENE
    ap = argparse.ArgumentParser()
    ap.add_argument("episode"); ap.add_argument("--out", default="out")
    ap.add_argument("--fake-tts", action="store_true"); ap.add_argument("--preview")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    a = ap.parse_args()
    ep = json.load(open(a.episode, encoding="utf-8"))
    make_loop(ep)
    cta_next(ep, a.episode)
    os.makedirs(a.out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="hs_")
    world()
    voice = make_voice(ep, work, a.fake_tts)
    beats, total, vtrack = build_timeline(ep, voice)
    _SCENE = Scene(ep, beats, total)
    eid = ep["id"]
    if a.preview:
        from PIL import Image
        ts = [float(x) for x in a.preview.split(",")]
        ims = [Image.fromarray(_SCENE.frame(min(total - 0.01, x))).convert("RGB").resize((360, 640)) for x in ts]
        sheet = Image.new("RGB", (360 * len(ims), 640))
        for i, im in enumerate(ims): sheet.paste(im, (360 * i, 0))
        sheet.save(os.path.join(a.out, f"{eid}_preview.jpg"), quality=88)
        print("beats:", [(round(b["start"], 2), round(b["end"], 2)) for b in beats], "total", round(total, 2))
        return
    wav = os.path.join(work, "mix.wav"); mix(beats, vtrack, total, wav)
    nfr = int(total * FPS)
    step = max(60, nfr // (a.jobs * 2) + 1)
    jobs = [(i, f0, min(nfr, f0 + step), os.path.join(work, f"c{i:03d}.mp4")) for i, f0 in enumerate(range(0, nfr, step))]
    texture(); hires(); world(); dem()   # load once before forking: workers share these pages (copy-on-write)
    with Pool(a.jobs) as pool: parts = pool.map(_render_chunk, jobs)
    lst = os.path.join(work, "list.txt")
    with open(lst, "w") as f:
        for p in parts: f.write(f"file '{p}'\n")
    final = os.path.join(a.out, f"{eid}.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-i", wav,
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest",
                    "-movflags", "+faststart", final], check=True)
    yt = ep.get("youtube", {})
    with open(os.path.join(a.out, f"{eid}.txt"), "w", encoding="utf-8") as f:
        f.write(yt.get("title", ep.get("title", "")) + "\n\n" + yt.get("description", "") + "\n\n" + " ".join(yt.get("tags", [])) + "\n")
    print(final, round(total, 2), "s")

if __name__ == "__main__":
    main()
