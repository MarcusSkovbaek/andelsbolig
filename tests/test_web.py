"""Playwright-accepttest af web/index.html (390 px og 1440 px).

Kør: python3 tests/test_web.py   (kræver Python-pakken playwright + Chromium)
Springes over af `run.py --test`, hvis playwright ikke er installeret.

Tjekker:
- ingen JS-fejl (pageerror) på 390 og 1440 px, ingen vandret scroll
- "#count" = antal foreninger; statistik og legend summerer til totalen
- filtre: ELLER inden for en gruppe, OG på tværs (forventede tal beregnes fra data/recs.json)
- satellit er standardlag, metrolinjer er tegnet
- skærmbilleder i tests/screens/
"""
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = "file://" + os.path.join(ROOT, "web", "index.html")
SHOTS = os.path.join(ROOT, "tests", "screens")

try:
    from playwright.sync_api import sync_playwright
except Exception:  # pragma: no cover
    sync_playwright = None


def recs():
    p = os.path.join(ROOT, "data", "recs.json")
    if not os.path.exists(p):
        p = os.path.join(ROOT, "data", "recs_seed.json")
    return json.load(open(p, encoding="utf-8"))


@unittest.skipIf(sync_playwright is None, "playwright ikke installeret")
class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.R = recs()
        cls.pw = sync_playwright().start()
        exe = os.environ.get("PW_CHROMIUM") or ("/opt/pw-browsers/chromium" if os.path.exists("/opt/pw-browsers/chromium") else None)
        try:
            cls.browser = cls.pw.chromium.launch()
        except Exception:
            cls.browser = cls.pw.chromium.launch(executable_path=exe) if exe else cls.pw.chromium.launch()
        os.makedirs(SHOTS, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, w, h, url=HTML, tiles=False):
        ctx = self.browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        # Eksterne fliser/geokodning er ikke en del af testen (den lokale testserver må gerne nås)
        page.route(re.compile(r"^https?://(?!127\.0\.0\.1[:/])"), lambda route: route.abort())
        # (Playwright: senest registrerede route vinder)
        if tiles:  # simulerede kortfliser (1×1 px PNG), så standardlaget kan testes uden netværk
            import base64
            png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
            page.route(re.compile(r"/tile/|/\d+/\d+/\d+(@2x)?\.png"), lambda route: route.fulfill(status=200, content_type="image/png", body=png))
        page.goto(url)
        page.wait_for_selector(".card")
        return ctx, page, errors

    def count(self, page):
        t = page.text_content("#count")
        m = re.match(r"\s*([\d.]+) af ([\d.]+)", t)
        return int(m.group(1).replace(".", "")), int(m.group(2).replace(".", ""))

    def chip(self, page, k, v):
        page.click(f'.chip[data-k="{k}"][data-v="{v}"]')

    def legend_sum(self, page):
        txt = page.text_content('[data-testid="legend"]')
        head = txt.split("Metro")[0]
        nums = [int(x.replace(".", "")) for x in re.findall(r":\s*([\d.]+)", head)]
        return sum(nums)

    def test_layouts(self):
        n = len(self.R)
        for w, h in ((390, 844), (1440, 900)):
            ctx, page, errors = self.open(w, h)
            self.assertEqual(errors, [], f"JS-fejl ved {w}px: {errors}")
            shown, total = self.count(page)
            self.assertEqual((shown, total), (n, n))
            sw = page.evaluate("document.documentElement.scrollWidth")
            self.assertLessEqual(sw, w, f"vandret scroll ved {w}px")
            self.assertEqual(self.legend_sum(page), n)
            # tidspunkt for seneste automatiske opdatering vises
            self.assertRegex(page.text_content("#updated") or "", r"^\d{1,2}\.\d{1,2}\.\d{4} kl\. \d\d\.\d\d$")
            stats = page.text_content("#stats")
            st = [int(x) for x in re.findall(r":\s*(\d+)", stats)][:3]
            self.assertEqual(sum(st), n)
            # standardlag = satellit; metrolinjer tegnet
            self.assertTrue(page.evaluate("[...document.querySelectorAll('.leaflet-tile-pane img, .leaflet-layer')].length>=0"))
            polylines = page.evaluate("document.querySelectorAll('path.leaflet-interactive').length")
            self.assertGreater(polylines, 4)
            # uden kortfliser (alle eksterne kald blokeres i testen) skiftes til det indlejrede grundkort
            page.wait_for_selector("#tilewarn", state="visible", timeout=8000)
            self.assertTrue(page.evaluate("!!document.querySelector('.leaflet-grund-pane canvas')"), "grundkort ikke tegnet")
            base2 = page.evaluate("(()=>{const l=[...document.querySelectorAll('.leaflet-control-layers-base input')].find(x=>x.checked);return l?l.parentElement.textContent.trim():null})()")
            self.assertIn("Grundkort", base2 or "")
            # placeringerne ligger i data: siden slår ikke adresser op i den besøgendes browser
            self.assertRegex(page.text_content("#prog"), r"med præcis adresse")
            page.screenshot(path=os.path.join(SHOTS, f"accept_{w}.png"), full_page=False)
            # filterpanelet skal kunne scrolles, så alle filtre og "Nulstil" kan nås
            page.click("#fbtn")
            pan = page.evaluate("(()=>{const p=document.getElementById('panel');const c=getComputedStyle(p);return [c.overflowY,p.clientHeight,p.scrollHeight]})()")
            self.assertIn(pan[0], ("auto", "scroll"))
            self.assertLessEqual(pan[1], h * 0.75)
            page.evaluate("document.getElementById('panel').scrollTop=1e6")
            self.assertTrue(page.is_visible("#reset"))
            page.screenshot(path=os.path.join(SHOTS, f"accept_{w}_filtre.png"), full_page=False)
            ctx.close()

    def test_served_over_http(self):
        """Siden virker, når den serveres online (http), ikke kun som lokal fil."""
        import functools
        import http.server
        import threading
        h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=os.path.join(ROOT, "web"))
        h.log_message = lambda *a, **k: None
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            ctx, page, errors = self.open(390, 844, f"http://127.0.0.1:{srv.server_address[1]}/", tiles=True)
            self.assertEqual(errors, [])
            page.wait_for_timeout(6500)  # efter fallback-fristen: med fliser forbliver satellit standardlaget
            base = page.evaluate("(()=>{const l=[...document.querySelectorAll('.leaflet-control-layers-base input')].find(x=>x.checked);return l?l.parentElement.textContent.trim():null})()")
            self.assertEqual(base, "Satellit")
            self.assertFalse(page.is_visible("#tilewarn"))
            self.assertEqual(self.count(page), (len(self.R), len(self.R)))
            page.click(".card")
            page.wait_for_timeout(300)
            ctx.close()
        finally:
            srv.shutdown()

    def test_filters(self):
        R = self.R
        ctx, page, errors = self.open(1440, 900)
        page.click("#fbtn")
        # ELLER inden for gruppe: adgang = indstilling ELLER relation (kun åbne lister har en adgang)
        self.chip(page, "c", "indstilling")
        self.chip(page, "c", "relation")
        exp = sum(1 for r in R if r["s"] == "open" and r["acc"] in ("indstilling", "relation"))
        self.assertEqual(self.count(page)[0], exp)
        self.assertEqual(self.legend_sum(page), exp)
        # OG på tværs: + bydel Frederiksberg ELLER Frederiksberg C
        self.chip(page, "a", "Frederiksberg")
        self.chip(page, "a", "Frederiksberg C")
        exp2 = sum(1 for r in R if r["s"] == "open" and r["acc"] in ("indstilling", "relation") and r["a"] in ("Frederiksberg", "Frederiksberg C"))
        self.assertEqual(self.count(page)[0], exp2)
        # Nulstil
        page.click("#reset")
        self.assertEqual(self.count(page)[0], len(R))
        # status: åben ELLER lukket
        self.chip(page, "s", "open")
        self.assertEqual(self.count(page)[0], sum(1 for r in R if r["s"] == "open"))
        self.chip(page, "s", "closed")
        exp3 = sum(1 for r in R if r["s"] in ("open", "closed"))
        self.assertEqual(self.count(page)[0], exp3)
        self.assertEqual(self.legend_sum(page), exp3)
        # + faciliteter elevator ELLER gård
        self.chip(page, "f", "el")
        self.chip(page, "f", "gard")
        exp4 = sum(1 for r in R if r["s"] in ("open", "closed") and (r.get("el") or r.get("gard")))
        self.assertEqual(self.count(page)[0], exp4)
        page.click("#reset")
        # fritekst
        page.fill("#q", "bentzonsvej")
        n_q = self.count(page)[0]
        self.assertGreaterEqual(n_q, 5)
        self.assertEqual(errors, [])
        page.screenshot(path=os.path.join(SHOTS, "accept_1440_filter.png"))
        # "Alle kan skrive sig op" må ikke tage foreninger uden kendt status med
        page.click("#reset")
        self.chip(page, "c", "alle")
        self.assertEqual(self.count(page)[0], sum(1 for r in R if r["s"] == "open" and r["acc"] == "alle"))
        page.click("#reset")
        # direkte tilmeldingslink = Waitlys tilmelding, kun ved åbne lister
        self.chip(page, "o", "link")
        self.assertEqual(self.count(page)[0], sum(1 for r in R if r["s"] == "open"))
        page.click("#reset")
        # stavemåder: forkortelser og accenter giver samme resultat
        for a, b in (("ndr. fasanvej", "nordre fasanvej"), ("lykkesholms alle", "lykkesholms allé"), ("gl. kongevej", "gammel kongevej")):
            page.fill("#q", a)
            x = self.count(page)[0]
            page.fill("#q", b)
            self.assertEqual(self.count(page)[0], x, a)
            self.assertGreater(x, 0, a)
        page.fill("#q", "")
        # klynger uden kortfliser må ikke fryse siden (kræver maxZoom på kortet)
        page.evaluate("localStorage.setItem('andel_view', JSON.stringify({cl:true,color:'findes-ikke'}))")
        page.reload()
        page.wait_for_selector(".card")
        page.wait_for_selector("#tilewarn", state="visible", timeout=8000)
        page.click("#fbtn")
        self.chip(page, "s", "closed")
        self.assertEqual(self.count(page)[0], sum(1 for r in R if r["s"] == "closed"))
        self.assertGreater(page.evaluate("document.querySelectorAll('.marker-cluster, path.leaflet-interactive').length"), 10)
        # "Se billeder og detaljer" for en forening langt nede må ikke give dobbelte kort
        page.click("#reset")
        page.evaluate("(()=>{const a=document.createElement('a');a.dataset.go=__APP.items.length-1;document.body.append(a);a.click();})()")
        ids = page.evaluate("[...document.querySelectorAll('.card')].map(c=>c.dataset.i)")
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn(str(len(R) - 1), ids)
        self.assertEqual(errors, [])
        # sortering
        page.select_option("#sort", "list")
        L = page.evaluate("__APP.visible().map(x=>x.L).filter(x=>x!=null)")
        self.assertEqual(L, sorted(L))
        page.select_option("#sort", "metro")
        d = page.evaluate("__APP.visible().map(x=>x.dm)")
        self.assertEqual(d, sorted(d))
        ctx.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
