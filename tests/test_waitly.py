"""Tests af Waitly-reglen: status kommer KUN fra Waitly-sidens strukturerede data,
og en Waitly-side knyttes kun til en forening, når navn/adresse og husnummer passer.

Fixtures er rigtige Waitly-sider (gemt 11.12.2026) i tests/fixtures/waitly/.
"""
import gzip
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
import waitly  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "waitly")
BASE = "https://waitly.eu/da/foreninger/"


def page(name, path):
    with gzip.open(os.path.join(FIX, name + ".html.gz"), "rt", encoding="utf-8") as f:
        return waitly.parse_page(f.read(), BASE + path)


class Status(unittest.TestCase):
    def test_aaben_ekstern_liste(self):
        e = page("aaben_bentzonsvej", "2000-frederiksberg/a-b-bentzonsvej")
        self.assertEqual(e["name"], "A/B Bentzonsvej 17-19")
        self.assertTrue(e["button"])
        st = waitly.waitly_status(e)
        self.assertEqual((st["s"], st["acc"]), ("open", "alle"))
        self.assertIn("Ekstern venteliste", st["vq"])
        self.assertTrue(st["signup"].startswith("https://app.waitly.dk/signup/"))
        self.assertLessEqual(len(st["vq"]), 110)
        self.assertEqual(e["website"], "https://bentzonsvej17-19.dk/")

    def test_lukket_naar_ingen_liste_er_aaben(self):
        st = waitly.waitly_status(page("lukket_fasanen", "2000-frederiksberg/andelsboligforeningen-fasanen"))
        self.assertEqual(st["s"], "closed")
        self.assertEqual(len(st["lists"]), 5)
        self.assertFalse(any(li["public"] for li in st["lists"]))

    def test_gammelt_tilmeldingslink_uden_knap_er_lukket(self):
        # data har et tilmeldingslink, men siden viser ingen knap og ingen åben liste
        e = page("lukket_lybaekhus_gammelt_link", "2300-koebenhavn-s/a-b-lybaekhus")
        self.assertTrue(e["signup_url"])
        self.assertFalse(e["button"])
        self.assertEqual(waitly.waitly_status(e)["s"], "closed")

    def test_ingen_lister_er_ikke_oplyst(self):
        e = page("ingen_lister_bentzonsvej16", "2000-frederiksberg/andelsboligforeningen-bentzonsvej-16")
        self.assertEqual(e["lists"], [])
        st = waitly.waitly_status(e)
        self.assertEqual(st["s"], "nv")
        self.assertIn("ingen ventelister", st["rule"])

    def test_knap_uden_aaben_liste_er_uklar(self):
        st = waitly.waitly_status(page("uklar_lyshoej", "2500-valby/a-b-lyshoej"))
        self.assertEqual(st["s"], "nv")
        self.assertTrue(st["rule"].startswith("Waitly er uklar"))

    def test_kun_relationsliste_aaben(self):
        e = {"url": BASE + "x/y", "button": True, "signup_url": "https://app.waitly.dk/signup/x",
             "lists": [{"name": "Intern venteliste", "total": 5, "public": False},
                       {"name": "A/B X - Relations venteliste", "total": 40, "public": True}]}
        st = waitly.waitly_status(e)
        self.assertEqual((st["s"], st["acc"]), ("open", "relation"))

    def test_listetyper(self):
        for name, kind in [("Ekstern venteliste", "alle"), ("A/B Thor - Ekstern venteliste", "alle"),
                           ("Ekstern ventelise", "alle"), ("Intern venteliste", "beboere"),
                           ("Relationsventeliste", "relation"), ("Børneventeliste", "relation"),
                           ("Skillsmisse venteliste", "relation"), ("Fraflyttede venteliste", "relation"),
                           ("Indstillingsliste", "indstilling"), ("Anbefalet venteliste", "indstilling"),
                           ("Intern børneventeliste", "relation"), ("Venteliste", "alle")]:
            self.assertEqual(waitly.list_kind(name), kind, name)

    def test_flere_waitly_sider_med_forskellig_status_er_uklart(self):
        a = {"url": "a", "button": True, "signup_url": "s", "type": "customer",
             "lists": [{"name": "Ekstern venteliste", "public": True}]}
        b = {"url": "b", "button": False, "signup_url": None, "type": "customer",
             "lists": [{"name": "Intern venteliste", "public": False}]}
        self.assertTrue(waitly.best_entry([a, b]).get("conflict"))
        self.assertIs(waitly.best_entry([a, {"url": "c", "lists": []}]), a)


def W(name, *addrs, desc=""):
    return {"url": BASE + "x/" + name, "name": name, "desc": desc, "area_zip": None,
            "addresses": [{"text": a, "zip": a.rsplit(",", 1)[-1].strip()[:4]} for a in addrs]}


class Tilknytning(unittest.TestCase):
    def test_husnummer_i_navnet_skal_passe(self):
        # samme gade, men "Bentzonsvej 16" ligger ikke i intervallet 17-19
        p, why = waitly.score(W("Andelsboligforeningen Bentzonsvej 16", "Bentzonsvej 16, 1. th, 2000 Frederiksberg"),
                              {"n": "A/B Bentzonsvej 17-19", "ad": "Bentzonsvej 17", "zip": 2000})
        self.assertEqual(p, 0, why)

    def test_kort_navn_med_husnummer_paa_waitly_adressen(self):
        p, _ = waitly.score(W("A/B Bentzonsvej", "Bentzonsvej 19, st., 2000 Frederiksberg"),
                            {"n": "A/B Bentzonsvej 17-19", "ad": "Bentzonsvej 17", "zip": 2000})
        self.assertGreaterEqual(p, 3)

    def test_anden_opgang_giver_ikke_modstrid(self):
        # foreningens adresse er én opgang; Waitly viser en anden – navnet er det samme
        p, _ = waitly.score(W("A/B Boparken", "Sadelmagervej 10, 2400 København NV"),
                            {"n": "A/B Boparken", "ad": "Sadelmagervej 2", "zip": 2400})
        self.assertGreaterEqual(p, 3)

    def test_stavemaade_og_mellemrum(self):
        p, _ = waitly.score(W("A/B Wiliansgaard", "Griffenfeldsgade 3, st., 2200 København N"),
                            {"n": "A/B Wilians Gård", "ad": "Griffenfeldsgade 3, 2200 København N", "zip": 2200})
        self.assertEqual(p, 4)
        p, _ = waitly.score(W("Heimdalshus andelsboligforening", "Tagensvej 104, 3., 2200 København N"),
                            {"n": "A/B Heimdalshus", "ad": "Tagensvej 114A, 2200 København N", "zip": 2200})
        self.assertGreaterEqual(p, 3)

    def test_gade_i_parentes_skal_staa_paa_siden(self):
        e = W("A/B Venneminde", "Hesseløgade 18, 2100 København Ø",
              desc="Adressen på Hesseløgade 18-20/Tåsingegade 31-37/Drejøgade 13-15")
        self.assertGreaterEqual(waitly.score(e, {"n": "A/B Venneminde (Drejøgade)", "ad": "Drejøgade 13, 2100 København Ø", "zip": 2100})[0], 3)
        self.assertEqual(waitly.score(e, {"n": "A/B Venneminde (Vennemindevej)", "ad": "Vennemindevej 15, 2100 København Ø", "zip": 2100})[0], 0)

    def test_samme_navn_anden_bydel_er_svag(self):
        p, _ = waitly.score(W("A/B Vingården", "Lyshøjgårdsvej 27, 1. th, 2500 Valby"),
                            {"n": "A/B Vingården", "ad": "Bremerholm 26, 1069 København K", "zip": 1069})
        self.assertLess(p, 3)

    def test_match_afvisning_og_ny_forening(self):
        e = W("A/B Vingården", "Lyshøjgårdsvej 27, 1. th, 2500 Valby")
        e["company_id"] = 1946
        recs = [{"id": 893, "n": "A/B Vingården", "ad": "Bremerholm 26, 1069 København K", "zip": 1069}]
        m = waitly.match([e], recs, {893: [{"action": "reject_url", "url": e["url"]}]})
        self.assertEqual(m["links"], {})
        self.assertEqual(len(m["unmatched"]), 1)
        nr = waitly.new_record(dict(e, units=41, founded=None, website=None))
        self.assertEqual((nr["id"], nr["a"], nr["zip"]), (5000 + 1946, "Valby", 2500))

    def test_manuel_kobling_laegges_oveni_den_automatiske(self):
        # dublet i vores data: begge foreninger skal vise Waitly-sidens status
        e = W("A/B Marienborg", "Mariendalsvej 33, 2000 Frederiksberg")
        recs = [{"id": 207, "n": "A/B Marienborg", "ad": "Mariendalsvej 33, 2000 Frederiksberg", "zip": 2000},
                {"id": 208, "n": "A/B Mariendalsvej 29A-37B", "ad": "Mariendalsvej 29A, 2000 Frederiksberg", "zip": 2000}]
        m = waitly.match([e], recs, {208: [{"action": "waitly_link", "url": e["url"]}]})
        self.assertEqual(sorted(m["links"]), [207, 208])
        self.assertEqual(m["links"][208][0]["p"], 5)
        # en manuel kobling alene gør ikke siden til en ny forening
        m = waitly.match([W("Andelsboligforeningen Haraldsteds", "Haraldsgade 35, 2200 København N")],
                         [{"id": 796, "n": "A/B Haraldsted", "ad": "Haraldsgade 19, 2200 København N", "zip": 2200}],
                         {796: [{"action": "waitly_link", "url": BASE + "x/Andelsboligforeningen Haraldsteds"}]})
        self.assertEqual((list(m["links"]), m["unmatched"]), ([796], []))


if __name__ == "__main__":
    unittest.main()
