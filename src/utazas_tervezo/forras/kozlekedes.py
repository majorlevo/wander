"""Tömegközlekedési utazási idő (Transitous `/api/v1/plan`) a napi tervező `utido(a, b)` függvényéhez (SPEC D).

  - a kért időponttól egy órán belül induló utak közül a legrövidebb kell (nem a lista első eleme): aki tervez, a menetrendhez
    igazodik. Ha egy órán belül nem indul semmi, a legkorábbi érkezésű, a várakozással együtt. Percre felfelé kerekítve;
    rövid magyar leírás (`S1 vonat + 171 busz, 56 perc`);
  - a kérés legfeljebb 30 perc gyaloglást enged a megállóig és a megállótól: az alap 15 perc a megállótól 16 percre lévő
    oliwai katedrálishoz 115 perces kerülőt adott a 48 perces út helyett (mérve 2026-12-23);
  - az idők helyi időben (zoneinfo, téli-nyári váltással); a Transitous UTC-ben ad;
  - gyaloglás, ha az a gyorsabb, vagy 25 percnél rövidebb;
  - hibánál, üres válasznál, elfogyott keretnél, kikapcsolt forrásnál (nincs `UTAZAS_ELERHETOSEG`) a meglévő becslés
    (`napiterv.gyalog_utido`), a leírásban "becslés" jelzéssel;
  - 7 napos gyorsítótár, napi 200 kérés (tárolt számláló); az indulási időpont órára kerekítve megy a kérésbe,
    a koordináta 4 tizedesre (~11 m). Külső kérésbe csak két pont és az időpont kerül.
A User-Agent (név, verzió, elérhetőség) az `ugynok()`-ből jön; elérhetőség nélkül a forrás ki van kapcsolva.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable, Mapping, Optional
from zoneinfo import ZoneInfo

from home_common.cache import CachedFetcher
from home_common.fetch import DailyCounter, FetchError, Source
from utazas_tervezo import napiterv

FORRAS_ID = "transitous"
ALAP_URL = "https://api.transitous.org/api/v1/plan"
NAPI_KORLAT = 200
GYORSITOTAR_MASODPERC = 7 * 24 * 3600
GYALOG_ELFOGADHATO_PERC = 25
GYALOG_MEGALLOIG_MP = 30 * 60  # a szolgáltatás alapja 15 perc
ABLAK_PERC = 60  # ennyi időn belüli indulások közül választ
KEPTELEN_PERC, KEPTELEN_SZOROS = 180, 3  # ennél hosszabb út nem hihető (mérve 2026-12-23: 1224-3837 perces válaszok)
ALAP_ZONA = "Europe/Warsaw"
VERZIO = "0.1"
ELERHETOSEG_KORNYEZETI_VALTOZO = "UTAZAS_ELERHETOSEG"


def elerhetoseg() -> Optional[str]:
    """Az elérhetőség (e-mail vagy URL) a környezeti változóból; üres: None (a forrás kikapcsolva)."""
    ertek = os.environ.get(ELERHETOSEG_KORNYEZETI_VALTOZO, "").strip()
    return ertek or None


def ugynok(elerhetoseg_szoveg: Optional[str] = None) -> Optional[str]:
    """User-Agent: név, verzió, elérhetőség; elérhetőség nélkül None."""
    e = elerhetoseg_szoveg if elerhetoseg_szoveg is not None else elerhetoseg()
    return f"utazas-tervezo/{VERZIO} ({e})" if e and e.strip() else None


def forras(szamlalo_utvonal: Optional[str] = None, **szamlalo_kwargs: Any) -> Source:
    """Regisztrálható forrás; a napi 200-as korlát fájlban tárolt számlálóval (újraindítás után is él).
    Elérhetőség nélkül `enabled=False`."""
    ok = None if ugynok() else f"nincs {ELERHETOSEG_KORNYEZETI_VALTOZO}"
    kvota = DailyCounter(szamlalo_utvonal, NAPI_KORLAT, **szamlalo_kwargs) if szamlalo_utvonal else None
    return Source(FORRAS_ID, ALAP_URL, enabled=ok is None, disabled_reason=ok, quota=kvota)


@dataclass(frozen=True)
class Ut:
    perc: int  # az út hossza; ha egy órán belül nem indul semmi, a várakozással együtt
    leiras: str
    gyalog: bool
    indulas: Optional[datetime] = None  # helyi idő (zónával)
    erkezes: Optional[datetime] = None

    @property
    def indulas_hhmm(self) -> str:
        return self.indulas.strftime("%H:%M") if self.indulas else ""


# ---------------------------------------------------------------------------
# a válasz értelmezése
# ---------------------------------------------------------------------------
def _ido(szoveg: str) -> datetime:
    return datetime.fromisoformat(str(szoveg).replace("Z", "+00:00"))


def _jarmu(leg: Mapping[str, Any]) -> str:
    tipus = leg.get("routeType")
    if isinstance(tipus, int):
        if 100 <= tipus < 200:
            return "vonat"
        if 200 <= tipus < 300:
            return "busz"
        if 400 <= tipus < 500:
            return "metró"
        if 700 <= tipus < 800 or 800 <= tipus < 900:
            return "busz"
        if 900 <= tipus < 1000:
            return "villamos"
        if 1000 <= tipus < 1100:
            return "komp"
    return {"BUS": "busz", "TRAM": "villamos", "RAIL": "vonat", "SUBURBAN": "vonat", "REGIONAL_RAIL": "vonat",
            "REGIONAL_FAST_RAIL": "vonat", "HIGHSPEED_RAIL": "vonat", "LONG_DISTANCE": "vonat", "NIGHT_RAIL": "vonat",
            "SUBWAY": "metró", "METRO": "metró", "FERRY": "komp"}.get(str(leg.get("mode", "")).upper(), "tömegközlekedés")


def _vonal(leg: Mapping[str, Any]) -> str:
    nev = str(leg.get("routeShortName") or leg.get("displayName") or "").strip()
    return nev.split()[0] if nev else ""


def _ut_epit(it: Mapping[str, Any], indulas_kero: Optional[datetime], zona: ZoneInfo) -> Optional[Ut]:
    legs = it.get("legs") or []
    try:
        kezd, veg = _ido(it["startTime"]), _ido(it["endTime"])
    except (KeyError, ValueError, TypeError):
        return None
    if veg < kezd:
        return None
    for leg in legs:  # az állomás saját időzónája (ha van): a helyi idő megjelenítéséhez
        tz = (leg.get("from") or {}).get("tz")
        if tz:
            try:
                zona = ZoneInfo(tz)
            except Exception:  # ismeretlen zóna: marad az alap
                pass
            break
    var = indulas_kero is not None and (kezd - indulas_kero).total_seconds() > ABLAK_PERC * 60
    alap = indulas_kero if var else kezd
    perc = max(1, math.ceil((veg - alap).total_seconds() / 60))
    jarmuvek = [(_vonal(l), _jarmu(l)) for l in legs if str(l.get("mode", "")).upper() != "WALK"]
    gyalog = not jarmuvek
    if gyalog:
        leiras = f"gyalog {perc} perc"
    else:
        nevek = []
        for vonal, jarmu in jarmuvek:
            szoveg = f"{vonal} {jarmu}".strip()
            if szoveg not in nevek:
                nevek.append(szoveg)
        leiras = " + ".join(nevek[:3]) + ("+" if len(nevek) > 3 else "") + f", {perc} perc"
    return Ut(perc, leiras, gyalog, kezd.astimezone(zona), veg.astimezone(zona))


def legjobb_ut(valasz: Mapping[str, Any], indulas: Optional[datetime] = None, zona: str = ALAP_ZONA) -> Optional[Ut]:
    """Az egy órán belül induló utak közül a legrövidebb (egyenlőnél a korábbi érkezés; a lista sorrendje nem számít), különben
    a legkorábbi érkezésű; gyaloglás, ha a közvetlen séta gyorsabb a tömegközlekedésnél vagy 25 percnél rövidebb.
    `indulas`: a kért indulási időpont (zónás). Üres válasz: None."""
    z = ZoneInfo(zona)
    tomeg = [u for u in (_ut_epit(it, indulas, z) for it in valasz.get("itineraries") or []) if u and not u.gyalog]
    seta = [u for u in (_ut_epit(it, indulas, z) for it in list(valasz.get("direct") or []) + list(valasz.get("itineraries") or []))
            if u and u.gyalog]
    kozeli = [u for u in tomeg if indulas is None or (u.indulas - indulas).total_seconds() <= ABLAK_PERC * 60]
    if kozeli:
        jarmu = min(kozeli, key=lambda u: (u.perc, u.erkezes, u.leiras))
    else:
        jarmu = min(tomeg, key=lambda u: (u.erkezes, -u.indulas.timestamp(), u.leiras)) if tomeg else None
    gyalogos = min(seta, key=lambda u: (u.erkezes, u.perc)) if seta else None
    if gyalogos and (jarmu is None or gyalogos.perc <= jarmu.perc or gyalogos.perc < GYALOG_ELFOGADHATO_PERC):
        return gyalogos
    return jarmu


# ---------------------------------------------------------------------------
# jellemző menetidő (az útvonal-modulhoz): egy hosszabb ablak leggyorsabb útja, várakozás nélkül
# ---------------------------------------------------------------------------
JELLEMZO_ABLAK_MP = 12 * 3600
LEHETETLEN_PERC = 24 * 60


def jellemzo_params(a_lat: float, a_lon: float, b_lat: float, b_lon: float, kero: datetime) -> dict:
    """A kérés paraméterei: csak két pont és egy időpont (zónás `kero`)."""
    return {"fromPlace": f"{a_lat:.4f},{a_lon:.4f}", "toPlace": f"{b_lat:.4f},{b_lon:.4f}",
            "time": kero.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "arriveBy": "false",
            "searchWindow": str(JELLEMZO_ABLAK_MP), "detailedTransfers": "false",
            "maxPreTransitTime": str(GYALOG_MEGALLOIG_MP), "maxPostTransitTime": str(GYALOG_MEGALLOIG_MP)}


def _foldi_utak(valasz: Mapping[str, Any]) -> list:
    """A válasz útjai repülő nélkül (a Transitousban repülőjárat is lehet)."""
    zona = ZoneInfo("Europe/Budapest")
    nyers = list(valasz.get("itineraries") or []) + list(valasz.get("direct") or [])
    ki = [_ut_epit(it, None, zona) for it in nyers
          if not any(str(l.get("mode", "")).upper() == "AIRPLANE" for l in it.get("legs") or [])]
    return [u for u in ki if u and u.perc <= LEHETETLEN_PERC]


def leggyorsabb(valasz: Mapping[str, Any]) -> Optional[tuple]:
    """(perc, járművek leírása) az ablak leggyorsabb útjára; None, ha nincs út. Árat a Transitous nem ad."""
    utak = _foldi_utak(valasz)
    if not utak:
        return None
    u = min(utak, key=lambda u: (u.perc, u.leiras))
    return u.perc, "gyalog" if u.gyalog else u.leiras.rsplit(", ", 1)[0]


def elso_indulas(valasz: Mapping[str, Any]) -> Optional[datetime]:
    """A legkorábbi induló jármű ideje (zónás); None, ha nincs."""
    return min((u.indulas for u in _foldi_utak(valasz) if not u.gyalog), default=None)


# ---------------------------------------------------------------------------
# lekérés és adapter
# ---------------------------------------------------------------------------
def _becsles(a: Optional[napiterv.Hely], b: napiterv.Hely, alap: napiterv.Utido) -> tuple:
    perc, leiras = alap(a, b)
    if a is not None and "becslés" not in leiras:
        leiras = f"{leiras} (becslés)"
    return perc, leiras


class Kozlekedes:
    """A Transitous-kapu. `aktiv`: van fetcher és elérhetőség. Minden hiba a becslésre esik vissza."""

    def __init__(self, fetcher: Optional[CachedFetcher], *, elerhetoseg_szoveg: Optional[str] = None,
                 zona: str = ALAP_ZONA, alap: napiterv.Utido = napiterv.gyalog_utido) -> None:
        self.fetcher = fetcher
        self.zona = ZoneInfo(zona)
        self.zona_nev = zona
        self.alap = alap
        self._elerhetoseg = elerhetoseg_szoveg if elerhetoseg_szoveg is not None else elerhetoseg()

    @property
    def aktiv(self) -> bool:
        return self.fetcher is not None and bool(self._elerhetoseg and self._elerhetoseg.strip())

    def ut(self, a_lat: float, a_lon: float, b_lat: float, b_lon: float, nap: date, ora_perc: int) -> Optional[Ut]:
        """A két pont közti legjobb út az adott napon és órában (helyi idő); None, ha nem érhető el vagy hiba van."""
        if not self.aktiv:
            return None
        ora = max(0, min(23, ora_perc // 60))
        kero = datetime(nap.year, nap.month, nap.day, ora, 0, tzinfo=self.zona)
        params = {"fromPlace": f"{a_lat:.4f},{a_lon:.4f}", "toPlace": f"{b_lat:.4f},{b_lon:.4f}",
                  "time": kero.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "arriveBy": "false",
                  "maxPreTransitTime": str(GYALOG_MEGALLOIG_MP), "maxPostTransitTime": str(GYALOG_MEGALLOIG_MP)}
        try:
            valasz = self.fetcher.get(ALAP_URL, FORRAS_ID, params, ttl_s=GYORSITOTAR_MASODPERC).json()
            return legjobb_ut(valasz, kero, self.zona_nev)
        except (FetchError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def utido_fuggveny(self, nap: date, ora_perc: int) -> "UtidoAdapter":
        return UtidoAdapter(self, nap, ora_perc)


class UtidoAdapter:
    """A napi tervező `utido(a, b)` függvénye: a nap és az óra ismeretében (`beallit`-tal átállítható)."""

    def __init__(self, kozlekedes: Kozlekedes, nap: date, ora_perc: int) -> None:
        self.kozlekedes, self.nap, self.ora_perc = kozlekedes, nap, ora_perc

    def beallit(self, nap: date, ora_perc: int) -> None:
        self.nap, self.ora_perc = nap, ora_perc

    def __call__(self, a: Optional[napiterv.Hely], b: napiterv.Hely) -> tuple:
        if a is None:
            return 0, ""
        if None in (a.lat, a.lon, b.lat, b.lon):
            return _becsles(a, b, self.kozlekedes.alap)
        ut = self.kozlekedes.ut(a.lat, a.lon, b.lat, b.lon, self.nap, self.ora_perc)
        becsult = self.kozlekedes.alap(a, b)[0]
        if ut is None or ut.perc > max(KEPTELEN_PERC, KEPTELEN_SZOROS * becsult):  # pl. aznap már nem megy semmi: 3837 perc
            return _becsles(a, b, self.kozlekedes.alap)
        return ut.perc, ut.leiras
