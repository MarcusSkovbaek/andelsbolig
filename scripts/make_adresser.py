#!/usr/bin/env python3
"""Laver adresseregisteret data/adresser.json.gz (gade + husnummer → koordinat) ud fra OpenStreetMap.

Pipelinen (build.py) bruger registeret til at placere foreningerne præcist uden eksterne opslag.
Køres sjældent, manuelt (nye veje/huse):

    pip install osmium
    curl -o /tmp/cph.osm.pbf https://download.bbbike.org/osm/bbbike/Copenhagen/Copenhagen.osm.pbf
    python3 scripts/make_adresser.py /tmp/cph.osm.pbf

Format: {gade-nøgle: {"17a": [[postnr, lat, lng], …]}}. Gade-nøglen er den samme som i
pipeline/classify.py. Data © OpenStreetMap-bidragydere (ODbL). Udtræk fra BBBike.
"""
import gzip
import json
import os
import sys

import osmium

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
from classify import _street_key  # noqa: E402
from common import area_for_zip, fold  # noqa: E402


class H(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.out = {}

    def add(self, t, lat, lng):
        s, nr, z = t.get("addr:street"), t.get("addr:housenumber"), t.get("addr:postcode") or ""
        if not (s and nr and z.isdigit() and area_for_zip(int(z))):
            return
        for one in nr.replace(";", ",").split(","):
            one = one.strip().lower().replace(" ", "")
            if one:
                pts = self.out.setdefault(_street_key(fold(s)), {}).setdefault(one, [])
                if not any(p[0] == int(z) for p in pts):  # ét punkt pr. adresse og postnr.
                    pts.append([int(z), round(lat, 6), round(lng, 6)])

    def node(self, n):
        if "addr:housenumber" in n.tags:
            self.add(n.tags, n.location.lat, n.location.lon)


def main():
    h = H()
    h.apply_file(sys.argv[1])
    p = os.path.join(ROOT, "data", "adresser.json.gz")
    raw = json.dumps(h.out, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    with open(p, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as g:
        g.write(raw)
    print(f"{p}: {len(h.out)} gader, {sum(len(v) for v in h.out.values())} husnumre, {os.path.getsize(p) // 1024} kB")


if __name__ == "__main__":
    main()
