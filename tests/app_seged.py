"""Közös segéd a Wander app tesztjeihez: mintaválaszos transport, óra, szolgáltatás ideiglenes adatkönyvtárral."""
import json
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from home_common import fetch as ft  # noqa: E402
from utazas_tervezo.app.szolgaltatas import Szolgaltatas  # noqa: E402
from utazas_tervezo.forras import ryanair as ry, serpapi as sp  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
T0 = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
LEKERVE = "2026-12-23T10:00:00Z"
KULCS = "TESZTKULCS-0123456789abcdef"
RADAR = "https://radar.example.test"


def fix(nev):
    return json.loads((FIX / nev).read_text(encoding="utf-8"))


def tilos(*a, **k):
    raise AssertionError("valódi hálózati hívás")


def tiltott_halozat():
    """Context-manager-szerű: a socket kapcsolódás tiltása (a mintaválasz a Fetcher transportján át jön)."""
    return mock.patch.object(socket.socket, "connect", tilos)


class Net:
    """Host és motor szerint mintaválasz; a státusz és a törzs felülírható; minden kérés rögzül."""

    def __init__(self):
        self.requests, self.status, self.radar = [], {}, fix("radar-scout-gdansk.json")

    def kerelek(self, host):
        return [r for r in self.requests if urlsplit(r.url).hostname == host]

    def __call__(self, req):
        self.requests.append(req)
        u = urlsplit(req.url)
        q = dict(parse_qsl(u.query))
        st = self.status.get(u.hostname, 200)
        if st != 200:
            return ft.RawResponse(st, {}, b'{"error": "hiba"}')
        h = u.hostname
        if h == "overpass-api.de":
            adat = fix("osm-gdansk.json")
        elif h == "en.wikivoyage.org":
            adat = fix("wikivoyage-gdansk.json")
        elif h == "www.wikidata.org":
            adat = fix("wikidata-gdansk.json")
        elif h == "photon.komoot.io":
            adat = fix("photon-gdansk-ksiegarnia.json" if "ksi" in q["q"] else "photon-gdansk-antykwariat.json")
        elif h == "radar.example.test":
            adat = self.radar
        elif h == "serpapi.com":
            adat = fix({"booking": "serpapi/booking-gdansk.json", "google_flights": "serpapi/flights-bud-gdn.json",
                        "google_flights_deals": "serpapi/deals.json"}[q["engine"]])
        else:
            raise AssertionError(f"ismeretlen host: {h}")
        return ft.RawResponse(200, {"content-type": "application/json"}, json.dumps(adat).encode())


class Ora:
    def __init__(self, t=T0):
        self.now = t

    def __call__(self):
        return self.now


def szolgaltatas(adatk, *, net=None, kulcs=True, radar=True, katalogus=True, ora=None, env_extra=None):
    adatk = Path(adatk)
    env = {}
    if kulcs:
        (adatk / "kulcs.txt").parent.mkdir(parents=True, exist_ok=True)
        (adatk / "kulcs.txt").write_text(KULCS, encoding="utf-8")
        env[sp.KULCSFAJL_ENV] = str(adatk / "kulcs.txt")
    if radar:
        env["UTAZAS_RADAR_URL"] = RADAR
    env.update(env_extra or {})
    hom = {("GDN", 1): 1.0, ("GDN", 2): 2.0, ("BCN", 1): 15.0, ("CAG", 1): 16.0}
    return Szolgaltatas(adatk / "adat", env=env, ora=ora or Ora(), transport=net or Net(),
                        fetcher_kw={"sleep": lambda s: None, "min_interval_s": 0},
                        katalogus=fix("kisherceg-minta.json") if katalogus else [],
                        homerseklet=lambda cel, honap: hom.get((cel, honap)))


def betolt_ajanlatok(sz, *, deals=False):
    """A Ryanair-minták (csonka-jan + teljes-dec) a tárolóba; opcionálisan a SerpApi-deals minta (óra nélküli ajánlatok)."""
    for f in ("teljes-dec.json", "csonka-jan.json"):
        sz.tarolo.ajanlat_ment("ryanair", "BUD", ry.ertelmez(fix("ryanair/" + f), LEKERVE))
    if deals:
        sz.tarolo.ajanlat_ment(sp.AJANLAT_FORRAS, sp.HONNAN, sp.deals_ertelmez(fix("serpapi/deals.json"), LEKERVE))


GDN_AJANLAT = {"cel": "GDN", "oi": "2027-01-15T10:35", "vi": "2027-01-17T11:55"}
