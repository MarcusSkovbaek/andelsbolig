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
import datetime
import html as html_mod
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
from classify import NOT_ANDEL_RX, name_key, street_numbers  # noqa: E402
from common import fold  # noqa: E402

SITEMAP = "https://waitly.eu/__sitemap__/da.xml"
PATH_RE = re.compile(r"^https://waitly\.eu/da/foreninger/(\d{4})-([^/]+)/([^/?#]+)/?$")
NEW_ID_BASE = 5000  # nye foreninger fra Waitly: id = 5000 + Waitlys company-id (stabilt)


# ---------------------------------------------------------------- sitemap
def kbh_zip(z: int | None) -> bool:
    return z is not None and common.area_for_zip(z) is not None


ANY_PATH_RE = re.compile(r"^https://waitly\.eu/da/foreninger/([^/]+)/([^/?#]+)/?$")


def sitemap_paths(xml: str) -> list[str]:
    """Alle Waitly-sider, der kan ligge i København/Frederiksberg: dem med et postnummer i området og dem uden
    brugbart postnummer i adressen (/koebenhavn-k/…, /unlocated/…, /1754/…). De sidste sorteres fra efter
    adressen på selve siden (in_area)."""
    out = set()
    for loc in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml or ""):
        any_, m = ANY_PATH_RE.match(loc), PATH_RE.match(loc)
        if any_ and (kbh_zip(int(m.group(1))) if m else True):
            out.add(loc.rstrip("/"))
    return sorted(out)


def other_paths(xml: str) -> list[str]:
    """Sider under andre postnumre. Enkelte københavnske foreninger ligger forkert på Waitly
    (fx Boligforeningen Sønder Boulevard under /2740-skovlunde/), så de kontrolleres på skift."""
    all_ = {loc.rstrip("/") for loc in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml or "") if ANY_PATH_RE.match(loc)}
    return sorted(all_ - set(sitemap_paths(xml)))


def in_area(e: dict) -> bool:
    """Ligger foreningen i København/Frederiksberg? Webadressens postnummer eller mindst halvdelen af adresserne."""
    if kbh_zip(e.get("area_zip")):
        return True
    zs = addr_zips(e)
    return bool(zs) and 2 * sum(kbh_zip(z) for z in zs) >= len(zs)


def addr_zips(e: dict) -> list[int]:
    out = []
    for a in e.get("addresses") or []:
        z = str(a.get("zip") or "")
        m = None if z.isdigit() else re.search(r"\b(\d{4})\s+[A-ZÆØÅ]", a.get("text") or "")
        if z.isdigit() or m:
            out.append(int(z) if z.isdigit() else int(m.group(1)))
    return out


# ---------------------------------------------------------------- side → struktur
def _nuxt(html: str):
    m = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', html or "", re.S)
    try:
        return json.loads(m.group(1)) if m else None
    except ValueError:
        return None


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


def shorten(t: str, n: int) -> str:
    """Afkort ved en sætnings- eller ordgrænse – aldrig midt i et ord."""
    if len(t) <= n:
        return t
    cut = t[:n]
    k = max(cut.rfind(". "), cut.rfind("! "))
    return cut[:k + 1] if k > n * 0.6 else cut.rsplit(" ", 1)[0] + " …"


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
    website, units, founded = None, None, None
    for det in comp.get("details") or []:
        if not isinstance(det, dict):
            continue
        if det.get("name") == "Hjemmeside":
            website = det.get("link") or det.get("description")
        if det.get("name") == "Stiftelsesår":
            m = re.search(r"\d{4}", str(det.get("description") or ""))
            founded = int(m.group(0)) if m else None
        if det.get("name") == "Antal enheder":
            m = re.search(r"(\d+)", det.get("description") or "")
            units = int(m.group(1)) if m else None
    lists = []
    for li in comp.get("lists") or []:
        if not isinstance(li, dict):
            continue
        sg = li.get("signups") if isinstance(li.get("signups"), dict) else {}
        if not isinstance(li.get("public_signup"), (bool, int)):
            return None  # ukendt format: hellere en læsefejl (datakontrollen stopper) end en forkert "lukket"
        lists.append({"id": li.get("id"), "name": (li.get("name") or "").strip(), "total": sg.get("total"),
                      "active": sg.get("active"), "passive": sg.get("passive"), "public": bool(li.get("public_signup"))})
    m = PATH_RE.match(url)
    desc = html_mod.unescape(re.sub(r"<[^>]+>", " ", comp.get("description") or ""))
    desc = re.sub(r"\s+", " ", desc).strip()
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
        "founded": founded or seo.get("founded"),
        "wait": ((comp.get("filters") or {}).get("estimated_waiting_time") if isinstance(comp.get("filters"), dict) else None),
        "lists": lists,
        # den synlige knap på siden (vises kun, når tilmelding er mulig)
        "button": bool(re.search(r">\s*Tilmeld dig listen\s*<", html or "")),
        "req": text_requirement(desc),
        "fee": text_fee(desc),
        "price": price_text(comp.get("stats")),
        "desc": shorten(desc, 800),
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


_LIST_WORD = re.compile(r"list|intern|ekstern|offentlig|relation|famil|børn|barn|indstil|anbefal|bytte|sammenlæg", re.I)


def _ln(li: dict) -> str:
    """Listens navn uden foreningens navn foran: "A/B Thor - Ekstern venteliste" → "Ekstern venteliste".
    "Intern venteliste - små lejligheder" beholdes helt, for dér er det første led selve listetypen."""
    name = (li.get("name") or "").strip()
    while True:
        m = re.match(r"^(.*?)\s[-–]\s+(.+)$", name)
        if not m or _LIST_WORD.search(m.group(1)) or not _LIST_WORD.search(m.group(2)):
            return name
        name = m.group(2).strip()


def list_kind(name: str) -> str:
    n = _ln({"name": name})
    for k, rx in LIST_KIND:
        if rx.search(n):
            return k
    return "alle"


# Krav i Waitly-sidens egen beskrivelse, som er strengere end listens navn ("Ekstern venteliste", men
# "OBS. Dette er en relationsliste"). Kun entydige formuleringer om at blive skrevet op tæller.
ACC_TEXT = [
    ("indstilling", re.compile(
        r"skal (?:i stedet )?(?:indstilles|anbefales) af en (?:andelshaver|beboer|medlem)[^.]{0,80}opskrevet på (?:den eksterne )?ventelisten?"
        r"|kun blive (?:opskrevet|skrevet op)[^.]{0,80}(?:indstil|anbefal)", re.I)),
    ("relation", re.compile(
        r"(?:dette er|her er tale om) en relations(?:vente)?liste"
        r"|(?:ikke opskrivi?n?i?ng på venteliste|kun (?:blive )?(?:opskrevet|skrevet op))[^.]{0,80}relation"
        r"|skal (?:man|du) (?:have en relation|kende nogen)|at (?:man|du) skal (?:have en relation|kende nogen)"
        r"|på ekspektancelisten kan optages børn", re.I)),
]


_FEE = re.compile(r"koster\s+(?:pt\.?\s*)?(?:kr\.?\s*(\d{2,4})|(\d{2,4})\s*kr\b)\.?(?P<per>[^.]{0,3}år|\s*pr\.?\s*år|\s*om\s+året)?", re.I)


def price_text(stats: dict | None) -> str | None:
    """"0,75–3,24 mio. kr. · 2.430–12.313 kr./md." ud fra Waitlys tal for foreningens boliger."""
    p = (stats or {}).get("price") or {}

    def span(d, f):
        a, b = (d or {}).get("min"), (d or {}).get("max")
        a, b = a or b, b or a
        return None if not a else f(a) if f(a) == f(b) else f"{f(min(a, b))}–{f(max(a, b))}"
    one = span(p.get("onetime"), lambda x: f"{x / 1e6:.2f}".replace(".", ","))
    rec = span(p.get("recurring"), lambda x: f"{round(x):,}".replace(",", "."))
    return " · ".join(x for x in (one and one + " mio. kr.", rec and rec + " kr./md.") if x) or None


def text_fee(desc: str) -> str | None:
    """Gebyr for at stå på ventelisten, når Waitly-teksten oplyser det ("Det koster 250 kr./år")."""
    m = _FEE.search(desc or "")
    return f"{m.group(1) or m.group(2)} kr." + ("/år" if m.group("per") else "") if m else None


def text_requirement(desc: str) -> dict | None:
    """{acc, quote}: krav for at komme på listen, som står i beskrivelsen på Waitly (ordret sætning)."""
    for acc, rx in ACC_TEXT:
        m = rx.search(desc or "")
        if m:
            start = [x.end() for x in re.finditer(r"[.!?:○]\s+(?=[A-ZÆØÅ0-9])|\b\d\.\d\s+", desc[:m.start() + 1])]
            e = re.search(r"[.!?](?=\s+(?:[A-ZÆØÅ0-9○]|$)|$)", desc[m.end():])
            q = desc[start[-1] if start else 0: m.end() + (e.start() if e else 0)].strip()
            return {"acc": acc, "quote": q if len(q) <= 220 else q[:217].rsplit(" ", 1)[0] + " …"}
    return None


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
        acc, req = kinds[0], e.get("req")
        if req and ACC_ORDER.index(req["acc"]) > ACC_ORDER.index(acc):
            acc = req["acc"]
            out["acc_why"] = req["quote"]
        out.update(s="open", acc=acc, signup=e.get("signup_url"), vq=vq[:110],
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
    a0 = next((a for a in e["addresses"] if any(kbh_zip(z) for z in addr_zips({"addresses": [a]}))), None) \
        or (e["addresses"][0] if e["addresses"] else {})
    z = int(a0["zip"]) if str(a0.get("zip") or "").isdigit() else (addr_zips(e) or [e.get("area_zip")])[0]
    ad = a0.get("text") or ""
    ad = re.sub(r",\s*(?:st|kl|\d{1,2})\.?(?:\s*(?:th|tv|mf|\d+))?\.?(?=,)", "", ad)  # uden etage
    c = [round(float(a0["lat"]), 6), round(float(a0["lng"]), 6)] if a0.get("lat") and a0.get("lng") else None
    return {
        "id": NEW_ID_BASE + int(e["company_id"]),
        "n": e["name"], "ad": ad, "a": common.area_for_zip(z), "zip": z, "c": c, "geo": "waitly" if c else None,
        "h": e.get("units"), "u": e.get("website"), "note": "", "ny": True, "ny_kilde": "waitly",
    }


def load_overrides() -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for o in (common.load_json("overrides.json", {}) or {}).get("items", []):
        out.setdefault(int(o["id"]), []).append(o)
    return out


class DataGuard(SystemExit):
    """Aflæsningen ser forkert ud (fx nyt sideformat hos Waitly). Kørslen stoppes, før noget gemmes,
    så den sidst udgivne side bliver stående, og GitHub giver besked om den fejlede kørsel."""


OTHER_PER_RUN = 60  # ca. 800 sider / 60 = alle set på en uge med to kørsler om dagen
GONE_DAYS = 2  # så længe skal en side svare 404, før foreningen mister sin status
KEEP_DAYS = 14  # så længe bruges den seneste gode aflæsning af en side, der ikke kan hentes


def _age_days(ts: str | None) -> float:
    try:
        return (datetime.date.fromisoformat(common.TODAY) - datetime.date.fromisoformat((ts or "")[:10])).days
    except ValueError:
        return 9999


def read_page(u: str, prev: dict | None) -> tuple[dict | None, str | None]:
    """(aflæsning, fejl). Kan siden ikke hentes eller forstås, bruges den seneste gode aflæsning med sin
    egen dato (højst KEEP_DAYS). 404/410 betyder, at siden er nedlagt, og så bruges den ikke."""
    f = common.fetch(u)
    final = (f.get("final_url") or u).rstrip("/")
    if not ANY_PATH_RE.match(final):
        final = u
    e = parse_page(f.get("html") or "", final) if f.get("status") == 200 else None  # flyttet side: den nye adresse er kilden
    if e and not (f.get("stale") and _age_days(f.get("fetched")) > KEEP_DAYS):
        e["fetched"] = f.get("fetched")
        return e, f.get("stale")
    err = f.get("error") or (f"HTTP {f['status']}" if f.get("status") not in (None, 200) else "ingen strukturerede data")
    if prev and f.get("status") in (404, 410):
        gone = prev.get("gone_since") or common.TODAY  # et enkelt 404 kan være en fejl: først slettet efter GONE_DAYS
        return (dict(prev, gone_since=gone) if _age_days(gone) < GONE_DAYS else None), err
    if prev and _age_days(prev.get("fetched")) <= KEEP_DAYS:
        return prev, err
    return None, err


def unique(entries: list[dict]) -> list[dict]:
    """Én post pr. Waitly-forening: skifter en side adresse, kan både den gamle og den nye være i listen."""
    out: dict = {}
    for e in entries:
        k = e.get("company_id") or e["url"]
        if k not in out or (not e.get("gone_since"), e.get("fetched") or "") > (not out[k].get("gone_since"), out[k].get("fetched") or ""):
            out[k] = e
    return list(out.values())


def check(entries: list[dict], prev: list[dict], failed: list[dict]) -> None:
    """Stop, hvis Waitly-aflæsningen er brudt sammen i forhold til sidst."""
    if os.environ.get("ANDEL_ACCEPT"):
        return
    if len(failed) > max(10, 0.1 * (len(entries) + len(failed))):
        raise DataGuard(f"STOP: {len(failed)} Waitly-sider kunne ikke læses, fx {failed[0]}. Intet er ændret.")

    def n(es, f):
        return sum(1 for e in es if f(e))

    for what, f in (("foreninger", lambda e: True), ("sider med ventelister", lambda e: bool(e.get("lists"))),
                    ("åbne", lambda e: waitly_status(e)["s"] == "open"), ("lukkede", lambda e: waitly_status(e)["s"] == "closed"),
                    ("sider med adresse", lambda e: bool(e.get("addresses")))):
        a, b = n(prev, f), n(entries, f)
        # flere lukkede lister er normalt; et formatskifte ses også på de øvrige tal
        change = a - b if what == "lukkede" else abs(a - b)
        if a >= 10 and change > max(15, 0.15 * a):
            raise DataGuard(f"STOP: antal {what} på Waitly ændrede sig fra {a} til {b} på én kørsel. Har Waitly ændret sideformat? "
                            "Intet er ændret. Er det rigtigt, så kør med --accept.")


def run(args=None) -> None:
    limit = getattr(args, "limit", None)
    old = common.load_json("waitly.json", []) or []
    prev = {e["url"]: e for e in old}
    r = common.fetch(SITEMAP, max_age_days=1)
    paths = sitemap_paths(r.get("html") or "")
    if not paths:
        print(f"  ! sitemap kunne ikke hentes ({r.get('error')}); bruger {len(prev)} kendte sider")
    # kendte sider, der mangler i sitemappet, læses stadig: en nedlagt side svarer 404
    paths = set(paths) | set(prev)
    # på skift: de OTHER_PER_RUN sider uden for området, der er længst tid siden kontrolleret
    seen = common.load_json("waitly_udenfor.json", {}) or {}
    other = [u for u in other_paths(r.get("html") or "") if u not in paths]
    seen = {u: seen.get(u, "") for u in other} if other else seen
    paths |= set(sorted(other, key=lambda u: (seen[u], u))[:0 if limit else OTHER_PER_RUN])
    paths = sorted(paths)
    if limit:
        paths = paths[:limit]
    entries, failed, outside = [], [], 0
    for i, u in enumerate(paths, 1):
        e, err = read_page(u, prev.get(u))
        if u in seen:
            seen[u] = common.TODAY
        if e and not in_area(e):
            outside += 1
            continue
        if e:
            entries.append(e)
        if err:
            failed.append({"url": u, "error": err, "kept": (e or {}).get("fetched")})
        if i % 50 == 0:
            print(f"  {i}/{len(paths)} Waitly-sider", flush=True)
    entries = unique(entries)
    if not limit:
        check(entries, old, failed)
    common.save_json("waitly.json", entries)
    common.save_json("waitly_udenfor.json", seen)
    recs = common.load_base()
    m = match(entries, recs, load_overrides())
    new = []
    taken = {r["id"] for r in recs}
    import difflib
    bare = [(r, _bare(r.get("n") or "")) for r in recs]
    for e in m["unmatched"]:
        if not e.get("company_id") or not (e["addresses"] or e["lists"]):
            continue
        if NOT_ANDEL_RX.search(e["name"]):
            continue  # ejerforening, gårdlaug o.l.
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
    print(f"waitly: {len(paths) - outside} sider i Kbh/Frb (+{outside} uden for området), {len(entries)} læst ({cust} med ventelister), {len(failed)} fejlede; "
          f"{sum(1 for k in m['links'] if int(k) < NEW_ID_BASE)} foreninger tilknyttet, {len(new)} nye fra Waitly, {len(m['review'])} til gennemgang")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    run(ap.parse_args())
