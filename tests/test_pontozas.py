import json
import sys
import unittest
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from utazas_tervezo import linkek, pontozas as pz  # noqa: E402
from utazas_tervezo.forras import idojaras, ryanair as ry  # noqa: E402

TELJES = json.loads((ROOT / "tests/fixtures/ryanair/teljes-dec.json").read_text(encoding="utf-8"))
CSONKA = json.loads((ROOT / "tests/fixtures/ryanair/csonka-jan.json").read_text(encoding="utf-8"))
MA = date(2026, 12, 22)


def aj(cel="XXX", oi="2027-01-15T10:35", oe="2027-01-15T12:15", vi="2027-01-17T11:55", ve="2027-01-17T13:35", ar=10000):
    return ry.Ajanlat(cel, cel, "pl", oi, oe, vi, ve, ar, "HUF", ("FR1", "FR2"), "2026-12-22T10:00:00Z")


class HasznosTest(unittest.TestCase):
    def test_gdansk_example(self):
        # érkezés 12:15 -> 13:15-től; hazaindulás 11:55 -> 09:55-ig; 8.75 + 14 + 1.9167
        self.assertAlmostEqual(pz.hasznos_ora("2027-01-15T12:15", "2027-01-17T11:55"), 24.6667, places=3)

    def test_night_arrival_and_early_departure_count_nothing(self):
        self.assertEqual(pz.hasznos_ora("2027-01-15T22:30", "2027-01-16T10:00"), 0.0)  # 8-ig nincs, 08:00-ig kell
        self.assertEqual(pz.hasznos_ora("2027-01-15T06:00", "2027-01-15T20:00"), 10.0)  # 08:00-18:00
        self.assertEqual(pz.hasznos_ora("2027-01-15T12:00", "2027-01-15T13:00"), 0.0)  # negatív tartomány

    def test_window_clipped_at_22(self):
        self.assertEqual(pz.hasznos_ora("2027-01-15T20:00", "2027-01-16T09:00"), 1.0 + 0.0 + 0.0)  # 21-22, majd 08-07

    def test_whole_days(self):
        self.assertEqual(pz.hasznos_ora("2027-01-15T00:00", "2027-01-18T00:00"), 42.0)  # 15., 16., 17.: napi 14 óra


class SorrendTest(unittest.TestCase):
    def test_missing_price_is_not_ranked(self):
        self.assertIsNone(pz.ertekel(aj(ar=None)))
        self.assertEqual(pz.jelolt([aj(ar=None)], MA), [])

    def test_ordering_by_ft_per_hour_and_tiebreak(self):
        olcso_rovid = aj("AAA", ar=5000, oi="2027-01-15T10:35", oe="2027-01-15T12:15", vi="2027-01-16T21:00", ve="2027-01-16T23:00")
        draga_hosszu = aj("BBB", ar=12000)
        e = pz.jelolt([draga_hosszu, olcso_rovid], MA)
        self.assertEqual([x.ajanlat.cel for x in e], [x.ajanlat.cel for x in sorted(e, key=lambda x: x.ft_ora)])
        a, b = aj("AAA"), aj("BBB")
        self.assertEqual([x.ajanlat.cel for x in pz.jelolt([b, a], MA)], ["AAA", "BBB"])  # egyenlő: cél szerint

    def test_window_14_to_84_days_and_min_14_hours(self):
        self.assertEqual(pz.jelolt([aj(oi="2027-01-04T10:00", oe="2027-01-04T12:00", vi="2027-01-07T11:00", ve="2027-01-07T13:00")], MA), [])  # 13 nap
        self.assertEqual(len(pz.jelolt([aj(oi="2027-01-05T10:00", oe="2027-01-05T12:00", vi="2027-01-08T11:00", ve="2027-01-08T13:00")], MA)), 1)  # 14 nap
        self.assertEqual(len(pz.jelolt([aj(oi="2027-03-16T10:00", oe="2027-03-16T12:00", vi="2027-03-19T11:00", ve="2027-03-19T13:00")], MA)), 1)  # 84 nap
        self.assertEqual(pz.jelolt([aj(oi="2027-03-17T10:00", oe="2027-03-17T12:00", vi="2027-03-20T11:00", ve="2027-03-20T13:00")], MA), [])  # 85
        rovid = aj(oi="2027-01-15T10:00", oe="2027-01-15T12:00", vi="2027-01-16T12:00", ve="2027-01-16T14:00")  # 11 h
        self.assertLess(pz.hasznos_ora(rovid.oe, rovid.vi), 14)
        self.assertEqual(pz.jelolt([rovid], MA), [])


class HetiHaromTest(unittest.TestCase):
    def fok(self, cel, honap):
        return {"AAA": 20.0, "BBB": 5.0, "CCC": 18.0}.get(cel)

    def test_three_groups_three_cities(self):
        # 2027-01-15 péntek, 2027-01-17 vasárnap -> hétvégi; 2027-01-20 szerda + 5 éj -> hosszabb
        het = aj("BBB", ar=9000)  # hétvégi, hideg
        hosszu = aj("CCC", oi="2027-01-20T08:00", oe="2027-01-20T10:00", vi="2027-01-25T20:00", ve="2027-01-25T22:00", ar=20000)
        meleg = aj("AAA", oi="2027-01-21T08:00", oe="2027-01-21T10:00", vi="2027-01-23T20:00", ve="2027-01-23T22:00", ar=18000)
        h = pz.heti_harom([het, hosszu, meleg], MA, self.fok)
        self.assertEqual([(j.csoport, j.ut.ajanlat.cel) for j in h],
                         [("hetvege", "BBB"), ("hosszabb", "CCC"), ("meleg", "AAA")])

    def test_cities_are_distinct(self):
        # AAA lenne a legjobb hétvégi és a legjobb meleg is: a meleg a következőt kapja
        a_het = aj("AAA", ar=5000)
        c_meleg = aj("CCC", oi="2027-01-21T08:00", oe="2027-01-21T10:00", vi="2027-01-23T20:00", ve="2027-01-23T22:00", ar=9000)
        h = pz.heti_harom([a_het, c_meleg], MA, self.fok)
        self.assertEqual([(j.csoport, j.ut.ajanlat.cel) for j in h], [("hetvege", "AAA"), ("meleg", "CCC")])

    def test_empty_group_dropped_and_no_temp_means_no_warm(self):
        h = pz.heti_harom([aj("ZZZ")], MA, self.fok)  # ZZZ-nek nincs hőmérséklet -> nem meleg
        self.assertEqual([j.csoport for j in h], ["hetvege"])
        self.assertEqual(pz.heti_harom([], MA), [])

    def test_weekend_rules(self):
        szo_hetfo = aj("BBB", oi="2027-01-16T10:00", oe="2027-01-16T12:00", vi="2027-01-18T20:00", ve="2027-01-18T22:00")  # szo -> hétfő
        csut_vas = aj("BBB", oi="2027-01-14T10:00", oe="2027-01-14T12:00", vi="2027-01-17T20:00", ve="2027-01-17T22:00")  # csütörtök
        negy_ej = aj("BBB", oi="2027-01-15T10:00", oe="2027-01-15T12:00", vi="2027-01-19T20:00", ve="2027-01-19T22:00")  # 4 éj, kedd
        self.assertEqual([j.csoport for j in pz.heti_harom([szo_hetfo], MA)], ["hetvege"])
        self.assertEqual(pz.heti_harom([csut_vas], MA), [])
        self.assertEqual([j.csoport for j in pz.heti_harom([negy_ej], MA)], ["hosszabb"])

    def test_on_real_fixture(self):
        aj_ = ry.ertelmez(TELJES, "2026-12-22T10:00:00Z") + ry.ertelmez(CSONKA, "2026-12-22T10:00:00Z")
        h = pz.heti_harom(aj_, MA, lambda c, m: 16.0 if c == "ALC" else 3.0)
        self.assertGreaterEqual(len(h), 2)
        self.assertEqual(len({j.ut.ajanlat.cel for j in h}), len(h))
        for j in h:
            self.assertGreaterEqual(j.ut.ora, 14)


class IdojarasTest(unittest.TestCase):
    def test_monthly_mean_skips_nulls_and_none_without_data(self):
        adat = {"daily": {"time": ["2024-01-01", "2024-01-02", "2025-01-01", "2025-02-03"],
                          "temperature_2m_max": [2.0, None, 4.0, 10.55]}}
        h = idojaras.havi_atlag(adat)
        self.assertEqual((h[1], h[2], h[7]), (3.0, 10.6, None))
        self.assertEqual(idojaras.havi_atlag({}), {m: None for m in range(1, 13)})

    def test_range_last_three_years_stable_in_month(self):
        self.assertEqual(idojaras.tartomany(date(2026, 12, 22)), (date(2023, 12, 1), date(2026, 11, 30)))
        self.assertEqual(idojaras.tartomany(date(2026, 12, 1)), idojaras.tartomany(date(2026, 12, 31)))

    def test_fetch_uses_180_day_cache_and_only_coordinates(self):
        from home_common import cache as cc, fetch as ft
        keresek = []

        def net(req):
            keresek.append(req.url)
            return ft.RawResponse(200, {}, json.dumps({"daily": {"time": ["2025-03-01"], "temperature_2m_max": [12.0]}}).encode())
        f = ft.Fetcher("teszt/1.0", {idojaras.FORRAS_ID: idojaras.forras()}, transport=net, min_interval_s=0)
        cf = cc.CachedFetcher(f, cc.Cache(":memory:"))
        self.assertEqual(idojaras.lekerdez(cf, 54.3521, 18.6464, MA)[3], 12.0)
        idojaras.lekerdez(cf, 54.3521, 18.6464, MA)
        self.assertEqual(len(keresek), 1)
        q = dict(parse_qsl(urlsplit(keresek[0]).query))
        self.assertEqual((q["latitude"], q["longitude"]), ("54.35", "18.65"))
        row = cf.cache.conn.execute("SELECT ttl_s FROM cache").fetchone()
        self.assertEqual(row[0], 180 * 86400)


class LinkTest(unittest.TestCase):
    def test_links_filled(self):
        l = linkek.mind("GDN", "Gdańsk", "2027-01-15T10:35", "2027-01-17T13:35", 2)
        q = dict(parse_qsl(urlsplit(l["ryanair"]).query))
        self.assertEqual((q["dateOut"], q["dateIn"], q["adults"], q["originIata"], q["destinationIata"]),
                         ("2027-01-15", "2027-01-17", "2", "BUD", "GDN"))
        self.assertIn("GDN", dict(parse_qsl(urlsplit(l["google_flights"]).query))["q"])
        b = dict(parse_qsl(urlsplit(l["booking"]).query))
        self.assertEqual((b["ss"], b["checkin"], b["checkout"], b["group_adults"]), ("Gdańsk", "2027-01-15", "2027-01-17", "2"))
        self.assertTrue(l["airbnb"].startswith("https://www.airbnb.com/s/Gda%C5%84sk/homes?"))
        self.assertIn("adults=2", l["airbnb"])
        for u in l.values():
            self.assertTrue(u.startswith("https://"))


if __name__ == "__main__":
    unittest.main()
