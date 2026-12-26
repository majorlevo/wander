"""3.2: megálló-modell (schema_5 átvitel, visszaállíthatóság), kézi körút, megállónkénti nézetek, ma átutazol."""
import sqlite3
import sys
import tempfile
import unittest
from importlib import resources
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app_api import Case  # noqa: E402
from utazas_tervezo.tarolo import MIGRACIOK, Tarolo  # noqa: E402


def korut(**kw):
    return {"megallok": [{"cel": "PRG", "ej": 2}, {"cel": "HAG", "ej": 3}, {"cel": "TLL", "ej": 2}], "kezdet": "2027-03-01", **kw}


class MigracioTest(unittest.TestCase):
    def test_meglevo_ut_atvitele_adatvesztes_nelkul_es_mentessel(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.sqlite"
            c = sqlite3.connect(p)
            for i, nev in enumerate(MIGRACIOK[:4], 1):
                sql = resources.files("utazas_tervezo").joinpath(nev).read_text(encoding="utf-8")
                c.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {i};\nCOMMIT;")
            c.execute("INSERT INTO ut (cim, cel, kezdet, veg, created_at) VALUES ('Bologna', 'BLQ', '2027-03-06', '2027-03-09', 'x')")
            c.execute("INSERT INTO elem (ut_id, tipus, cim, kezdet, ar, ar_ideje, created_at) "
                      "VALUES (1, 'szallas', 'Próba ház', '2027-03-06', 40000, 'x', 'x')")
            c.commit()
            elotte = c.execute("SELECT cim, kezdet, ar FROM elem").fetchall()
            c.close()
            t = Tarolo(p)
            self.assertEqual(t.verzio(), 5)
            self.assertEqual(t.conn.execute("SELECT cim, kezdet, ar FROM elem").fetchall(), elotte)
            (m,) = t.megallok(1)
            self.assertEqual((m["cel"], m["tol"], m["ig"]), ("BLQ", "2027-03-06", "2027-03-09"))
            self.assertEqual(t.elemek(1)[0]["megallo_id"], m["id"])
            t.close()
            mentes = Path(f"{p}.v4-mentes")  # a régi kóddal visszaállítható
            r = sqlite3.connect(mentes)
            self.assertEqual(r.execute("PRAGMA user_version").fetchone()[0], 4)
            self.assertEqual(r.execute("SELECT cim, kezdet, ar FROM elem").fetchall(), elotte)
            r.close()
            self.assertEqual(mentes.stat().st_mode & 0o777, 0o600)


class KorutTest(Case):
    def uj(self, **kw):
        return self.j(self.post("/api/ut", korut(**kw)))

    def test_letrehozas_idovonal(self):
        u = self.uj()
        self.assertTrue(u["korut"])
        self.assertEqual([(m["cel"], m["tol"], m["ig"]) for m in u["megallok"]],
                         [("PRG", "2027-03-01", "2027-03-03"), ("HAG", "2027-03-03", "2027-03-06"), ("TLL", "2027-03-06", "2027-03-08")])
        self.assertEqual([(x["honnan"], x["hova"], x["mod"]) for x in u["szakaszok"]],
                         [("BUD", "PRG", "repulo"), ("PRG", "HAG", "fold"), ("HAG", "TLL", "fold"), ("TLL", "BUD", "repulo")])
        self.assertEqual((u["kezdet"], u["veg"], u["ejszaka"]), ("2027-03-01", "2027-03-08", 7))
        r = sqlite3.connect(self.sz.adatk / "utazas.sqlite")
        nevek = r.execute("SELECT nev FROM megallo WHERE ut_id = ? ORDER BY sorrend", (u["id"],)).fetchall()
        r.close()
        self.assertEqual(nevek, [("Prága",), ("Hága",), ("Tallinn",)])
        self.assertIn("szállás: Prága", u["osszes"]["ismeretlen_ar"])
        self.assertIn("Budapest → Prága", u["osszes"]["ismeretlen_ar"])
        self.assertEqual(u["osszes"]["ossz"], 0)
        self.assertEqual(self.j(self.get(f"/api/ut/{u['id']}"))["szakaszok"], u["szakaszok"])

    def test_hibas_bemenet(self):
        for adat in (korut(megallok=[{"cel": "PRG", "ej": 2}]), korut(kezdet=""),
                     korut(megallok=[{"cel": "PRG", "ej": 2}, {"cel": "PRG", "ej": 2}]),
                     korut(megallok=[{"cel": "PRG", "ej": 2}, {"cel": "XXX", "ej": 2}])):
            self.assertEqual(self.post("/api/ut", adat).status, 400, adat)

    def test_szallas_megallonkent(self):
        u = self.uj()
        hag = u["megallok"][1]["id"]
        self.j(self.post(f"/api/ut/{u['id']}/valaszt", {"resz": "szallas", "megallo": hag, "nev": "Próba hostel", "ar": 90000}))
        u = self.j(self.post(f"/api/ut/{u['id']}/valaszt", {"resz": "szallas", "megallo": u["megallok"][0]["id"], "nev": "Próba panzió", "ar": 50000}))
        self.assertEqual([m["szallas"]["nev"] for m in u["megallok"]], ["Próba panzió", "Próba hostel", None])
        self.assertEqual(u["osszes"]["ossz"], 140000)

    def test_szakasz_ara(self):
        u = self.uj()
        azon = u["szakaszok"][1]["id"]
        u = self.j(self.post(f"/api/ut/{u['id']}/valaszt", {"resz": "szakasz", "azon": azon, "ar": 8000}))
        self.assertEqual((u["szakaszok"][1]["ar"], u["szakaszok"][1]["kesz"]), (8000, True))
        self.assertEqual(u["osszes"]["ossz"], 8000 * u["fo"])

    def test_napok_megallonkent_es_kozos_csomag(self):
        u = self.uj()
        napok = []
        for m in u["megallok"]:
            d = self.j(self.get(f"/api/ut/{u['id']}/napok?m={m['id']}"))
            napok += [n["datum"] for n in d["napok"]]
        self.assertEqual(napok, [f"2027-03-0{i}" for i in range(1, 9)])  # minden nap egyszer
        elemek = self.j(self.get(f"/api/ut/{u['id']}/napok?m={u['megallok'][1]['id']}"))["napok"][0]["elemek"]
        self.assertEqual(elemek[0]["tipus"], "atutazas")
        self.assertIn("Prága → Hága", elemek[0]["nev"])
        self.assertEqual(self.get(f"/api/ut/{u['id']}/napok?m=999").status, 404)
        self.assertTrue(self.j(self.get(f"/api/ut/{u['id']}/csomag"))["csomag"]["categories"])
        self.assertEqual(self.get(f"/api/ut/{u['id']}/etel?m={u['megallok'][2]['id']}").status, 200)


if __name__ == "__main__":
    unittest.main()
