#!/usr/bin/env python3
"""Genererer web/andelsforeninger.kml (Google Earth). Kun standardbibliotek."""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_web import load_recs, make_meta  # noqa: E402

STATUS = [("open", "Åben for tilmelding", "#2e7d4f"),
          ("closed", "Lukket for tilmelding", "#b3392f"),
          ("nv", "Ikke verificeret", "#8a8a8a")]
ACC = {"alle": "Alle kan skrive sig op", "indstilling": "Kræver indstilling fra andelshaver",
       "beboere": "Kun for beboere"}
ST = {"Vanløse": (55.6873, 12.4914), "Flintholm": (55.6858, 12.4995), "Lindevang": (55.6836, 12.5131), "Fasanvej": (55.6815, 12.5229), "Frederiksberg": (55.6812, 12.5317), "Forum": (55.6818, 12.5524), "Nørreport": (55.6835, 12.5713), "Kongens Nytorv": (55.6797, 12.5857), "Christianshavn": (55.6722, 12.5916), "Amagerbro": (55.6633, 12.6025), "Lergravsparken": (55.6621, 12.6165), "Øresund": (55.6612, 12.629), "Amager Strand": (55.6564, 12.6326), "Femøren": (55.6449, 12.6383), "Kastrup": (55.6356, 12.6469), "Lufthavnen": (55.6303, 12.6493), "Islands Brygge": (55.6633, 12.5852), "DR Byen": (55.656, 12.589), "Sundby": (55.6452, 12.5858), "Bella Center": (55.638, 12.583), "Ørestad": (55.629, 12.5794), "Vestamager": (55.6191, 12.5757), "Rådhuspladsen": (55.676, 12.569), "København H": (55.6726, 12.5642), "Frederiksberg Allé": (55.674, 12.547), "Aksel Møllers Have": (55.6862, 12.534), "Nuuks Plads": (55.689, 12.543), "Nørrebros Runddel": (55.6945, 12.539), "Nørrebro": (55.7005, 12.5375), "Skjolds Plads": (55.703, 12.549), "Vibenshus Runddel": (55.7065, 12.564), "Poul Henningsens Plads": (55.709, 12.577), "Trianglen": (55.699, 12.577), "Østerport": (55.693, 12.586), "Marmorkirken": (55.6855, 12.5895), "Gammel Strand": (55.678, 12.579), "Nordhavn": (55.7055, 12.59), "Orientkaj": (55.712, 12.596), "Enghave Plads": (55.668, 12.545), "Havneholmen": (55.662, 12.559), "Enghave Brygge": (55.656, 12.555), "Sluseholmen": (55.646, 12.545), "Mozarts Plads": (55.648, 12.533), "København Syd": (55.655, 12.515)}
LINES = {
    "M1": ("#00825A", ["Vanløse", "Flintholm", "Lindevang", "Fasanvej", "Frederiksberg", "Forum", "Nørreport", "Kongens Nytorv", "Christianshavn", "Islands Brygge", "DR Byen", "Sundby", "Bella Center", "Ørestad", "Vestamager"]),
    "M2": ("#F2B705", ["Vanløse", "Flintholm", "Lindevang", "Fasanvej", "Frederiksberg", "Forum", "Nørreport", "Kongens Nytorv", "Christianshavn", "Amagerbro", "Lergravsparken", "Øresund", "Amager Strand", "Femøren", "Kastrup", "Lufthavnen"]),
    "M3": ("#E4002B", ["København H", "Rådhuspladsen", "Gammel Strand", "Kongens Nytorv", "Marmorkirken", "Østerport", "Trianglen", "Poul Henningsens Plads", "Vibenshus Runddel", "Skjolds Plads", "Nørrebro", "Nørrebros Runddel", "Nuuks Plads", "Aksel Møllers Have", "Frederiksberg", "Frederiksberg Allé", "Enghave Plads", "København H"]),
    "M4": ("#0091D2", ["Orientkaj", "Nordhavn", "Østerport", "Marmorkirken", "Kongens Nytorv", "Gammel Strand", "Rådhuspladsen", "København H", "Havneholmen", "Enghave Brygge", "Sluseholmen", "Mozarts Plads", "København Syd"]),
}


def kml_color(hexc):
    """#RRGGBB -> KML aabbggrr (fuld dækning)."""
    h = hexc.lstrip("#")
    return "ff" + h[4:6] + h[2:4] + h[0:2]


def dk(d):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", d or "")
    return "%d.%d.%s" % (int(m[3]), int(m[2]), m[1]) if m else ""


def cdata(s):
    return "<![CDATA[%s]]>" % s.replace("]]>", "]]]]><![CDATA[>")


def desc_html(r):
    e = escape
    st = dict((k, n) for k, n, _ in STATUS).get(r.get("s"), "Ikke verificeret")
    parts = ["<b>Status:</b> " + e(st),
             "<b>Adgang:</b> " + e(ACC.get(r.get("acc"), ACC["alle"])),
             "<b>Adresse:</b> %s (%s)" % (e(r.get("ad") or ""), e(r.get("a") or ""))]
    if r.get("ms"):
        dm = r.get("md")
        parts.append("<b>Metro:</b> %s%s (beregnet, fugleflugt)" % (e(r["ms"]), " · %d m" % dm if dm is not None else ""))
    else:
        parts.append("<b>Metro:</b> ikke oplyst")
    if r.get("h"):
        parts.append("<b>Boliger:</b> %s" % r["h"])
    if r.get("vurl"):
        u = escape(r["vurl"], {'"': "&quot;"})
        parts.append('<b>Kilde:</b> <a href="%s">%s</a>' % (u, e(r["vurl"])))
        if r.get("vq"):
            parts.append("<b>Citat:</b> “%s”" % e(r["vq"]))
    else:
        parts.append("<b>Kilde:</b> ingen venteliste-side fundet")
    vd = dk(r.get("vdate"))
    parts.append("<b>Aflæst:</b> " + (vd or e(r.get("src") or "ikke oplyst")))
    if r.get("u"):
        u = escape(r["u"], {'"': "&quot;"})
        parts.append('<b>Tilmelding/venteliste:</b> <a href="%s">%s</a>' % (u, e(r["u"])))
    return "<br/>".join(parts)


def build_kml(recs, meta, out_path):
    o = ['<?xml version="1.0" encoding="UTF-8"?>',
         '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>',
         "<name>%s</name>" % escape("Andelsbolig-ventelister – København (aflæst %s)" % (dk(meta.get("date")) or meta.get("date", "")))]
    for k, _, c in STATUS:
        o.append('<Style id="s_%s"><IconStyle><color>%s</color><scale>%s</scale><Icon><href>http://maps.google.com/mapfiles/kml/paddle/wht-blank.png</href></Icon></IconStyle></Style>'
                 % (k, kml_color(c), "0.8" if k == "nv" else "1.1"))
    for k, (c, _) in LINES.items():
        o.append('<Style id="l_%s"><LineStyle><color>%s</color><width>5</width></LineStyle></Style>' % (k, kml_color(c)))
    o.append('<Style id="st"><IconStyle><color>ffffffff</color><scale>0.5</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png</href></Icon></IconStyle></Style>')
    for k, label, _ in STATUS:
        rs = [r for r in recs if (r.get("s") if r.get("s") in ("open", "closed") else "nv") == k]
        o.append("<Folder><name>%s (%d)</name>" % (escape(label), len(rs)))
        for r in rs:
            c = r.get("c")
            if not c or len(c) != 2:
                continue
            o.append("<Placemark><name>%s</name><styleUrl>#s_%s</styleUrl><description>%s</description><Point><coordinates>%.6f,%.6f,0</coordinates></Point></Placemark>"
                     % (escape(r.get("n") or ""), k, cdata(desc_html(r)), c[1], c[0]))
        o.append("</Folder>")
    o.append("<Folder><name>Metrolinjer (omtrentlige)</name>")
    for k, (c, stns) in LINES.items():
        coords = " ".join("%s,%s,0" % (ST[s][1], ST[s][0]) for s in stns)
        o.append("<Placemark><name>%s</name><styleUrl>#l_%s</styleUrl><LineString><tessellate>1</tessellate><coordinates>%s</coordinates></LineString></Placemark>" % (k, k, coords))
    seen = set()
    o.append("<Folder><name>Stationer</name>")
    for k, (c, stns) in LINES.items():
        for s in stns:
            if s in seen:
                continue
            seen.add(s)
            o.append("<Placemark><name>%s</name><styleUrl>#st</styleUrl><Point><coordinates>%s,%s,0</coordinates></Point></Placemark>" % (escape(s), ST[s][1], ST[s][0]))
    o.append("</Folder></Folder></Document></kml>")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(o))
    ET.parse(out_path)  # validér velformet XML
    return out_path


def main():
    recs, src = load_recs()
    meta = make_meta(recs)
    out = build_kml(recs, meta, os.path.join(ROOT, "web", "andelsforeninger.kml"))
    print("Skrev %s (%d foreninger fra %s)" % (out, len(recs), src))


if __name__ == "__main__":
    main()
