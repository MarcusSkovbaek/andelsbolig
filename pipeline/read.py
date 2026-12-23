"""Trin 3: aflæsning (ren afskrift af kandidatsider efter agents/SKEMA_aflaesning.md).

Ingen status, ingen vurdering. Al hentning går gennem common.fetch() (app.waitly.dk hentes aldrig).
Input : data/candidates.json     Output: data/read/reads.json
Kør   : python3 pipeline/read.py [--limit N]   (--limit: de første N foreninger)
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

BLOCK = {
    "p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "header", "footer",
    "nav", "main", "aside", "table", "thead", "tbody", "tr", "td", "th", "dl", "dt", "dd", "blockquote", "form",
    "figure", "figcaption", "pre", "address", "details", "summary", "body", "html", "fieldset", "legend",
}
DROP = ["script", "style", "noscript", "template", "svg", "head"]
KEYWORDS = re.compile(
    r"venteliste|opskriv|tilmeld|lukket|åben|åbn|fyldt|ikke via waitly|indstill|beboer|gebyr|ventetid|"
    r"\b(?:januar|februar|marts|april|maj|juni|juli|august|september|oktober|november|december)\b",
    re.I,
)
BUTTON_RE = re.compile(r"tilmeld|opskriv|venteliste|signup|sign-up|nyhedsbrev|newsletter|login|log ind|skriv dig|skriv mig", re.I)
WAITLY_LABELS = {
    "Detaljer", "Adresse", "Vis alle adresser", "Stiftelsesår", "Hjemmeside", "Beskrivelse", "Antal enheder",
    "Placeringer og lister", "Beliggenhed", "Tilmeld dig listen", "Telefon", "E-mail", "Email", "Boligtype",
}
MAX_SENT = 300
MAX_SENTENCES = 80
MAX_ADDR = 15

_NUM = r"\d{1,3}(?:\s?[A-Za-z](?![\wÆØÅæøå]))?"  # "5A", "5 D"
_NUMS = rf"{_NUM}(?:\s*[-–/]\s*{_NUM})?(?:(?:,\s*|\s+og\s+|\s*&\s*){_NUM}(?:\s*[-–]\s*{_NUM})?)*"
_STREET = r"(?:[A-ZÆØÅ]\.\s?){0,3}[A-ZÆØÅ][^\W\d_]*\.?(?:[ \-][A-Za-zÆØÅæøåé][^\W\d_]*\.?){0,3}"
ADDR_ZIP_RE = re.compile(
    rf"({_STREET} {_NUMS})(?:,\s*[^,\d\n]{{1,14}}\.?)?(?:,\s*(?:st|kl|\d{{1,2}})\.?[^,\d]{{0,12}})?,?\s+(\d{{4}})\s+([A-ZÆØÅ][^\W\d_]+(?: [A-ZÆØÅ][^\W\d_]*)?)"
)
STREET_SUFFIX = r"(?:vej|gade|allé|alle|plads|torv|stræde|boulevard|vænge|gård|have|park|vang|bakke|høj|løkke|sti|bro|brogade|promenade|kaj)"
# "Bentzonsvej 17-19", "Lykkesholms Allé 5 A-E" (bogstavinterval)
ADDR_RANGE_RE = re.compile(
    rf"\b((?:[A-ZÆØÅ][^\W\d_]*\s)?(?=[A-ZÆØÅ])[^\W\d_]*?(?i:{STREET_SUFFIX})\b(?: [A-ZÆØÅ][^\W\d_]*)? "
    rf"\d{{1,3}}(?:[A-Za-z]?\s*[-–]\s*\d{{1,3}}[A-Za-z]?|\s?[A-Z]\s*[-–]\s*[A-Z]\b))"
)
HOMES_RE = re.compile(r"(?:ca\.?\s*|cirka\s*)?\d{1,4}\s+(?:andels|ejer)?(?:boliger|lejligheder|enheder|andele)\b", re.I)
MONEY_RE = re.compile(r"\d[\d.,]*\s*(?:kr\.?|,-|DKK)(?:\s*(?:om året|pr\. år|pr\. år\.|/år|årligt|hvert år))?", re.I)
WAIT_RE = re.compile(r"(?:ca\.?\s*|cirka\s*)?\d+(?:[,.]\d+)?(?:\s*[-–]\s*\d+)?\s*(?:år|måneder|mdr\.?)(?!\w)", re.I)


# ---------------------------------------------------------------- tekst
def _ws(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip()


def _soup(html: str):
    from bs4 import BeautifulSoup

    s = BeautifulSoup(html or "", "html.parser")
    for t in s(DROP):
        t.decompose()
    for br in s.find_all("br"):
        br.replace_with("\n")
    return s


def _inline_text(node) -> str:
    from bs4 import NavigableString

    return node if isinstance(node, NavigableString) else node.get_text("")


def block_texts(root, skip=()) -> list[str]:
    """Tekstblokke: inline-elementer samles ('i <b>december</b>.' → én blok)."""
    from bs4 import NavigableString, Comment

    out: list[str] = []

    def walk(el):
        buf: list[str] = []

        def flush():
            t = "".join(buf)
            buf.clear()
            for line in t.split("\n"):
                line = _ws(line)
                if line:
                    out.append(line)

        for ch in el.children:
            if isinstance(ch, Comment):
                continue
            if isinstance(ch, NavigableString):
                buf.append(str(ch))
            elif ch.name in skip:
                continue
            elif ch.name in BLOCK:
                flush()
                walk(ch)
            else:
                buf.append(_inline_text(ch))
        flush()

    walk(root)
    return out


def split_sentences(block: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÆØÅ0-9\"“(])", block)
    return [p.strip() for p in parts if p.strip()]


def pick_sentences(blocks: list[str]) -> list[str]:
    out, seen = [], set()
    for b in blocks:
        for s in split_sentences(b):
            if KEYWORDS.search(s):
                s = s[:MAX_SENT]
                if s not in seen:
                    seen.add(s)
                    out.append(s)
    return out[:MAX_SENTENCES]


# ---------------------------------------------------------------- felter
def find_buttons(soup, base: str) -> list[dict]:
    out, seen = [], set()
    for a in soup.find_all(["a", "button"]):
        href = a.get("href") or a.get("formaction") or ""
        if not href and a.name == "button":
            f = a.find_parent("form")
            href = (f.get("action") if f else "") or ""
        href = href.strip()
        if href.startswith(("#", "javascript:", "mailto:", "tel:")):
            href = "" if href.startswith(("javascript:", "#")) else href
        if href and not href.startswith(("mailto:", "tel:")):
            href = urllib.parse.urljoin(base, href)
        text = _ws(a.get_text(" ")) or _ws(a.get("aria-label") or a.get("title") or "")
        if not (BUTTON_RE.search(text) or BUTTON_RE.search(href)):
            continue
        if not text and not href:
            continue
        key = (text, href)
        if key not in seen:
            seen.add(key)
            ctx = " ".join(str(a.get(k) or "") for k in ("name", "id", "onclick", "type")).strip()
            f = a.find_parent("form")
            if f is not None:
                ctx += " form:" + " ".join(str(f.get(k) or "") for k in ("id", "action", "name", "class")).strip()
            out.append({"text": text, "href": href, "el": a.name, "ctx": ctx[:200]})
    return out


def find_addresses(text_lines: list[str]) -> list[str]:
    txt = ", ".join(text_lines)
    txt = re.sub(r"\s*[•·|]\s*", ", ", txt)  # sidefødder: "Gade 5 • 1902 By"
    txt = re.sub(r"(\d[A-Za-z]?)\s+(?:st|kld?|\d{1,2})\.(?:\s*(?:th|tv|mf)\.?)?(?=\s*,)", r"\1", txt)  # "5 D kld." → "5 D"
    out: list[str] = []
    for m in ADDR_ZIP_RE.finditer(txt):
        a = _ws(m.group(0))
        if a not in out:
            out.append(a)
    for m in ADDR_RANGE_RE.finditer(txt):
        a = _ws(m.group(1))
        if not any(a in o for o in out):
            out.append(a)
    return out[:MAX_ADDR]


def _after(lines: list[str], label: str) -> str | None:
    for i, l in enumerate(lines):
        if l == label and i + 1 < len(lines):
            nxt = lines[i + 1]
            return None if nxt in WAITLY_LABELS else nxt
    return None


def waitly_fields(soup, lines: list[str]) -> dict:
    addrs = []
    for lab in ("Adresse", "Beliggenhed"):
        v = _after(lines, lab)
        if v and v not in addrs:
            addrs.append(v)
    desc = None
    if "Beskrivelse" in lines:
        i = lines.index("Beskrivelse") + 1
        j = lines.index("Placeringer og lister", i) if "Placeringer og lister" in lines[i:] else len(lines)
        d = " ".join(lines[i:j]).strip()
        desc = d[:3000] or None
    lists = _waitly_lists(soup)
    return {
        "addresses": addrs,
        "homes": _after(lines, "Antal enheder"),
        "website": _after(lines, "Hjemmeside"),
        "desc": desc,
        "lists": lists,
    }


def _waitly_lists(soup) -> list[dict]:
    head = None
    for h in soup.find_all(["h2", "h3"]):
        if _ws(h.get_text(" ")) == "Placeringer og lister":
            head = h
            break
    if head is None:
        return []
    out = []
    for h in head.find_all_next(["h2", "h3"]):
        if h is head:
            continue
        if h.name == "h2":
            break
        name = _ws(h.get_text(" "))
        if not name or name in WAITLY_LABELS:
            continue
        parts = []
        for sib in h.find_next_siblings():
            if sib.name == "h3":
                break
            t = _ws(sib.get_text(" "))
            if t and t != "Waitly opskrivninger":
                parts.append(t)
        raw = " ".join(parts) or None
        count = None
        if raw:
            m = re.match(r"(\d[\d.]*)\s*opskriv", raw)
            if m:
                count = int(m.group(1).replace(".", ""))
        out.append({"name": name, "count": count, "raw": raw})
    return out


def first_match(rx, texts: list[str], need=None) -> str | None:
    for t in texts:
        if need and not need.search(t):
            continue
        m = rx.search(t)
        if m:
            return _ws(m.group(0))
    return None


def extract_page(html: str, base_url: str, kind: str) -> dict:
    """Ren afskrift af én side. Ingen netværk."""
    soup = _soup(html)
    from bs4 import BeautifulSoup

    t0 = BeautifulSoup(html or "", "html.parser").title
    title = _ws(t0.get_text(" ")) if t0 else ""
    h1 = soup.find("h1")
    name = _ws(h1.get_text(" ")) if h1 else None
    root = soup.body or soup
    skip = ("footer", "nav") if kind == "waitly" else ()
    blocks = block_texts(root, skip=skip)
    lines = block_texts(root)
    res = {
        "title": title, "name": name or None, "addresses": [], "homes": None, "buttons": find_buttons(soup, base_url),
        "lists": [], "sentences": pick_sentences(blocks), "fee": None, "wait": None, "website": None, "desc": None,
    }
    if kind == "waitly":
        res.update(waitly_fields(soup, lines))
    else:
        res["addresses"] = find_addresses(lines)
        res["homes"] = first_match(HOMES_RE, blocks)
    res["fee"] = first_match(MONEY_RE, res["sentences"], need=re.compile(r"gebyr|opskrivning|oprettelse|kontingent", re.I))
    res["wait"] = first_match(WAIT_RE, res["sentences"], need=re.compile(r"ventetid|venter|vente", re.I))
    res["_soup"] = soup
    return res


def sub_page_links(soup, base: str, kind: str = "own") -> list[str]:
    """Undersider med "venteliste"/"opskriv" på samme vært.

    På administratorværter (flere foreninger på samme domæne) følges kun stier
    UNDER startsidens sti – ellers kan en oversigt over andre foreningers lister
    blive læst som denne forenings side.
    """
    host = urllib.parse.urlparse(base).netloc.lower()
    base_path = urllib.parse.urlparse(base).path.rstrip("/")
    out: list[str] = []
    for a in soup.find_all("a", href=True):
        try:
            href = urllib.parse.urljoin(base, a["href"].strip())
            p = urllib.parse.urlparse(href)
        except ValueError:  # ugyldigt link på siden, fx "http://[indsæt link]"
            continue
        if p.scheme not in ("http", "https") or p.netloc.lower() != host:
            continue
        clean = urllib.parse.urlunparse((p.scheme, p.netloc, p.path, "", p.query, ""))
        if clean.rstrip("/") == base.split("#")[0].rstrip("/"):
            continue
        if kind == "admin" and not (base_path and p.path.startswith(base_path + "/")):
            continue
        hay = (_ws(a.get_text(" ")) + " " + p.path).lower()
        if "venteliste" in hay or "opskriv" in hay:
            if clean not in out and not any(clean.rstrip("/") == o.rstrip("/") for o in out):
                out.append(clean)
    return out[:3]


# ---------------------------------------------------------------- læs én kandidat
def read_candidate(fid: int, url: str, kind: str, follow: bool = True) -> dict:
    r = common.fetch(url)
    out = {
        "id": fid, "url": url, "final_url": r.get("final_url") or url, "fetched": r.get("fetched"),
        "ok": False, "error": r.get("error"), "kind": kind, "title": "", "name": None, "addresses": [], "homes": None,
        "buttons": [], "lists": [], "sentences": [], "fee": None, "wait": None, "website": None, "desc": None,
        "sub_pages": [], "reader": "python",
    }
    if r.get("error") or r.get("status") != 200:
        out["error"] = out["error"] or f"HTTP {r.get('status')}"
        return out
    ex = extract_page(r["html"], out["final_url"], kind)
    soup = ex.pop("_soup")
    if not common.page_text(r["html"]).strip():
        out["error"] = "ingen tekst på siden"
        return out
    out.update(ex)
    out["ok"] = True
    if follow and kind != "waitly":
        out["sub_pages"] = sub_page_links(soup, out["final_url"], kind)
    return out
    return out


def read_association(c: dict) -> list[dict]:
    """Aflæs alle kandidat-sider for én forening (inkl. undersider og hjemmeside fra Waitly)."""
    reads: list[dict] = []
    for cd in c["candidates"]:
        if urllib.parse.urlparse(cd["url"]).netloc.lower() in common.BLOCKED_HOSTS:
            continue
        rd = read_candidate(c["id"], cd["url"], cd["kind"])
        reads.append(rd)
        # Undersider aflæses som selvstændige sider (egen URL = egen kilde)
        for sp in rd.get("sub_pages") or []:
            sub = read_candidate(c["id"], sp, cd["kind"], follow=False)
            sub["parent"] = rd["url"]
            reads.append(sub)
    # Hjemmeside oplyst på en Waitly-side læses også (tilknytningen afgøres i validate).
    known = {cd["url"].rstrip("/") for cd in c["candidates"]}
    for rd in [x for x in reads if x["kind"] == "waitly" and x["ok"] and x.get("website")]:
        w = rd["website"].strip()
        if not w.startswith("http"):
            w = "https://" + w
        host = urllib.parse.urlparse(w).netloc.lower()
        if w.rstrip("/") in known or host in common.BLOCKED_HOSTS or "waitly" in host:
            continue
        known.add(w.rstrip("/"))
        from classify import kind_of
        rx = read_candidate(c["id"], w, kind_of(w))
        rx["via"] = "hjemmeside oplyst på " + rd["url"]
        reads.append(rx)
        for sp in rx.get("sub_pages") or []:
            sub = read_candidate(c["id"], sp, rx["kind"], follow=False)
            sub["parent"] = rx["url"]
            reads.append(sub)
    return reads


def run(args) -> None:
    from concurrent.futures import ThreadPoolExecutor

    limit = getattr(args, "limit", None)
    cands = common.load_json("candidates.json", [])
    if limit:
        cands = cands[:limit]
    path = os.path.join("read", "reads.json")
    # Foreningerne læses parallelt; grænsen på 1 kald/s pr. domæne håndhæves i common.fetch.
    workers = int(os.environ.get("ANDEL_WORKERS", "12"))
    results: list[list[dict] | None] = [None] * len(cands)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(read_association, c): i for i, c in enumerate(cands)}
        done = 0
        for f in __import__("concurrent.futures").futures.as_completed(futs):
            try:
                results[futs[f]] = f.result()
            except Exception as e:  # én forenings side må ikke vælte de andre
                print(f"  ! {cands[futs[f]].get('id')}: {type(e).__name__}: {e}"[:200])
            done += 1
            if done % 50 == 0:
                print(f"  {done}/{len(cands)} foreninger læst", flush=True)
    reads = [r for lst in results for r in (lst or [])]  # samme rækkefølge som candidates.json
    common.save_json(path, reads)
    ok = sum(1 for r in reads if r["ok"])
    print(f"read: {len(reads)} aflæsninger for {len(cands)} foreninger, {ok} ok, {len(reads) - ok} fejlede; "
          f"{sum(1 for r in reads if r['buttons'])} med knapper")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    run(ap.parse_args())
