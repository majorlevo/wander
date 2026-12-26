"""A /api/szabadsag útvonal és a felület belépője (hálózat nélkül)."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_seged as s  # noqa: E402
from utazas_tervezo.app import api as ap  # noqa: E402

HOST = "127.0.0.1:8100"


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        h = s.tiltott_halozat()
        h.start()
        self.addCleanup(h.stop)
        self.ora, self.net = s.Ora(), s.Net()
        self.sz = s.szolgaltatas(self.dir.name, net=self.net, ora=self.ora)
        self.addCleanup(self.sz.close)
        self.api = ap.Api(self.sz, ap.alap_hostok(8100))

    def get(self, q=""):
        v = self.api.kezel("GET", "/api/szabadsag" + q, {"host": HOST})
        return v.status, json.loads(v.torzs)

    def test_alap_es_ajanlat_nelkul_is_teljes(self):
        st, a = self.get()
        self.assertEqual(st, 200)
        self.assertEqual((a["nap"], a["hosszu"], a["ev"], a["hosszu_kapott"]), (20, 1, 2027, 1))
        self.assertEqual(a["felhasznalt"] + a["maradek"], 20)
        self.assertEqual(len(a["idoszakok"]), 10)
        self.assertFalse(a["munkarend_megjelent"])
        self.assertEqual(a["bizonytalan"], [])
        self.assertIn("IT", a["nincs_adat"])
        self.assertEqual(a["forras"]["licenc"], "ODbL")
        self.assertFalse(any("ajanlat" in p for p in a["terv"] + a["idoszakok"]))
        self.assertEqual(self.net.requests, [])

    def test_ismert_ajanlat_megjelenik_de_a_sorrend_nem_valtozik(self):
        _, elotte = self.get()
        s.betolt_ajanlatok(self.sz, deals=True)
        _, utana = self.get()
        alak = lambda a: [(p["kezdet"], p["veg"]) for p in a["terv"] + a["idoszakok"]]  # noqa: E731
        self.assertEqual(alak(elotte), alak(utana))
        jok = [p for p in utana["terv"] + utana["idoszakok"] if "ajanlat" in p]
        self.assertTrue(jok)
        for p in jok:
            a = p["ajanlat"]
            self.assertTrue(p["kezdet"] <= a["oi"][:10] and a["vi"][:10] <= p["veg"])
            self.assertTrue(a["ar"] and a["lekerve"])

    def test_elmult_nap_nem_jon(self):
        self.ora.now = datetime(2027, 6, 15, 10, 0, tzinfo=timezone.utc)
        _, a = self.get()
        self.assertTrue(all(p["kezdet"] >= "2027-06-15" for p in a["terv"] + a["idoszakok"]))
        self.ora.now = datetime(2028, 3, 1, tzinfo=timezone.utc)
        st, a = self.get()
        self.assertEqual((st, a["terv"], a["idoszakok"]), (200, [], []))

    def test_validalas(self):
        for q in ("?nap=0", "?nap=41", "?nap=x", "?nap=-1", "?nap=1.5", "?hosszu=4", "?hosszu=a", "?kellemes=2"):
            st, a = self.get(q)
            self.assertEqual(st, 400, q)
            self.assertIn("érték hibás", a["hiba"])
        for q in ("?nap=1", "?nap=40&hosszu=3", "?nap=&hosszu=0", "?kellemes=0"):
            self.assertEqual(self.get(q)[0], 200, q)

    def test_felulet_belepo_es_jelzesek(self):
        js = (s.ROOT / "src/utazas_tervezo/app/static/app.js").read_text(encoding="utf-8")
        for sz in ("Mikor vegyek ki szabadságot?", "Kevés szabadnapból hosszú pihenés", "munkarend még nem jelent meg",
                   "Olasz, spanyol", "ODbL", "localStorage"):
            self.assertIn(sz, js)


if __name__ == "__main__":
    unittest.main()
