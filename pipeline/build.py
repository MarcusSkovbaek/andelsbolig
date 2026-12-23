"""Trin 5 – build.

Fletter foreninger + validering til data/recs.json, beregner metroafstand og
genererer web/index.html og web/andelsforeninger.kml.

- Status, kilde, citat og dato kommer KUN fra data/validated.json.
- Alt om ventelisten kommer fra Waitly; prototypens noter bruges ikke.
- Placering: lokalt adresseregister (pipeline/adresser.py), ellers Waitlys koordinat, ellers omtrentligt.
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adresser
from classify import ADMIN_SITE, NEVER_SOURCE, host_of, on_host, street_numbers  # noqa: E402
from common import load_records, TODAY, WEB, area_for_zip, dpath, fold, load_json, save_json  # noqa: E402
from waitly import shorten  # noqa: E402

ADDR_FLOOR = re.compile(r",\s*(?:st|kl|\d{1,2})\.?(?:\s*(?:th|tv|mf|\d+))?\.?(?=,)")


def stations() -> list[tuple[str, float, float]]:
    tpl = open(os.path.join(WEB, "template.html"), encoding="utf-8").read()
    m = re.search(r"const ST=(\[\[.*?\]\]);", tpl, re.S)
    return [tuple(x) for x in json.loads(m.group(1))]


def hav(a, b, c, d) -> int:
    t = math.radians
    h = math.sin(t(c - a) / 2) ** 2 + math.cos(t(a)) * math.cos(t(c)) * math.sin(t(d - b) / 2) ** 2
    return round(12742000 * math.asin(math.sqrt(h)))


def nearest(st, lat, lng):
    best = None
    for n, la, ln in st:
        d = hav(lat, lng, la, ln)
        if best is None or d < best[1]:
            best = (n, d)
    return best


def zip_of(ad: str) -> int | None:
    m = re.search(r"\b(1\d{3}|2\d{3})\b(?=\s+[A-ZÆØÅ])", ad or "")
    return int(m.group(1)) if m else None


def dk(d: str | None) -> str:
    if not d:
        return ""
    y, m, dd = d[:10].split("-")
    return f"{int(dd)}.{int(m)}.{y}"


def interp_coords(recs: list[dict]) -> None:
    """Interpolér koordinater pr. gade for poster uden c (nye foreninger)."""
    by_street: dict[str, list[tuple[int, float, float]]] = {}
    for r in recs:
        if r.get("c"):
            for k, nums in street_numbers(r.get("ad") or "").items():
                for n in nums:
                    by_street.setdefault(k, []).append((n, r["c"][0], r["c"][1]))
    area_pts: dict[str, list] = {}
    for r in recs:
        if r.get("c"):
            area_pts.setdefault(r["a"], []).append(r["c"])
    rnd = random.Random(42)
    for r in recs:
        if r.get("c"):
            continue
        pt = None
        for k, nums in street_numbers(r.get("ad") or r.get("n") or "").items():
            pts = sorted(by_street.get(k) or [])
            if not pts:
                continue
            n = min(nums)
            if len(pts) == 1 or pts[0][0] == pts[-1][0]:
                pt = (pts[0][1], pts[0][2])
            else:
                a, b = pts[0], pts[-1]
                f = max(-0.2, min(1.2, (n - a[0]) / (b[0] - a[0])))
                pt = (a[1] + f * (b[1] - a[1]), a[2] + f * (b[2] - a[2]))
            break
        if pt is None:
            ps = area_pts.get(r["a"]) or [[55.678, 12.56]]
            pt = (sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps))
        r["c"] = [round(pt[0] + rnd.uniform(-0.0004, 0.0004), 6), round(pt[1] + rnd.uniform(-0.0006, 0.0006), 6)]
        r["geo"] = "interp"


_FAC = {"alt": re.compile(r"\baltan(?:en|er|erne)?\b", re.I), "el": re.compile(r"\belevator(?:en|er)?\b", re.I),
        "gard": re.compile(r"\bgård(?:en|miljø\w*|anlæg\w*|have\w*)?\b|\bbaggård\b|\bhaver\b|\b(?:stor|lille|fælles|egen) have\b", re.I)}
_NEG = re.compile(r"\b(?:ingen|uden|ikke|planlagt\w*|overvejer|mulighed for (?:at få |at etablere )?altan\w*)\b", re.I)


def facilities_from_desc(r: dict) -> None:
    """Faciliteter, der står ordret i foreningens beskrivelse, og ikke er benægtet i samme sætning."""
    for s in re.split(r"(?<=[.!?])\s+", r.get("desc") or ""):
        if _NEG.search(s):
            continue
        for k, rx in _FAC.items():
            if not r.get(k) and rx.search(s):
                r[k] = 1  # altan: 1 = nogle af boligerne, 2 = alle
                if k == "alt" and re.search(r"\b(?:alle|samtlige) (?:andels)?(?:lejligheder|boliger)", s, re.I) and not re.search(r"undtagen|eller have", s):
                    r[k] = 2


def merge_facilities(out: list[dict], val: dict) -> None:
    """Flet faciliteter fra udtræk-agenten (data/read/facilities_*.json).

    Et felt bruges kun, hvis seed-feltet er tomt, OG agentens citat (ev) findes
    ordret i foreningens beskrivelse. Ellers forkastes det (agentrapporter er data).
    """
    import glob

    by = {r["id"]: r for r in out}
    used = rejected = 0
    for f in sorted(glob.glob(dpath("read", "facilities_*.json"))):
        for x in load_json(f, []) or []:
            r = by.get(x.get("id"))
            if not r:
                continue
            desc = " ".join([r.get("desc") or "", ((val.get(str(r["id"])) or {}).get("facts") or {}).get("desc") or ""])
            dn = re.sub(r"\s+", " ", desc).lower()
            for k in ("yr", "alt", "el", "gard", "pets", "sun"):
                v = x.get(k)
                if v in (None, 0, "", []):
                    continue
                ev = re.sub(r"\s+", " ", str((x.get("ev") or {}).get(k) or "")).lower().strip(" .…\"“”")
                if not ev or ev not in dn:
                    rejected += 1
                    continue
                # Citatet skal også handle om feltet (fx tæller "gårdgruppe" ikke som gård)
                must = {"gard": r"\bgård(?:en|e|have|haver|miljø|rum)?\b|\bhave\b", "el": r"elevator",
                        "alt": r"altan", "yr": r"\b1[89]\d\d\b|\b20[0-2]\d\b", "pets": r"husdyr|hund|kat"}.get(k)
                if must and not re.search(must, ev):
                    rejected += 1
                    continue
                if r.get(k) in (None, 0, "", []):
                    r[k] = v
                    used += 1
    if used or rejected:
        print(f"faciliteter: {used} felter brugt, {rejected} forkastet (citat ikke fundet i beskrivelsen)")


def wait_years(w: str | None):
    """Ventetid i år som [min, max]. Kun tekst med år/måned; "2 salg årligt" eller
    "12 måneder pr. opskrivning" (gyldighed) er ikke ventetid.
    "1 år 6 måneder" → 1,5. "over 10 år" → [10, 10.5] (nedre grænse; øvre grænse > 10)."""
    if not w:
        return None
    t = fold(re.sub(r"\([^)]*\)|\d{1,2}\.\s?\d{1,2}\.\s?\d{2,4}", " ", w))  # parenteser og datoer er ikke ventetid
    if not re.search(r"\baar\b|\bmaaned|\bmdr", t):
        return None
    if re.search(r"salg|bolig(?:er)?\s+pr|\bom\s+aaret|aarlig|opskrivning|gaelder|gyldig|forny|kontingent|gebyr", t):
        return None
    t = re.sub(r"(\d+)\s*aar\s*(?:og\s*)?(\d+)\s*(?:maaned\w*|mdr\.?)", lambda m: f"{int(m.group(1)) + int(m.group(2)) / 12:.2f} aar", t)
    nums = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:[.,]\d+)?", t)]
    nums = [x for x in nums if x < 1900]  # årstal er ikke ventetid
    if not nums:
        return None
    if ("maaned" in t or "mdr" in t) and "aar" not in t:
        nums = [x / 12 for x in nums]
    lo, hi = min(nums), max(nums)
    if re.search(r"\b(?:over|mere end|mindst|op mod)\b", t) and len(nums) == 1:
        hi = lo + 0.5 if "op mod" not in t else lo
    if re.search(r"\b(?:under|mindre end)\b", t) and len(nums) == 1:
        lo, hi = 0.0, max(lo - 0.5, 0.0)
    return [round(lo, 2), round(hi, 2)]


def waitly_coord(r: dict, v: dict, wpages: dict):
    """Koordinat fra den tilknyttede Waitly-side, men kun når Waitly-adressen har
    samme gade og husnummer som foreningens adresse (ellers beholdes den gamle)."""
    urls = v.get("waitly") or []
    urls = [urls] if isinstance(urls, str) else list(urls)
    mine = street_numbers(r.get("ad") or "")
    for a in (a for u in urls for a in (wpages.get(u) or {}).get("addresses") or []):
        if a.get("lat") is None or a.get("lng") is None:
            continue
        for k, nums in street_numbers(a.get("text") or "").items():
            if set(nums) & set(mine.get(k, ())):
                return [round(float(a["lat"]), 6), round(float(a["lng"]), 6)]
    return None


def year(y, first=1600):
    try:
        y = abs(int(y))  # Waitly har enkelte årstal med minus foran
    except (TypeError, ValueError):
        return None
    return y if first <= y <= int(TODAY[:4]) else None


def locate(r: dict, v: dict, wpages: dict) -> None:
    """Placering: adresseregister (OpenStreetMap) → Waitlys koordinat → gadens midte → prototypens koordinat.

    geo: "adresse"/"waitly" = præcis; "gade"/"seed"/"interp" = omtrentlig."""
    ad, name, z, area = r.get("ad") or "", r.get("n") or "", r.get("zip"), r.get("a")
    mine, inname = street_numbers(ad), street_numbers(re.sub(r"^\s*A/?BF?\b", "", name))
    waddr = [a["text"] for u in v.get("waitly") or [] for a in (wpages.get(u) or {}).get("addresses") or []]
    if inname and not set(inname) & set(mine):
        # adressen er en anden gade end den i navnet (administrator eller fejl i kilden): brug Waitlys adresse på
        # navnets gade, hvis den findes ("A/B A.F. Beyersvej 17" lå på Bobakken 2)
        alt = next((t for t in waddr if any(street_numbers(t).get(k, set()) & n for k, n in inname.items())), None)
        if alt:
            r["ad"] = ad = ADDR_FLOOR.sub("", alt)
            r["zip"] = z = zip_of(alt) or z
    hit = adresser.find(ad, z, area)
    if hit and not hit[1]:
        hit = adresser.find(name, z, area) or hit
    if hit:
        r["c"], r["geo"] = hit[0], "adresse" if hit[1] else "gade"
    else:
        wc = waitly_coord(r, v, wpages)
        hit = adresser.find(name, z, area)
        mid = adresser.find_street(ad, z, area) or adresser.find_street(name, z, area)
        if wc and 55.6 < wc[0] < 55.75 and 12.44 < wc[1] < 12.66:
            r["c"], r["geo"] = wc, "waitly"
        elif hit:
            r["c"], r["geo"] = hit[0], "adresse" if hit[1] else "gade"
        elif mid:
            r["c"], r["geo"] = mid, "gade"
        elif r.get("c"):
            r["geo"] = "seed"
    if r.get("c") and not (55.6 < r["c"][0] < 55.75 and 12.44 < r["c"][1] < 12.66):
        r["c"] = None  # uden for området: placeres omtrentligt af interp_coords
    if r.get("admin_addr"):
        r["geo"] = "admin"
        r["note"] = (r["note"] + " Adressen er administratorens; foreningens egen adresse kendes ikke.").strip()


def run(args=None) -> list[dict]:
    base = load_records()
    val = load_json("validated.json", {}) or {}
    wpages = {e["url"]: e for e in (load_json("waitly.json", []) or []) if e.get("url")}
    st = stations()
    out = []
    for r0 in base:
        r = {k: v for k, v in r0.items() if not k.startswith("ab_") and k not in ("candidates",)}
        v = val.get(str(r["id"])) or {}
        # ---- status: KUN fra Waitly (via validering)
        s = v.get("s") or "nv"
        r["s"] = s
        r["acc"] = v.get("acc") or "alle"
        r["home"] = v.get("home") or None  # foreningens egen hjemmeside (kun som link, aldrig statuskilde)
        r["home_uv"] = bool(r["home"]) and not v.get("home_ok")  # ingen har bekræftet, at siden er den rigtige forening
        r["home_adm"] = on_host(r["home"], ADMIN_SITE)  # siden ligger hos administratoren
        r["lists"] = v.get("lists") or []
        r["vurl"], r["vq"], r["vdate"] = None, None, None
        if s in ("open", "closed"):
            r["vurl"], r["vq"], r["vdate"] = v.get("url"), v.get("vq"), v.get("vdate")
            r["src"] = f"Waitly · aflæst {dk(r['vdate'])}"
        elif v.get("url"):
            r["vurl"], r["vdate"] = v["url"], v.get("vdate")
            r["src"] = (f"Waitly er uklar om tilmelding · aflæst {dk(r['vdate'])}" if (v.get("rule") or "").startswith("Waitly er uklar")
                        else f"Foreningen har ingen ventelister på Waitly · aflæst {dk(r['vdate'])}")
        elif v.get("conflict"):
            r["src"] = "Flere Waitly-sider for foreningen viser forskellig status"
        else:
            r["src"] = "Ikke fundet på Waitly"
        # ---- noter: kun fra pipelinen. Prototypens håndskrevne noter er udokumenterede og modsagde ofte
        # status ("Kun intern venteliste" på en åben liste), så de vises ikke.
        r["acc_why"] = v.get("acc_why") if s == "open" else None
        notes = [r0.get("note") if r0.get("ny_kilde") == "waitly" else "", v.get("note") or ""]
        if s == "nv" and not r["vurl"]:
            notes.append("Status er ikke oplyst, fordi foreningen ikke er fundet på Waitly" + ((" – se foreningens side hos administratoren." if r["home_adm"] else " – se foreningens egen hjemmeside.") if r["home"] else "."))
        r["note"] = " ".join(x for x in notes if x).strip()
        # ---- link u: tilmelding (åben) eller Waitly-siden; ellers foreningens egen hjemmeside
        u = (v.get("signup") if s == "open" else None) or r["vurl"] or r["home"]
        hu = host_of(u or "")
        if u and any(hu == x or hu.endswith("." + x) for x in NEVER_SOURCE):
            u = None
        r["u"] = u or None
        # ---- fakta. Alt om ventelisten (antal, ventetid) kommer KUN fra Waitly
        f = v.get("facts") or {}
        r["L"] = f.get("L")
        r["wait"] = f.get("wait")
        r["wy"] = wait_years(r["wait"])
        r["price"] = f.get("price")
        # boliger: Waitly før prototypen før foreningens egen side (fritekst)
        r["h"] = f.get("h_waitly") or r.get("h") or f.get("h")
        if r["h"] is not None and not 2 <= r["h"] <= 2000:
            r["h"] = None
        # gebyr: Waitlys tekst, ellers et tidligere oplyst beløb, der markeres som ubekræftet
        old = re.sub(r"\s+", " ", r.get("fee") or f.get("fee") or "").strip()
        if len(old) > 45 or not re.search(r"\d|gratis", old, re.I):
            old = ""  # løsrevne sætninger
        r["fee"], r["fee_w"] = f.get("fee_waitly") or old, bool(f.get("fee_waitly"))
        if f.get("desc") and not r.get("desc"):
            r["desc"] = shorten(re.sub(r"\s+", " ", f["desc"]).strip(), 600)
        r["st"] = year(f.get("founded"), 1850)  # stiftet (foreningen) er ikke byggeår (ejendommen)
        r["yr"] = year(r.get("yr"))
        # ---- geo
        r["zip"] = r.get("zip") or zip_of(r.get("ad"))
        locate(r, v, wpages)
        for k in ("h", "L", "sold", "wait", "price", "yr", "m2", "pets", "sun", "desc", "wy"):
            r.setdefault(k, None)
        for k in ("alt", "el", "gard"):
            r.setdefault(k, 0)
        r["desc"] = r.get("desc") or ""
        out.append(r)
    merge_facilities(out, val)
    for r in out:
        facilities_from_desc(r)
    interp_coords(out)
    for r in out:
        n, d = nearest(st, r["c"][0], r["c"][1])
        r["ms"], r["md"] = n, d
        r.pop("src_old", None)
    # sorter: bydel som prototypen (Frederiksberg først), dernæst navn
    # flere foreninger med samme kildeside (fx Sundbyvester 92 og 93): gør det synligt
    by_url = {}
    for r in out:
        if r.get("vurl") and r["s"] in ("open", "closed"):
            by_url.setdefault(r["vurl"].rstrip("/"), []).append(r)
    for grp in by_url.values():
        if len(grp) > 1:
            for r in grp:
                others = ", ".join(o["n"] for o in grp if o is not r)
                r["note"] = (r.get("note", "") + f" Samme ventelisteside er også kilde til status for {others}.").strip()
    save_json("recs.json", out)
    from build_web import build_html, make_meta
    from kml import build_kml

    meta = make_meta(out)
    build_html(out, meta, os.path.join(WEB, "index.html"))
    build_kml(out, meta, os.path.join(WEB, "andelsforeninger.kml"))
    from collections import Counter

    c = Counter(r["s"] for r in out)
    print(f"build: {len(out)} foreninger · open {c['open']} · closed {c['closed']} · nv {c['nv']} → data/recs.json, web/index.html, web/andelsforeninger.kml")
    return out


if __name__ == "__main__":
    run()
