#!/usr/bin/env python3
"""Trin 'waitly': Waitly er den ENESTE kilde til ventelistestatus.

1. Henter Waitly-sitemappet og ALLE foreningssider i Københavns og Frederiksbergs postnumre
   (waitly.eu; app.waitly.dk hentes aldrig). Højst 1 kald/s, robots.txt respekteres.
2. Læser sidens strukturerede data (__NUXT_DATA__): navn, alle adresser med koordinater,
   hjemmeside, antal enheder, ventelister med antal opskrivninger og om listen er åben for
   offentlig tilmelding (public_signup), samt foreningens tilmeldingslink.
3. Knytter hver Waitly-forening til en forening i datasættet efter navn og adresse/husnummer
   (tilknytningsreglen). Waitly-foreninger, der ikke findes i datasættet, tilføjes som nye.

Skriver data/waitly.json (siderne), data/waitly_match.json (tilknytninger, gennemgang)
og data/foreninger_waitly.json (nye foreninger fundet på Waitly).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
from classify import name_key, street_numbers  # noqa: E402
from common import fold  # noqa: E402

SITEMAP = "https://waitly.eu/__sitemap__/da.xml"
PATH_RE = re.compile(r"^https://waitly\.eu/da/foreninger/(\d{4})-([^/]+)/([^/?#]+)/?$")
NEW_ID_BASE = 5000  # nye foreninger fra Waitly: id = 5000 + Waitlys company-id (stabilt)


# ---------------------------------------------------------------- sitemap
def kbh_zip(z: int | None) -> bool:
    return z is not None and common.area_for_zip(z) is not None


def sitemap_paths(xml: str) -> list[str]:
    out = set()
    for loc in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml or ""):
        m = PATH_RE.match(loc)
        if m and kbh_zip(int(m.group(1))):
            out.add(loc.rstrip("/"))
    return sorted(out)


# ---------------------------------------------------------------- side → struktur
def _nuxt(html: str):
    m = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', html or "", re.S)
    return json.loads(m.group(1)) if m else None


def _resolve(d: list, v, depth: int = 0):
    """Nuxt-payload: værdier er indeks i en flad liste; Reactive/Ref-indpakning fjernes."""
    if depth > 8:
        return None
    if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < len(d):
        x = d[v]
        if isinstance(x, dict):
            return {k: _resolve(d, vv, depth + 1) for k, vv in x.items()}
        if isinstance(x, list):
            if x and x[0] in ("Reactive", "ShallowReactive", "Ref", "ShallowRef", "EmptyRef", "Set", "Map"):
                return _resolve(d, x[1], depth + 1) if len(x) > 1 else None
            return [_resolve(d, i, depth + 1) for i in x]
        return x
    return v


def parse_page(html: str, url: str) -> dict | None:
    d = _nuxt(html)
    if not d:
        return None
    comp = None
    for i, x in enumerate(d):
        if isinstance(x, dict) and "area_slug" in x and "lists" in x and "name" in x:
            comp = _resolve(d, i)
            break
    if not comp:
        return None
    seo = None
    for i, x in enumerate(d):
        if isinstance(x, dict) and "company_id" in x and "signup_url" in x:
            seo = _resolve(d, i)
            break
    seo = seo or {}
    addrs = []
    for a in comp.get("addresses") or []:
        if isinstance(a, dict) and a.get("input_address_text"):
            addrs.append({"text": a["input_address_text"].strip(), "zip": a.get("zip"), "lat": a.get("lat"), "lng": a.get("lng")})
    main = comp.get("address") if isinstance(comp.get("address"), dict) else {}
    if main.get("input_address_text") and not any(a["text"] == main["input_address_text"].strip() for a in addrs):
        addrs.insert(0, {"text": main["input_address_text"].strip(), "zip": main.get("zip"), "lat": main.get("lat"), "lng": main.get("lng")})
    website, units = None, None
    for det in comp.get("details") or []:
        if not isinstance(det, dict):
            continue
        if det.get("name") == "Hjemmeside":
            website = det.get("link") or det.get("description")
        if det.get("name") == "Antal enheder":
            m = re.search(r"(\d+)", det.get("description") or "")
            units = int(m.group(1)) if m else None
    lists = []
    for li in comp.get("lists") or []:
        if not isinstance(li, dict):
            continue
        sg = li.get("signups") if isinstance(li.get("signups"), dict) else {}
        lists.append({"id": li.get("id"), "name": (li.get("name") or "").strip(), "total": sg.get("total"),
                      "active": sg.get("active"), "passive": sg.get("passive"), "public": bool(li.get("public_signup"))})
    m = PATH_RE.match(url)
    return {
        "url": url.rstrip("/"),
        "company_id": comp.get("id"),
        "name": (comp.get("name") or "").strip(),
        "area_zip": int(m.group(1)) if m else None,
        "type": comp.get("type"),  # "customer" = foreningen bruger Waitly til ventelisten
        "company_type": comp.get("company_type"),  # "cooperative_association" = andelsboligforening
        "signup_url": comp.get("sign_up_url") or seo.get("signup_url"),
        "waitinglist_id": seo.get("waitingslist_id"),
        "addresses": addrs,
        "website": website,
        "units": units,
        "founded": seo.get("founded"),
        "wait": ((comp.get("filters") or {}).get("estimated_waiting_time") if isinstance(comp.get("filters"), dict) else None),
        "lists": lists,
        # den synlige knap på siden (vises kun, når tilmelding er mulig)
        "button": bool(re.search(r">\s*Tilmeld dig listen\s*<", html or "")),
        "desc": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", comp.get("description") or "")).strip()[:800],
    }


# ---------------------------------------------------------------- status (KUN fra Waitly)
# Listetype ud fra listens navn → hvem kan skrive sig op på den
LIST_KIND = [
    ("indstilling", re.compile(r"indstil|anbefal", re.I)),
    ("relation", re.compile(r"relation|famil|børn|barn|samboende|samlever|fælles\s+husstand|skil+smisse|pårørende|fraflytte", re.I)),
    ("beboere", re.compile(r"intern|beboer|medlem|andelshaver|bytte|sammenlægning|erhverv|lejer", re.I)),
    ("alle", re.compile(r"ekstern|offentlig|generel|almindelig|åben|venteliste|liste", re.I)),
]
ACC_ORDER = ["alle", "relation", "indstilling", "beboere"]


def list_kind(name: str) -> str:
    n = re.sub(r"^.*?\s[-–]\s", "", name or "")  # "A/B Thor - Ekstern venteliste" → "Ekstern venteliste"
    for k, rx in LIST_KIND:
        if rx.search(n):
            return k
    return "alle"


def _ln(li: dict) -> str:
    return re.sub(r"^.*?\s[-–]\s", "", li["name"]).strip()


def waitly_status(e: dict) -> dict:
    """Status ud fra Waitly-sidens strukturerede data.

    open   : foreningen har et tilmeldingslink, og mindst én liste er åben for offentlig tilmelding
             (Waitly viser da knappen "Tilmeld dig listen"). acc = hvem den åbne liste er for.
    closed : Waitly viser foreningens ventelister, men ingen er åben for tilmelding, og der er intet tilmeldingslink.
    nv     : foreningen har ingen ventelister på Waitly (kun en profilside), eller data er selvmodsigende.
    """
    lists = e.get("lists") or []
    pub = [li for li in lists if li.get("public")]
    out = {"url": e["url"], "vdate": (e.get("fetched") or "")[:10] or None, "signup": None,
           "lists": [{"name": _ln(li), "kind": list_kind(li["name"]), "total": li.get("total"), "public": li.get("public")} for li in lists]}
    if not lists:
        out.update(s="nv", rule="ingen ventelister på Waitly", vq=None, acc="alle")
        return out
    btn = bool(e.get("button"))
    if pub and btn:
        kinds = sorted({list_kind(li["name"]) for li in pub}, key=ACC_ORDER.index)
        names = ", ".join(f"»{_ln(li)}«" for li in pub[:2])
        cnt = pub[0].get("total")
        vq = f"{names}{f' · {cnt} opskrivninger' if cnt is not None else ''} · »Tilmeld dig listen«"
        out.update(s="open", acc=kinds[0], signup=e.get("signup_url"), vq=vq[:110],
                   rule="Waitly: knappen »Tilmeld dig listen« vises, og listen er åben for tilmelding (" + ", ".join(_ln(li) for li in pub) + ")")
        return out
    if not pub and not btn:
        kinds = sorted({list_kind(li["name"]) for li in lists}, key=ACC_ORDER.index)
        names = ", ".join(f"»{_ln(li)}«" for li in lists[:3])
        out.update(s="closed", acc=kinds[0], vq=(names + " · ingen åben for tilmelding")[:110],
                   rule="Waitly: ventelisterne vises, men ingen er åben for tilmelding, og knappen »Tilmeld dig listen« vises ikke")
        return out
    why = "knappen »Tilmeld dig listen« vises, men ingen af de viste lister er åben for tilmelding" if btn else \
          "en liste er markeret åben, men knappen »Tilmeld dig listen« vises ikke"
    out.update(s="nv", acc="alle", vq=None, rule="Waitly er uklar: " + why)
    return out


def best_entry(entries: list[dict]) -> dict | None:
    """Flere Waitly-sider for samme forening: siden med ventelister vinder; er der flere med
    lister og forskellig status, er status uklar (nv)."""
    if not entries:
        return None
    with_lists = [e for e in entries if e.get("lists")]
    if not with_lists:
        return entries[0]
    st = {waitly_status(e)["s"] for e in with_lists}
    if len(st) > 1:
        return {"conflict": True, "entries": with_lists}
    return sorted(with_lists, key=lambda e: (e.get("type") != "customer", e["url"]))[0]


# ---------------------------------------------------------------- tilknytning
def _houses(*texts: str) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    for t in texts:
        for k, v in street_numbers(t or "").items():
            out.setdefault(k, set()).update(v)
    return out


_SUFFIX = re.compile(r"[\s,]+(?:andelsboligforening(?:en)?|a/b|abf?)\s*$", re.I)


def nk(name: str) -> str:
    """Sammenligningsnøgle for navne: name_key uden mellemrum ("Nørre Faber" = "NørreFaber",
    "Wilians Gård" = "Wiliansgaard") og uden "andelsboligforening" som efterled."""
    return re.sub(r"[^a-z0-9]", "", name_key(_SUFFIX.sub("", name or "")))


def _bare(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+", " ", name_key(_SUFFIX.sub("", name or "")))).strip()


def _toks(name: str) -> set[str]:
    return {t for t in _bare(name).split() if len(t) > 2 and t not in ("og", "af", "vej", "gade")}


def entry_houses(e: dict) -> dict[str, set[int]]:
    return _houses(e["name"], *[a["text"] for a in e["addresses"]])


def rec_houses(r: dict) -> dict[str, set[int]]:
    # en administrators adresse (nye foreninger fra Andelsbasen) er ikke foreningens adresse
    return _houses(r.get("n") or "", "" if r.get("admin_addr") else (r.get("ad") or ""))


def name_houses(name: str) -> dict[str, set[int]]:
    return _houses(name or "")


def _zips(e: dict) -> set[int]:
    z = {int(a["zip"]) for a in e["addresses"] if str(a.get("zip") or "").isdigit()}
    return z or ({e["area_zip"]} if e.get("area_zip") else set())


def score(e: dict, r: dict, eh=None, rh=None) -> tuple[int, str]:
    """Hvor sikkert hører Waitly-foreningen e til foreningen r? (point, begrundelse)

    Husnumre i et foreningsNAVN ("Bentzonsvej 17-19") er foreningens interval og skal passe.
    En enkelt adresse i datasættet er kun én opgang, og Waitlys adresse kan være en anden
    opgang, bestyrelsens eller administratorens adresse – den giver derfor ikke modstrid.

    4: samme navn OG samme gade+husnummer
    3: samme navn (inkl. tal) i samme bydel, eller samme gade+husnummer og navnene deler et ord
    2: samme gade+husnummer, men navnene deler intet ord (gennemgås manuelt)
    0: modstrid (husnumre i navnene på samme gade passer ikke) eller intet sammenfald
    """
    eh = eh if eh is not None else entry_houses(e)
    rh = rh if rh is not None else rec_houses(r)
    # gade i parentes i foreningens navn ("A/B Venneminde (Drejøgade)") skal stå på Waitly-siden
    par = re.findall(r"\(([^)]+)\)", r.get("n") or "")
    if par:
        page = fold(" ".join([e["name"], e.get("desc") or ""] + [a["text"] for a in e["addresses"]]))
        for q in par:
            if not re.search(r"\b" + re.escape(fold(q).strip()) + r"\b", page):
                return 0, f"gaden i navnets parentes ({q}) står ikke på Waitly-siden"
    # modstrid: husnummer-intervaller fra navnene (eller Waitly-adressen mod rec-navnet) på samme gade
    rn, en = name_houses(r.get("n") or ""), name_houses(e["name"])
    for k in set(rn) & set(eh):
        if rn[k] and eh[k] and not (rn[k] & eh[k]):
            return 0, f"husnummer passer ikke: {k} {sorted(rn[k])[:4]} mod Waitly {sorted(eh[k])[:4]}"
    for k in set(en) & set(rh):
        if en[k] and rh[k] and not (en[k] & rh[k]) and k in rn:
            return 0, f"husnummer passer ikke: {k}"
    hit = sorted(k for k in set(eh) & set(rh) if eh[k] & rh[k])
    ne = bool(nk(e["name"])) and nk(e["name"]) == nk(r.get("n") or "")
    rz = r.get("zip")
    ez = _zips(e)
    area_ok = (not rz) or (not ez) or any(common.area_for_zip(z) == common.area_for_zip(int(rz)) or z == int(rz) for z in ez)
    common_word = bool(_toks(e["name"]) & _toks(r.get("n") or "")) or any(k in rn for k in hit)
    if hit and ne:
        return 4, f"samme navn og samme gade/husnummer ({hit[0]})"
    if ne and area_ok:
        same_street = bool(set(eh) & set(rh))
        return 3, "samme navn i samme bydel" + ("" if same_street or not rh else " (Waitly viser en anden adresse, fx en anden opgang eller bestyrelsens adresse)")
    if hit and area_ok:
        if common_word:
            return 3, f"samme gade og husnummer ({hit[0]} {sorted(eh[hit[0]] & rh[hit[0]])[0]}) og fælles ord i navnet"
        return 2, f"samme gade og husnummer ({hit[0]}), men forskellige navne"
    if ne:
        return 2, "samme navn, men anden bydel"
    if _bare(e["name"]) and _bare(e["name"]) == _bare(r.get("n") or "") and area_ok and (set(eh) & set(rh)):
        return 2, "samme navn bortset fra husnumre, samme gade"
    return 0, ""


def match(entries: list[dict], recs: list[dict], ovr: dict[int, list[dict]] | None = None) -> dict:
    ovr = ovr or {}
    rejected = {(rid, o["url"].rstrip("/")) for rid, ol in ovr.items() for o in ol if o.get("action") == "reject_url"}
    forced = {(rid, o["url"].rstrip("/")) for rid, ol in ovr.items() for o in ol if o.get("action") in ("accept_url", "waitly_link")}
    rh = {r["id"]: rec_houses(r) for r in recs}
    by_street: dict[str, list[dict]] = {}
    by_name: dict[str, list[dict]] = {}
    for r in recs:
        for k in rh[r["id"]]:
            by_street.setdefault(k, []).append(r)
        by_name.setdefault(nk(r.get("n") or ""), []).append(r)
        by_name.setdefault("~" + _bare(r.get("n") or ""), []).append(r)
    links: dict[int, list[dict]] = {}
    review, unmatched = [], []
    for e in entries:
        eh = entry_houses(e)
        cands = {r["id"]: r for k in eh for r in by_street.get(k, [])}
        cands.update({r["id"]: r for r in by_name.get(nk(e["name"]), [])})
        cands.update({r["id"]: r for r in by_name.get("~" + _bare(e["name"]), [])})
        scored = []
        for rid, r in cands.items():
            if (rid, e["url"]) in rejected:
                continue
            p, why = score(e, r, eh, rh[rid])
            if (rid, e["url"]) in forced:
                p, why = 5, "manuelt godkendt"
            if p:
                scored.append((p, len(_toks(e["name"]) & _toks(r.get("n") or "")), rid, why))
        for rid in {rid for (rid, u) in forced if u == e["url"]} - {s[2] for s in scored}:
            scored.append((5, 0, rid, "manuelt godkendt"))
        scored.sort(reverse=True)
        # manuelt godkendte koblinger lægges OVENI den automatiske (dubletter i vores data deler én Waitly-side)
        manual = [s for s in scored if s[3] == "manuelt godkendt"]
        scored = [s for s in scored if s[3] != "manuelt godkendt"]
        for s in manual:
            links.setdefault(s[2], []).append({"url": e["url"], "p": s[0], "why": s[3]})
        strong = [s for s in scored if s[0] >= 3]
        if not strong:
            if manual:
                continue
            if scored:
                review.append({"url": e["url"], "name": e["name"], "addr": [a["text"] for a in e["addresses"]][:3],
                               "why": "kun svag tilknytning", "cands": [{"id": s[2], "p": s[0], "why": s[3]} for s in scored[:4]]})
            unmatched.append(e)
            continue
        top = strong[0]
        ties = [s for s in strong if s[0] == top[0] and s[1] == top[1]]
        chosen = ties if len(ties) > 1 else [top]
        if len(ties) > 1:
            review.append({"url": e["url"], "name": e["name"], "addr": [a["text"] for a in e["addresses"]][:3],
                           "why": "flere foreninger passer lige godt (alle tilknyttes)", "cands": [{"id": s[2], "p": s[0], "why": s[3]} for s in ties]})
        for s in chosen:
            links.setdefault(s[2], []).append({"url": e["url"], "p": s[0], "why": s[3]})
    return {"links": links, "review": review, "unmatched": unmatched}


def new_record(e: dict) -> dict:
    a0 = e["addresses"][0] if e["addresses"] else {}
    z = int(a0["zip"]) if str(a0.get("zip") or "").isdigit() else e.get("area_zip")
    ad = a0.get("text") or ""
    ad = re.sub(r",\s*(?:st|kl|\d{1,2})\.?(?:\s*(?:th|tv|mf|\d+))?\.?(?=,)", "", ad)  # uden etage
    c = [round(float(a0["lat"]), 6), round(float(a0["lng"]), 6)] if a0.get("lat") and a0.get("lng") else None
    return {
        "id": NEW_ID_BASE + int(e["company_id"]),
        "n": e["name"], "ad": ad, "a": common.area_for_zip(z), "zip": z, "c": c, "geo": "waitly" if c else None,
        "h": e.get("units"), "yr": e.get("founded"), "u": e.get("website"), "note": "", "ny": True, "ny_kilde": "waitly",
    }


def load_overrides() -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for o in (common.load_json("overrides.json", {}) or {}).get("items", []):
        out.setdefault(int(o["id"]), []).append(o)
    return out


def run(args=None) -> None:
    limit = getattr(args, "limit", None)
    r = common.fetch(SITEMAP, max_age_days=1)
    paths = sitemap_paths(r.get("html") or "")
    if not paths:  # sitemap utilgængeligt: brug den seneste liste
        paths = [e["url"] for e in common.load_json("waitly.json", []) or []]
        print(f"  ! sitemap kunne ikke hentes ({r.get('error')}); bruger {len(paths)} kendte sider")
    if limit:
        paths = paths[:limit]
    entries, failed = [], []
    for i, u in enumerate(paths, 1):
        f = common.fetch(u)
        e = parse_page(f.get("html") or "", u) if f.get("status") == 200 else None
        if e:
            e["fetched"] = f.get("fetched")
            entries.append(e)
        else:
            failed.append({"url": u, "error": f.get("error") or "ingen strukturerede data"})
        if i % 50 == 0:
            print(f"  {i}/{len(paths)} Waitly-sider", flush=True)
    common.save_json("waitly.json", entries)
    recs = common.load_json("foreninger.json", []) or []
    m = match(entries, recs, load_overrides())
    new = []
    taken = {r["id"] for r in recs}
    import difflib
    bare = [(r, _bare(r.get("n") or "")) for r in recs]
    for e in m["unmatched"]:
        if not e.get("company_id") or not (e["addresses"] or e["lists"]):
            continue
        nr = new_record(e)
        if not e["addresses"]:
            nr["note"] = "Waitly oplyser ingen adresse; placeringen på kortet er omtrentlig."
        if not e["lists"]:
            # profilside uden lister, hvis navn næsten svarer til en kendt forening i samme bydel
            # ("Virkliheden"/"Virkeligheden"): tilføjes ikke (giver ingen status, kun en mulig dublet)
            eb = _bare(e["name"])
            if any(b and difflib.SequenceMatcher(None, eb, b).ratio() >= 0.9 and r.get("a") == nr["a"] for r, b in bare):
                continue
        if nr["id"] in taken or not nr["a"]:
            continue
        new.append(nr)
        m["links"].setdefault(nr["id"], []).append({"url": e["url"], "p": 5, "why": "ny forening fundet på Waitly"})
    common.save_json("foreninger_waitly.json", new)
    common.save_json("waitly_match.json", {"links": {str(k): v for k, v in m["links"].items()}, "review": m["review"], "failed": failed})
    cust = sum(1 for e in entries if e["type"] == "customer" and e["lists"])
    print(f"waitly: {len(paths)} sider i Kbh/Frb, {len(entries)} læst ({cust} med ventelister), {len(failed)} fejlede; "
          f"{sum(1 for k in m['links'] if int(k) < NEW_ID_BASE)} foreninger tilknyttet, {len(new)} nye fra Waitly, {len(m['review'])} til gennemgang")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    run(ap.parse_args())
