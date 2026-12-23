"""Trin 1: indsamling (Andelsbasen-lister + detaljesider, Waitly-sitemap).

Andelsbasen bruges KUN til at finde foreninger og links – aldrig til status.
Kør:  python3 pipeline/collect.py [--limit N]
--limit N: højst N detaljesider og højst 2 listesider pr. område (test).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

AB = "https://andelsbasen.dk"
AREA_SLUGS = [
    "frederiksberg", "frederiksberg-c",
    "koebenhavn-k", "koebenhavn-oe", "koebenhavn-n", "koebenhavn-v",
    "koebenhavn-s", "koebenhavn-nv", "koebenhavn-sv",
    "valby", "vanloese", "broenshoej",
]
SITEMAP = "https://waitly.eu/__sitemap__/da.xml"
WAITLY_RE = re.compile(r"^https://waitly\.eu/da/foreninger/(\d{4})-[^/]+/[^/]+$")
ZIP_RE = re.compile(r"\b(\d{4})\b")


def _text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip() if el else ""


def _get(url: str, tries: int = 6) -> dict:
    """fetch() med baglæns ventetid ved HTTP 429/5xx (fejlsvar fjernes fra cachen)."""
    delay = 5.0
    r: dict = {}
    for _ in range(tries):
        r = common.fetch(url)
        err = r.get("error") or ""
        if not err or not (err.startswith("HTTP 429") or err.startswith("HTTP 5")):
            return r
        try:
            os.remove(common.cache_file(url))
        except OSError:
            pass
        time.sleep(delay)
        delay = min(delay * 2, 60)
    return r


def parse_list_page(html: str, area: str) -> list[dict]:
    from bs4 import BeautifulSoup

    s = BeautifulSoup(html or "", "html.parser")
    out = []
    for tr in s.select("tr"):
        tds = tr.find_all("td")
        if len(tds) < 4:
            continue
        a = tds[0].find("a", href=True)
        if not a:
            continue
        addr = _text(tds[1])
        m = ZIP_RE.search(addr)
        homes_t = _text(tds[2])
        out.append({
            "name": _text(a),
            "address": addr,
            "zip": int(m.group(1)) if m else None,
            "homes": int(homes_t) if homes_t.isdigit() else None,
            "ab_label": _text(tds[3]),
            "ab_url": urllib.parse.urljoin(AB + "/", a["href"]),
            "area_slug": area,
        })
    return out


def parse_detail_links(html: str, base: str) -> list[dict]:
    from bs4 import BeautifulSoup

    s = BeautifulSoup(html or "", "html.parser")
    links, seen = [], set()
    for a in s.find_all("a", href=True):
        h = a["href"].strip()
        if not h or h.startswith(("#", "tel:", "javascript:")):
            continue
        h = urllib.parse.urljoin(base, h)
        if not h.startswith(("http://", "https://", "mailto:")):
            continue
        host = urllib.parse.urlparse(h).netloc.lower()
        if host.endswith("andelsbasen.dk"):
            continue
        t = _text(a)
        if (h, t) in seen:
            continue
        seen.add((h, t))
        links.append({"href": h, "text": t})
    return links


def parse_sitemap(xml: str) -> list[str]:
    out = []
    for loc in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml or ""):
        m = WAITLY_RE.match(loc)
        if m and 1000 <= int(m.group(1)) <= 2720:
            out.append(loc)
    return sorted(set(out))


def run(args) -> None:
    limit = getattr(args, "limit", None)
    rows: list[dict] = []
    for area in AREA_SLUGS:
        page, n_before = 1, len(rows)
        while True:
            url = f"{AB}/andelsboliger/{area}" + (f"/side/{page}" if page > 1 else "")
            r = _get(url)
            if r.get("error"):
                print(f"  ! {url}: {r['error']}")
                break
            items = parse_list_page(r["html"], area)
            # Sider efter den sidste omdirigeres til sidste side → stop ved omdirigering
            # eller når siden ikke giver nye foreninger.
            if page > 1 and (r.get("final_url") or url).rstrip("/") != url.rstrip("/"):
                break
            have = {x["ab_url"] for x in rows}
            items = [x for x in items if x["ab_url"] not in have]
            if not items:
                break
            rows.extend(items)
            page += 1
            if limit and page > 2:
                break
        print(f"{area}: {len(rows) - n_before} rækker ({page - 1} sider)")
        if len(rows) == n_before:
            raise SystemExit(f"collect: ingen foreninger fra området {area}; de forrige data beholdes")

    # SPEC: alle foreninger på Frederiksberg (1800–2000); i de øvrige områder kun dem,
    # Andelsbasen har ventelisteoplysninger om (label ≠ "Ingen oplysninger").
    def _info(x):
        return (x.get("ab_label") or "").strip().lower() not in ("", "ingen oplysninger")

    todo = [x for x in rows if x["zip"] and 1000 <= x["zip"] <= 2720 and (1800 <= x["zip"] <= 2000 or _info(x))]
    # Foreninger med ventelisteinfo først, så en afbrudt kørsel har de vigtigste links.
    todo.sort(key=lambda x: 0 if (x.get("ab_label") or "").lower() not in ("", "ingen oplysninger") else 1)
    if limit:
        todo = todo[:limit]
    done_ids = {id(x) for x in todo}
    for i, x in enumerate(rows):
        x["links"] = []
    for i, x in enumerate(todo, 1):
        r = _get(x["ab_url"])
        if r.get("error"):
            print(f"  ! {x['ab_url']}: {r['error']}")
            continue
        x["links"] = parse_detail_links(r["html"], r["final_url"] or x["ab_url"])
        if i % 50 == 0:
            print(f"  detaljesider {i}/{len(todo)}", flush=True)
            common.save_json("foreninger_raw.partial.json", [{k: y.get(k) for k in ("name", "address", "zip", "homes", "ab_label", "ab_url", "links", "area_slug")} for y in rows])
    if limit:  # test: gem kun de rækker, hvor detaljesiden blev hentet
        rows = [x for x in rows if id(x) in done_ids]
    ordered = [{k: x[k] for k in ("name", "address", "zip", "homes", "ab_label", "ab_url", "links", "area_slug")} for x in rows]
    common.save_json("foreninger_raw.json", ordered)

    r = _get(SITEMAP)
    paths = parse_sitemap(r["html"]) if not r.get("error") else []
    if r.get("error"):
        print(f"  ! sitemap: {r['error']}")
    os.makedirs(common.DATA, exist_ok=True)
    with open(common.dpath("waitly_paths.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(paths) + ("\n" if paths else ""))
    with_links = sum(1 for x in ordered if x["links"])
    print(f"collect: {len(ordered)} foreninger ({with_links} med links), {len(paths)} waitly-stier")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    run(ap.parse_args())
