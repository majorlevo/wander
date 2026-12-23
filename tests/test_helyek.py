"""Nyitvatartás-értelmező, látnivalók (OSM + Wikivoyage), összefésülés és a napi tervező köré illesztés tesztjei (hálózat nélkül)."""
import json
import sys
import unittest
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from utazas_tervezo import napiterv  # noqa: E402
from utazas_tervezo import nyitvatartas as ny  # noqa: E402
from utazas_tervezo.forras import helyek as h  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
MA = date(2026, 12, 23)
SZOMBAT = date(2027, 1, 16)
HETFO = date(2027, 1, 18)
NYAR = date(2027, 7, 14)  # szerda


def osm_adat():
    return json.loads((FIX / "osm-gdansk.json").read_text(encoding="utf-8"))


def wikitext():
    return json.loads((FIX / "wikivoyage-gdansk.json").read_text(encoding="utf-8"))["parse"]["wikitext"]["*"]


def mind():
    return h.osszefesul(h.osm_kinyer(osm_adat(), MA), h.wikivoyage_kinyer(wikitext(), MA), MA)


def sav(szoveg, nap):
    n = ny.opening_hours(szoveg, nap)
    return n.allapot, n.savok


# a minta összes különböző OSM opening_hours értéke: (szombat 01-16, hétfő 01-18, szerda 07-14)
MINTA_ERTEKEK = {
    "10:00-18:00": [("nyitva", ((600, 1080),))] * 3,
    "Apr-Sep: Mo-Su 11:00-19:00; Oct-Mar: off": [("zarva", ()), ("zarva", ()), ("nyitva", ((660, 1140),))],
    "May-Sep Mo-Su 10:00-20:00; Oct-Apr Mo-Su 10:00-18:00": [("nyitva", ((600, 1080),)), ("nyitva", ((600, 1080),)), ("nyitva", ((600, 1200),))],
    "Mo 12:00-18:00; Tu-Su 10:00-18:00": [("nyitva", ((600, 1080),)), ("nyitva", ((720, 1080),)), ("nyitva", ((600, 1080),))],
    "Mo off; Tu,Th,Fr-Su 10:00-17:00; We 13:00-17:00": [("nyitva", ((600, 1020),)), ("zarva", ()), ("nyitva", ((780, 1020),))],
    "Mo off; Tu-Su 11:00-18:00": [("nyitva", ((660, 1080),)), ("zarva", ()), ("nyitva", ((660, 1080),))],
    "Mo-Fr 09:00-17:00": [("zarva", ()), ("nyitva", ((540, 1020),)), ("nyitva", ((540, 1020),))],
    "Mo-Su 10:00-18:00": [("nyitva", ((600, 1080),))] * 3,
    "Tu 10:00-13:00; We, Fr-Su 10:00-16:00; Th 10:00-18:00": [("nyitva", ((600, 960),)), ("zarva", ()), ("nyitva", ((600, 960),))],
    "Tu-Su 10:00-18:00": [("nyitva", ((600, 1080),)), ("zarva", ()), ("nyitva", ((600, 1080),))],
    "We, Fr-Mo 10:00-16:00; Th 10:00-18:00": [("nyitva", ((600, 960),))] * 3,
}


class NyitvatartasTest(unittest.TestCase):
    def test_a_minta_osszes_erteke_ertelmezett_es_helyes(self):
        minta = {e["tags"]["opening_hours"] for e in osm_adat()["elements"] if "opening_hours" in e["tags"]}
        self.assertEqual(minta, set(MINTA_ERTEKEK), "a minta értékei és a teszt táblája eltér")
        for szoveg, varhato in MINTA_ERTEKEK.items():
            for nap, v in zip((SZOMBAT, HETFO, NYAR), varhato):
                with self.subTest(szoveg=szoveg, nap=nap.isoformat()):
                    self.assertEqual(sav(szoveg, nap), v)

    def test_nem_ertett_szoveg_ismeretlen(self):
        for szoveg in ["Mo-Fr", "sunrise-sunset", "Dec 24 off", "10:00-18:00 open", "Mo-Su 10:00-26:00", "Mo-Su 10:00+",
                       "Mo-Fr 10:00-18:00 \"by appointment\"", "week 1-10 Mo 10:00-12:00", "Su[1] 10:00-12:00", "", None,
                       "Mo-Su 10:00-18:00; Dec 25 off", "Mo-Su 25:00-26:00", "Mo-Su 10:61-18:00", "Mo-Su 10:00-10:00"]:
            with self.subTest(szoveg=szoveg):
                n = ny.opening_hours(szoveg, SZOMBAT)
                self.assertEqual(n.allapot, ny.ISMERETLEN)
                self.assertEqual(n.savok, ())

    def test_24_7_off_tobb_sav_kiegeszito_szabaly(self):
        self.assertEqual(sav("24/7", HETFO), ("nyitva", ((0, 1440),)))
        self.assertEqual(sav("off", HETFO), ("zarva", ()))
        self.assertEqual(sav("Mo-Fr 08:00-12:00,14:00-18:00", HETFO), ("nyitva", ((480, 720), (840, 1080))))
        self.assertEqual(sav("Mo-Fr 10:00-12:00, Sa 10:00-14:00", SZOMBAT), ("nyitva", ((600, 840),)))
        self.assertEqual(sav("Mo-Fr 10:00-12:00, Sa 10:00-14:00", HETFO), ("nyitva", ((600, 720),)))
        self.assertEqual(sav("Tu 10:00-12:00; Tu 14:00-16:00", date(2027, 1, 19)), ("nyitva", ((840, 960),)))  # a későbbi szabály felülír

    def test_unnepnap_szabaly_jelolt_de_nem_hiba(self):
        for szoveg in ["Mo-Su 10:00-18:00; PH off", "Mo-Fr 10:00-18:00, PH off", "Mo-Su,PH 10:00-18:00"]:
            n = ny.opening_hours(szoveg, SZOMBAT)
            self.assertTrue(n.unnep_szabaly, szoveg)
            self.assertNotEqual(n.allapot, ny.ISMERETLEN, szoveg)
        self.assertFalse(ny.opening_hours("Mo-Su 10:00-18:00", SZOMBAT).unnep_szabaly)

    def test_ejfelen_atnyulo_sav(self):
        pentek, szombat, vasarnap = date(2027, 1, 15), date(2027, 1, 16), date(2027, 1, 17)
        self.assertEqual(sav("Fr 22:00-02:00", pentek), ("nyitva", ((1320, 1440),)))
        self.assertEqual(sav("Fr 22:00-02:00", szombat), ("nyitva", ((0, 120),)))
        self.assertEqual(sav("Fr 22:00-02:00", vasarnap), ("zarva", ()))
        self.assertEqual(sav("Mo-Su 10:00-00:00", szombat), ("nyitva", ((600, 1440),)))
        for szoveg in ("Fr,Sa 20:00-04:00", "Mo-Su 18:00-03:00", "Mo-Su 10:00-24:00"):
            for k in range(14):
                n = ny.opening_hours(szoveg, pentek + timedelta(days=k))
                for a, b in n.savok:
                    self.assertTrue(0 <= a < b <= 1440, (szoveg, n))

    def test_wikivoyage_szoveg_csak_egyertelmuen(self):
        osm = ny.angol_szovegbol_osm("Tue 10:00-13:00, Wed Fri Sat 10:00-16:00, Thu 10:00-18:00, Sun 11:00-16:00, Mon closed")
        self.assertEqual(sav(osm, SZOMBAT), ("nyitva", ((600, 960),)))
        self.assertEqual(sav(osm, HETFO), ("zarva", ()))
        self.assertEqual(sav(osm, date(2027, 1, 17)), ("nyitva", ((660, 960),)))
        for szoveg in ["Tue-Sun", "Open only during Sun mass", "11–16 Mon to Thu, 11–18 Fri, 10–18 Sat and Sun",
                       "Opening hours for Dec and Jan: Tue-Sun 10:00-15:00, Mon closed", "", None, "Mon-Fri 9-17"]:
            self.assertIsNone(ny.angol_szovegbol_osm(szoveg), szoveg)


class WikivoyageTest(unittest.TestCase):
    def setUp(self):
        self.wv = {l.nev: l for l in h.wikivoyage_kinyer(wikitext(), MA)}

    def test_sablonok_kinyerve(self):
        self.assertEqual(len(self.wv), 25)
        a = self.wv["Artus Court"]
        self.assertEqual((a.lat, a.lon), (54.34877, 18.65337))
        self.assertIn("Dwór Artusa", a.nevek)
        self.assertEqual(a.ar, "26 zł adults, 19 zł concessions, Tu free")
        self.assertEqual(a.nyitva_kora, date(2025, 11, 14))
        self.assertTrue(a.leiras.startswith("Impressive merchants' hall"))
        self.assertNotIn("[[", self.wv["Main Town Hall"].leiras)
        self.assertIsNone(self.wv["Maiden in the window"].lat)

    def test_ora_csak_egyertelmuen_az_eredeti_megmarad(self):
        u = self.wv["Uphagen House"]
        self.assertIsNotNone(u.nyitva_osm)
        for nev in ("Artus Court", "Crane over the Motława River", "St. Mary's Church", "Royal Chapel"):
            l = self.wv[nev]
            self.assertIsNone(l.nyitva_osm, nev)
            self.assertTrue(l.nyitva_eredeti, nev)
            self.assertTrue(any("ismeretlen" in j for j in l.jelzesek), nev)
        self.assertEqual(self.wv["Artus Court"].nyitva_eredeti, "Tue-Sun")

    def test_regi_adat_jelzes(self):
        self.assertTrue(self.wv["Uphagen House"].regi_adat)  # 2015
        self.assertTrue(self.wv["Main Town Hall"].regi_adat)  # 2018, hours=Tue-Sun
        self.assertFalse(self.wv["Artus Court"].regi_adat)  # 2025
        self.assertTrue(any("régi adat" in j for j in self.wv["Uphagen House"].jelzesek))
        # nincs nyitvatartás: nincs mire régi adat jelzés (a lastedit 2020, de hours üres)
        self.assertFalse(self.wv["Green Gate"].regi_adat)
        # a határ: pontosan 3 év nem régi, 3 év + 1 nap régi
        self.assertFalse(h._regi(date(2023, 12, 23), MA))
        self.assertTrue(h._regi(date(2023, 12, 22), MA))


class OsszefesulesTest(unittest.TestCase):
    def setUp(self):
        self.mind = {l.nev: l for l in mind()}

    def test_nev_egyezes_ekezet_nyelv_kisbetu(self):
        self.assertTrue(h.nev_egyezik(["Dwór Artusa"], ["DWOR ARTUSA"]))
        self.assertTrue(h.nev_egyezik(["Ratusz Głównego Miasta", "Museum of Gdansk"], ["Main Town Hall", "Ratusz Glownego Miasta"]))
        self.assertTrue(h.nev_egyezik(["Katownia"], ["Katownia", "Prison Tower and Torture Chamber"]))
        self.assertFalse(h.nev_egyezik(["Muzeum Bursztynu"], ["Muzeum Poczty Polskiej"]))
        self.assertFalse(h.nev_egyezik(["Muzeum"], ["Muzeum Bursztynu"]))

    def test_150_meter_hatar(self):
        osm = h.osm_kinyer({"elements": [{"type": "node", "id": 1, "lat": 54.0, "lon": 18.0, "tags": {"name": "Ratusz", "tourism": "museum"}}]}, MA)
        fok = 1 / 111195  # ~1 m szélességi fokban
        for tav, egyesul in ((140, True), (160, False)):
            wv = [replace(osm[0], nevek=("Ratusz",), forrasok=("wikivoyage",), lat=54.0 + tav * fok, nev="Ratusz")]
            ered = h.osszefesul(osm, wv, MA)
            self.assertEqual(len(ered), 1 if egyesul else 2, tav)

    def test_egyesitett_adatok(self):
        a = self.mind["Dwór Artusa"]
        self.assertEqual(a.forrasok, ("osm", "wikivoyage"))
        self.assertEqual(a.ar, "26 zł adults, 19 zł concessions, Tu free")
        self.assertEqual(self.mind["Ratusz Głównego Miasta"].nyitva_forras, "osm")
        self.assertEqual(len(mind()), 77)

    def test_ellentmondo_nyitvatartas_frissebb_nyer_jelolve(self):
        u = self.mind["Dom Uphagena"]
        self.assertTrue(u.nyitva_ellentmondas)
        self.assertEqual(u.nyitva_forras, "osm")  # az OSM-nek nincs dátuma, a Wikivoyage 2015-ös
        self.assertTrue(any("eltér" in j for j in u.jelzesek))
        o = h.osm_kinyer({"elements": [{"type": "node", "id": 1, "lat": 54.0, "lon": 18.0,
                                         "tags": {"name": "Ratusz", "opening_hours": "Mo-Su 10:00-18:00"}}]}, MA)[0]
        w = replace(o, forrasok=("wikivoyage",), nyitva_forras="wikivoyage", nyitva_osm="Mo-Su 09:00-12:00", nyitva_eredeti="x",
                    nyitva_kora=date(2026, 6, 1))
        egy = h.osszefesul([o], [w], MA)[0]
        self.assertEqual((egy.nyitva_forras, egy.nyitva_osm, egy.nyitva_ellentmondas), ("wikivoyage", "Mo-Su 09:00-12:00", True))
        regi = replace(w, nyitva_kora=date(2019, 1, 1))
        egy = h.osszefesul([o], [regi], MA)[0]
        self.assertEqual((egy.nyitva_forras, egy.nyitva_ellentmondas), ("osm", True))
        # két dátum: a későbbi nyer
        o2 = replace(o, nyitva_kora=date(2026, 9, 1))
        self.assertEqual(h.osszefesul([o2], [w], MA)[0].nyitva_forras, "osm")
        self.assertEqual(h.osszefesul([o2], [replace(w, nyitva_kora=date(2026, 10, 1))], MA)[0].nyitva_forras, "wikivoyage")
        # nincs ellentmondás, ha azonos a kiértékelt nyitvatartás
        azonos = replace(w, nyitva_osm="Mo-Su 10:00-18:00")
        self.assertFalse(h.osszefesul([o], [azonos], MA)[0].nyitva_ellentmondas)

    def test_ismertseg_gdansk_a_fo_latnivalok_elol(self):
        wd = h.wikidata_kinyer(json.loads((FIX / "wikidata-gdansk.json").read_text(encoding="utf-8")))
        l = h.ismertseg_szerint(mind(), wd, "Gdańsk")
        self.assertFalse([x.nev for x in l if x.nev.endswith("in Gdańsk")])
        azon = [x.wikidata for x in l if x.wikidata]
        self.assertEqual(len(azon), len(set(azon)))  # egy hely egyszer
        f = {x.nev_helyi or x.nev: x for x in l}
        for nev in ("Bazylika Konkatedralna Wniebowzięcia Najświętszej Maryi Panny", "Muzeum II Wojny Światowej", "Ratusz Głównego Miasta"):
            self.assertEqual(f[nev].fontossag, 5, nev)
        self.assertGreaterEqual(f["Europejskie Centrum Solidarności"].fontossag, 4)
        self.assertGreater(f["Muzeum II Wojny Światowej"].fontossag, f["Brama Nizinna"].fontossag)
        self.assertLessEqual(f["Polsat Plus Arena Gdańsk"].fontossag, 2)  # 49 nyelven van róla cikk, mégsem városnéző cél
        self.assertEqual(f["Bazylika Konkatedralna Wniebowzięcia Najświętszej Maryi Panny"].nev, "Szűz Mária-templom")
        self.assertEqual(f["Muzeum II Wojny Światowej"].ido_perc, 120)
        self.assertEqual(f["Brama Wyżynna"].ido_perc, 15)
        self.assertLess(sum(x.fontossag == 5 for x in l), 10)  # az 5-ös kevés helyé

    def test_wikidata_nevekkel_nincs_ketszer_ugyanaz(self):
        wd = h.wikidata_kinyer(json.loads((FIX / "wikidata-gdansk.json").read_text(encoding="utf-8")))
        ma = date(2026, 12, 23)
        osm = h.osm_kinyer(json.loads((FIX / "osm-gdansk.json").read_text(encoding="utf-8")), ma)
        wv = h.wikivoyage_kinyer(json.loads((FIX / "wikivoyage-gdansk.json").read_text(encoding="utf-8"))["parse"]["wikitext"]["*"], ma)
        nelkul, vele = h.osszefesul(osm, wv, ma), h.osszefesul(h.nevekkel(osm, wd), wv, ma)
        self.assertLess(len(vele), len(nelkul))
        nevek = [x.nev for x in h.ismertseg_szerint(vele, wd, "Gdańsk")]
        self.assertEqual(sum("Neptun" in n for n in nevek), 1, [n for n in nevek if "Neptun" in n])

    def test_ismertseg_kisvarosban_is_van_kiemelt_es_wikidata_nelkul_valtozatlan(self):
        kis = [h.Latnivalo(f"H{i}", 47.0, 19.0, "latnivalo", wikidata=f"Q{i}") for i in range(4)]
        l = h.ismertseg_szerint(kis, {"Q0": (6, "", ""), "Q1": (2, "", ""), "Q2": (0, "", "")})
        self.assertEqual([x.fontossag for x in l], [5, 3, 1, 1])
        self.assertEqual(h.ismertseg_szerint(kis, {}), kis)

    def test_fontossag(self):
        egyszeru = h.Latnivalo("x", 1.0, 1.0, "emlekmu", forrasok=("osm",))
        self.assertEqual(h.fontossag(egyszeru), 1)
        self.assertEqual(h.fontossag(replace(egyszeru, forrasok=("osm", "wikivoyage"))), 3)
        self.assertEqual(h.fontossag(replace(egyszeru, wikidata="Q1")), 2)
        self.assertEqual(h.fontossag(replace(egyszeru, tipus="muzeum", wikidata="Q1", forrasok=("osm", "wikivoyage"))), 5)
        self.assertTrue(all(1 <= l.fontossag <= 5 for l in mind()))


class NapiTervIlleszkedesTest(unittest.TestCase):
    def helyek(self, nap):
        return h.hely_lista(mind(), [nap])

    def hely(self, nap, nev):
        return {x.nev: x for x in self.helyek(nap).helyek}.get(nev)

    def test_szolidaritas_es_tengereszeti_szombaton_hetfon(self):
        ecs, nmm = "Europejskie Centrum Solidarności", "Narodowe Muzeum Morskie"
        self.assertEqual(self.hely(SZOMBAT, ecs).nyitva, {5: (600, 1080)})
        self.assertEqual(self.hely(SZOMBAT, nmm).nyitva, {5: (600, 1020)})
        self.assertIsNone(self.hely(HETFO, nmm))
        self.assertIn(nmm, [k.nev for k in self.helyek(HETFO).kizart])
        self.assertEqual(self.hely(HETFO, ecs).nyitva, {0: (600, 1080)})
        self.assertEqual(self.hely(NYAR, ecs).nyitva, {2: (600, 1200)})  # május-szeptember 10-20

    def test_evszak_miatt_zart_nem_kerul_a_tervbe(self):
        nev = "Muzeum Nauki Gdańskiej"  # Apr-Sep nyitva, Oct-Mar zárva
        self.assertIsNone(self.hely(SZOMBAT, nev))
        self.assertEqual([k.ok for k in self.helyek(SZOMBAT).kizart if k.nev == nev], ["évszak miatt zárva"])
        self.assertIsNotNone(self.hely(NYAR, nev))

    def test_tobb_sav_a_leghosszabb(self):
        l = h.Latnivalo("Két sáv", 54.0, 18.0, "muzeum", nyitva_osm="Mo-Su 09:00-11:00,12:00-18:00", nyitva_forras="osm")
        self.assertEqual(h.hely_lista([l], [SZOMBAT]).helyek[0].nyitva, {5: (720, 1080)})
        ej = replace(l, nyitva_osm="Fr,Sa 20:00-03:00")  # szombaton 00-03 (pénteki átnyúlás) és 20-24: a hosszabb a 20-24
        self.assertEqual(h.hely_lista([ej], [SZOMBAT]).helyek[0].nyitva, {5: (1200, 1440)})
        # egyenlő hosszú sávoknál (00-04 és 20-24) a korábbi a determinisztikus választás; mindkettő valódi nyitvatartás
        egyenlo = h.hely_lista([replace(l, nyitva_osm="Fr,Sa 20:00-04:00")], [SZOMBAT]).helyek[0].nyitva
        self.assertEqual(egyenlo, {5: (0, 240)})

    def test_ismeretlen_es_kulteri(self):
        ism = h.Latnivalo("Ismeretlen", 54.0, 18.0, "muzeum", nyitva_eredeti="Tue-Sun")
        kul = h.Latnivalo("Szobor", 54.0, 18.0, "emlekmu")
        hl = {x.nev: x for x in h.hely_lista([ism, kul], [SZOMBAT]).helyek}
        self.assertIsNone(hl["Ismeretlen"].nyitva)
        self.assertEqual(hl["Szobor"].nyitva, "kulter")

    def teljes_terv(self, nap):
        mn = mind()
        lista = self.helyek(nap)
        terv = napiterv.tervez(lista.helyek, [napiterv.Nap(nap)], tempo="kozepes")
        return mn, lista, terv

    def test_teljes_napi_terv_nincs_zart_hely(self):
        for nap in (SZOMBAT, HETFO, NYAR):
            mn, lista, terv = self.teljes_terv(nap)
            by = {l.nev: l for l in mn}
            programok = [e for e in terv.napok[0].elemek if e.tipus == "program"]
            self.assertGreaterEqual(len(programok), 6, nap)
            for e in programok:
                l = by[e.nev]
                if l.nyitva_osm:
                    n = ny.opening_hours(l.nyitva_osm, nap)
                    self.assertEqual(n.allapot, "nyitva", (nap, e.nev))
                    self.assertTrue(any(a <= e.kezd and e.veg <= b for a, b in n.savok), (nap, e.nev, e.kezd, e.veg, n.savok))
                else:
                    self.assertTrue(e.nyitva in ("kulter", "ismeretlen"), (nap, e.nev, e.nyitva))
            if nap == HETFO:
                nevek = {e.nev for e in programok}
                self.assertFalse(nevek & {"Narodowe Muzeum Morskie", "Dom Uphagena", "Muzeum II Wojny Światowej"})

    def test_a_terv_hatarai_nap_kozben(self):
        _, _, terv = self.teljes_terv(SZOMBAT)
        for e in terv.napok[0].elemek:
            self.assertTrue(0 <= e.kezd < e.veg <= 1440)


if __name__ == "__main__":
    unittest.main()
