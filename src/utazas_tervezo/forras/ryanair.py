"""Ryanair olcsó utak (farfnd v4 roundTripFares): lekérés és értelmezés.

Szabályok (SPEC 2.):
  - egy úti cél nélküli lekérés ábécérendben csonka lehet (`csonka`), ezért országonként kérdezünk
    (`arrivalCountryCode`), soros forgatással (`Forgatas`): a következő futás ott folytatja, ahol az előző abbahagyta;
  - kemény korlát: napi 10 tényleges hálózati kérés, fájlban tárolt számlálóval (újraindítás után is él);
    403/429 után a forrás aznapra leáll, a régi adat a lekérés dátumával marad (gyorsítótár, `stale_if_error`);
  - a forgatás egysége az (ország, típus) pár; típus: `hetvege` (2-3 éj, péntek/szombat indulás, vasárnap/hétfő haza, a
    Ryanair `...DaysOfWeek` szűrőivel, és kliensoldali ellenőrzéssel is) vagy `hosszabb` (4-7 éj);
  - az országos válasz is lehet csonka (`it-hosszabb-csonka.json`): az ország ismert céljaihoz (a tárolt ajánlatokból tanulva)
    mérünk, a hiányzókat egyenként (`arrivalAirportIataCode`) pótoljuk egy fájlban tárolt sorból, a napi 10-es keretben;
  - az `arrivalCountryCode` csak KISBETŰS lehet (`IT` üres, 200-as választ ad): a kód minden kimenő kérésben kisbetűsre
    alakul, és `[a-z]{2}`-nek kell lennie;
  - éjszaka-szűrő: `durationFrom`/`durationTo`; `limit` paramétert nem küldünk (a 60 érvénytelen, 400);
  - külső kérésbe csak hely, dátum és időtartam megy: név, életkor, étkezés, lakcím soha;
  - hiányzó adat None, nem becslés; az ár a lekérés idejével együtt él (`Ajanlat.lekerve`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from home_common.cache import CachedFetcher
from home_common.fetch import DailyCounter, QuotaExceeded, Source

FORRAS_ID = "ryanair"
ALAP_URL = "https://services-api.ryanair.com/farfnd/v4/roundTripFares"
NAPI_KORLAT = 10
# egyirányú árak (kaland, körút): a napi keretből ennyi; a többi az oda-vissza forgatásé
EGYIRANYU_URL = "https://services-api.ryanair.com/farfnd/v4/oneWayFares"
EGYIRANYU_NAPI = 4
EGYIRANYU_HETEK = tuple(range(2, 10))  # ennyi héttel előre kérdez, hétnapos ablakokban
HONNAN = "BUD"
GYORSITOTAR_MASODPERC = 12 * 3600
# A teljes-dec.json fixture szerint a BUD-ról elérhető országok (a Ryanair kisbetűs kódjával); a forgatás ezen megy végig.
ORSZAGOK = ("al", "be", "bg", "cy", "cz", "de", "dk", "es", "fr", "gb", "gr", "ie", "it", "ma", "mt", "pl", "pt", "se")
TIPUSOK = {
    "hetvege": {"ejszaka": (2, 3), "oda_napok": "FRIDAY,SATURDAY", "vissza_napok": "SUNDAY,MONDAY"},
    "hosszabb": {"ejszaka": (4, 7)},
}
EGYSEGEK = tuple((o, t) for o in ORSZAGOK for t in TIPUSOK)  # a forgatás egységei: (ország, típus)
POTLAS_MAX = 3  # egy futásban legfeljebb ennyi hiányzó cél pótlása (a többi a forgatásé)
PROBALVA_NAP = 7  # egy (ország, típus, cél) pótlása legfeljebb ennyi naponta kerülhet sorba
_ORSZAGKOD = re.compile(r"^[a-z]{2}$")


@dataclass(frozen=True)
class Ajanlat:
    cel: str  # IATA
    varos: str
    orszag: Optional[str]  # kisbetűs országkód
    oi: str  # oda: indulás, helyi idő, ÉÉÉÉ-HH-NNTÓÓ:PP
    oe: Optional[str]  # oda: érkezés (None: a forrás nem ad órát, pl. SerpApi-deals; oi/vi ekkor csak dátum)
    vi: str  # vissza: indulás
    ve: Optional[str]  # vissza: érkezés (None: ismeretlen)
    ar: Optional[int]  # oda-vissza, fejenként, Ft (None: hiányzik)
    penznem: Optional[str]
    jaratok: tuple[Optional[str], Optional[str]]  # járatszámok (None: ismeretlen)
    lekerve: str  # a lekérés ideje (UTC), nem a Ryanair árfrissítése
    legitarsasag: Optional[str] = None  # IATA-kód (FR, W6...), None: ismeretlen

    @property
    def van_ora(self) -> bool:
        """Ismert-e a menetrend órája (érkezés és hazaindulás): enélkül a hasznos óra ismeretlen, nem becsült."""
        return bool(self.oe) and "T" in self.oi and "T" in self.vi
    @property
    def ejszaka(self) -> int:
        return (date.fromisoformat(self.vi[:10]) - date.fromisoformat(self.oi[:10])).days


def forras(szamlalo_utvonal: "str | Path", *, ora=None, alap_url: str = ALAP_URL) -> Source:
    """A Ryanair forrás-leírása napi 10-es, fájlban tárolt számlálóval (403/429 aznapra leállít)."""
    kw = {} if ora is None else {"clock": ora}
    return Source(FORRAS_ID, alap_url, quota=DailyCounter(szamlalo_utvonal, NAPI_KORLAT, **kw))


def _perc(szoveg: Optional[str]) -> Optional[str]:
    return szoveg[:16] if isinstance(szoveg, str) and len(szoveg) >= 16 else None


def csonka(adat: Mapping[str, Any], ismert_celok: Optional[Sequence[str]] = None) -> bool:
    """Csonka-e egy úti cél nélküli válasz? A szerver a célokat ábécérendben veszi, és egy ponton megáll: a válasz
    célkészlete egy ábécé-elejű szelet (`fixtures/ryanair/csonka-jan.json`: 23 cél, AGP–KRK; a teljes 52, TSF-ig). A válasz
    SORRENDJE nem ábécé, ezért a készletből döntünk: csonka, ha (a) az ismert célok között van a készlet legnagyobb
    kódjánál nagyobb, ami hiányzik; vagy (b) ismert lista nélkül a legnagyobb kód `S` előtt van (a hálózat ábécéje
    TIA, TLS, TRN, TSF-ig is elér). Országszűrt válaszra nem alkalmazandó."""
    kodok = set()
    for f in adat.get("fares") or []:
        kod = ((f.get("outbound") or {}).get("arrivalAirport") or {}).get("iataCode")
        if kod:
            kodok.add(kod)
    if not kodok:
        return False
    if ismert_celok:
        return any(k > max(kodok) and k not in kodok for k in ismert_celok)
    return max(kodok) < "S"


def ertelmez(adat: Mapping[str, Any], lekerve: str) -> list[Ajanlat]:
    """A válasz `fares` listája ajánlatokká; ami hiányzik, az None (nem becslés). A hibás elemet kihagyja."""
    ki: list[Ajanlat] = []
    for f in adat.get("fares") or []:
        try:
            o, i = f["outbound"], f["inbound"]
            cel = o["arrivalAirport"]["iataCode"]
            varos = (o["arrivalAirport"].get("city") or {}).get("name") or o["arrivalAirport"].get("name") or cel
            orszag = (o["arrivalAirport"].get("city") or {}).get("countryCode")
            oi, oe, vi, ve = (_perc(x) for x in (o.get("departureDate"), o.get("arrivalDate"),
                                                 i.get("departureDate"), i.get("arrivalDate")))
            if None in (oi, oe, vi, ve):
                continue
            ar_obj = (f.get("summary") or {}).get("price") or {}
            ertek = ar_obj.get("value")
            ar = int(round(ertek)) if isinstance(ertek, (int, float)) and not isinstance(ertek, bool) else None
            ki.append(Ajanlat(cel, varos, orszag, oi, oe, vi, ve, ar, ar_obj.get("currencyCode"),
                              (o.get("flightNumber") or "", i.get("flightNumber") or ""), lekerve, "FR"))
        except (KeyError, TypeError, AttributeError):
            continue
    return ki


def orszagkod(kod: str) -> str:
    """Az országkód kimenő alakja: kisbetűs, két betű (a nagybetűs kód üres választ adna); más alak ValueError."""
    kis = str(kod).strip().lower()
    if not _ORSZAGKOD.match(kis):
        raise ValueError("az országkód két betű kell")
    return kis


def kerelem_parameterek(*, orszag: Optional[str], tol: date, ig: date, ejszaka: tuple[int, int] = (1, 7),
                        penznem: str = "HUF", tipus: Optional[str] = None, celpont: Optional[str] = None) -> dict[str, Any]:
    """A kérés paraméterei: csak hely, dátum, időtartam (és pénznem). `limit` nincs (a 60 érvénytelen). `tipus` felülírja az
    éjszaka-szűrőt (és a hétvégi napszűrőt is hozzáadja); `celpont` (IATA) egyetlen repteret kér az ország helyett."""
    nap = {}
    if tipus is not None:
        if tipus not in TIPUSOK:
            raise ValueError(f"ismeretlen típus: {tipus}")
        ejszaka = TIPUSOK[tipus]["ejszaka"]
        if "oda_napok" in TIPUSOK[tipus]:
            nap = {"outboundDepartureDaysOfWeek": TIPUSOK[tipus]["oda_napok"],
                   "inboundDepartureDaysOfWeek": TIPUSOK[tipus]["vissza_napok"]}
    p: dict[str, Any] = {
        "departureAirportIataCode": HONNAN,
        "outboundDepartureDateFrom": tol.isoformat(),
        "outboundDepartureDateTo": ig.isoformat(),
        "inboundDepartureDateFrom": (tol + timedelta(days=ejszaka[0])).isoformat(),
        "inboundDepartureDateTo": (ig + timedelta(days=ejszaka[1])).isoformat(),
        "durationFrom": ejszaka[0],
        "durationTo": ejszaka[1],
        "currency": penznem,
        **nap,
    }
    if celpont:
        p["arrivalAirportIataCode"] = str(celpont).strip().upper()
    elif orszag:
        p["arrivalCountryCode"] = orszagkod(orszag)
    return p


def tipus_szuro(ajanlatok: Sequence[Ajanlat], tipus: Optional[str]) -> list[Ajanlat]:
    """Kliensoldali ellenőrzés a szerver napszűrője mellé: hétvégi = péntek/szombat indulás, vasárnap/hétfő haza, 2-3 éj;
    hosszabb = legalább 4 éj. Típus nélkül minden marad."""
    if tipus == "hetvege":
        return [a for a in ajanlatok if 2 <= a.ejszaka <= 3 and datetime.fromisoformat(a.oi).weekday() in (4, 5)
                and datetime.fromisoformat(a.vi).weekday() in (6, 0)]
    if tipus == "hosszabb":
        return [a for a in ajanlatok if a.ejszaka >= 4]
    return list(ajanlatok)


def celok(ajanlatok: Sequence[Ajanlat]) -> set[str]:
    return {a.cel for a in ajanlatok}


def hianyzo_celok(adat_celjai: "set[str] | Sequence[str]", ismert_celok: "set[str] | Sequence[str]") -> list[str]:
    """Az országos válaszból hiányzó, de az országhoz ismert célok (rendezve). Az országos lista is lehet csonka
    (`it-hosszabb-csonka.json`: TRN és TSF hiányzik), ezért az ország ismert céljaihoz mérünk."""
    return sorted(set(ismert_celok) - set(adat_celjai))


def _atomi_iras(utvonal: Path, adat: Any) -> None:
    utvonal.parent.mkdir(parents=True, exist_ok=True)
    tmp = utvonal.with_suffix(utvonal.suffix + ".tmp")
    tmp.write_text(json.dumps(adat, ensure_ascii=False), encoding="utf-8")
    tmp.replace(utvonal)


class Forgatas:
    """A (ország, típus) egységek soros forgatása: a mutató fájlban él, így a következő futás ott folytatja. Az elemek
    `(ország, típus)` párok vagy sima országkódok (típus nélkül); az országkód kisbetűsre alakul."""

    def __init__(self, utvonal: "str | Path", egysegek: Sequence = EGYSEGEK) -> None:
        self.utvonal = Path(utvonal)
        self.egysegek = tuple((orszagkod(e), None) if isinstance(e, str) else (orszagkod(e[0]), e[1]) for e in egysegek)

    @property
    def orszagok(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(o for o, _ in self.egysegek))

    def _mutato(self) -> int:
        try:
            return int(json.loads(self.utvonal.read_text(encoding="utf-8"))["kovetkezo"]) % len(self.egysegek)
        except (OSError, ValueError, KeyError, TypeError):
            return 0

    def kovetkezo(self) -> tuple[str, Optional[str]]:
        return self.egysegek[self._mutato()]

    def tovabb(self) -> None:
        _atomi_iras(self.utvonal, {"kovetkezo": (self._mutato() + 1) % len(self.egysegek)})


class PotlasiSor:
    """A csonka országos válaszból hiányzó célok sora (fájlban): `{"sor": [{orszag, tipus, cel}], "probalva": {kulcs: nap}}`.
    Egy (ország, típus, cél) pótlása legfeljebb `PROBALVA_NAP` naponta kerül újra sorba, hogy a valójában nem létező
    (adott típusban nem repülő) célok ne égessék naponta a keretet."""

    def __init__(self, utvonal: "str | Path") -> None:
        self.utvonal = Path(utvonal)

    def _olvas(self) -> dict[str, Any]:
        try:
            adat = json.loads(self.utvonal.read_text(encoding="utf-8"))
            return {"sor": list(adat.get("sor") or []), "probalva": dict(adat.get("probalva") or {})}
        except (OSError, ValueError, AttributeError, TypeError):
            return {"sor": [], "probalva": {}}

    @staticmethod
    def _kulcs(e: Mapping[str, str]) -> str:
        return f"{e['orszag']}:{e['tipus']}:{e['cel']}"

    def elemek(self) -> list[dict[str, str]]:
        return self._olvas()["sor"]

    def hozzaad(self, orszag: str, tipus: Optional[str], cel: str, ma: date) -> bool:
        adat = self._olvas()
        elem = {"orszag": orszagkod(orszag), "tipus": tipus, "cel": cel.upper()}
        if any(self._kulcs(x) == self._kulcs(elem) for x in adat["sor"]):
            return False
        regi = adat["probalva"].get(self._kulcs(elem))
        if regi and (ma - date.fromisoformat(regi)).days < PROBALVA_NAP:
            return False
        adat["sor"].append(elem)
        _atomi_iras(self.utvonal, adat)
        return True

    def kesz(self, elem: Mapping[str, str], ma: date) -> None:
        """A pótlás megtörtént (akár üres választ adott): kikerül a sorból, a próba napja jegyzett."""
        adat = self._olvas()
        adat["sor"] = [x for x in adat["sor"] if self._kulcs(x) != self._kulcs(elem)]
        adat["probalva"][self._kulcs(elem)] = ma.isoformat()
        _atomi_iras(self.utvonal, adat)


def lekerdez(fetcher: CachedFetcher, orszag: Optional[str], *, tol: date, ig: date,
             ejszaka: tuple[int, int] = (1, 7), tipus: Optional[str] = None,
             celpont: Optional[str] = None) -> tuple[list[Ajanlat], bool, bool]:
    """Egy lekérés (országszűrővel, repülőtérrel, vagy anélkül). Visszaad: (ajánlatok, csonka, régi). `csonka`: csak az úti
    cél nélküli (se ország, se repülőtér) kérésre értelmezett. `régi`: a hálózat nem volt elérhető (korlát, 403/429, hiba), a
    gyorsítótár régi adata szolgált; az ajánlatok `lekerve` mezője a régi dátum. Típusnál a kliensoldali szűrő is lefut."""
    r = fetcher.get(ALAP_URL, FORRAS_ID, kerelem_parameterek(orszag=orszag, tol=tol, ig=ig, ejszaka=ejszaka, tipus=tipus,
                                                              celpont=celpont), ttl_s=GYORSITOTAR_MASODPERC)
    adat = r.json()
    return (tipus_szuro(ertelmez(adat, r.fetched_at), tipus), (orszag is None and celpont is None and csonka(adat)), r.stale)


def _frissit(fetcher: CachedFetcher, forgatas: Forgatas, *, ma: date, kezd_nap: int, veg_nap: int, ejszaka: tuple[int, int],
             legfeljebb: int, tarolo=None, potlas: Optional[PotlasiSor] = None) -> tuple[list[Ajanlat], list[str], dict[str, int]]:
    tol, ig = ma + timedelta(days=kezd_nap), ma + timedelta(days=veg_nap)
    ki: list[Ajanlat] = []
    jegyzet: list[str] = []
    szamok = {"uj": 0, "frissult": 0, "valtozott_ar": 0}
    ismert: dict[str, set[str]] = {}  # ország -> megismert célok (tárolt ajánlatokból és a futás válaszaiból)

    def ment(aj: list[Ajanlat]) -> None:
        ki.extend(aj)
        if tarolo is not None and aj:
            for k, v in tarolo.ajanlat_ment(FORRAS_ID, HONNAN, aj).items():
                szamok[k] += v

    def ismert_az_orszagban(orszag: str) -> set[str]:
        if orszag not in ismert:
            ismert[orszag] = set(tarolo.ismert_celok(orszag)) if tarolo is not None else set()
        return ismert[orszag]

    kert = 0
    # 1. a sorban álló pótlások (legfeljebb POTLAS_MAX): a már ismert, de a csonka válaszból hiányzó célok egyenként
    for elem in (potlas.elemek() if potlas is not None else [])[:POTLAS_MAX]:
        if kert >= legfeljebb:
            break
        try:
            a, _, regi = lekerdez(fetcher, None, tol=tol, ig=ig, tipus=elem["tipus"], celpont=elem["cel"])
        except QuotaExceeded as exc:
            jegyzet.append(f"leállt: {exc}")
            return ki, jegyzet, szamok
        except Exception as exc:
            jegyzet.append(f"pótlás {elem['cel']}: {type(exc).__name__}")
            break
        kert += 1
        if regi:
            ment(a)
            jegyzet.append(f"pótlás {elem['cel']}: régi adat; a frissítés itt megállt")
            return ki, jegyzet, szamok
        ment(a)
        ismert_az_orszagban(elem["orszag"]).update(celok(a))
        potlas.kesz(elem, ma)
        jegyzet.append(f"pótlás {elem['cel']} ({elem['tipus']}): {len(a)} ajánlat")

    # 2. a forgatás következő (ország, típus) egységei
    for _ in range(max(0, min(legfeljebb - kert, len(forgatas.egysegek)))):
        orszag, tipus = forgatas.kovetkezo()
        try:
            a, _csonka, regi = lekerdez(fetcher, orszag, tol=tol, ig=ig, ejszaka=ejszaka, tipus=tipus)
        except QuotaExceeded as exc:
            jegyzet.append(f"leállt: {exc}")
            break
        except Exception as exc:  # hálózati/forrás-hiba: a forgatás nem lép
            jegyzet.append(f"{orszag}: {type(exc).__name__}")
            break
        if regi:  # nem volt valódi lekérés (korlát, 403/429, hiba): a forgatás nem lép, különben ez az egység kimaradna
            ment(a)
            jegyzet.append(f"{orszag}: régi adat ({a[0].lekerve if a else '?'}); a frissítés itt megállt")
            break
        ment(a)
        if tarolo is not None or potlas is not None:
            ism = ismert_az_orszagban(orszag)
            ism.update(celok(a))
            hianyzik = hianyzo_celok(celok(a), ism)
            if hianyzik and potlas is not None:
                uj = [c for c in hianyzik if potlas.hozzaad(orszag, tipus, c, ma)]
                jegyzet.append(f"{orszag}/{tipus}: csonka lista, hiányzik: {', '.join(hianyzik)}"
                               + (f" (pótlásra sorolva: {', '.join(uj)})" if uj else ""))
        forgatas.tovabb()
    return ki, jegyzet, szamok


def frissit(fetcher: CachedFetcher, forgatas: Forgatas, *, ma: date, kezd_nap: int = 14, veg_nap: int = 84,
            ejszaka: tuple[int, int] = (1, 7), legfeljebb: int = NAPI_KORLAT, tarolo=None,
            potlas: Optional[PotlasiSor] = None) -> tuple[list[Ajanlat], list[str]]:
    """Egy futás: előbb a pótlási sor (legfeljebb `POTLAS_MAX`), majd a forgatás következő (ország, típus) egységei,
    összesen legfeljebb `legfeljebb` hálózati kérés (a napi korlátot a forrás számlálója külön őrzi). A napi korlát vagy a
    leállás után abbahagyja, és a hiányzót jelzi. `tarolo` megadva az eredmény azonnal mentődik, és az ország ismert céljai
    a tárolt ajánlatokból tanulnak; `potlas` megadva a csonka országos válaszból hiányzó célok sorba kerülnek.
    Visszaad: (ajánlatok, jegyzetek)."""
    ki, jegyzet, _ = _frissit(fetcher, forgatas, ma=ma, kezd_nap=kezd_nap, veg_nap=veg_nap, ejszaka=ejszaka,
                              legfeljebb=legfeljebb, tarolo=tarolo, potlas=potlas)
    return ki, jegyzet


def frissit_es_tarol(fetcher: CachedFetcher, forgatas: Forgatas, tarolo, *, ma: date, kezd_nap: int = 14, veg_nap: int = 84,
                     ejszaka: tuple[int, int] = (1, 7), legfeljebb: int = NAPI_KORLAT,
                     potlas: Optional[PotlasiSor] = None) -> tuple[list[Ajanlat], list[str], dict[str, int]]:
    """`frissit` mentéssel (`Tarolo.ajanlat_ment`): a gyorsítótárból jövő régi adat a saját `lekerve` dátumával kerül be,
    és nem írja felül az újabbat. Visszaad: (ajánlatok, jegyzetek, számok)."""
    return _frissit(fetcher, forgatas, ma=ma, kezd_nap=kezd_nap, veg_nap=veg_nap, ejszaka=ejszaka, legfeljebb=legfeljebb,
                    tarolo=tarolo, potlas=potlas)


# -- egyirányú árak -------------------------------------------------------------------
def egyiranyu_ertelmez(adat: Mapping[str, Any], lekerve: str) -> list[dict]:
    """A `oneWayFares` válasz sorai a tár alakjában; a hiányos (időpont vagy forint-ár nélküli) elem kimarad."""
    ki = []
    for f in adat.get("fares") or []:
        try:
            o = f["outbound"]
            honnan, hova = o["departureAirport"]["iataCode"], o["arrivalAirport"]["iataCode"]
            indul, erkezik = _perc(o.get("departureDate")), _perc(o.get("arrivalDate"))
            ar_obj = o.get("price") or (f.get("summary") or {}).get("price") or {}
            ertek = ar_obj.get("value")
            if indul is None or isinstance(ertek, bool) or not isinstance(ertek, (int, float)) or ar_obj.get("currencyCode") != "HUF":
                continue
            ki.append({"honnan": honnan, "hova": hova, "indul": indul, "erkezik": erkezik, "ar": int(round(ertek)), "penznem": "HUF",
                       "jarat": o.get("flightNumber") or None, "lekerve": lekerve})
        except (KeyError, TypeError, AttributeError):
            continue
    return ki


def egyiranyu_lekerdez(fetcher: CachedFetcher, repter: str, tol: date, ig: date) -> tuple[list[dict], bool]:
    """Egy reptér legolcsóbb egyirányú járatai célonként az ablakban. Visszaad: (sorok, régi)."""
    p = {"departureAirportIataCode": str(repter).strip().upper(), "outboundDepartureDateFrom": tol.isoformat(),
         "outboundDepartureDateTo": ig.isoformat(), "currency": "HUF"}
    r = fetcher.get(EGYIRANYU_URL, FORRAS_ID, p, ttl_s=GYORSITOTAR_MASODPERC)
    return egyiranyu_ertelmez(r.json(), r.fetched_at), r.stale


def egyiranyu_gyujt(fetcher: CachedFetcher, mutato_utvonal: "str | Path", tarolo, *, repterek: Sequence[str], ma: date,
                    legfeljebb: int = EGYIRANYU_NAPI) -> tuple[int, list[str]]:
    """Napokra elosztott forgatás: futásonként egy BUD-os és a többi helyen sorban a többi reptér, mindegyik a saját
    hét-mutatójával. A napi korlátot a forrás számlálója őrzi; hibánál a mutató nem lép. Visszaad: (mentett sorok, jegyzetek)."""
    utvonal = Path(mutato_utvonal)
    try:
        m = json.loads(utvonal.read_text(encoding="utf-8"))
        bud, masik = int(m["bud"]), int(m["masik"])
    except (OSError, ValueError, KeyError, TypeError):
        bud, masik = 0, 0
    egysegek = [(r, h) for h in EGYIRANYU_HETEK for r in repterek if r != HONNAN]
    db, jegyzet = 0, []
    for i in range(max(0, legfeljebb)):
        if i and not egysegek:
            break
        repter, het = (HONNAN, EGYIRANYU_HETEK[bud % len(EGYIRANYU_HETEK)]) if i == 0 else egysegek[masik % len(egysegek)]
        tol = ma + timedelta(weeks=het)
        try:
            sorok, regi = egyiranyu_lekerdez(fetcher, repter, tol, tol + timedelta(days=6))
        except QuotaExceeded as exc:
            jegyzet.append(f"leállt: {exc}")
            break
        except Exception as exc:
            jegyzet.append(f"{repter}: {type(exc).__name__}")
            break
        if sorok:
            db += tarolo.egyiranyu_ment(FORRAS_ID, sorok)
        if regi:
            jegyzet.append(f"{repter}: régi adat; a frissítés itt megállt")
            break
        bud, masik = (bud + 1, masik) if i == 0 else (bud, masik + 1)
        _atomi_iras(utvonal, {"bud": bud, "masik": masik})
    return db, jegyzet
