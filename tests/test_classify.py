"""Unit-tests af statusregel og tilknytningsregel (SPEC.md, acceptkriterier)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline"))
from classify import host_of, access_of, affiliation, classify, combine, status_of, street_numbers  # noqa: E402

D = "2026-12-10"

BENTZ_1719_PAGE = {
    "url": "https://waitly.eu/da/foreninger/2000-frederiksberg/a-b-bentzonsvej",
    "ok": True, "kind": "waitly", "fetched": D,
    "name": "A/B Bentzonsvej 17-19",
    "addresses": ["Bentzonsvej 19, st., 2000 Frederiksberg"],
    "buttons": [{"text": "Tilmeld dig listen", "href": "https://app.waitly.dk/signup/0735100e-6d73-487d-975c-5c079f3bb3c7"}],
    "lists": [{"name": "Intern venteliste", "count": 9}, {"name": "Ekstern venteliste", "count": 200}],
    "sentences": ["Du kan skrive dig op til både foreningens interne og eksterne venteliste via Waitly, hvor tilmeldingen foregår digitalt og tager kun få minutter."],
}


def rec(n, ad, a, i=1):
    return {"id": i, "n": n, "ad": ad, "a": a}


class Faldgruber(unittest.TestCase):
    def test_bentzonsvej_45_faar_ikke_siden_for_17_19(self):
        for nr in ("14", "16", "35", "45"):
            r = rec(f"A/B Bentzonsvej {nr}", f"Bentzonsvej {nr}, 2000 Frederiksberg", "Frederiksberg")
            d = classify(r, BENTZ_1719_PAGE, D)
            self.assertEqual(d["s"], "nv", nr)
            self.assertFalse(d["affil"]["ok"], nr)

    def test_bentzonsvej_17_19_selv_er_aaben(self):
        r = rec("A/B Bentzonsvej 17-19", "Bentzonsvej 17", "Frederiksberg")
        d = classify(r, BENTZ_1719_PAGE, D)
        self.assertEqual(d["s"], "open")
        self.assertEqual(d["affil"]["rule"], "A")
        self.assertEqual(d["acc"], "alle")
        self.assertTrue(d["vq"] and len(d["vq"]) <= 110)

    def test_victor_bendix_kontaktadresse_nr_7_er_aaben(self):
        page = {
            "url": "https://waitly.eu/da/foreninger/2100-koebenhavn-oe/a-b-victor-bendix",
            "ok": True, "kind": "waitly", "fetched": D, "name": "A/B Victor Bendix",
            "addresses": ["Victor Bendix Gade 7, st. th, 2100 København Ø"],
            "buttons": [{"text": "Tilmeld dig listen", "href": "https://app.waitly.dk/signup/53c2cb9b-0076-4b0e-b865-8c9b116fb093"}],
            "lists": [{"name": "Intern venteliste", "count": 12}, {"name": "Børneventeliste", "count": None}, {"name": "Ekstern venteliste", "count": 266}],
            "sentences": [],
        }
        r = rec("A/B Victor Bendix", "Victor Bendix Gade 3", "Østerbro")
        d = classify(r, page, D)
        self.assertEqual(d["s"], "open")
        self.assertEqual(d["affil"]["rule"], "B")
        self.assertIn("Waitly viser kontaktadressen Victor Bendix Gade 7", d["note"])

    def test_humlegaarden_spoerg_om_listen_er_aaben_er_nv(self):
        page = {"url": "https://abhumlegaarden.dk/venteliste/", "ok": True, "kind": "own", "fetched": D,
                "addresses": ["Sigerstedgade 4, 1650 København V"], "buttons": [],
                "sentences": ["Spørg bestyrelsen, om ventelisten er åben."]}
        d = classify(rec("A/B Humlegården", "Sigerstedgade 4", "Vesterbro"), page, D)
        self.assertEqual(d["s"], "nv")

    def test_humlegaarden_rigtig_tekst_er_aaben_for_indstillede(self):
        # Den aktuelle side beskriver opskrivning ved indstilling (SPEC regel 2: åben, acc = indstilling).
        # SPEC-faldgruben ("spørg, om ventelisten er åben" → nv) dækkes af testen ovenfor.
        page = {"url": "https://abhumlegaarden.dk/venteliste/", "ok": True, "kind": "own", "fetched": D,
                "addresses": [], "buttons": [],
                "sentences": [
                    "Opskrivning på venteliste sker jf. vedtægter kun ved indstilling fra nuværende andelshavere.",
                    "Det er altså ikke muligt at blive skrevet op på den eksterne venteliste, medmindre du kender en andelshaver i foreningen, der vil indstille dig til ventelisten.",
                ]}
        d = classify(rec("A/B Humlegården", "Sigerstedgade 4", "Vesterbro"), page, D)
        self.assertEqual(d["s"], "open")
        self.assertTrue(d["affil"]["ok"])  # eget domæne
        self.assertEqual(d["acc"], "indstilling")

    def test_njal_nyhedsbrevsknap_er_nv(self):
        page = {"url": "https://www.abnjal.dk/", "ok": True, "kind": "own", "fetched": D,
                "addresses": ["Egilsgade 46, 2300 København S"],
                "buttons": [{"text": "Tilmeld dig nyhedsbrevet", "href": "https://www.abnjal.dk/nyhedsbrev"},
                            {"text": "Tilmeld dig nu", "href": "https://abnjal.us1.list-manage.com/subscribe?u=1&id=2"}],
                "sentences": ["Tilmeld dig vores nyhedsbrev og få nyt fra foreningen."]}
        d = classify(rec("A/B Njal", "Egilsgade 46", "Amager"), page, D)
        self.assertEqual(d["s"], "nv")

    def test_skottetinget_ventelisten_er_fyldt_er_closed(self):
        page = {"url": "https://skottetinget.probo.dk/venteliste/", "ok": True, "kind": "admin", "fetched": D,
                "addresses": ["Skotlandsgade 1, 3 og 3A", "Lergravsvej 59"], "buttons": [],
                "sentences": ["VENTELISTEN ER FYLDT - VI ÅBNER NÅR VI ER NEDE PÅ 25",
                              "For at blive skrevet op på foreningens venteliste, skal du sende os en email"]}
        d = classify(rec("A/B Skottetinget", "Skotlandsgade 3", "Amager"), page, D)
        self.assertEqual(d["s"], "closed")
        self.assertIn("FYLDT", d["vq"])

    def test_marstrandshus_kun_i_december(self):
        page = {"url": "https://marstrandshus.dk/", "ok": True, "kind": "own", "fetched": D,
                "addresses": ["Ved Hegnet 1-3, A.L. Drewsens Vej 9B"], "buttons": [],
                "sentences": ["NB! Foreningen har venteliste.",
                              "Det er kun muligt at skrive sig på venteliste i december måned.",
                              "Næste opskrivningsperiode er december 2026."]}
        r = rec("A/B Marstrandshus", "Ved Hegnet 1", "Østerbro")
        self.assertEqual(classify(r, page, "2026-12-10")["s"], "open")
        self.assertEqual(classify(r, page, "2026-11-10")["s"], "nv")
        self.assertEqual(classify(r, page, "2027-01-03")["s"], "nv")


class Statusregel(unittest.TestCase):
    def st(self, sentences, buttons=()):
        return status_of({"ok": True, "sentences": list(sentences), "buttons": list(buttons)}, D)["s"]

    def test_generelle_vendinger(self):
        self.assertEqual(self.st(["Nogle foreninger har lukket deres ventelister."]), "nv")
        self.assertEqual(self.st(["Der er åben hus lørdag kl. 10."]), "nv")
        self.assertEqual(self.st(["Gården er åben ud til Vesterbrogade."]), "nv")

    def test_lukket_varianter(self):
        self.assertEqual(self.st(["Ventelisten er p.t. lukket."]), "closed")
        self.assertEqual(self.st(["Listen er lukket for tilmelding."]), "closed")
        self.assertEqual(self.st(["Det er p.t. ikke muligt at komme på den eksterne venteliste."]), "closed")

    def test_aaben_varianter(self):
        self.assertEqual(self.st(["Den eksterne venteliste er igen åben for optag."]), "open")
        self.assertEqual(self.st([], [{"text": "Start opskrivning", "href": "https://flatr.dk/x"}]), "open")
        self.assertEqual(self.st([], [{"text": "Log ind", "href": "https://app.waitly.dk/login"}]), "nv")

    def test_lukket_vinder_over_knap(self):
        self.assertEqual(self.st(["Ventelisten er lukket."], [{"text": "Tilmeld dig listen", "href": "https://app.waitly.dk/signup/x"}]), "closed")

    def test_ikke_via_waitly(self):
        self.assertEqual(self.st(["Opskrivning sker ikke via Waitly, men via administrator."],
                                 [{"text": "Tilmeld dig listen", "href": "https://app.waitly.dk/signup/x"}]), "nv")

    def test_kan_ikke_hentes(self):
        self.assertEqual(status_of({"ok": False, "error": "HTTP 404"}, D)["s"], "nv")


class Formularknapper(unittest.TestCase):
    def test_flatr_start_opskrivning_uden_href_er_open(self):
        page = {"url": "https://flatr.dk/ventelister/ab-carla", "ok": True, "kind": "admin", "fetched": D,
                "name": "A/B Carla", "addresses": [],
                "buttons": [{"text": "Start opskrivning", "href": "", "el": "button", "ctx": "external-waiting-list-subscribe-btn"},
                            {"text": "Log ind", "href": "", "el": "button", "ctx": "login-submit"}],
                "sentences": ["Skriv dig selv eller et familiemedlem op på A/B Carla's venteliste."]}
        d = classify(rec("A/B Carla", "Prinsesse Charlottes Gade 31", "Nørrebro"), page, D)
        self.assertTrue(d["affil"]["ok"])
        self.assertEqual(d["s"], "open")

    def test_nyhedsbrev_formular_uden_href_er_nv(self):
        page = {"ok": True, "sentences": [], "buttons": [{"text": "Tilmeld dig nu", "href": "", "el": "button", "ctx": "submit form:newsletter-form"}]}
        self.assertEqual(status_of(page, D)["s"], "nv")


class Tilknytning(unittest.TestCase):
    def test_strand_vs_strandbo(self):
        page = {"url": "https://waitly.eu/da/foreninger/2100-koebenhavn-oe/a-b-strand", "ok": True, "kind": "waitly",
                "name": "A/B Strand", "addresses": ["Strandvejen 20, 2100 København Ø"], "buttons": [], "sentences": []}
        a = affiliation(rec("A/B Strandbo 1", "Strandboulevarden 8, 2100 København Ø", "Østerbro"), page)
        self.assertFalse(a["ok"])

    def test_jaeger_vs_jaegersborggade_21_23(self):
        page = {"url": "https://waitly.eu/da/foreninger/2200-koebenhavn-n/andelsboligforeningen-jaeger", "ok": True, "kind": "waitly",
                "name": "Andelsboligforeningen Jæger", "addresses": ["Hørsholmsgade 34, 2200 København N"],
                "buttons": [{"text": "Tilmeld dig listen", "href": "https://app.waitly.dk/signup/x"}], "sentences": []}
        self.assertFalse(affiliation(rec("A/B Jægersborggade 21-23", "Jægersborggade 21, 2200 København N", "Nørrebro"), page)["ok"])
        self.assertTrue(affiliation(rec("A/B Jæger", "Jægersborggade 2, 2200 København N", "Nørrebro"), page)["ok"])

    def test_postnummer_passer_ikke(self):
        page = {"url": "https://waitly.eu/da/foreninger/2600-glostrup/a-b-nyvej", "ok": True, "kind": "waitly",
                "name": "A/B Nyvej", "addresses": ["Nyvej 3, 2600 Glostrup"], "buttons": [], "sentences": []}
        self.assertFalse(affiliation(rec("A/B Nyvej", "Nyvej 3, 1851 Frederiksberg C", "Frederiksberg C"), page)["ok"])

    def test_aggregator_er_aldrig_kilde(self):
        for u in ("https://andelsbasen.dk/andelsboliger/x", "https://ventelistevalg.dk/lister/andels/y"):
            page = {"url": u, "ok": True, "addresses": ["Bentzonsvej 45, 2000 Frederiksberg"], "buttons": [],
                    "sentences": ["Ventelisten er åben."]}
            d = classify(rec("A/B Bentzonsvej 45", "Bentzonsvej 45", "Frederiksberg"), page, D)
            self.assertEqual(d["s"], "nv")

    def test_eget_domaene_med_forkert_nummer(self):
        page = {"url": "https://bentzonsvej17-19.dk/", "ok": True, "kind": "own", "addresses": [], "buttons": [],
                "sentences": ["Ventelisten er åben."]}
        self.assertFalse(affiliation(rec("A/B Bentzonsvej 45", "Bentzonsvej 45", "Frederiksberg"), page)["ok"])
        self.assertTrue(affiliation(rec("A/B Bentzonsvej 17-19", "Bentzonsvej 17", "Frederiksberg"), page)["ok"])

    def test_street_numbers(self):
        self.assertEqual(street_numbers("A/B Bentzonsvej 17-19")["bentzonsvej"], {17, 19})
        self.assertEqual(street_numbers("Peter Fabers Gade 5-19")["peterfabersgade"], set(range(5, 20, 2)))
        self.assertIn(46, street_numbers("A/B Bentzonsvej 46, 48 A og B")["bentzonsvej"])
        self.assertIn(48, street_numbers("A/B Bentzonsvej 46, 48 A og B")["bentzonsvej"])
        sn = street_numbers("Ved Hegnet 1-3, A.L. Drewsens Vej 9B")
        self.assertIn("vedhegnet", sn)
        self.assertEqual(street_numbers("Victor Bendix Gade 7, st. th, 2100 København Ø")["victorbendixgade"], {7})


class Navne(unittest.TestCase):
    def test_name_key(self):
        from classify import name_key
        self.assertEqual(name_key("A/B Sundbyhave, Amager"), name_key("A/B Sundbyhave"))
        self.assertEqual(name_key("A/B Sundbyvester (Irlandsvej)"), "sundbyvester")
        self.assertNotEqual(name_key("A/B Bentzonsvej 17-19"), name_key("A/B Bentzonsvej 45"))
        self.assertNotEqual(name_key("A/B Strand"), name_key("A/B Strandbo 1"))
        self.assertEqual(name_key("A/B Frederiksberg"), "frederiksberg")  # navnet er selve stednavnet


class ReviewFund(unittest.TestCase):
    """Regressionstests fra det uafhængige kodereview."""

    def test_domaene_delstreng_taeller_ikke(self):
        for name, ad, url in (("A/B Strand", "Nyborggade 20, 2100 København Ø", "https://abstrandbo.dk/"),
                              ("A/B Jæger", "Jægersborggade 2, 2200 København N", "https://abjaegerbo.dk/")):
            page = {"url": url, "ok": True, "kind": "own", "addresses": [], "buttons": [], "sentences": []}
            self.assertFalse(affiliation(rec(name, ad, "Østerbro" if "2100" in ad else "Nørrebro"), page)["ok"], url)
        page = {"url": "https://ab-jaeger.dk/salg-og-leje/ventelisten/", "ok": True, "kind": "own", "addresses": [], "buttons": [], "sentences": []}
        self.assertTrue(affiliation(rec("A/B Jæger", "Jægersborggade 2, 2200 København N", "Nørrebro"), page)["ok"])

    def test_negationer(self):
        st = lambda t: status_of({"ok": True, "sentences": [t], "buttons": []}, D)["s"]
        self.assertEqual(st("Ventelisten er ikke lukket for tilmelding."), "nv")
        self.assertEqual(st("Listen er ikke åben for opskrivning."), "closed")
        self.assertEqual(st("Den eksterne venteliste er ikke længere åben."), "closed")

    def test_to_maaneder_er_ikke_et_interval(self):
        p = {"ok": True, "buttons": [], "sentences": ["Man kan kun skrive sig op på ventelisten i december og januar."]}
        self.assertEqual(status_of(p, "2026-12-10")["s"], "open")
        self.assertEqual(status_of(p, "2027-01-10")["s"], "open")
        self.assertEqual(status_of(p, "2026-06-10")["s"], "nv")
        p2 = {"ok": True, "buttons": [], "sentences": ["Opskrivning på ventelisten kan kun ske i marts og juni."]}
        self.assertEqual(status_of(p2, "2026-04-10")["s"], "nv")

    def test_vaert_med_port(self):
        page = {"url": "https://ventelistevalg.dk:8080/x", "ok": True, "addresses": ["Bentzonsvej 45, 2000 Frederiksberg"], "buttons": [], "sentences": ["Ventelisten er åben."]}
        self.assertEqual(classify(rec("A/B Bentzonsvej 45", "Bentzonsvej 45", "Frederiksberg"), page, D)["s"], "nv")


class ReviewFund2(unittest.TestCase):
    def test_negation_kun_samme_led(self):
        st = lambda t: status_of({"ok": True, "sentences": [t], "buttons": []}, D)["s"]
        self.assertEqual(st("Der er ikke plads – ventelisten er lukket."), "closed")
        self.assertNotEqual(st("Ventelisten er ikke åben for eksterne, men åben for beboere."), "closed")

    def test_maaneds_opremsning(self):
        p = {"ok": True, "buttons": [], "sentences": ["Opskrivning på ventelisten er kun mulig i december, januar og februar."]}
        self.assertEqual(status_of(p, "2027-02-10")["s"], "open")
        self.assertEqual(status_of(p, "2027-05-10")["s"], "nv")

    def test_afsluttende_punktum_i_vaert(self):
        self.assertEqual(host_of("https://ventelistevalg.dk./x"), "ventelistevalg.dk")
        page = {"url": "https://ventelistevalg.dk./x", "ok": True, "addresses": ["Bentzonsvej 45, 2000 Frederiksberg"], "buttons": [], "sentences": ["Ventelisten er åben."]}
        self.assertFalse(affiliation(rec("A/B Bentzonsvej 45", "Bentzonsvej 45", "Frederiksberg"), page)["ok"])


class StatusReview1(unittest.TestCase):
    """Regressionstests fra statusreviewet (systematiske fund)."""

    def test_slug_tal_skal_passe(self):
        page = {"url": "https://waitly.eu/da/foreninger/2000-frederiksberg/2016-ab-den-kongelige-familie", "ok": True, "kind": "waitly",
                "name": "A/B Den Kongelige Familie", "addresses": ["Kong Georgs Vej 58, 2000 Frederiksberg"], "buttons": [], "sentences": []}
        self.assertFalse(affiliation(rec("A/B Den Kongelige Familie", "Kronprinsesse Sofies Vej 19, 2000 Frederiksberg", "Frederiksberg"), page)["ok"])

    def test_parentes_gade_skal_staa_paa_siden(self):
        base = {"url": "https://waitly.eu/da/foreninger/2300-koebenhavn-s/a-b-sundbyvester", "ok": True, "kind": "waitly", "name": "A/B Sundbyvester",
                "addresses": ["Sundbyvester Plads 6, st. th, 2300 København S"], "buttons": [],
                "sentences": [], "desc": "Ejendommen er beliggende på Sundbyvesterplads 6, Stokrosevej 2-8, Kentiavej 3 og Gyldenlakvej 7-13."}
        self.assertTrue(affiliation(rec("A/B Sundbyvester (Gyldenlakvej)", "Gyldenlakvej 7", "Amager"), base)["ok"])
        self.assertFalse(affiliation(rec("A/B Sundbyvester (Irlandsvej)", "Irlandsvej 64", "Amager"), base)["ok"])

    def test_hjemmeside_oplyst_paa_waitly(self):
        page = {"url": "https://ls.probo.dk/", "ok": True, "kind": "admin", "name": None, "title": "A/B Lyøvej/Sprogøvej (344)",
                "addresses": ["Sprogøvej 10-12"], "buttons": [], "sentences": []}
        r = rec("A/B Lyøvej/Sprogøvej", "Lyøvej 17, 2000 Frederiksberg", "Frederiksberg")
        self.assertFalse(affiliation(r, page)["ok"])
        self.assertTrue(affiliation(r, dict(page, _via_ok=True))["ok"])
        other = dict(page, _via_ok=True, title="A/B Lyøvej 5")
        self.assertFalse(affiliation(r, other)["ok"])

    def test_indstillingsprocedure_er_aaben(self):
        for t in ("For at blive optaget på listen skal man indstilles skriftligt af en andelshaver.",
                  "Opskrivning på venteliste sker jf. vedtægter kun ved indstilling fra nuværende andelshavere."):
            self.assertEqual(status_of({"ok": True, "sentences": [t], "buttons": []}, D)["s"], "open", t)
        t = "Den interne venteliste: for at blive optaget skal man indstilles af bestyrelsen."
        self.assertEqual(status_of({"ok": True, "sentences": [t], "buttons": []}, D)["s"], "nv")
        t = "Det er ikke muligt at blive skrevet op, medmindre du indstilles af en andelshaver."
        self.assertEqual(status_of({"ok": True, "sentences": [t], "buttons": []}, D)["s"], "nv")

    def test_domaene_opkaldt_efter_anden_gade(self):
        page = {"url": "https://ab-lykkesholm.dk/venteliste", "ok": True, "kind": "own", "addresses": ["Lykkesholms Allé 5 A-E"], "buttons": [], "sentences": []}
        self.assertFalse(affiliation(rec("A/B Lykkesholm", "Lyøvej 2, 2000 Frederiksberg", "Frederiksberg"), page)["ok"])
        self.assertTrue(affiliation(rec("ABF Lykkesholms Allé 5A-D", "Lykkesholms Allé 5A", "Frederiksberg C"), page)["ok"])

    def test_generel_vending_saetter_ikke_acc(self):
        rd = {"ok": True, "buttons": [], "lists": [], "sentences": ["Spørg, om listen er åben for nye, om der er et gebyr, og om det kræver en relation til en beboer."]}
        self.assertEqual(access_of(rd)[0], "alle")

    def test_ingen_venteliste_overhovedet_er_lukket(self):
        st = lambda t: status_of({"ok": True, "sentences": [t], "buttons": []}, D)["s"]
        self.assertEqual(st("OBS. der er ikke venteliste i andelsboligforeningen."), "closed")
        self.assertEqual(st("VI HAR HVERKEN INTERN ELLER EKSTERN VENTELISTE."), "closed")
        self.assertEqual(st("Foreningen har ikke en ekstern venteliste."), "nv")  # kun den eksterne – siger intet om andre lister
        self.assertEqual(st("Nogle foreninger har ingen venteliste."), "nv")

    def test_runde3_falske_lukkede(self):
        st = lambda t: status_of({"ok": True, "sentences": [t], "buttons": []}, D)["s"]
        self.assertNotEqual(st("Der er ingen venteliste til p-pladser."), "closed")
        self.assertNotEqual(st("Vi har ingen venteliste på kontoret, men du kan skrive dig op på Waitly."), "closed")
        self.assertNotEqual(st("Den interne venteliste er lukket, den eksterne er åben."), "closed")
        self.assertEqual(st("Den eksterne venteliste er lukket."), "closed")

    def test_ekstern_lukket_overskrift(self):
        for t in ("Ekstern – for nuværende lukket", "Grundet mange tilmeldinger er den eksterne venteliste pr 01/06-2024 lukket i en begrænset periode."):
            self.assertEqual(status_of({"ok": True, "sentences": [t], "buttons": []}, D)["s"], "closed", t)


class Samlet(unittest.TestCase):
    def test_konflikt_bliver_nv(self):
        a = {"affil": {"ok": True}, "s": "open", "url": "https://waitly.eu/x", "acc": "alle", "acc_why": None}
        b = {"affil": {"ok": True}, "s": "closed", "url": "https://x.dk", "acc": "alle", "acc_why": None}
        c = combine([a, b])
        self.assertEqual(c["s"], "nv")
        self.assertTrue(c.get("conflict"))

    def test_adgang_kraever_ventelistekontekst(self):
        self.assertEqual(access_of({"sentences": ["Beboere i A/B Marstrandshus - Facebook-gruppe (kun for beboere)"]})[0], "alle")
        self.assertEqual(access_of({"sentences": ["Man kan dog kun komme i betragtning til den eksterne venteliste, hvis man bliver sponsoreret af en nuværende andelshaver."]})[0], "indstilling")
        self.assertEqual(access_of({"sentences": ["Ventelisten er kun for nuværende beboere."]})[0], "beboere")

    def test_adgang_intern_saetning_og_husstand(self):
        self.assertEqual(access_of({"sentences": ["Ifølge generalforsamlingsbeslutning er det alene andelshavere i foreningen, der kan skrives op på foreningens interne venteliste."]})[0], "alle")
        self.assertEqual(access_of({"lists": [{"name": "Intern venteliste"}, {"name": "Fælles husstand venteliste"}]})[0], "beboere")

    def test_adgang(self):
        self.assertEqual(access_of({"lists": [{"name": "Intern venteliste"}]})[0], "beboere")
        self.assertEqual(access_of({"lists": [{"name": "Intern venteliste"}, {"name": "Ekstern venteliste"}]})[0], "alle")
        self.assertEqual(access_of({"lists": [{"name": "Relationsventeliste"}]})[0], "indstilling")


if __name__ == "__main__":
    unittest.main()
