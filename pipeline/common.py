"""Fælles hjælpefunktioner: stier, normalisering, høflig hentning med cache.

Webetik (SPEC.md):
- robots.txt respekteres pr. domæne.
- app.waitly.dk hentes aldrig.
- Højst 1 forespørgsel pr. sekund pr. domæne.
- Cachen gemmes med hentedato (data/cache/<sha1>.json).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.robotparser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(DATA, "cache")
WEB = os.path.join(ROOT, "web")

UA = "Mozilla/5.0 (compatible; andelsbolig-ventelister/1.0; personligt boligsoegningsvaerktoej)"
ROBOTS_TOKEN = "andelsbolig-ventelister"
BLOCKED_HOSTS = {"app.waitly.dk"}
MIN_INTERVAL = 1.05  # sekunder pr. domæne (SPEC: højst 1 req/s)
HOST_INTERVAL = {"andelsbasen.dk": 2.5}  # Andelsbasen svarer 429 ved 1 req/s

TODAY = os.environ.get("ANDEL_TODAY") or _dt.date.today().isoformat()


# ---------------------------------------------------------------- filer
def dpath(*p: str) -> str:
    return os.path.join(DATA, *p)


def load_json(path: str, default=None):
    if not os.path.isabs(path):
        path = dpath(path)
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, obj, indent: int | None = 1) -> None:
    if not os.path.isabs(path):
        path = dpath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent)
    os.replace(tmp, path)


def load_corrections() -> dict:
    return load_json("rettelser.json", {}) or {}


def load_base() -> list[dict]:
    """foreninger.json med de manuelle rettelser (data/rettelser.json): dubletter og ikke-andelsboligforeninger
    fjernes, og fejl i kildedata rettes. En rettelse gælder kun, når både id og navn passer, fordi id'er
    ≥ 1000 (nye fra Andelsbasen) kan rykke."""
    return apply_corrections(load_json("foreninger.json") or load_json("recs_seed.json") or [])


def apply_corrections(recs: list[dict], cor: dict | None = None) -> list[dict]:
    cor = load_corrections() if cor is None else cor
    drop = {(x["id"], x["n"]) for x in cor.get("fjern", [])}
    fix = {(x["id"], x["n"]): x["felter"] for x in cor.get("ret", [])}
    return [dict(r, **fix.get((r["id"], r["n"]), {})) for r in recs if (r["id"], r["n"]) not in drop]


def load_records() -> list[dict]:
    """Foreningerne: Andelsbasen/prototype (foreninger.json) + nye fundet på Waitly (foreninger_waitly.json)."""
    base = load_base()
    ids = {r["id"] for r in base}
    return base + apply_corrections([r for r in (load_json("foreninger_waitly.json", []) or []) if r["id"] not in ids])


# ---------------------------------------------------------------- normalisering
_PREFIX = re.compile(
    r"^(andelsboligforeningen|andelsboligforening|andelsforeningen|a\s*/\s*b|a\.b\.|a\s+b|abf|ab|a-b|e/f|i/s)\b[\s\-.:,]*",
    re.I,
)


def fold(s: str) -> str:
    """Små bogstaver og æ→ae, ø→oe, å→aa, ü→u osv."""
    s = (s or "").lower()
    s = s.replace("æ", "ae").replace("ø", "oe").replace("å", "aa").replace("ä", "ae").replace("ö", "oe").replace("ü", "u")
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


def norm_name(name: str) -> str:
    """Normalisér foreningsnavn: fold, fjern præfikser (A/B, AB, ABF, Andelsboligforeningen …), kun [a-z0-9 ]."""
    s = (name or "").strip()
    for _ in range(2):
        s = _PREFIX.sub("", s.strip())
    s = fold(s)
    s = re.sub(r"\baf\s+(18|19|20)\d\d\b", " ", s)  # "A/B af 1976 …"
    s = re.sub(r"\btil\b", "-", s)  # waitly: "38-til-44"
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\balle\b", "alle", s)
    return re.sub(r"\s+", " ", s).strip()


def slug_name(slug: str) -> str:
    """Waitly-slug → normaliseret navn (samme form som norm_name)."""
    s = slug.replace("-", " ")
    return norm_name(s)


def norm_addr(a: str) -> str:
    s = fold(a)
    s = s.replace("alle", "alle").replace(".", " ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- hentning
_last: dict[str, float] = {}
_robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
_tls = threading.local()
# Hentning kan ske fra flere tråde (forskellige domæner parallelt). Grænsen på
# 1 kald/s pr. domæne håndhæves med én lås pr. domæne.
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(key: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def _sess():
    s = getattr(_tls, "session", None)
    if s is None:
        import requests

        s = requests.Session()
        s.headers["User-Agent"] = UA
        s.headers["Accept-Language"] = "da,en;q=0.5"
        _tls.session = s
    return s


def _wait(host: str) -> None:
    host = host.split(":")[0].lower()
    host = host[4:] if host.startswith("www.") else host  # www- og ikke-www-udgaven er samme domæne
    with _lock("rate:" + host):
        t = _last.get(host, 0)
        iv = HOST_INTERVAL.get(host, MIN_INTERVAL)
        dt = time.time() - t
        if dt < iv:
            time.sleep(iv - dt)
        _last[host] = time.time()


def robots_ok(url: str) -> bool:
    p = urllib.parse.urlparse(url)
    host = p.netloc.lower()
    if (p.hostname or "").lower().rstrip(".") in BLOCKED_HOSTS:
        return False
    with _lock("robots:" + host):
        if host not in _robots:
            _load_robots(p, host)
    rp = _robots[host]
    if rp is False or rp == "tmp":
        return False
    # robotparser matcher kun første led før "/" af UA'en ("Mozilla"), så vores eget
    # token tjekkes eksplicit (falder tilbage til "*"-reglerne, hvis det ikke er nævnt).
    return True if rp is None else rp.can_fetch(ROBOTS_TOKEN, url)


def _load_robots(p, host: str) -> None:
    rp = urllib.robotparser.RobotFileParser()
    # 404/410 → ingen regler (tilladt). 401/403, 5xx og netværksfejl → konservativt: ikke tilladt.
    try:
        ru = f"{p.scheme}://{host}/robots.txt"
        for _ in range(4):  # følg op til 3 omdirigeringer, hver tjekket mod blokliste
            if (urllib.parse.urlparse(ru).hostname or "").lower().rstrip(".") in BLOCKED_HOSTS:
                raise RuntimeError("blokeret")
            _wait(urllib.parse.urlparse(ru).hostname or host)
            r = _sess().get(ru, timeout=20, allow_redirects=False)
            if r.is_redirect and r.headers.get("location"):
                ru = urllib.parse.urljoin(ru, r.headers["location"])
                continue
            break
        if r.status_code == 200:
            rp.parse(r.text.splitlines())
        elif 400 <= r.status_code < 500 and r.status_code not in (401, 403):
            rp = None
        elif r.status_code in (401, 403):
            rp = False
        else:
            rp = "tmp"  # 5xx: midlertidigt – ikke tilladt nu, men caches ikke
    except Exception:
        rp = "tmp"
    _robots[host] = rp
    if rp and rp != "tmp":
        cd = rp.crawl_delay(ROBOTS_TOKEN)
        if cd:
            HOST_INTERVAL[host[4:] if host.startswith("www.") else host] = max(float(cd), MIN_INTERVAL)


def cache_file(url: str) -> str:
    return os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + ".json")


def _read_cache(cf: str) -> dict | None:
    try:
        with open(cf, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def fetch(url: str, max_age_days: float | None = 30, timeout: int = 30) -> dict:
    """Hent URL med cache. Returnerer {url, final_url, status, fetched, html, error}.

    Aldrig app.waitly.dk. robots.txt respekteres. Højst 1 req/s pr. domæne.
    """
    cf = cache_file(url)
    if os.environ.get("ANDEL_REFRESH"):
        max_age_days = None
    max_h = os.environ.get("ANDEL_MAX_AGE_HOURS")
    c = _read_cache(cf) if max_age_days is not None else None
    if c:
        try:
            if max_h:  # opdateringstilstand: alder i timer (fx 10 t ved opdatering 2× dagligt)
                fresh = (_dt.datetime.now() - _dt.datetime.fromisoformat(c["fetched"][:19])).total_seconds() <= float(max_h) * 3600
            else:
                fresh = (_dt.date.fromisoformat(TODAY) - _dt.date.fromisoformat(c["fetched"][:10])).days <= max_age_days
        except Exception:
            fresh = not max_h
        if fresh and (c.get("status") == 200 or c.get("error")):
            return c
    out = {"url": url, "final_url": url, "status": None, "fetched": _dt.datetime.now().isoformat(timespec="seconds"), "html": "", "error": None}
    # Omdirigeringer følges manuelt (højst 5), så hvert hop tjekkes mod blokliste,
    # robots.txt og hastighedsgrænse – også når en side omdirigerer til app.waitly.dk.
    cur = url
    try:
        for _hop in range(6):
            host = (urllib.parse.urlparse(cur).hostname or "").lower().rstrip(".")
            if host in BLOCKED_HOSTS:
                out["error"] = "blokeret: app.waitly.dk må ikke hentes" if cur == url else "omdirigeret til app.waitly.dk – ikke hentet"
                break
            if not robots_ok(cur):
                tmp = _robots.get(urllib.parse.urlparse(cur).netloc.lower()) == "tmp"
                out["error"] = "robots.txt kunne ikke hentes (midlertidigt) – ikke hentet" if tmp else "robots.txt tillader ikke hentning"
                break
            _wait(host)
            r = _sess().get(cur, timeout=timeout, allow_redirects=False)
            out["status"] = r.status_code
            out["final_url"] = cur
            if r.is_redirect and r.headers.get("location"):
                if _hop == 5:
                    out["error"] = "for mange omdirigeringer"
                    break
                cur = urllib.parse.urljoin(cur, r.headers["location"])
                continue
            r.encoding = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else r.apparent_encoding
            out["html"] = r.text
            if r.status_code != 200:
                out["error"] = f"HTTP {r.status_code}"
            break
    except Exception as e:  # netværk/proxy
        out["error"] = f"{type(e).__name__}: {e}"[:300]
    # Midlertidige fejl (netværk/proxy, 429, 5xx, robots.txt midlertidigt utilgængelig) caches ikke,
    # og de må aldrig ændre en status: findes en tidligere vellykket aflæsning, bruges den –
    # med sin egen hentedato, så citat og dato stadig passer sammen.
    transient = (out["status"] is None and not (out["error"] or "").startswith(("robots.txt tillader", "blokeret", "omdirigeret"))) \
        or out["status"] == 429 or (out["status"] or 0) >= 500
    if transient:
        old = _read_cache(cf)
        if old and old.get("status") == 200 and not old.get("error"):
            old["stale"] = f"seneste hentning fejlede midlertidigt ({out['error'] or out['status']}); gemt kopi fra {old['fetched'][:10]} bruges"
            return old
        return out
    if (out["status"] is not None and out["status"] < 500) or (out["error"] or "").startswith(("robots", "blokeret", "omdirigeret")):
        os.makedirs(CACHE, exist_ok=True)
        tmp = f"{cf}.{os.getpid()}.{threading.get_ident()}.tmp"  # atomisk: en halv fil kan aldrig læses
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
        os.replace(tmp, cf)
    return out


def page_text(html: str) -> str:
    from bs4 import BeautifulSoup

    s = BeautifulSoup(html or "", "html.parser")
    for t in s(["script", "style", "noscript", "template"]):
        t.decompose()
    return s.get_text("\n", strip=True)


# ---------------------------------------------------------------- geografi
AREA_BY_ZIP = [
    ((1000, 1499), "Indre By"),
    ((1500, 1799), "Vesterbro"),
    ((1800, 1999), "Frederiksberg C"),
    ((2000, 2000), "Frederiksberg"),
    ((2100, 2100), "Østerbro"),
    ((2150, 2150), "Østerbro"),
    ((2200, 2200), "Nørrebro"),
    ((2300, 2300), "Amager"),
    ((2400, 2400), "Nordvest"),
    ((2450, 2450), "Sydvest"),
    ((2500, 2500), "Valby"),
    ((2700, 2700), "Brønshøj"),
    ((2720, 2720), "Vanløse"),
]


def area_for_zip(z: int | None) -> str | None:
    if z is None:
        return None
    for (a, b), name in AREA_BY_ZIP:
        if a <= z <= b:
            return name
    return None


ZIPS_FOR_AREA: dict[str, list[tuple[int, int]]] = {}
for (a, b), name in AREA_BY_ZIP:
    ZIPS_FOR_AREA.setdefault(name, []).append((a, b))
# Amager dækker også 2770 Kastrup m.fl. i seed? Nej – kun 2300 i datasættet.


def zip_ok_for_area(z: int | None, area: str) -> bool:
    if z is None:
        return True
    rng = ZIPS_FOR_AREA.get(area)
    if not rng:
        return True
    return any(a <= z <= b for a, b in rng)
