"""Statusregel og tilknytningsregel (SPEC.md, "Statusregler og verifikation").

Deterministisk. Input er en aflæsning (afskrift, se agents/SKEMA_aflaesning.md)
og en forening. Output er en afgørelse med status, citat, kilde og begrundelse.

Status:
  closed – siden skriver udtrykkeligt, at listen er lukket/fyldt/ikke mulig.
  open   – siden skriver, at listen er åben, eller har en aktiv tilmeldingsknap
           (app.waitly.dk/signup, "Start opskrivning", "Tilmeld dig nu" …).
  nv     – alt andet (inkl. "ikke via Waitly", ingen tekst, kan ikke hentes,
           kan ikke knyttes sikkert til foreningen).
Tvivl ⇒ nv.
"""
from __future__ import annotations

import datetime as _dt
import re
import urllib.parse

try:  # kørsel som modul eller som script
    from .common import area_for_zip, fold, norm_name, slug_name, zip_ok_for_area
except ImportError:  # pragma: no cover
    from common import area_for_zip, fold, norm_name, slug_name, zip_ok_for_area

QMAX = 110

MONTHS = ["januar", "februar", "marts", "april", "maj", "juni", "juli", "august",
          "september", "oktober", "november", "december"]

ADMIN_HOSTS = ("probo.dk", "byogbolig.com", "flatr.dk", "dabea.dk", "housing.vg.dk",
               "aeaforeninger.dk", "cobblestone.dk", "deas.dk", "boligexperten.dk", "oadv.dk")
NEVER_SOURCE = ("andelsbasen.dk", "ventelistevalg.dk")
# kataloger og virksomhedsregistre: aldrig foreningens hjemmeside
DIRECTORY = ("paqle.dk", "andelsnoglen.dk", "virmo.dk", "vores-frederiksberg.dk", "cylex.dk", "ownr.dk", "krak.dk", "proff.dk", "facebook.com")
# foreningens side hos en administrator eller et ventelistesystem: linkes, men kaldes ikke "egen hjemmeside"
ADMIN_SITE = ("byogbolig.com", "flatr.dk", "dabea.dk", "homannlaw.dk")


def on_host(url: str | None, hosts) -> bool:
    h = host_of(url or "")
    return any(h == x or h.endswith("." + x) for x in hosts)


# ------------------------------------------------------------------ tekstmønstre
_LIST = r"(?:venteliste\w*|(?:den\s+)?(?:eksterne\s+|interne\s+)?liste[n]?|opskrivning\w*|tilmelding\w*)"
_PT = r"(?:\s+(?:p\.?\s?t\.?|pt\.?|desværre|midlertidigt|nu|for\s+tiden|i\s+øjeblikket|helt|igen))*"

CLOSED_RX = [
    re.compile(_LIST + r"\s+er" + _PT + r"\s+(?:lukket|fyldt|fuld(?:t\s+booket)?)\b", re.I),
    re.compile(r"\blukket\s+for\s+(?:nye\s+)?(?:til|op)?(?:melding|skrivning|skrivninger|optag|tilgang)", re.I),
    re.compile(_LIST + r"\s+(?:er\s+)?lukket\b", re.I),
    # "Ekstern – for nuværende lukket" (overskrift), "den eksterne venteliste pr 01/06-2024 lukket"
    re.compile(r"\bekstern\w*(?:\s+venteliste\w*)?\s*[–—:-]\s*(?:for\s+nuværende\s+|p\.?\s?t\.?\s+|i\s+øjeblikket\s+|midlertidigt\s+)?lukket\b", re.I),
    re.compile(_LIST + r"\s+(?:er\s+)?pr\.?\s*[\d/.\-]{6,10}\s+(?:midlertidigt\s+)?lukket\b", re.I),
    # foreningen har slet ingen venteliste (hverken intern eller ekstern) → ikke muligt at skrive sig op
    re.compile(r"\b(?:der\s+er|vi\s+har|foreningen\s+har)\s+(?:ikke\s+(?:nogen\s+)?|ingen\s+|hverken\s+intern\s+eller\s+ekstern\s+)venteliste"
               r"(?:\s+i\s+(?:andels\w*|foreningen|ejendommen))?\s*(?=[.!;]|$|\s+og\s+(?:h|derfor))", re.I),
    re.compile(r"\b(?:ikke|ikke\s+længere)\s+(?:muligt?|mulighed\s+for)\s+(?:at\s+)?(?:blive\s+|komme\s+)?(?:skrive\w*|skrevet|optage\w*|tilmelde\w*|på)\b[^.]{0,40}\b(?:venteliste|listen|op)", re.I),
    re.compile(r"\b(?:tager|modtager|optager)\s+(?:p\.?t\.?\s+)?ikke\s+(?:flere|nye)\b", re.I),
    re.compile(_LIST + r"\s+er\s+(?:p\.?t\.?\s+)?ikke\s+(?:længere\s+)?åben", re.I),
]

_ND = r"(?:[^.]|(?<=\bjf)\.|(?<=\bca)\.|(?<=\bevt)\.|(?<=\bbl\.a)\.)"  # tillad forkortelsers punktum
INDST_OPEN_RX = re.compile(
    r"(?:for\s+at\s+(?:blive|komme)\s+(?:optaget|skrevet\s+op|opskrevet|på)\b" + _ND + r"{0,60}?\b(?:skal|kræver|må)\b" + _ND + r"{0,40}?\bindstill\w*"
    r"|\b(?:opskrivning|optagelse|optag)\b" + _ND + r"{0,50}?\bsker\b" + _ND + r"{0,40}?\bved\s+(?:skriftlig\s+)?indstilling"
    r"|\b(?:opskrivning|optagelse)\b" + _ND + r"{0,30}?\bkræver\b" + _ND + r"{0,20}?\bindstilling)",
    re.I,
)
OPEN_RX = [
    re.compile(_LIST + r"\s+er" + _PT + r"\s+åben\b", re.I),
    re.compile(r"\båben\s+for\s+(?:nye\s+)?(?:til|op)?(?:melding|skrivning|skrivninger|optag)", re.I),
    re.compile(r"\b(?:venteliste\w*|listen)\s+(?:er\s+)?(?:igen\s+)?åbnet\b", re.I),
]

# Generelle vendinger, der ikke tæller som status for netop denne liste.
GENERIC_RX = re.compile(
    r"(spørg|forhør|om\s+(?:venteliste\w*|listen)\s+er|hvis\s+(?:venteliste\w*|listen)|nogle\s+foreninger|"
    r"mange\s+foreninger|andre\s+foreninger|åben\s+hus|åbent\s+hus|gården\s+er\s+åben|åben\s+ud\s+til|"
    r"medmindre|undtagen|kan\s+være\s+(?:lukket|åben)|når\s+(?:venteliste\w*|listen)\s+(?:er\s+)?(?:lukket|åben)|"
    r"hvorvidt|uanset)",
    re.I,
)

NOT_VIA_WAITLY_RX = re.compile(r"\bikke\s+(?:\w+\s+){0,3}via\s+waitly|\bikke\s+på\s+waitly|\bikke\s+gennem\s+waitly", re.I)

OPEN_BUTTON_TEXTS = re.compile(r"^\s*(tilmeld\s+dig\s+(?:listen|nu|ventelisten|her)|start\s+opskrivning|skriv\s+dig\s+op(?:\s+(?:nu|her|på\s+ventelisten))?|opskriv\s+dig(?:\s+nu)?|bliv\s+skrevet\s+op)\s*[!.]*\s*$", re.I)
NONLIST_BUTTON = re.compile(r"nyhedsbrev|newsletter|mailchimp|list-manage|subscribe|login|log\s*ind|vejledning|guide|faq|kontakt|nyheder|mailto:", re.I)

NEWSLETTER_CTX = re.compile(r"nyhedsbrev|newsletter|mailchimp|list-manage", re.I)

LIMITED_RX = re.compile(
    r"\b(?:kun|alene|udelukkende)\b[^.]{0,80}?\b(?:i|i\s+løbet\s+af)\s+(" + "|".join(MONTHS) + r")"
    r"((?:\s*(?:,|og|eller|-|–|til)\s*(?:" + "|".join(MONTHS) + r"))*)\b",
    re.I,
)
LIMITED_CTX = re.compile(r"venteliste|opskriv|skrive\s+sig|tilmeld", re.I)


def _q(text: str, m: re.Match | None = None) -> str:
    """Citat ≤ QMAX tegn, centreret om matchet."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if len(t) <= QMAX:
        return t
    if m is None:
        return t[: QMAX - 1].rstrip() + "…"
    a, b = m.start(), m.end()
    pad = max(0, (QMAX - 2 - (b - a)) // 2)
    s = max(0, a - pad)
    e = min(len(t), s + QMAX - 2)
    s = max(0, e - (QMAX - 2))
    out = t[s:e].strip()
    return ("…" if s > 0 else "") + out + ("…" if e < len(t) else "")


# ------------------------------------------------------------------ adresser
_STREET_NUM = re.compile(
    r"([A-Za-zÆØÅæøåÉéÜüÖöÄä][A-Za-zÆØÅæøåÉéÜüÖöÄä.'´ ]{1,40}?)\s+(\d{1,4})\s*([A-Za-z])?"
    r"(?:\s*(?:-|–|til)\s*(\d{1,4})\s*([A-Za-z])?)?"
    r"((?:\s*(?:,|og|&)\s*\d{1,4}\s*[A-Za-z]?(?:\s*-\s*\d{1,4})?)*)",
)
_NOISE_WORDS = {"a b", "ab", "abf", "a", "b", "andelsboligforeningen", "andelsboligforening", "af", "st", "th", "tv", "mf", "sal", "nr", "og"}


# ikke andelsboligforeninger
NOT_ANDEL_RX = re.compile(r"^(?:E/F|EF\b|Ejerforening|EJD\b|Grundejerforening|G[åa]rdlaug)|garageudlejning|g[åa]rdlauget", re.I)

_STREET_ABBR = {"ndr": "nordre", "sdr": "soender", "gl": "gammel", "sct": "sankt", "skt": "sankt", "chr": "christian", "dr": "doktor",
                "kgs": "kongens"}


def _street_key(s: str) -> str:
    s = " ".join(_STREET_ABBR.get(w, w) for w in norm_name(s).split())
    s = re.sub(r"\b(a b|abf|ab|af)\b", " ", s)
    s = re.sub(r"\balle\b", "alle", s)
    s = s.replace(" ", "")
    s = re.sub(r"(gade|vej|alle|boulevard|plads|stræde|straede|have|park|torv|passage)$", r"\1", s)
    return s


def street_numbers(text: str) -> dict[str, set[int]]:
    """{gade-nøgle: {husnumre}} fra en tekst som "Bentzonsvej 17-19" eller "Ved Hegnet 1-3, A.L. Drewsens Vej 9B"."""
    out: dict[str, set[int]] = {}
    t = re.sub(r"\b(\d{4})\s+[A-ZÆØÅ][a-zæøå]+(\s+[A-ZÆØÅ]{1,2}\b)?", " ", text or "")  # fjern "2000 Frederiksberg"
    t = re.sub(r",\s*(?:st|kl|\d{1,2}\.)\.?(?:\s*(?:th|tv|mf|\d+)\b\.?)?", ",", t, flags=re.I)  # etage
    for m in _STREET_NUM.finditer(t):
        name = m.group(1).strip(" .,'")
        words = [w for w in re.split(r"\s+", fold(name)) if w]
        # skær ord væk forfra, der ikke er del af gadenavnet (fx "A/B", "og")
        while words and (words[0] in _NOISE_WORDS or words[0] in ("a/b",)):
            words = words[1:]
        if not words:
            continue
        key = _street_key(" ".join(words))
        if len(key) < 4:
            continue
        a = int(m.group(2))
        nums = {a}
        if m.group(4):
            b = int(m.group(4))
            if a < b <= a + 80:
                step = 2 if (a % 2) == (b % 2) else 1
                nums.update(range(a, b + 1, step))
        for extra in re.findall(r"(\d{1,4})(?:\s*-\s*(\d{1,4}))?", m.group(6) or ""):
            x = int(extra[0])
            nums.add(x)
            if extra[1]:
                y = int(extra[1])
                if x < y <= x + 80:
                    nums.update(range(x, y + 1, 2 if x % 2 == y % 2 else 1))
        out.setdefault(key, set()).update(nums)
    return out


def zips_in(text: str) -> list[int]:
    return [int(z) for z in re.findall(r"\b(1\d{3}|2\d{3})\s+(?:[A-ZÆØÅ][a-zæøå]+)", text or "")]


def host_of(url: str) -> str:
    try:
        h = (urllib.parse.urlparse(url or "").hostname or "").lower().rstrip(".")
    except ValueError:  # ugyldig adresse
        return ""
    return h[4:] if h.startswith("www.") else h


def kind_of(url: str) -> str:
    h = host_of(url)
    if h.endswith("waitly.eu"):
        return "waitly"
    if any(h == a or h.endswith("." + a) for a in ADMIN_HOSTS):
        return "admin"
    return "own"


def waitly_slug(url: str) -> tuple[int | None, str | None]:
    m = re.search(r"waitly\.eu/da/foreninger/(\d{4})-[^/]+/([^/?#]+)", url or "")
    return (int(m.group(1)), m.group(2)) if m else (None, None)


_PLACE_SUFFIX = re.compile(
    r"[,\s]+(?:(?:\d{4}\s+)?(?:københavn|kbh)\.?\s*[a-zø]{0,2}|frederiksberg(?:\s+c)?|amager|østerbro|nørrebro|vesterbro|"
    r"indre\s+by|valby|vanløse|brønshøj|nordvest|sydvest|christianshavn|islands\s+brygge|ørestad|sundby)\s*$",
    re.I,
)


def name_key(name: str) -> str:
    """Foreningens egentlige navn: uden parentes-tilføjelser og uden stednavn som efterled.

    "A/B Sundbyhave, Amager" → "sundbyhave"; "A/B Sundbyvester (Irlandsvej)" → "sundbyvester".
    Tal i navnet bevares ("Bentzonsvej 17-19" ≠ "Bentzonsvej").
    """
    s = re.sub(r"\([^)]*\)", " ", name or "")
    for _ in range(2):
        t = _PLACE_SUFFIX.sub("", s.strip())
        if not norm_name(t):  # navnet er selve stednavnet
            break
        s = t
    return norm_name(s)


def _compact(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", fold(s))


# ------------------------------------------------------------------ tilknytning
def affiliation(rec: dict, rd: dict) -> dict:
    """Hører siden til foreningen? Returnerer {ok, rule, reason, note}.

    Én af:
      A) gadenavn på siden findes i foreningens navn/adresse OG husnummer inden for intervallet;
      B) Waitly: navnet (overskrift, ellers slug) svarer præcist til foreningens navn inkl. tal;
      C) foreningens eget domæne / administratorside hvis vært eller sti indeholder navnet.
    Afvis hvis postnummer ikke passer til bydel, eller siden viser samme gade med et andet nummer.
    """
    url = rd.get("final_url") or rd.get("url") or ""
    h = host_of(url)
    if any(h == d or h.endswith("." + d) for d in NEVER_SOURCE) or h == "app.waitly.dk":
        return {"ok": False, "rule": "kilde", "reason": f"{h} må ikke være kilde til status", "note": ""}

    area = rec.get("a") or ""
    rname = rec.get("n") or ""
    raddr = rec.get("ad") or ""
    rec_streets: dict[str, set[int]] = {}
    for src in (rname, raddr):
        for k, v in street_numbers(src).items():
            rec_streets.setdefault(k, set()).update(v)
    rec_street_text = _compact(rname + " " + raddr)

    addrs = list(rd.get("addresses") or [])
    page_streets: dict[str, set[int]] = {}
    for a in addrs:
        for k, v in street_numbers(a).items():
            page_streets.setdefault(k, set()).update(v)

    # --- postnummer vs. bydel
    kind = rd.get("kind") or kind_of(url)
    wz, slug = waitly_slug(url) if kind == "waitly" else (None, None)
    if wz is not None and not zip_ok_for_area(wz, area):
        return {"ok": False, "rule": "postnr", "reason": f"Waitly-stiens postnummer {wz} passer ikke til bydelen {area}", "note": ""}
    page_zips = [z for a in addrs for z in zips_in(a)]
    zip_conflict = bool(page_zips) and not any(zip_ok_for_area(z, area) for z in page_zips)

    # --- A) gade + nummer
    street_hit = None
    street_conflict = None
    def _rkey(k: str) -> str | None:
        for rk in rec_streets:
            if rk == k or (min(len(rk), len(k)) >= 6 and (rk.endswith(k) or k.endswith(rk))):
                return rk
        return None

    for k, nums in page_streets.items():
        rk = _rkey(k)
        if rk or k in rec_street_text:
            rnums = rec_streets.get(rk) or set() if rk else set()
            if rnums and nums & rnums:
                street_hit = (k, sorted(nums & rnums)[0])
            elif rnums:
                street_conflict = (k, sorted(nums), sorted(rnums))

    # --- B) Waitly-navn
    name_hit = False
    bad_digits = ""
    shown = rd.get("name") or ""
    rn = norm_name(rname)
    if kind == "waitly":
        if shown:
            name_hit = name_key(shown) == name_key(rname)
        elif slug:
            name_hit = slug_name(slug) == name_key(rname)
        if name_hit and slug:
            # SPEC: sluggen skal svare præcist til navnet inkl. tal ("2016-ab-den-kongelige-familie" ≠ "A/B Den Kongelige Familie")
            sd = set(re.findall(r"\d+", slug))
            nd = set(re.findall(r"\d+", rname))
            founding = set(re.findall(r"\baf\s+(\d{4})\b", rname, re.I))
            if (sd - nd) or ((nd - founding) - sd):
                name_hit = False
                bad_digits = f"Waitly-sluggen ({slug}) har ikke de samme tal som foreningens navn"
        qual = re.search(r"\(([^)]*)\)", rname)
        if name_hit and qual and re.search(r"(?:vej|gade|allé|alle|plads|stræde|vænge|boulevard|park|have)\b", qual.group(1), re.I):
            hay = _compact(" ".join([shown] + list(addrs) + list(rd.get("sentences") or []) + [rd.get("desc") or ""]))
            if _compact(qual.group(1)) not in hay:
                name_hit = False
                bad_digits = f"Foreningens navn har tilføjelsen ({qual.group(1)}), som ikke står på Waitly-siden"

    # --- C) eget domæne / administrator
    # Et domæne-/sti-led skal svare PRÆCIST til navnet (uden A/B-præfiks og tal) –
    # delstrenge tæller ikke ("A/B Strand" ≠ abstrandbo.dk, "A/B Jæger" ≠ abjaegerbo.dk).
    dom_hit = False
    dom_named_street = ""
    if kind in ("own", "admin"):
        p = urllib.parse.urlparse(url)
        labels = h.split(".")[:-1]
        if kind == "admin":
            adm = next((a for a in ADMIN_HOSTS if h == a or h.endswith("." + a)), "")
            labels = h[: -len(adm)].strip(".").split(".") if adm and h != adm else []
            labels += [seg for seg in p.path.split("/") if seg]
        generic = {"www", "venteliste", "ventelister", "beboer", "forening", "foreninger", "andelsbolig", "index", "home"}
        rec_nums = set().union(*rec_streets.values()) if rec_streets else set()
        name_digits = set(int(x) for x in re.findall(r"\d+", rn))
        cores = {_compact(re.sub(r"\d+\s*[a-z]?\b", " ", x)) for x in (rn, name_key(rname))}
        cores = {c for c in cores if len(c) >= 4}
        name_has_digits = bool(re.search(r"\d", rname))
        for lab in labels:
            if lab.lower() in generic:
                continue
            tok = _compact(urllib.parse.unquote(lab))
            digits = set(int(x) for x in re.findall(r"\d+", lab))
            letters = re.sub(r"\d+", "", tok)
            variants = {letters}
            for pre in ("andelsboligforeningen", "abf", "ab", "af"):
                if letters.startswith(pre) and len(letters) > len(pre) + 2:
                    variants.add(letters[len(pre):])
            nums_ok = not digits or bool(digits & (rec_nums | name_digits))
            if not nums_ok:
                continue
            if variants & cores:
                # domænet er opkaldt efter en gade, som siden viser, og som ikke er foreningens
                # (ab-lykkesholm.dk = "Lykkesholms Allé 5 A-E" ≠ "A/B Lykkesholm", Lyøvej 2)
                named_after = [k for k in page_streets for v in variants if len(v) >= 5 and k.startswith(v) and k != v]
                if named_after and not any(_rkey(k) for k in named_after):
                    dom_named_street = named_after[0]
                    break
                dom_hit = True
                break
            # forkortet domæne ("dronningolga" for "Dronning Olgas Vej") kun for navne uden tal
            if not name_has_digits and any(len(v) >= 8 and c.startswith(v) and len(c) - len(v) <= 5 for v in variants for c in cores):
                dom_hit = True
                break

    # --- afgørelse
    if zip_conflict and not (name_hit or dom_hit):
        return {"ok": False, "rule": "postnr", "reason": f"Sidens postnummer {page_zips} passer ikke til bydelen {area}", "note": ""}
    if street_hit:
        return {"ok": True, "rule": "A", "reason": f"Gade og husnummer passer ({street_hit[0]} {street_hit[1]})", "note": ""}
    if street_conflict and not name_hit:
        k, pn, rnum = street_conflict
        return {"ok": False, "rule": "anden-forening", "reason": f"Siden viser samme gade med husnummer {pn}, foreningen har {rnum}", "note": ""}
    if name_hit:
        note = ""
        if addrs:
            note = f"Waitly viser kontaktadressen {addrs[0].split(',')[0].strip()}."
        return {"ok": True, "rule": "B", "reason": "Waitly-navnet svarer præcist til foreningens navn", "note": note if addrs and not street_hit else ""}
    if not dom_hit and rd.get("_via_ok") and kind in ("own", "admin"):
        # hjemmesiden er oplyst på foreningens (tilknyttede) Waitly-side og viser foreningens præcise navn
        ttl = rd.get("title") or ""
        if name_key(rd.get("name") or "") == name_key(rname) or any(name_key(x) == name_key(rname) for x in re.split(r"\s[|–-]\s", ttl)):
            dom_hit = True
    if dom_hit:
        if street_conflict:
            k, pn, rnum = street_conflict
            return {"ok": False, "rule": "anden-forening", "reason": f"Domænet ligner foreningens, men siden viser husnummer {pn} (foreningen: {rnum})", "note": ""}
        return {"ok": True, "rule": "C", "reason": f"Foreningens eget domæne/administratorside ({h})", "note": ""}
    if dom_named_street:
        return {"ok": False, "rule": "anden-forening", "reason": f"Domænet er opkaldt efter gaden på siden ({dom_named_street}), ikke foreningens adresse", "note": ""}
    if bad_digits:
        return {"ok": False, "rule": "navn", "reason": bad_digits, "note": ""}
    return {"ok": False, "rule": "ingen", "reason": "Siden kan ikke knyttes sikkert til foreningen (hverken gade+nr, navn eller domæne)", "note": ""}


# ------------------------------------------------------------------ status
def _texts(rd: dict) -> list[str]:
    out = [s for s in (rd.get("sentences") or []) if s]
    return out


def _period_ok(months: list[str], vdate: str, is_range: bool = False) -> bool:
    """Er aflæsningsdatoens måned i perioden? "december og januar" = de to måneder;
    "november–januar" = interval (kan gå hen over nytår)."""
    try:
        m = _dt.date.fromisoformat(vdate[:10]).month
    except Exception:
        return False
    idx = [MONTHS.index(x.lower()) + 1 for x in months if x]
    if is_range and len(idx) == 2:
        a, b = idx
        return a <= m <= b if a <= b else (m >= a or m <= b)
    return m in idx


_NEG_BEFORE = re.compile(r"\b(?:ikke|aldrig|ingen)\b(?:\s+\S+){0,2}\s*$", re.I)


def _negated(t: str, m: re.Match) -> bool:
    """"Listen er ikke lukket for tilmelding" / "ikke åben for opskrivning": nægtet udsagn."""
    if re.match(r"\s*(ikke|aldrig)\b", m.group(0), re.I):
        return False  # mønsteret indeholder selv negationen
    if re.search(r"\bikke\b", m.group(0), re.I):
        return False
    pre = t[: m.start()]
    pre = re.split(r"[–—,;:.!?]|\bmen\b", pre)[-1]  # kun samme sætningsled
    return bool(_NEG_BEFORE.search(pre))


def status_of(rd: dict, vdate: str) -> dict:
    """Statusregel på én aflæsning. Returnerer {s, vq, rule}."""
    if not rd.get("ok"):
        return {"s": "nv", "vq": None, "rule": "kunne ikke hentes: " + str(rd.get("error") or "")[:80]}
    texts = _texts(rd)

    # 1) Lukket
    for t in texts:
        if GENERIC_RX.search(t):
            continue
        for rx in CLOSED_RX:
            m = rx.search(t)
            if (m and not _negated(t, m) and not re.search(r"\b(?:er|bliver)\s+ikke\s+(?:længere\s+)?(?:lukket|fyldt)", t, re.I)
                    and not (re.search(r"\bintern", t[max(0, m.start() - 15):m.end()], re.I)
                             and not re.search(r"ekstern", m.group(0), re.I))  # den interne liste siger intet om opskrivning udefra
                    and not re.search(r"^[^.]{0,60}?\bmen\b[^.]{0,60}\b(?:åben|skrive\s+dig\s+op|opskriv|tilmeld)", t[m.end():], re.I)):
                return {"s": "closed", "vq": _q(t, m), "rule": "lukket-tekst"}

    # 3a) "ikke via Waitly" ⇒ nv
    for t in texts:
        m = NOT_VIA_WAITLY_RX.search(t)
        if m:
            return {"s": "nv", "vq": _q(t, m), "rule": "ikke-via-waitly"}

    # Tidsbegrænset opskrivning
    for t in texts:
        m = LIMITED_RX.search(t)
        if m and LIMITED_CTX.search(t) and not GENERIC_RX.search(t):
            months = [m.group(1)] + re.findall("|".join(MONTHS), m.group(2) or "", re.I)
            is_range = bool(re.search(r"(?:-|–|til)\s*(?:" + "|".join(MONTHS) + ")", m.group(0), re.I))
            if _period_ok(months, vdate, is_range):
                return {"s": "open", "vq": _q(t, m), "rule": "tidsbegrænset-i-perioden"}
            return {"s": "nv", "vq": _q(t, m), "rule": "tidsbegrænset-uden-for-perioden"}

    # 2) Åben: knap
    for b in rd.get("buttons") or []:
        txt = (b.get("text") or "").strip()
        href = b.get("href") or ""
        if NONLIST_BUTTON.search(txt) or NONLIST_BUTTON.search(href):
            continue
        if "app.waitly.dk/signup/" in href:
            return {"s": "open", "vq": _q(f"Knap: “{txt or 'Tilmeld'}” ({href.split('?')[0][:40]}…)") if False else _q(f"Knap: “{txt or 'Tilmeld dig listen'}”"), "rule": "waitly-signup-knap", "href": href}
        if NEWSLETTER_CTX.search(b.get("ctx") or ""):
            continue
        if OPEN_BUTTON_TEXTS.match(txt) and not href.startswith("#"):
            # Knap uden href = formular-/JS-knap (fx flatr "Start opskrivning", dabea "Tilmeld dig nu")
            return {"s": "open", "vq": _q(f"Knap: “{txt}”"), "rule": "tilmeldingsknap", "href": href or None}
    # 2) Åben: tekst
    for t in texts:
        if GENERIC_RX.search(t):
            continue
        for rx in OPEN_RX:
            m = rx.search(t)
            if m and not _negated(t, m):
                return {"s": "open", "vq": _q(t, m), "rule": "åben-tekst"}
    # Opskrivningsprocedure kun for indstillede ("For at blive optaget på listen skal man indstilles
    # af en andelshaver"): listen tager imod opskrivninger → åben, acc = indstilling (SPEC regel 2).
    for t in texts:
        if GENERIC_RX.search(t) or re.search(r"\bintern", t, re.I):
            continue
        m = INDST_OPEN_RX.search(t)
        if m and not _negated(t, m):
            return {"s": "open", "vq": _q(t, m), "rule": "indstilling-procedure"}
    return {"s": "nv", "vq": None, "rule": "ingen statustekst"}


# ------------------------------------------------------------------ adgang
_LISTCTX = re.compile(r"venteliste|opskriv|optag|skrive\s+sig\s+op|\bliste[n]?\b", re.I)
_IND = re.compile(
    r"(indstill\w*|sponsor\w*|anbefal\w*|nominer\w*|kender\s+en\s+andelshaver|relation\s+til)", re.I)
_IND_WHO = re.compile(r"andelshaver|medlem|beboer|bestyrelse", re.I)
_RESTRICT = re.compile(r"\b(kun|alene|udelukkende|kræver|krav|skal|medmindre|forudsætter|dog\s+kun)\b", re.I)
_BEB = re.compile(r"\b(kun|alene|udelukkende)\s+(?:for\s+|åben\s+for\s+)?(?:nuværende\s+)?(beboere|andelshavere|medlemmer)\b", re.I)


def access_of(rd: dict) -> tuple[str, str | None]:
    """'alle' / 'indstilling' / 'beboere' ud fra listetyper og sætninger.

    En sætning tæller kun, hvis den handler om ventelisten (venteliste/opskriv/optag i
    samme sætning) – "Facebook-gruppe (kun for beboere)" tæller ikke.
    """
    names = [fold(x.get("name") or "") for x in rd.get("lists") or []]
    ext = any(("ekstern" in n or "offentlig" in n or n.strip() in ("venteliste", "ventelisten")) for n in names)
    ind_s = beb_s = None
    for t in _texts(rd):
        if not _LISTCTX.search(t) or GENERIC_RX.search(t):
            continue  # generelle vendinger ("Spørg, om … det kræver en relation") siger intet om denne forening
        if ind_s is None and _IND.search(t) and _IND_WHO.search(t) and _RESTRICT.search(t):
            ind_s = t
        if beb_s is None and _BEB.search(t) and not re.search(r"intern", t, re.I):
            beb_s = t  # sætninger om den interne liste beskriver ikke, hvem der kan komme på den eksterne
    if ind_s:
        return "indstilling", _q(ind_s)
    if ext:
        return "alle", None
    if names:
        if any(("indstil" in n or "relation" in n or "familie" in n or "nominer" in n) for n in names):
            return "indstilling", "Listetyper: " + ", ".join(x.get("name") for x in rd.get("lists"))
        # Listetyper vist, men ingen ekstern liste ⇒ kun for beboere/deres husstand
        return "beboere", "Listetyper (ingen ekstern liste): " + ", ".join(x.get("name") for x in rd.get("lists"))
    if beb_s:
        return "beboere", _q(beb_s)
    return "alle", None


# ------------------------------------------------------------------ samlet
def classify(rec: dict, rd: dict, vdate: str | None = None) -> dict:
    """Afgørelse for én (forening, aflæsning)."""
    vdate = vdate or (rd.get("fetched") or "")[:10]
    aff = affiliation(rec, rd)
    url = rd.get("final_url") or rd.get("url")
    out = {"id": rec.get("id"), "url": url, "vdate": vdate, "affil": aff}
    st = status_of(rd, vdate)
    out["page_status"] = st["s"]
    out["page_rule"] = st["rule"]
    out["page_vq"] = st.get("vq")
    if not aff["ok"]:
        out.update(s="nv", vq=None, rule="tilknytning afvist: " + aff["reason"])
    else:
        out.update(s=st["s"], vq=st.get("vq"), rule=st["rule"])
        if st.get("href"):
            out["signup"] = st["href"]
    acc, why = access_of(rd) if aff["ok"] else ("alle", None)
    if aff["ok"] and st["rule"] == "indstilling-procedure":
        acc, why = "indstilling", st.get("vq")
    out["acc"] = acc
    out["acc_why"] = why
    out["note"] = aff.get("note") or ""
    if out["s"] in ("open", "closed") and not (url and out["vq"] and vdate):
        out.update(s="nv", rule="mangler kilde/citat/dato")
    return out


def combine(decisions: list[dict]) -> dict:
    """Saml afgørelser for flere sider om samme forening.

    - Kun tilknyttede sider tæller.
    - closed og open fra forskellige sider ⇒ nv + flag til manuel gennemgang.
    - Ellers vinder en afgørende status (closed/open) over nv; Waitly foretrækkes ved lige.
    """
    ok = [d for d in decisions if d["affil"]["ok"]]
    dec = [d for d in ok if d["s"] in ("open", "closed")]
    kinds = {d["s"] for d in dec}
    if len(kinds) > 1:
        best = dict(dec[0])
        best.update(s="nv", vq=None, rule="konflikt mellem sider: " + "; ".join(f"{d['url']}={d['s']}" for d in dec), conflict=True)
        return best
    if dec:
        dec.sort(key=lambda d: (0 if "waitly.eu" in (d["url"] or "") else 1, 0 if d["s"] == "closed" else 1))
        best = dict(dec[0])
        # adgang: mest restriktive blandt tilknyttede sider
        order = {"beboere": 2, "indstilling": 1, "alle": 0}
        accs = sorted(ok, key=lambda d: -order.get(d["acc"], 0))
        if accs and order[accs[0]["acc"]] > order[best["acc"]]:
            best["acc"], best["acc_why"] = accs[0]["acc"], accs[0]["acc_why"]
        return best
    if ok:
        order = {"beboere": 2, "indstilling": 1, "alle": 0}
        best = dict(sorted(ok, key=lambda d: (0 if "waitly.eu" in (d["url"] or "") else 1))[0])
        accs = sorted(ok, key=lambda d: -order.get(d["acc"], 0))
        best["acc"], best["acc_why"] = accs[0]["acc"], accs[0]["acc_why"]
        return best
    if decisions:
        d = dict(decisions[0])
        d.update(s="nv", vq=None, acc="alle", note="")
        return d
    return {"s": "nv", "vq": None, "url": None, "rule": "ingen kandidat-sider", "acc": "alle", "note": "", "affil": {"ok": False, "rule": "ingen", "reason": "ingen sider"}}
