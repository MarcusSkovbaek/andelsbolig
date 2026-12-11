"""Tests af opdateringstilstanden (run.py --update): cachealder i timer og tidsstempel."""
import datetime
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
import common  # noqa: E402
import build_web  # noqa: E402


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.url = "https://example.invalid/venteliste"
        self.p = mock.patch.object(common, "CACHE", self.tmp)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        os.environ.pop("ANDEL_MAX_AGE_HOURS", None)

    def _gem(self, timer_siden):
        t = (datetime.datetime.now() - datetime.timedelta(hours=timer_siden)).isoformat(timespec="seconds")
        with open(common.cache_file(self.url), "w", encoding="utf-8") as f:
            json.dump({"url": self.url, "final_url": self.url, "status": 200, "fetched": t, "html": "<p>gemt</p>", "error": None}, f)

    def _hent(self):
        # netværk må ikke bruges: et forsøg registreres og giver en fejl (så gemt kopi bruges)
        with mock.patch.object(common, "robots_ok", side_effect=AssertionError("netværk")) as m:
            r = common.fetch(self.url)
        return "HENTET" if m.called else r["html"]


class CacheAlder(_Base):
    def test_frisk_kopi_genbruges_i_opdatering(self):
        os.environ["ANDEL_MAX_AGE_HOURS"] = "10"
        self._gem(3)
        self.assertEqual(self._hent(), "<p>gemt</p>")

    def test_gammel_kopi_hentes_igen_i_opdatering(self):
        os.environ["ANDEL_MAX_AGE_HOURS"] = "10"
        self._gem(11)
        self.assertEqual(self._hent(), "HENTET")

    def test_uden_opdatering_gaelder_30_dage(self):
        self._gem(11)
        self.assertEqual(self._hent(), "<p>gemt</p>")


class MidlertidigFejl(_Base):
    """En midlertidig fejl (429, 5xx, netværk) må aldrig ændre status: den gemte kopi bruges."""

    def _svar(self, status=None, exc=None):
        class R:
            is_redirect = False
            headers = {}
            encoding = "utf-8"
            apparent_encoding = "utf-8"
            text = "fejl"
        r = R()
        r.status_code = status
        sess = mock.Mock()
        sess.get.side_effect = exc or (lambda *a, **k: r)
        return mock.patch.multiple(common, robots_ok=lambda u: True, _wait=lambda h: None, _sess=lambda: sess)

    def test_429_bruger_gemt_kopi(self):
        os.environ["ANDEL_MAX_AGE_HOURS"] = "10"
        self._gem(30)
        with self._svar(429):
            r = common.fetch(self.url)
        self.assertEqual(r["html"], "<p>gemt</p>")
        self.assertIn("midlertidigt", r["stale"])

    def test_netvaerksfejl_bruger_gemt_kopi(self):
        os.environ["ANDEL_MAX_AGE_HOURS"] = "10"
        self._gem(30)
        with self._svar(exc=ConnectionError("proxy")):
            r = common.fetch(self.url)
        self.assertEqual(r["html"], "<p>gemt</p>")

    def test_404_overskriver_gemt_kopi(self):
        os.environ["ANDEL_MAX_AGE_HOURS"] = "10"
        self._gem(30)
        with self._svar(404):
            r = common.fetch(self.url)
        self.assertEqual(r["error"], "HTTP 404")

    def test_uden_gemt_kopi_returneres_fejlen(self):
        with self._svar(503):
            r = common.fetch(self.url)
        self.assertEqual(r["error"], "HTTP 503")
        self.assertFalse(os.path.exists(common.cache_file(self.url)))


class Tidsstempel(unittest.TestCase):
    def test_meta_har_opdateret_tidspunkt(self):
        m = build_web.make_meta([{"s": "open", "vdate": "2026-12-10"}, {"s": "nv"}])
        self.assertEqual(m["counts"], {"open": 1, "closed": 0, "nv": 1})
        self.assertRegex(m["updated"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d[+-]\d\d:\d\d$")


if __name__ == "__main__":
    unittest.main()
