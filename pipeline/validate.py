"""Trin 4 – validering.

Anvender statusreglen og tilknytningsreglen (classify.py) deterministisk på alle
aflæsninger, flettet med manuelle afgørelser i data/overrides.json.

Input:  data/foreninger.json (fallback recs_seed.json), data/read/reads.json,
        data/read/agent_*.json, data/overrides.json
Output: data/validated.json   {id: afgørelse}
        data/review_queue.json (alle open/closed, alle afviste matches med statustekst,
                                alle konflikter – til manuel gennemgang af validatoren)
"""
from __future__ import annotations

import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
from classify import DIRECTORY, NEVER_SOURCE, affiliation, classify, combine, host_of, on_host, street_numbers  # noqa: E402
from common import dpath, load_json, load_records, save_json  # noqa: E402
from waitly import best_entry, waitly_status  # noqa: E402


def load_reads() -> dict[int, list[dict]]:
    by: dict[int, list[dict]] = {}
    files = [dpath("read", "reads.json")] + sorted(glob.glob(dpath("read", "agent_*.json")))
    for f in files:
        for rd in load_json(f, []) or []:
            if rd.get("id") is None:
                continue
            by.setdefault(int(rd["id"]), []).append(rd)
    return by


def load_overrides() -> dict[int, list[dict]]:
    o = load_json("overrides.json", {}) or {}
    by: dict[int, list[dict]] = {}
    for it in o.get("items", []):
        by.setdefault(int(it["id"]), []).append(it)
    return by


def _num(s) -> int | None:
    m = re.search(r"\d[\d.]*", str(s or ""))
    return int(m.group(0).replace(".", "")) if m else None


def facts_from(rd: dict) -> dict:
    """Faktuelle felter fra en tilknyttet side (afskrift → felter)."""
    f: dict = {}
    if rd.get("kind") == "waitly":  # Waitly læses struktureret i trinnet waitly (data/waitly.json)
        return f
    # Oplysninger om ventelisten (antal på listen, ventetid) tages ALDRIG fra foreningens egen side:
    # de må kun komme fra Waitly, og tal som "18 år" er oftest en aldersgrænse, ikke en ventetid.
    if rd.get("homes"):
        h = _num(rd["homes"])
        if h and h < 2000:
            f["h"] = h
    if rd.get("fee"):
        f["fee"] = rd["fee"].strip()
    if rd.get("sold") is not None:
        f["sold"] = rd.get("sold")
    if rd.get("desc"):
        f["desc"] = rd["desc"]
    if rd.get("website"):
        f["website"] = rd["website"]
    return f


def usable(url: str | None, dead: set[str]) -> bool:
    return bool(url) and not on_host(url, DIRECTORY + NEVER_SOURCE) and url.rstrip("/") not in dead


def homepage(rec: dict, waitly: str | None, found: str | None, dead: set[str]) -> tuple[str | None, bool]:
    """Link til foreningens egen side, og om det er bekræftet: kontrolleret (hjemmesider.json) → Waitlys oplysning →
    fundet side. Mange foreninger i landet har samme navn, så en fundet side er ubekræftet, til den er kontrolleret."""
    ok = next((x for x in load_json("hjemmesider.json", []) or [] if (x["id"], x["n"]) == (rec["id"], rec["n"])), None)
    if ok:
        return ok["home"], not ok.get("ubekraeftet")
    no = wrong_sites(rec)
    for u, sure in ((web_url(waitly), True), (web_url(found), False)):
        if usable(u, dead) and host_of(u) not in no:
            return u, sure
    return None, False


def wrong_sites(rec: dict) -> set[str]:
    """Sider, der er kontrolleret og tilhører en anden forening eller er nedlagt (rettelser.json → hjemmesider)."""
    return {host_of(x["ikke"]) for x in common.load_corrections().get("hjemmesider", [])
            if (x["id"], x["n"]) == (rec["id"], rec["n"]) and x.get("ikke")}


def web_url(u: str | None) -> str | None:
    """Kun rigtige http(s)-adresser; "www.forening.dk" får https:// foran."""
    u = (u or "").strip()
    if u and not re.match(r"[a-z][a-z0-9+.-]*:", u, re.I):
        u = "https://" + u.lstrip("/")
    return u if re.match(r"https?://", u, re.I) and "." in host_of(u) and " " not in u else None


def run(args=None) -> dict:
    recs = load_records()
    reads = load_reads()
    # sider, der er nedlagt: 404/410, eller ProBo-sider, der sender videre til den fælles login-side
    dead = {(r.get("url") or "").rstrip("/") for rs in reads.values() for r in rs
            if re.match(r"HTTP (404|410)", r.get("error") or "") or re.match(r"https://probo\.dk/login", r.get("final_url") or "")}
    W = {e["url"]: e for e in load_json("waitly.json", []) or []}
    WM = load_json("waitly_match.json", {}) or {}
    WL = WM.get("links", {})
    wreview: dict[int, list[str]] = {}
    for x in WM.get("review", []):
        for c in x.get("cands", []):
            wreview.setdefault(int(c["id"]), []).append(f"Waitly-tilknytning: {x['why']} ({x['name']}, {x['url']})")
    ovr = load_overrides()
    out: dict[str, dict] = {}
    queue: list[dict] = []
    for rec in recs:
        rid = int(rec["id"])
        no = wrong_sites(rec)  # en anden forenings side må heller ikke levere antal boliger, gebyr mv.
        rds = [rd for rd in reads.get(rid, []) if host_of(rd.get("url") or "") not in no]
        o_list = ovr.get(rid, [])
        rejected = {o["url"].rstrip("/") for o in o_list if o.get("action") == "reject_url"}
        accepted = {o["url"].rstrip("/"): o for o in o_list if o.get("action") == "accept_url"}
        decs = []
        # hjemmesider, som foreningens tilknyttede Waitly-side selv oplyser (feltet "via"), må knyttes
        # via foreningens præcise navn på siden (affiliation: _via_ok)
        def _site(u: str) -> str:
            u = (u or "").lower().split("#")[0].split("?")[0].rstrip("/")
            return u.replace("http://", "https://").replace("https://www.", "https://")
        ok_waitly = [rd for rd in rds if rd.get("kind") == "waitly" and affiliation(rec, rd)["ok"]]
        ok_sites = {_site(rd.get("website")) for rd in ok_waitly if rd.get("website")}
        ok_wurls = {(rd.get("url") or "").rstrip("/") for rd in ok_waitly}
        def _via_ok(rd: dict) -> bool:
            v = (rd.get("via") or "").replace("hjemmeside oplyst på ", "").rstrip("/")
            if v and v in ok_wurls:
                return True
            su = _site(rd.get("url"))
            # selve hjemmesiden eller en underside af den
            return any(su == s0 or su.startswith(s0 + "/") for s0 in ok_sites if s0)
        rds = [dict(rd, _via_ok=True) if rd.get("kind") in ("own", "admin") and _via_ok(rd) else rd for rd in rds]
        # foreningens nummerinterval udvides med adresser fra dens egne sider, der er tilknyttet
        # ved gade+nummer (regel A): "Ole Jørgensens Gade 12" + egen side "12-14" → Waitly-sidens nr. 14 passer
        extra = []
        for rd in rds:
            if rd.get("kind") in ("own", "admin"):
                a0 = affiliation(rec, rd)
                if a0["ok"] and a0["rule"] == "A":
                    # kun adresser på foreningens egne gader (ikke administratorens kontor)
                    own = set(street_numbers((rec.get("n") or "") + " ; " + (rec.get("ad") or "")))
                    extra += [x for x in (rd.get("addresses") or []) if x not in extra and set(street_numbers(x)) & own]
        rec_x = dict(rec, ad=" ; ".join([rec.get("ad") or ""] + extra[:4])) if extra else rec
        for rd in rds:
            u = (rd.get("final_url") or rd.get("url") or "").rstrip("/")
            u0 = (rd.get("url") or "").rstrip("/")
            d = classify(rec_x, rd)
            d["kind"] = rd.get("kind")
            if u in rejected or u0 in rejected:
                d["affil"] = {"ok": False, "rule": "manuel", "reason": "Afvist manuelt: " + next(o["reason"] for o in o_list if o.get("url", "").rstrip("/") in (u, u0)), "note": ""}
                d.update(s="nv", vq=None, rule="tilknytning afvist manuelt")
            elif (u in accepted or u0 in accepted) and not d["affil"]["ok"]:
                o = accepted.get(u) or accepted.get(u0)
                h = host_of(u)
                if not any(h == x or h.endswith("." + x) for x in NEVER_SOURCE):
                    d["affil"] = {"ok": True, "rule": "manuel", "reason": "Godkendt manuelt: " + o["reason"], "note": o.get("note", "")}
                    d.update(s=d["page_status"], vq=d["page_vq"], rule=d["page_rule"] + " (manuel tilknytning)", note=o.get("note", ""))
            d["facts"] = facts_from(rd) if d["affil"]["ok"] else {}
            decs.append(d)
        best = combine(decs)
        best = dict(best)
        best["id"] = rid
        # faktuelle felter fra alle tilknyttede sider (Waitly foretrækkes)
        facts: dict = {}
        for d in sorted([d for d in decs if d["affil"]["ok"]], key=lambda d: 0 if "waitly.eu" in (d["url"] or "") else 1, reverse=True):
            facts.update(d.get("facts") or {})
        best["facts"] = facts
        best["pages"] = [{"url": d["url"], "affil": d["affil"]["ok"], "affil_rule": d["affil"]["rule"], "affil_reason": d["affil"]["reason"],
                          "page_status": d["page_status"], "page_vq": d["page_vq"], "s": d["s"]} for d in decs]
        best.pop("affil", None)
        # ---- STATUS: KUN fra Waitly (egne sider og administratorsider bruges kun som link til hjemmesiden)
        own_home = next((d["url"] for d in decs if d["affil"]["ok"] and d.get("kind") in ("own", "admin")
                         and "waitly" not in (d["url"] or "") and usable(d["url"], dead)), None)
        ents = [W[l["url"]] for l in WL.get(str(rid), []) if l["url"] in W]
        be = best_entry(ents)
        best.update(conflict=False, note="", waitly=[e["url"] for e in ents], lists=[], signup=None, home=None)
        if be and be.get("conflict"):
            best.update(s="nv", vq=None, url=None, vdate=None, acc="alle", conflict=True,
                        rule="flere Waitly-sider for foreningen viser forskellig status")
        elif be:
            st = waitly_status(be)
            best.update(s=st["s"], vq=st["vq"], url=be["url"], vdate=st["vdate"], rule=st["rule"], acc=st["acc"], acc_why=st.get("acc_why"),
                        signup=st["signup"], lists=st["lists"], on_waitly=True)
            pubs = [li for li in st["lists"] if li["public"]] or [li for li in st["lists"] if li["kind"] == "alle"]
            facts["L"] = pubs[0]["total"] if pubs else None
            facts["wait"] = be.get("wait")
            facts["founded"] = be.get("founded")
            facts["fee_waitly"] = be.get("fee")
            facts["price"] = be.get("price")
            if be.get("units"):
                facts["h_waitly"] = be["units"]
            if be.get("desc"):
                facts["desc"] = be["desc"]
            best["home"] = be.get("website")
        else:
            best.update(s="nv", vq=None, url=None, vdate=None, acc="alle", rule="ikke fundet på Waitly")
            facts.pop("L", None)
        best["home"], best["home_ok"] = homepage(rec, best.get("home"), own_home, dead)
        best["facts"] = facts
        # manuelle statusafgørelser
        for o in o_list:
            if o.get("action") != "set":
                continue
            s = o["s"]
            if s in ("open", "closed"):
                if not (o.get("vurl") and o.get("vq") and o.get("vdate")):
                    raise SystemExit(f"overrides.json id {rid}: open/closed kræver vurl, vq og vdate")
                if host_of(o["vurl"]) != "waitly.eu":
                    raise SystemExit(f"overrides.json id {rid}: status må kun komme fra Waitly (waitly.eu), ikke {o['vurl']}")
                if len(o["vq"]) > 110:
                    raise SystemExit(f"overrides.json id {rid}: citat over 110 tegn")
            best.update(s=s, vq=o.get("vq"), url=o.get("vurl"), vdate=o.get("vdate"), rule="manuel: " + o["reason"], manual=True)
            if o.get("acc"):
                best["acc"] = o["acc"]
            if "note" in o:
                best["note"] = o["note"]
        for o in o_list:
            if o.get("action") == "acc":
                best["acc"], best["acc_why"] = o["acc"], "manuel: " + o["reason"]
        out[str(rid)] = best
        # kø til manuel gennemgang
        why = []
        if best["s"] in ("open", "closed"):
            why.append("status " + best["s"])
        if best.get("conflict"):
            why.append("konflikt")
        # manuelt bekræftede afgørelser: kun ny gennemgang, hvis status eller kilde har ændret sig siden
        conf = [o for o in o_list if o.get("action") == "confirm"]
        if conf:
            c0 = conf[-1]
            if c0.get("s") == best["s"] and (c0.get("vurl") is None or (c0.get("vurl") or "").rstrip("/") == (best.get("url") or "").rstrip("/")):
                best["confirmed"] = c0.get("reviewed")
                why = [w for w in why if not w.startswith("status ")]
            else:
                why.append(f"ændret siden manuel bekræftelse {c0.get('reviewed')}: {c0.get('s')} → {best['s']}")
        if best.get("rule", "").startswith("Waitly er uklar"):
            why.append(best["rule"])
        why += wreview.get(rid, [])
        if why:
            queue.append({"id": rid, "n": rec["n"], "ad": rec.get("ad"), "a": rec.get("a"), "why": why,
                          "s": best["s"], "url": best.get("url"), "vq": best.get("vq"), "rule": best.get("rule"),
                          "acc": best.get("acc"), "pages": best["pages"]})
    save_json("validated.json", out)
    save_json("review_queue.json", queue)
    from collections import Counter

    c = Counter(v["s"] for v in out.values())
    print(f"validate: {len(out)} foreninger · open {c['open']} · closed {c['closed']} · nv {c['nv']} · til gennemgang {len(queue)}")
    return out


if __name__ == "__main__":
    run()
