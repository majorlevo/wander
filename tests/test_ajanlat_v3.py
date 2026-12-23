"""3. séma: óra nélküli ajánlat, légitársaság, adatvesztés nélküli migráció; két forrásból jövő azonos út egyesítése."""
import sqlite3
from dataclasses import replace
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from utazas_tervezo import pontozas  # noqa: E402
from utazas_tervezo.forras.ryanair import Ajanlat  # noqa: E402
from utazas_tervezo.tarolo import MIGRACIOK, Tarolo  # noqa: E402

T1, T2 = "2026-12-22T10:00:00Z", "2026-12-23T10:00:00Z"
MA = date(2026, 12, 22)


def ry(ar=10940, lekerve=T1, cel="GDN"):
    return Ajanlat(cel, "Gdańsk", "pl", "2027-01-15T10:35", "2027-01-15T12:50", "2027-01-17T20:00", "2027-01-17T22:35", ar,
                   "HUF", ("FR4411", "FR4412"), lekerve, "FR")


def deal(ar=9000, lekerve=T2, cel="GDN", lt="FR"):
    return Ajanlat(cel, "Gdańsk", None, "2027-01-15", None, "2027-01-17", None, ar, "HUF", (None, None), lekerve, lt)


class MigracioTest(unittest.TestCase):
    def v2_adatbazis(self, p):
        c = sqlite3.connect(p)
        for f in ("schema.sql", "schema_2.sql"):
            c.executescript((ROOT / "src" / "utazas_tervezo" / f).read_text(encoding="utf-8"))
        c.executescript(
            "INSERT INTO ajanlat (forras, honnan, cel, varos, orszag, oi, oe, vi, ve, ar, penznem, jarat_oda, jarat_vissza,"
            " lekerve, elso_latas, utolso_latas) VALUES ('ryanair','BUD','GDN','Gdańsk','pl','2027-01-15T10:35','2027-01-15T12:50',"
            "'2027-01-17T20:00','2027-01-17T22:35',9000,'HUF','FR4411','FR4412','2026-12-01T00:00:00Z','2026-12-01T00:00:00Z','2026-12-01T00:00:00Z');"
            "INSERT INTO ajanlat_ar_elozmeny (ajanlat_id, ar, penznem, ar_ideje) VALUES (1, 12000, 'HUF', 'regi');"
            "PRAGMA user_version = 2;")
        c.commit()
        c.close()

    def test_v2_to_v3_keeps_every_row_and_history(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.sqlite"
            self.v2_adatbazis(p)
            t = Tarolo(p)
            self.assertEqual(t.verzio(), len(MIGRACIOK))  # a v3 után újabb migrációk is jöhetnek (4.: személyek mezői)
            self.assertEqual(t.conn.execute("SELECT id, cel, ar, oe, jarat_oda, legitarsasag FROM ajanlat").fetchall(),
                             [(1, "GDN", 9000, "2027-01-15T12:50", "FR4411", "FR")])
            # a régi tábla érintetlenül megmaradt
            self.assertEqual(t.conn.execute("SELECT COUNT(*) FROM ajanlat_v2_mentes").fetchone()[0], 1)
            # az előzmény az ÚJ táblára hivatkozik, és tovább működik (új ár -> új előzménysor)
            self.assertEqual(t.ajanlat_ar_elozmeny("ryanair", "BUD", "GDN", "2027-01-15T10:35", "2027-01-17T20:00"),
                             [(12000, "HUF", "regi")])
            t.ajanlat_ment("ryanair", "BUD", [ry(ar=8000, lekerve=T2)])
            self.assertEqual(len(t.ajanlat_ar_elozmeny("ryanair", "BUD", "GDN", "2027-01-15T10:35", "2027-01-17T20:00")), 2)
            # az új táblában (a régiben nem létező sorra) is működik az előzmény: az idegen kulcs az új táblára mutat
            t.ajanlat_ment("ryanair", "BUD", [ry(cel="KRK", ar=5000, lekerve=T1)])
            t.ajanlat_ment("ryanair", "BUD", [ry(cel="KRK", ar=4000, lekerve=T2)])
            self.assertEqual(t.ajanlat_ar_elozmeny("ryanair", "BUD", "KRK", "2027-01-15T10:35", "2027-01-17T20:00"),
                             [(5000, "HUF", T1)])
            self.assertEqual(t.conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            with self.assertRaises(sqlite3.IntegrityError):
                t.conn.execute("DELETE FROM ajanlat")
            t.close()


class OranelkuliTest(unittest.TestCase):
    def test_unknown_hours_stay_none_through_the_store(self):
        t = Tarolo(":memory:")
        t.ajanlat_ment("serpapi-deals", "BUD", [deal()])
        a, = t.ajanlatok()
        self.assertEqual((a.oe, a.ve, a.jaratok, a.legitarsasag), (None, None, (None, None), "FR"))
        self.assertFalse(a.van_ora)

    def test_no_hours_ranks_only_with_the_guaranteed_minimum(self):
        """Szabályváltás 2026-12-23: óra nélkül a köztes egész napok számítanak (nem becslés, hanem alsó korlát)."""
        self.assertIsNone(pontozas.ertekel(deal()))  # pontos érték továbbra sincs
        j, = pontozas.heti_harom([deal()], MA)
        self.assertEqual((j.ut.ora, j.ut.legalabb), (14.0, True))  # 2 éj: egy egész nap
        egy_ej = replace(deal(), vi=(date.fromisoformat(deal().oi[:10]) + timedelta(days=1)).isoformat())
        self.assertEqual(pontozas.heti_harom([egy_ej], MA), [])  # egy éjnél nincs garantált nap
        pontos = replace(ry(), cel="KRK", ar=deal().ar)  # azonos ár: a pontos, hosszabb idejű előrébb
        self.assertEqual([e.ajanlat.cel for e in pontozas.jelolt([deal(), pontos], MA)], ["KRK", "GDN"])
        self.assertEqual([a.cel for a in pontozas.oranelkuli([deal()], MA)], ["GDN"])
        self.assertEqual(pontozas.oranelkuli([ry()], MA), [])


class EgyesitTest(unittest.TestCase):
    def test_same_trip_from_two_sources_appears_once_cheaper_price_precise_hours(self):
        ki = pontozas.egyesit([ry(ar=10940), deal(ar=9000)])
        self.assertEqual(len(ki), 1)
        a = ki[0]
        self.assertEqual((a.ar, a.lekerve, a.oe, a.jaratok), (9000, T2, "2027-01-15T12:50", ("FR4411", "FR4412")))
        self.assertTrue(a.van_ora)
        # drágább deals: a Ryanair ára marad
        self.assertEqual(pontozas.egyesit([deal(ar=20000), ry(ar=10940)])[0].ar, 10940)

    def test_merged_trip_is_ranked_once_in_the_weekly_three(self):
        h = pontozas.heti_harom([ry(), deal(ar=9000)], MA)
        self.assertEqual(len(h), 1)
        self.assertEqual(h[0].ut.ajanlat.ar, 9000)

    def test_different_airline_or_date_or_destination_stay_separate(self):
        self.assertEqual(len(pontozas.egyesit([ry(), deal(lt="W6")])), 2)
        self.assertEqual(len(pontozas.egyesit([ry(), deal(cel="KRK")])), 2)
        self.assertEqual(len(pontozas.egyesit([ry(), deal(lt=None)])), 2)  # ismeretlen légitársaság nem olvad bele
        self.assertEqual(len(pontozas.egyesit([deal(lt="W6"), deal(lt="W4")])), 1)  # a Wizz két kódja egy


if __name__ == "__main__":
    unittest.main()
