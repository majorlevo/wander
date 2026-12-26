"""Idő és ruha: előrejelzés/szokásos határa, hiányzó adatok, kategóriák, réteg-tábla, csomaglista, forráshiba, adatvédelem. Hálózat nélkül."""
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_seged as s  # noqa: E402
from home_common import fetch as ft  # noqa: E402
from utazas_tervezo import idonezet as iv, ruha  # noqa: E402
from utazas_tervezo.app import api as ap  # noqa: E402

HOSTOK = {"api.open-meteo.com", "air-quality-api.open-meteo.com", "archive-api.open-meteo.com"}
MEZO_ALAP = {"temperature_2m_max": 8.0, "temperature_2m_min": 2.0, "precipitation_probability_max": 10, "precipitation_sum": 0.0,
             "snowfall_sum": 0.0, "wind_speed_10m_max": 10.0, "wind_gusts_10m_max": 20.0, "uv_index_max": 1.0,
             "apparent_temperature": 4.0, "precipitation_probability": 10, "uv_index": 0.5, "european_aqi": 15,
             "pm2_5": 6.0, "ozone": 40.0, **{p: 0.0 for p in iv.POLLEN}}


class Meteo(s.Net):
    """Kitalált Open-Meteo: a kért időszakra és mezőkre válaszol; `ertek` felülírható, `hossz` rövidítheti az előrejelzést."""

    def __init__(self, ora, **ertek):
        super().__init__()
        self.ora, self.ertek, self.hossz = ora, {**MEZO_ALAP, **ertek}, {}

    def __call__(self, req):
        u = urlsplit(req.url)
        if u.hostname not in HOSTOK:
            return super().__call__(req)
        self.requests.append(req)
        st = self.status.get(u.hostname, 200)
        if st != 200:
            return ft.RawResponse(st, {}, b"{}")
        q = dict(parse_qsl(u.query))
        if "start_date" in q:
            a, b = date.fromisoformat(q["start_date"]), date.fromisoformat(q["end_date"])
        else:
            a = self.ora().date()
            b = a + timedelta(days=self.hossz.get(u.hostname, int(q["forecast_days"])) - 1)
        napok = [a + timedelta(days=i) for i in range((b - a).days + 1)]
        adat = {}
        for blokk, idok in (("daily", [d.isoformat() for d in napok]),
                            ("hourly", [f"{d.isoformat()}T{h:02d}:00" for d in napok for h in range(24)])):
            if blokk in q:
                adat[blokk] = {"time": idok, **{m: [self.ertek[m]] * len(idok) for m in q[blokk].split(",")}}
        return ft.RawResponse(200, {"content-type": "application/json"}, json.dumps(adat).encode())


class Alap(unittest.TestCase):
    MA = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        h = s.tiltott_halozat()
        h.start()
        self.addCleanup(h.stop)
        self.ora = s.Ora(self.MA)
        self.net = Meteo(self.ora)
        self.sz = s.szolgaltatas(self.dir.name, net=self.net, ora=self.ora)
        self.addCleanup(self.sz.close)

    def ut(self, erk, haza, cel="GDN"):
        return self.sz.ut_letrehoz({"cel": cel, "erkezes": f"{erk}T10:00", "hazaindulas": f"{haza}T18:00"})["id"]

    def csomag(self, i):
        c = self.sz.csomag_lista(i)
        return c, {t["id"]: t for k in c["csomag"]["categories"] for t in k["items"]}


class HatarTest(Alap):
    def test_elorejelzes_es_szokasos_napra_pontosan(self):
        d = self.sz.idojaras(self.ut("2027-01-05", "2027-01-10"))
        tipus = {n["datum"]: n["tipus"] for n in d["napok"]}
        self.assertEqual(tipus["2027-01-07"], "elorejelzes")  # ma + 15: a 16. nap
        self.assertEqual(tipus["2027-01-08"], "szokasos")
        sz = d["napok"][-1]
        self.assertIsNone(sz["eso_mm"])
        self.assertEqual(sz["eso_esely"], 0)
        self.assertIsNone(sz["ablak"])
        archiv = [dict(parse_qsl(urlsplit(r.url).query)) for r in self.net.kerelek("archive-api.open-meteo.com")]
        self.assertEqual([(q["start_date"], q["end_date"]) for q in archiv],  # 2026 januárja teljes, ±5 nap, 3 év
                         [("2025-12-31", "2026-01-15"), ("2024-12-31", "2025-01-15"), ("2023-12-31", "2024-01-15")])

    def test_ut_a_maban_nem_ker_multat_a_mult_napja_elmult(self):
        d = self.sz.idojaras(self.ut("2026-12-22", "2026-12-24"))
        self.assertEqual([n["tipus"] for n in d["napok"]], ["elmult", "elorejelzes", "elorejelzes"])
        self.assertEqual(self.net.kerelek("archive-api.open-meteo.com"), [])

    def test_elmult_ut_nem_indit_kerest(self):
        d = self.sz.idojaras(self.ut("2026-12-10", "2026-12-12"))
        self.assertEqual({n["tipus"] for n in d["napok"]}, {"elmult"})
        self.assertIsNone(d["osszegzes"])
        self.assertEqual(self.net.requests, [])

    def test_idozona_a_varos_napja_szamit(self):
        self.ora.now = datetime(2026, 12, 23, 23, 30, tzinfo=timezone.utc)
        d = self.sz.idojaras(self.ut("2026-12-23", "2026-12-24"))  # Gdańskban már 24-e van
        self.assertEqual(d["ma"], "2026-12-24")
        self.assertEqual(d["napok"][0]["tipus"], "elmult")

    def test_multbeli_ablakok_csak_lezart_idoszak(self):
        a = iv.mult_ablakok(date(2027, 12, 20), date(2027, 12, 24), date(2026, 12, 23))
        self.assertEqual([x[0] for x in a], [2, 3, 4])
        self.assertEqual(iv.mult_ablakok(date(2028, 2, 29), date(2028, 2, 29), date(2027, 12, 1))[0][1], date(2027, 2, 23))


class HianyTest(Alap):
    def test_none_nem_nulla_es_a_pollen_hianya_nincs_adat(self):
        self.net.ertek.update({p: None for p in iv.POLLEN})
        self.net.ertek.update(precipitation_probability_max=None, uv_index_max=None, wind_speed_10m_max=None, pm2_5=None)
        n = self.sz.idojaras(self.ut("2026-12-24", "2026-12-25"))["napok"][0]
        self.assertEqual((n["eso_esely"], n["uv"], n["szel"], n["levego"]["pm25"]), (None, None, None, None))
        self.assertEqual(n["pollen"], {"allapot": "nincs_adat", "fajok": []})

    def test_hianyzo_elorejelzesu_nap_szokasosbol_jon(self):
        self.net.hossz["api.open-meteo.com"] = 3
        d = self.sz.idojaras(self.ut("2026-12-24", "2026-12-27"))
        self.assertEqual([n["tipus"] for n in d["napok"]], ["elorejelzes", "elorejelzes", "szokasos", "szokasos"])

    def test_semmi_adat(self):
        self.net.ertek.update(temperature_2m_max=None, temperature_2m_min=None)
        d = self.sz.idojaras(self.ut("2026-12-24", "2026-12-25"))
        self.assertEqual({n["tipus"] for n in d["napok"]}, {"nincs"})
        self.assertIsNone(d["osszegzes"])

    def test_szamottevo_pollen_es_ablak(self):
        self.net.ertek.update(grass_pollen=60.0, uv_index=8.0, uv_index_max=8.0)
        n = self.sz.idojaras(self.ut("2026-12-24", "2026-12-24"))["napok"][0]
        self.assertEqual(n["pollen"]["fajok"], [{"nev": "pázsitfű", "szint": "magas"}])
        self.assertIsNone(n["ablak"])  # egész nap erős: nincs mit ajánlani
        self.assertEqual(n["uv"]["kerulendo"], [0, 24])

    def test_ablak(self):
        ido = {"apparent_temperature": {h: 20.0 for h in range(24)}, "uv_index": {h: 7.0 if 11 <= h < 16 else 1.0 for h in range(24)}}
        self.assertEqual(iv.legjobb_ablak(ido, {}), {"tol": 16, "ig": 21, "miert": ["erős napsütés"]})
        self.assertIsNone(iv.legjobb_ablak({"apparent_temperature": ido["apparent_temperature"]}, {}))


class KategoriaTest(unittest.TestCase):
    def test_uv_who_hatarok(self):
        for x, k in ((0, "alacsony"), (2.4, "alacsony"), (2.5, "mérsékelt"), (5.4, "mérsékelt"), (5.5, "erős"), (7.4, "erős"),
                     (7.5, "nagyon erős"), (10.4, "nagyon erős"), (10.5, "extrém")):
            self.assertEqual(iv.uv_kategoria(x), k, x)
        self.assertIsNone(iv.uv_kategoria(None))

    def test_europai_levego_index(self):
        for x, k in ((0, "jó"), (20, "jó"), (21, "megfelelő"), (40, "megfelelő"), (41, "közepes"), (60, "közepes"), (61, "rossz"),
                     (80, "rossz"), (81, "nagyon rossz"), (100, "nagyon rossz"), (101, "rendkívül rossz")):
            self.assertEqual(iv.aqi_szo(x), k, x)

    def test_pollen_kuszob(self):
        self.assertEqual([iv.pollen_szint("grass_pollen", x) for x in (9.9, 10, 50, None)], [None, "közepes", "magas", None])


class RetegTest(unittest.TestCase):
    def test_monoton(self):
        hatarok = [sor[0] for sor in ruha.SAVOK]
        self.assertEqual(hatarok, sorted(hatarok, reverse=True))
        cl = [ruha.clo(i) for i in range(len(ruha.SAVOK))]
        self.assertEqual(cl, sorted(cl))
        self.assertEqual(len(set(cl)), len(cl))
        db = [sum(map(len, sor[1:])) for sor in ruha.SAVOK]
        self.assertEqual(db, sorted(db))
        elozo = 0
        for t in range(45, -31, -1):
            r = ruha.nap_ruha(t, t)
            self.assertGreaterEqual(r["clo"], elozo, t)
            elozo = r["clo"]

    def test_hatarok(self):
        for i, sor in enumerate(ruha.SAVOK[:-1]):
            self.assertEqual(ruha.sav(sor[0]), i)
            self.assertEqual(ruha.sav(sor[0] - 0.1), i + 1)

    def test_eso_szel_uv_levetes(self):
        self.assertEqual(ruha.nap_ruha(14, 14, eso=29)["kiegeszito"], [])
        self.assertIn("biztonság", ruha.nap_ruha(14, 14, eso=30)["kiegeszito"][0])
        self.assertIn("esőkabát", ruha.nap_ruha(14, 14, eso=50)["kiegeszito"][0])
        szeles = ruha.nap_ruha(14, 14, eso=60, szel=40)
        self.assertTrue(any("esőkabát" in x for x in szeles["kulso"]))
        self.assertFalse(any("esernyő vagy" in x for x in szeles["kiegeszito"]))
        self.assertIn("szélálló dzseki", ruha.nap_ruha(19, 19, szel=40)["kulso"])
        self.assertEqual(ruha.nap_ruha(24, 24, szel=40)["kulso"], [])
        self.assertIn("napszemüveg", ruha.nap_ruha(20, 20, uv=3)["kiegeszito"])
        self.assertNotIn("kalap vagy napellenzős sapka", ruha.nap_ruha(20, 20, uv=5.9)["kiegeszito"])
        r = ruha.nap_ruha(8, 19)
        self.assertEqual(r["levehet"], ["átmeneti kabát", "vékony sál"])
        self.assertTrue(r["nagy_ingas"])
        self.assertIsNone(ruha.nap_ruha(None, 10))


class CsomagTest(Alap):
    def test_idoadat_nelkul_a_lista_a_regi_es_nincs_keres(self):
        i = self.ut("2026-12-24", "2026-12-27")
        c, elemek = self.csomag(i)
        self.assertFalse(c["ido_alapjan"])
        self.assertIn("cl-coat", elemek)
        self.assertEqual(self.net.requests, [])

    def test_pontosit_pipa_stabil_nincs_duplazas(self):
        i = self.ut("2026-12-24", "2026-12-27")
        _, elotte = self.csomag(i)
        self.sz.csomag_pipa(i, {"id": "cl-gloves", "kesz": True})
        self.net.ertek.update(apparent_temperature=18.0, uv_index_max=4.0)
        self.sz.idojaras(i)
        n = len(self.net.requests)
        c, utana = self.csomag(i)
        self.assertEqual(len(self.net.requests), n)
        self.assertTrue(c["ido_alapjan"])
        self.assertNotIn("cl-coat", utana)
        self.assertTrue(utana["cl-gloves"]["kesz"])  # kipipált nem tűnik el
        self.assertIn("cl-sunglasses", utana)
        ids = [t["id"] for k in c["csomag"]["categories"] for t in k["items"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(c["csomag"]["total_items"], len(ids))
        for azon in set(elotte) & set(utana):
            self.assertEqual((elotte[azon]["name"], elotte[azon]["quantity"]), (utana[azon]["name"], utana[azon]["quantity"]))

    def test_idoadat_nelkul_is_megmarad_a_kipipalt_uj_tetel(self):
        i = self.ut("2026-12-24", "2026-12-27")
        self.net.ertek.update(apparent_temperature=28.0, uv_index_max=8.0)
        self.sz.idojaras(i)
        self.sz.csomag_pipa(i, {"id": "cl-cap", "kesz": True})
        self.ora.now += timedelta(hours=49)  # a mentett előrejelzés elavult
        c, elemek = self.csomag(i)
        self.assertFalse(c["ido_alapjan"])
        self.assertTrue(elemek["cl-cap"]["kesz"])
        self.assertIn("cl-coat", elemek)


class HibaVedelemTest(Alap):
    def test_forrashiba_regi_adat_korral(self):
        i = self.ut("2026-12-24", "2026-12-25")
        elso = self.sz.idojaras(i)
        self.ora.now += timedelta(hours=4)
        for h in HOSTOK:
            self.net.status[h] = 500
        d = self.sz.idojaras(i)
        self.assertEqual(d["lekerve"]["elorejelzes"], elso["lekerve"]["elorejelzes"])
        self.assertTrue(any("régebbi adat" in u for u in d["uzenetek"]))
        self.assertEqual(d["napok"][0]["tipus"], "elorejelzes")

    def test_forrashiba_adat_nelkul_uzenet(self):
        for h in HOSTOK:
            self.net.status[h] = 500
        d = self.sz.idojaras(self.ut("2026-12-24", "2026-12-25"))
        self.assertEqual({n["tipus"] for n in d["napok"]}, {"nincs"})
        self.assertTrue(any("nem elérhető" in u for u in d["uzenetek"]))

    def test_idegen_eredet_403_es_csak_kerekitett_koordinata(self):
        i = self.ut("2027-01-05", "2027-01-10")
        a = ap.Api(self.sz, ap.alap_hostok(8100))
        for site in ("cross-site", "same-site", "none", None):
            fej = {"host": "127.0.0.1:8100", **({"sec-fetch-site": site} if site else {})}
            self.assertEqual(a.kezel("GET", f"/api/ut/{i}/idojaras", fej).status, 403, site)
        self.assertEqual(self.net.requests, [])
        v = a.kezel("GET", f"/api/ut/{i}/idojaras", {"host": "127.0.0.1:8100", "sec-fetch-site": "same-origin"})
        self.assertEqual(v.status, 200)
        varos = self.sz.varos("GDN")
        self.assertTrue(self.net.requests)
        for r in self.net.requests:
            q = dict(parse_qsl(urlsplit(r.url).query))
            self.assertLessEqual(set(q), {"latitude", "longitude", "timezone", "daily", "hourly", "forecast_days", "start_date", "end_date"})
            self.assertEqual((q["latitude"], q["longitude"], q["timezone"]), (f"{varos['lat']:.2f}", f"{varos['lon']:.2f}", "auto"))


if __name__ == "__main__":
    unittest.main()
