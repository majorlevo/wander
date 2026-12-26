"""UX-javítások: előnézet (nézegetés nem ment), eltett út visszahozása, darabszám, naptár-fájl, dátumablak, térkép-hely."""
import re
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_seged as s  # noqa: E402
from test_app_api import Case  # noqa: E402
from utazas_tervezo import naptar, ruha  # noqa: E402

STATIC = Path(__file__).resolve().parents[1] / "src" / "utazas_tervezo" / "app" / "static"


class ElonezetTest(Case):
    def nezet(self, **extra):
        v = self.post("/api/ut", {"ajanlat": s.GDN_AJANLAT, "elonezet": True, **extra})
        self.assertEqual(v.status, 200, v.torzs)
        return self.j(v)

    def mentett(self):
        return [u["id"] for u in self.j(self.get("/api/utak"))["utak"]]

    def terkep_latja(self):
        # a Térkép szűrője (terkep/wander.py)
        return [r[0] for r in self.sz.tarolo.conn.execute("SELECT id FROM ut WHERE archived_at IS NULL AND kezdet IS NOT NULL")]

    def test_nezegetes_nem_ment_es_nem_keszul_masodik(self):
        a = self.nezet()
        self.assertTrue(a["elonezet"])
        self.assertEqual(self.nezet()["id"], a["id"])
        for resz in ("", "/csomag", "/napok", "/etel"):
            self.assertEqual(self.get(f"/api/ut/{a['id']}{resz}").status, 200, resz)
        self.assertEqual(self.mentett(), [])
        self.assertEqual(self.terkep_latja(), [])
        self.assertEqual(self.j(self.get("/api/utak"))["eltett"], [])

    def test_elmentem_es_minden_valodi_valasztas_ment(self):
        muveletek = [("ment", {}), ("valaszt", {"resz": "ut", "igen": True}), ("valaszt", {"resz": "szallas", "igen": True, "ar": 60000}),
                     ("valaszt", {"resz": "napok", "igen": True}), ("csomag", {"id": "doc-id", "kesz": True}),
                     ("fix", {"nev": "Koncert", "nap": "2027-01-16", "kezd": "15:00", "veg": "17:00"})]
        for muv, adat in muveletek:
            with self.subTest(muv, adat=adat):
                i = self.nezet()["id"]
                v = self.post(f"/api/ut/{i}/{muv}", adat)
                self.assertEqual(v.status, 200, v.torzs)
                self.assertEqual(self.mentett(), [i])
                self.assertFalse(self.j(self.get(f"/api/ut/{i}"))["elonezet"])
                self.assertEqual(self.post(f"/api/ut/{i}/archival").status, 200)

    def test_visszavont_pipa_nem_ment(self):
        i = self.nezet()["id"]
        self.post(f"/api/ut/{i}/csomag", {"id": "doc-id", "kesz": False})
        self.post(f"/api/ut/{i}/valaszt", {"resz": "szallas", "igen": False})
        self.assertEqual(self.mentett(), [])

    def test_eltett_ut_visszahozhato(self):
        i = self.nezet()["id"]
        self.post(f"/api/ut/{i}/ment")
        r = self.j(self.post(f"/api/ut/{i}/archival"))
        self.assertEqual((r["utak"], [u["id"] for u in r["eltett"]]), ([], [i]))
        self.assertEqual(self.get(f"/api/ut/{i}").status, 404)
        r = self.j(self.post(f"/api/ut/{i}/vissza"))
        self.assertEqual(([u["id"] for u in r["utak"]], r["eltett"]), ([i], []))
        self.assertEqual(self.post(f"/api/ut/{i}/vissza").status, 404)

    def test_elonezet_nelkul_a_regi_viselkedes_es_az_elonezet_is_mentheto(self):
        i = self.nezet()["id"]
        self.assertEqual(self.gdn_ut()["id"], i)
        self.assertEqual(self.mentett(), [i])

    def test_darabszam_a_ruhatanaccsal_egyezik(self):
        i = self.gdn_ut()["id"]  # 3 nap
        lista = self.j(self.get(f"/api/ut/{i}/csomag"))["csomag"]
        db = {t["id"]: t["quantity"] for k in lista["categories"] for t in k["items"]}
        self.assertEqual((db["cl-underwear"], db["cl-socks"], db["cl-tops"], db["cl-bottoms"]), (4, 4, 3, 1))
        napok = [{"ruha": ruha.nap_ruha(10, 12), "hideg": 10, "meleg": 12, "tipus": "szokasos"}] * 2 + [{"tipus": "nincs"}]
        taska = ruha.ut_ruha(napok)["taska"]
        self.assertIn("4 váltás fehérnemű és zokni", taska)
        self.assertTrue(any(t.startswith("3 db ") for t in taska), taska)

    def test_terkep_hely_a_napi_terv_reptéri_soran(self):
        i = self.gdn_ut()["id"]
        sorok = [e for n in self.j(self.get(f"/api/ut/{i}/napok"))["napok"] for e in n["elemek"] if e["tipus"] == "repter"]
        self.assertTrue(sorok)
        self.assertTrue(all(e.get("lat") and e.get("lon") for e in sorok))

    def test_radar_link_csak_beallitassal(self):
        self.assertNotIn("radar_link", self.gdn_ut())

    def test_radar_link_csak_a_varossal(self):
        self.sz.radar_link, self.sz.radar_link_tavoli = "https://radar.example.test/", "https://tavoli.example.test:8452"
        self.assertRegex(self.gdn_ut()["radar_link"], r"^https://radar\.example\.test/\?q=Gda[^&]*&l2=1$")
        self.assertRegex(self.gdn_ut()["radar_link_tavoli"], r"^https://tavoli\.example\.test:8452/\?q=Gda")

    def test_utak_a_datumablakban(self):
        mind = self.j(self.get("/api/otletek"))["utak"]
        a = mind[0]
        r = self.j(self.get(f"/api/otletek?tol={a['oi'][:10]}&ig={a['vi'][:10]}"))["utak"]
        self.assertTrue(r)
        self.assertLess(len(r), len(mind))
        self.assertTrue(all(u["oi"][:10] >= a["oi"][:10] and u["vi"][:10] <= a["vi"][:10] for u in r))
        self.assertEqual(self.get("/api/otletek?tol=holnap").status, 400)


class NaptarTest(Case):
    def sorok(self, ut):
        v = self.get(ut)
        self.assertEqual(v.status, 200, v.torzs)
        self.assertEqual(v.fejlec["Content-Type"], "text/calendar; charset=utf-8")
        self.assertIn("attachment", v.fejlec["Content-Disposition"])
        nyers = v.torzs.split(b"\r\n")
        self.assertEqual(nyers[-1], b"")
        self.assertTrue(all(len(x) <= 75 and b"\n" not in x for x in nyers))
        return v.torzs.decode().replace("\r\n ", "").split("\r\n")

    def test_ut_egesz_napos(self):
        i = self.gdn_ut()["id"]
        t = self.sorok(f"/api/ut/{i}/naptar.ics")
        for x in ("BEGIN:VCALENDAR", "VERSION:2.0", "X-WR-TIMEZONE:Europe/Budapest", "DTSTART;VALUE=DATE:20270115",
                  "DTEND;VALUE=DATE:20270118", f"UID:wander-ut-{i}@wander", "END:VCALENDAR"):
            self.assertIn(x, t)
        self.assertTrue(any(re.fullmatch(r"DTSTAMP:\d{8}T\d{6}Z", x) for x in t))
        self.assertEqual(self.net.requests, [])

    def test_szabadsag_es_hibas_datum(self):
        t = self.sorok("/api/szabadsag/naptar.ics?kezdet=2027-03-13&veg=2027-03-21&kivett=2027-03-16,2027-03-17")
        self.assertIn("DTEND;VALUE=DATE:20270322", t)
        self.assertIn("SUMMARY:Szabadság: 9 nap pihenés", t)
        self.assertIn("DESCRIPTION:Ki kell venni: 2027-03-16\\, 2027-03-17", t)
        for q in ("", "?kezdet=2027-03-13&veg=2027-03-01", "?kezdet=x&veg=y", "?kezdet=2027-01-01&veg=2027-12-31"):
            self.assertEqual(self.get("/api/szabadsag/naptar.ics" + q).status, 400, q)
        self.assertEqual(self.get("/api/ut/999/naptar.ics").status, 404)

    def test_szoveg_vedelem_es_tordeles(self):
        e = {"uid": "a", "cim": "á" * 90, "kezdet": "2027-12-31", "veg": "2027-12-31", "leiras": "a;b,c\\d\ne\r\nBEGIN:VEVENT"}
        nyers = naptar.ics([e], datetime(2027, 1, 1, tzinfo=timezone.utc))
        self.assertTrue(all(len(x) <= 75 for x in nyers.split(b"\r\n")))
        t = nyers.decode().replace("\r\n ", "").split("\r\n")
        self.assertIn("SUMMARY:" + "á" * 90, t)
        self.assertIn("DESCRIPTION:a\\;b\\,c\\\\d\\ne\\nBEGIN:VEVENT", t)
        self.assertEqual(t.count("BEGIN:VEVENT"), 1)
        self.assertIn("DTEND;VALUE=DATE:20280101", t)


class FeluletTest(unittest.TestCase):
    def test_a_felulet_bekotese(self):
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        for x in ('elonezet: true', '"Elmentem"', '"Elteszem"', '"Visszahozom"', '"Naptárba"', '"Utak erre az időre"', 'navigator.share', 'history.pushState(HELY(), ""); rajz(); }, 0)', '"Válassz várost…"', 'u.radar_link'):
            self.assertIn(x, js)
        self.assertNotIn("a.varosok[0].iata", js)


if __name__ == "__main__":
    unittest.main()
