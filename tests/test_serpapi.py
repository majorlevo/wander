"""SerpApi-forrás tesztek: mintákból, letiltott hálózattal (a transport injektált)."""
import io
import json
import logging
import socket
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from home_common import cache as cc, fetch as ft  # noqa: E402
from utazas_tervezo import pontozas  # noqa: E402
from utazas_tervezo.forras import ryanair as ry, serpapi as sp  # noqa: E402
from utazas_tervezo.tarolo import Tarolo  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "serpapi"
KULCS = "TESZTKULCS-0123456789abcdef"
GDN_KOZEP = (54.3520, 18.6466)
T0 = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
MA = date(2026, 12, 23)


def fix(nev):
    return json.loads((FIX / nev).read_text(encoding="utf-8"))


class Ora:
    def __init__(self, t=T0):
        self.now = t

    def __call__(self):
        return self.now


class Net:
    """Injektált transport: motor szerint mintaválasz; státusz felülírható; minden kérés rögzül."""

    def __init__(self, status=200, body=None):
        self.requests, self.status, self.body = [], status, body
        self.valaszok = {"google_flights_deals": "deals.json", "google_flights": "flights-bud-gdn.json",
                         "booking": "booking-gdansk.json"}

    def __call__(self, req):
        self.requests.append(req)
        if self.status != 200:
            return ft.RawResponse(self.status, {}, b'{"error": "hiba"}')
        q = dict(parse_qsl(urlsplit(req.url).query))
        if self.body is not None:
            adat = self.body(q) if callable(self.body) else self.body
        else:
            adat = fix(self.valaszok[q["engine"]])
        return ft.RawResponse(200, {"content-type": "application/json"}, json.dumps(adat).encode())


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.d = Path(self.dir.name)
        self.ora = Ora()

    def kliens(self, net, *, cache=None):
        src = sp.forras(self.d / "havi.json", ora=self.ora)
        f = ft.Fetcher("utazas-tervezo-teszt/0.1", {sp.FORRAS_ID: src}, transport=net, sleep=lambda s: None,
                       min_interval_s=0, now=self.ora, retries=0)
        self.cache = cache or cc.Cache(self.d / "gy.sqlite", ttl_s=86400, clock=self.ora)
        return sp.Kliens(f, self.cache, sp.Kulcs(KULCS)), src.quota

    def kiad(self, kliens, i):
        """Mindig más kérés (a gyorsítótár ne szolgálja ki)."""
        return kliens.deals(date(2027, 1, 1) + timedelta(days=i), date(2027, 3, 1))


class ParseTest(unittest.TestCase):
    def test_deals(self):
        a = sp.deals_ertelmez(fix("deals.json"), "2026-12-23T10:00:00Z")
        self.assertEqual(len(a), 10)
        cag = next(x for x in a if x.cel == "CAG")
        self.assertEqual((cag.ar, cag.penznem, cag.oi, cag.vi, cag.legitarsasag, cag.ejszaka), (13500, "HUF", "2027-01-23", "2027-01-25", "FR", 2))
        # ami a deals-ban nincs, az None (nem becslés)
        self.assertEqual((cag.oe, cag.ve, cag.jaratok, cag.orszag), (None, None, (None, None), None))
        self.assertFalse(cag.van_ora)
        self.assertEqual({x.legitarsasag for x in a}, {"FR", "W6"})
        w = sp.deals_ertelmez(fix("deals-w4.json"), "x")
        self.assertIn("W4", {x.legitarsasag for x in w})

    def test_deals_missing_optional_and_garbage(self):
        adat = fix("deals.json")
        for d in adat["deals"]:
            d.pop("average_price", None), d.pop("discount_percentage", None)
        adat["deals"][0].pop("price")
        adat["deals"][1]["stops"] = 1
        adat["deals"] += [None, {}, {"arrival_airport_code": "X", "outbound_date": "nem-datum", "return_date": "2027-01-01"}]
        a = sp.deals_ertelmez(adat, "x")
        self.assertEqual(len(a), 9)  # az átszállásos és a hibás kimarad
        self.assertIsNone(next(x for x in a if x.cel == "CAG").ar)
        self.assertEqual(sp.deals_ertelmez({}, "x"), [])

    def test_flights_and_price_insights(self):
        v = sp.jaratok_ertelmez(fix("flights-bud-gdn.json"), "t")
        self.assertEqual((v.arsav.legalacsonyabb, v.arsav.szint, v.arsav.tipikus_tol, v.arsav.tipikus_ig), (10944, "low", 20500, 68000))
        j = v.jaratok[0]
        self.assertEqual((j.legitarsasag, j.jaratszamok, j.indul, j.erkezik, j.atszallas, j.ar, j.legjobb),
                         ("Ryanair", ("FR4411",), "2027-01-15T10:35", "2027-01-15T12:15", 0, 10944, True))
        self.assertTrue(any(x.atszallas == 1 and not x.legjobb for x in v.jaratok))
        adat = fix("flights-bud-gdn.json")
        del adat["price_insights"]
        self.assertIsNone(sp.jaratok_ertelmez(adat, "t").arsav)
        self.assertEqual(sp.jaratok_ertelmez({}, "t").jaratok, [])

    def test_hotel_hanza_payable_is_price_plus_tax(self):
        sz = sp.szallas_ertelmez(fix("booking-gdansk.json"), "t", GDN_KOZEP)
        hanza = next(s for s in sz if s.nev == "Hotel Hanza")
        self.assertEqual((hanza.ar, hanza.ado, hanza.fizetendo, hanza.ado_ismeretlen), (39845, 3190, 43035, False))
        self.assertEqual(len(sz), 8)
        self.assertLess(hanza.tavolsag_km, 1.0)

    def test_missing_tax_is_flagged_not_guessed(self):
        adat = fix("booking-gdansk.json")
        del adat["properties"][0]["extracted_taxes_and_fees"]
        hanza = next(s for s in sp.szallas_ertelmez(adat, "t", GDN_KOZEP) if s.nev == "Hotel Hanza")
        self.assertTrue(hanza.ado_ismeretlen)
        self.assertIsNone(hanza.ado)
        self.assertEqual(hanza.fizetendo, 39845)  # csak az ár: alsó határ, nem becslés
        j = sp.harom_javaslat([hanza])
        self.assertIn("adó ismeretlen", j[0].indok)

    def test_wrong_city_response_is_an_error(self):
        with self.assertRaises(sp.HibasValasz):
            sp.szallas_ertelmez(fix("hotels-rossz-varos.json"), "t", GDN_KOZEP)
        # a helyes válasz ugyanazzal a középponttal rendben; egy rossz középponttal viszont az is hibás (a távolság dönt)
        with self.assertRaises(sp.HibasValasz):
            sp.szallas_ertelmez(fix("booking-gdansk.json"), "t", (47.4979, 19.0402))

    def test_minority_outside_is_dropped_majority_is_error(self):
        adat = fix("booking-gdansk.json")
        adat["properties"][0]["gps_coordinates"] = {"latitude": 47.5, "longitude": 19.0}  # 1 a 8-ból távoli
        sz = sp.szallas_ertelmez(adat, "t", GDN_KOZEP)
        self.assertEqual(len(sz), 7)
        self.assertNotIn("Hotel Hanza", {s.nev for s in sz})
        for p in adat["properties"][:5]:
            p["gps_coordinates"] = {"latitude": 47.5, "longitude": 19.0}
        with self.assertRaises(sp.HibasValasz):
            sp.szallas_ertelmez(adat, "t", GDN_KOZEP)

    def test_distance_text_fallback_without_gps(self):
        adat = fix("booking-gdansk.json")
        for p in adat["properties"]:
            del p["gps_coordinates"]
        sz = sp.szallas_ertelmez(adat, "t", GDN_KOZEP)
        self.assertAlmostEqual(next(s for s in sz if s.nev == "Hotel Hanza").tavolsag_km, 0.4 * 1.609344, places=2)
        for p in adat["properties"]:
            del p["distance"]
        with self.assertRaises(sp.HibasValasz):  # nem ellenőrizhető = nem megbízható
            sp.szallas_ertelmez(adat, "t", GDN_KOZEP)
        self.assertEqual(sp.szallas_ertelmez({"properties": []}, "t", GDN_KOZEP), [])

    def test_score_discounts_few_reviews(self):
        self.assertLess(sp.pontszam(9.6, 27), sp.pontszam(9.0, 1609))
        self.assertAlmostEqual(sp.pontszam(9.0, 0), 7.5)
        self.assertIsNone(sp.pontszam(None, 10))

    def test_three_suggestions_with_reasons(self):
        sz = sp.szallas_ertelmez(fix("booking-gdansk.json"), "t", GDN_KOZEP)
        j = sp.harom_javaslat(sz, 2)
        self.assertEqual([x.kategoria for x in j], ["legolcsobb", "legjobb_helyen", "legjobb_arany"])
        self.assertEqual(j[0].szallas.nev, "Hotel Hanza")
        self.assertEqual(j[0].szallas.fizetendo, 43035)  # 39 845 + 3 190 adó
        self.assertIn("21 517 Ft", j[0].indok)
        self.assertEqual(len({x.szallas.nev for x in j}), 3)
        self.assertTrue(all(x.indok for x in j))
        # a 27 értékelésű, 9,6-os szálloda nem nyer sehol
        self.assertNotIn("Hotel Experior Grand - Destigo Hotels", {x.szallas.nev for x in j})
        self.assertEqual(sp.harom_javaslat([], 2), [])


class KulcsTest(Case):
    def test_key_from_file_and_missing_settings(self):
        f = self.d / "kulcs"
        f.write_text(KULCS + "\n")
        k = sp.kulcs_betolt({sp.KULCSFAJL_ENV: str(f)})
        self.assertEqual(k.ertek(), KULCS)
        for szoveg in (repr(k), str(k), f"{k}", repr([k]), repr({"k": k})):
            self.assertNotIn(KULCS, szoveg)
        with self.assertRaises(sp.NincsKulcs) as c:
            sp.kulcs_betolt({})
        self.assertIn(sp.KULCSFAJL_ENV, str(c.exception))
        with self.assertRaises(sp.NincsKulcs) as c:
            sp.kulcs_betolt({sp.KULCSFAJL_ENV: str(self.d / "nincs")})
        self.assertNotIn(str(self.d), str(c.exception))  # útvonal sem kerül az üzenetbe
        (self.d / "ures").write_text("")
        with self.assertRaises(sp.NincsKulcs):
            sp.kulcs_betolt({sp.KULCSFAJL_ENV: str(self.d / "ures")})
        with self.assertRaises(Exception):
            __import__("pickle").dumps(k)

    def test_key_never_leaks_not_even_on_errors(self):
        naplo = io.StringIO()
        kezelo = logging.StreamHandler(naplo)
        kezelo.setLevel(logging.DEBUG)
        gyoker = logging.getLogger()
        regi_szint = gyoker.level
        gyoker.addHandler(kezelo), gyoker.setLevel(logging.DEBUG)
        self.addCleanup(lambda: (gyoker.removeHandler(kezelo), gyoker.setLevel(regi_szint)))
        gyujtott = []

        def nyomoz(kivetel):
            gyujtott.extend([str(kivetel), repr(kivetel), repr(kivetel.args)])
            c = kivetel
            while c is not None:  # a kivétel-lánc minden eleme
                gyujtott.extend([str(c), repr(c)])
                c = c.__cause__ or c.__context__

        for status in (500, 401, 403, 429):
            with self.subTest(status=status):
                (self.d / "havi.json").unlink(missing_ok=True)
                k, _ = self.kliens(Net(status), cache=cc.Cache(":memory:", clock=self.ora))
                with self.assertRaises(ft.FetchError) as c:
                    self.kiad(k, status)
                nyomoz(c.exception)
        # hálózati hiba és a válasz, amely visszhangozza a kulcsot
        def halozat_hiba(req):
            raise ft.NetworkError("hálózati hiba: " + req.url)  # a transport hibája az URL-t (és a kulcsot) is tartalmazhatja
        (self.d / "havi.json").unlink(missing_ok=True)
        k, _ = self.kliens(halozat_hiba, cache=cc.Cache(":memory:", clock=self.ora))
        with self.assertRaises(ft.FetchError) as c:
            self.kiad(k, 1)
        nyomoz(c.exception)
        k, _ = self.kliens(Net(body={"error": f"invalid api_key {KULCS}"}), cache=cc.Cache(":memory:", clock=self.ora))
        with self.assertRaises(sp.SerpApiHiba) as c:
            self.kiad(k, 2)
        nyomoz(c.exception)
        # sikeres válasz, amely a keresési paraméterek közt visszhangozza a kulcsot: a gyorsítótárba nem kerülhet
        adat = fix("deals.json")
        adat["search_parameters"] = {"api_key": KULCS, "engine": "google_flights_deals"}
        adat["deals"][0]["name"] = "Cagliari " + KULCS  # még a törzs belsejében sem maradhat
        k, kvota = self.kliens(Net(body=adat))
        self.kiad(k, 3)
        gyujtott += [repr(k), str(k)]
        self.assertNotIn("search_parameters", "\n".join(self.cache.conn.iterdump()))
        dump = "\n".join(self.cache.conn.iterdump())
        gyujtott += [dump, (self.d / "havi.json").read_text(), (self.d / "gy.sqlite").read_bytes().decode("latin-1")]
        gyujtott.append(naplo.getvalue())
        for szoveg in gyujtott:
            self.assertNotIn(KULCS, szoveg)

    def test_cache_key_is_built_without_the_api_key(self):
        net = Net()
        k, _ = self.kliens(net)
        k.deals(date(2027, 1, 1), date(2027, 3, 1))
        self.assertIn(KULCS, net.requests[0].url)  # a hálózatra a kulcs elmegy (ez a lényeg)...
        p = sp.deals_parameterek(date(2027, 1, 1), date(2027, 3, 1))
        self.assertIsNotNone(self.cache.get(sp.FORRAS_ID, sp.ALAP_URL, p))  # ...de a gyorsítótár-kulcs nélküle készül
        self.assertIsNone(self.cache.get(sp.FORRAS_ID, sp.ALAP_URL, {**p, "api_key": KULCS}))


class KeretTest(Case):
    def test_231st_request_never_goes_out_not_even_after_restart(self):
        net = Net()
        k, kvota = self.kliens(net)
        for i in range(230):
            self.kiad(k, i)
        self.assertEqual(len(net.requests), 230)
        self.assertEqual(kvota.remaining(), 0)
        with self.assertRaises(ft.QuotaExceeded):
            self.kiad(k, 231)
        self.assertEqual(len(net.requests), 230)
        # újraindítás: új objektumok, ugyanaz a számlálófájl, üres gyorsítótár
        net2 = Net()
        k2, kvota2 = self.kliens(net2, cache=cc.Cache(":memory:", clock=self.ora))
        self.assertEqual(kvota2.used(), 230)
        with self.assertRaises(ft.QuotaExceeded):
            self.kiad(k2, 232)
        self.assertEqual(net2.requests, [])

    def test_counter_restarts_in_a_new_month(self):
        net = Net()
        k, kvota = self.kliens(net)
        for i in range(230):
            self.kiad(k, i)
        with self.assertRaises(ft.QuotaExceeded):
            self.kiad(k, 300)
        self.ora.now = datetime(2027, 1, 1, 0, 5, tzinfo=timezone.utc)  # hónapváltás
        self.assertEqual((kvota.used(), kvota.remaining()), (0, 230))
        self.kiad(k, 301)
        self.assertEqual(len(net.requests), 231)
        self.assertEqual(kvota.used(), 1)

    def test_cache_hit_costs_no_budget_and_exhausted_budget_serves_stale(self):
        net = Net()
        k, kvota = self.kliens(net)
        a1, regi1 = self.kiad(k, 1)
        a2, regi2 = self.kiad(k, 1)
        self.assertEqual((len(net.requests), kvota.used(), regi1, regi2), (1, 1, False, False))
        self.assertEqual(a1, a2)
        # a keret elfogyott, a gyorsítótár lejárt: a régi adat szolgál, a régi lekérés idejével
        self.ora.now += timedelta(days=2)
        kvota.halt("teszt")
        a3, regi3 = self.kiad(k, 1)
        self.assertTrue(regi3)
        self.assertEqual(a3[0].lekerve, "2026-12-23T10:00:00Z")
        self.assertEqual(len(net.requests), 1)

    def test_corrupt_counter_file_means_exhausted(self):
        (self.d / "havi.json").write_text("nem json")
        net = Net()
        k, _ = self.kliens(net)
        with self.assertRaises(ft.QuotaExceeded):
            self.kiad(k, 1)
        self.assertEqual(net.requests, [])

    def test_weekly_deals_cap_of_three(self):
        net = Net()
        k, kvota = self.kliens(net)
        heti = sp.heti_deals_szamlalo(self.d / "heti.json", ora=self.ora)
        for i in range(3):
            k.deals(date(2027, 1, 1) + timedelta(days=i), date(2027, 3, 1), heti_keret=heti)
        with self.assertRaises(ft.QuotaExceeded):
            k.deals(date(2027, 1, 10), date(2027, 3, 1), heti_keret=heti)
        self.assertEqual(len(net.requests), 3)
        # gyorsítótárból a negyedik is megy, és nem terheli a heti keretet
        k.deals(date(2027, 1, 1), date(2027, 3, 1), heti_keret=heti)
        self.assertEqual(len(net.requests), 3)
        self.ora.now += timedelta(days=7)  # új hét
        k.deals(date(2027, 1, 10), date(2027, 3, 1), heti_keret=heti)
        self.assertEqual(len(net.requests), 4)

    def test_403_halts_the_rest_of_the_month(self):
        net = Net(403)
        k, kvota = self.kliens(net)
        with self.assertRaises(ft.QuotaExceeded):
            self.kiad(k, 1)
        with self.assertRaises(ft.QuotaExceeded):
            self.kiad(k, 2)
        self.assertEqual(len(net.requests), 1)

    def test_no_personal_data_in_requests(self):
        net = Net()
        k, _ = self.kliens(net)
        k.deals(date(2027, 1, 1), date(2027, 3, 1), ejszaka=(2, 5), legitarsasag="W4")
        k.jaratok("GDN", date(2027, 1, 15), date(2027, 1, 17))
        k.szallas("Gdańsk", date(2027, 1, 15), date(2027, 1, 17), GDN_KOZEP)
        engedett = {"engine", "departure_id", "arrival_id", "currency", "hl", "outbound_date", "return_date", "trip_length",
                    "include_airlines", "type", "adults", "q", "gl", "check_in_date", "check_out_date", "api_key"}
        for r in net.requests:
            self.assertEqual(urlsplit(r.url).hostname, "serpapi.com")
            self.assertTrue(set(dict(parse_qsl(urlsplit(r.url).query))) <= engedett)
            self.assertEqual(set(r.headers), {"User-Agent", "Accept-Encoding"})


class UtvonalTest(Case):
    def test_end_to_end_from_samples_without_network(self):
        def tilos(*a, **kw):
            raise AssertionError("valódi hálózati hívás")
        with mock.patch.object(socket.socket, "connect", tilos), mock.patch("socket.create_connection", tilos):
            net = Net()
            k, _ = self.kliens(net)
            sz, regi = k.szallas("Gdańsk", date(2027, 1, 15), date(2027, 1, 17), GDN_KOZEP)
            self.assertEqual(next(s for s in sz if s.nev == "Hotel Hanza").fizetendo, 43035)
            v, _ = k.jaratok("GDN", date(2027, 1, 15), date(2027, 1, 17))
            self.assertEqual(v.arsav.szint, "low")

    def test_deals_go_into_the_offer_store_and_merge_with_ryanair(self):
        net = Net()
        k, _ = self.kliens(net)
        deals, _ = k.deals(date(2027, 1, 1), date(2027, 3, 1))
        t = Tarolo(":memory:")
        szam = t.ajanlat_ment(sp.AJANLAT_FORRAS, sp.HONNAN, deals)
        self.assertEqual(szam["uj"], 10)
        csonka = json.loads((ROOT / "tests/fixtures/ryanair/csonka-jan.json").read_text(encoding="utf-8"))
        t.ajanlat_ment(ry.FORRAS_ID, ry.HONNAN, ry.ertelmez(csonka, "2026-12-22T10:00:00Z"))
        mind = t.ajanlatok()
        gdn_nyers = [a for a in mind if a.cel == "GDN"]
        self.assertEqual(len(gdn_nyers), 2)  # két forrás, két sor a tárban
        gdn = [a for a in pontozas.egyesit(mind) if a.cel == "GDN"]
        self.assertEqual(len(gdn), 1)  # a heti ajánlóban egyszer
        self.assertEqual((gdn[0].ar, gdn[0].oi, gdn[0].van_ora), (10940, "2027-01-15T10:35", True))  # olcsóbb ár, pontos óra



class ParameterTest(unittest.TestCase):
    """A kérések pontosan azok, amelyekkel 2026-12-23-án élőben mértünk (más nevekkel a szolgáltatás mást vagy semmit ad)."""

    def test_deals_window_and_length_are_ranges(self):
        p = sp.deals_parameterek(date(2027, 1, 8), date(2027, 3, 16), ejszaka=(2, 4), legitarsasag="W4")
        self.assertEqual(p, {"engine": "google_flights_deals", "departure_id": "BUD", "currency": "HUF", "gl": "hu", "hl": "hu",
                             "outbound_date": "2027-01-08,2027-03-16", "trip_length": "2,4", "include_airlines": "W4"})

    def test_booking_and_flights(self):
        p = sp.szallas_parameterek("Gdańsk", date(2027, 1, 15), date(2027, 1, 17), 2)
        self.assertEqual(p, {"engine": "booking", "q": "Gdańsk", "check_in_date": "2027-01-15", "check_out_date": "2027-01-17",
                             "adults": 2, "currency": "HUF"})
        p = sp.jarat_parameterek("gdn", date(2027, 1, 15), date(2027, 1, 17), 1)
        self.assertEqual((p["departure_id"], p["arrival_id"], p["outbound_date"], p["return_date"], p["adults"]),
                         ("BUD", "GDN", "2027-01-15", "2027-01-17", 1))


if __name__ == "__main__":
    unittest.main()
