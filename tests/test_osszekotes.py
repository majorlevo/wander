"""Folyam és „Megyünk”, eszköz-azonosítás (foglalási adat csak a háztartásnak), háztartás-fájl."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_seged as s  # noqa: E402
from test_app_api import Case  # noqa: E402
from home_common import azonosito as az, folyam  # noqa: E402
from utazas_tervezo.app.api import Api  # noqa: E402

KULCS = "ab" * 32
CSALAD = az.SZEMELYEK[0]  # a háztartás egy tagja


class FolyamTest(Case):
    def ut(self):
        return self.j(self.post("/api/ut", {"megallok": [{"cel": "PRG", "ej": 2}, {"cel": "VIE", "ej": 1}], "kezdet": "2027-03-01", "kozte": "auto"}))

    def esemenyek(self):
        v = folyam.ellenoriz(self.j(self.get("/api/v1/folyam?utan=x")))
        self.assertEqual(v["forras"], "wander")
        return v["esemenyek"]

    def test_csak_megyunk_jelolesu_es_visszavonas(self):
        u = self.ut()
        self.assertEqual(self.esemenyek(), [])  # nézegetés nem megy ki
        self.assertFalse(u["megyunk"])
        self.assertTrue(self.j(self.post(f"/api/ut/{u['id']}/valaszt", {"resz": "megyunk", "igen": True}))["megyunk"])
        (e,), = [self.esemenyek()]
        self.assertEqual((e["id"], e["rev"], e["allapot"], e["cimke"]), (f"wander:ut.lefoglalva:{u['id']}", 1, "aktiv", "kozos"))
        a = e["adat"]
        self.assertEqual((a["ut_id"], a["kezdet"], a["veg"], a["fo"]), (u["id"], "2027-03-01", "2027-03-04", 1))
        self.assertEqual([(x["varos"], x["orszag"], x["tol"], x["ig"]) for x in a["szakaszok"]],
                         [("Prága", "CZ", "2027-03-01", "2027-03-03"), ("Bécs", "AT", "2027-03-03", "2027-03-04")])
        self.assertEqual(self.esemenyek()[0]["rev"], 1)  # változatlan: ugyanaz a rev
        self.post(f"/api/ut/{u['id']}/archival")
        (e,), = [self.esemenyek()]
        self.assertEqual((e["rev"], e["allapot"]), (2, "visszavonva"))
        self.post(f"/api/ut/{u['id']}/vissza")
        self.assertEqual((self.esemenyek()[0]["rev"], self.esemenyek()[0]["allapot"]), (3, "aktiv"))
        self.post(f"/api/ut/{u['id']}/valaszt", {"resz": "megyunk", "igen": False})
        self.assertEqual(self.esemenyek()[0]["allapot"], "visszavonva")


class AzonositasTest(Case):
    def setUp(self):
        super().setUp()
        self.sz.env.update({"ESZKOZ_KULCS": KULCS, "UTAZAS_HAVEN_URL": "https://haven.example.org",
                            "UTAZAS_HAVEN_URL_TAVOLI": "https://tavoli.example.org:8447"})
        self.api = Api(self.sz, {"127.0.0.1", "tavoli.example.org"})

    def keres(self, ut, **fejlec):
        return self.api.kezel("GET", ut, {"host": "127.0.0.1", **fejlec})

    def ut(self):
        t = {"labak": [], "szallasok": [{"nev": "Próba Loft", "cim": "Kitalált u. 1", "tol": "2027-03-01", "ig": "2027-03-04",
                                         "kod": "ZZ9", "ajtokod": "7788", "ar": 60000}],
             "megallok": [{"cel": "PRG", "tol": "2027-03-01", "ig": "2027-03-04"}], "foglalasszam": "QQ1"}
        return self.j(self.post("/api/foglalas/ment", t))

    def test_vendeg_nem_latja_a_kodot(self):
        u = self.ut()
        ut = f"/api/ut/{u['id']}/foglalas"
        for fej in ({}, {"cookie": "eszkoz_wander=" + az.suti_keszit(KULCS, "vendeg", "0" * 16)}):
            d = json.loads(self.keres(ut, **fej).torzs)
            self.assertEqual((d["rejtett"], d["adatok"], d["db"]), (True, [], 2))
        egesz = b"".join(self.keres(x).torzs for x in (f"/api/ut/{u['id']}", "/api/utak", "/api/v1/folyam"))
        for titok in (b"7788", b"ZZ9", b"QQ1", "Kitalált u. 1".encode()):
            self.assertNotIn(titok, egesz)
        app = az.jegy_keszit(KULCS, CSALAD, "1" * 16)
        r = self.api.kezel("GET", f"/azonosit/be?jegy={app}&vissza=%2F", {"host": "127.0.0.1"})
        self.assertEqual((r.status, r.fejlec["Location"]), (303, "/"))
        suti = r.fejlec["Set-Cookie"].split(";")[0]
        d = json.loads(self.keres(ut, cookie=suti).torzs)
        self.assertFalse(d["rejtett"])
        self.assertIn("7788", json.dumps(d))

    def test_indito_cim(self):
        r = self.keres("/azonosit/indit?vissza=%2F")
        self.assertEqual(r.fejlec["Location"], "https://haven.example.org/azonosit?app=wander&vissza=%2F")
        r = self.api.kezel("GET", "/azonosit/indit?vissza=//gonosz", {"host": "tavoli.example.org"})
        self.assertEqual(r.fejlec["Location"], "https://tavoli.example.org:8447/azonosit?app=wander&vissza=%2F")



class NaptarTest(Case):
    def test_elofizetes_idopontos_es_frissul(self):
        u = self.j(self.post("/api/ut", {"megallok": [{"cel": "PRG", "ej": 2}, {"cel": "VIE", "ej": 1}], "kezdet": "2027-03-01", "kozte": "auto",
                                         "szakaszok": [{"mod": "repulo", "oi": "2027-03-01T07:05", "oe": "2027-03-01T08:25"}]}))
        ut = self.j(self.get("/api/naptar"))["ut"]
        self.assertEqual(self.j(self.get("/api/naptar"))["ut"], ut)  # a kulcs állandó
        self.assertEqual((self.sz.adatk / "naptar-kulcs").stat().st_mode & 0o777, 0o600)
        self.assertNotIn("BEGIN:VEVENT", self.get(ut).torzs.decode())  # amíg nem megyünk, nincs benne
        self.post(f"/api/ut/{u['id']}/valaszt", {"resz": "megyunk", "igen": True})
        with self.assertLogs("wander", "INFO") as naplo:
            v = self.get(ut)
        self.assertNotIn(ut.split("/")[3], "\n".join(naplo.output))  # a kulcs nem kerül naplóba
        t = v.torzs.decode()
        self.assertEqual(v.status, 200)
        self.assertIn("DTSTART:20270301T060500Z", t)  # budapesti 07:05
        self.assertIn("Okmányok ellenőrzése", t)
        self.assertEqual(self.get("/api/naptar/" + "x" * 43 + "/naptar.ics").status, 404)
        self.assertEqual([x["kulcs"] for x in self.j(self.get(f"/api/ut/{u['id']}"))["teendok"]][:2], ["okmany", "biztositas"])


if __name__ == "__main__":
    unittest.main()
