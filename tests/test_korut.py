"""3.4: körút-változatok (sorrend, indulás, közlekedés), nyitott szájú repülővel; ismeretlen ár soha nem nulla."""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app_api import Case  # noqa: E402
from utazas_tervezo import korut  # noqa: E402


def lab(mod, ar, perc):
    return {"mod": mod, "ar": ar, "perc": perc, "oi": None, "oe": None, "lekerve": None, "jarat": None}


class TervezoTest(unittest.TestCase):
    ARAK = {("BUD", "PRG"): 9000, ("HAG", "BUD"): 8000, ("BUD", "HAG"): 30000, ("PRG", "BUD"): 30000}
    PERC = {("PRG", "HAG"): 600, ("HAG", "PRG"): 600, ("BUD", "PRG"): 420, ("PRG", "BUD"): 420}

    def valasztek(self, a, b, nap):
        ki = []
        if (a, b) in self.ARAK:
            ki.append(lab("repulo", self.ARAK[a, b], 300))
        if (a, b) in self.PERC:
            ki.append(lab("fold", None, self.PERC[a, b]))
        return ki or [lab("repulo", None, None)]

    def test_nyitott_szaju_a_legolcsobb(self):
        v = korut.tervez({"PRG": 2, "HAG": 3}, date(2027, 3, 1), date(2027, 3, 10), self.valasztek)
        olcso = next(x for x in v if "Legolcsóbb" in x["cimkek"])
        self.assertEqual([m["cel"] for m in olcso["megallok"]], ["PRG", "HAG"])
        self.assertEqual([(s["honnan"], s["hova"], s["ar"]) for s in olcso["szakaszok"]],
                         [("BUD", "PRG", 9000), ("PRG", "HAG", None), ("HAG", "BUD", 8000)])
        self.assertEqual(olcso["veg"], "2027-03-06")
        self.assertLessEqual(len(v), 3)

    def test_nem_fer_az_ablakba(self):
        self.assertEqual(korut.tervez({"PRG": 5, "HAG": 5}, date(2027, 3, 1), date(2027, 3, 5), self.valasztek), [])

    def test_ejszakak(self):
        self.assertEqual(korut.ejszakak(["a", "b", "c"], 7), {"a": 3, "b": 2, "c": 2})


class ApiTest(Case):
    def test_javaslat_es_elfogadas(self):
        sor = [{"honnan": "BUD", "hova": "PRG", "indul": "2027-03-02T07:00", "erkezik": "2027-03-02T08:20", "ar": 9000, "penznem": "HUF",
                "jarat": "FR1", "lekerve": "2026-12-23T10:00:00Z"}]
        self.sz.tarolo.egyiranyu_ment("ryanair", sor)
        r = self.j(self.post("/api/korut/terv", {"varosok": ["PRG", "HAG"], "ejszaka": 4, "honap": "2027-03"}))
        v = r["valtozatok"][0]
        self.assertIn("Prága → Hága", [x["cim"] for x in r["valtozatok"]])
        olcso = next(x for x in r["valtozatok"] if "Legolcsóbb" in x["cimkek"])
        self.assertEqual((olcso["kezdet"], olcso["ar_ismert"]), ("2027-03-02", 9000))
        self.assertEqual(len(olcso["ismeretlen_ar"]), 2)
        self.assertEqual(self.j(self.get("/api/utak"))["utak"], [])  # a javaslat nem ment
        u = self.j(self.post("/api/ut", {"megallok": olcso["megallok"], "kezdet": olcso["kezdet"], "szakaszok": olcso["szakaszok"]}))
        self.assertEqual((u["szakaszok"][0]["ar"], u["szakaszok"][0]["kezdet"]), (9000, "2027-03-02T07:00"))
        self.assertIsNotNone(v)

    def test_hibas_bemenet(self):
        for adat in ({"varosok": ["PRG"]}, {"varosok": ["PRG", "PRG"]}, {"varosok": ["PRG", "HAG"], "honap": "x"}):
            self.assertEqual(self.post("/api/korut/terv", adat).status, 400, adat)


if __name__ == "__main__":
    unittest.main()
