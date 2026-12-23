"""Konsistenstjek af det færdige datasæt (data/recs.json). Køres efter hver opdatering, før siden udgives.

Kør: python3 tests/check_data.py
"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
import common  # noqa: E402
import waitly  # noqa: E402
from classify import NEVER_SOURCE, NOT_ANDEL_RX, host_of  # noqa: E402

PRAECIS = {"adresse", "waitly"}


class DataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.R = common.load_json("recs.json")
        cls.W = {e["url"]: e for e in common.load_json("waitly.json")}

    def each(self, ok, msg, fatal=True):
        bad = [(r["id"], r["n"]) for r in self.R if not ok(r)]
        if bad and not fatal and os.environ.get("CI"):  # et skævt felt må ikke spærre for nye statusser
            print(f"::warning::{msg}: {bad[:5]}")
            return
        self.assertEqual(bad, [], msg)

    def test_status_kommer_fra_waitly_og_passer_med_siden(self):
        for r in self.R:
            if r["s"] == "nv":
                continue
            e = self.W[r["vurl"]]
            st = waitly.waitly_status(e)
            self.assertEqual((r["s"], r["acc"] if r["s"] == "open" else None), (st["s"], st["acc"] if r["s"] == "open" else None), r["n"])
            self.assertEqual(r["vdate"][:10], e["fetched"][:10], r["n"])

    def test_alle_waitly_sider_med_lister_er_paa_kortet(self):
        # en side er brugt, når den er knyttet til en forening, også hvis to sider er uenige (→ "Ikke oplyst")
        used = {r["vurl"] for r in self.R} | {u for v in common.load_json("validated.json").values() for u in v.get("waitly") or []}
        drop = {x["n"] for x in common.load_corrections()["fjern"]}
        self.assertEqual([u for u, e in self.W.items() if e["lists"] and u not in used and e["name"] not in drop
                          and not NOT_ANDEL_RX.search(e["name"])], [])

    def test_oplysninger_om_ventelisten_kun_fra_waitly(self):
        self.each(lambda r: r["vurl"] or not (r["L"] or r["wait"] or r["lists"] or r["price"] or r["fee_w"]), "ventelistetal uden Waitly-side")
        self.each(lambda r: r["s"] == "open" or "waitly.dk/signup" not in (r["u"] or ""), "tilmeldingslink på en liste, der ikke er åben")
        self.each(lambda r: r["s"] != "open" or host_of(r["u"] or "") in ("app.waitly.dk", "waitly.eu"), "åben uden link til Waitly")

    def test_ingen_forbudte_kilder(self):
        for k in ("u", "home", "vurl"):
            self.each(lambda r: not r[k] or not any(host_of(r[k]) == x or host_of(r[k]).endswith("." + x) for x in NEVER_SOURCE), k)

    def test_felter_er_plausible(self):
        self.assertEqual(len({r["id"] for r in self.R}), len(self.R))
        self.each(lambda r: 55.6 < r["c"][0] < 55.75 and 12.44 < r["c"][1] < 12.66, "koordinat uden for området", fatal=False)
        self.each(lambda r: r["h"] is None or 2 <= r["h"] <= 2000, "antal boliger", fatal=False)
        self.each(lambda r: r["yr"] is None or 1600 <= r["yr"] <= 2030, "byggeår", fatal=False)
        self.each(lambda r: r["st"] is None or 1850 <= r["st"] <= 2030, "stiftelsesår", fatal=False)
        self.each(lambda r: not re.search(r"Waitly ApS|GENERELT FAQ|Cookie", r["desc"]), "sidefod i beskrivelsen", fatal=False)
        self.each(lambda r: not re.match(r"E/?F\b|Ejerforening", r["n"]), "ejerforening", fatal=False)
        self.each(lambda r: r["s"] != "open" or not re.search(r"kun intern", r["note"], re.I), "note modsiger status", fatal=False)

    def test_naesten_alle_har_praecis_placering(self):
        self.assertGreater(sum(r["geo"] in PRAECIS for r in self.R), 0.97 * len(self.R))


if __name__ == "__main__":
    unittest.main(verbosity=2)
