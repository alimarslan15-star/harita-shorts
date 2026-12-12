"""Para kanalı prototipi: veri hikâyesi videosu (altın külçeleri + zaman çizgisi grafiği).

Usage: python -m engine.money money/001-asgari-altin.json --out out [--fake-tts] [--preview 1,5,9]
Reuses the map engine's voice, timeline, captions and audio mix.
"""
import argparse, json, math, os, subprocess, tempfile
from multiprocessing import Pool
import numpy as np
import skia
from engine import render as R
from engine.render import W, H, FPS, P, hexc, font, ease, clamp, lerp, KEY

GOLD_HI, GOLD, GOLD_LO = "#ffe08a", "#f2b632", "#a8741a"
BG0, BG1 = "#07101f", "#0d1d36"

def win(t, a, b): return clamp((t - a) / max(1e-6, b - a), 0, 1)

def ingot(cv, x, y, w, h, alpha=1.0, glint=0.0):
    """A gold bar seen slightly from above: top face + front face."""
    top = skia.Path(); d = w * 0.16
    top.addPoly([skia.Point(x + d, y), skia.Point(x + w - d, y), skia.Point(x + w, y + h * 0.42), skia.Point(x, y + h * 0.42)], True)
    front = skia.Path()
    front.addPoly([skia.Point(x, y + h * 0.42), skia.Point(x + w, y + h * 0.42), skia.Point(x + w, y + h), skia.Point(x, y + h)], True)
    cv.drawRect(skia.Rect(x + 4, y + h - 2, x + w + 6, y + h + 10), P(hexc("#000000", 90 * alpha), blur=8))
    sh = skia.GradientShader.MakeLinear([skia.Point(x, y), skia.Point(x + w, y + h)], [hexc(GOLD_HI, 255 * alpha), hexc(GOLD, 255 * alpha)])
    cv.drawPath(top, skia.Paint(Shader=sh, AntiAlias=True))
    sh2 = skia.GradientShader.MakeLinear([skia.Point(x, y + h * .42), skia.Point(x, y + h)], [hexc(GOLD, 255 * alpha), hexc(GOLD_LO, 255 * alpha)])
    cv.drawPath(front, skia.Paint(Shader=sh2, AntiAlias=True))
    cv.drawPath(top, P(hexc("#fff4c8", 120 * alpha), stroke=2))
    if glint > 0:
        gx = x + w * glint
        cv.drawLine(gx - 14, y + h * 0.42, gx + 6, y, P(hexc("#ffffff", 160 * alpha * math.sin(math.pi * glint)), stroke=6))
    f = font("b", int(h * 0.36))
    s = "1 GR"; tw = f.measureText(s)
    cv.drawString(s, x + (w - tw) / 2, y + h * 0.86, f, P(hexc("#6b4a10", 220 * alpha)))


class MoneyScene:
    def __init__(self, ep, beats, total):
        self.ep, self.beats, self.total = ep, beats, total
        self.series = ep["series"]                      # [[x, grams, label], ...]
        self.xmin = min(p[0] for p in self.series); self.xmax = max(p[0] for p in self.series)
        self.vmax = max(p[1] for p in self.series)
        self.caps = []
        for b in beats:
            for (a, e, s) in R.caption_chunks(b):
                s0 = max(a, b["voice_start"]); s1 = min(e, b["voice_start"] + b["voice_len"]) - 0.05
                self.caps.append((a, e, s, False, (s0, max(s0 + 0.2, s1))))
        # background (static) drawn once
        surf = skia.Surface(W, H); c = surf.getCanvas()
        g = skia.GradientShader.MakeLinear([skia.Point(0, 0), skia.Point(0, H)], [hexc(BG1), hexc(BG0)])
        c.drawRect(skia.Rect(0, 0, W, H), skia.Paint(Shader=g))
        for i in range(0, W, 60): c.drawLine(i, 0, i, H, P(hexc("#ffffff", 8), stroke=1))
        for j in range(0, H, 60): c.drawLine(0, j, W, j, P(hexc("#ffffff", 8), stroke=1))
        rg = skia.GradientShader.MakeRadial(skia.Point(W / 2, 760), 700, [hexc(GOLD, 38), hexc(GOLD, 0)])
        c.drawRect(skia.Rect(0, 0, W, H), skia.Paint(Shader=rg))
        self.bg = surf.makeImageSnapshot()

    def state(self, t):
        """Current (x, grams) with a smooth tween from the previous beat's value."""
        shown = [b for b in self.beats if "show" in b]
        cur = None; prev = None
        for b in shown:
            if b["start"] <= t: prev, cur = cur, b
        if cur is None: cur = shown[0]
        k = ease(win(t, cur["start"], cur["start"] + 0.9))
        x0, v0 = (prev["show"] if prev else cur["show"])
        x1, v1 = cur["show"]
        return lerp(x0, x1, k), lerp(v0, v1, k), cur, k

    def chart(self, cv, xnow, t):
        L, Rr, T, B = 110, W - 90, 1150, 1365
        sx = lambda x: L + (x - self.xmin) / (self.xmax - self.xmin) * (Rr - L)
        sy = lambda v: B - v / (self.vmax * 1.15) * (B - T)
        cv.drawLine(L, B, Rr, B, P(hexc("#ffffff", 90), stroke=2))
        f = font("m", 26)
        for yr in (2005, 2010, 2015, 2020, 2025):
            x = sx(yr); cv.drawLine(x, B, x, B + 10, P(hexc("#ffffff", 120), stroke=2))
            tw = f.measureText(str(yr)); cv.drawString(str(yr), x - tw / 2, B + 42, f, P(hexc("#ffffff", 150)))
        pts = [(sx(x), sy(v)) for x, v, *_ in self.series if x <= xnow + 1e-6]
        nxt = [p for p in self.series if p[0] > xnow]
        if pts and nxt:   # partial segment to the moving head
            x0, v0 = [p for p in self.series if p[0] <= xnow][-1][:2]; x1, v1 = nxt[0][:2]
            k = (xnow - x0) / (x1 - x0); pts.append((sx(xnow), sy(lerp(v0, v1, k))))
        if len(pts) >= 2:
            area = skia.Path(); area.moveTo(pts[0][0], B)
            for p in pts: area.lineTo(*p)
            area.lineTo(pts[-1][0], B); area.close()
            ag = skia.GradientShader.MakeLinear([skia.Point(0, T), skia.Point(0, B)], [hexc(GOLD, 90), hexc(GOLD, 0)])
            cv.drawPath(area, skia.Paint(Shader=ag, AntiAlias=True))
            line = skia.Path(); line.addPoly([skia.Point(*p) for p in pts], False)
            cv.drawPath(line, P(hexc(GOLD, 120), stroke=12, blur=8))
            cv.drawPath(line, P(hexc(GOLD_HI), stroke=6, cap=True))
        if pts:
            hx, hy = pts[-1]
            cv.drawCircle(hx, hy, 18 + 4 * math.sin(t * 6), P(hexc(GOLD_HI, 90), blur=6))
            cv.drawCircle(hx, hy, 11, P(hexc("#ffffff")))

    def frame(self, t):
        surf = skia.Surface(W, H); cv = surf.getCanvas()
        cv.drawImage(self.bg, 0, 0)
        xnow, vnow, cur, k = self.state(t)
        # header
        f = font("b", 30); cv.drawRect(skia.Rect(40, 64, 46, 98), P(hexc("#e63946")))
        cv.drawString(self.ep.get("hud", "PARA"), 60, 92, f, P(hexc("#ffffff", 220)))
        # year + period
        label = cur["show_label"] if "show_label" in cur else str(int(xnow))
        fy = font("k", 150); tw = fy.measureText(label)
        pop = 1 + 0.08 * math.exp(-(t - cur["start"]) * 6) if t >= cur["start"] else 1
        cv.save(); cv.translate(W / 2, 600); cv.scale(pop, pop)
        cv.drawString(label, -tw / 2, 0, fy, P(hexc("#000000", 180), stroke=14))
        cv.drawString(label, -tw / 2, 0, fy, P(hexc("#ffffff")))
        cv.restore()
        sub = cur.get("show_sub", "BİR AYLIK NET ASGARİ ÜCRETLE")
        fs = font("b", 34); tw = fs.measureText(sub); cv.drawString(sub, W / 2 - tw / 2, 655, fs, P(hexc("#9fb3d1")))
        # ingots: one per gram
        n_full = int(round(vnow))
        cols, bw, bh, gap = 6, 138, 74, 16
        x0 = (W - (cols * bw + (cols - 1) * gap)) / 2
        for i in range(max(n_full, 0)):
            r, c = divmod(i, cols)
            appear = clamp((t - cur["start"]) * 9 - i * 0.35, 0, 1) if i >= int(round(cur.get("_prev_v", 0))) else 1
            yy = 700 + r * (bh + 18) - (1 - ease(appear)) * 60
            ingot(cv, x0 + c * (bw + gap), yy, bw, bh, alpha=appear, glint=((t * 0.6 + i * 0.07) % 1.0))
        # counter
        fn = font("k", 120); s = f"{int(round(vnow))}"; fu = font("b", 56)
        tw = fn.measureText(s) + 20 + fu.measureText("GRAM ALTIN")
        xx = W / 2 - tw / 2; yy = 1035 + 70 * max(0, math.ceil(n_full / cols) - 3) * 0
        cv.drawString(s, xx, 1115, fn, P(hexc("#000000", 200), stroke=12)); cv.drawString(s, xx, 1115, fn, P(hexc(KEY)))
        xx += fn.measureText(s) + 20
        cv.drawString("GRAM ALTIN", xx, 1105, fu, P(hexc("#000000", 200), stroke=10)); cv.drawString("GRAM ALTIN", xx, 1105, fu, P(hexc("#ffffff")))
        self.chart(cv, xnow, t)
        # source line
        R.outlined(cv, self.ep.get("source", ""), 40, H - 30, 22, "#ffffff", 0.6, kind="m", align="l", stroke=4)
        if self.ep.get("hook"): R.draw_hook(cv, self.ep["hook"], t, self.beats[0]["end"])
        for (a, e, s2, top, spk) in self.caps:
            if a - 0.01 <= t < e: R.draw_caption(cv, s2, t, a, e, False, spk)
        img = surf.makeImageSnapshot()
        return img.toarray(colorType=skia.kRGBA_8888_ColorType)

    frame_mb = frame


_S = None
def _chunk(args):
    i, f0, f1, out = args
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", out + ".tmp.mp4"], stdin=subprocess.PIPE)
    for fr in range(f0, f1): p.stdin.write(_S.frame(fr / FPS).tobytes())
    p.stdin.close()
    if p.wait() != 0: raise RuntimeError("ffmpeg failed")
    os.replace(out + ".tmp.mp4", out); return out


def main():
    global _S
    ap = argparse.ArgumentParser(); ap.add_argument("episode"); ap.add_argument("--out", default="out")
    ap.add_argument("--fake-tts", action="store_true"); ap.add_argument("--preview"); ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    a = ap.parse_args()
    ep = json.load(open(a.episode, encoding="utf-8")); os.makedirs(a.out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="money_")
    voice = R.make_voice(ep, work, a.fake_tts)
    beats, total, vtrack = R.build_timeline(ep, voice)
    prev = 0
    for b in beats:
        if "show" in b: b["_prev_v"] = prev; prev = b["show"][1]
    _S = MoneyScene(ep, beats, total)
    if a.preview:
        from PIL import Image
        ts = [float(x) for x in a.preview.split(",")]
        ims = [Image.fromarray(_S.frame(min(total - 0.01, x))).convert("RGB").resize((360, 640)) for x in ts]
        sh = Image.new("RGB", (360 * len(ims), 640))
        for i, im in enumerate(ims): sh.paste(im, (360 * i, 0))
        sh.save(os.path.join(a.out, ep["id"] + "_preview.jpg"), quality=88)
        print("beats:", [(round(b["start"], 2), round(b["end"], 2)) for b in beats], "total", round(total, 2)); return
    wav = os.path.join(work, "mix.wav"); R.mix(beats, vtrack, total, wav)
    nfr = int(total * FPS); step = max(60, nfr // (a.jobs * 2) + 1)
    jobs = [(i, f0, min(nfr, f0 + step), os.path.join(work, f"c{i:03d}.mp4")) for i, f0 in enumerate(range(0, nfr, step))]
    with Pool(a.jobs) as pool: parts = pool.map(_chunk, jobs)
    lst = os.path.join(work, "l.txt"); open(lst, "w").write("".join(f"file '{p}'\n" for p in parts))
    final = os.path.join(a.out, ep["id"] + ".mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-i", wav, "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", final], check=True)
    print(final, round(total, 2))


if __name__ == "__main__":
    main()
