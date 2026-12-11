#!/usr/bin/env python3
"""Laver et indlejret vektor-grundkort (web/vendor/basemap.json) ud fra et OpenStreetMap-udtræk.

Grundkortet bruges, når kortfliser ikke kan hentes (offline, eller hvor siden
vises med en indholdspolitik, der blokerer eksterne billeder). Køres sjældent,
manuelt:

    pip install osmium shapely
    curl -o /tmp/cph.osm.pbf https://download.bbbike.org/osm/bbbike/Copenhagen/Copenhagen.osm.pbf
    python3 scripts/make_basemap.py /tmp/cph.osm.pbf

Data © OpenStreetMap-bidragydere (ODbL). Udtræk fra BBBike.
"""
import json
import os
import sys

import osmium
import shapely
from shapely.geometry import LineString, Polygon, box, mapping, Point
from shapely.ops import linemerge, polygonize, unary_union

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BBOX = (12.40, 55.60, 12.72, 55.76)  # lon/lat: dækker København, Frederiksberg og omegn
CLIP = box(*BBOX)
SEA_POINT = Point(12.66, 55.70)  # Øresund


class H(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.coast, self.water, self.green, self.roads, self.rail, self.places = [], [], [], [], [], []

    def way(self, w):
        t = w.tags
        try:
            pts = [(n.lon, n.lat) for n in w.nodes]
        except osmium.InvalidLocationError:
            return
        if len(pts) < 2:
            return
        if t.get("natural") == "coastline":
            self.coast.append(LineString(pts))
            return
        hw = t.get("highway")
        if hw in ("motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link", "primary_link"):
            self.roads.append((hw, LineString(pts), t.get("name")))
            return
        if hw == "tertiary":
            self.roads.append((hw, LineString(pts), t.get("name")))
            return
        if t.get("railway") in ("rail",) and t.get("service") is None and t.get("usage") in ("main", "branch", None) and t.get("tunnel") != "yes":
            self.rail.append(LineString(pts))
            return
        closed = len(pts) >= 4 and pts[0] == pts[-1]
        if not closed:
            return
        if t.get("natural") == "water" or t.get("landuse") in ("basin", "reservoir") or t.get("water"):
            self.water.append(Polygon(pts))
        elif t.get("leisure") in ("park", "garden") or t.get("landuse") in ("cemetery", "forest", "grass", "recreation_ground", "allotments", "meadow", "village_green") or t.get("natural") in ("wood", "scrub", "grassland", "wetland"):
            self.green.append(Polygon(pts))

    def area(self, a):
        # multipolygon-relationer (fx store søer og parker)
        if a.from_way():
            return
        t = a.tags
        isw = t.get("natural") == "water" or t.get("water")
        isg = t.get("leisure") == "park" or t.get("landuse") in ("cemetery", "forest") or t.get("natural") == "wood"
        if not (isw or isg):
            return
        try:
            for ring in a.outer_rings():
                pts = [(n.lon, n.lat) for n in ring]
                inner = [[(n.lon, n.lat) for n in r] for r in a.inner_rings(ring)]
                (self.water if isw else self.green).append(Polygon(pts, inner))
        except Exception:
            pass

    def node(self, n):
        if n.tags.get("place") in ("suburb", "quarter", "neighbourhood") and n.tags.get("name"):
            self.places.append((n.tags.get("place"), n.tags["name"], n.location.lon, n.location.lat))


def rnd(geom, nd=5):
    return shapely.set_precision(geom, 10 ** -nd)


def simp(geoms, tol, min_area=0.0):
    out = []
    for g in geoms:
        if not g.is_valid:
            g = g.buffer(0)
        g = g.intersection(CLIP)
        if g.is_empty:
            continue
        g = g.simplify(tol, preserve_topology=True)
        if min_area and g.area < min_area:
            continue
        out.append(g)
    return out


def coords(g):
    """Kompakt form: Polygon → [[ring],…], MultiPolygon → flere, LineString → [pts]."""
    m = mapping(rnd(g))
    def r(c):
        return [[round(x[1], 5), round(x[0], 5)] for x in c]  # [lat, lon] til Leaflet
    if m["type"] == "Polygon":
        return [[r(ring) for ring in m["coordinates"]]]
    if m["type"] == "MultiPolygon":
        return [[r(ring) for ring in poly] for poly in m["coordinates"]]
    if m["type"] == "LineString":
        return [r(m["coordinates"])]
    if m["type"] == "MultiLineString":
        return [r(l) for l in m["coordinates"]]
    if m["type"] == "GeometryCollection":
        out = []
        for gg in g.geoms:
            out += coords(gg)
        return out
    return []


def main(pbf):
    h = H()
    h.apply_file(pbf, locations=True)
    print("rå:", {k: len(getattr(h, k)) for k in ("coast", "water", "green", "roads", "rail", "places")})

    # Hav: polygonisér kystlinjen + bbox og vælg fladerne, der hænger sammen med Øresund.
    coast = unary_union([l.intersection(CLIP.buffer(0.02)) for l in h.coast])
    faces = list(polygonize(unary_union([coast, CLIP.exterior])))
    faces = [f.intersection(CLIP) for f in faces if not f.is_empty]
    sea = [f for f in faces if f.contains(SEA_POINT)]
    # Øvrige havflader: kystlinjen har land på venstre side; en flade er hav,
    # hvis et punkt lige til højre for en kystlinje-strækning ligger i den.
    probes = []
    for l in (coast.geoms if hasattr(coast, "geoms") else [coast]):
        cs = list(l.coords)
        for i in range(0, len(cs) - 1, max(1, len(cs) // 6)):
            (x1, y1), (x2, y2) = cs[i], cs[i + 1]
            dx, dy = x2 - x1, y2 - y1
            n = (dx * dx + dy * dy) ** 0.5 or 1
            probes.append(Point((x1 + x2) / 2 + dy / n * 1e-5, (y1 + y2) / 2 - dx / n * 1e-5))
    for f in faces:
        if f in sea:
            continue
        hits = sum(1 for p in probes if f.contains(p))
        if hits >= 2:
            sea.append(f)
    sea_u = unary_union(sea).simplify(0.00012, preserve_topology=True)

    water = simp(h.water, 0.00008, min_area=2e-7)
    green = simp(h.green, 0.00015, min_area=2.5e-6)
    major = [g for k, g, n in h.roads if k in ("motorway", "trunk", "primary", "motorway_link", "trunk_link", "primary_link")]
    second = [g for k, g, n in h.roads if k == "secondary"]
    tert = [g for k, g, n in h.roads if k == "tertiary"]

    def lines(ls, tol):
        m = linemerge(unary_union([l.intersection(CLIP) for l in ls]))
        return m.simplify(tol)

    out = {
        "attribution": "Grundkort: © OpenStreetMap-bidragydere (ODbL)",
        "bbox": [BBOX[1], BBOX[0], BBOX[3], BBOX[2]],
        "sea": coords(sea_u),
        "water": [c for g in water for c in coords(g)],
        "green": [c for g in green for c in coords(g)],
        "major": coords(lines(major, 0.00006)),
        "secondary": coords(lines(second, 0.00006)),
        "tertiary": coords(lines(tert, 0.00012)),
        "rail": coords(lines(h.rail, 0.00008)),
        "places": sorted({(n, round(la, 4), round(lo, 4), k) for k, n, lo, la in h.places
                          if BBOX[0] < lo < BBOX[2] and BBOX[1] < la < BBOX[3] and k in ("suburb", "quarter")}),
    }
    p = os.path.join(ROOT, "web", "vendor", "basemap.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print("skrev", p, os.path.getsize(p) // 1024, "KB;", {k: len(v) for k, v in out.items() if isinstance(v, list)})


if __name__ == "__main__":
    main(sys.argv[1])
