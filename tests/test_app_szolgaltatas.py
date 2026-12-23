"""A Wander szolgáltatás-rétege: mintákból, letiltott hálózattal."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_seged as s  # noqa: E402
from utazas_tervezo.app.szolgaltatas import Hiba, NincsMeg  # noqa: E402
from utazas_tervezo.forras import serpapi as sp  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        h = s.tiltott_halozat()
        h.start()
        self.addCleanup(h.stop)
        self.net = s.Net()
        self.sz = s.szolgaltatas(self.dir.name, net=self.net)
        self.addCleanup(self.sz.close)
        s.betolt_ajanlatok(self.sz, deals=True)

    def gdn_ut(self, utasok=()):
        return self.sz.ut_letrehoz({"ajanlat": s.GDN_AJANLAT, "utasok": list(utasok)})


class OtletTest(Case):
    def test_otletek_ar_ido_es_helyi_kisherceg(self):
        r = self.sz.otletek(max_ar=60000)
        self.assertGreater(r["db"], 5)
        gdn = next(u for u in r["utak"] if u["cel"] == "GDN" and u["oi"].startswith("2027-01-15"))
        self.assertEqual((gdn["ar"], gdn["lekerve"], gdn["ejszaka"]), (10940, s.LEKERVE, 2))
        self.assertGreater(gdn["ora"], 14)
        self.assertEqual(gdn["herceg"], [{"magyar": "kasub", "birtoklas": "megvan"}])
        self.assertEqual(gdn["fok"], 1.0)

    def test_ora_nelkuli_ajanlat_latszik_ora_nelkul(self):
        r = self.sz.otletek(max_ar=200000, limit=500)
        o = [u for u in r["utak"] if u["ora_ismeretlen"]]
        self.assertTrue(o)
        self.assertTrue(all(u["ora"] is None and u["lekerve"] for u in o))

    def test_hianyzo_homerseklet_mezo_kimarad(self):
        r = self.sz.otletek(max_ar=200000, limit=500)
        self.assertTrue(any("fok" not in u for u in r["utak"]))
        self.assertTrue(all(u["fok"] is not None for u in r["utak"] if "fok" in u))

    def test_szurok(self):
        mind = self.sz.otletek(max_ar=200000, limit=500)["db"]
        self.assertLess(self.sz.otletek(max_ar=11000, limit=500)["db"], mind)
        self.assertTrue(all(u["ejszaka"] <= 3 for u in self.sz.otletek(ej=2, max_ar=200000, limit=500)["utak"]))
        self.assertTrue(all(u["ejszaka"] >= 4 for u in self.sz.otletek(ej=4, max_ar=200000, limit=500)["utak"]))
        self.assertTrue(all(u["oi"][5:7] == "01" for u in self.sz.otletek(ho=1, max_ar=200000, limit=500)["utak"]))
        self.assertTrue(all(u["fok"] >= 15 for u in self.sz.otletek(fok=15, max_ar=200000, limit=500)["utak"]))
        kh = self.sz.otletek(rend="kh", max_ar=200000, limit=500)["utak"]
        self.assertTrue(kh and all(u["herceg"] for u in kh))
        ar = [u["ar"] for u in self.sz.otletek(rend="ar", max_ar=200000, limit=500)["utak"]]
        self.assertEqual(ar, sorted(ar))

    def test_ismeretlen_iata_a_forras_nevevel_hiba_nelkul(self):
        from utazas_tervezo.forras.ryanair import Ajanlat
        self.sz.tarolo.ajanlat_ment("ryanair", "BUD", [Ajanlat("ZZZ", "Zzyzx <b>város</b>", "xx", "2027-02-05T10:00", "2027-02-05T12:00",
                                                                "2027-02-07T20:00", "2027-02-07T22:00", 12345, "HUF", ("FR1", "FR2"),
                                                                s.LEKERVE, "FR")])
        u = next(x for x in self.sz.otletek(max_ar=200000, limit=500)["utak"] if x["cel"] == "ZZZ")
        self.assertEqual(u["varos"], "Zzyzx <b>város</b>")
        self.assertNotIn("fok", u)
        self.assertEqual(u["herceg"], [])
        self.assertEqual(self.sz.ut_letrehoz({"ajanlat": {"cel": "ZZZ", "oi": u["oi"], "vi": u["vi"]}})["cim"], "Zzyzx <b>város</b>")

    def test_hetiharom_es_mikor(self):
        h = self.sz.hetiharom()["utak"]
        self.assertTrue(1 <= len(h) <= 3)
        self.assertEqual(len({u["cel"] for u in h}), len(h))
        self.assertTrue(all(u["ora"] and u["lekerve"] for u in h))
        m = self.sz.mikor("GDN")
        self.assertTrue(m["idoszakok"])
        self.assertEqual(m["idoszakok"][0]["kulonbseg"], 0)
        with self.assertRaises(Hiba):
            self.sz.mikor("gdn; DROP")

    def test_egyik_kerdes_sem_indit_kulso_lekerest(self):
        self.sz.otletek(max_ar=50000)
        self.sz.hetiharom()
        self.sz.varosok_lista()
        self.sz.mikor("GDN")
        self.sz.allapot()
        self.assertEqual(self.net.requests, [])


class UtTest(Case):
    def test_ket_utas_es_szallas_osszege_helyes(self):
        self.sz.szemely_hozzaad({"nev": "Egyik", "gluten": True, "eletkor": 40, "tempo": "laza"})
        self.sz.szemely_hozzaad({"nev": "Másik", "gluten": False})
        idk = [u["id"] for u in self.sz.szemelyek()["szemelyek"]]
        ut = self.gdn_ut(idk)
        self.assertEqual((ut["fo"], ut["osszes"]["ossz"]), (2, 0))
        self.assertEqual(ut["osszes"]["nyitott"], ["Utazás", "Szállás", "Napok"])
        self.assertEqual(ut["tempo"], "laza")
        ut = self.sz.valaszt(ut["id"], {"resz": "ut", "igen": True})
        self.assertEqual(ut["osszes"]["ossz"], 2 * 10940)
        ut = self.sz.valaszt(ut["id"], {"resz": "szallas", "igen": True, "ar": "60 000 Ft", "nev": "Saját", "link": "https://pelda.example/x"})
        self.assertEqual(ut["osszes"]["ossz"], 2 * 10940 + 60000)
        self.assertEqual(ut["osszes"]["nyitott"], ["Napok"])
        self.assertEqual(ut["reszek"]["szallas"]["ar_ideje"], s.LEKERVE)
        ut = self.sz.valaszt(ut["id"], {"resz": "szallas", "igen": False})  # a "Módosítom": nem számít bele
        self.assertEqual(ut["osszes"]["ossz"], 2 * 10940)
        self.assertEqual(ut["reszek"]["szallas"]["ar"], 60000)

    def test_ugyanarra_az_utra_nem_keszul_masodik(self):
        a, b = self.gdn_ut(), self.gdn_ut()
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(len(self.sz.utak()["utak"]), 1)

    def test_szallas_ar_ellenorzes(self):
        ut = self.gdn_ut()
        for rossz in (None, "", "abc", 5, -3, "1e9", True):
            with self.assertRaises(Hiba, msg=str(rossz)):
                self.sz.valaszt(ut["id"], {"resz": "szallas", "igen": True, "ar": rossz})
        with self.assertRaises(Hiba):
            self.sz.valaszt(ut["id"], {"resz": "szallas", "igen": True, "ar": 60000, "link": "javascript:alert(1)"})
        with self.assertRaises(Hiba):
            self.sz.valaszt(ut["id"], {"resz": "szallas", "igen": True, "ar": 60000, "link": "http://nem-https.example"})

    def test_ujraindits_utan_az_ut_megvan(self):
        ut = self.gdn_ut()
        self.sz.valaszt(ut["id"], {"resz": "ut", "igen": True})
        self.sz.valaszt(ut["id"], {"resz": "szallas", "igen": True, "ar": 45000})
        self.sz.fix_hozzaad(ut["id"], {"nev": "Koncert", "nap": "2027-01-16", "kezd": "15:00", "veg": "17:00"})
        elotte = self.sz.ut_reszletek(ut["id"])
        self.sz.close()
        masik = s.szolgaltatas(self.dir.name, net=self.net)
        self.addCleanup(masik.close)
        self.assertEqual(masik.ut_reszletek(ut["id"]), elotte)
        self.assertEqual([u["id"] for u in masik.utak()["utak"]], [ut["id"]])

    def test_ismeretlen_ut_404(self):
        for f in (self.sz.ut_reszletek, self.sz.napok, self.sz.etel, self.sz.herceg, self.sz.szallas, self.sz.ma_nezet,
                  self.sz.csomag_lista, self.sz.ut_archival):
            with self.assertRaises(NincsMeg):
                f(999)
        self.assertEqual(self.net.requests, [])

    def test_archival_nem_torles(self):
        ut = self.gdn_ut()
        self.sz.ut_archival(ut["id"])
        self.assertEqual(self.sz.utak()["utak"], [])
        self.assertEqual(self.sz.tarolo.conn.execute("SELECT COUNT(*) FROM ut").fetchone()[0], 1)

    def test_kezi_ut_es_ellenorzesek(self):
        ut = self.sz.ut_letrehoz({"cel": "GDN", "erkezes": "2027-01-15T12:15", "hazaindulas": "2027-01-17T11:55",
                                  "szallas": {"ar": 50000, "nev": "Pelda"}})
        self.assertTrue(ut["reszek"]["ut"]["kesz"] and ut["reszek"]["szallas"]["kesz"])
        self.assertEqual(ut["osszes"]["ismeretlen_ar"], ["Utazás"])  # a jegy ára ismeretlen: nem becsüljük
        self.assertEqual(ut["osszes"]["ossz"], 50000)
        for rossz in ({"cel": "Gdansk", "erkezes": "2027-01-15T12:15", "hazaindulas": "2027-01-17T11:55"},
                      {"cel": "GDN", "erkezes": "2027-01-17T12:15", "hazaindulas": "2027-01-15T11:55"},
                      {"cel": "GDN", "erkezes": "x", "hazaindulas": "2027-01-15T11:55"},
                      {"cel": "GDN", "erkezes": "2027-01-15T12:15", "hazaindulas": "2027-03-17T11:55"}):
            with self.assertRaises(Hiba):
                self.sz.ut_letrehoz(rossz)

    def test_fix_program_szabalyok(self):
        ut = self.gdn_ut()
        i = ut["id"]
        ut = self.sz.fix_hozzaad(i, {"nev": "<i>Koncert</i>", "nap": "2027-01-16", "kezd": "15:00", "veg": "17:00"})
        self.assertEqual(ut["fixek"][0]["nev"], "<i>Koncert</i>")
        for rossz, reszlet in (({"nap": "2027-01-16", "kezd": "16:00", "veg": "18:00"}, "fix"),
                               ({"nap": "2027-01-16", "kezd": "18:00", "veg": "17:00"}, "vége"),
                               ({"nap": "2027-01-15", "kezd": "12:30", "veg": "14:00"}, "legkorábban"),
                               ({"nap": "2027-01-17", "kezd": "08:00", "veg": "10:00"}, "legkésőbb"),
                               ({"nap": "2027-02-01", "kezd": "10:00", "veg": "11:00"}, "utazás napjai")):
            with self.assertRaises(Hiba) as c:
                self.sz.fix_hozzaad(i, {"nev": "X", **rossz})
            self.assertIn(reszlet, c.exception.uzenet)
        ut = self.sz.fix_ki(i, ut["fixek"][0]["id"])
        self.assertEqual(ut["fixek"], [])
        with self.assertRaises(NincsMeg):
            self.sz.fix_ki(i, 12345)


class KulsoTest(Case):
    def test_szallas_egy_hivas_masodszor_gyorsitotarbol(self):
        ut = self.gdn_ut()
        for _ in range(1):
            elotte = self.sz.keret()["serpapi_maradek"]
        r1 = self.sz.szallas(ut["id"])
        sp_kerelek = self.net.kerelek("serpapi.com")
        self.assertEqual(len(sp_kerelek), 1)
        q = dict(__import__("urllib.parse").parse.parse_qsl(__import__("urllib.parse").parse.urlsplit(sp_kerelek[0].url).query))
        self.assertEqual((q["engine"], q["adults"], q["check_in_date"], q["check_out_date"], q["q"]),
                         ("booking", "1", "2027-01-15", "2027-01-17", "Gdańsk"))
        self.assertEqual(r1["keret"]["maradek"], elotte - 1)
        self.assertEqual([j["kategoria"] for j in r1["javaslatok"]], ["legolcsobb", "legjobb_helyen", "legjobb_arany"])
        for j in r1["javaslatok"]:
            self.assertTrue(j["indok"] and j["lekerve"])
            self.assertEqual(j["fizetendo"], j["ar"] + (j["ado"] or 0))
        r2 = self.sz.szallas(ut["id"])
        self.assertEqual(len(self.net.kerelek("serpapi.com")), 1)  # másodszorra gyorsítótárból
        self.assertEqual(r2["javaslatok"], r1["javaslatok"])
        self.assertEqual(r2["keret"]["maradek"], elotte - 1)

    def test_szallas_adag_a_letszamhoz_igazodik_nev_nelkul(self):
        self.sz.szemely_hozzaad({"nev": "Titkos Név", "eletkor": 33, "gluten": True})
        self.sz.szemely_hozzaad({"nev": "Másik Név"})
        ut = self.gdn_ut([u["id"] for u in self.sz.szemelyek()["szemelyek"]])
        self.sz.szallas(ut["id"])
        self.sz.jarat(ut["id"])
        for r in self.net.kerelek("serpapi.com"):
            url = r.url
            self.assertNotIn("Titkos", url)
            self.assertNotIn("33", dict(__import__("urllib.parse").parse.parse_qsl(__import__("urllib.parse").parse.urlsplit(url).query)).get("adults", ""))
        adults = [dict(__import__("urllib.parse").parse.parse_qsl(__import__("urllib.parse").parse.urlsplit(r.url).query))["adults"]
                  for r in self.net.kerelek("serpapi.com")]
        self.assertEqual(adults, ["2", "2"])

    def test_kulcs_nelkul_indul_es_ertheto_jelzes(self):
        sz = s.szolgaltatas(self.dir.name + "/masik", net=self.net, kulcs=False)
        self.addCleanup(sz.close)
        s.betolt_ajanlatok(sz)
        self.assertFalse(sz.allapot()["kulcs"])
        ut = sz.ut_letrehoz({"ajanlat": s.GDN_AJANLAT})
        r = sz.szallas(ut["id"])
        self.assertFalse(r["elerheto"])
        self.assertIn("kulcs nélkül", r["uzenet"])
        self.assertFalse(sz.jarat(ut["id"])["elerheto"])
        self.assertEqual(self.net.kerelek("serpapi.com"), [])
        self.assertIn("booking", ut["linkek"]["booking"])  # a link-alapú keresés kulcs nélkül is megvan

    def test_jarat_arsav_es_havi_keret_elfogyta(self):
        ut = self.gdn_ut()
        r = self.sz.jarat(ut["id"])
        self.assertTrue(r["elerheto"] and r["jaratok"])
        self.sz.sp_forras.quota.halt("teszt")
        r = self.sz.szallas(self.gdn_ut()["id"])
        self.assertFalse(r["elerheto"])
        self.assertEqual(r["keret"]["maradek"], 0)

    def test_szerver_hiba_nem_szivarogtatja_a_kulcsot(self):
        self.net.status["serpapi.com"] = 500
        ut = self.gdn_ut()
        with self.assertRaises(Hiba) as c:
            self.sz.szallas(ut["id"])
        self.assertEqual(c.exception.status, 502)
        self.assertNotIn(s.KULCS, c.exception.uzenet)


class NapokTest(Case):
    def setUp(self):
        super().setUp()
        self.ut = self.gdn_ut()
        self.i = self.ut["id"]

    def elemek(self, t, nap):
        return next(n for n in t["napok"] if n["datum"] == nap)["elemek"]

    def test_terv_alapok_es_forras_egyszer(self):
        t = self.sz.napok(self.i)
        self.assertEqual([n["datum"] for n in t["napok"]], ["2027-01-15", "2027-01-16", "2027-01-17"])
        self.assertTrue(t["latnivalok_db"] > 5)
        progs = [e for n in t["napok"] for e in n["elemek"] if e["tipus"] == "program"]
        self.assertTrue(progs)
        # átfedés nincs, nyitvatartás-jelölés megvan
        for n in t["napok"]:
            sor = [e for e in n["elemek"] if e.get("kezd") and e.get("veg") and e["tipus"] not in ("szabad",)]
            for a, b in zip(sor, sor[1:]):
                self.assertLessEqual(a["veg"], b["kezd"], (a, b))
        n_osm = len(self.net.kerelek("overpass-api.de"))
        self.sz.napok(self.i)
        self.assertEqual(len(self.net.kerelek("overpass-api.de")), n_osm)  # 30 napos gyorsítótár

    def test_erkezes_es_hazaindulas_szabaly(self):
        t = self.sz.napok(self.i)
        elso = self.elemek(t, "2027-01-15")
        self.assertEqual(elso[0]["tipus"], "erkezes")
        self.assertTrue(all(e["kezd"] >= "13:15" for e in elso if e["tipus"] in ("program", "etkezes", "fix")))  # érkezés 12:15 + 1 óra
        utolso = self.elemek(t, "2027-01-17")
        self.assertTrue(all(e["veg"] <= "09:55" for e in utolso if e["tipus"] in ("program", "etkezes", "fix")))  # 11:55 - 2 óra
        self.assertEqual(utolso[-1]["tipus"], "indulas")

    def test_fix_esemeny_helye_marad_es_semmi_nem_fedi(self):
        self.sz.fix_hozzaad(self.i, {"nev": "Koncert", "nap": "2027-01-16", "kezd": "15:00", "veg": "17:00"})
        t = self.sz.napok(self.i, "feszes")
        sz = self.elemek(t, "2027-01-16")
        fix = next(e for e in sz if e["tipus"] == "fix")
        self.assertEqual((fix["kezd"], fix["veg"], fix["sajat"]), ("15:00", "17:00", True))
        for e in sz:
            if e is not fix and e["tipus"] in ("program", "etkezes"):
                self.assertTrue(e["veg"] <= "15:00" or e["kezd"] >= "17:00", e)
        self.assertEqual(self.sz.ut_reszletek(self.i)["tempo"], "feszes")  # a tempó az úthoz mentődik

    def test_repteri_ut_es_a_gep_nem_kesheto_le(self):
        """Élő próba, 2026-12-23: 11:55-ös géphez 9:20-ig várost nézett, a 64 perces reptéri utat nem számolta."""
        t = self.sz.napok(self.i)
        elso, utolso = self.elemek(t, "2027-01-15"), self.elemek(t, "2027-01-17")
        be = next(e for e in elso if e["tipus"] == "repter")
        self.assertEqual((be["nev"], be["kezd"]), ("Repülőtér → belváros", "12:45"))  # 12:15 + 30 perc kiszállás
        self.assertIn("becslés", be["leiras"])  # elérhetőség nélkül nincs menetrend: jelölve
        p = lambda x: int(x[:2]) * 60 + int(x[3:])
        elso_program = next(e for e in elso if e["tipus"] in ("program", "etkezes"))
        self.assertGreaterEqual(p(elso_program["kezd"]), p(be["kezd"]) + be["perc"] + 15)
        ki = next(e for e in utolso if e["tipus"] == "repter")
        self.assertEqual(p(ki["kezd"]) + ki["perc"], p("11:55") - 120)  # két órával indulás előtt kint
        for e in utolso:
            if e["tipus"] in ("program", "etkezes"):
                self.assertLessEqual(p(e["veg"]), p(ki["kezd"]))

    def test_ismeretlen_helyu_latnivalo_es_stadion_nem_kerul_a_tervbe(self):
        """Élő próba: a stadion (49 nyelvű Wikipédia-cikk, koordináta nélkül) '10 perc gyalog' jelzéssel a tervbe került."""
        t = self.sz.napok(self.i)
        for n in t["napok"]:
            for e in n["elemek"]:
                if e["tipus"] == "program":
                    self.assertIsNotNone(e.get("lat"), e["nev"])
                    self.assertNotIn("Stadion", e["nev"])

    def test_a_leghiresebb_helyek_bekerulnek(self):
        nevek = [e["nev"] for n in self.sz.napok(self.i)["napok"] for e in n["elemek"] if e["tipus"] == "program"]
        self.assertIn("Museum of the Second World War", nevek)
        self.assertTrue(any("Mária" in n for n in nevek), nevek)

    def test_menetrend_csak_a_tervbe_kerult_hosszu_utakhoz(self):
        hivas = []

        class Kozl:
            aktiv = True

            def utido_fuggveny(self, nap, perc):
                def f(a, b):
                    hivas.append((a.nev, b.nev))
                    return 44, "S1 vonat, 44 perc"
                return f
        with mock.patch.object(type(self.sz), "_r", lambda x, r=self.sz._r(): mock.Mock(wraps=r, lek=r.lek, kozl=Kozl())):
            t = self.sz.napok(self.i)
        self.assertLessEqual(len(hivas), 12)  # legfeljebb 10 + a két reptéri út
        self.assertEqual(len(hivas), len(set(hivas)))  # ugyanazt kétszer nem kéri
        self.assertEqual(next(e for e in self.elemek(t, "2027-01-15") if e["tipus"] == "repter")["leiras"], "S1 vonat, 44 perc")

    def test_antikvarium_helykent_kerul_a_tervbe(self):
        h = self.sz.herceg(self.i)
        a = h["antikvariumok"][0]
        self.sz.valaszt(self.i, {"resz": "antik", "igen": True, "azon": a["azon"], "nev": a["nev"], "cim": a["cim"], "lat": a["lat"], "lon": a["lon"]})
        t = self.sz.napok(self.i, "laza")
        nevek = [e["nev"] for n in t["napok"] for e in n["elemek"]] + t["kimaradt"]
        self.assertIn(a["nev"] + " (Kis herceg)", nevek)
        e = next(e for n in t["napok"] for e in n["elemek"] if e["nev"].endswith("(Kis herceg)"))
        self.assertTrue(e["ismeretlen_nyitva"])  # az ismeretlen nyitvatartás jelölve
        self.assertTrue(self.sz.herceg(self.i)["antikvariumok"][0]["a_tervben"])
        ut = self.sz.valaszt(self.i, {"resz": "antik", "igen": False, "azon": a["azon"]})
        self.assertEqual(ut["antik"], [])

    def test_etkezesnel_legkozelebbi_jelolt_szinttel_es_figyelmeztetessel(self):
        t = self.sz.napok(self.i)
        etk = [e for n in t["napok"] for e in n["elemek"] if e["tipus"] == "etkezes"]
        self.assertTrue(etk)
        for e in etk:
            j = e["etel"]
            self.assertTrue(j["figyelmeztetes"])
            self.assertEqual(j["szint_max"], 4)
            self.assertGreaterEqual(j["szint"], 2)

    def test_radar_nelkul_terv_megy_jelolt_nelkul(self):
        sz = s.szolgaltatas(self.dir.name + "/r", net=self.net, radar=False)
        self.addCleanup(sz.close)
        s.betolt_ajanlatok(sz)
        t = sz.napok(sz.ut_letrehoz({"ajanlat": s.GDN_AJANLAT})["id"])
        self.assertFalse(t["radar"]["elerheto"])
        self.assertTrue(all(e["etel"] is None for n in t["napok"] for e in n["elemek"] if e["tipus"] == "etkezes"))

    def test_forras_hiba_jelezve_a_terv_marad(self):
        self.net.status["overpass-api.de"] = 504
        t = self.sz.napok(self.i)
        self.assertIn("osm", t["jelzesek"])
        self.assertTrue(t["napok"])

    def test_ora_nelkuli_ajanlat_jelzi_az_ismeretlen_idopontot(self):
        u = next(x for x in self.sz.otletek(max_ar=200000, limit=500)["utak"] if x["ora_ismeretlen"])
        ut = self.sz.ut_letrehoz({"ajanlat": {"cel": u["cel"], "oi": u["oi"], "vi": u["vi"]}})
        self.assertTrue(ut["ora_ismeretlen"])
        self.assertIsNone(ut["ora"])

    def test_ma_nezet(self):
        ora = s.Ora(datetime(2027, 1, 16, 11, 0, tzinfo=timezone.utc))
        sz = s.szolgaltatas(self.dir.name, net=self.net, ora=ora)
        self.addCleanup(sz.close)
        m = sz.ma_nezet(self.i)
        self.assertTrue(m["ut_napja"])
        self.assertEqual(m["most"], "2027-01-16T12:00")  # Varsó: UTC+1
        self.assertEqual(m["kartya"]["code"], "PL")
        self.assertTrue(m["kartya"]["helyi"] and m["kartya"]["ellenorizetlen"])
        self.assertTrue(sz.utak()["utak"][0]["ma_van"])


class EtelHercegTest(Case):
    def setUp(self):
        super().setUp()
        self.i = self.gdn_ut()["id"]

    def test_etel_szint_es_figyelmeztetes_egyutt(self):
        r = self.sz.etel(self.i)
        self.assertTrue(r["elerheto"])
        self.assertEqual([h["nev"] for h in r["helyek"]][0], "Chleb z Natury")  # 4. szint elöl
        for h in r["helyek"]:
            self.assertTrue(h["figyelmeztetes"] and 0 <= h["szint"] <= h["szint_max"] == 4)
        self.assertIn("ellenőrzése szükséges", r["felirat"])
        self.assertEqual(r["kartya"]["code"], "PL")

    def test_etel_radar_hianyaban_ertheto_jelzes_es_nincs_potlas(self):
        sz = s.szolgaltatas(self.dir.name + "/r", net=self.net, radar=False)
        self.addCleanup(sz.close)
        s.betolt_ajanlatok(sz)
        i = sz.ut_letrehoz({"ajanlat": s.GDN_AJANLAT})["id"]
        n = len(self.net.requests)
        r = sz.etel(i)
        self.assertFalse(r["elerheto"])
        self.assertIn("nincs beállítva", r["uzenet"])
        self.assertNotIn("helyek", r)
        self.assertEqual(len(self.net.requests), n)
        self.net.status["radar.example.test"] = 404
        r = self.sz.etel(self.i)
        self.assertFalse(r["elerheto"])
        self.assertIn("404", r["uzenet"])

    def test_herceg_valtozat_birtoklas_es_boltok(self):
        h = self.sz.herceg(self.i)
        self.assertEqual([(v["magyar"], v["birtoklas"]) for v in h["valtozatok"]], [("kasub", "megvan")])
        self.assertTrue(h["antikvariumok"] and h["konyvesboltok"])
        self.assertTrue(all(b["nyitva"] is None and b["tavolsag_km"] < 30 for b in h["antikvariumok"]))
        d = [b["tavolsag_km"] for b in h["antikvariumok"]]
        self.assertEqual(d, sorted(d))
        kerelek = [dict(__import__("urllib.parse").parse.parse_qsl(__import__("urllib.parse").parse.urlsplit(r.url).query)) for r in self.net.kerelek("photon.komoot.io")]
        self.assertEqual(sorted(k["q"] for k in kerelek), ["antykwariat Gdańsk", "księgarnia Gdańsk"])

    def test_herceg_katalogus_nelkul_nincs_hianyzik_felirat(self):
        sz = s.szolgaltatas(self.dir.name + "/k", net=self.net, katalogus=False)
        self.addCleanup(sz.close)
        s.betolt_ajanlatok(sz)
        h = sz.herceg(sz.ut_letrehoz({"ajanlat": s.GDN_AJANLAT})["id"])
        self.assertEqual(h["valtozatok"], [])
        self.assertFalse(h["katalogus"])
        # ha nincs egy példány sem megjelölve, minden "ismeretlen", nem "hiányzik"
        sz2 = s.szolgaltatas(self.dir.name + "/k2", net=self.net, katalogus=False)
        sz2._katalogus = [{"language_name": "Kashubian", "region": "x", "script": "Latn", "owned": False}]
        self.addCleanup(sz2.close)
        s.betolt_ajanlatok(sz2)
        h2 = sz2.herceg(sz2.ut_letrehoz({"ajanlat": s.GDN_AJANLAT})["id"])
        self.assertEqual([v["birtoklas"] for v in h2["valtozatok"]], ["ismeretlen"])

    def test_csomag_pipak(self):
        c = self.sz.csomag_lista(self.i)
        item = c["csomag"]["categories"][0]["items"][0]
        self.assertFalse(item["kesz"])
        c = self.sz.csomag_pipa(self.i, {"id": item["id"], "kesz": True})
        self.assertTrue(c["csomag"]["categories"][0]["items"][0]["kesz"])
        c = self.sz.csomag_pipa(self.i, {"id": item["id"], "kesz": False})
        self.assertFalse(c["csomag"]["categories"][0]["items"][0]["kesz"])
        with self.assertRaises(NincsMeg):
            self.sz.csomag_pipa(self.i, {"id": "nincs-ilyen", "kesz": True})



class JeloltTest(unittest.TestCase):
    """Élőben (2026-12-23) vacsorára süteményes kávézót ajánlott, mert az volt közelebb."""

    def test_etkezesre_meleg_etelt_ado_hely_ha_van(self):
        def hely(nev, tipus, lat):
            return {"nev": nev, "tipus": tipus, "lat": lat, "lon": 18.65, "szint": 2, "szint_max": 4, "jelentes": "x", "figyelmeztetes": "⚠"}
        kavezo, etterem = hely("Kávézó", "cafe", 54.3501), hely("Étterem", "restaurant", 54.3560)
        with tempfile.TemporaryDirectory() as d:
            sz = s.szolgaltatas(d)
            self.addCleanup(sz.close)
            self.assertEqual(sz._jelolt([kavezo, etterem], (54.35, 18.65))["nev"], "Étterem")
            self.assertEqual(sz._jelolt([kavezo], (54.35, 18.65))["nev"], "Kávézó")  # ha más nincs, látszik, a típusával
            self.assertIsNone(sz._jelolt([], (54.35, 18.65)))


if __name__ == "__main__":
    unittest.main()
