"""Fetch elevation (Terrain Tiles on AWS, terrarium PNG) for an episode's 'flood' effects.

Writes data/dem/<i>.npy (int16 metres, equirectangular) + data/dem/patches.json.
Attribution: Terrain Tiles (Mapzen / AWS Open Data); SRTM and GMTED2010 courtesy of the U.S. Geological Survey.
"""
import io, json, math, os, shutil, sys, time, urllib.request
import numpy as np
from PIL import Image
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "dem")
URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"

def get(u):
    for k in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "harita-shorts"}), timeout=30) as r: return r.read()
        except Exception:
            if k == 3: raise
            time.sleep(1.5 * (k + 1))

def merc_y(lat, n):
    r = math.radians(lat); return (1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * n

def build(bbox, z, idx):
    lon0, lat0, lon1, lat1 = bbox; n = 2 ** z
    x0, x1 = int((lon0 + 180) / 360 * n), int((lon1 + 180) / 360 * n)
    y0, y1 = int(merc_y(lat1, n)), int(merc_y(lat0, n))
    while (x1 - x0 + 1) * (y1 - y0 + 1) > 400 and z > 4:
        z -= 1; n = 2 ** z
        x0, x1 = int((lon0 + 180) / 360 * n), int((lon1 + 180) / 360 * n)
        y0, y1 = int(merc_y(lat1, n)), int(merc_y(lat0, n))
    mos = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256), np.float32)
    def fetch(xy):
        x, y = xy
        a = np.asarray(Image.open(io.BytesIO(get(URL.format(z=z, x=x % n, y=y)))).convert("RGB")).astype(np.float32)
        mos[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
    with ThreadPoolExecutor(12) as ex: list(ex.map(fetch, [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]))
    L0, L1 = x0 / n * 360 - 180, (x1 + 1) / n * 360 - 180
    lat_of = lambda py: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * py / n))))
    A1, A0 = lat_of(y0), lat_of(y1 + 1)
    pw = mos.shape[1]; ph = int(round(pw * (A1 - A0) / (L1 - L0)))
    lats = A1 - (np.arange(ph) + 0.5) / ph * (A1 - A0); r = np.radians(lats)
    rows = np.clip(np.round(((1 - np.log(np.tan(r) + 1 / np.cos(r)) / math.pi) / 2 * n - y0) * 256 - 0.5).astype(int), 0, mos.shape[0] - 1)
    eq = np.clip(mos[rows], -12000, 9000).astype(np.int16)
    # tiles overhang the bbox: blank everything outside it so floods stay inside the requested box
    lons = L0 + (np.arange(eq.shape[1]) + 0.5) / eq.shape[1] * (L1 - L0)
    eq[(lats < lat0) | (lats > lat1), :] = -9999
    eq[:, (lons < lon0) | (lons > lon1)] = -9999
    np.save(os.path.join(OUT, f"{idx}.npy"), eq)
    print(f"dem {idx}: z={z} {eq.shape}")
    return dict(file=f"{idx}.npy", lon0=L0, lon1=L1, lat0=A0, lat1=A1)

def main():
    ep = json.load(open(sys.argv[1], encoding="utf-8"))
    shutil.rmtree(OUT, ignore_errors=True); os.makedirs(OUT)
    boxes = []
    for b in ep["beats"]:
        for fx in b.get("fx", []):
            if fx["type"] != "flood": continue
            for bb in fx.get("bboxes") or ([fx["bbox"]] if fx.get("bbox") else []):
                if bb not in [x[0] for x in boxes]: boxes.append((bb, fx.get("zoom", 8)))
    meta = [build(bb, z, i) for i, (bb, z) in enumerate(boxes)]
    json.dump(meta, open(os.path.join(OUT, "patches.json"), "w"))

if __name__ == "__main__":
    main()
