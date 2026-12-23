"""Præcis placering ud fra et lokalt adresseregister (data/adresser.json.gz).

Registeret laves af scripts/make_adresser.py ud fra OpenStreetMap og kræver ingen opslag på nettet.
"""
from __future__ import annotations

import gzip
import json
import re

from classify import street_numbers
from common import area_for_zip, dpath, fold

_REG: dict | None = None


def register() -> dict:
    global _REG
    if _REG is None:
        try:
            with gzip.open(dpath("adresser.json.gz"), "rt", encoding="utf-8") as f:
                _REG = json.load(f)
        except FileNotFoundError:
            _REG = {}
    return _REG


def find(ad: str, zip_: int | None = None, area: str | None = None) -> tuple[list[float], bool] | None:
    """(koordinat, præcis?) for "Gade nr[bogstav]". Samme vejnavn findes i flere bydele, så postnummer
    eller bydel skal passe. "præcis" er False, når husnummeret kun findes som nabonummer (±4)."""
    reg = register()
    area = area or area_for_zip(zip_)
    # "(18a)" og etager er ikke husnumre; kun den første gade i adressen er foreningens placering
    for key, nums in street_numbers(ad or "").items():
        st = reg.get(key)
        if not st:
            continue
        n0 = min(nums)
        m = re.search(rf"(?<!\d){n0}\s*([a-z])\b", fold(ad))

        def ok(pts):
            hit = [p for p in pts if zip_ and p[0] == int(zip_)] or [p for p in pts if area and area_for_zip(p[0]) == area]
            if not hit and not zip_ and not area:
                hit = pts if len(pts) == 1 else []
            return [hit[0][1], hit[0][2]] if hit else None

        def variants(n):
            exact = ([f"{n}{m.group(1)}"] if m and n == n0 else []) + [str(n)]
            return exact + sorted(k for k in st if re.fullmatch(rf"{n}[a-z]", k))

        for n in sorted(nums):
            for k in variants(n):
                c = ok(st.get(k, []))
                if c:
                    return c, True
        for d in (2, -2, 4, -4):
            for k in variants(n0 + d):
                c = ok(st.get(k, []))
                if c:
                    return c, False
    return None


def find_street(text: str, zip_: int | None = None, area: str | None = None) -> list[float] | None:
    """Midten af en gade uden husnummer ("Skoleholdervej, Bispebjerg") – altid omtrentlig."""
    from classify import _street_key

    area = area or area_for_zip(zip_)
    name = re.sub(r"^\s*a/b\s+", "", re.split(r",", text or "")[0], flags=re.I)
    st = register().get(_street_key(fold(name))) or {}
    pts = sorted((p[1], p[2]) for v in st.values() for p in v if p[0] == zip_ or area_for_zip(p[0]) == area)
    return list(pts[len(pts) // 2]) if pts else None
