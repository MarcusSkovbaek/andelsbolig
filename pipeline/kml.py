#!/usr/bin/env python3
"""Genererer web/andelsforeninger.kml (Google Earth). Kun standardbibliotek."""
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
          ("nv", "Ikke oplyst", "#8a8a8a")]
ACC = {"alle": "Alle kan skrive sig op", "relation": "Kun familie/relation til en andelshaver", "indstilling": "Kræver indstilling fra andelshaver",
       "beboere": "Kun for beboere"}
ST = {"Vanløse": (55.68715, 12.4925), "Flintholm": (55.68587, 12.49949), "Lindevang": (55.68345, 12.51319), "Fasanvej": (55.68159, 12.52357), "Frederiksberg": (55.68117, 12.53222), "Forum": (55.68181, 12.55254), "Nørreport": (55.68386, 12.57108), "Kongens Nytorv": (55.67963, 12.58508), "Christianshavn": (55.6721, 12.59138), "Amagerbro": (55.6634, 12.60289), "Lergravsparken": (55.66224, 12.61705), "Øresund": (55.66144, 12.62872), "Amager Strand": (55.65614, 12.63186), "Femøren": (55.64519, 12.63834), "Kastrup": (55.63572, 12.64695), "Lufthavnen": (55.63091, 12.64922), "Islands Brygge": (55.66341, 12.58521), "DR Byen": (55.65577, 12.58902), "Sundby": (55.64525, 12.58572), "Bella Center": (55.63807, 12.58293), "Ørestad": (55.62901, 12.57935), "Vestamager": (55.61937, 12.57558), "Rådhuspladsen": (55.67644, 12.5682), "København H": (55.6714, 12.56388), "Frederiksberg Allé": (55.67351, 12.54061), "Aksel Møllers Have": (55.68605, 12.53295), "Nuuks Plads": (55.68848, 12.54253), "Nørrebros Runddel": (55.69353, 12.54893), "Nørrebro": (55.70005, 12.53797), "Skjolds Plads": (55.7035, 12.54877), "Vibenshus Runddel": (55.7064, 12.56478), "Poul Henningsens Plads": (55.70948, 12.57614), "Trianglen": (55.69925, 12.57555), "Østerport": (55.69288, 12.58592), "Marmorkirken": (55.68513, 12.58903), "Gammel Strand": (55.67759, 12.57893), "Nordhavn": (55.70743, 12.59157), "Orientkaj": (55.71184, 12.59518), "Enghave Plads": (55.66723, 12.54679), "Havneholmen": (55.66099, 12.55931), "Enghave Brygge": (55.65407, 12.55651), "Sluseholmen": (55.64583, 12.54441), "Mozarts Plads": (55.64897, 12.53434), "København Syd": (55.65299, 12.51597)}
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
    st = dict((k, n) for k, n, _ in STATUS).get(r.get("s"), "Ikke oplyst")
    parts = ["<b>Status:</b> " + e(st),
             "<b>Hvem kan skrive sig op:</b> " + e(ACC[r["acc"]] if r.get("s") == "open" else "lukket" if r.get("s") == "closed" else "ikke oplyst"),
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
        parts.append(('<b>Tilmelding:</b>' if r.get("s") == "open" else '<b>Mere om foreningen:</b>') + ' <a href="%s">%s</a>' % (u, e(r["u"])))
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
