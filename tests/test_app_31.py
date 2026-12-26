"""3.1: hiányzó városok, háztartás alapból, gluténmentes készlet csak gluténmentes utasnál, átfedés, szállás helye."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_seged as s  # noqa: E402
from test_app_api import Case  # noqa: E402
from utazas_tervezo import haztartas  # noqa: E402


class VarosTest(Case):
    def test_hianyzo_varosok_valaszthatok(self):
        nevek = {v["nev"].split(" (")[0] for v in self.j(self.get("/api/varosok"))["varosok"]}
        for n in ("Firenze", "Verona", "Siena", "Salzburg", "Graz", "Ljubljana", "Zágráb", "Brno", "München", "Prága", "Hága",
                  "Tallinn", "Bukarest", "Amszterdam"):
            self.assertIn(n, nevek)

    def test_reptér_nélküli_város_linkje_a_közeli_repteret_adja(self):
        u = self.j(self.post("/api/ut", {"cel": "HAG", "erkezes": "2027-03-01T10:00", "hazaindulas": "2027-03-04T18:00"}))
        self.assertIn("destinationIata=RTM", u["linkek"]["ryanair"])

    def test_tudnivalo(self):
        u = self.j(self.post("/api/ut", {"cel": "PRG", "erkezes": "2027-03-01T10:00", "hazaindulas": "2027-03-04T18:00"}))
        self.assertEqual(u["tudnivalo"]["penznem"], "cseh korona")

    def test_atfedes_es_azonos_ut(self):
        adat = {"cel": "BLQ", "erkezes": "2027-03-06T10:00", "hazaindulas": "2027-03-09T18:00"}
        a = self.j(self.post("/api/ut", adat))
        self.assertEqual(self.j(self.post("/api/ut", adat))["id"], a["id"])
        b = self.j(self.post("/api/ut", {**adat, "cel": "FCO", "erkezes": "2027-03-07T10:00", "hazaindulas": "2027-03-13T18:00"}))
        self.assertEqual([x["id"] for x in b["utkozes"]], [a["id"]])


class HaztartasTest(unittest.TestCase):
    def szolg(self, d, tartalom):
        f = Path(d) / "haztartas.json"
        if tartalom is not None:
            f.write_text(tartalom, encoding="utf-8")
        return s.szolgaltatas(d, env_extra={haztartas.ENV: str(f)})

    def keszlet(self, sz):
        u = sz.ut_letrehoz({"cel": "BLQ", "erkezes": "2027-03-06T10:00", "hazaindulas": "2027-03-09T18:00"})
        nevek = [it["id"] for k in sz.csomag_lista(u["id"])["csomag"]["categories"] for it in k["items"]]
        return u, [n for n in nevek if n.startswith("gf-")]

    def test_tagok_alapbol_es_gm(self):
        with tempfile.TemporaryDirectory() as d:
            sz = self.szolg(d, json.dumps({"v": 1, "tagok": [{"id": "a", "nev": "Próba Anna", "gm": False}, {"id": "b", "nev": "Próba Béla", "gm": True}]}))
            u, gf = self.keszlet(sz)
            self.assertEqual(u["fo"], 2)
            self.assertTrue(gf)
            self.assertEqual(len(sz.szemelyek()["szemelyek"]), 2)  # nem duplázódik
            sz.close()

    def test_senki_sem_gm(self):
        with tempfile.TemporaryDirectory() as d:
            sz = self.szolg(d, json.dumps({"v": 1, "tagok": [{"id": "a", "nev": "Próba Anna", "gm": False}]}))
            u, gf = self.keszlet(sz)
            self.assertEqual(gf, [])
            self.assertFalse(u["gm_utas"])
            sz.close()

    def test_hibas_vagy_hianyzo_fajl_mindenki_gm(self):
        for tartalom in ("{rossz", None, '{"v":2,"tagok":[]}'):
            with tempfile.TemporaryDirectory() as d:
                sz = self.szolg(d, tartalom)
                sz.szemely_hozzaad({"nev": "Próba", "gluten": False})
                u, gf = self.keszlet(sz)
                self.assertTrue(gf, tartalom)
                sz.close()

    def test_mentett_gm_jelet_nem_veszi_le(self):
        with tempfile.TemporaryDirectory() as d:
            sz = self.szolg(d, json.dumps({"v": 1, "tagok": [{"id": "a", "nev": "Próba Anna", "gm": False}]}))
            sz.tarolo.utas_hozzaad("Próba Anna", gluten=True)
            self.assertTrue(sz.szemelyek()["szemelyek"][0]["gluten"])
            sz.close()


class NapReszletTest(Case):
    def test_szallas_a_nap_kiindulasa(self):
        u = self.gdn_ut()
        self.post(f"/api/ut/{u['id']}/valaszt", {"resz": "szallas", "igen": True, "ar": 60000, "lat": 54.40, "lon": 18.57})
        a = self.sz._ut_alap(u["id"])
        self.assertEqual(self.sz._szallas_hely(a), {"lat": 54.40, "lon": 18.57, "cim": None})

    def test_tavoli_koordinata_nem_szamit(self):
        u = self.gdn_ut()
        self.post(f"/api/ut/{u['id']}/valaszt", {"resz": "szallas", "igen": True, "ar": 60000, "lat": 40.0, "lon": 2.0})
        self.assertIsNone(self.sz._szallas_hely(self.sz._ut_alap(u["id"])))


if __name__ == "__main__":
    unittest.main()
