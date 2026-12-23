"""Kører den rigtige `run.py --update` mod et stubbet net og tjekker, at fejl hos Waitly eller Andelsbasen
aldrig giver forkerte statusser på siden. Hver kørsel sker i en kopi af projektet og i sin egen proces.
"""
import collections
import datetime
import json
import multiprocessing as mp
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITEMAP = "https://waitly.eu/__sitemap__/da.xml"
with open(os.path.join(ROOT, "data", "waitly.json"), encoding="utf-8") as _f:
    # datoerne nulstilles: testene må ikke fejle, fordi de gemte data er blevet gamle (så ville opdateringen aldrig køre igen)
    W = [dict({k: v for k, v in e.items() if k != "gone_since"}, fetched=datetime.datetime.now().isoformat(timespec="seconds")) for e in json.load(_f)]


def page(e, field="public_signup", btn="Tilmeld dig listen", lists="lists"):
    """En Waitly-side i samme format som de rigtige (flad __NUXT_DATA__-liste)."""
    d = [None]

    def put(x):
        v = {k: put(y) for k, y in x.items()} if isinstance(x, dict) else [put(y) for y in x] if isinstance(x, list) else x
        d.append(v)
        return len(d) - 1

    det = [{"name": "Hjemmeside", "link": e["website"], "description": None}] if e["website"] else []
    if e["units"]:
        det.append({"name": "Antal enheder", "description": str(e["units"])})
    put({"id": e["company_id"], "name": e["name"], "area_slug": "x", "type": e["type"], "company_type": e["company_type"],
         "sign_up_url": e["signup_url"], "description": e["desc"], "details": det,
         "addresses": [{"input_address_text": a["text"], "zip": a["zip"], "lat": a["lat"], "lng": a["lng"]} for a in e["addresses"]],
         lists: [{"id": li["id"], "name": li["name"], field: li["public"],
                  "signups": {"total": li["total"], "active": li["active"], "passive": li["passive"]}} for li in e["lists"]]})
    return ("<html><body>" + (f"<button> {btn} </button>" if e["button"] else "")
            + '<script id="__NUXT_DATA__" type="application/json">' + json.dumps(d).replace("</", "<\\/") + "</script></body></html>")


def site(mod=None, urls=None, pg=page, other=None):
    by = {e["url"]: e for e in W}

    def h(url):
        if mod and url in mod:
            return mod[url]
        if url.endswith("/robots.txt"):
            return 200, "User-agent: *\nAllow: /"
        if url == SITEMAP:
            return 200, "<urlset>" + "".join(f"<url><loc>{u}</loc></url>" for u in (urls if urls is not None else by)) + "</urlset>"
        if url in by:
            return 200, pg(by[url])
        return other or (404, "x")
    return h


class Sess:
    def __init__(self, h):
        self.h = h

    def get(self, url, **k):
        assert "app.waitly.dk" not in url
        r = self.h(url)

        class R:
            status_code, text = r[0], r[1]
            headers = r[2] if len(r) > 2 else {}
            is_redirect = "location" in headers
            encoding = apparent_encoding = "utf-8"
        return R()


def _go(d, h, argv, q, weekly):
    sys.path[:0] = [d, d + "/pipeline"]
    for m in ("common", "waitly", "validate", "build", "build_web", "collect", "match", "read", "classify", "kml", "adresser", "run"):
        sys.modules.pop(m, None)
    sys.stdout = open(os.devnull, "w")
    import common
    import run
    common._sess = lambda: Sess(h)
    common._wait = lambda host: None

    def broken():
        run._write_files({"foreninger.json": b"{ikke json"})
        return True
    run.weekly = broken if weekly else lambda: False
    sys.argv = ["run.py", "--update", *argv]
    err = None
    try:
        run.main()
    except SystemExit as e:
        err = e.code or None
    except BaseException as e:
        err = repr(e)
    q.put(err and str(err))


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="andel_")
        for x in ("pipeline", "web"):
            shutil.copytree(os.path.join(ROOT, x), os.path.join(self.d, x))
        shutil.copytree(os.path.join(ROOT, "data"), os.path.join(self.d, "data"), ignore=shutil.ignore_patterns("cache", "review"))
        shutil.copy(os.path.join(ROOT, "run.py"), self.d)
        with open(os.path.join(self.d, "data", "waitly.json"), "w", encoding="utf-8") as f:
            json.dump(W, f)
        self.before = self.recs()

    def tearDown(self):
        shutil.rmtree(self.d)

    def recs(self):
        with open(os.path.join(self.d, "data", "recs.json"), encoding="utf-8") as f:
            return {r["id"]: r for r in json.load(f)}

    def update(self, h, *argv, weekly=None):
        shutil.rmtree(os.path.join(self.d, "data", "cache"), ignore_errors=True)
        c = mp.get_context("fork")
        q = c.Queue()
        p = c.Process(target=_go, args=(self.d, h, argv, q, weekly))
        p.start()
        err = q.get(timeout=120)
        p.join()
        return err

    def counts(self, recs=None):
        return collections.Counter(r["s"] for r in (recs or self.recs()).values())

    def test_uaendret_net_giver_uaendret_status(self):
        self.assertIsNone(self.update(site()))
        self.assertEqual({i: (r["s"], r["vurl"]) for i, r in self.recs().items()}, {i: (r["s"], r["vurl"]) for i, r in self.before.items()})

    def test_sammenbrud_stopper_uden_at_aendre_noget(self):
        urls = [e["url"] for e in W]
        for name, h in {
            "alt svarer 403": site({u: (403, "x") for u in urls}),
            "alt svarer 503": site({u: (503, "x") for u in urls}),
            "alt svarer 404": site({u: (404, "x") for u in urls}),
            "feltet public_signup er omdøbt": site(pg=lambda e: page(e, field="offentlig")),
            "knappen er omdøbt": site(pg=lambda e: page(e, btn="Skriv dig op")),
            "feltet lists er omdøbt": site(pg=lambda e: page(e, lists="ventelister")),
        }.items():
            with self.subTest(name):
                err = self.update(h)
                self.assertTrue(err and "STOP" in err, f"{name}: {err}")
                self.assertEqual(self.recs(), self.before)

    def test_afkortet_sitemap_mister_ingen(self):
        self.assertIsNone(self.update(site(urls=[e["url"] for e in W][:10])))
        self.assertEqual(self.counts(), self.counts(self.before))

    def test_enkelte_fejl_beholder_seneste_aflaesning(self):
        op = [e for e in W if any(li["public"] for li in e["lists"]) and e["button"]][:4]
        mod = dict(zip([e["url"] for e in op], [(403, "x"), (404, "x"), (200, "<html>Vedligeholdelse</html>"), (500, "x")]))
        self.assertIsNone(self.update(site(mod)))
        self.assertEqual(self.counts(), self.counts(self.before))

    def test_en_lukket_liste_slaar_igennem(self):
        e = next(e for e in W if any(li["public"] for li in e["lists"]) and e["button"])
        shut = dict(e, button=False, signup_url=None, lists=[dict(li, public=False) for li in e["lists"]])
        self.assertIsNone(self.update(site({e["url"]: (200, page(shut))})))
        self.assertEqual({r["s"] for r in self.recs().values() if r["vurl"] == e["url"]}, {"closed"})

    def test_ugentlig_indsamling_der_oedelaegger_data_rulles_tilbage(self):
        # den ugentlige kørsel "lykkes", men efterlader ubrugelige data: status udgives alligevel med de forrige
        self.assertIsNone(self.update(site(), "--full", weekly="oedelagt"))
        self.assertEqual(self.counts(), self.counts(self.before))
        with open(os.path.join(self.d, "data", "update_state.json"), encoding="utf-8") as f:
            self.assertIn("full_failed", json.load(f))

    def test_flyttet_side_giver_ikke_dubletter(self):
        e = next(e for e in W if e["company_id"] and e["button"] and any(li["public"] for li in e["lists"]))
        new = e["url"] + "-ny"
        self.assertIsNone(self.update(site({e["url"]: (301, "", {"location": new}), new: (200, page(e))}, urls=[x["url"] for x in W] + [new])))
        self.assertEqual(self.counts(), self.counts(self.before))
        self.assertTrue(any(r["vurl"] == new for r in self.recs().values()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
