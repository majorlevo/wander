"""`otletek` élő mód: Ryanair-forgatás + heti 3 deals-hívás, mintából, letiltott hálózattal."""
import contextlib
import io
import json
import os
import socket
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from home_common import fetch as ft  # noqa: E402
from utazas_tervezo import cli  # noqa: E402

KULCS = "ELOTESZTKULCS-9876543210"
MA = date(2026, 12, 23)
FIX = ROOT / "tests" / "fixtures"


def olvas(nev):
    return json.loads((FIX / nev).read_text(encoding="utf-8"))


CSONKA = olvas("ryanair/csonka-jan.json")


class Net:
    def __init__(self):
        self.requests = []

    def __call__(self, req):
        self.requests.append(req)
        q = dict(parse_qsl(urlsplit(req.url).query))
        if urlsplit(req.url).hostname == "serpapi.com":
            return ft.RawResponse(200, {}, json.dumps(olvas("serpapi/deals.json")).encode())
        orszag = q.get("arrivalCountryCode")
        if orszag == "it":
            adat = olvas("ryanair/it-hetvege.json" if q["durationFrom"] == "2" else "ryanair/it-hosszabb-csonka.json")
        else:
            adat = dict(CSONKA)
            adat["fares"] = [f for f in CSONKA["fares"] if f["outbound"]["arrivalAirport"]["city"]["countryCode"] == orszag]
        return ft.RawResponse(200, {}, json.dumps(adat).encode())

    def host(self, nev):
        return [r for r in self.requests if urlsplit(r.url).hostname == nev]


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.d = Path(self.dir.name)
        (self.d / "kulcs").write_text(KULCS + "\n")
        self.adat = self.d / "adat"
        self.env = {cli.ADATKONYVTAR_ENV: str(self.adat), "UTAZAS_SERPAPI_KULCSFAJL": str(self.d / "kulcs")}

    def elo(self, env=None, transport=None):
        ki, hiba = [], []
        rc = cli.otletek_elo(self.env if env is None else env, MA, None, ki=ki.append, hiba=hiba.append, transport=transport,
                              fetcher_kw={"sleep": lambda s: None, "min_interval_s": 0})
        return rc, "\n".join(ki), "\n".join(hiba)


class BeallitasTest(Case):
    def test_missing_settings_give_clear_message_and_exit_code_2(self):
        def tilos(*a, **k):
            raise AssertionError("hálózati hívás beállítás nélkül")
        with mock.patch.object(socket.socket, "connect", tilos), mock.patch("socket.create_connection", tilos):
            rc, ki, hiba = self.elo(env={})
            self.assertEqual((rc, ki), (2, ""))
            self.assertIn(cli.ADATKONYVTAR_ENV, hiba)
            rc, ki, hiba = self.elo(env={cli.ADATKONYVTAR_ENV: str(self.adat)})  # van adatkönyvtár, nincs kulcs
            self.assertEqual((rc, ki), (2, ""))
            self.assertIn("UTAZAS_SERPAPI_KULCSFAJL", hiba)
            rc, _, hiba = self.elo(env={**self.env, "UTAZAS_SERPAPI_KULCSFAJL": str(self.d / "nincs-ilyen")})
            self.assertEqual(rc, 2)
            self.assertIn("nem olvasható", hiba)
            self.assertFalse(self.adat.exists())  # beállítás nélkül semmit sem hoz létre

    def test_main_entry_point_returns_2_without_environment(self):
        ki, hiba = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), contextlib.redirect_stdout(ki), contextlib.redirect_stderr(hiba):
            rc = cli.main(["otletek", "--ma", "2026-12-23"])
        self.assertEqual(rc, 2)
        self.assertIn(cli.ADATKONYVTAR_ENV, hiba.getvalue())


class EloFutasTest(Case):
    def futtat(self, net):
        (self.adat).mkdir(exist_ok=True)
        (self.adat / "ryanair-forgatas.json").write_text('{"kovetkezo": 24}')  # az olasz egységeknél kezd
        return self.elo(transport=net)

    def test_live_run_prints_three_trips_within_budgets_and_never_prints_the_key(self):
        net = Net()
        rc, ki, hiba = self.futtat(net)
        self.assertEqual((rc, hiba), (0, ""))
        sorok = [s for s in ki.splitlines() if s.startswith(("Hétvégi", "Hosszabb", "Meleg"))]
        self.assertEqual([s.split(":")[0] for s in sorok], ["Hétvégi", "Hosszabb", "Meleg"])
        self.assertEqual(len({s.split("(")[1].split(")")[0] for s in sorok}), 3)
        self.assertIn("ár lekérve:", ki)
        self.assertEqual(len(net.host("services-api.ryanair.com")), 10)  # a napi keret
        self.assertEqual(len(net.host("serpapi.com")), 3)  # a heti deals-keret
        self.assertIn("Óra nélküli", ki)  # a deals ajánlatai órák nélkül, külön
        self.assertIn("csonka lista, hiányzik: TRN, TSF", ki)
        for r in net.host("serpapi.com"):
            self.assertEqual(urlsplit(r.url).path, "/search.json")
        self.assertNotIn(KULCS, ki + hiba)
        for f in self.adat.rglob("*"):
            if f.is_file():
                self.assertNotIn(KULCS.encode(), f.read_bytes(), f.name)

    def test_second_run_same_day_sends_nothing_more(self):
        net = Net()
        self.futtat(net)
        n = len(net.requests)
        rc, ki, _ = self.elo(transport=net)
        self.assertEqual(rc, 0)
        self.assertEqual(len(net.requests), n)  # se Ryanair (10/10), se deals (3/3 és gyorsítótár)
        self.assertIn("Heti három út", ki)  # a tárolt ajánlatokból továbbra is kiírja
        self.assertIn("Jegyzet:", ki)

    def test_dead_network_still_prints_from_the_store_and_exits_0(self):
        net = Net()
        self.futtat(net)

        def halott(req):
            raise ft.NetworkError("hálózati hiba")
        (self.adat / "ryanair-szamlalo.json").unlink()  # új napnak megfelelő üres keret...
        (self.adat / "serpapi-heti-deals.json").unlink()
        for f in self.adat.glob("gyorsitotar.sqlite*"):
            f.rename(f.with_name(f.name + ".mentes"))  # ...és üres gyorsítótár
        rc, ki, _ = self.elo(transport=halott)
        self.assertEqual(rc, 0)
        self.assertIn("Hétvégi:", ki)
        self.assertIn("Jegyzet:", ki)
        self.assertNotIn(KULCS, ki)


if __name__ == "__main__":
    unittest.main()
