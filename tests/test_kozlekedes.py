"""Közlekedés (Transitous) tesztek: legkorábbi érkezés, helyi idő, gyaloglás, visszaesés becslésre (hálózat nélkül)."""
import copy
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from home_common import cache as cc, fetch as ft  # noqa: E402
from utazas_tervezo import napiterv  # noqa: E402
from utazas_tervezo.forras import kozlekedes as k  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
VARSO = ZoneInfo("Europe/Warsaw")
NAP = date(2027, 1, 16)
VALASZ = json.loads((FIX / "transitous-ovaros-oliwa.json").read_text(encoding="utf-8"))
KERO = datetime(2027, 1, 16, 14, 0, tzinfo=VARSO)


def it(start, end, mode="BUS", nev="171", route_type=700, tz="Europe/Warsaw"):
    """Egyszerű, egy járműves útvonal (UTC idők)."""
    s, e = datetime.fromisoformat(start.replace("Z", "+00:00")), datetime.fromisoformat(end.replace("Z", "+00:00"))
    return {"startTime": start, "endTime": end, "duration": int((e - s).total_seconds()),
            "legs": [{"mode": mode, "routeShortName": nev, "routeType": route_type, "from": {"tz": tz}}]}


def seta(start, end):
    s, e = datetime.fromisoformat(start.replace("Z", "+00:00")), datetime.fromisoformat(end.replace("Z", "+00:00"))
    return {"startTime": start, "endTime": end, "duration": int((e - s).total_seconds()), "legs": [{"mode": "WALK", "from": {"tz": "Europe/Warsaw"}}]}


class ErtelmezesTest(unittest.TestCase):
    def test_egy_oran_belul_a_legrovidebb_nem_az_elso_elem(self):
        v = {"direct": [], "itineraries": [it("2027-01-16T13:00:00Z", "2027-01-16T15:00:00Z", nev="A1"),
                                           it("2027-01-16T13:30:00Z", "2027-01-16T14:20:00Z", nev="B2"),
                                           it("2027-01-16T14:30:00Z", "2027-01-16T14:50:00Z", nev="C3")]}  # C3: 90 perc múlva indul
        ut = k.legjobb_ut(v, KERO)
        self.assertIn("B2", ut.leiras)
        self.assertEqual((ut.perc, ut.indulas_hhmm), (50, "14:30"))  # a várakozás nem számít bele

    def test_ha_egy_oran_belul_semmi_a_varakozas_is_szamit(self):
        v = {"direct": [], "itineraries": [it("2027-01-16T16:00:00Z", "2027-01-16T16:20:00Z", nev="K9"),
                                           it("2027-01-16T15:00:00Z", "2027-01-16T15:40:00Z", nev="E1")]}
        ut = k.legjobb_ut(v, KERO)
        self.assertIn("E1", ut.leiras)  # a legkorábbi érkezés
        self.assertEqual(ut.perc, 160)  # 14:00 -> 16:40 helyi

    def test_fixture_perc_leiras_sorrendtol_fuggetlenul(self):
        a = k.legjobb_ut(VALASZ, KERO)
        forditott = copy.deepcopy(VALASZ)
        forditott["itineraries"].reverse()
        self.assertEqual(a, k.legjobb_ut(forditott, KERO))
        self.assertTrue(44 <= a.perc <= 48, a)  # nem a 115 perces kerülő
        self.assertIn("vonat", a.leiras)

    def test_helyi_ido_nyaron_es_valtaskor(self):
        nyar = k.legjobb_ut({"itineraries": [it("2027-07-16T13:27:00Z", "2027-07-16T14:00:00Z")]})
        self.assertEqual(nyar.indulas_hhmm, "15:27")  # CEST
        tel = k.legjobb_ut({"itineraries": [it("2027-01-16T13:27:00Z", "2027-01-16T14:00:00Z")]})
        self.assertEqual(tel.indulas_hhmm, "14:27")  # CET
        # 2027-03-28: az átállás 01:00Z-kor
        elotte = k.legjobb_ut({"itineraries": [it("2027-03-28T00:30:00Z", "2027-03-28T00:50:00Z")]})
        utana = k.legjobb_ut({"itineraries": [it("2027-03-28T01:30:00Z", "2027-03-28T01:50:00Z")]})
        self.assertEqual((elotte.indulas_hhmm, utana.indulas_hhmm), ("01:30", "03:30"))

    def test_gyaloglas_ha_gyorsabb_vagy_25_percnel_rovidebb(self):
        gyors_busz = it("2027-01-16T13:00:00Z", "2027-01-16T13:10:00Z")  # 10 perc, a séta mindig lassabb
        for direkt, gyalog in ((20, True), (24, True), (25, False), (40, False)):  # 25 perc alatt a séta akkor is jó
            v = {"direct": [seta("2027-01-16T13:00:00Z", f"2027-01-16T13:{direkt:02d}:00Z")], "itineraries": [gyors_busz]}
            self.assertEqual(k.legjobb_ut(v, KERO).gyalog, gyalog, direkt)
        lassu_busz = it("2027-01-16T13:00:00Z", "2027-01-16T13:30:00Z")
        for direkt, gyalog in ((29, True), (30, True), (31, False)):  # ha gyorsabb vagy egyenlő, a séta
            v = {"direct": [seta("2027-01-16T13:00:00Z", f"2027-01-16T13:{direkt:02d}:00Z")], "itineraries": [lassu_busz]}
            self.assertEqual(k.legjobb_ut(v, KERO).gyalog, gyalog, direkt)
        gyorsabb = {"direct": [seta("2027-01-16T13:00:00Z", "2027-01-16T13:28:00Z")],
                    "itineraries": [it("2027-01-16T13:00:00Z", "2027-01-16T13:35:00Z")]}
        self.assertTrue(k.legjobb_ut(gyorsabb, KERO).gyalog)
        self.assertEqual(k.legjobb_ut(gyorsabb, KERO).leiras, "gyalog 28 perc")
        self.assertFalse(k.legjobb_ut({"direct": [seta("2027-01-16T13:00:00Z", "2027-01-16T13:50:00Z")],
                                       "itineraries": [it("2027-01-16T13:00:00Z", "2027-01-16T13:35:00Z")]}, KERO).gyalog)

    def test_ures_valasz(self):
        for v in ({}, {"itineraries": [], "direct": []}, {"itineraries": [{"legs": []}]}):
            self.assertIsNone(k.legjobb_ut(v, KERO))


class FelhoTest(unittest.TestCase):
    A = napiterv.Hely("A", 30, 3, "kulter", 54.349, 18.653)
    B = napiterv.Hely("B", 30, 3, "kulter", 54.411, 18.5587)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.keresek = []
        self.statusz = 200
        self.torzs = VALASZ
        env = mock.patch.dict(os.environ, {"UTAZAS_ELERHETOSEG": "teszt@example.org"})
        env.start()
        self.addCleanup(env.stop)

    def net(self, req):
        self.keresek.append(req)
        if self.statusz != 200:
            return ft.RawResponse(self.statusz, {}, b"")
        return ft.RawResponse(200, {"content-type": "application/json"}, json.dumps(self.torzs).encode())

    def kozl(self, *, limit=None, ugynok=True):
        src = k.forras(Path(self.tmp.name) / "szamlalo.json")
        if limit is not None:
            src = ft.Source(k.FORRAS_ID, k.ALAP_URL, quota=ft.DailyCounter(Path(self.tmp.name) / "kvota.json", limit))
        f = ft.Fetcher(k.ugynok() or "teszt/1.0", {k.FORRAS_ID: src}, transport=self.net, sleep=lambda s: None, min_interval_s=0)
        return k.Kozlekedes(cc.CachedFetcher(f, cc.Cache(":memory:")))

    def test_adapter_sikeres_es_a_kerelem_tartalma(self):
        kozl = self.kozl()
        perc, leiras = kozl.utido_fuggveny(NAP, 14 * 60 + 20)(self.A, self.B)
        self.assertTrue(44 <= perc <= 48 and "becslés" not in leiras and "vonat" in leiras, (perc, leiras))
        r = self.keresek[0]
        q = dict(parse_qsl(urlsplit(r.url).query))
        self.assertEqual(set(q), {"fromPlace", "toPlace", "time", "arriveBy", "maxPreTransitTime", "maxPostTransitTime"})
        self.assertEqual((q["fromPlace"], q["toPlace"], q["time"]), ("54.3490,18.6530", "54.4110,18.5587", "2027-01-16T13:00:00Z"))
        self.assertEqual((q["maxPreTransitTime"], q["maxPostTransitTime"]), ("1800", "1800"))
        self.assertIn("teszt@example.org", r.headers.get("User-Agent", r.headers.get("user-agent", "")))
        row = kozl.fetcher.cache.conn.execute("SELECT ttl_s FROM cache").fetchone()
        self.assertEqual(row[0], 7 * 86400)
        kozl.utido_fuggveny(NAP, 14 * 60 + 40)(self.A, self.B)  # ugyanaz az óra: gyorsítótár
        self.assertEqual(len(self.keresek), 1)

    def test_keptelen_hosszu_ut_helyett_becsles(self):
        self.torzs = {"direct": [], "itineraries": [it("2027-01-18T05:00:00Z", "2027-01-18T06:00:00Z")]}  # két nappal később
        perc, leiras = self.kozl().utido_fuggveny(NAP, 14 * 60)(self.A, self.B)
        self.assertLess(perc, 90)
        self.assertIn("becslés", leiras)

    def test_kiindulo_nelkul_nulla(self):
        self.assertEqual(self.kozl().utido_fuggveny(NAP, 600)(None, self.B), (0, ""))
        self.assertEqual(self.keresek, [])

    def test_becsles_hiba_ures_valasz_koordinata_hiany(self):
        becsles = napiterv.gyalog_utido(self.A, self.B)[0]
        for nev, beallit in (("500", lambda: setattr(self, "statusz", 500)), ("403", lambda: setattr(self, "statusz", 403)),
                             ("üres", lambda: setattr(self, "torzs", {"itineraries": [], "direct": []})),
                             ("hibás json", lambda: setattr(self, "torzs", [1, 2]))):
            with self.subTest(nev):
                self.statusz, self.torzs = 200, VALASZ
                beallit()
                perc, leiras = self.kozl().utido_fuggveny(NAP, 600)(self.A, self.B)
                self.assertEqual(perc, becsles)
                self.assertIn("becslés", leiras)
        self.statusz, self.torzs = 200, VALASZ
        nokoord = napiterv.Hely("X", 30, 3, "kulter")
        perc, leiras = self.kozl().utido_fuggveny(NAP, 600)(self.A, nokoord)
        self.assertEqual(perc, 10)
        self.assertIn("becslés", leiras)

    def test_elfogyott_keret_becsles(self):
        kozl = self.kozl(limit=1)
        ad = kozl.utido_fuggveny(NAP, 14 * 60)
        self.assertNotIn("becslés", ad(self.A, self.B)[1])
        c = napiterv.Hely("C", 30, 3, "kulter", 54.40, 18.56)
        perc, leiras = ad(self.A, c)  # másik pár: nincs a gyorsítótárban, a keret elfogyott
        self.assertIn("becslés", leiras)
        self.assertEqual(len(self.keresek), 1)

    def test_hianyzo_elerhetoseg_kikapcsolt_nincs_halozat(self):
        with mock.patch.dict(os.environ, {"UTAZAS_ELERHETOSEG": ""}):
            self.assertIsNone(k.ugynok())
            self.assertFalse(k.forras().enabled)
            kozl = self.kozl()
            self.assertFalse(kozl.aktiv)
            perc, leiras = kozl.utido_fuggveny(NAP, 600)(self.A, self.B)
        self.assertIn("becslés", leiras)
        self.assertEqual(self.keresek, [])

    def test_halozat_nelkul_nincs_fetcher(self):
        perc, leiras = k.Kozlekedes(None).utido_fuggveny(NAP, 600)(self.A, self.B)
        self.assertIn("becslés", leiras)

    def test_a_napi_tervezo_hasznalja(self):
        ad = self.kozl().utido_fuggveny(NAP, 14 * 60)  # a minta délutáni indulásokat tartalmaz
        helyek = [napiterv.Hely("A", 45, 4, "kulter", 54.349, 18.653), napiterv.Hely("B", 45, 5, "kulter", 54.411, 18.5587)]
        terv = napiterv.tervez(helyek, [napiterv.Nap(NAP)], utido=ad)
        elemek = terv.napok[0].elemek
        self.assertEqual(len(elemek), 2)
        self.assertTrue(any("vonat" in e.odaut for e in elemek))


if __name__ == "__main__":
    unittest.main()
