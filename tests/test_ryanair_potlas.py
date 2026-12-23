"""Ryanair: (ország, típus) forgatás, hétvégi napszűrő, országonkénti csonkaság-felismerés és egyenkénti pótlás."""
import json
import re
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from home_common import cache as cc, fetch as ft  # noqa: E402
from utazas_tervezo.forras import ryanair as ry  # noqa: E402
from utazas_tervezo.tarolo import Tarolo  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "ryanair"
HETVEGE = json.loads((FIX / "it-hetvege.json").read_text(encoding="utf-8"))
HOSSZABB = json.loads((FIX / "it-hosszabb-csonka.json").read_text(encoding="utf-8"))
T0 = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
MA = date(2026, 12, 23)


class Ora:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


def hosszabbra(fare):
    """Egy hétvégi minta-járatból hosszabb utat csinál (a hazaút +3 nap)."""
    f = json.loads(json.dumps(fare))
    for kulcs in ("departureDate", "arrivalDate"):
        d = datetime.fromisoformat(f["inbound"][kulcs]) + timedelta(days=3)
        f["inbound"][kulcs] = d.isoformat()
    return f


class Net:
    """Az olasz minták szerint válaszol: ország+típus -> a megfelelő minta; repülőtér -> annak járatai; más ország üres."""

    def __init__(self):
        self.requests = []

    def kerdesek(self):
        return [dict(parse_qsl(urlsplit(r.url).query)) for r in self.requests]

    def __call__(self, req):
        self.requests.append(req)
        q = dict(parse_qsl(urlsplit(req.url).query))
        fares = []
        if q.get("arrivalCountryCode") == "it":
            fares = (HETVEGE if q["durationFrom"] == "2" else HOSSZABB)["fares"]
        elif "arrivalAirportIataCode" in q:
            fares = [f for f in HETVEGE["fares"] if f["outbound"]["arrivalAirport"]["iataCode"] == q["arrivalAirportIataCode"]]
            if q["durationFrom"] == "4":
                fares = [hosszabbra(f) for f in fares]
        return ft.RawResponse(200, {"content-type": "application/json"}, json.dumps({"fares": fares}).encode())


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.d = Path(self.dir.name)
        self.ora = Ora()
        self.net = Net()
        self.src = ry.forras(self.d / "szamlalo.json", ora=self.ora)
        f = ft.Fetcher("utazas-tervezo-teszt/0.1", {ry.FORRAS_ID: self.src}, transport=self.net, sleep=lambda s: None,
                       min_interval_s=0, now=self.ora)
        self.cf = cc.CachedFetcher(f, cc.Cache(":memory:", ttl_s=60, clock=self.ora), stale_if_error=True)
        self.t = Tarolo(":memory:")
        self.potlas = ry.PotlasiSor(self.d / "potlas.json")

    def forgat(self, *egysegek):
        return ry.Forgatas(self.d / "forgatas.json", egysegek)

    def futtat(self, fg, **kw):
        kw.setdefault("legfeljebb", ry.NAPI_KORLAT)
        return ry.frissit_es_tarol(self.cf, fg, self.t, ma=MA, potlas=self.potlas, **kw)


class ParameterTest(unittest.TestCase):
    def test_weekend_and_longer_parameters(self):
        h = ry.kerelem_parameterek(orszag="it", tol=MA, ig=MA + timedelta(days=70), tipus="hetvege")
        self.assertEqual((h["durationFrom"], h["durationTo"]), (2, 3))
        self.assertEqual((h["outboundDepartureDaysOfWeek"], h["inboundDepartureDaysOfWeek"]), ("FRIDAY,SATURDAY", "SUNDAY,MONDAY"))
        l = ry.kerelem_parameterek(orszag="it", tol=MA, ig=MA + timedelta(days=70), tipus="hosszabb")
        self.assertEqual((l["durationFrom"], l["durationTo"]), (4, 7))
        self.assertNotIn("outboundDepartureDaysOfWeek", l)
        a = ry.kerelem_parameterek(orszag="it", tol=MA, ig=MA, tipus="hetvege", celpont="trn")
        self.assertEqual(a["arrivalAirportIataCode"], "TRN")
        self.assertNotIn("arrivalCountryCode", a)
        with self.assertRaises(ValueError):
            ry.kerelem_parameterek(orszag="it", tol=MA, ig=MA, tipus="nincs")

    def test_uppercase_country_is_lowercased_or_refused(self):
        self.assertEqual(ry.kerelem_parameterek(orszag="IT", tol=MA, ig=MA)["arrivalCountryCode"], "it")
        for rossz in ("ITA", "1x", "", "i"):
            with self.assertRaises(ValueError):
                ry.orszagkod(rossz)
        self.assertEqual(ry.Forgatas("x.json", (("IT", "hetvege"),)).egysegek, (("it", "hetvege"),))

    def test_units_are_country_type_pairs(self):
        self.assertEqual(len(ry.EGYSEGEK), len(ry.ORSZAGOK) * 2)
        self.assertEqual(ry.EGYSEGEK[:2], (("al", "hetvege"), ("al", "hosszabb")))


class WeekendFilterTest(Case):
    def test_client_side_day_filter_drops_midweek_trips(self):
        adat = json.loads(json.dumps(HETVEGE))
        # 1. csütörtök -> vasárnap (3 éj): csak az indulási nap rossz; 2. szombat -> kedd (3 éj): csak a hazaút napja rossz
        for f, (oda, vissza) in zip(adat["fares"][:2], (("2027-01-14", "2027-01-17"), ("2027-01-16", "2027-01-19"))):
            for ut, d in (("outbound", oda), ("inbound", vissza)):
                for k in ("departureDate", "arrivalDate"):
                    f[ut][k] = f[ut][k].replace(f[ut][k][:10], d)
        self.net.__class__ = type("N2", (Net,), {"__call__": lambda s, req: (s.requests.append(req),
                                  ft.RawResponse(200, {}, json.dumps(adat).encode()))[1]})
        a, _, _ = ry.lekerdez(self.cf, "it", tol=MA, ig=MA + timedelta(days=70), tipus="hetvege")
        self.assertEqual(len(a), 10)
        self.assertTrue(all(x.ejszaka in (2, 3) for x in a))


class CsonkasagTest(Case):
    def test_truncated_country_list_is_recognised_and_missing_queued(self):
        fg = self.forgat(("it", "hetvege"), ("it", "hosszabb"))
        aj, jegyzet, _ = self.futtat(fg, legfeljebb=2)
        self.assertEqual(ry.hianyzo_celok(ry.celok(ry.ertelmez(HOSSZABB, "x")), self.t.ismert_celok("it")), ["TRN", "TSF"])
        self.assertEqual([(e["orszag"], e["tipus"], e["cel"]) for e in self.potlas.elemek()],
                         [("it", "hosszabb", "TRN"), ("it", "hosszabb", "TSF")])
        self.assertTrue(any("it/hosszabb: csonka lista, hiányzik: TRN, TSF" in j for j in jegyzet))
        # a teljes (hétvégi) országos válaszra nincs jelzés
        self.assertFalse(any(e["tipus"] == "hetvege" for e in self.potlas.elemek()))

    def test_known_destinations_are_learned_from_stored_offers(self):
        # egy korábbi futás tárolta a hétvégit; ez a futás (új folyamat) csak a hosszabbat kéri
        self.t.ajanlat_ment(ry.FORRAS_ID, ry.HONNAN, ry.ertelmez(HETVEGE, "2026-12-22T10:00:00Z"))
        self.assertEqual(len(self.t.ismert_celok("it")), 12)
        self.assertEqual(self.t.ismert_celok("IT"), self.t.ismert_celok("it"))
        self.futtat(self.forgat(("it", "hosszabb")), legfeljebb=1)
        self.assertEqual({e["cel"] for e in self.potlas.elemek()}, {"TRN", "TSF"})

    def test_missing_are_fetched_one_by_one_before_rotation_and_leave_the_queue(self):
        fg = self.forgat(("it", "hetvege"), ("it", "hosszabb"))
        self.futtat(fg, legfeljebb=2)
        self.net.requests.clear()
        self.ora.now += timedelta(days=1)  # új nap: új keret, a gyorsítótár is lejárt
        fg2 = self.forgat(("it", "hetvege"), ("it", "hosszabb"))
        aj, jegyzet, szam = self.futtat(fg2, legfeljebb=4)
        k = self.net.kerdesek()
        self.assertEqual([x.get("arrivalAirportIataCode") for x in k[:2]], ["TRN", "TSF"])  # előbb a pótlás, egyenként
        self.assertTrue(all("arrivalCountryCode" not in x and x["durationFrom"] == "4" for x in k[:2]))
        self.assertTrue(all(x.get("arrivalCountryCode") == "it" for x in k[2:]))  # utána a forgatás
        self.assertEqual(len(k), 4)
        self.assertEqual(self.potlas.elemek(), [])
        self.assertEqual({a.cel for a in self.t.ajanlatok(cel="TRN", forras=ry.FORRAS_ID)}, {"TRN"})  # a pótolt ajánlat tárolt
        self.assertEqual({a.cel for a in self.t.ajanlatok(ejszaka=(4, 7)) if a.cel in ("TRN", "TSF")},
                         {"TRN", "TSF"})  # a pótolt hosszabb utak tároltak

    def test_a_destination_without_fares_is_not_requeued_every_day(self):
        self.potlas.hozzaad("it", "hosszabb", "XXX", MA)
        self.futtat(self.forgat(("pl", "hetvege")), legfeljebb=2)  # a pótlás üres választ kap, de megtörtént
        self.assertEqual(self.potlas.elemek(), [])
        self.assertFalse(self.potlas.hozzaad("it", "hosszabb", "XXX", MA + timedelta(days=3)))
        self.assertTrue(self.potlas.hozzaad("it", "hosszabb", "XXX", MA + timedelta(days=7)))
        self.assertFalse(self.potlas.hozzaad("it", "hosszabb", "XXX", MA + timedelta(days=7)))  # már sorban áll

    def test_queue_survives_restart(self):
        self.potlas.hozzaad("it", "hosszabb", "TRN", MA)
        self.assertEqual(ry.PotlasiSor(self.d / "potlas.json").elemek(),
                         [{"orszag": "it", "tipus": "hosszabb", "cel": "TRN"}])
        (self.d / "potlas.json").write_text("nem json")
        self.assertEqual(ry.PotlasiSor(self.d / "potlas.json").elemek(), [])


class KeretTest(Case):
    def test_whole_day_stays_within_10_requests_and_the_11th_is_refused(self):
        fg = ry.Forgatas(self.d / "forgatas.json")
        self.futtat(fg)  # 36 egység, 10 kérés
        self.assertEqual(len(self.net.requests), 10)
        self.assertEqual(self.src.quota.used(), 10)
        # ugyanazon a napon újra: a keret elfogyott, nem megy ki több (a gyorsítótár 60 s: lejárat után sem)
        self.ora.now += timedelta(minutes=5)
        aj, jegyzet, _ = self.futtat(fg)
        self.assertEqual(len(self.net.requests), 10)
        self.assertTrue(any("leállt" in j or "régi adat" in j for j in jegyzet))
        with self.assertRaises(ft.QuotaExceeded):
            ry.lekerdez(self.cf, "pl", tol=MA, ig=MA + timedelta(days=9), tipus="hosszabb")

    def test_pot_requests_count_in_the_daily_ten_and_leave_room_for_rotation_next_day(self):
        for c in ("TRN", "TSF", "BRI", "CAG", "CIA"):
            self.potlas.hozzaad("it", "hosszabb", c, MA)
        self.futtat(ry.Forgatas(self.d / "forgatas.json"))
        k = self.net.kerdesek()
        self.assertEqual(len(k), 10)
        self.assertEqual(sum(1 for x in k if "arrivalAirportIataCode" in x), ry.POTLAS_MAX)  # legfeljebb 3 pótlás
        self.assertEqual(len(self.potlas.elemek()), 2)

    def test_no_uppercase_country_code_ever_leaves(self):
        fg = ry.Forgatas(self.d / "forgatas.json", (("IT", "hetvege"), ("Pl", "hosszabb"), "DE"))
        self.futtat(fg, legfeljebb=3)
        for x in self.net.kerdesek():
            if "arrivalCountryCode" in x:
                self.assertRegex(x["arrivalCountryCode"], r"^[a-z]{2}$")
        self.assertEqual(len(self.net.requests), 3)
        for r in self.net.requests:  # a teljes URL-ben sincs nagybetűs országkód-paraméter
            self.assertIsNone(re.search(r"arrivalCountryCode=[A-Za-z]*[A-Z]", r.url))


if __name__ == "__main__":
    unittest.main()
