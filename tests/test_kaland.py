"""3.6: kaland: egyirányú árak gyűjtése kerettel, láncépítés, kiadási napló, reggeli kártya. Kitalált árak."""
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_seged as s  # noqa: E402
from test_app_api import Case  # noqa: E402
from utazas_tervezo import kaland  # noqa: E402
from utazas_tervezo.forras import ryanair as ry  # noqa: E402

PONT = {"BUD": (47.50, 19.04), "PRG": (50.08, 14.43), "EIN": (51.44, 5.47), "RTM": (51.92, 4.48), "TLL": (59.44, 24.75),
        "OTP": (44.43, 26.10), "BTS": (48.15, 17.11)}


def sor(honnan, hova, nap, ar, lekerve="2026-12-23T10:00:00Z"):
    return {"honnan": honnan, "hova": hova, "nap": nap, "indul": nap + "T07:00", "erkezik": nap + "T09:00", "ar": ar, "penznem": "HUF",
            "jarat": "FR1", "lekerve": lekerve}


LANC = [sor("BUD", "PRG", "2027-03-01", 6000), sor("PRG", "EIN", "2027-03-03", 7000), sor("RTM", "TLL", "2027-03-06", 8000),
        sor("TLL", "OTP", "2027-03-09", 9000), sor("OTP", "BUD", "2027-03-11", 5000)]


class KeresesTest(unittest.TestCase):
    def keres(self, sorok, **b):
        return kaland.keres(sorok, PONT.get, date(2027, 2, 1), beallitas=b)

    def test_lanc_foldi_atszallassal(self):
        lancok = self.keres(LANC)
        jo = next(l for l in lancok if len(l["varosok"]) == 4)
        self.assertEqual(jo["varosok"], ["PRG", "EIN", "TLL", "OTP"])
        self.assertEqual((jo["ejek"], jo["ar"], jo["atszallas"]), ([2, 3, 3, 2], 35000, [None, None, "RTM", None, None]))

    def test_plafon_ejszaka_es_kozeli_varos(self):
        self.assertEqual(self.keres(LANC, max_ar=30000), [])
        self.assertEqual(self.keres(LANC, max_ej=2), [])
        kozel = [sor("BUD", "EIN", "2027-03-01", 1), sor("EIN", "RTM", "2027-03-03", 1), sor("RTM", "PRG", "2027-03-05", 1),
                 sor("PRG", "BUD", "2027-03-07", 1)]
        self.assertFalse(self.keres(kozel))  # Eindhoven és Rotterdam egy környék: nem két megálló

    def test_visszafordulas_kimarad(self):
        cikcakk = [sor("BUD", "EIN", "2027-03-01", 1), sor("EIN", "OTP", "2027-03-03", 1), sor("OTP", "PRG", "2027-03-05", 1),
                   sor("PRG", "TLL", "2027-03-07", 1), sor("TLL", "BUD", "2027-03-09", 1)]
        self.assertFalse([l for l in self.keres(cikcakk) if len(l["varosok"]) == 4])


class GyujtesTest(unittest.TestCase):
    def test_ertelmez(self):
        adat = {"fares": [{"outbound": {"departureAirport": {"iataCode": "BUD"}, "arrivalAirport": {"iataCode": "PRG"},
                                        "departureDate": "2027-03-01T07:00:00", "arrivalDate": "2027-03-01T08:15:00",
                                        "price": {"value": 5990.4, "currencyCode": "HUF"}, "flightNumber": "FR1"}},
                          {"outbound": {"departureAirport": {"iataCode": "BUD"}, "arrivalAirport": {"iataCode": "TLL"},
                                        "departureDate": "2027-03-01T07:00:00", "price": {"value": 20, "currencyCode": "EUR"}}}]}
        (e,), = [ry.egyiranyu_ertelmez(adat, "T")]
        self.assertEqual((e["hova"], e["ar"], e["indul"]), ("PRG", 5990, "2027-03-01T07:00"))

    def test_keret_es_forgatas(self):
        kerelmek = []

        class Halo:
            def get(self, url, forras, p, ttl_s=None):
                kerelmek.append((p["departureAirportIataCode"], p["outboundDepartureDateFrom"]))
                return type("R", (), {"json": lambda self: {"fares": []}, "fetched_at": "T", "stale": False})()

        with tempfile.TemporaryDirectory() as d:
            for _ in range(2):
                ry.egyiranyu_gyujt(Halo(), Path(d) / "m.json", None, repterek=["PRG", "TLL", "OTP"], ma=date(2027, 1, 1))
        self.assertEqual(len(kerelmek), 2 * ry.EGYIRANYU_NAPI)
        self.assertEqual([r for r, _ in kerelmek[:5]], ["BUD", "PRG", "TLL", "OTP", "BUD"])
        self.assertEqual(len(set(kerelmek)), len(kerelmek))  # nem kérdez kétszer ugyanarra


class ApiTest(Case):
    def setUp(self):
        super().setUp()
        self.sz.env["UTAZAS_KALAND_KARTYA"] = str(self.sz.adatk / "kaland-kartya.json")
        self.sz.tarolo.egyiranyu_ment("ryanair", LANC + [sor("BUD", "OTP", "2027-03-02", 4000), sor("OTP", "PRG", "2027-03-04", 6000),
                                                         sor("PRG", "TLL", "2027-03-07", 6000), sor("TLL", "BUD", "2027-03-09", 6000)])

    def test_ajanlat_mas_es_kerem(self):
        a = self.j(self.get("/api/kaland"))["ajanlat"]
        self.assertTrue(a["cim"].startswith("Budapest → "))
        self.assertIn("legalább egy éjszaka", a["kockazat"])
        self.assertEqual(self.j(self.get("/api/kaland"))["ajanlat"]["id"], a["id"])  # ugyanaz marad, amíg nem döntesz
        b = self.j(self.post("/api/kaland/mas", {"id": a["id"]}))["ajanlat"]
        self.assertNotEqual(b["cim"], a["cim"])
        self.assertEqual(self.post("/api/kaland/mas", {"id": a["id"]}).status, 404)
        u = self.j(self.post("/api/kaland/kerem", {"id": b["id"]}))
        self.assertTrue(u["korut"])
        self.assertEqual([x["ar"] for x in u["szakaszok"]], [x["ar"] for x in b["labak"]])
        self.assertIsNone(next((r for r in self.sz.tarolo.kaland_lista() if r["allapot"] == "uj"), None))

    def test_beallitas(self):
        self.assertEqual(self.post("/api/kaland/beallitas", {"min_ej": 4, "max_ej": 2}).status, 400)
        r = self.j(self.post("/api/kaland/beallitas", {"max_ar": 10000}))
        self.assertIsNone(r["ajanlat"])
        self.assertIn("keretben", r["uzenet"])

    def test_kartya_ketheti_es_surgos(self):
        fajl = self.sz.adatk / "kartya" / "kaland-kartya.json"
        self.sz.env["UTAZAS_KALAND_KARTYA"] = str(fajl)
        k = self.sz.kaland_kartya()["kaland"]
        self.assertTrue(k and k["ar"] > 0)
        d = json.loads(fajl.read_text(encoding="utf-8"))
        self.assertEqual(sorted(d), ["allomasok", "ar_ft", "cim", "link"])
        self.assertEqual((d["ar_ft"], d["cim"]), (k["ar"], k["cim"]))
        self.assertTrue(d["allomasok"] and d["link"].startswith("https://"))
        self.assertIsNone(self.sz.kaland_kartya()["kaland"])  # ugyanazon a napon nem
        self.sz.ora.now += timedelta(days=8)
        self.assertIsNone(self.sz.kaland_kartya()["kaland"])  # egy hét múlva csak akkor, ha sokkal olcsóbb
        self.sz.ora.now += timedelta(days=7)
        self.assertIsNotNone(self.sz.kaland_kartya()["kaland"])


if __name__ == "__main__":
    unittest.main()
