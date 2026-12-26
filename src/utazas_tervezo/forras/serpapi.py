"""SerpApi: Google Flights deals, Google Flights (egy konkrét út), Booking szállás. Lekérés és értelmezés (SPEC A).

Szabályok:
  - minden hálózati hívás a `home_common.fetch.Fetcher` kapuján megy; a SerpApi havi keretét (250) a saját, fájlban
    tárolt `IdoszakosSzamlalo` védi: 230-nál megáll (kemény korlát), újraindítás után is, naptári hónap szerint;
  - a kulcs a `UTAZAS_SERPAPI_KULCSFAJL` által mutatott fájlból jön, `Kulcs` objektumban él (repr/str: `***`), és
    SEHOL nem jelenik meg: se naplóban, se kivételben, se gyorsítótár-kulcsban (a kulcs nélküli paraméterekből készül), se
    a gyorsítótárba kerülő válaszban (a törzsből kitisztítva); a gyorsítótárba tett válasz `search_parameters` /
    `search_metadata` mezője is elmarad;
  - a `deals` ajánlatai ugyanabba az `ajanlat` tárba kerülnek (forrás: `serpapi-deals`); amit a deals nem ad (óra, járatszám,
    ország-kód), az `None`, nem becslés;
  - szállás: a Booking `price` ADÓ ÉS DÍJ NÉLKÜLI; fizetendő = `extracted_price` + `extracted_taxes_and_fees`; minden találat
    a város közepétől mért távolsággal ellenőrzött (alap 30 km), a többségében távoli válasz hibás (`HibasValasz`);
  - külső kérésbe csak hely, dátum, létszám (és pénznem, nyelv) kerül; név, életkor, étkezés soha;
  - a deals paraméter-nevei és a booking/flights motor-paraméterei a dokumentáció és a 12-23-i mérések alapján készültek;
    az első élő próbán igazolandók (a válasz-értelmezés a mintákon tesztelt).
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from home_common.cache import Cache
from home_common.fetch import (FetchError, Fetcher, QuotaExceeded, Source, SourceError, utc_now)

from .ryanair import Ajanlat

FORRAS_ID = "serpapi"
AJANLAT_FORRAS = "serpapi-deals"
ALAP_URL = "https://serpapi.com/search.json"
KULCSFAJL_ENV = "UTAZAS_SERPAPI_KULCSFAJL"
HAVI_KERET = 250
HAVI_KEMENY_KORLAT = 230
HETI_DEALS_KORLAT = 3
GYORSITOTAR_MASODPERC = 24 * 3600
HONNAN = "BUD"
PENZNEM = "HUF"
MAX_TAVOLSAG_KM = 30.0
MERFOLD_KM = 1.609344
_KULCS_MINTA = re.compile(r"^[A-Za-z0-9._-]{8,200}$")


# ---------------------------------------------------------------------------
# kivételek
# ---------------------------------------------------------------------------
class NincsKulcs(SourceError):
    """A SerpApi nem elérhető: nincs (érvényes) kulcs. Az app a többi forrással megy tovább."""


class SerpApiHiba(FetchError):
    """Kitisztított (kulcsot nem tartalmazó) SerpApi-hiba."""

    def __init__(self, uzenet: str, *, status: Optional[int] = None) -> None:
        super().__init__(uzenet)
        self.status = status


class HibasValasz(SerpApiHiba):
    """A válasz nem a kért helyre vonatkozik (pl. a találatok többsége a város közepétől távol esik)."""


# ---------------------------------------------------------------------------
# kulcs
# ---------------------------------------------------------------------------
class Kulcs:
    """A SerpApi-kulcs burkolója: nem íródik ki (repr/str), nem szerializálható, csak `ertek()` adja a szöveget."""

    __slots__ = ("_ertek",)

    def __init__(self, ertek: str) -> None:
        object.__setattr__(self, "_ertek", ertek)

    def ertek(self) -> str:
        return self._ertek

    def __setattr__(self, nev: str, ertek: Any) -> None:
        raise AttributeError("a kulcs nem módosítható")

    def __repr__(self) -> str:
        return "Kulcs(***)"

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError("a kulcs nem szerializálható")

    def tisztit(self, szoveg: str) -> str:
        """A szövegből kitörli a kulcsot (és a százalékos kódolt alakját)."""
        return szoveg.replace(self._ertek, "***") if self._ertek else szoveg


def kulcs_betolt(env: Optional[Mapping[str, str]] = None) -> Kulcs:
    """A kulcs a `UTAZAS_SERPAPI_KULCSFAJL` által mutatott fájlból. Hiány vagy hiba: `NincsKulcs` (az üzenet nem tartalmaz
    kulcsot és útvonalat)."""
    env = os.environ if env is None else env
    ut = env.get(KULCSFAJL_ENV)
    if not ut:
        raise NincsKulcs(f"a {KULCSFAJL_ENV} környezeti változó nincs beállítva")
    try:
        ertek = Path(ut).expanduser().read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        raise NincsKulcs(f"a {KULCSFAJL_ENV} által mutatott kulcsfájl nem olvasható") from None
    if not _KULCS_MINTA.match(ertek):
        raise NincsKulcs("a kulcsfájl tartalma nem érvényes kulcs-alakú")
    return Kulcs(ertek)


# ---------------------------------------------------------------------------
# időszakos számláló (hó / hét), újraindítás után is él
# ---------------------------------------------------------------------------
def _honap(pillanat: datetime) -> str:
    return pillanat.astimezone(timezone.utc).strftime("%Y-%m")


def _het(pillanat: datetime) -> str:
    ev, het, _ = pillanat.astimezone(timezone.utc).isocalendar()
    return f"{ev}-W{het:02d}"


class IdoszakosSzamlalo:
    """Kérésszámláló fájlban (`{"idoszak": "2027-01", "db": N, "leallt": null}`), atomikus írással; új időszakban nulláról
    indul. A fájl hibás tartalma = a keret elfogyott (inkább ne kérdezzen, mint túllépje). A `take()` a `home_common`
    `DailyCounter` felületét követi, ezért `Source.quota`-ként a Fetcher minden tényleges hálózati kérés előtt hívja."""

    def __init__(self, utvonal: "str | Path", limit: int, idoszak: Callable[[datetime], str],
                 *, ora: Callable[[], datetime] = utc_now, nev: str = "keret") -> None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("a limit pozitív egész kell")
        self.utvonal, self.limit, self._idoszak, self._ora, self.nev = Path(utvonal), limit, idoszak, ora, nev
        self._lock = threading.Lock()

    def _betolt(self) -> dict[str, Any]:
        most = self._idoszak(self._ora())
        try:
            adat = json.loads(self.utvonal.read_text(encoding="utf-8"))
            if adat.get("idoszak") == most:
                return {"idoszak": most, "db": int(adat.get("db", 0)), "leallt": adat.get("leallt")}
        except FileNotFoundError:
            pass
        except (ValueError, OSError, AttributeError, TypeError):
            return {"idoszak": most, "db": self.limit, "leallt": "hibás számlálófájl"}
        return {"idoszak": most, "db": 0, "leallt": None}

    def _ment(self, adat: dict[str, Any]) -> None:
        self.utvonal.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.utvonal.parent, prefix=self.utvonal.name + ".")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(adat, f)
            os.replace(tmp, self.utvonal)
        except BaseException:
            try:
                os.unlink(tmp)  # csak a saját ideiglenes fájlunk
            except OSError:
                pass
            raise

    def used(self) -> int:
        with self._lock:
            return self._betolt()["db"]

    def halted(self) -> Optional[str]:
        with self._lock:
            return self._betolt()["leallt"]

    def remaining(self) -> int:
        with self._lock:
            a = self._betolt()
            return 0 if a["leallt"] else max(0, self.limit - a["db"])

    def take(self) -> None:
        """Egy kérés lefoglalása a hálózati hívás ELŐTT; `QuotaExceeded`, ha elfogyott vagy leállt."""
        with self._lock:
            a = self._betolt()
            if a["leallt"]:
                raise QuotaExceeded(f"a SerpApi {self.nev} leállt ({a['leallt']})")
            if a["db"] >= self.limit:
                raise QuotaExceeded(f"a SerpApi {self.nev} elfogyott ({self.limit})")
            a["db"] += 1
            self._ment(a)

    def halt(self, ok: str) -> None:
        with self._lock:
            a = self._betolt()
            a["leallt"] = ok
            self._ment(a)


def havi_szamlalo(utvonal: "str | Path", *, ora: Callable[[], datetime] = utc_now) -> IdoszakosSzamlalo:
    return IdoszakosSzamlalo(utvonal, HAVI_KEMENY_KORLAT, _honap, ora=ora, nev="havi keret")


def heti_deals_szamlalo(utvonal: "str | Path", *, ora: Callable[[], datetime] = utc_now) -> IdoszakosSzamlalo:
    return IdoszakosSzamlalo(utvonal, HETI_DEALS_KORLAT, _het, ora=ora, nev="heti deals-keret")


def forras(havi_utvonal: "str | Path", *, ora: Callable[[], datetime] = utc_now, alap_url: str = ALAP_URL) -> Source:
    """A SerpApi forrás-leírása a havi, fájlban tárolt számlálóval (403/429 a hónap hátralévő részére leállít)."""
    return Source(FORRAS_ID, alap_url, quota=havi_szamlalo(havi_utvonal, ora=ora))  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# kliens: gyorsítótár + kapu + kulcs-védelem
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Valasz:
    adat: Any = field(repr=False)
    lekerve: str  # a lekérés ideje (UTC); gyorsítótárból jövőnél a régi lekérés ideje
    regi: bool = False  # igaz: a hálózat nem volt elérhető (keret, hiba), a lejárt gyorsítótár-adat szolgált


class Kliens:
    """Egy SerpApi-lekérés: előbb a gyorsítótár (a kulcs NÉLKÜLI paraméterekkel képzett kulccsal), hiány esetén a Fetcher.
    Minden kimenő hiba kitisztított (`SerpApiHiba` vagy `QuotaExceeded`)."""

    def __init__(self, fetcher: Fetcher, cache: Cache, kulcs: Kulcs, *, ttl_s: int = GYORSITOTAR_MASODPERC) -> None:
        self._fetcher, self._cache, self._kulcs, self._ttl = fetcher, cache, kulcs, ttl_s

    def __repr__(self) -> str:
        return "Kliens(***)"

    def kerel(self, params: Mapping[str, Any], *, extra_keret: Optional[IdoszakosSzamlalo] = None) -> Valasz:
        """`extra_keret`: további számláló (pl. heti deals-keret), amelyet csak tényleges hálózati kérés előtt terhelünk."""
        gy = self._cache.get(FORRAS_ID, ALAP_URL, params)
        if gy is not None:
            return Valasz(json.loads(gy.body), gy.fetched_at, regi=False)
        hiba: Optional[Exception] = None
        r = adat = None
        try:
            if extra_keret is not None:
                extra_keret.take()
            r = self._fetcher.get(ALAP_URL, FORRAS_ID, {**params, "api_key": self._kulcs.ertek()})
            adat = json.loads(self._kulcs.tisztit(r.text()))
        except QuotaExceeded as exc:
            hiba = QuotaExceeded(self._kulcs.tisztit(str(exc)))
        except FetchError as exc:
            hiba = SerpApiHiba(self._kulcs.tisztit(str(exc)), status=getattr(exc, "status", None))
        except ValueError:
            raise SerpApiHiba("a válasz nem érvényes JSON") from None
        if hiba is not None:  # a kezelő blokkon KÍVÜL: az eredeti kivétel (és benne esetleg a kulcs) nem marad a láncban
            return self._regi_vagy(params, hiba)
        if not isinstance(adat, dict):
            raise SerpApiHiba("a válasz nem JSON-objektum")
        if adat.get("error"):
            raise SerpApiHiba("SerpApi-hiba: " + self._kulcs.tisztit(str(adat["error"]))[:200])
        for mezo in ("search_parameters", "search_metadata"):  # a kérés visszhangja: kulcs is lehet benne
            adat.pop(mezo, None)
        self._cache.put(FORRAS_ID, ALAP_URL, 200, json.dumps(adat, ensure_ascii=False).encode("utf-8"), params, ttl_s=self._ttl)
        return Valasz(adat, r.fetched_at, regi=False)

    def _regi_vagy(self, params: Mapping[str, Any], hiba: Exception) -> Valasz:
        gy = self._cache.get(FORRAS_ID, ALAP_URL, params, allow_stale=True)
        if gy is None:
            raise hiba
        return Valasz(json.loads(gy.body), gy.fetched_at, regi=True)

    # -- a három motor ------------------------------------------------------------
    def deals(self, tol: date, ig: date, *, ejszaka: Optional[tuple[int, int]] = None, legitarsasag: Optional[str] = None,
              heti_keret: Optional[IdoszakosSzamlalo] = None) -> tuple[list[Ajanlat], bool]:
        v = self.kerel(deals_parameterek(tol, ig, ejszaka=ejszaka, legitarsasag=legitarsasag), extra_keret=heti_keret)
        return deals_ertelmez(v.adat, v.lekerve), v.regi

    def jaratok(self, cel: str, oda: date, vissza: date, felnott: int = 1) -> tuple["JaratValasz", bool]:
        v = self.kerel(jarat_parameterek(cel, oda, vissza, felnott))
        return jaratok_ertelmez(v.adat, v.lekerve), v.regi

    def szallas(self, hely: str, be: date, ki: date, kozeppont: tuple[float, float], felnott: int = 2,
                max_km: float = MAX_TAVOLSAG_KM) -> tuple[list["Szallas"], bool]:
        v = self.kerel(szallas_parameterek(hely, be, ki, felnott))
        return szallas_ertelmez(v.adat, v.lekerve, kozeppont, max_km=max_km), v.regi


# ---------------------------------------------------------------------------
# kérés-paraméterek (csak hely, dátum, létszám; kulcs nélkül)
# ---------------------------------------------------------------------------
def deals_parameterek(tol: date, ig: date, *, ejszaka: Optional[tuple[int, int]] = None, legitarsasag: Optional[str] = None) -> dict[str, Any]:
    """Az indulás ABLAKA `outbound_date=tol,ig` (a két vesszős dátum; a külön `return_date` egyetlen konkrét utat jelentene), az
    út hossza `trip_length=min,max`. Élő kéréssel ellenőrizve 2026-12-23."""
    p: dict[str, Any] = {"engine": "google_flights_deals", "departure_id": HONNAN, "currency": PENZNEM, "gl": "hu", "hl": "hu",
                         "outbound_date": f"{tol.isoformat()},{ig.isoformat()}"}
    if ejszaka is not None:
        p["trip_length"] = f"{ejszaka[0]},{ejszaka[1]}"
    if legitarsasag:
        p["include_airlines"] = legitarsasag
    return p


def jarat_parameterek(cel: str, oda: date, vissza: date, felnott: int = 1) -> dict[str, Any]:
    return {"engine": "google_flights", "departure_id": HONNAN, "arrival_id": cel.upper(), "outbound_date": oda.isoformat(),
            "return_date": vissza.isoformat(), "currency": PENZNEM, "gl": "hu", "hl": "hu", "type": 1, "adults": felnott}


def szallas_parameterek(hely: str, be: date, ki: date, felnott: int = 2) -> dict[str, Any]:
    return {"engine": "booking", "q": hely, "check_in_date": be.isoformat(), "check_out_date": ki.isoformat(),
            "adults": felnott, "currency": PENZNEM}


# ---------------------------------------------------------------------------
# deals
# ---------------------------------------------------------------------------
def _egesz(x: Any) -> Optional[int]:
    return int(round(x)) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def deals_ertelmez(adat: Mapping[str, Any], lekerve: str, penznem: str = PENZNEM) -> list[Ajanlat]:
    """A `deals` lista ajánlatokká. Amit a deals nem ad, az None: érkezési idő, járatszám, ország-kód (az `oi`/`vi` csak
    dátum). Átszállásos (`stops` > 0) ajánlat kimarad (a hasznos óra és a Ryanair-összevetés nem értelmezhető). A
    `average_price` és `discount_percentage` hiányozhat; a hibás elem kimarad."""
    ki: list[Ajanlat] = []
    for d in adat.get("deals") or []:
        try:
            cel, oi, vi = d["arrival_airport_code"], d["outbound_date"], d["return_date"]
            if not (isinstance(cel, str) and cel and isinstance(oi, str) and isinstance(vi, str)):
                continue
            date.fromisoformat(oi), date.fromisoformat(vi)
            if (_egesz(d.get("stops")) or 0) > 0:
                continue
            ki.append(Ajanlat(cel, d.get("name") or cel, None, oi, None, vi, None, _egesz(d.get("price")), penznem,
                              (None, None), lekerve, d.get("airline_code") or None))
        except (KeyError, TypeError, AttributeError, ValueError):
            continue
    return ki


# ---------------------------------------------------------------------------
# járatok egy konkrét útra
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Jarat:
    legitarsasag: Optional[str]
    jaratszamok: tuple[str, ...]
    indul: Optional[str]  # az első szakasz indulása, helyi idő ÉÉÉÉ-HH-NNTÓÓ:PP
    erkezik: Optional[str]  # az utolsó szakasz érkezése
    atszallas: int
    ar: Optional[int]
    legjobb: bool  # a Google `best_flights` listájából


@dataclass(frozen=True)
class ArSav:
    """A `price_insights`: mit számít a Google olcsónak/szokásosnak. Hiányzó mező None."""
    legalacsonyabb: Optional[int]
    szint: Optional[str]  # low | typical | high
    tipikus_tol: Optional[int]
    tipikus_ig: Optional[int]


@dataclass(frozen=True)
class JaratValasz:
    jaratok: list[Jarat]
    arsav: Optional[ArSav]
    lekerve: str


def _ido(szoveg: Any) -> Optional[str]:
    return szoveg.replace(" ", "T")[:16] if isinstance(szoveg, str) and len(szoveg) >= 16 else None


def jaratok_ertelmez(adat: Mapping[str, Any], lekerve: str) -> JaratValasz:
    ki: list[Jarat] = []
    for kulcs, legjobb in (("best_flights", True), ("other_flights", False)):
        for g in adat.get(kulcs) or []:
            try:
                szakaszok = g["flights"]
                ki.append(Jarat(szakaszok[0].get("airline"), tuple(str(s["flight_number"]).replace(" ", "")
                                                                      for s in szakaszok if s.get("flight_number")),
                                _ido((szakaszok[0].get("departure_airport") or {}).get("time")),
                                _ido((szakaszok[-1].get("arrival_airport") or {}).get("time")),
                                len(szakaszok) - 1, _egesz(g.get("price")), legjobb))
            except (KeyError, IndexError, TypeError, AttributeError):
                continue
    sav = adat.get("price_insights")
    arsav = None
    if isinstance(sav, Mapping):
        tip = sav.get("typical_price_range") if isinstance(sav.get("typical_price_range"), (list, tuple)) else []
        arsav = ArSav(_egesz(sav.get("lowest_price")), sav.get("price_level"),
                      _egesz(tip[0]) if len(tip) > 0 else None, _egesz(tip[1]) if len(tip) > 1 else None)
    return JaratValasz(ki, arsav, lekerve)


# ---------------------------------------------------------------------------
# szállás (Booking)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Szallas:
    nev: str
    link: Optional[str]
    tipus: Optional[str]
    ar: int  # a teljes tartózkodás ára ADÓ ÉS DÍJ NÉLKÜL (Booking `extracted_price`)
    ado: Optional[int]  # adó és díj (None: ismeretlen)
    fizetendo: int  # ar + ado; ismeretlen adónál csak `ar` (alsó határ), ilyenkor `ado_ismeretlen` igaz
    ado_ismeretlen: bool
    penznem: str
    ertekeles: Optional[float]  # 0-10
    ertekeles_db: Optional[int]
    tavolsag_km: Optional[float]  # a város közepétől
    csillag: Optional[int]
    lekerve: str
    lat: Optional[float] = None
    lon: Optional[float] = None


def tavolsag_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Nagykörű (haversine) távolság km-ben."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def _szam(x: Any) -> Optional[float]:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _gps(p: Mapping[str, Any]) -> tuple:
    g = p.get("gps_coordinates")
    if not isinstance(g, Mapping):
        return None, None
    return _szam(g.get("latitude")), _szam(g.get("longitude"))


def _p_tavolsag(p: Mapping[str, Any], kozeppont: tuple[float, float]) -> Optional[float]:
    """GPS-ből a megadott középponttól; ha nincs GPS, a Booking `distance` szövegéből ("0.4 miles from downtown")."""
    g = p.get("gps_coordinates")
    if isinstance(g, Mapping):
        la, lo = _szam(g.get("latitude")), _szam(g.get("longitude"))
        if la is not None and lo is not None:
            return tavolsag_km(kozeppont, (la, lo))
    m = re.match(r"\s*([\d.,]+)\s*(miles?|mi|km|m)\b", str(p.get("distance") or ""), re.IGNORECASE)
    if m:
        try:
            n = float(m.group(1).replace(",", "."))
        except ValueError:
            return None
        return n * {"km": 1.0, "m": 0.001}.get(m.group(2).lower(), MERFOLD_KM)
    return None


def szallas_ertelmez(adat: Mapping[str, Any], lekerve: str, kozeppont: tuple[float, float], *,
                     max_km: float = MAX_TAVOLSAG_KM) -> list[Szallas]:
    """A `properties` lista szállásokká. Minden találatot a `kozeppont`-tól mért távolsággal ellenőriz: a `max_km`-nél
    távolabbi (vagy távolság nélküli, tehát nem ellenőrizhető) kimarad; ha a találatok TÖBBSÉGE ilyen, a válasz hibás
    (`HibasValasz`: a keresés más várost adott). Fizetendő = `extracted_price` + `extracted_taxes_and_fees`; hiányzó adónál
    `ado_ismeretlen`. Ár nélküli elem kimarad."""
    tulajdonsagok = [p for p in adat.get("properties") or [] if isinstance(p, Mapping)]
    tavok = [_p_tavolsag(p, kozeppont) for p in tulajdonsagok]
    bent = [(p, t) for p, t in zip(tulajdonsagok, tavok) if t is not None and t <= max_km]
    if tulajdonsagok and len(bent) * 2 < len(tulajdonsagok):
        raise HibasValasz(f"a szállás-találatok többsége ({len(tulajdonsagok) - len(bent)}/{len(tulajdonsagok)}) "
                          f"{max_km:g} km-nél távolabb esik a város közepétől: hibás válasz")
    ki: list[Szallas] = []
    for p, t in bent:
        ar = _egesz(p.get("extracted_price"))
        if ar is None or not isinstance(p.get("name"), str):
            continue
        ado = _egesz(p.get("extracted_taxes_and_fees"))
        db = _egesz(p.get("reviews"))
        ki.append(Szallas(p["name"], p.get("link"), p.get("type"), ar, ado, ar + (ado or 0), ado is None,
                          p.get("currency") or PENZNEM, _szam(p.get("rating")), db, round(t, 2),
                          _egesz(p.get("hotel_class")), lekerve, *_gps(p)))
    return ki


ELOZETES_ERTEKELES, ELOZETES_SULY = 7.5, 50


def pontszam(ertekeles: Optional[float], db: Optional[int]) -> Optional[float]:
    """Értékelés-pontszám az értékelések számával súlyozva (Bayes-féle átlag): (db * értékelés + 50 * 7,5) / (db + 50).
    Kevés értékelésnél a pontszám az 7,5-ös előzetes átlag felé húz (27 darab 9,6-os értékelés ~8,2, 1609 darab 9,0-s ~9,0),
    ezért a néhány értékeléses szállás nem nyer. Hiányzó értékelés: None (nem rangsorolható pontszám szerint)."""
    if ertekeles is None:
        return None
    n = max(0, db or 0)
    return (n * ertekeles + ELOZETES_SULY * ELOZETES_ERTEKELES) / (n + ELOZETES_SULY)


@dataclass(frozen=True)
class SzallasJavaslat:
    kategoria: str  # legolcsobb | legjobb_helyen | legjobb_arany
    szallas: Szallas
    indok: str


def _ft(n: int) -> str:
    return f"{n:,}".replace(",", " ") + " Ft"


def harom_javaslat(szallasok: Sequence[Szallas], ejszaka: int = 1) -> list[SzallasJavaslat]:
    """Három javaslat indokkal, lehetőleg három különböző szállás:
      1. legolcsóbb: a legkisebb fizetendő (ár + adó);
      2. legjobb helyen: a város közepéhez legközelebbi azok közül, amelyek pontszáma legalább 8,0 (ha nincs ilyen, bármelyik);
      3. legjobb arány: a legnagyobb (pontszám - 5) / fizetendő, azaz egy forintra jutó értékelés-többlet.
    Ha ugyanaz nyerne kétszer, a következő legjobb kerül a második helyre."""
    ejszaka = max(1, ejszaka)
    jel = list(szallasok)
    if not jel:
        return []

    def pont(s: Szallas) -> Optional[float]:
        return pontszam(s.ertekeles, s.ertekeles_db)

    indokok = {
        "legolcsobb": lambda s: ("a legkisebb fizetendő ár" + (f", éjszakánként {_ft(s.fizetendo // ejszaka)}" if ejszaka > 1 else "")
                                 + (" (az adó ismeretlen, a valós ár több lehet)" if s.ado_ismeretlen else "")),
        "legjobb_helyen": lambda s: "a legközelebb a központhoz a jól értékeltek közül" if (pont(s) or 0) >= 8.0 else "a legközelebb a központhoz",
        "legjobb_arany": lambda s: "a legjobb értékelés az árához képest" if pont(s) is not None else "nincs értékelése",
    }
    jo_hely = [s for s in jel if (pont(s) or 0) >= 8.0] or jel
    kulcsok = {
        "legolcsobb": (jel, lambda s: (s.fizetendo, s.nev)),
        "legjobb_helyen": (jo_hely, lambda s: (s.tavolsag_km if s.tavolsag_km is not None else 1e9, s.fizetendo, s.nev)),
        "legjobb_arany": ([s for s in jel if pont(s) is not None] or jel,
                          lambda s: (-(((pont(s) or 5.0) - 5.0) / s.fizetendo), s.nev)),
    }
    ki: list[SzallasJavaslat] = []
    hasznalt: set[str] = set()
    for nev, indok in indokok.items():
        halmaz, kulcs = kulcsok[nev]
        rendezett = sorted(halmaz, key=kulcs)
        valasztott = next((s for s in rendezett if s.nev not in hasznalt), None)
        if valasztott is None:
            valasztott = rendezett[0]  # kevesebb mint három szállás: ismétlődhet
        hasznalt.add(valasztott.nev)
        ki.append(SzallasJavaslat(nev, valasztott, indok(valasztott)))
    return ki
