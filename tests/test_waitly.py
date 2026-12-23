"""Tests af Waitly-reglen: status kommer KUN fra Waitly-sidens strukturerede data,
og en Waitly-side knyttes kun til en forening, når navn/adresse og husnummer passer.

Fixtures er rigtige Waitly-sider (gemt 11.12.2026) i tests/fixtures/waitly/.
"""
import gzip
import os
import sys
import unittest
from unittest import mock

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

    def test_listetype_naar_navnet_har_bindestreg(self):
        # "Intern venteliste - små lejligheder" er intern; "A/B X - …" er bare foreningens navn foran
        for name, kind in [("Intern venteliste - små lejligheder", "beboere"), ("Ekstern venteliste - 2 værelser", "alle"),
                           ("A/B Grøndalsvænge - Venteliste for interne", "beboere"), ("A/B X - Relationsliste - store boliger", "relation")]:
            self.assertEqual(waitly.list_kind(name), kind, name)

    def test_krav_i_teksten_er_strengere_end_listenavnet(self):
        for text, acc in [
            ("Fin forening. OBS. Dette er en relationsliste, dvs. at du skal have en relation til en i foreningen for at blive skrevet på ventelisten.", "relation"),
            ("Du skal i stedet indstilles af en andelshaver, for at blive opskrevet på den eksterne venteliste.", "indstilling"),
            ("Man kan kun blive opskrevet på ventelisten på anbefaling af en andelshaver.", "indstilling"),
            ("Foreningens eksterne venteliste er for alle boligsøgende.", None),
            ("Venteliste for relationer og ekstern venteliste. Kontakt bestyrelsen.", None)]:
            r = waitly.text_requirement(text)
            self.assertEqual(r and r["acc"], acc, text)
        e = {"url": BASE + "x/y", "button": True, "signup_url": "https://app.waitly.dk/signup/x",
             "lists": [{"name": "Ekstern venteliste", "total": 5, "public": True}],
             "req": {"acc": "relation", "quote": "Dette er en relationsliste"}}
        st = waitly.waitly_status(e)
        self.assertEqual((st["s"], st["acc"], st["acc_why"]), ("open", "relation", "Dette er en relationsliste"))

    def test_gebyr_og_pris(self):
        self.assertEqual(waitly.text_fee("Det koster 250 kr./år, gældende fra opskrivningsdatoen."), "250 kr./år")
        self.assertEqual(waitly.text_fee("Det koster pt. kr. 250 pr. år at stå på listen."), "250 kr./år")
        self.assertIsNone(waitly.text_fee("En andel koster mellem ca. 1,9 – 3.000.000 kr. Det er gratis at stå på listen."))
        self.assertEqual(waitly.price_text({"price": {"onetime": {"min": 750300, "max": 3240000}, "recurring": {"min": 2430, "max": 12313}}}),
                         "0,75–3,24 mio. kr. · 2.430–12.313 kr./md.")
        self.assertIsNone(waitly.price_text({"price": {"onetime": {"min": None, "max": None}, "recurring": None}}))


class OmraadeTest(unittest.TestCase):
    def test_sider_uden_postnummer_i_adressen_kommer_med(self):
        xml = "".join(f"<loc>https://waitly.eu/da/foreninger/{x}</loc>" for x in (
            "2100-koebenhavn-oe/a", "koebenhavn-k/a-b-na-tur", "unlocated/a-b-x", "1754/a-b-hedebygaard", "8000-aarhus-c/b", "2650-hvidovre/c"))
        self.assertEqual([u.split("/foreninger/")[1] for u in waitly.sitemap_paths(xml)],
                         ["1754/a-b-hedebygaard", "2100-koebenhavn-oe/a", "koebenhavn-k/a-b-na-tur", "unlocated/a-b-x"])

    def test_omraadet_afgoeres_af_adressen(self):
        self.assertTrue(waitly.in_area({"addresses": [{"text": "Nansensgade 20, 1366 København K"}]}))
        self.assertFalse(waitly.in_area({"addresses": [{"text": "Mølleparken 13, 6650 Brørup"}]}))
        self.assertFalse(waitly.in_area({"addresses": []}))
        self.assertTrue(waitly.in_area({"area_zip": 2450, "addresses": []}))
        # forkert placeret på Waitly: adressen afgør det, men en enkelt kontoradresse i København er ikke nok
        self.assertTrue(waitly.in_area({"area_zip": 2740, "addresses": [{"text": "Sønder Boulevard 1, 1720 København V"}]}))
        self.assertFalse(waitly.in_area({"area_zip": 2650, "addresses": [{"zip": "1620", "text": "x"}, {"zip": "2650", "text": "y"}, {"zip": "2650", "text": "z"}]}))


class DatakontrolTest(unittest.TestCase):
    """Den ubemandede kørsel må aldrig stille og roligt gøre alle foreninger til "Ikke oplyst"."""

    def setUp(self):
        self.prev = [{"url": f"{BASE}2100/x{i}", "type": "customer", "button": True, "signup_url": "https://app.waitly.dk/signup/x",
                      "lists": [{"name": "Ekstern venteliste", "total": 1, "public": True}], "addresses": [{"text": "x"}],
                      "fetched": waitly.common.TODAY + "T01:00:00"} for i in range(100)]

    def stop(self, entries, failed=()):
        with mock.patch.dict(os.environ, {"ANDEL_ACCEPT": ""}):
            with self.assertRaises(waitly.DataGuard):
                waitly.check(entries, self.prev, list(failed))

    def test_normal_koersel_godkendes(self):
        waitly.check(self.prev[2:], self.prev, [{"url": "x", "error": "HTTP 500"}])

    def test_nyt_sideformat_stopper(self):
        self.stop([dict(e, lists=[]) for e in self.prev])      # listerne kan ikke længere læses
        self.stop([dict(e, button=False) for e in self.prev])  # knappen kan ikke længere læses
        self.stop(self.prev[:60])                              # for få sider
        self.stop(self.prev, [{"url": str(i), "error": "ingen strukturerede data"} for i in range(30)])

    def test_manuel_godkendelse(self):
        with mock.patch.dict(os.environ, {"ANDEL_ACCEPT": "1"}):
            waitly.check(self.prev[:60], self.prev, [])

    def test_enkelt_fejl_bruger_seneste_gode_aflaesning(self):
        old = self.prev[0]
        with mock.patch.object(waitly.common, "fetch", return_value={"status": 500, "error": "HTTP 500"}):
            self.assertEqual(waitly.read_page(old["url"], old), (old, "HTTP 500"))
            self.assertIsNone(waitly.read_page(old["url"], dict(old, fetched="2020-01-01T00:00:00"))[0])
        with mock.patch.object(waitly.common, "fetch", return_value={"status": 404, "error": "HTTP 404"}):
            self.assertEqual(waitly.read_page(old["url"], old)[0]["lists"], old["lists"])  # ét 404 kan være en fejl
            self.assertIsNone(waitly.read_page(old["url"], dict(old, gone_since="2020-01-01"))[0])  # nedlagt side


class RettelserTest(unittest.TestCase):
    def test_kun_naar_id_og_navn_passer(self):
        cor = {"fjern": [{"id": 1, "n": "E/F X"}], "ret": [{"id": 2, "n": "A/B Y", "felter": {"zip": 2300}}]}
        recs = [{"id": 1, "n": "E/F X"}, {"id": 2, "n": "A/B Y", "zip": 2000}, {"id": 1, "n": "A/B Ny"}]
        self.assertEqual(waitly.common.apply_corrections(recs, cor), [{"id": 2, "n": "A/B Y", "zip": 2300}, {"id": 1, "n": "A/B Ny"}])

    def test_rettelser_rammer_eksisterende_poster(self):
        c = waitly.common.load_json
        names = {(r["id"], r["n"]) for r in (c("foreninger.json", []) + c("foreninger_waitly.json", []))}
        kept = {r["id"] for r in waitly.common.load_records()}
        for x in waitly.common.load_corrections()["fjern"]:
            if x["id"] < 1000:
                self.assertIn((x["id"], x["n"]), names)
            if x["samme_som"]:
                self.assertIn(x["samme_som"], kept)


class HjemmesideTest(unittest.TestCase):
    """Mange foreninger i landet har samme navn: et link er kun bekræftet, når det er kontrolleret eller står på Waitly."""
    SG = {"id": 13, "n": "A/B Slotsgården"}  # Allégade 25C – abslotsgaarden.dk er en forening i Helsingør

    def test_forkert_side_kommer_ikke_tilbage(self):
        import validate
        for u in ("https://abslotsgaarden.dk", "http://www.abslotsgaarden.dk/venteliste/"):
            self.assertEqual(validate.homepage(self.SG, None, u, set()), (None, False))
            self.assertEqual(validate.homepage(self.SG, u, None, set()), (None, False))

    def test_bekraeftet_eller_ej(self):
        import validate
        ny = {"id": 999999, "n": "A/B Findes Ikke"}
        self.assertEqual(validate.homepage(ny, None, "https://ny.dk", set()), ("https://ny.dk", False))
        self.assertEqual(validate.homepage(ny, "https://w.dk", "https://ny.dk", set()), ("https://w.dk", True))
        self.assertEqual(validate.homepage({"id": 28, "n": "A/B Bryggergården"}, None, "https://bryggergaarden.andelsboligweb.dk", set()),
                         ("https://bryggergaarden.probo.dk", True))

    def test_kontrollerede_links(self):
        L = waitly.common.load_json("hjemmesider.json")
        self.assertEqual(len({x["id"] for x in L}), len(L))
        self.assertEqual(len({x["home"].rstrip("/") for x in L}), len(L))  # to foreninger deler aldrig side
        self.assertEqual([x["id"] for x in L if not x.get("citat") and not x.get("ubekraeftet")], [])


class AdresseTest(unittest.TestCase):
    def test_metrostationer(self):
        import build
        import kml
        st = {n: (a, b) for n, a, b in build.stations()}
        self.assertEqual(st, {n: tuple(c) for n, c in kml.ST.items()})  # kort og KML bruger samme koordinater
        # kontrolleret mod OpenStreetMap 23.12.2026 (lå før 632 m forkert)
        self.assertLess(build.hav(*st["Nørrebros Runddel"], 55.69353, 12.54893), 30)

    def test_forkortelser_er_samme_gade(self):
        from classify import street_numbers
        for a, b in [("Ndr. Fasanvej 3", "Nordre Fasanvej 3"), ("Gl. Kongevej 10", "Gammel Kongevej 10"), ("Sct. Annæ Gade 5", "Sankt Annæ Gade 5")]:
            self.assertEqual(street_numbers(a), street_numbers(b))

    def test_register(self):
        import adresser
        c, exact = adresser.find("Ndr. Fasanvej 3", 2000, "Frederiksberg")
        self.assertTrue(exact)
        self.assertTrue(55.67 < c[0] < 55.70 and 12.51 < c[1] < 12.54)
        self.assertIsNone(adresser.find("Findesikkevej 1", 2000, "Frederiksberg"))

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
