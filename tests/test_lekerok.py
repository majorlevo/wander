"""Lekérők (Overpass, Wikivoyage, Wikidata, Photon, radar): mintákból, letiltott hálózattal (a transport injektált)."""
import json
import socket
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from home_common import cache as cc, fetch as ft  # noqa: E402
from utazas_tervezo import kisherceg  # noqa: E402
from utazas_tervezo.forras import helyek, lekerok as lk  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
T0 = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
RADAR = "https://radar.example.test"


def fix(nev):
    return json.loads((FIX / nev).read_text(encoding="utf-8"))


def tilos(*a, **k):
    raise AssertionError("valódi hálózati hívás")


class Net:
    """Host szerint mintaválasz; a státusz és az Overpass-válasz felülírható."""

    def __init__(self):
        self.requests, self.status = [], {}
        self.overpass = [fix("osm-gdansk.json")]
        self.radar = fix("radar-scout-gdansk.json")

    def __call__(self, req):
        self.requests.append(req)
        u = urlsplit(req.url)
        q = dict(parse_qsl(u.query))
        st = self.status.get(u.hostname, 200)
        if st != 200:
            return ft.RawResponse(st, {}, b"hiba")
        if u.hostname == "overpass-api.de":
            adat = self.overpass[min(len([r for r in self.requests if "overpass" in r.url]) - 1, len(self.overpass) - 1)]
        elif u.hostname == "en.wikivoyage.org":
            adat = fix("wikivoyage-gdansk.json")
        elif u.hostname == "www.wikidata.org":
            adat = {"entities": {q_: {"id": q_, "labels": {}, "sitelinks": {}} for q_ in q["ids"].split("|")}}
        elif u.hostname == "photon.komoot.io":
            adat = fix("photon-gdansk-antykwariat.json")
        elif u.hostname == "radar.example.test":
            adat = self.radar
        else:
            raise AssertionError(u.hostname)
        return ft.RawResponse(200, {"content-type": "application/json"}, json.dumps(adat).encode())


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.d = Path(self.dir.name)
        p = mock.patch.object(socket.socket, "connect", tilos)
        p.start()
        self.addCleanup(p.stop)
        self.net = Net()
        self.ujra()

    def ujra(self, radar=RADAR):
        ora = lambda: T0  # noqa: E731
        f = ft.Fetcher("utazas-tervezo-teszt/0.1", lk.forrasok(self.d, radar_url=radar, ora=ora), transport=self.net,
                       sleep=lambda s: None, min_interval_s=0, now=ora)
        self.cache = cc.Cache(self.d / "gy.sqlite", clock=ora)
        self.addCleanup(self.cache.close)
        self.lek = lk.Lekerok(cc.CachedFetcher(f, self.cache, stale_if_error=True), radar_url=radar)


class OverpassTest(Case):
    def test_terulet_kerdes_es_minta(self):
        r = self.lek.overpass("Q1792", 54.352, 18.6466)
        self.assertIsNone(r.hiba)
        self.assertEqual(len(self.net.requests), 1)
        q = dict(parse_qsl(urlsplit(self.net.requests[0].url).query))["data"]
        self.assertIn('area["wikidata"="Q1792"]["boundary"="administrative"]', q)
        self.assertIn("museum|attraction|gallery|viewpoint|zoo", q)
        self.assertIn('["wikidata"]["name"]', q)
        self.assertTrue(helyek.osm_kinyer(r.adat, date(2026, 12, 23)))
        self.assertTrue(r.lekerve)

    def test_ures_terulet_utan_12_km_kor(self):
        self.net.overpass = [{"elements": []}, fix("osm-gdansk.json")]
        r = self.lek.overpass("Q1792", 54.352, 18.6466)
        self.assertEqual(len(self.net.requests), 2)
        q2 = dict(parse_qsl(urlsplit(self.net.requests[1].url).query))["data"]
        self.assertIn("around:12000,54.35200,18.64660", q2)
        self.assertNotIn("area[", q2)
        self.assertTrue(r.adat["elements"])

    def test_30_napos_gyorsitotar(self):
        self.lek.overpass("Q1792", 54.352, 18.6466)
        self.lek.overpass("Q1792", 54.352, 18.6466)
        self.assertEqual(len(self.net.requests), 1)

    def test_502_regi_adat_vagy_ures_lista_jelzessel(self):
        self.net.status["overpass-api.de"] = 502
        r = self.lek.overpass("Q1792", 54.352, 18.6466)
        self.assertEqual(r.adat, {"elements": []})
        self.assertIn("502", r.hiba)
        # lejárt gyorsítótárból régi adat
        self.net.status.clear()
        self.lek.overpass("Q1792", 54.352, 18.6466)
        self.cache.conn.execute("UPDATE cache SET ttl_s = 1")
        self.cache.conn.commit()
        later = datetime(2027, 3, 1, tzinfo=timezone.utc)
        self.cache._clock = lambda: later
        self.net.status["overpass-api.de"] = 504
        r = self.lek.overpass("Q1792", 54.352, 18.6466)
        self.assertTrue(r.regi)
        self.assertTrue(r.adat["elements"])
        self.assertIn("régi", r.hiba)

    def test_idegen_azonosito_nem_kerul_a_kerdesbe(self):
        r = self.lek.overpass('Q1"];out;//', 54.0, 18.0)
        self.assertEqual(self.net.requests, [])
        self.assertEqual(r.adat, {"elements": []})
        self.assertTrue(r.hiba)


class TobbiTest(Case):
    def test_wikivoyage_szoveg(self):
        r = self.lek.wikivoyage("Gdańsk")
        self.assertIn("{{see", r.adat)
        p = dict(parse_qsl(urlsplit(self.net.requests[0].url).query))
        self.assertEqual((p["action"], p["prop"], p["page"]), ("parse", "wikitext", "Gdańsk"))
        self.net.status["en.wikivoyage.org"] = 500
        self.assertIsNone(self.lek.wikivoyage("Más").adat)

    def test_wikidata_50_es_csomagok(self):
        ids = [f"Q{n}" for n in range(1, 121)] + ["Q5", "nem-q", "Q1;"]
        r = self.lek.wikidata(ids)
        self.assertEqual(len(self.net.requests), 3)
        sizes = sorted(len(dict(parse_qsl(urlsplit(x.url).query))["ids"].split("|")) for x in self.net.requests)
        self.assertEqual(sizes, [20, 50, 50])
        self.assertEqual(len(r.adat["entities"]), 120)
        p = dict(parse_qsl(urlsplit(self.net.requests[0].url).query))
        self.assertEqual((p["props"], p["languages"]), ("sitelinks|labels", "hu|en"))

    def test_photon_csak_szo_varos_es_kozeppont(self):
        r = self.lek.photon("antykwariat", "Gdańsk", (54.352, 18.6466))
        p = dict(parse_qsl(urlsplit(self.net.requests[0].url).query))
        self.assertEqual(set(p), {"q", "limit", "lang", "lat", "lon"})
        self.assertEqual(p["q"], "antykwariat Gdańsk")
        self.assertTrue(kisherceg.boltok_ertelmez(r.adat, "Gdańsk"))
        n = len(self.net.requests)
        self.assertTrue(self.lek.photon("tetszoleges szo", "Gdańsk").hiba)
        self.assertEqual(len(self.net.requests), n)
        self.assertTrue(self.lek.photon("antykwariat", "<b>x</b>").hiba)

    def test_radar_engedelylista_es_szint_figyelmeztetessel(self):
        r = self.lek.radar("Gdańsk")
        self.assertEqual(urlsplit(self.net.requests[0].url).path, "/api/scout.json")
        self.assertEqual(dict(parse_qsl(urlsplit(self.net.requests[0].url).query)), {"q": "Gdańsk", "l2": "1"})
        helyek_ = r.adat["helyek"]
        self.assertEqual([h["nev"] for h in helyek_], ["Chleb z Natury", "Hola Tapas", "Trattoria Sano"])  # a hibás kimarad
        for h in helyek_:  # szint és figyelmeztetés mindig együtt
            self.assertTrue(h["figyelmeztetes"])
            self.assertEqual(h["szint_max"], 4)
        self.assertIsNone(helyek_[1]["weboldal"])  # nem https
        self.assertTrue(helyek_[2]["figyelmeztetes"].startswith("Nem ígéret"))  # a hiányzó az általános szöveg
        self.assertEqual(r.adat["rejtett"], 7)

    def test_radar_nincs_cim_404_hiba_nem_potolja_mas_forras(self):
        self.ujra(radar=None)
        r = self.lek.radar("Gdańsk")
        self.assertIsNone(r.adat)
        self.assertIn("nincs beállítva", r.hiba)
        self.assertEqual(self.net.requests, [])
        self.ujra()
        self.net.status["radar.example.test"] = 404
        r = self.lek.radar("Gdańsk")
        self.assertIsNone(r.adat)
        self.assertIn("404", r.hiba)
        self.net.status["radar.example.test"] = 503
        self.assertIn("nem elérhető", self.lek.radar("Bécs").hiba)

    def test_napi_keret_elfogyasa_nem_kivetel(self):
        for n in range(lk.NAPI_KERET[lk.PHOTON] + 2):
            r = self.lek.photon("antykwariat", "V" + chr(97 + n // 26) + chr(97 + n % 26))
        self.assertIn("keret", (r.hiba or ""))


if __name__ == "__main__":
    unittest.main()
