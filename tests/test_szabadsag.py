"""Szabadságtervező: naptár, időszakok, tömeg, éves terv, tárolt adat és a szünetfrissítő (hálózat nélkül)."""
import itertools
import json
import random
import sys
import tempfile
import unittest
from datetime import date, timedelta
from importlib import resources
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from home_common import fetch as ft  # noqa: E402
from utazas_tervezo import szabadsag as sz  # noqa: E402
from utazas_tervezo.forras import szunetek  # noqa: E402

D = date.fromisoformat
ELEJE = D("2026-12-25")


def csomag(nev):
    return json.loads(resources.files("utazas_tervezo").joinpath(nev).read_text(encoding="utf-8"))


NAPTAR = sz.naptar(csomag("munkanaptar.json"))
SZUNET = csomag("szunetek.json")


def keres(db, elso_kivett, tol=ELEJE):
    return next(p for p in sz.idoszakok(NAPTAR, db, tol) if p.kivett[0] == D(elso_kivett))


def alak(p):
    return (p.kezdet.isoformat(), p.veg.isoformat(), len(p.kivett), p.osszes)


class NaptarTest(unittest.TestCase):
    def test_unnepek_es_az_ev_vege(self):
        for nap in ("2027-01-01", "2027-03-26", "2027-03-29", "2027-05-17", "2027-08-20", "2027-11-01", "2027-12-24"):
            self.assertTrue(NAPTAR.szabad(D(nap)), nap)
        self.assertFalse(NAPTAR.szabad(D("2027-12-23")))
        self.assertFalse(NAPTAR.ellenorizendo)
        self.assertEqual(NAPTAR.utolso, D("2028-01-02"))
        self.assertEqual(len(NAPTAR.kivehetok(ELEJE)), 261 - 8)  # 261 hétköznap, 8 hétköznapra eső ünnep

    def test_bizonytalan_munkanap_athelyezes(self):
        n = sz.naptar({"ev": 2027, "unnepek": [{"nap": "2027-12-24", "nev": "x", "allapot": "ellenorizendo"}],
                       "athelyezett": {"munkanap": ["2027-03-06"], "pihenonap": ["2027-03-09"]}})
        self.assertFalse(n.szabad(D("2027-12-24")))
        self.assertIn(D("2027-12-24"), n.ellenorizendo)
        self.assertFalse(n.szabad(D("2027-03-06")))
        self.assertTrue(n.szabad(D("2027-03-09")))


class IdoszakTest(unittest.TestCase):
    def test_husvet_kezzel(self):
        p = keres(4, "2027-03-22")
        self.assertEqual(alak(p), ("2027-03-20", "2027-03-29", 4, 10))
        self.assertEqual(p.szorzo, 2.5)
        self.assertEqual(alak(keres(1, "2027-03-25")), ("2027-03-25", "2027-03-29", 1, 5))

    def test_ev_vege_es_eleje(self):
        self.assertEqual(alak(keres(5, "2027-12-27")), ("2027-12-24", "2028-01-02", 5, 10))
        self.assertEqual(alak(keres(1, "2027-01-04")), ("2027-01-01", "2027-01-04", 1, 4))
        self.assertEqual(sz.idoszakok(NAPTAR, 1, ELEJE)[-1].veg, D("2028-01-02"))

    def test_elmult_nap_nincs(self):
        for tol in (D("2027-03-27"), D("2027-07-14")):
            for k in (1, 5, 10):
                for p in sz.idoszakok(NAPTAR, k, tol):
                    self.assertGreaterEqual(p.kezdet, tol)
                    self.assertGreaterEqual(p.kivett[0], tol)
        self.assertEqual(sz.idoszakok(NAPTAR, 1, D("2028-02-01")), [])
        self.assertEqual(sz.eves_terv(NAPTAR, sz.Tomeg(SZUNET), D("2028-02-01"), 20, 1), [])

    def test_lefedes_szures(self):
        egy, negy = keres(1, "2027-03-25"), keres(4, "2027-03-22")
        harom = keres(2, "2027-03-24")  # 6 nap: az 5 naposhoz hasonló
        self.assertEqual(sz.szur_lefedes([egy, harom, negy]), [egy, negy])

    def test_legjobb_nem_triviais_es_nincs_hasonlo_par(self):
        lista = sz.legjobb(NAPTAR, sz.Tomeg(SZUNET), ELEJE)
        self.assertEqual(len(lista), 10)
        self.assertEqual(alak(lista[0]), ("2027-03-25", "2027-03-29", 1, 5))
        for p in lista:
            self.assertTrue(sz.erdemes(NAPTAR, p))
        for a, b in itertools.combinations(lista, 2):
            self.assertFalse(sz._hasonlo(a, b), (alak(a), alak(b)))


class TomegTest(unittest.TestCase):
    def adat(self):
        egesz = [["2027-07-01", "2027-08-31"], ["2027-12-20", "2027-12-31"]]
        return {"orszagok": {"AT": {"AT-1": egesz, "AT-2": [["2027-12-20", "2027-12-31"]]}, "SK": {"SK-1": egesz},
                             "LU": {"LU": egesz}, "PL": {"PL-1": [["2027-02-01", "2027-02-14"]]}}}

    def test_atlag_es_hianyzo_orszag_nem_nulla(self):
        t = sz.Tomeg(self.adat())
        ertek, hiany = t.nap(D("2027-07-10"))  # AT fele, SK és LU egész; PL-ről nincs adat
        self.assertAlmostEqual(ertek, 100 * (0.5 + 1 + 1) / 3)
        self.assertEqual(hiany, ("PL",))
        self.assertIsNone(t.orszag("PL", D("2027-07-10")))
        self.assertEqual(t.orszag("PL", D("2027-01-10")), 0.0)
        pct, hiany = t.idoszak(sz.Idoszak(D("2027-07-10"), D("2027-07-12"), (D("2027-07-12"),)))
        self.assertEqual((pct, sz.fokozat(pct), hiany), (83, "tele", ("PL",)))

    def test_keves_orszag_nincs_adat(self):
        t = sz.Tomeg(self.adat(), ["SK", "IT", "ES"])
        self.assertEqual(t.nap(D("2027-07-10")), (None, ("IT", "ES")))
        self.assertEqual(sz.fokozat(None), "nincs adat")

    def test_nepesseg_suly_es_fokozatok(self):
        t = sz.Tomeg({"orszagok": {"DE": {"DE-NW": [["2027-07-01", "2027-07-31"]], "DE-HB": [["2027-09-01", "2027-09-30"]]}}})
        self.assertAlmostEqual(t.orszag("DE", D("2027-07-10")), 18.0 / 18.7)
        self.assertEqual([sz.fokozat(x) for x in (0, 19, 20, 49, 50, 100)],
                         ["csendes", "csendes", "közepes", "közepes", "tele", "tele"])


def teljes_kiprobalas(jeloltek, keret, hosszu):
    legjobb = (0, 0)
    j = sorted(jeloltek, key=lambda x: x[0].kezdet)
    for db in range(1, len(j) + 1):
        for komb in itertools.combinations(j, db):
            if sum(len(p.kivett) for p, _, _ in komb) > keret or sum(h for _, _, h in komb) > hosszu:
                continue
            if any((b[0].kezdet - a[0].veg).days - 1 < sz.SZUNET_UT_KOZT for a, b in zip(komb, komb[1:])):
                continue
            legjobb = max(legjobb, (sum(h for _, _, h in komb), sum(v for _, v, _ in komb)))
    return legjobb


class TervTest(unittest.TestCase):
    def test_dp_egyezik_a_teljes_kiprobalassal(self):
        veletlen = random.Random(2027)
        for _ in range(150):
            jeloltek = []
            for _ in range(veletlen.randint(1, 11)):
                kezd = D("2027-01-01") + timedelta(days=veletlen.randint(0, 200))
                hossz, h = veletlen.choice([(3, 0), (4, 0), (5, 0), (9, 1), (12, 1)])
                k = veletlen.randint(1, 6)
                p = sz.Idoszak(kezd, kezd + timedelta(days=hossz - 1), tuple(kezd + timedelta(days=i) for i in range(k)))
                jeloltek.append((p, veletlen.randint(1, 900), h))
            keret, hosszu = veletlen.randint(1, 14), veletlen.randint(0, 2)
            ki = sz.valaszt(jeloltek, keret, hosszu)
            pontok = {id(p): (v, h) for p, v, h in jeloltek}
            kapott = (sum(pontok[id(p)][1] for p in ki), sum(pontok[id(p)][0] for p in ki))
            self.assertEqual(kapott, teljes_kiprobalas(jeloltek, keret, hosszu))
            self.assertEqual(ki, sz.valaszt(list(reversed(jeloltek)), keret, hosszu))

    def test_eves_terv_feltetelei(self):
        t = sz.Tomeg(SZUNET)
        for keret, hosszu, kell in ((1, 1, True), (5, 1, True), (20, 0, True), (20, 1, True), (20, 2, True), (40, 3, True), (20, 1, False), (40, 3, False)):
            terv = sz.eves_terv(NAPTAR, t, ELEJE, keret, hosszu, kell)
            self.assertTrue(terv)
            self.assertLessEqual(sum(len(p.kivett) for p in terv), keret)
            hosszuk = [p for p in terv if sz.HOSSZU_NAP[0] <= p.osszes <= sz.HOSSZU_NAP[1]]
            self.assertLessEqual(len(hosszuk), hosszu)
            for p in terv:
                self.assertTrue(p in hosszuk or sz.ROVID_NAP[0] <= p.osszes <= sz.ROVID_NAP[1])
                if p not in hosszuk:
                    self.assertTrue(sz.hetkoznapi_unnepek(NAPTAR, p), p)
                elif kell:
                    self.assertTrue(4 <= p.kezdet.month and p.veg.month <= 10, p)
            for a, b in zip(terv, terv[1:]):
                self.assertGreaterEqual((b.kezdet - a.veg).days - 1, 21)
            self.assertEqual(terv, sz.eves_terv(NAPTAR, t, ELEJE, keret, hosszu, kell))
        self.assertEqual(sum(sz.HOSSZU_NAP[0] <= p.osszes for p in sz.eves_terv(NAPTAR, t, ELEJE, 20, 1)), 1)


class SzunetAdatTest(unittest.TestCase):
    def test_tarolt_adat(self):
        self.assertEqual((SZUNET["ev"], SZUNET["licenc"]), (2027, "ODbL"))
        self.assertEqual(set(SZUNET["orszagok"]), set(szunetek.ORSZAGOK))
        self.assertEqual(len(SZUNET["orszagok"]["DE"]), 16)
        self.assertNotIn("FR-RU", SZUNET["orszagok"]["FR"])
        for nincs in szunetek.NINCS_ADAT:
            self.assertNotIn(nincs, SZUNET["orszagok"])

    def test_atalakitas_szakiskola_kivetel_nyarkezdet(self):
        def sor(a, b, nev="Holidays", tipus="School", regio="DE-MV", csoport=None, **kw):
            return {"startDate": a, "endDate": b, "name": [{"text": nev}], "type": tipus, "subdivisions": [{"code": regio}],
                    "groups": [{"code": csoport}] if csoport else [], **kw}
        ki = szunetek.alakit("DE", [sor("2027-07-05", "2027-08-14", csoport="DE-MV-ABS"),
                                    sor("2027-07-12", "2027-08-28", csoport="DE-MV-BBS"),
                                    sor("2027-09-01", "2027-09-05", tags=["Exception"])])
        self.assertEqual(ki, {"DE-MV": [["2027-07-05", "2027-08-14"]]})
        ki = szunetek.alakit("FR", [sor("2027-07-03", "2027-07-03", tipus="EndOfLessons", regio="FR-IF"),
                                    sor("2027-07-11", "2027-08-15", regio="FR-RU")])
        self.assertEqual(ki, {"FR-IF": [["2027-07-03", "2027-08-22"]]})


class FrissitoTest(unittest.TestCase):
    KW = {"sleep": lambda s: None, "min_interval_s": 0, "retries": 0}

    def transport(self, valasz):
        def t(req):
            self.assertIn("openholidaysapi.org", req.url)
            st, adat = valasz(req.url)
            return ft.RawResponse(st, {"content-type": "application/json"}, adat)
        return t

    @staticmethod
    def jo(url):
        cc = url.split("countryIsoCode=")[1][:2]
        csoport = {"groups": [{"code": cc + "-X"}]} if cc in ("NL", "BE") else {}
        return 200, json.dumps([{"startDate": "2027-07-01", "endDate": "2027-08-01", "name": [], "type": "School", **csoport}]).encode()

    def test_jo_eset_ir_hibas_es_ures_nem_nyul_a_fajlhoz(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "szunetek.json"
            f.write_text("regi", encoding="utf-8")
            rosszak = (lambda u: (500, b""), lambda u: (200, b"[]"), lambda u: (200, b"nem json"),
                       lambda u: (200, b'[{"x": 1}]'), lambda u: (500, b"") if "=PL" in u else self.jo(u))
            for rossz in rosszak:
                with self.assertRaises(szunetek.SzunetHiba):
                    szunetek.frissit(2027, ELEJE, fajl=f, transport=self.transport(rossz), fetcher_kw=self.KW, ki=lambda s: None)
                self.assertEqual(f.read_text(encoding="utf-8"), "regi")
                self.assertEqual([x.name for x in Path(d).iterdir()], ["szunetek.json"])
            szunetek.frissit(2027, ELEJE, fajl=f, transport=self.transport(self.jo), fetcher_kw=self.KW, ki=lambda s: None)
            self.assertEqual(len(json.loads(f.read_text(encoding="utf-8"))["orszagok"]), 11)

    def test_feltunoen_szegenyebb_valasz_nem_ir_felul(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "szunetek.json"
            f.write_text(json.dumps(SZUNET), encoding="utf-8")
            elotte = f.read_bytes()
            with self.assertRaises(szunetek.SzunetHiba):
                szunetek.frissit(2027, ELEJE, fajl=f, transport=self.transport(self.jo), fetcher_kw=self.KW, ki=lambda s: None)
            self.assertEqual(f.read_bytes(), elotte)


if __name__ == "__main__":
    unittest.main()
