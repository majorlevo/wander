"""Lekérők a Wander apphoz: Overpass, Wikivoyage, Wikidata, Photon és a gluténmentes radar (SPEC, "Lekérők").

  - minden hálózati hívás a `home_common.fetch.Fetcher` kapuján megy, gyorsítótárral és forrásonkénti saját napi kerettel;
  - Overpass: `area["wikidata"=Q]["boundary"="administrative"]`, `tourism` = museum|attraction|gallery|viewpoint|zoo, a `wikidata`
    és a `name` kötelező; ha a terület üres, 12 km-es kör a város koordinátája körül; 30 nap gyorsítótár; 502/504 esetén a régi
    adat, vagy üres lista jelzéssel;
  - Wikivoyage (`action=parse&prop=wikitext`), Wikidata (`wbgetentities`, `sitelinks|labels`, `hu|en`, 50-es csomagok), Photon
    (`kisherceg.boltkereses_kerelem`): 30 nap;
  - radar: `UTAZAS_RADAR_URL` + `/api/scout.json?q=<város>&l2=1`; nem elérhető vagy 404: jelzés, más forrásból nem pótoljuk;
  - külső kérésbe csak hely (városnév, koordináta, Wikidata-azonosító) és keresőszó kerül; személyes adat soha;
  - hiba esetén nincs kivétel a hívó felé: `Lekeres.hiba` röviden, kulcs és személyes adat nélkül mondja meg, mi történt.
Nincs saját hálózati kód: a tesztek a Fetcher `transport` paraméterén át adnak mintaválaszt.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence
from datetime import datetime
from urllib.parse import urlsplit

from home_common.cache import CachedFetcher
from home_common.fetch import (DailyCounter, FetchError, HTTPStatusError, QuotaExceeded, Source, SourceDisabled,
                               utc_now)

from .. import kisherceg

OVERPASS, WIKIVOYAGE, WIKIDATA, PHOTON, RADAR = "overpass", "wikivoyage", "wikidata", "photon", "radar"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
WIKIVOYAGE_URL = "https://en.wikivoyage.org/w/api.php"
WIKIDATA_URL = "https://www.wikidata.org/w/api.php"
PHOTON_URL = "https://photon.komoot.io/api/"
RADAR_ENV = "UTAZAS_RADAR_URL"
RADAR_UTVONAL = "/api/scout.json"

HARMINC_NAP = 30 * 24 * 3600
RADAR_TTL = 24 * 3600
KOR_M = 12_000
WIKIDATA_CSOMAG = 50
NAPI_KERET = {OVERPASS: 40, WIKIVOYAGE: 60, WIKIDATA: 60, PHOTON: 80, RADAR: 80}
_Q = re.compile(r"^Q[1-9]\d{0,12}$")
TURISZTIKA = "museum|attraction|gallery|viewpoint|zoo"
RADAR_SZINT_MAX = 4
RADAR_ALAP_FIGYELMEZTETES = "Nem ígéret: hívd fel a helyet, és kérdezz rá."


@dataclass(frozen=True)
class Lekeres:
    """Egy lekérés eredménye. `adat` None, ha nincs mit adni; `hiba` ilyenkor (vagy részleges adatnál) a rövid ok."""
    adat: Any = None
    lekerve: Optional[str] = None  # a lekérés ideje (UTC); gyorsítótárból jövőnél a régi lekérés ideje
    regi: bool = False  # igaz: a hálózat nem volt elérhető, a lejárt gyorsítótár-adat szolgált
    hiba: Optional[str] = None


def forrasok(adatk: "str | Path", *, radar_url: Optional[str] = None,
             ora: Callable[[], datetime] = utc_now) -> dict[str, Source]:
    """A lekérők forrás-leírásai, napi keretekkel (a számláló fájlban él, újraindítás után is). Radar-cím nélkül a radar ki van kapcsolva."""
    d = Path(adatk) / "keretek"
    kvota = {k: DailyCounter(d / f"{k}.json", n, clock=ora) for k, n in NAPI_KERET.items()}
    radar_base = radar_url_tisztit(radar_url)
    return {
        OVERPASS: Source(OVERPASS, OVERPASS_URL, quota=kvota[OVERPASS]),
        WIKIVOYAGE: Source(WIKIVOYAGE, WIKIVOYAGE_URL, quota=kvota[WIKIVOYAGE]),
        WIKIDATA: Source(WIKIDATA, WIKIDATA_URL, quota=kvota[WIKIDATA]),
        PHOTON: Source(PHOTON, PHOTON_URL, quota=kvota[PHOTON]),
        RADAR: Source(RADAR, (radar_base or "https://radar.invalid") + RADAR_UTVONAL, enabled=bool(radar_base),
                      disabled_reason=None if radar_base else f"nincs {RADAR_ENV}", quota=kvota[RADAR],
                      internal_http=True),  # a saját radar a belső hálózaton
    }


def radar_url_tisztit(url: Optional[str]) -> Optional[str]:
    """Az alap URL (https, vagy http a saját belső hálózaton), ha van hostja; különben None."""
    if not url or not url.strip():
        return None
    p = urlsplit(url.strip())
    if p.scheme not in ("https", "http") or not p.hostname or p.username or p.password:
        return None
    return f"{p.scheme}://{p.netloc}{p.path.rstrip('/')}"


def radar_url_env(env: Optional[Mapping[str, str]] = None) -> Optional[str]:
    return radar_url_tisztit((env if env is not None else os.environ).get(RADAR_ENV))


def _hiba_szoveg(exc: Exception) -> str:
    if isinstance(exc, QuotaExceeded):
        return "a forrás napi kerete elfogyott"
    if isinstance(exc, SourceDisabled):
        return "a forrás ki van kapcsolva"
    if isinstance(exc, HTTPStatusError):
        return f"a forrás {exc.status} hibát adott"
    if isinstance(exc, FetchError):
        return "a forrás nem elérhető"
    return "a válasz nem értelmezhető"


# ---------------------------------------------------------------------------
# Overpass
# ---------------------------------------------------------------------------
def overpass_lekerdezes(wikidata: str, lat: float, lon: float, *, korben: bool) -> str:
    """Az Overpass-kérdés. `wikidata`: Q-azonosító (különben ValueError: nem kerülhet idegen szöveg a kérdésbe)."""
    if not _Q.match(wikidata or ""):
        raise ValueError("érvénytelen Wikidata-azonosító")
    szuro = f'["tourism"~"^({TURISZTIKA})$"]["wikidata"]["name"]'
    if korben:
        torzs = f"nwr(around:{KOR_M},{float(lat):.5f},{float(lon):.5f}){szuro};"
    else:
        torzs = f'area["wikidata"="{wikidata}"]["boundary"="administrative"]->.a;\nnwr(area.a){szuro};'
    return f"[out:json][timeout:25];\n{torzs}\nout center tags;"


class Lekerok:
    """A lekérők a kapun át. `fetcher`: `CachedFetcher` (stale_if_error=True ajánlott)."""

    def __init__(self, fetcher: CachedFetcher, *, radar_url: Optional[str] = None) -> None:
        self.f = fetcher
        self.radar_url = radar_url_tisztit(radar_url)

    def _kerel(self, url: str, forras: str, params: Mapping[str, Any], ttl: int) -> tuple[Any, str, bool]:
        r = self.f.get(url, forras, params, ttl_s=ttl)
        return r.json(), r.fetched_at, bool(r.stale)

    # -- Overpass -------------------------------------------------------------------
    def overpass(self, wikidata: str, lat: float, lon: float) -> Lekeres:
        """Látnivalók az `elements` listában. 502/504 vagy más hiba: régi adat (`regi`) vagy üres lista `hiba`-jelzéssel."""
        uzenet = None
        try:
            adat, ido, regi = self._kerel(OVERPASS_URL, OVERPASS, {"data": overpass_lekerdezes(wikidata, lat, lon, korben=False)}, HARMINC_NAP)
            if not (adat.get("elements") or []):
                adat, ido, regi = self._kerel(OVERPASS_URL, OVERPASS, {"data": overpass_lekerdezes(wikidata, lat, lon, korben=True)}, HARMINC_NAP)
            if not isinstance(adat, dict) or not isinstance(adat.get("elements"), list):
                return Lekeres({"elements": []}, None, False, "a válasz nem értelmezhető")
            return Lekeres(adat, ido, regi, "régi adat: a frissítés nem sikerült" if regi else None)
        except (FetchError, ValueError, AttributeError) as exc:
            uzenet = _hiba_szoveg(exc)
        return Lekeres({"elements": []}, None, False, uzenet)

    # -- Wikivoyage -------------------------------------------------------------------
    def wikivoyage(self, cim: str) -> Lekeres:
        """A cikk wikitextje (szöveg)."""
        if not cim or len(cim) > 100:
            return Lekeres(None, None, False, "érvénytelen cikkcím")
        try:
            adat, ido, regi = self._kerel(WIKIVOYAGE_URL, WIKIVOYAGE, {"action": "parse", "page": cim, "prop": "wikitext",
                                                                      "format": "json", "redirects": 1}, HARMINC_NAP)
            szoveg = adat["parse"]["wikitext"]["*"]
            if not isinstance(szoveg, str):
                raise ValueError
            return Lekeres(szoveg, ido, regi)
        except (FetchError, ValueError, KeyError, TypeError, AttributeError) as exc:
            return Lekeres(None, None, False, _hiba_szoveg(exc) if isinstance(exc, FetchError) else "a válasz nem értelmezhető")

    # -- Wikidata -------------------------------------------------------------------
    def wikidata(self, azonositok: Sequence[str]) -> Lekeres:
        """`wbgetentities` 50-es csomagokban, a válaszok `entities` térképe összefűzve. Részleges hibánál a kapott rész és `hiba`."""
        ids = sorted({q for q in azonositok if _Q.match(q or "")})
        ent: dict = {}
        ido, regi, hiba = None, False, None
        for i in range(0, len(ids), WIKIDATA_CSOMAG):
            csomag = ids[i:i + WIKIDATA_CSOMAG]
            try:
                adat, t, r = self._kerel(WIKIDATA_URL, WIKIDATA, {"action": "wbgetentities", "ids": "|".join(csomag),
                                                                  "props": "sitelinks|labels", "languages": "hu|en",
                                                                  "format": "json"}, HARMINC_NAP)
                ent.update(adat.get("entities") or {})
                ido, regi = (t if ido is None or t < ido else ido), (regi or r)
            except (FetchError, ValueError, AttributeError) as exc:
                hiba = _hiba_szoveg(exc) if isinstance(exc, FetchError) else "a válasz nem értelmezhető"
        return Lekeres({"entities": ent} if ent or not hiba else None, ido, regi, hiba)

    # -- Photon -------------------------------------------------------------------
    def photon(self, szo: str, varos: str, kozeppont: Optional[tuple[float, float]] = None) -> Lekeres:
        """Bolt-keresés: csak a `kisherceg.BOLT_SZAVAK` szava, a városnév és a város közepe kerül a kérésbe."""
        try:
            p: dict[str, Any] = dict(kisherceg.boltkereses_kerelem(szo, varos))
        except ValueError:
            return Lekeres(None, None, False, "érvénytelen keresés")
        p["limit"] = 20
        p["lang"] = "en"
        if kozeppont is not None:
            p["lat"], p["lon"] = round(kozeppont[0], 2), round(kozeppont[1], 2)
        try:
            adat, ido, regi = self._kerel(PHOTON_URL, PHOTON, p, HARMINC_NAP)
            if not isinstance(adat, dict):
                raise ValueError
            return Lekeres(adat, ido, regi)
        except (FetchError, ValueError, AttributeError) as exc:
            return Lekeres(None, None, False, _hiba_szoveg(exc) if isinstance(exc, FetchError) else "a válasz nem értelmezhető")

    # -- radar -------------------------------------------------------------------
    def radar(self, varos: str) -> Lekeres:
        """A gluténmentes radar rövidlistája (a `radar_ertelmez` engedélylistáján át). Nincs cím, 404 vagy hiba: `adat` None és ok."""
        if not self.radar_url:
            return Lekeres(None, None, False, f"A gluténmentes radar címe nincs beállítva ({RADAR_ENV}).")
        if not varos or len(varos) > 100:
            return Lekeres(None, None, False, "érvénytelen városnév")
        try:
            adat, ido, regi = self._kerel(self.radar_url + RADAR_UTVONAL, RADAR, {"q": varos, "l2": "1"}, RADAR_TTL)
            return Lekeres(radar_ertelmez(adat), ido, regi)
        except HTTPStatusError as exc:
            if exc.status == 404:
                return Lekeres(None, None, False, "A gluténmentes radar nem ismeri ezt a végpontot (404).")
            return Lekeres(None, None, False, "A gluténmentes radar most nem elérhető.")
        except (FetchError, ValueError, AttributeError, TypeError):
            return Lekeres(None, None, False, "A gluténmentes radar most nem elérhető.")


# ---------------------------------------------------------------------------
# a radar válaszának engedélylistás átvétele
# ---------------------------------------------------------------------------
def _https(url: Any) -> Optional[str]:
    return url if isinstance(url, str) and url.startswith("https://") and len(url) <= 500 and url.isascii() and " " not in url else None


def _szam(x: Any) -> Optional[float]:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _szoveg(x: Any, max_hossz: int = 300) -> Optional[str]:
    return x[:max_hossz] if isinstance(x, str) and x.strip() else None


def radar_ertelmez(adat: Any) -> dict:
    """A radar `/api/scout.json` válaszából csak az ismert mezők, típusellenőrzéssel. A szint és a figyelmeztetés együtt jár:
    a figyelmeztetés nélküli helyhez a radar általános "hívd fel" szövege kerül. Hibás hely kimarad. A forrás hiánya
    (`forras_elerheto` hamis) a megjegyzéssel együtt jelezve; a rejtett helyek csak számként."""
    if not isinstance(adat, dict) or not isinstance(adat.get("helyek"), list):
        raise ValueError("a radar válasza nem a várt alakú")
    ki = []
    for h in adat["helyek"]:
        if not isinstance(h, dict):
            continue
        nev, lat, lon, szint = _szoveg(h.get("nev"), 160), _szam(h.get("lat")), _szam(h.get("lon")), h.get("szint")
        if nev is None or lat is None or lon is None or isinstance(szint, bool) or not isinstance(szint, int) \
                or not 0 <= szint <= RADAR_SZINT_MAX:
            continue
        bizonyitek = [{"cimke": _szoveg(b.get("cimke"), 160), "ki": _szoveg(b.get("ki"), 60),
                       "datum": _szoveg(b.get("datum"), 10), "forras": _https(b.get("forras"))}
                      for b in (h.get("bizonyitek") or []) if isinstance(b, dict)][:6]
        ki.append({"id": h.get("id") if isinstance(h.get("id"), (int, str)) else None, "nev": nev, "lat": lat, "lon": lon,
                   "varos": _szoveg(h.get("varos"), 80), "tipus": _szoveg(h.get("tipus"), 40),
                   "weboldal": _https(h.get("weboldal")), "telefon": _szoveg(h.get("telefon"), 40), "osm": _https(h.get("osm")), "szint": szint,
                   "szint_max": RADAR_SZINT_MAX, "jelentes": _szoveg(h.get("jelentes"), 120) or "ismeretlen",
                   "figyelmeztetes": _szoveg(h.get("figyelmeztetes"), 300) or RADAR_ALAP_FIGYELMEZTETES,
                   "bizonyitek": bizonyitek})
    rejtett = adat.get("rejtett")
    return {"forras_elerheto": adat.get("forras_elerheto") is not False, "megjegyzes": _szoveg(adat.get("megjegyzes"), 300),
            "helyek": ki, "rejtett": rejtett if isinstance(rejtett, int) and not isinstance(rejtett, bool) else 0,
            "megjeloles": _szoveg(adat.get("megjeloles"), 200)}
