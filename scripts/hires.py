"""Fetch high-resolution Sentinel-2 cloudless (2016, CC BY 4.0) patches for an episode's close-up shots.

Usage: python scripts/hires.py episodes/009-gambiya.json
Writes data/hires/<n>.jpg + data/hires/patches.json (equirectangular patches with lon/lat bounds).
Attribution (required by CC BY 4.0): "Sentinel-2 cloudless - https://s2maps.eu by EOX IT Services GmbH
(Contains modified Copernicus Sentinel data 2016 & 2017)".
"""
import io, json, math, os, re, shutil, sys, time, urllib.request
import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "hires")
W, H = 1080, 1920
CAPS = "https://tiles.maps.eox.at/wmts/1.0.0/WMTSCapabilities.xml"
TILE = "https://tiles.maps.eox.at/wmts/1.0.0/{layer}/default/g/{z}/{y}/{x}.jpg"
MIN_R = 1800        # below this the global 10800px texture is already sharp enough
MAX_TILES = 480     # per patch


def get(url, tries=4):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "harita-shorts/1.0 (github.com/alimarslan15-star/harita-shorts)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception as e:
            if k == tries - 1: raise
            time.sleep(1.5 * (k + 1))


def pick_layer():
    """Only the 2016 layer is CC BY 4.0 (later years are non-commercial)."""
    xml = get(CAPS).decode("utf-8", "replace")
    layers = re.findall(r"<Layer>.*?</Layer>", xml, re.S)
    for lay in layers:
        ident = re.search(r"<ows:Identifier>(.*?)</ows:Identifier>", lay)
        title = re.search(r"<ows:Title>(.*?)</ows:Title>", lay)
        if not ident: continue
        i, t = ident.group(1), title.group(1) if title else ""
        if "s2cloudless" in i and i.endswith("_3857") and "2016" in (i + t):
            print("layer:", i, "|", t); return i
    for lay in layers:
        ident = re.search(r"<ows:Identifier>(.*?)</ows:Identifier>", lay)
        title = re.search(r"<ows:Title>(.*?)</ows:Title>", lay)
        if ident and ident.group(1) == "s2cloudless_3857":
            t = title.group(1) if title else ""
            print("layer:", ident.group(1), "|", t)
            if not re.search(r"20(1[7-9]|2\d)", t): return ident.group(1)
    print("no CC-BY 2016 layer found; skipping hires"); return None


def shots(ep):
    cams = []
    if ep.get("start_cam"): cams.append(ep["start_cam"])
    for b in ep["beats"]:
        if "cam" in b: cams.append(b["cam"])
        for f in b.get("fx", []):   # magnifier close-ups need sharp imagery too
            if f.get("type") == "lens" and f.get("R"): cams.append([f["at"][0], f["at"][1], f["R"] * 0.6])
    out = []
    for lon, lat, R in cams:
        if R < MIN_R: continue
        R2 = R * 1.35                                    # slow push-in / drift
        half_w = math.degrees((W / 2) / R) * 1.6 + min(0.3, 300 / R)   # margin for drift and transitions
        half_h = math.degrees((H / 2) / R) * 1.4 + min(0.3, 300 / R)
        half_wl = half_w / max(0.2, math.cos(math.radians(lat)))
        z = int(math.ceil(math.log2(360 * R2 / (256 * 57.2958) * 1.1)))
        out.append(dict(lon0=lon - half_wl, lon1=lon + half_wl,
                        lat0=max(-84, lat - half_h), lat1=min(84, lat + half_h), z=max(5, min(14, z))))
    merged = []
    for s in out:   # drop shots fully covered by an existing patch at >= zoom
        if any(m["z"] >= s["z"] and m["lon0"] <= s["lon0"] and m["lon1"] >= s["lon1"]
               and m["lat0"] <= s["lat0"] and m["lat1"] >= s["lat1"] for m in merged): continue
        merged.append(s)
    return merged


def merc_y(lat, n):
    r = math.radians(lat)
    return (1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * n


def build(layer, s, idx):
    z = s["z"]
    while True:
        n = 2 ** z
        x0 = int(math.floor((s["lon0"] + 180) / 360 * n)); x1 = int(math.floor((s["lon1"] + 180) / 360 * n))
        y0 = int(math.floor(merc_y(s["lat1"], n))); y1 = int(math.floor(merc_y(s["lat0"], n)))
        cnt = (x1 - x0 + 1) * (y1 - y0 + 1)
        if cnt <= MAX_TILES or z <= 5: break
        z -= 1
    mosaic = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256, 3), np.uint8)
    from concurrent.futures import ThreadPoolExecutor
    def fetch(xy):
        x, y = xy
        try:
            im = Image.open(io.BytesIO(get(TILE.format(layer=layer, z=z, y=y, x=x % n)))).convert("RGB")
            mosaic[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = np.asarray(im)
            return 1
        except Exception as e:
            print("tile fail", z, x, y, e); return 0
    with ThreadPoolExecutor(12) as ex:
        ok = sum(ex.map(fetch, [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]))
    print(f"patch {idx}: z={z} tiles {ok}/{cnt}")
    if ok < 0.9 * cnt: return None
    # reproject mercator mosaic -> equirectangular patch at matching resolution
    lon0 = x0 / n * 360 - 180; lon1 = (x1 + 1) / n * 360 - 180
    def lat_of(py): return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * py / n))))
    lat1 = lat_of(y0); lat0 = lat_of(y1 + 1)
    pw = mosaic.shape[1]
    ph = int(round(pw * (lat1 - lat0) / (lon1 - lon0)))
    lats = lat1 - (np.arange(ph) + 0.5) / ph * (lat1 - lat0)
    r = np.radians(lats)
    my = ((1 - np.log(np.tan(r) + 1 / np.cos(r)) / math.pi) / 2 * n - y0) * 256
    rows = np.clip(np.round(my - 0.5).astype(int), 0, mosaic.shape[0] - 1)
    eq = mosaic[rows]
    name = f"{idx}.jpg"
    Image.fromarray(eq).save(os.path.join(OUT, name), quality=92)
    return dict(file=name, lon0=lon0, lon1=lon1, lat0=lat0, lat1=lat1, z=z)


def main():
    ep = json.load(open(sys.argv[1], encoding="utf-8"))
    shutil.rmtree(OUT, ignore_errors=True); os.makedirs(OUT)
    sh = shots(ep)
    meta = []
    if sh:
        try:
            layer = pick_layer()
        except Exception as e:
            print("capabilities failed:", e); layer = None
        if layer:
            for i, s in enumerate(sh):
                try:
                    p = build(layer, s, i)
                    if p: meta.append(p)
                except Exception as e:
                    print("patch failed:", e)
    json.dump(meta, open(os.path.join(OUT, "patches.json"), "w"), indent=1)
    print(f"{len(meta)} hires patches")


if __name__ == "__main__":
    main()
