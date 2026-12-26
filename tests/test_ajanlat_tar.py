"""Ajánlat-tár tesztek: migráció adatvesztés nélkül, upsert, árelőzmény, szűrés, és a másnapi eltolt ablak."""
import sqlite3
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from home_common import cache as cc, fetch as ft  # noqa: E402
from utazas_tervezo import tarolo as tarolo_modul  # noqa: E402
from utazas_tervezo.forras import ryanair as ry  # noqa: E402
from utazas_tervezo.forras.ryanair import Ajanlat  # noqa: E402
from utazas_tervezo.tarolo import MIGRACIOK, Tarolo  # noqa: E402
sys.path.insert(0, str(ROOT / "tests"))
from test_ryanair import Net, Ora  # noqa: E402

T1 = "2026-12-22T10:00:00Z"
T2 = "2026-12-23T10:00:00Z"


def aj(cel="GDN", oi="2027-01-15T10:35", vi="2027-01-17T12:00", ar=10940, lekerve=T1):
    return Ajanlat(cel, "Gdańsk", "pl", oi, "2027-01-15T12:50", vi, "2027-01-17T13:35", ar, "HUF", ("FR1", "FR2"), lekerve)


class TarTest(unittest.TestCase):
    def setUp(self):
        self.t = Tarolo(":memory:")

    def mentes(self, *a):
        return self.t.ajanlat_ment("ryanair", "BUD", a)

    def test_migration_keeps_v1_data(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.sqlite"
            c = sqlite3.connect(p)
            sql = (ROOT / "src" / "utazas_tervezo" / "schema.sql").read_text(encoding="utf-8")
            c.executescript("BEGIN;\n" + sql + "\nINSERT INTO utas (nev, created_at) VALUES ('Teszt', 'x');\n"
                            "PRAGMA user_version = 1;\nCOMMIT;")
            c.close()
            t = Tarolo(p)
            self.assertEqual(t.verzio(), len(MIGRACIOK))
            self.assertEqual(len(MIGRACIOK), 5)  # 5.: megállók, egyirányú árak, kaland-napló
            self.assertEqual(t.conn.execute("SELECT nev FROM utas").fetchall(), [("Teszt",)])
            self.assertEqual(self.t.ajanlatok(), [])

    def test_all_fields_stored_and_returned_with_price_time(self):
        self.mentes(aj())
        a, = self.t.ajanlatok()
        self.assertEqual(a, aj())
        self.assertEqual(a.lekerve, T1)
        sor = self.t.conn.execute("SELECT elso_latas, utolso_latas FROM ajanlat").fetchone()
        self.assertEqual(sor, (T1, T1))

    def test_reseen_updates_price_and_history(self):
        self.mentes(aj(ar=10000, lekerve=T1))
        szam = self.mentes(aj(ar=9000, lekerve=T2))
        self.assertEqual(szam["valtozott_ar"], 1)
        a, = self.t.ajanlatok()
        self.assertEqual((a.ar, a.lekerve), (9000, T2))
        self.assertEqual(self.t.conn.execute("SELECT elso_latas, utolso_latas FROM ajanlat").fetchone(), (T1, T2))
        self.assertEqual(self.t.ajanlat_ar_elozmeny("ryanair", "BUD", "GDN", "2027-01-15T10:35", "2027-01-17T12:00"),
                         [(10000, "HUF", T1)])
        self.assertEqual(self.t.conn.execute("SELECT COUNT(*) FROM ajanlat").fetchone()[0], 1)

    def test_same_price_no_history_but_seen_time_moves(self):
        self.mentes(aj(lekerve=T1))
        self.mentes(aj(lekerve=T2))
        self.assertEqual(self.t.conn.execute("SELECT COUNT(*) FROM ajanlat_ar_elozmeny").fetchone()[0], 0)
        self.assertEqual(self.t.ajanlatok()[0].lekerve, T2)

    def test_older_data_does_not_overwrite_newer(self):
        self.mentes(aj(ar=9000, lekerve=T2))
        self.mentes(aj(ar=10000, lekerve=T1))  # gyorsítótárból jövő régi adat
        a, = self.t.ajanlatok()
        self.assertEqual((a.ar, a.lekerve), (9000, T2))
        self.assertEqual(self.t.conn.execute("SELECT COUNT(*) FROM ajanlat_ar_elozmeny").fetchone()[0], 0)

    def test_missing_price_stays_none_and_does_not_erase_known(self):
        self.mentes(aj(ar=None))
        self.assertIsNone(self.t.ajanlatok()[0].ar)
        self.mentes(aj(ar=8000, lekerve=T1))
        self.mentes(aj(ar=None, lekerve=T2))
        a, = self.t.ajanlatok()
        self.assertEqual((a.ar, a.lekerve), (8000, T1))  # az ismert ár a saját idejével marad

    def test_no_delete(self):
        self.mentes(aj(ar=100, lekerve=T1))
        self.mentes(aj(ar=200, lekerve=T2))  # legyen árelőzmény-sor is (üres táblán a trigger nem fut)
        for tabla in ("ajanlat", "ajanlat_ar_elozmeny"):
            with self.subTest(tabla=tabla), self.assertRaises(sqlite3.DatabaseError):
                self.t.conn.execute(f"DELETE FROM {tabla}")

    def test_queries(self):
        self.mentes(aj("GDN", "2027-01-15T10:35", "2027-01-17T12:00", 10000),
                    aj("BCN", "2027-01-20T10:35", "2027-01-27T12:00", 30000),
                    aj("GDN", "2026-12-01T10:35", "2026-12-03T12:00", 5000))  # már elindult
        nev = lambda l: sorted((a.cel, a.oi[:10]) for a in l)
        self.assertEqual(nev(self.t.ajanlatok(ma="2026-12-22")), [("BCN", "2027-01-20"), ("GDN", "2027-01-15")])
        self.assertEqual(nev(self.t.ajanlatok(ma="2026-12-22", cel="BCN")), [("BCN", "2027-01-20")])
        self.assertEqual(nev(self.t.ajanlatok(ma="2026-12-22", max_ar=15000)), [("GDN", "2027-01-15")])
        self.assertEqual(nev(self.t.ajanlatok(ma="2026-12-22", ejszaka=(4, 9))), [("BCN", "2027-01-20")])
        self.assertEqual(nev(self.t.ajanlatok(tol="2027-01-16", ig="2027-01-31")), [("BCN", "2027-01-20")])
        self.assertEqual(len(self.t.ajanlatok()), 3)  # szűrő nélkül minden megvan: nem törlünk

    def test_next_day_shifted_window_and_exhausted_quota_keep_yesterdays_offer(self):
        """SPEC 2.: másnap a dátumablak eltolódik (más gyorsítótár-kulcs), a keret elfogyott: a tegnapi ajánlat megvan."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            ora = Ora()
            net = Net()

            def epit(net):
                src = ry.forras(d / "szamlalo.json", ora=ora)
                f = ft.Fetcher("utazas-tervezo-teszt/0.1", {ry.FORRAS_ID: src}, transport=net, sleep=lambda s: None,
                               min_interval_s=0, now=ora)
                return cc.CachedFetcher(f, cc.Cache(":memory:", ttl_s=60, clock=ora), stale_if_error=True), src.quota

            cf, kvota = epit(net)
            fg = ry.Forgatas(d / "fg.json", ("pl",))
            ma1 = date(2026, 12, 22)
            aj1, _, szam = ry.frissit_es_tarol(cf, fg, self.t, ma=ma1, legfeljebb=1)
            self.assertTrue(aj1)
            self.assertEqual(szam["uj"], len(aj1))
            # másnap: új gyorsítótár (a régi kulcs sem találna), a napi keret elfogyott
            ora.now += timedelta(days=1)
            cf2_kvota = ry.forras(d / "szamlalo.json", ora=ora).quota
            for _ in range(cf2_kvota.remaining()):
                cf2_kvota.take()
            self.assertEqual(cf2_kvota.remaining(), 0)
            net2 = Net(429)
            cf2, _ = epit(net2)
            ma2 = date(2026, 12, 23)
            aj2, jegyzet, _ = ry.frissit_es_tarol(cf2, fg, self.t, ma=ma2, legfeljebb=1)  # eltolt ablak
            self.assertEqual(aj2, [])
            self.assertTrue(jegyzet)
            marad = self.t.ajanlatok(ma=ma2.isoformat())
            self.assertEqual(len(marad), len(aj1))
            self.assertEqual({a.lekerve for a in marad}, {"2026-12-22T10:00:00Z"})  # a tegnapi saját dátumával
            self.assertEqual(sorted((a.cel, a.oi, a.vi, a.ar) for a in marad), sorted((a.cel, a.oi, a.vi, a.ar) for a in aj1))


if __name__ == "__main__":
    unittest.main()
