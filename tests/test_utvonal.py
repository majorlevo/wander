"""Ajtótól ajtóig: tiszta logika, tárolás, gyűjtés, API (hálózat nélkül)."""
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
from utazas_tervezo import cli, utvonal as uv  # noqa: E402
from utazas_tervezo.app import api as ap  # noqa: E402
from utazas_tervezo.forras import kozlekedes as koz, ryanair as ry  # noqa: E402

HOST = "127.0.0.1:8100"
ELER = {"UTAZAS_ELERHETOSEG": "https://example.test/wander"}


def ut_json(perc, mod="RAIL", indul="2027-01-13T07:00:00Z"):
    a = datetime.fromisoformat(indul.replace("Z", "+00:00"))
    veg = (a + timedelta(minutes=perc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"startTime": indul, "endTime": veg, "legs": [{"mode": mod, "routeShortName": "R1"}]}


class Menetrend:
    """Transitous-minta: minden kérésre ugyanaz a menetidő; a kérések rögzülnek."""

    def __init__(self, perc=60):
        self.requests, self.perc, self.status, self.ures = [], perc, 200, False

    def __call__(self, req):
        self.requests.append(req)
        assert urlsplit(req.url).hostname == "api.transitous.org"
        if self.status != 200:
            return ft.RawResponse(self.status, {}, b"{}")
        kero = dict(parse_qsl(urlsplit(req.url).query))["time"]
        adat = {"itineraries": [] if self.ures else [ut_json(self.perc, indul=kero)], "direct": []}
        return ft.RawResponse(200, {"content-type": "application/json"}, json.dumps(adat).encode())


def aj(cel, oi="2027-01-15T10:00", oe="2027-01-15T11:40", vi="2027-01-17T12:00", ve="2027-01-17T13:40", ar=20000):
    return ry.Ajanlat(cel, cel, "it", oi, oe, vi, ve, ar, "HUF", ("", ""), s.LEKERVE, "FR")


def terkep():
    return uv.Terkep(json.loads((s.ROOT / "src/utazas_tervezo/varosok.json").read_text(encoding="utf-8")))


def menet(perc, leiras="R1 vonat"):
    return uv.Menet(perc, leiras, s.LEKERVE, s.LEKERVE)


def v(mod="repulo", ido=600, ar=20000, hiany=None, ora=20.0, ej=2):
    return uv.Valtozat(mod, ido, ar, hiany, ora, ej)


class Logika(unittest.TestCase):
    def test_idozonak(self):
        # London egy órával Budapest mögött: 10:00 BUD → 11:30 London = 150 perc
        self.assertEqual(uv.repules_perc("2027-01-15T10:00", "Europe/Budapest", "2027-01-15T11:30", "Europe/London"), 150)
        self.assertEqual(uv.repules_perc("2027-01-15T11:00", "Europe/Athens", "2027-01-15T12:00", "Europe/Budapest"), 120)
        self.assertIsNone(uv.repules_perc("2027-01-15", "Europe/Budapest", None, "Europe/London"))

    def test_ajtotol_ajtoig(self):
        a = aj("STN", oe="2027-01-15T11:30", vi="2027-01-17T12:00", ve="2027-01-17T15:30")
        oda, vissza = uv.ajtotol_ajtoig(a, "Europe/London", 50, 70)
        self.assertEqual(oda, 50 + 120 + 150 + 30 + 70)
        self.assertEqual(vissza, 50 + 120 + 150 + 30 + 70)
        self.assertEqual(uv.ajtotol_ajtoig(a, "Europe/London", None, 70), (None, None))

    def test_azonos_kozpontu_repterek_egy_varos(self):
        t = terkep()
        self.assertEqual(t.varos_kod["FCO"], t.varos_kod["CIA"])
        self.assertEqual(t.nev(t.varos_kod["FCO"]), "Róma")
        self.assertNotIn(t.varos_kod["CIA"], t.tovabb("FCO"))
        self.assertIn("MXP", t.tovabb("BGY"))
        self.assertIn("VIE", t.foldi_celok())
        self.assertNotIn("BCN", t.foldi_celok())

    def test_pareto_ismert_arak(self):
        jo, rossz, masik = v(ido=500, ar=10000), v(ido=600, ar=12000), v(ido=400, ar=30000)
        self.assertEqual(uv.pareto([jo, rossz, masik]), [jo, masik])
        self.assertEqual(uv.pareto([jo, jo]), [jo])

    def test_pareto_ismeretlen_ar_nem_gyoz_le_mast(self):
        kozvetlen = v(ido=600, ar=20000)
        fold = v("fold", ido=500, ar=0, hiany="x", ora=25.0)  # minden ismertben jobb, de az ára ismeretlen
        kombi = v("repulo_fold", ido=500, ar=5000, hiany="y", ora=25.0)
        self.assertEqual(uv.pareto([kozvetlen, fold, kombi]), [kozvetlen, fold, kombi])

    def test_pareto_ismeretlen_ar_ismerttel_nem_esik_ki_ha_az_ismert_resze_kisebb(self):
        kozvetlen = v(ido=500, ar=20000, ora=25.0)
        olcsobb = v("repulo_fold", ido=600, ar=15000, hiany="y")
        dragabb = v("repulo_fold", ido=600, ar=25000, hiany="y")  # a vonatjegy csak drágítja
        self.assertEqual(uv.pareto([kozvetlen, olcsobb, dragabb]), [kozvetlen, olcsobb])
        fold = v("fold", ido=600, ar=0, hiany="x")
        self.assertIn(fold, uv.pareto([kozvetlen, fold]))

    def test_pareto_ismeretlen_ido_vagy_mas_hossz_nem_vethet_ossze(self):
        a = v(ido=500, ar=10000)
        self.assertEqual(len(uv.pareto([a, v(ido=None, ar=30000)])), 2)
        self.assertEqual(len(uv.pareto([a, v(ido=900, ar=30000, ej=4, ora=10.0)])), 2)

    def test_valtozatok(self):
        t = terkep()
        kod = t.varos_kod["MXP"]
        van = {uv.HAZAI: menet(50), "rep:MXP>kp:MXP": menet(60), "rep:BGY>kp:MXP": menet(70), uv.foldi(kod): menet(560)}
        lista = uv.valtozatok(t, van, kod, [aj("MXP"), aj("BGY", ar=12000), aj("BGY", ar=5000, oi="2027-02-01T10:00", oe="2027-02-01T11:40",
                                                                        vi="2027-02-06T10:00", ve="2027-02-06T11:40")])
        self.assertEqual([(x.mod, x.hiany is None) for x in lista], [("repulo", True), ("repulo_fold", False)])  # Milánó: 700 km fölött
        self.assertEqual(lista[1].ar, 12000)  # az azonos napú, nem a más hosszú olcsóbb
        self.assertEqual(lista[0].ido, 2 * (50 + 120 + 100 + 30 + 60))
        van[uv.foldi("VIE")] = menet(177)
        vie = uv.valtozatok(t, van, "VIE", [])
        self.assertEqual([(x.mod, x.ido, x.ar, x.ora) for x in vie], [("fold", 354, 0, None)])
        van["rep:BGY>kp:MXP"] = menet(uv.TOVABB_MAX_PERC + 1)
        self.assertEqual([x.mod for x in uv.valtozatok(t, van, kod, [aj("BGY")])], [])

    def test_kartya_es_innen_meg(self):
        t = terkep()
        van = {uv.HAZAI: menet(50), "rep:BGY>kp:BGY": menet(30), "rep:BGY>kp:MXP": menet(65), "rep:BGY>kp:TRN": menet(None)}
        k = uv.kartya(t, van, aj("BGY", oe="2027-01-15T21:30"))
        self.assertEqual([x["varos"] for x in k["tovabb"]], ["Milánó"])
        self.assertTrue(k["keso"])
        self.assertIsNone(uv.kartya(t, {}, aj("BGY")))

    def test_leggyorsabb_nem_var_es_nem_repul(self):
        valasz = {"itineraries": [ut_json(200), ut_json(150, indul="2027-01-13T15:00:00Z"), ut_json(40, mod="AIRPLANE")]}
        self.assertEqual(koz.leggyorsabb(valasz)[0], 150)
        self.assertIsNone(koz.leggyorsabb({"itineraries": [ut_json(40, mod="AIRPLANE")]}))

    def test_jellemzo_idopont_szerda_reggel(self):
        d = uv.jellemzo_idopont(date(2026, 12, 25))
        self.assertEqual((d.weekday(), d.hour), (2, 8))
        self.assertGreaterEqual((d.date() - date(2026, 12, 25)).days, 14)


class Tarolas(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.ora = s.Ora()
        self.tar = uv.Menetidok(self.dir / "m.sqlite", ora=self.ora)
        self.addCleanup(self.tar.close)

    def test_ures_valasz_nem_irja_felul_a_regit(self):
        self.tar.ment("a>b", 60, "vonat")
        self.ora.now += timedelta(days=31)
        self.assertTrue(self.tar.lejart(self.tar.mind()["a>b"]))
        self.tar.ment("a>b", None, "")
        m = self.tar.mind()["a>b"]
        self.assertEqual((m.perc, m.leiras, m.lekerve), (60, "vonat", s.LEKERVE))
        self.assertFalse(self.tar.lejart(m))

    def _fetcher(self, net, limit=200):
        kvota = ft.DailyCounter(self.dir / "k.json", limit, clock=self.ora)
        return ft.Fetcher("teszt/1", {koz.FORRAS_ID: ft.Source(koz.FORRAS_ID, koz.ALAP_URL, quota=kvota)},
                          transport=net, min_interval_s=0, retries=0, sleep=lambda x: None, now=self.ora)

    def test_hibanal_megall_a_regi_marad(self):
        t, net = terkep(), Menetrend()
        f = self._fetcher(net)
        self.assertEqual(uv.gyujt(f, self.tar, t, [uv.HAZAI], date(2026, 12, 25), 5), (1, 0, None))
        self.ora.now += timedelta(days=31)
        net.status = 500
        db, hatra, gond = uv.gyujt(f, self.tar, t, ["rep:BGY>kp:BGY", uv.HAZAI], date(2027, 1, 25), 5)
        self.assertEqual((db, hatra, len(net.requests)), (0, 2, 3))  # mindkettőt megpróbálta
        self.assertIn("500", gond)
        self.assertEqual(self.tar.mind()[uv.HAZAI].perc, 60)
        q = dict(parse_qsl(urlsplit(net.requests[0].url).query))
        self.assertEqual(set(q), {"fromPlace", "toPlace", "time", "arriveBy", "searchWindow", "detailedTransfers",
                                  "maxPreTransitTime", "maxPostTransitTime"})

    def test_egy_tartosan_hibas_par_nem_akasztja_el_a_sort(self):
        t, net = terkep(), Menetrend()
        jo = net.__call__

        def valtakozo(req):
            net.status = 500 if len(net.requests) == 0 else 200
            return jo(req)
        parok = uv.fontossagi_lista(t, [aj("BGY")])[:3]
        self.assertEqual(uv.gyujt(self._fetcher(valtakozo), self.tar, t, parok, date(2026, 12, 25), 5), (2, 1, None))
        self.assertEqual(set(self.tar.mind()), set(parok[1:]))

    def test_egymas_utani_hibaknal_megall(self):
        t, net = terkep(), Menetrend()
        net.status = 500
        db, _, gond = uv.gyujt(self._fetcher(net), self.tar, t, uv.fontossagi_lista(t, [aj("BGY")]), date(2026, 12, 25), 60)
        self.assertEqual((db, len(net.requests)), (0, uv.EGYMAS_UTANI_HIBA))
        self.assertIn("500", gond)

    def test_kattintas_korlat_es_kesoi_kerdes(self):
        t, net = terkep(), Menetrend()
        f = self._fetcher(net)
        parok = uv.fontossagi_lista(t, [aj("BGY")])
        self.assertEqual(parok[:2], [uv.HAZAI, "rep:BGY>kp:BGY"])
        self.assertIsNone(uv.kattintas(f, self.tar, t, parok, date(2026, 12, 25)))
        self.assertEqual(len(net.requests), uv.KATTINTAS_MAX)
        ora = iter([0, 100])
        self.assertIsNone(uv.kattintas(f, self.tar, t, parok, date(2026, 12, 25), ora=lambda: next(ora)))
        self.assertEqual(len(net.requests), uv.KATTINTAS_MAX)
        esti = [("rep:BGY>kp:BGY", "2027-01-15T22:00", "Europe/Rome")]
        self.assertIsNone(uv.kattintas(f, self.tar, t, [], date(2026, 12, 25), esti))
        self.assertEqual(self.tar.mind()["rep:BGY>kp:BGY@2027-01-15T22"].leiras, "22:30")

    def test_elfogyott_keret(self):
        net = Menetrend()
        gond = uv.kattintas(self._fetcher(net, limit=1), self.tar, terkep(), [uv.HAZAI, "rep:BGY>kp:BGY"], date(2026, 12, 25))
        self.assertIn("keret", gond)
        self.assertEqual(len(net.requests), 1)


class Parancs(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        h = s.tiltott_halozat()
        h.start()
        self.addCleanup(h.stop)
        self.net, self.ora, self.ki, self.hiba = Menetrend(), s.Ora(), [], []

    def fut(self, max_db=5, env=None):
        env = {"UTAZAS_ADATKONYVTAR": str(self.dir), **ELER} if env is None else env
        return cli.utvonal_gyujt(env, max_db, ora=self.ora, transport=self.net, fetcher_kw={"sleep": lambda x: None, "min_interval_s": 0},
                                 ki=self.ki.append, hiba=self.hiba.append)

    def keret(self, db):
        (self.dir / "keretek").mkdir(exist_ok=True)
        (self.dir / "keretek" / "transitous.json").write_text(json.dumps({"nap": "2026-12-23", "db": db}), encoding="utf-8")

    def test_jo_eset(self):
        self.assertEqual(self.fut(3), 0)
        self.assertEqual((len(self.net.requests), self.hiba), (3, []))
        self.assertIn("3 menetidő", self.ki[0])

    def test_a_feluletnek_marad_szaz(self):
        self.keret(98)
        self.assertEqual(self.fut(60), 0)
        self.assertEqual(len(self.net.requests), 2)
        self.keret(150)
        self.assertEqual(self.fut(60), 0)
        self.assertEqual(len(self.net.requests), 2)

    def test_hiba_es_beallitas(self):
        self.net.status = 429
        self.assertEqual(self.fut(), 1)
        self.assertEqual(len(self.net.requests), 1)
        self.assertEqual(self.fut(), 1)
        self.assertEqual(len(self.net.requests), 1)  # aznapra leállt
        self.assertEqual(self.fut(env={}), 2)
        self.assertEqual(self.fut(env={"UTAZAS_ADATKONYVTAR": str(self.dir)}), 2)


class Vegpont(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        h = s.tiltott_halozat()
        h.start()
        self.addCleanup(h.stop)
        self.net = Menetrend()
        self.sz = s.szolgaltatas(self.dir, net=self.net, env_extra=ELER)
        self.addCleanup(self.sz.close)
        self.api = ap.Api(self.sz, ap.alap_hostok(8100))

    def get(self, ut, sajat=True):
        fej = {"host": HOST, **({"sec-fetch-site": "same-origin"} if sajat else {})}
        r = self.api.kezel("GET", ut, fej)
        return r.status, json.loads(r.torzs)

    def test_hogyan_reszeredmeny_majd_teljes(self):
        s.betolt_ajanlatok(self.sz)
        st, a = self.get("/api/hogyan?cel=MXP")
        self.assertEqual(st, 200)
        self.assertLessEqual(len(self.net.requests), uv.KATTINTAS_MAX)
        for _ in range(4):
            a = self.get("/api/hogyan?cel=MXP")[1]
        self.assertEqual(a["hianyzik"], 0)
        modok = {x["mod"] for x in a["valtozatok"]}
        self.assertIn("repulo_fold", modok)
        for x in a["valtozatok"]:
            self.assertEqual(x["vonatjegy"], x["mod"] != "repulo")

    def test_foldon_es_kartya_keres_nelkul(self):
        s.betolt_ajanlatok(self.sz)
        self.get("/api/hogyan?cel=VIE")
        db = len(self.net.requests)
        st, a = self.get("/api/otletek?max=100000")
        self.assertEqual((st, len(self.net.requests)), (200, db))
        self.assertEqual([x["varos"] for x in a["foldon"]], ["Bécs"])
        fold = self.get("/api/hogyan?cel=VIE")[1]["valtozatok"][-1]
        self.assertEqual((fold["mod"], fold["ar"], fold["vonatjegy"]), ("fold", None, True))

    def test_biztonsag_es_validalas(self):
        self.assertEqual(self.get("/api/hogyan?cel=VIE", sajat=False)[0], 403)
        for c in ("", "xx", "QQQ"):
            self.assertEqual(self.get("/api/hogyan?cel=" + c)[0], 400, c)
        self.assertEqual(self.net.requests, [])

    def test_elerhetoseg_nelkul_es_serult_tar(self):
        sz = s.szolgaltatas(self.dir + "/b", net=self.net)
        self.addCleanup(sz.close)
        self.assertIn("ki van kapcsolva", sz.hogyan("VIE")["uzenet"])
        (sz.adatk / uv.ADATFAJL).write_bytes(b"nem adatbazis" * 100)
        sz.close()
        self.assertEqual(sz.otletek()["foldon"], [])

    def test_felulet_szovegek_es_allandok(self):
        js = (s.ROOT / "src/utazas_tervezo/app/static/app.js").read_text(encoding="utf-8")
        for sz in ("Hogyan juthatsz oda", "jellemző menetidő", "+ vonatjegy (ára nem ismert)", "innen még: ", "ajtótól ajtóig",
                   "Repülő nélkül Budapestről", "utolsó járatot", "előtt 2 órával", "leszállás után 30 perc", "8:00-kor", "22:00-ig"):
            self.assertIn(sz, js)
        self.assertEqual((uv.REPTER_ELOTTE, uv.REPTER_UTAN, uv.FOLDI_INDUL, uv.FOLDI_HAZAER), (120, 30, 8, 22))


if __name__ == "__main__":
    unittest.main()
