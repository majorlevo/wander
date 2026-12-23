"""A Wander HTTP-rétege: biztonsági szabályok, útvonalak, escape; mintákból, külső kérés nélkül."""
import http.client
import json
import logging
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_seged as s  # noqa: E402
from utazas_tervezo.app import api as ap, szerver  # noqa: E402
from utazas_tervezo.forras.ryanair import Ajanlat  # noqa: E402

HOST = "127.0.0.1:8100"


def hdr(site="same-origin", host=HOST, json_=True, **extra):
    h = {"host": host}
    if site is not None:
        h["sec-fetch-site"] = site
    if json_:
        h["content-type"] = "application/json"
    h.update(extra)
    return h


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
        self.api = ap.Api(self.sz, ap.alap_hostok(8100))

    def get(self, ut, **kw):
        return self.api.kezel("GET", ut, hdr(json_=False, **kw))

    def post(self, ut, adat=None, **kw):
        torzs = json.dumps(adat if adat is not None else {}).encode()
        return self.api.kezel("POST", ut, hdr(**kw), torzs)

    @staticmethod
    def j(v):
        return json.loads(v.torzs)

    def gdn_ut(self, utasok=()):
        v = self.post("/api/ut", {"ajanlat": s.GDN_AJANLAT, "utasok": list(utasok)})
        self.assertEqual(v.status, 200, v.torzs)
        return self.j(v)


class VedelemTest(Case):
    def test_idegen_host_421_mindenhol(self):
        for m, ut in (("GET", "/"), ("GET", "/healthz"), ("GET", "/api/otletek"), ("GET", "/app.js"), ("POST", "/api/ut")):
            for host in ("evil.example", "127.0.0.1:9999", "", "127.0.0.1.evil.example:8100"):
                fej = hdr(host=host) if host else {"sec-fetch-site": "same-origin", "content-type": "application/json"}
                self.assertEqual(self.api.kezel(m, ut, fej, b"{}").status, 421, (m, ut, host))
        self.assertEqual(self.net.requests, [])
        self.assertEqual(self.get("/healthz").status, 200)
        self.assertEqual(self.get("/healthz", host="localhost:8100").status, 200)

    def test_hostok_kornyezeti_valtozobol(self):
        self.assertEqual(ap.hostok_env({ap.HOSTOK_ENV: "Wander.pelda.example, masik:81"}, 8100), frozenset({"wander.pelda.example", "masik:81"}))
        a = ap.Api(self.sz, {"wander.pelda.example"})
        self.assertEqual(a.kezel("GET", "/healthz", {"host": "wander.pelda.example:8443"}).status, 200)  # név bármely porton
        self.assertEqual(a.kezel("GET", "/healthz", {"host": "127.0.0.1:8100"}).status, 421)

    def test_masik_oldalrol_jovo_iras_es_szallaskeres_403_kulso_kerees_nelkul(self):
        ut = self.gdn_ut()
        i = ut["id"]
        for site in ("cross-site", "same-site", "none", None):
            for ut_, adat in ((f"/api/ut/{i}/szallas", {}), (f"/api/ut/{i}/jarat", {}), (f"/api/ut/{i}/valaszt", {"resz": "ut", "igen": True}),
                              ("/api/szemelyek", {"nev": "Támadó"}), ("/api/ut", {"ajanlat": s.GDN_AJANLAT}), (f"/api/ut/{i}/archival", {})):
                v = self.post(ut_, adat, site=site)
                self.assertEqual(v.status, 403, (site, ut_))
        for site in ("cross-site", "same-site", None):  # a külső lekérést indító GET-ek is
            for r in ("napok", "etel", "herceg", "ma"):
                self.assertEqual(self.get(f"/api/ut/{i}/{r}", site=site).status, 403, (site, r))
        self.assertEqual(self.net.requests, [])
        self.assertFalse(self.sz.szemelyek()["szemelyek"])
        self.assertFalse(self.j(self.get(f"/api/ut/{i}"))["reszek"]["ut"]["kesz"])

    def test_egyezo_origin_sec_fetch_nelkul_elfogadott_idegen_nem(self):
        i = self.gdn_ut()["id"]
        ok = self.api.kezel("POST", f"/api/ut/{i}/valaszt", hdr(site=None, origin=f"http://{HOST}"), b'{"resz":"ut","igen":true}')
        self.assertEqual(ok.status, 200)
        for origin in ("http://evil.example", f"http://{HOST}.evil.example", "null"):
            self.assertEqual(self.api.kezel("POST", f"/api/ut/{i}/valaszt", hdr(site=None, origin=origin), b"{}").status, 403, origin)

    def test_torzs_tipus_es_alak(self):
        i = self.gdn_ut()["id"]
        u = f"/api/ut/{i}/valaszt"
        self.assertEqual(self.api.kezel("POST", u, hdr(json_=False), b"{}").status, 415)
        self.assertEqual(self.api.kezel("POST", u, hdr(**{"content-type": "text/plain"}), b"{}").status, 415)
        self.assertEqual(self.api.kezel("POST", u, hdr(), b"x" * (ap.MAX_TORZS + 1)).status, 413)
        self.assertEqual(self.api.kezel("POST", u, hdr(), b"nem json").status, 400)
        self.assertEqual(self.api.kezel("POST", u, hdr(), b"[1]").status, 400)
        self.assertEqual(self.api.kezel("POST", u, hdr(), b"\xff\xfe").status, 400)
        self.assertEqual(self.api.kezel("DELETE", u, hdr()).status, 405)
        self.assertEqual(self.api.kezel("PUT", "/api/ut", hdr()).status, 405)
        self.assertEqual(self.get("/api/otletek?ho=x").status, 400)
        self.assertEqual(self.get("/api/otletek?rend=%ff").status, 400)
        self.assertEqual(self.get("/%ff").status, 400)

    def test_fejlecek_csp_nincs_beagyazott(self):
        for v in (self.get("/"), self.get("/api/otletek?max=30000"), self.get("/healthz"), self.get("/nincs"), self.get("/app.js")):
            f = v.fejlec
            self.assertIn("default-src 'self'", f["Content-Security-Policy"])
            self.assertNotIn("unsafe-inline", f["Content-Security-Policy"])
            self.assertNotIn("unsafe-eval", f["Content-Security-Policy"])
            self.assertEqual(f["X-Content-Type-Options"], "nosniff")
        for ut in ("/api/otletek", "/api/allapot", "/api/utak", "/api/varosok"):
            self.assertEqual(self.get(ut).fejlec["Cache-Control"], "no-store", ut)
        self.assertIn("Service-Worker-Allowed", self.get("/sw.js").fejlec)

    def test_ismeretlen_ut_es_oldal_404(self):
        for ut in ("/api/ut/999", "/api/ut/999/napok", "/api/ut/999/etel", "/api/ut/999/herceg", "/api/ut/999/ma", "/api/ut/999/csomag",
                   "/api/nincs", "/nincs", "/api/ut/abc"):
            self.assertEqual(self.get(ut).status, 404, ut)
        for ut in ("/api/ut/999/valaszt", "/api/ut/999/szallas", "/api/ut/999/jarat", "/api/ut/999/archival", "/api/ut/999/fix",
                   "/api/ut/999/utasok", "/api/ut/999/csomag", "/api/ut/999/fix/1/ki"):
            self.assertEqual(self.post(ut, {}).status, 404, ut)
        self.assertEqual(self.net.requests, [])

    def test_naplo_csak_utvonal_es_allapot_szemelyes_adat_nelkul(self):
        with self.assertLogs("wander", level="INFO") as naplo:
            self.post("/api/szemelyek", {"nev": "Titkos Név", "eletkor": 41, "gluten": True})
            i = self.gdn_ut([self.sz.szemelyek()["szemelyek"][0]["id"]])["id"]
            self.get("/api/mikor?cel=GDN")
            self.get(f"/api/ut/{i}/napok")
            self.post(f"/api/ut/{i}/szallas")
            self.get("/api/otletek?max=30000&fok=10")
            logging.getLogger("wander").info("lezárás")
        szoveg = "\n".join(naplo.output)
        for tilos in ("Titkos", "Név", "41", "cel=", "max=", "TESZTKULCS", "gluten"):
            self.assertNotIn(tilos, szoveg)
        self.assertIn("GET /api/mikor 200", szoveg)


class EscapeTest(Case):
    def test_html_a_varosnevben_bolt_es_programnevben_nem_marad_nyersen(self):
        self.sz.tarolo.ajanlat_ment("ryanair", "BUD", [Ajanlat("ZZZ", "Zzyzx <script>x()</script>", "xx", "2027-02-05T10:00", "2027-02-05T12:00",
                                                               "2027-02-07T20:00", "2027-02-07T22:00", 12345, "HUF", ("FR1", "FR2"), s.LEKERVE, "FR")])
        v = self.get("/api/otletek?max=200000&rend=ar")
        self.assertNotIn(b"<script", v.torzs)
        self.assertIn(b"\\u003cscript\\u003e", v.torzs)
        self.assertTrue(any(u["varos"] == "Zzyzx <script>x()</script>" for u in self.j(v)["utak"]))  # a JSON-ban az eredeti szöveg
        i = self.gdn_ut()["id"]
        v = self.post(f"/api/ut/{i}/fix", {"nev": "<img src=x onerror=alert(1)>", "nap": "2027-01-16", "kezd": "15:00", "veg": "16:00"})
        self.assertNotIn(b"<img", v.torzs)
        v = self.get(f"/api/ut/{i}/napok")
        self.assertNotIn(b"<img", v.torzs)
        self.assertIn(b"u003cimg", v.torzs)
        self.net.radar["helyek"][0]["nev"] = "<b>Hely</b>"
        v = self.get(f"/api/ut/{i}/etel")
        self.assertNotIn(b"<b>", v.torzs)
        h = self.j(self.get(f"/api/ut/{i}/herceg"))["antikvariumok"][0]
        v = self.post(f"/api/ut/{i}/valaszt", {"resz": "antik", "igen": True, "azon": h["azon"], "nev": "<u>Bolt</u>", "cim": "<i>c</i>",
                                               "lat": h["lat"], "lon": h["lon"]})
        self.assertNotIn(b"<u>", v.torzs)

    def test_a_kliens_nem_hasznal_html_beszurast(self):
        import re
        for f in (Path(ap.__file__).parent / "static").glob("*.js"):
            kod = f.read_text(encoding="utf-8")
            for tiltott in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "setAttribute(\"on", "javascript:"):
                self.assertNotIn(tiltott, kod, f"{f.name}: {tiltott}")
            self.assertIsNone(re.search(r"\.on[a-z]+\s*=\s*[\"']", kod))


class UtvonalTest(Case):
    def test_otletek_hetiharom_varosok_mikor(self):
        v = self.get("/api/otletek?ho=1&ej=2&max=30000&fok=0&rend=ar")
        self.assertEqual(v.status, 200)
        self.assertTrue(all(u["lekerve"] and u["ar"] is not None for u in self.j(v)["utak"]))
        self.assertTrue(1 <= len(self.j(self.get("/api/hetiharom"))["utak"]) <= 3)
        self.assertGreater(len(self.j(self.get("/api/varosok"))["varosok"]), 90)
        self.assertEqual(self.get("/api/mikor?cel=GDN").status, 200)
        self.assertEqual(self.get("/api/mikor?cel=xx").status, 400)
        self.assertEqual(self.net.requests, [])  # az oldalbetöltés jellegű kérések nem indítanak külső lekérést

    def test_ket_utas_es_szallas_osszege_az_apin_at(self):
        for nev in ("Egyik", "Másik"):
            self.assertEqual(self.post("/api/szemelyek", {"nev": nev, "gluten": nev == "Egyik"}).status, 200)
        idk = [x["id"] for x in self.j(self.get("/api/szemelyek"))["szemelyek"]]
        ut = self.gdn_ut(idk)
        i = ut["id"]
        self.post(f"/api/ut/{i}/valaszt", {"resz": "ut", "igen": True})
        v = self.j(self.post(f"/api/ut/{i}/valaszt", {"resz": "szallas", "igen": True, "ar": 60000, "link": "https://pelda.example/szoba"}))
        self.assertEqual(v["osszes"]["ossz"], 2 * 10940 + 60000)
        self.assertEqual(v["osszes"]["fo"], 2)
        self.assertEqual(self.post(f"/api/ut/{i}/valaszt", {"resz": "szallas", "igen": True, "ar": 5, "link": "javascript:alert(1)"}).status, 400)
        v = self.j(self.post(f"/api/ut/{i}/utasok", {"utasok": idk[:1]}))
        self.assertEqual((v["fo"], v["osszes"]["ossz"]), (1, 10940 + 60000))
        self.assertEqual(self.post("/api/szemelyek/%d/archival" % idk[0], {}).status, 200)
        self.assertEqual(len(self.j(self.get("/api/szemelyek"))["szemelyek"]), 1)

    def test_szallaskeres_egy_hivas_masodszor_gyorsitotarbol(self):
        i = self.gdn_ut()["id"]
        v1 = self.post(f"/api/ut/{i}/szallas")
        self.assertEqual(v1.status, 200)
        self.assertEqual(len(self.net.kerelek("serpapi.com")), 1)
        v2 = self.post(f"/api/ut/{i}/szallas")
        self.assertEqual(len(self.net.kerelek("serpapi.com")), 1)
        self.assertEqual(self.j(v1)["javaslatok"], self.j(v2)["javaslatok"])
        self.assertEqual(self.j(v2)["keret"]["maradek"], self.j(self.get("/api/allapot"))["serpapi_maradek"])
        self.assertNotIn(s.KULCS.encode(), v1.torzs + v2.torzs)

    def test_kulcs_nelkul_is_indul_radar_nelkul_ertheto_jelzes(self):
        sz = s.szolgaltatas(self.dir.name + "/x", net=self.net, kulcs=False, radar=False, katalogus=False)
        self.addCleanup(sz.close)
        s.betolt_ajanlatok(sz)
        a = ap.Api(sz, ap.alap_hostok(8100))
        al = json.loads(a.kezel("GET", "/api/allapot", hdr(json_=False)).torzs)
        self.assertEqual((al["kulcs"], al["radar"], al["katalogus"], al["serpapi_maradek"]), (False, False, False, None))
        i = json.loads(a.kezel("POST", "/api/ut", hdr(), json.dumps({"ajanlat": s.GDN_AJANLAT}).encode()).torzs)["id"]
        e = json.loads(a.kezel("GET", f"/api/ut/{i}/etel", hdr(json_=False)).torzs)
        self.assertFalse(e["elerheto"])
        self.assertIn("nincs beállítva", e["uzenet"])
        sz_ = json.loads(a.kezel("POST", f"/api/ut/{i}/szallas", hdr(), b"{}").torzs)
        self.assertFalse(sz_["elerheto"])
        self.assertEqual(self.net.kerelek("serpapi.com"), [])
        self.assertEqual(a.kezel("GET", f"/api/ut/{i}/napok", hdr(json_=False)).status, 200)  # a terv radar nélkül is megvan

    def test_ujrainditas_utan_az_ut_megvan(self):
        i = self.gdn_ut()["id"]
        self.post(f"/api/ut/{i}/valaszt", {"resz": "ut", "igen": True})
        elotte = self.j(self.get(f"/api/ut/{i}"))
        self.sz.close()
        sz2 = s.szolgaltatas(self.dir.name, net=self.net)
        self.addCleanup(sz2.close)
        a2 = ap.Api(sz2, ap.alap_hostok(8100))
        self.assertEqual(json.loads(a2.kezel("GET", f"/api/ut/{i}", hdr(json_=False)).torzs), elotte)
        self.assertEqual(json.loads(a2.kezel("GET", "/api/utak", hdr(json_=False)).torzs)["utak"][0]["id"], i)

    def test_csomag_fix_es_napok_utvonalak(self):
        i = self.gdn_ut()["id"]
        c = self.j(self.get(f"/api/ut/{i}/csomag"))
        elso = c["csomag"]["categories"][0]["items"][0]["id"]
        self.assertTrue(self.j(self.post(f"/api/ut/{i}/csomag", {"id": elso, "kesz": True}))["csomag"]["categories"][0]["items"][0]["kesz"])
        ut = self.j(self.post(f"/api/ut/{i}/fix", {"nev": "Koncert", "nap": "2027-01-16", "kezd": "15:00", "veg": "17:00"}))
        n = self.ut_napok(i, "feszes")
        self.assertTrue(any(e["tipus"] == "fix" for d in n["napok"] for e in d["elemek"]))
        self.assertEqual(self.post(f"/api/ut/{i}/fix", {"nev": "Átfedő", "nap": "2027-01-16", "kezd": "16:00", "veg": "18:00"}).status, 400)
        ki = self.j(self.post(f"/api/ut/{i}/fix/{ut['fixek'][0]['id']}/ki"))
        self.assertEqual(ki["fixek"], [])

    def ut_napok(self, i, tempo):
        v = self.get(f"/api/ut/{i}/napok?tempo={tempo}")
        self.assertEqual(v.status, 200)
        return self.j(v)

    def test_statikus_fajlok_es_ma(self):
        v = self.get("/")
        self.assertEqual((v.status, v.fejlec["Content-Type"]), (200, "text/html; charset=utf-8"))
        i = self.gdn_ut()["id"]
        m = self.j(self.get(f"/api/ut/{i}/ma"))
        self.assertIn("terv", m)
        self.assertEqual(m["kartya"]["code"], "PL")


class ValodiSzerverTest(unittest.TestCase):
    """Egy igazi socketes kör a helyi címen (a külső hívás ettől még lehetetlen: a transport injektált)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.net = s.Net()
        self.sz = s.szolgaltatas(self.dir.name, net=self.net)
        s.betolt_ajanlatok(self.sz)
        self.srv = szerver.epit(self.sz, "127.0.0.1", 0)
        self.port = self.srv.server_port
        t = threading.Thread(target=self.srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close(), self.sz.close()))

    def test_csak_a_megadott_kliensektol(self):
        """Az úti dátumok elárulják, mikor üres a lakás: a belső hálózat többi eszköze nem érheti el közvetlenül."""
        for kliensek, var in (({"192.0.2.7"}, 403), ({"127.0.0.1"}, 200), (set(), 200)):
            self.srv.kliensek = frozenset(kliensek)
            for ut in ("/", "/api/utak", "/app.js"):
                self.assertEqual(self.kerj("GET", ut)[0], var, (kliensek, ut))
            self.assertEqual(self.kerj("GET", "/healthz")[0], 200)
        self.assertEqual(self.net.requests, [])

    def kerj(self, m, ut, torzs=None, **fej):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Sec-Fetch-Site": "same-origin"}
        h.update(fej)
        if torzs is not None:
            h["Content-Type"] = "application/json"
        c.request(m, ut, body=torzs, headers=h)
        r = c.getresponse()
        adat = r.read()
        c.close()
        return r.status, dict(r.getheaders()), adat

    def test_korbeforgas_host_es_eredet(self):
        st, fej, adat = self.kerj("GET", "/healthz")
        self.assertEqual((st, json.loads(adat)), (200, {"status": "ok"}))
        self.assertIn("default-src 'self'", fej["Content-Security-Policy"])
        self.assertEqual(self.kerj("GET", "/healthz", Host="evil.example")[0], 421)
        st, _, adat = self.kerj("POST", "/api/ut", json.dumps({"ajanlat": s.GDN_AJANLAT}), **{"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st, 403)
        st, _, adat = self.kerj("POST", "/api/ut", json.dumps({"ajanlat": s.GDN_AJANLAT}))
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(adat)["cim"], "Gdańsk")
        st, _, _ = self.kerj("POST", "/api/ut", "x" * (ap.MAX_TORZS + 5))
        self.assertEqual(st, 413)
        st, _, adat = self.kerj("GET", "/")
        self.assertEqual(st, 200)
        self.assertEqual(self.net.requests, [])


if __name__ == "__main__":
    unittest.main()
