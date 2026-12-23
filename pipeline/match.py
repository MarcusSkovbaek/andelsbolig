"""Trin 2: matching (deterministisk, intet netværk).

Input : data/recs_seed.json, data/foreninger_raw.json, data/waitly_paths.txt
Output: data/foreninger.json, data/candidates.json
Kør   : python3 pipeline/match.py [--limit N]   (--limit: kun de første N foreninger i kandidatlisten)
"""
from __future__ import annotations

import argparse
import collections
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
from classify import NOT_ANDEL_RX  # noqa: E402
from common import area_for_zip, fold, norm_addr, norm_name, slug_name  # noqa: E402

ADMIN_DOMAINS = (
    "probo.dk", "byogbolig.com", "byogbolig.dk", "flatr.dk", "dabea.dk", "housing.vg.dk", "vg.dk",
    "aeaforeninger.dk", "ejendomsadministration", "ejendomsadm", "ejendomsadministrationen",
    "bovia.dk", "domea.dk", "hjemmeside.dk", "jme.dk", "advokatgruppen", "foreningsportal", "beboer.",
    "boligadm", "danbolig-adm", "bestyrelsesportal",
)
# Aldrig kandidater (aggregatorer, sociale medier, banker, annoncer, registre …)
BAD_HOSTS = (
    "andelsbasen.dk", "ventelistevalg.dk", "app.waitly.dk", "mybanker.dk", "datacvr.virk.dk", "virk.dk",
    "plandata.dk", "commonstudios.dk", "facebook.com", "instagram.com", "linkedin.com", "youtube.com",
    "twitter.com", "x.com", "tiktok.com", "google.com", "google.dk", "goo.gl", "maps.app.goo.gl", "kbhbilleder.dk",
    "nykredit.dk", "jyskebank.dk", "danskebank.dk", "nordea.dk", "sydbank.dk", "lsb.dk", "totalkredit.dk",
    "realkredit.dk", "spar.dk", "bolighed.dk", "boligsiden.dk", "boliga.dk", "homestead.dk", "dba.dk",
    "doubleclick.net", "googleadservices.com", "bing.com", "wikipedia.org", "dawa.dk", "dataforsyningen.dk",
)
WAITLY_RE = re.compile(r"^https://waitly\.eu/da/foreninger/(\d{4})-([^/]+)/([^/?#]+)/?$")
ZIP_RE = re.compile(r"\b(\d{4})\b")


# ---------------------------------------------------------------- hjælpere
def host_of(url: str) -> str:
    try:
        return urllib.parse.urlparse(url).netloc.lower().split(":")[0]
    except Exception:
        return ""


def host_in(host: str, doms) -> bool:
    return any(host == d or host.endswith("." + d) for d in doms)


def clean_url(u: str) -> str:
    u = (u or "").strip()
    p = urllib.parse.urlparse(u)
    if p.scheme not in ("http", "https") or not p.netloc:
        return ""
    path = p.path.rstrip("/")
    return urllib.parse.urlunparse((p.scheme, p.netloc.lower(), path, "", p.query, ""))


def kind_of(url: str) -> str:
    h = host_of(url)
    if h == "waitly.eu" or h.endswith(".waitly.eu"):
        return "waitly"
    # hele domæner matches præcist (endelse), kun navnefragmenter uden TLD som delstreng
    if any((h == d or h.endswith("." + d)) if re.search(r"\.[a-z]{2,}$", d) else d in h for d in ADMIN_DOMAINS):
        return "admin"
    return "own"


def bad_url(url: str) -> bool:
    h = host_of(url)
    return (not h) or host_in(h, BAD_HOSTS)


def street_part(addr: str) -> str:
    """'Dr. Priemes Vej 7, 1854 Frederiksberg C' → 'Dr. Priemes Vej 7'."""
    return (addr or "").split(",")[0].strip()


def zip_of(addr: str) -> int | None:
    m = ZIP_RE.search(addr or "")
    return int(m.group(1)) if m else None


def tokens(s: str) -> list[str]:
    return s.split()


def street_and_numbers(norm: str) -> tuple[str, set[int]]:
    """Normaliseret tekst → (gadenavn før første tal, husnumre inkl. intervaller)."""
    toks = tokens(norm)
    street: list[str] = []
    i = 0
    while i < len(toks) and not toks[i][0].isdigit():
        street.append(toks[i])
        i += 1
    nums: list[int] = []
    for t in toks[i:]:
        m = re.match(r"^(\d+)", t)
        if m:
            nums.append(int(m.group(1)))
    out = set(nums)
    for a, b in zip(nums, nums[1:]):
        if a < b <= a + 60:
            out.update(range(a, b + 1))
    return " ".join(street), out


def without_numbers(norm: str) -> str:
    toks = [t for t in tokens(norm) if not t[0].isdigit() and t != "og"]
    return " ".join(toks)


def addr_key(addr: str) -> str:
    return norm_addr(street_part(addr))


def seed_zip(rec: dict) -> int | None:
    return zip_of(rec.get("ad") or "")


def area_of(rec_area: str | None, zip_: int | None) -> str | None:
    return area_for_zip(zip_) or rec_area


def zip_compatible(path_zip: int, f_zip: int | None, f_area: str | None) -> bool:
    pa = area_for_zip(path_zip)
    if f_zip is not None:
        return path_zip == f_zip or (pa is not None and pa == area_for_zip(f_zip))
    if f_area:
        return pa == f_area or (f_area.startswith("Frederiksberg") and pa and pa.startswith("Frederiksberg"))
    return True


# ---------------------------------------------------------------- Andelsbasen ↔ seed
def dedup_ab(raw: list[dict]) -> list[dict]:
    """Slå Andelsbasen-dubletter sammen (samme norm. adresse+navn; adresseløse rækker i en række med samme navn)."""
    by_key: dict[tuple[str, str], dict] = {}
    for x in raw:
        nn = norm_name(x["name"])
        z = x.get("zip") or zip_of(x.get("address") or "")
        x = dict(x, zip=z, _nn=nn, _ak=addr_key(x.get("address") or "") if z else "")
        by_key.setdefault((nn, x["_ak"]), x)
    # rækker uden rigtig adresse (ingen postnr) forsvinder, hvis der findes en række med samme navn og adresse
    named = {nn for (nn, ak) in by_key if ak}
    out: list[dict] = []
    for (nn, ak), x in by_key.items():
        if not ak and nn in named:
            # bevar evt. links hos den fulde række
            full = next(v for (n2, a2), v in by_key.items() if n2 == nn and a2)
            if not full.get("links") and x.get("links"):
                full["links"] = x["links"]
            continue
        out.append(x)
    return out



# ---------------------------------------------------------------- nye foreninger: dubletter og frasortering
_HOUSE_RX = re.compile(r"([A-Za-zÆØÅæøåé.\- ]{3,}?)\s+(\d{1,3})(?:\s*([A-Za-z])\b)?")


def _compact_name(n: str) -> str:
    return re.sub(r"[^a-z0-9]", "", fold(norm_name(n)))


def house_keys(text: str) -> set[tuple[str, int, str]]:
    """{(gade, nr, bogstav)} fra navn/adresse; intervaller udfoldes ("Bentzonsvej 38-44", "38 til 44")."""
    out: set[tuple[str, int, str]] = set()
    t = re.sub(r"\b(?:A/B|ABF|AB|A\.B\.|Andelsboligforeningen|Andelsboligforening)\b", " ", text or "", flags=re.I)
    for part in re.split(r"[/,;&]|\bog\b|\bm\.?\s?fl\.?", t):
        m = _HOUSE_RX.search(part)
        if not m:
            continue
        st = re.sub(r"[^a-z]", "", fold(m.group(1)).replace("alle", "alle"))
        if len(st) < 4 or re.search(r"matr|matrikel|nr$|blok", st):
            continue
        a = int(m.group(2))
        rng = re.search(r"\b%d\s*[A-Za-z]?\s*(?:-|–|til)\s*(\d{1,3})" % a, part)
        b = int(rng.group(1)) if rng and int(rng.group(1)) >= a else a
        for n in range(a, min(b, a + 40) + 1, 1 if b - a < 2 else 2):
            out.add((st[-12:], n, (m.group(3) or "").lower() if n == a else ""))
    return out


def same_house(k1: set, k2: set) -> bool:
    for (s1, n1, l1) in k1:
        for (s2, n2, l2) in k2:
            if s1 == s2 and n1 == n2 and not (l1 and l2 and l1 != l2):
                return True
    return False


def admin_addresses(ab: list[dict]) -> set[str]:
    """Adresser, der bruges af ≥ 3 forskellige foreninger i Andelsbasen = administratorkontorer."""
    names: dict[str, set[str]] = collections.defaultdict(set)
    for x in ab:
        if x.get("_ak"):
            names[x["_ak"]].add(x["_nn"])
    return {ak for ak, ns in names.items() if len(ns) >= 3}


def duplicate_of(x: dict, recs: list[dict]) -> dict | None:
    """Er Andelsbasen-rækken en forening, vi allerede har (anden stavning, dublet i Andelsbasen)?"""
    cn = _compact_name(x["name"])
    kx = house_keys(x["name"]) | house_keys(street_part(x.get("address") or ""))
    kname = house_keys(x["name"])
    for r in recs:
        if not zip_compatible(x["zip"], r.get("zip"), r.get("a")):
            continue
        cr = _compact_name(r["n"])
        if cn == cr or (x.get("ab_url") and x.get("ab_url") == r.get("ab_url")):
            return r
        kr = house_keys(r["n"]) | house_keys(street_part(r.get("ad") or ""))
        # samme gade+nr i navnet, eller samme adresse og navne der ligner hinanden
        if kname and same_house(kname, kr):
            return r
        if same_house(kx, kr) and (cn[:6] == cr[:6] or cn in cr or cr in cn):
            return r
        # navnet uden gade+nr ("matr. nr. 18 z") på præcis samme adresse som en kendt forening
        xh = house_keys(street_part(x.get("address") or ""))
        if not kname and (same_house(xh, house_keys(r["n"]))  # kendt forening er opkaldt efter adressen
                          or (same_house(xh, house_keys(street_part(r.get("ad") or ""))) and not x.get("_admin"))):
            return r
        # næsten samme navn ("Steen Blicher" / "Steen Blichers Hus") på samme gade
        # kun når navnene er uden tal, og forskellen er et ord (ikke "II"/"I" eller et tal)
        longer, shorter = (cn, cr) if len(cn) >= len(cr) else (cr, cn)
        rest = longer.replace(shorter, "", 1) if shorter in longer else ""
        if (min(len(cn), len(cr)) >= 8 and rest and not re.search(r"\d", cn + cr)
                and len(rest) >= 3 and not re.fullmatch(r"[ivx]+", rest)):
            sx = {k[0] for k in kx}
            if sx & {k[0] for k in kr}:
                return r
    return None


def merge(seed: list[dict], ab: list[dict]) -> tuple[list[dict], dict[int, dict]]:
    """Returnerer (foreninger, ab_by_id)."""
    recs = []
    for s in seed:
        r = dict(s)
        r["zip"] = seed_zip(s)
        recs.append(r)
    by_name: dict[str, list[dict]] = collections.defaultdict(list)
    by_addr: dict[str, list[dict]] = collections.defaultdict(list)
    for r in recs:
        by_name[norm_name(r["n"])].append(r)
        by_addr[addr_key(r.get("ad") or "")].append(r)

    ab_by_id: dict[int, dict] = {}
    new: list[dict] = []
    for x in ab:
        z = x.get("zip")
        xa = area_for_zip(z)
        hit = None
        for r in by_name.get(x["_nn"], []):
            if r["id"] in ab_by_id:
                continue
            if zip_compatible(z, r["zip"], r.get("a")) if z else True:
                hit = r
                break
        if hit is None and z:
            for r in by_addr.get(x["_ak"], []):
                if r["id"] not in ab_by_id and zip_compatible(z, r["zip"], r.get("a")):
                    hit = r
                    break
        if hit is not None:
            ab_by_id[hit["id"]] = x
            if hit["zip"] is None and z:
                hit["zip"] = z
            hit["ab_url"] = x["ab_url"]
            hit["ab_label"] = x.get("ab_label")
        elif z and 1800 <= z <= 2000:
            new.append(x)  # SPEC: alle foreninger på Frederiksberg
        elif z and (1000 <= z <= 1499 or z in (2100, 2200)) and (x.get("ab_label") or "").strip().lower() not in ("", "ingen oplysninger"):
            new.append(x)  # SPEC: Indre By, Østerbro, Nørrebro – kun med ventelisteoplysninger

    new.sort(key=lambda x: (fold(x["name"]), x["_ak"]))
    admin = admin_addresses(ab)
    skipped: dict[str, list[str]] = collections.defaultdict(list)
    kept: list[dict] = []
    for x in new:
        x = dict(x, _admin=x["_ak"] in admin)
        if NOT_ANDEL_RX.search(x["name"]):
            skipped["ikke andelsboligforening"].append(x["name"]); continue
        d = duplicate_of(x, recs + kept)
        if d is not None:
            skipped["dublet"].append(f"{x['name']} = {d['n']}"); continue
        if not re.match(r"\D", (x.get("address") or "").strip()):
            # ingen gadeadresse (postnummeret er ofte et årstal fra navnet, fx "Prag af 1983" → "1983 Frederiksberg C")
            m = re.search(r"([A-ZÆØÅ][^\d/,]*?(?:vej|gade|allé|alle|plads|stræde|vænge)\s\d{1,3}\s?[A-Za-z]?)\b", x["name"], re.I)
            if not m:
                skipped["ingen gadeadresse"].append(x["name"]); continue
            x = dict(x, address=m.group(1).strip())
            if duplicate_of(x, recs + kept) is not None:
                skipped["dublet"].append(x["name"]); continue
        kept.append(dict(x, n=x["name"], ad=x["address"], a=area_for_zip(x["zip"])))
    for k, v in skipped.items():
        print(f"  nye frasorteret ({k}): {len(v)}")
        if os.environ.get("ANDEL_VERBOSE"):
            for n in v:
                print("     -", n)
    # faste id'er pr. Andelsbasen-side (data/ids.json), så en ny forening ikke flytter de andres id'er
    ids = common.load_json("ids.json", None)
    if ids is None:
        ids = {r["ab_url"]: r["id"] for r in common.load_json("foreninger.json", []) or [] if r.get("ny") and r["id"] >= 1000}
    nid = max([999, *ids.values()])
    for x in kept:
        if x["ab_url"] not in ids:
            ids[x["ab_url"]] = max([999, *ids.values()]) + 1
        nid = ids[x["ab_url"]]
        z = x["zip"]
        ad, note = x["address"], ""
        name_streets = {k[0] for k in house_keys(x["name"])}
        addr_streets = {k[0] for k in house_keys(street_part(x["address"]))}
        if x["_ak"] in admin or (name_streets and addr_streets and not (name_streets & addr_streets)):
            hk = sorted(house_keys(x["name"]))
            m = re.search(r"([A-ZÆØÅ][^\d/,]*?\s\d{1,3}\s?[A-Za-z]?)\b", re.sub(r"^(?:A/B|ABF|AB)\s+", "", x["name"]))
            if hk and m:
                ad = m.group(1).strip()
                note = f"Andelsbasens adresse ({x['address'].split(',')[0]}) er administratorens; placering ud fra navnet."
            else:
                note = f"Andelsbasens adresse ({x['address'].split(',')[0]}) er formentlig administratorens; placeringen er usikker."
        r = {
            "n": x["name"], "ad": ad, "a": area_for_zip(z) or "Frederiksberg",
            "u": None, "fee": "", "h": x.get("homes"), "ms": None, "md": None, "m2": None,
            "note": note, "s": "nv", "src": "Ingen status kunne aflæses på en venteliste-side",
            "L": None, "sold": None, "wait": None, "price": None, "yr": None, "alt": 0, "el": 0, "gard": 0,
            "pets": None, "desc": "", "wy": None, "acc": "alle", "sun": None, "c": None,
            "vurl": None, "vq": None, "id": nid, "zip": z, "ab_url": x["ab_url"], "ab_label": x.get("ab_label"),
            "ny": True, "admin_addr": x["_ak"] in admin,
        }
        ab_by_id[nid] = x
        recs.append(r)
    common.save_json("ids.json", ids)
    return recs, ab_by_id


# ---------------------------------------------------------------- Waitly-kandidater
def load_waitly(paths: list[str]) -> list[dict]:
    out = []
    for p in paths:
        p = p.strip()
        m = WAITLY_RE.match(p)
        if not m:
            continue
        sn = slug_name(re.sub(r"^(a-b|ab|abf)-", "", m.group(3)))
        st, nums = street_and_numbers(sn)
        out.append({"url": clean_url(p), "zip": int(m.group(1)), "sn": sn, "street": st, "nums": nums, "bare": without_numbers(sn)})
    return out


def waitly_candidates(r: dict, wl: list[dict]) -> list[tuple[str, str]]:
    fz, fa = r.get("zip"), r.get("a")
    fn = norm_name(r["n"])
    fst, fnums = street_and_numbers(fn)
    ast, anums = street_and_numbers(norm_addr(street_part(r.get("ad") or "")))
    fbare = without_numbers(fn)
    out = []
    for w in wl:
        if not zip_compatible(w["zip"], fz, fa):
            continue
        why = None
        if w["sn"] == fn:
            why = "waitly-slug = foreningsnavn"
        elif w["street"] and fst and w["street"] == fst and (w["nums"] & fnums):
            why = f"samme gade ({fst}) og husnummer {sorted(w['nums'] & fnums)[0]}"
        elif fbare and w["bare"] == fbare and (w["nums"] or fnums):
            why = "navn ens bortset fra husnumre"
        elif w["street"] and ast and w["street"] == ast and (w["nums"] & anums) and not fst:
            why = f"samme gade/husnr som foreningens adresse ({ast})"
        elif w["street"] and ast and w["street"] == ast and (w["nums"] & anums) and fst == ast:
            why = "samme gade/husnr som foreningens adresse"
        if why:
            out.append((w["url"], f"waitly-sti: {why}"))
    return out


# ---------------------------------------------------------------- link-kandidater
def good_ab_links(links: list[dict]) -> list[tuple[str, str]]:
    out = []
    for l in links or []:
        u = clean_url(l.get("href", ""))
        if not u or bad_url(u):
            continue
        t = (l.get("text") or "").lower()
        h = host_of(u)
        k = kind_of(u)
        if k in ("waitly", "admin") or "hjemmeside" in t or h.replace("www.", "") in t.replace("www.", ""):
            out.append((u, "link fra Andelsbasen-detaljesiden" + (f" ({l['text'][:40]})" if l.get("text") else "")))
    return out


def seed_candidates(r: dict) -> list[tuple[str, str]]:
    out = []
    v = clean_url(r.get("vurl") or "")
    if v and not bad_url(v):
        out.append((v, "seedens vurl"))
    u = clean_url(r.get("u") or "")
    if u and not bad_url(u):
        out.append((u, "seedens u"))
    return out


# ---------------------------------------------------------------- run
def run(args) -> None:
    limit = getattr(args, "limit", None)
    seed = common.load_json("recs_seed.json", [])
    raw = common.load_json("foreninger_raw.json", [])
    with open(common.dpath("waitly_paths.txt"), encoding="utf-8") if os.path.exists(common.dpath("waitly_paths.txt")) else open(os.devnull) as f:
        paths = f.read().splitlines()
    wl = load_waitly(paths)

    ab = dedup_ab(raw)
    recs, ab_by_id = merge(seed, ab)
    recs.sort(key=lambda r: r["id"])
    common.save_json("foreninger.json", recs)

    cands = []
    kinds = collections.Counter()
    for r in recs:
        seen: dict[str, dict] = {}
        for url, why in (
            waitly_candidates(r, wl)
            + seed_candidates(r)
            + (good_ab_links(ab_by_id[r["id"]].get("links")) if r["id"] in ab_by_id else [])
        ):
            key = clean_url(url)
            if not key:
                continue
            if key in seen:
                if why not in seen[key]["why"]:
                    seen[key]["why"] += "; " + why
            else:
                seen[key] = {"url": key, "kind": kind_of(key), "why": why}
        lst = list(seen.values())
        for c in lst:
            kinds[c["kind"]] += 1
        cands.append({"id": r["id"], "n": r["n"], "ad": r.get("ad"), "a": r.get("a"), "zip": r.get("zip"), "candidates": lst})
    if limit:
        cands = cands[:limit]
    common.save_json("candidates.json", cands)

    n_with = sum(1 for c in cands if c["candidates"])
    print(f"match: {len(recs)} foreninger ({sum(1 for r in recs if r.get('ny'))} nye fra Andelsbasen, "
          f"{sum(1 for r in recs if r.get('ab_url'))} med ab_url); {n_with} med ≥1 kandidat; "
          f"kandidater pr. kind: {dict(kinds)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    run(ap.parse_args())
