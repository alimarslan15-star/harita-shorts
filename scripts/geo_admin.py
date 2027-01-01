"""Builds data/tr_admin.json: Türkiye's 81 provinces (Natural Earth 1:10m admin-1, public domain) and
İstanbul's districts (geoBoundaries ADM2, simplified; license recorded in the file). Run by .github/workflows/geo.yml."""
import json, os, sys, urllib.request
from shapely.geometry import shape, mapping
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def get(u):
    req = urllib.request.Request(u, headers={"User-Agent": "harita-shorts"})
    with urllib.request.urlopen(req, timeout=180) as r: return r.read()
def rings(geom, tol):
    g = shape(geom).buffer(0).simplify(tol, preserve_topology=True)
    polys = [g] if g.geom_type == "Polygon" else list(g.geoms)
    return [[[round(x, 4), round(y, 4)] for x, y in p.exterior.coords] for p in polys if p.area > 1e-5]
out = {"provinces": {}, "districts": {}, "sources": {}}
NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_1_states_provinces.geojson"
ne = json.loads(get(NE))
for f in ne["features"]:
    p = f["properties"]
    if p.get("adm0_a3") != "TUR": continue
    code = p.get("iso_3166_2") or p.get("code_hasc")
    out["provinces"][code] = {"tr": p.get("name"), "rings": rings(f["geometry"], 0.002)}
out["sources"]["provinces"] = "Natural Earth 1:10m admin-1 states/provinces (public domain)"
print("provinces", len(out["provinces"]))
try:
    meta = json.loads(get("https://www.geoboundaries.org/api/current/gbOpen/TUR/ADM2/"))
    gj = json.loads(get(meta["simplifiedGeometryGeoJSON"]))
    out["sources"]["districts"] = f"geoBoundaries gbOpen TUR ADM2 ({meta.get('boundarySource')}, license: {meta.get('boundaryLicense')})"
    ist = shape([f for f in ne["features"] if f["properties"].get("iso_3166_2") == "TR-34"][0]["geometry"]).buffer(0.02)
    import math
    EXTRA = {"Cihanbeyli", "Siverek", "Gürpınar", "Karapınar", "Ereğli"}   # large districts used in episodes
    areas = []
    for f in gj["features"]:
        g = shape(f["geometry"]); nm = f["properties"].get("shapeName")
        c = g.representative_point()
        areas.append((g.area * 111.32 ** 2 * math.cos(math.radians(c.y)), nm, round(c.x, 2), round(c.y, 2)))
        if nm in EXTRA:
            out["districts"][nm] = {"rings": rings(f["geometry"], 0.002)}; continue
        if not ist.contains(g.representative_point()): continue
        out["districts"][f["properties"].get("shapeName")] = {"rings": rings(f["geometry"], 0.0005)}
    for ar, nm, x, y in sorted(areas, reverse=True)[:12]: print(f"AREA {nm} {ar:.0f} km2 ({x},{y})")
    print("istanbul districts", len(out["districts"]), sorted(out["districts"])[:50])
except Exception as e:
    print("districts failed:", e, file=sys.stderr)
json.dump(out, open(os.path.join(ROOT, "data", "tr_admin.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print("size", os.path.getsize(os.path.join(ROOT, "data", "tr_admin.json")))
