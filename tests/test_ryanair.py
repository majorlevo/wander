"""Ryanair-forrás tesztek: fixture-ből, hálózat nélkül (a transport injektált)."""
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from home_common import cache as cc, fetch as ft  # noqa: E402
from utazas_tervezo.forras import ryanair as ry  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "ryanair"
CSONKA = json.loads((FIX / "csonka-jan.json").read_text(encoding="utf-8"))
TELJES = json.loads((FIX / "teljes-dec.json").read_text(encoding="utf-8"))
T0 = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
MA = date(2026, 12, 22)


class Ora:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


class Net:
    """Injektált transport: országszűrt kérésre a teljes fixture megfelelő része, szűrő nélkülire a csonka."""

    def __init__(self, status=200):
        self.requests, self.status = [], status

    def __call__(self, req):
        self.requests.append(req)
        if self.status != 200:
            return ft.RawResponse(self.status, {}, b"")
        q = dict(parse_qsl(urlsplit(req.url).query))
        adat = dict(TELJES)
        if "arrivalCountryCode" in q:
            adat["fares"] = [f for f in TELJES["fares"]
                             if f["outbound"]["arrivalAirport"]["city"]["countryCode"] == q["arrivalCountryCode"]]
        else:
            adat = CSONKA
        return ft.RawResponse(200, {"content-type": "application/json"}, json.dumps(adat).encode())


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.d = Path(self.dir.name)
        self.ora = Ora()

    def build(self, net, *, stale=True):
        src = ry.forras(self.d / "szamlalo.json", ora=self.ora)
        f = ft.Fetcher("utazas-tervezo-teszt/0.1", {ry.FORRAS_ID: src}, transport=net, sleep=lambda s: None,
                       min_interval_s=0, now=self.ora)
        cache = cc.Cache(":memory:", ttl_s=60, clock=self.ora)
        return cc.CachedFetcher(f, cache, stale_if_error=stale), src.quota


class ParseTest(unittest.TestCase):
    def test_parse_fixtures(self):
        t = ry.ertelmez(TELJES, "2026-12-22T10:00:00Z")
        c = ry.ertelmez(CSONKA, "2026-01-01T00:00:00Z")
        self.assertEqual((len(t), len(c)), (52, 23))
        gdn = next(a for a in ry.ertelmez(CSONKA, "x") if a.cel == "GDN")
        self.assertEqual((gdn.ar, gdn.penznem, gdn.oi, gdn.ve, gdn.ejszaka, gdn.orszag),
                         (10940, "HUF", "2027-01-15T10:35", "2027-01-17T13:35", 2, "pl"))
        self.assertEqual(gdn.jaratok, ("FR4411", "FR4412"))
        self.assertEqual(t[0].lekerve, "2026-12-22T10:00:00Z")

    def test_missing_is_none_not_estimate(self):
        adat = json.loads(json.dumps(CSONKA))
        del adat["fares"][0]["summary"]["price"]
        adat["fares"][1]["inbound"]["departureDate"] = None  # használhatatlan: kimarad
        a = ry.ertelmez(adat, "x")
        self.assertEqual(len(a), 22)
        self.assertIsNone(a[0].ar)
        self.assertIsNone(a[0].penznem)

    def test_garbage_does_not_crash(self):
        self.assertEqual(ry.ertelmez({"fares": [None, {}, {"outbound": 1}]}, "x"), [])
        self.assertEqual(ry.ertelmez({}, "x"), [])

    def test_truncated_response_recognised(self):
        self.assertTrue(ry.csonka(CSONKA))
        self.assertFalse(ry.csonka(TELJES))
        teljes_kodok = sorted({f["outbound"]["arrivalAirport"]["iataCode"] for f in TELJES["fares"]})
        self.assertTrue(ry.csonka(CSONKA, teljes_kodok))
        self.assertFalse(ry.csonka(TELJES, teljes_kodok))
        self.assertFalse(ry.csonka({"fares": []}))

    def test_country_filtered_not_flagged_and_params(self):
        p = ry.kerelem_parameterek(orszag="pl", tol=MA, ig=MA + timedelta(days=70), ejszaka=(2, 4))
        self.assertEqual((p["arrivalCountryCode"], p["durationFrom"], p["durationTo"], p["departureAirportIataCode"]),
                         ("pl", 2, 4, "BUD"))
        self.assertNotIn("limit", p)
        self.assertNotIn("arrivalCountryCode", ry.kerelem_parameterek(orszag=None, tol=MA, ig=MA))
        # csak hely, dátum, időtartam, pénznem
        self.assertTrue(set(p) <= {"departureAirportIataCode", "arrivalCountryCode", "outboundDepartureDateFrom",
                                   "outboundDepartureDateTo", "inboundDepartureDateFrom", "inboundDepartureDateTo",
                                   "durationFrom", "durationTo", "currency"})


class RotationTest(Case):
    def test_countries_rotate_and_persist(self):
        fg = ry.Forgatas(self.d / "forgatas.json", ("al", "be", "bg"))
        self.assertEqual(fg.kovetkezo(), ("al", None))
        fg.tovabb()
        self.assertEqual(ry.Forgatas(self.d / "forgatas.json", ("al", "be", "bg")).kovetkezo(), ("be", None))  # újraindítás után
        fg.tovabb()
        fg.tovabb()
        self.assertEqual(fg.kovetkezo(), ("al", None))  # körbeér

    def test_broken_pointer_file_restarts(self):
        (self.d / "f.json").write_text("nem json")
        self.assertEqual(ry.Forgatas(self.d / "f.json").kovetkezo(), ry.EGYSEGEK[0])

    def test_frissit_goes_country_by_country(self):
        net = Net()
        cf, kvota = self.build(net)
        fg = ry.Forgatas(self.d / "forgatas.json", ry.ORSZAGOK)  # típus nélküli (országonkénti) forgatás
        aj, jegyzet = ry.frissit(cf, fg, ma=MA, legfeljebb=4)
        self.assertEqual([dict(parse_qsl(urlsplit(r.url).query))["arrivalCountryCode"] for r in net.requests],
                         list(ry.ORSZAGOK[:4]))
        self.assertEqual(fg.kovetkezo(), (ry.ORSZAGOK[4], None))
        self.assertEqual(jegyzet, [])
        self.assertEqual(sorted({a.orszag for a in aj}), sorted(ry.ORSZAGOK[:4]))
        self.assertEqual(kvota.used(), 4)

    def test_all_countries_cover_the_complete_fixture(self):
        net = Net()
        cf, _ = self.build(net)
        fg = ry.Forgatas(self.d / "f.json", ry.ORSZAGOK)
        aj, _ = ry.frissit(cf, fg, ma=MA, legfeljebb=ry.NAPI_KORLAT)  # 1. nap: 10 ország
        self.ora.now += timedelta(days=1)
        aj2, _ = ry.frissit(cf, fg, ma=MA, legfeljebb=len(ry.ORSZAGOK) - ry.NAPI_KORLAT)  # 2. nap: a maradék 8
        self.assertEqual(len(aj) + len(aj2), 52)  # a csonka (23) helyett az összes cél
        self.assertEqual(len({a.cel for a in aj + aj2}), 52)


class QuotaTest(Case):
    def test_daily_limit_of_10_and_survives_restart(self):
        net = Net()
        cf, kvota = self.build(net, stale=False)
        for i in range(10):
            self.ora.now += timedelta(seconds=120)  # a gyorsítótár (60 s) ne szolgálja ki
            ry.lekerdez(cf, "pl", tol=MA + timedelta(days=i), ig=MA + timedelta(days=80))  # mindig más kérés
        self.assertEqual(len(net.requests), 10)
        with self.assertRaises(ft.QuotaExceeded):
            ry.lekerdez(cf, "pl", tol=MA + timedelta(days=11), ig=MA + timedelta(days=80))
        self.assertEqual(len(net.requests), 10)
        # újraindítás: új objektumok, ugyanaz a számlálófájl
        net2 = Net()
        cf2, kvota2 = self.build(net2, stale=False)
        self.assertEqual(kvota2.remaining(), 0)
        with self.assertRaises(ft.QuotaExceeded):
            ry.lekerdez(cf2, "it", tol=MA, ig=MA + timedelta(days=80))
        self.assertEqual(net2.requests, [])
        # másnap újra szabad
        self.ora.now += timedelta(days=1)
        ry.lekerdez(cf2, "it", tol=MA, ig=MA + timedelta(days=80))
        self.assertEqual(len(net2.requests), 1)

    def test_frissit_stops_at_limit_and_reports(self):
        net = Net()
        cf, kvota = self.build(net, stale=False)
        fg = ry.Forgatas(self.d / "f.json", ry.ORSZAGOK[:14])
        aj, jegyzet = ry.frissit(cf, fg, ma=MA, legfeljebb=14)
        self.assertEqual(len(net.requests), 10)
        self.assertEqual(len(jegyzet), 1)
        self.assertIn("leállt", jegyzet[0])
        self.assertEqual(fg.kovetkezo(), (ry.ORSZAGOK[10], None))  # a következő nap ott folytatja

    def test_rotation_does_not_advance_on_stale_data(self):
        """Elfogyott keretnél a gyorsítótár régi adata jön: a mutató nem léphet, különben másnap ország maradna ki."""
        net = Net()
        cf, _ = self.build(net)
        fg = ry.Forgatas(self.d / "f.json", ("pl", "it", "es"))
        ry.frissit(cf, fg, ma=MA, legfeljebb=3)  # mindhárom friss, a mutató körbeért
        self.assertEqual(fg.kovetkezo(), ("pl", None))
        self.ora.now += timedelta(hours=13)  # a gyorsítótár lejárt
        net.status = 429
        aj, jegyzet = ry.frissit(cf, fg, ma=MA, legfeljebb=2)  # nem 3: a teljes kör visszaérne, és elrejtené a hibát
        self.assertTrue(aj)  # a régi adat megmarad
        self.assertEqual(fg.kovetkezo(), ("pl", None))
        self.assertIn("régi adat", jegyzet[0])

    def test_403_and_429_stop_for_the_day(self):
        for kod in (403, 429):
            with self.subTest(kod=kod):
                (self.d / "szamlalo.json").unlink(missing_ok=True)
                net = Net(kod)
                cf, kvota = self.build(net, stale=False)
                with self.assertRaises(ft.QuotaExceeded):
                    ry.lekerdez(cf, "pl", tol=MA, ig=MA + timedelta(days=80))
                with self.assertRaises(ft.QuotaExceeded):
                    ry.lekerdez(cf, "it", tol=MA, ig=MA + timedelta(days=80))
                self.assertEqual(len(net.requests), 1)  # a második már el sem ment
                self.assertIsNotNone(kvota.halted())

    def test_old_data_stays_with_its_date_after_halt(self):
        net = Net()
        cf, _ = self.build(net)
        a, _, regi = ry.lekerdez(cf, "pl", tol=MA, ig=MA + timedelta(days=80))
        self.assertFalse(regi)
        elso = a[0].lekerve
        self.ora.now += timedelta(hours=13)  # a gyorsítótár (12 óra) lejárt; a következő hívás 403-at kap
        net.status = 403
        b, _, regi = ry.lekerdez(cf, "pl", tol=MA, ig=MA + timedelta(days=80))
        self.assertTrue(regi)
        self.assertEqual({x.lekerve for x in b}, {elso})  # a régi adat a saját dátumával
        self.assertEqual(elso, "2026-12-22T10:00:00Z")

    def test_no_personal_data_in_request(self):
        net = Net()
        cf, _ = self.build(net)
        ry.frissit(cf, ry.Forgatas(self.d / "f.json"), ma=MA, legfeljebb=2)
        for r in net.requests:
            self.assertEqual(urlsplit(r.url).hostname, "services-api.ryanair.com")
            self.assertEqual(set(r.headers), {"User-Agent", "Accept-Encoding"})


if __name__ == "__main__":
    unittest.main()
