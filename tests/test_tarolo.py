import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from utazas_tervezo.tarolo import MIGRACIOK, Tarolo  # noqa: E402

T = "2026-12-22T10:00:00Z"


class TaroloTest(unittest.TestCase):
    def setUp(self):
        self.t = Tarolo(":memory:", ora=lambda: T)
        self.ut = self.t.ut_letrehoz("Gdańsk", "GDN", "2027-01-15", "2027-01-17")

    def test_parhuzamos_elso_nyitas(self):
        from concurrent.futures import ThreadPoolExecutor

        def nyit(ut):
            t = Tarolo(ut)
            try:
                return t.verzio()
            finally:
                t.close()

        for _ in range(5):
            with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(8) as ex:
                ki = list(ex.map(nyit, [Path(d) / "uj" / "u.sqlite"] * 16))
            self.assertEqual(set(ki), {len(MIGRACIOK)})

    def test_migration_versioned_and_idempotent(self):
        self.assertEqual(self.t.verzio(), len(MIGRACIOK))
        self.assertEqual(self.t.migral(), len(MIGRACIOK))

    def test_newer_db_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.sqlite"
            c = sqlite3.connect(p)
            c.execute("PRAGMA user_version = 99")
            c.close()
            with self.assertRaises(RuntimeError):
                Tarolo(p)

    def test_file_persists_and_creates_dir(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "al" / "x.sqlite"
            a = Tarolo(p)
            a.utas_hozzaad("Teszt")
            a.close()
            self.assertEqual(Tarolo(p).conn.execute("SELECT COUNT(*) FROM utas").fetchone()[0], 1)

    def test_no_delete_anywhere(self):
        u = self.t.utas_hozzaad("A", 30)
        self.t.utas_az_uton(self.ut, u)
        self.t.megkotes_hozzaad(self.ut, "gluten", "igen", u)
        e = self.t.elem_hozzaad(self.ut, "utazas", "Ryanair", ar=5470, ar_ideje=T)
        self.t.ar_frissit(e, 6000, T)
        for tabla in ("utas", "ut", "ut_utas", "megkotes", "elem", "ar_elozmeny"):
            with self.subTest(tabla=tabla), self.assertRaises(sqlite3.DatabaseError):
                self.t.conn.execute(f"DELETE FROM {tabla}")

    def test_archive_hides_but_keeps(self):
        e = self.t.elem_hozzaad(self.ut, "program", "Múzeum")
        self.t.archivald("elem", e)
        self.assertEqual(self.t.elemek(self.ut), [])
        self.assertEqual(len(self.t.elemek(self.ut, archivalt=True)), 1)
        u = self.t.utas_hozzaad("A")
        self.t.utas_az_uton(self.ut, u)
        self.t.archivald("ut_utas", (self.ut, u))
        with self.assertRaises(ValueError):
            self.t.archivald("ar_elozmeny", 1)

    def test_price_needs_time(self):
        with self.assertRaises(ValueError):
            self.t.elem_hozzaad(self.ut, "utazas", "x", ar=100)
        with self.assertRaises(sqlite3.IntegrityError):  # a séma is védi
            self.t.conn.execute("INSERT INTO elem (ut_id,tipus,cim,ar,created_at) VALUES (?,?,?,?,?)",
                                (self.ut, "utazas", "x", 100, T))
        e = self.t.elem_hozzaad(self.ut, "szallas", "Hotel")  # hiányzó ár: None, nem becslés
        row = self.t.elemek(self.ut)[0]
        self.assertEqual((row["id"], row["ar"], row["ar_ideje"]), (e, None, None))
        with self.assertRaises(ValueError):
            self.t.ar_frissit(e, 100, "")

    def test_price_history(self):
        e = self.t.elem_hozzaad(self.ut, "utazas", "Ryanair", ar=5470, ar_ideje="2026-12-20T08:00:00Z", forras="ryanair")
        self.t.ar_frissit(e, 6100, T)
        self.assertEqual(self.t.ar_elozmeny(e), [(5470, "2026-12-20T08:00:00Z", "ryanair")])
        row = self.t.elemek(self.ut)[0]
        self.assertEqual((row["ar"], row["ar_ideje"], row["forras"]), (6100, T, "ryanair"))

    def test_bad_type_and_lock(self):
        with self.assertRaises(ValueError):
            self.t.elem_hozzaad(self.ut, "vacsora", "x")
        e = self.t.elem_hozzaad(self.ut, "program", "x")
        self.t.rogzit(e)
        self.assertEqual(self.t.elemek(self.ut)[0]["rogzitett"], 1)


if __name__ == "__main__":
    unittest.main()
