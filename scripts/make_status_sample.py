"""Lav stikprøve til det uafhængige statusreview (≥ 15 % af alle statusser).

Alle open/closed tages med. nv trækkes stratificeret:
  - nv med afviste kandidatsider (tilknytning afvist),
  - nv med tilknyttede sider uden statusudsagn,
  - nv uden nogen læst side.
Hver stikprøve får sidens tekst fra cachen (det reviewer dømmer ud fra) og knapperne.
Pipelinens begrundelse medtages IKKE, så revieweren dømmer uafhængigt.

Brug: python3 scripts/make_status_sample.py [--batch 35] [--seed 7]
→ data/agents_in/status_review_<n>.json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
from common import cache_file, load_json, page_text, save_json  # noqa: E402

MAXTXT = 9000


def reads_by_url() -> dict:
    out = {}
    for f in [os.path.join(ROOT, "data", "read", "reads.json")] + sorted(glob.glob(os.path.join(ROOT, "data", "read", "agent_*.json"))):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        it = d if isinstance(d, list) else [y for v in d.values() for y in (v if isinstance(v, list) else [v])]
        for rd in it:
            if isinstance(rd, dict) and rd.get("url"):
                for k in (rd["url"], rd.get("final_url")):
                    if k:
                        out.setdefault(k, rd)
                        out.setdefault(k.rstrip("/"), rd)
    return out


def cached(url: str, alt: list[str] = ()) -> tuple[str, str]:
    """Sidens tekst fra cachen. Cache-nøglen er den URL, der blev hentet; prøv derfor også
    varianter med/uden afsluttende "/" og http/https samt aflæsningens egne URL'er."""
    base = [url] + [a for a in alt if a]
    cands = []
    for u in base:
        for v in (u, u.rstrip("/"), u.rstrip("/") + "/", u.replace("https://", "http://"), u.replace("http://", "https://")):
            if v not in cands:
                cands.append(v)
    for u in cands:
        f = cache_file(u)
        if os.path.exists(f):
            c = json.load(open(f, encoding="utf-8"))
            if c.get("html"):
                return page_text(c.get("html") or "")[:MAXTXT], c.get("fetched", "")
    return "", ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", type=int, default=35)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--frac", type=float, default=0.18)
    a = ap.parse_args()
    recs = load_json("recs.json")
    val = load_json("validated.json")
    rbu = reads_by_url()
    rnd = random.Random(a.seed)

    oc = [r for r in recs if r["s"] in ("open", "closed")]
    nv = [r for r in recs if r["s"] == "nv"]
    def pages(r):
        return (val.get(str(r["id"])) or {}).get("pages", [])
    rej = [r for r in nv if any(not p.get("affil") for p in pages(r))]
    silent = [r for r in nv if r not in rej and any(p.get("affil") for p in pages(r))]
    none = [r for r in nv if not pages(r)]
    need = max(int(len(recs) * a.frac) - len(oc), 60)
    k1 = min(len(rej), need // 3)
    k2 = min(len(silent), need // 3)
    k3 = min(len(none), need - k1 - k2)
    pick = oc + rnd.sample(rej, k1) + rnd.sample(silent, k2) + rnd.sample(none, k3)
    rnd.shuffle(pick)

    items = []
    for r in pick:
        v = val.get(str(r["id"])) or {}
        cands = []
        for p in pages(r):
            u = p.get("url")
            rd = rbu.get(u) or rbu.get((u or "").rstrip("/")) or rbu.get((u or "").rstrip("/") + "/") or {}
            txt, fetched = cached(u, [rd.get("url"), rd.get("final_url")])
            cands.append({"url": u, "fetched": fetched, "cache_text": txt,
                          "buttons": [{"text": b.get("text"), "href": b.get("href")} for b in (rd.get("buttons") or [])][:25]})
        items.append({"id": r["id"], "n": r["n"], "ad": r.get("ad"), "a": r.get("a"), "s": r["s"], "acc": r.get("acc"),
                      "vurl": r.get("vurl"), "vq": r.get("vq"), "vdate": r.get("vdate"), "candidates": cands})
    os.makedirs(os.path.join(ROOT, "data", "agents_in"), exist_ok=True)
    for f in glob.glob(os.path.join(ROOT, "data", "agents_in", "status_review_*.json")):
        os.remove(f)
    nb = 0
    for i in range(0, len(items), a.batch):
        nb += 1
        save_json(os.path.join("agents_in", f"status_review_{nb}.json"), items[i:i + a.batch])
    print(f"stikprøve: {len(items)} af {len(recs)} ({100*len(items)/len(recs):.1f} %) · open/closed {len(oc)} · "
          f"nv afvist {k1}, nv uden udsagn {k2}, nv uden side {k3} → {nb} batches")


if __name__ == "__main__":
    main()
