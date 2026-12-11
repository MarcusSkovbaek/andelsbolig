"""Tests af udtræk mod gemte HTML-fixtures (intet netværk)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pipeline"))
import collect  # noqa: E402
import match  # noqa: E402
import read  # noqa: E402

WAITLY_URL = "https://waitly.eu/da/foreninger/2100-koebenhavn-oe/a-b-victor-bendix"
PROBO_URL = "https://skottetinget.probo.dk/venteliste/"


def fx(name):
    with open(os.path.join(HERE, "fixtures", name), encoding="utf-8") as f:
        return f.read()


class WaitlyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ex = read.extract_page(fx("waitly_victor_bendix.html"), WAITLY_URL, "waitly")

    def test_name_and_title(self):
        self.assertEqual(self.ex["name"], "A/B Victor Bendix")
        self.assertEqual(self.ex["title"], "A/B Victor Bendix | Waitly")

    def test_signup_button(self):
        b = [x for x in self.ex["buttons"] if x["text"] == "Tilmeld dig listen"]
        self.assertEqual(len(b), 1)
        self.assertEqual(b[0]["href"], "https://app.waitly.dk/signup/53c2cb9b-0076-4b0e-b865-8c9b116fb093")

    def test_address(self):
        self.assertIn("Victor Bendix Gade 7, st. th, 2100 København Ø", self.ex["addresses"])

    def test_lists(self):
        names = [l["name"] for l in self.ex["lists"]]
        self.assertEqual(names, ["Intern venteliste", "Børneventeliste", "Ekstern venteliste"])
        ext = self.ex["lists"][2]
        self.assertEqual(ext["count"], 266)
        self.assertEqual(ext["raw"], "266 opskrivninger (238 aktive / 28 passive)")
        self.assertEqual(self.ex["lists"][0]["count"], 12)
        self.assertIsNone(self.ex["lists"][1]["count"])

    def test_website_and_desc(self):
        self.assertEqual(self.ex["website"], "https://abvictorbendix.probo.dk/")
        self.assertTrue(self.ex["desc"].startswith("AB Victor Bendix er en lille"))

    def test_no_status_fields(self):
        for k in ("status", "open", "closed", "s"):
            self.assertNotIn(k, self.ex)


class ProboTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ex = read.extract_page(fx("probo_skottetinget.html"), PROBO_URL, "admin")

    def test_fyldt_sentence(self):
        self.assertIn("VENTELISTEN ER FYLDT - VI ÅBNER NÅR VI ER NEDE PÅ 25", self.ex["sentences"])

    def test_address(self):
        self.assertIn("Skotlandsgade 1, 3 og 3A, 2300 København S", self.ex["addresses"])

    def test_fee_and_buttons(self):
        self.assertEqual(self.ex["fee"], "350kr")
        self.assertIn(("Venteliste", PROBO_URL), [(b["text"], b["href"]) for b in self.ex["buttons"]])

    def test_inline_elements_joined(self):
        html = "<p>Det er muligt at skrive sig på venteliste i <b>december</b>. Tak.</p>"
        ex = read.extract_page(html, "https://x.dk/", "own")
        self.assertIn("Det er muligt at skrive sig på venteliste i december.", ex["sentences"])


class MatchCollectTest(unittest.TestCase):
    def test_waitly_slug_a_b_prefix(self):
        wl = match.load_waitly([WAITLY_URL])
        rec = {"n": "A/B Victor Bendix", "ad": "Victor Bendix Gade 3", "a": "Østerbro", "zip": None}
        self.assertEqual(len(match.waitly_candidates(rec, wl)), 1)
        rec["a"] = "Nørrebro"
        self.assertEqual(match.waitly_candidates(rec, wl), [])

    def test_kinds_and_filters(self):
        self.assertEqual(match.kind_of("https://waitly.eu/da/foreninger/x/y"), "waitly")
        self.assertEqual(match.kind_of("https://skottetinget.probo.dk/"), "admin")
        self.assertEqual(match.kind_of("https://abfoo.dk"), "own")
        self.assertTrue(match.bad_url("https://app.waitly.dk/signup/1"))
        self.assertTrue(match.bad_url("https://www.mybanker.dk/x"))

    def test_dedup_ab(self):
        raw = [
            {"name": "ABF Alleparken 5", "address": "Dr. Priemes Vej 7, 1854 Frederiksberg C", "zip": 1854, "ab_url": "a", "links": []},
            {"name": "ABF Alleparken 5", "address": "Frederiksberg", "zip": None, "ab_url": "b", "links": []},
        ]
        self.assertEqual(len(match.dedup_ab(raw)), 1)

    def test_sitemap_filter(self):
        xml = ("<loc>https://waitly.eu/da/foreninger/2000-frederiksberg/a-b-x</loc>"
               "<loc>https://waitly.eu/da/foreninger/8000-aarhus-c/a-b-y</loc><loc>https://waitly.eu/da/andet</loc>")
        self.assertEqual(collect.parse_sitemap(xml), ["https://waitly.eu/da/foreninger/2000-frederiksberg/a-b-x"])

    def test_list_page(self):
        html = ('<table><tr><th>Navn</th></tr><tr><td><a href="/andelsboliger/frederiksberg-c/abf-x">ABF X</a></td>'
                '<td>Xvej 7, 1854 Frederiksberg C</td><td>52</td><td><span>Opskrivningslink</span></td></tr></table>')
        rows = collect.parse_list_page(html, "frederiksberg-c")
        self.assertEqual(rows[0]["zip"], 1854)
        self.assertEqual(rows[0]["homes"], 52)
        self.assertEqual(rows[0]["ab_label"], "Opskrivningslink")
        self.assertEqual(rows[0]["ab_url"], "https://andelsbasen.dk/andelsboliger/frederiksberg-c/abf-x")


if __name__ == "__main__":
    unittest.main()
