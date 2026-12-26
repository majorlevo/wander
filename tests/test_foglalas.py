"""3.3: foglalás beillesztése szövegből és PDF-ből. Minden minta kitalált; semmi nem mentődik jóváhagyás nélkül."""
import base64
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app_api import Case  # noqa: E402
from utazas_tervezo import foglalas  # noqa: E402
from utazas_tervezo.app import foglalas_ut  # noqa: E402

VAROSOK = json.loads((Path(__file__).resolve().parents[1] / "src/utazas_tervezo/varosok.json").read_text(encoding="utf-8"))

RYANAIR = """Your booking is confirmed
Booking reference: ZZTEST
FR 1234
Budapest (BUD) - Prague (PRG)
Mon, 01 Mar 2027
Departure 07:05  Arrival 08:25

FR 5678
Prague (PRG) - Budapest (BUD)
Thu, 04 Mar 2027
Departure 19:40  Arrival 21:00
Total paid: HUF 34,980
"""
WIZZ = """Wizz Air útiterv
Foglalási szám: QQQ111
W6 2201  2027. 03. 10.  BUD - BCN  06:00 - 08:35
W6 2202  2027. 03. 14.  BCN - BUD  21:10 - 23:40
Végösszeg: 45 000 Ft
"""
BOOKING = """Booking.com
Booking confirmation for Kitalált Panzió Praha
Confirmation number: 1234567890
PIN code: 4321
Check-in
Monday, 1 March 2027 (from 14:00)
Check-out
Thursday, 4 March 2027 (until 11:00)
Address: Kitalálná 12, 110 00 Prague, Czech Republic
Total price: € 120.50
"""
AIRBNB = """You're going to Prague!
Reservation code: HMTEST99
Check-in: Mar 1, 2027
Checkout: Mar 4, 2027
You're staying at: Example Loft
Address
Smyšlená 5, Prague
Door code: 7788
Total (HUF) HUF 60,000
"""
VONAT = """Vonatjegy (kitalált)
2027. március 4.
Prága → Bécs   09:10 - 13:05   railjet
"""


class OlvasasTest(unittest.TestCase):
    def test_ryanair(self):
        t = foglalas.olvas(RYANAIR, VAROSOK)
        self.assertEqual([(x["jarat"], x["honnan"], x["hova"], x["oi"], x["oe"]) for x in t["repulok"]],
                         [("FR1234", "BUD", "PRG", "2027-03-01T07:05", "2027-03-01T08:25"),
                          ("FR5678", "PRG", "BUD", "2027-03-04T19:40", "2027-03-04T21:00")])
        self.assertEqual((t["foglalasszam"], t["ar"], t["szallasok"]), ("ZZTEST", 34980, []))

    def test_wizz(self):
        t = foglalas.olvas(WIZZ, VAROSOK)
        self.assertEqual([(x["honnan"], x["hova"], x["nap"]) for x in t["repulok"]],
                         [("BUD", "BCN", "2027-03-10"), ("BCN", "BUD", "2027-03-14")])
        self.assertEqual(t["ar"], 45000)

    def test_booking(self):
        (sz,), = [foglalas.olvas(BOOKING, VAROSOK)["szallasok"]]
        self.assertEqual((sz["nev"], sz["tol"], sz["ig"], sz["cel"], sz["kod"], sz["ajtokod"]),
                         ("Kitalált Panzió Praha", "2027-03-01", "2027-03-04", "PRG", "1234567890", "4321"))
        self.assertIsNone(sz["ar"])  # idegen pénznem: nincs átváltás
        self.assertEqual(sz["ar_idegen"], "120.50 €")

    def test_airbnb(self):
        (sz,), = [foglalas.olvas(AIRBNB, VAROSOK)["szallasok"]]
        self.assertEqual((sz["nev"], sz["tol"], sz["ig"], sz["ar"], sz["ajtokod"], sz["cim"]),
                         ("Example Loft", "2027-03-01", "2027-03-04", 60000, "7788", "Smyšlená 5, Prague"))

    def test_vonat(self):
        (v,), = [foglalas.olvas(VONAT, VAROSOK)["vonatok"]]
        self.assertEqual((v["honnan"], v["hova"], v["oi"], v["oe"]), ("PRG", "VIE", "2027-03-04T09:10", "2027-03-04T13:05"))


class ApiTest(Case):
    def olvas(self, **adat):
        return self.post("/api/foglalas/olvas", adat)

    def test_javaslat_nem_ment_jovahagyas_igen(self):
        t = self.j(self.olvas(szoveg=RYANAIR + "\n" + AIRBNB))
        self.assertEqual(t["hianyzik"], [])
        self.assertEqual([(m["cel"], m["tol"], m["ig"]) for m in t["megallok"]], [("PRG", "2027-03-01", "2027-03-04")])
        self.assertEqual(self.j(self.get("/api/utak"))["utak"], [])
        u = self.j(self.post("/api/foglalas/ment", t))
        self.assertEqual((u["cel"], u["oe"], u["vi"]), ("PRG", "2027-03-01T08:25", "2027-03-04T19:40"))
        self.assertEqual(u["reszek"]["szallas"]["nev"], "Example Loft")
        self.assertEqual(len(self.sz.foglalas_adatok(u["id"])), 2)
        self.assertEqual(self.j(self.post("/api/foglalas/ment", t))["id"], u["id"])  # kétszer nem lesz két út

    def test_tobb_varos_korut(self):
        t = self.j(self.olvas(szoveg="FR 11 2027-03-01 (BUD) (PRG) 07:00 08:00\nvonat\nFR 12 2027-03-04 (PRG) (VIE) 09:00 10:00\n"
                                     "FR 13 2027-03-06 (VIE) (BUD) 18:00 19:00"))
        u = self.j(self.post("/api/foglalas/ment", t))
        self.assertEqual([m["cel"] for m in u["megallok"]], ["PRG", "VIE"])
        self.assertEqual(u["szakaszok"][1]["kezdet"], "2027-03-04T09:00")

    def test_ertelmetlen_es_nagy(self):
        self.assertEqual(self.olvas(szoveg="szia").status, 400)
        self.assertEqual(self.olvas().status, 400)
        self.assertEqual(self.olvas(szoveg="x" * 50000).status, 400)  # nagyobb törzs itt megengedett
        self.assertEqual(self.post("/api/ut", {"x": "y" * 50000}).status, 413)

    def test_pdf_a_memoriaban(self):
        with mock.patch.object(foglalas_ut.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout=WIZZ.encode())
            t = self.j(self.olvas(pdf=base64.b64encode(b"%PDF-1.4 kitalalt").decode()))
        self.assertEqual(len(t["labak"]), 2)
        self.assertEqual(run.call_args.kwargs["input"], b"%PDF-1.4 kitalalt")
        self.assertEqual(run.call_args.args[0][-2:], ("-", "-"))  # nincs fájl
        with mock.patch.object(foglalas_ut.subprocess, "run", side_effect=FileNotFoundError):
            r = self.olvas(pdf=base64.b64encode(b"%PDF-1.4").decode())
        self.assertEqual(r.status, 400)
        self.assertEqual(self.olvas(pdf=base64.b64encode(b"nem pdf").decode()).status, 400)


if __name__ == "__main__":
    unittest.main()
