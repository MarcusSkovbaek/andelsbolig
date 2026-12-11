#!/usr/bin/env python3
"""Bygger web/index.html ud fra web/template.html, vendor-filer og data/recs.json.

Leaflet 1.9.4 og markercluster 1.5.3 (kilde: cdnjs.cloudflare.com) indlejres inline,
så filen virker offline. Kun standardbibliotek.
"""
import datetime
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
VENDOR = os.path.join(WEB, "vendor")


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def load_recs():
    for name in ("recs.json", "recs_seed.json"):
        p = os.path.join(ROOT, "data", name)
        if os.path.exists(p):
            return json.load(open(p, encoding="utf-8")), name
    raise SystemExit("Hverken data/recs.json eller data/recs_seed.json findes")


def make_meta(recs, date=None):
    if not date:
        ds = [r.get("vdate") for r in recs if r.get("vdate")]
        date = max(ds) if ds else os.environ.get("ANDEL_TODAY") or datetime.date.today().isoformat()
    counts = {k: sum(1 for r in recs if r.get("s") == k) for k in ("open", "closed", "nv")}
    return {"date": date, "updated": updated_now(), "n": len(recs), "counts": counts}


def updated_now():
    """Tidspunkt for denne bygning i dansk tid (vises som 'Opdateret …' på siden)."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("Europe/Copenhagen")).isoformat(timespec="minutes")
    except Exception:
        return datetime.datetime.now().astimezone().isoformat(timespec="minutes")


def _js(obj):
    # sikker indlejring i <script>: "</" og linjeseparatorer escapes
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
            .replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def build_html(recs, meta, out_path):
    tpl = _read(os.path.join(WEB, "template.html"))
    css = "\n".join("<style>\n%s\n</style>" % _read(os.path.join(VENDOR, f))
                    for f in ("leaflet.css", "MarkerCluster.css", "MarkerCluster.Default.css"))
    js = "\n".join(_read(os.path.join(VENDOR, f)).replace("</script", "<\\/script")
                   for f in ("leaflet.js", "leaflet.markercluster.js"))
    bm_p = os.path.join(VENDOR, "basemap.json")
    basemap = _read(bm_p).strip() if os.path.exists(bm_p) else "null"
    for ph in ("<!--__VENDOR_CSS__-->", "/*__VENDOR_JS__*/", "/*__META__*/", "/*__BASEMAP__*/", "/*__DATA__*/"):
        if ph not in tpl:
            raise SystemExit("Pladsholder mangler i template: " + ph)
    # lambdaer: undgå at backslashes i data tolkes som escapes
    out = (tpl.replace("<!--__VENDOR_CSS__-->", css)
              .replace("/*__VENDOR_JS__*/", js)
              .replace("/*__META__*/", "const META=%s;" % _js(meta))
              .replace("/*__BASEMAP__*/", "const BASEMAP=%s;" % basemap.replace("</", "<\\/"))
              .replace("/*__DATA__*/", "const R=%s;" % _js(recs)))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(out)
    return out_path


def main():
    recs, src = load_recs()
    meta = make_meta(recs)
    out = build_html(recs, meta, os.path.join(WEB, "index.html"))
    print("Skrev %s (%d foreninger fra %s, dato %s)" % (out, len(recs), src, meta["date"]))


if __name__ == "__main__":
    sys.exit(main())
