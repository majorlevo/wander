"""Kis herceg-modul: helyi nyelvváltozatok városonként, kiadások rangsora, boltok a Photon-válaszból (SPEC, Kis herceg-kereső).

  - A gyűjtemény-katalógus fájlból jön, az útvonal a `UTAZAS_KISHERCEG_KATALOGUS` környezeti változóban; ha nincs
    beállítva (vagy nem olvasható), a modul üres eredményt ad, hibát nem. A katalógus tartalma nem része a repónak.
  - Birtoklás: ha a katalógusban egyetlen `owned` sincs, minden "ismeretlen" (nem "hiányzik").
  - A hálózatra csak a boltkeresés szava és a város mehet (`boltkereses_kerelem`); gyűjteményadat soha.
  - Nincs hálózati hívás ebben a modulban: csak építi a kérést és értelmezi a választ.
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

from .napiterv import Hely

KATALOGUS_ENV = "UTAZAS_KISHERCEG_KATALOGUS"
REGI_EV = 1990  # ennél korábbi kiadás "régi" (3. rang)
BOLT_PERC = 40
BOLT_MAX_KM = 15.0  # ennél messzebb a város közepétől már más település
MEGVAN, HIANYZIK, ISMERETLEN = "megvan", "hianyzik", "ismeretlen"
TIPUS_RANG = {"nyelvjaras": 1, "szamozott_evfordulos": 2, "regi": 3, "egyeb": 4}

# A boltkeresésbe csak ezek a szavak mehetnek (a város mellé); gyűjteményadat (cím, nyelvváltozat) soha.
BOLT_SZAVAK = frozenset({
    "antykwariat", "księgarnia", "antiquarian bookshop", "bookstore", "antiquariat", "buchhandlung", "librairie",
    "bouquiniste", "libreria antiquaria", "libreria", "librería", "antiquariato", "llibreria", "bokhandel",
})
_ANTIK_JELEK = ("antykwariat", "antiquar", "antikv", "second hand", "secondhand", "second-hand", "bouquiniste",
                "anticuari", "used book")
_VAROS_MINTA = re.compile(r"^[^\W\d_](?:[^\W\d_]|[ .'’\-]){0,59}$")  # betűk, szóköz, pont, aposztróf, kötőjel


# -- katalógus és birtoklás ----------------------------------------------------------
def _owned(sor: Mapping[str, Any]) -> bool:
    return sor.get("owned") in (True, 1, "1", "true", "True", "yes")


def katalogus_betolt(utvonal: "str | Path | None" = None) -> list[dict]:
    """A katalógus sorai ({language_name, region, script, owned}). Útvonal nélkül a környezeti változóból; ha az nincs
    beállítva, a fájl nincs meg vagy hibás: üres lista (nem hiba). A hibás sorokat kihagyja."""
    ut = utvonal if utvonal is not None else os.environ.get(KATALOGUS_ENV)
    if not ut:
        return []
    try:
        adat = json.loads(Path(ut).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(adat, list):
        return []
    return [s for s in adat if isinstance(s, dict) and isinstance(s.get("language_name"), str)]


def birtoklas(katalogus: Sequence[Mapping[str, Any]], katalogus_nev: str) -> str:
    """"megvan" | "hianyzik" | "ismeretlen". Ha a katalógusban egyetlen owned sincs (vagy a név nincs benne), ismeretlen."""
    if not any(_owned(s) for s in katalogus):
        return ISMERETLEN
    sor = next((s for s in katalogus if s["language_name"] == katalogus_nev), None)
    if sor is None:
        return ISMERETLEN
    return MEGVAN if _owned(sor) else HIANYZIK


# -- város -> helyi változat ---------------------------------------------------------
def varos_tabla() -> dict[str, list[dict[str, str]]]:
    """IATA -> [{katalogus_nev, magyar}] a csomagolt `kisherceg_varosok.json`-ból."""
    szoveg = resources.files("utazas_tervezo").joinpath("kisherceg_varosok.json").read_text(encoding="utf-8")
    return json.loads(szoveg)


def varos_valtozatok(iata: str, katalogus: Optional[Sequence[Mapping[str, Any]]] = None) -> list[dict[str, str]]:
    """A város helyi változatai a katalógus szerint: [{katalogus_nev, magyar, birtoklas}]. Katalógus nélkül (nincs
    beállítva vagy üres) üres lista; ami nincs a katalógusban, kimarad (nem ellenőrizhető)."""
    kat = katalogus_betolt() if katalogus is None else list(katalogus)
    if not kat:
        return []
    nevek = {s["language_name"] for s in kat}
    return [{**e, "birtoklas": birtoklas(kat, e["katalogus_nev"])}
            for e in varos_tabla().get(iata.upper(), []) if e["katalogus_nev"] in nevek]


# -- kiadások ------------------------------------------------------------------------
@dataclass(frozen=True)
class Kiadas:
    cim: str
    valtozat: Optional[str] = None  # katalógusnév (language_name), ha ismert
    kiado: Optional[str] = None
    ev: Optional[int] = None
    isbn: Optional[str] = None
    ar: Optional[int] = None
    ar_ideje: Optional[str] = None  # az ár a lekérés idejével (SPEC 6.)
    bolt: Optional[str] = None
    oldal: Optional[str] = None  # az eredeti oldal címe (http/https); keresési összefoglaló NEM ide való
    szamozott: bool = False
    evfordulos: bool = False


@dataclass(frozen=True)
class Ertekelt:
    kiadas: Kiadas
    tipus: str
    rang: int
    ellenorzott: bool


def isbn_ervenyes(isbn: Optional[str]) -> bool:
    """ISBN-10 vagy ISBN-13 érvényes ellenőrző számjeggyel (kötőjel, szóköz megengedett)."""
    if not isbn:
        return False
    s = re.sub(r"[\s-]", "", isbn).upper()
    if re.fullmatch(r"\d{9}[\dX]", s):
        return sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(s)) % 11 == 0
    if re.fullmatch(r"\d{13}", s):
        return sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(s)) % 10 == 0
    return False


def _eredeti_oldal(url: Optional[str]) -> bool:
    return bool(url) and re.fullmatch(r"https?://[^\s/]+\.[^\s/]+(/\S*)?", url) is not None


def ellenorzott(k: Kiadas) -> bool:
    """Csak eredeti oldallal vagy érvényes ISBN-nel az (keresési összefoglalóból jövő adat nem)."""
    return _eredeti_oldal(k.oldal) or isbn_ervenyes(k.isbn)


def tipus(k: Kiadas, helyi_nevek: Iterable[str]) -> str:
    if k.valtozat is not None and k.valtozat in set(helyi_nevek):
        return "nyelvjaras"
    if k.szamozott or k.evfordulos:
        return "szamozott_evfordulos"
    if k.ev is not None and k.ev < REGI_EV:
        return "regi"
    return "egyeb"


def rangsor(kiadasok: Iterable[Kiadas], helyi_nevek: Iterable[str]) -> list[Ertekelt]:
    """1. helyi nyelvjárás, 2. számozott vagy évfordulós, 3. régi kiadás, 4. egyéb. Rangon belül: ellenőrzött előbb,
    régebbi előbb, majd cím, kiadó, ISBN, bolt: teljes rendezési kulcs, azonos bemenetre azonos sorrend."""
    helyi = frozenset(helyi_nevek)
    ki = [Ertekelt(k, t, TIPUS_RANG[t], ellenorzott(k)) for k in kiadasok for t in (tipus(k, helyi),)]
    return sorted(ki, key=lambda e: (e.rang, not e.ellenorzott, e.kiadas.ev if e.kiadas.ev is not None else 9999,
                                     e.kiadas.cim, e.kiadas.kiado or "", e.kiadas.isbn or "", e.kiadas.bolt or "",
                                     e.kiadas.valtozat or "", e.kiadas.ar if e.kiadas.ar is not None else -1))


# -- boltok (Photon) -----------------------------------------------------------------
@dataclass(frozen=True)
class Bolt:
    nev: str
    cim: str
    lat: float
    lon: float
    tipus: str  # antikvarium | konyvesbolt
    nyitva: None = None  # a Photon nem ad nyitvatartást: ismeretlen


def boltkereses_kerelem(szo: str, varos: str) -> dict[str, str]:
    """A Photon-kérés paraméterei: csak a boltkeresés szava és a város. A szó a `BOLT_SZAVAK` listából való lehet."""
    if szo not in BOLT_SZAVAK:
        raise ValueError(f"nem engedélyezett keresőszó: {szo!r}")
    if not isinstance(varos, str) or not _VAROS_MINTA.match(varos):
        raise ValueError("érvénytelen városnév")
    return {"q": f"{szo} {varos}"}


def _bolt_tipus(nev: str) -> str:
    kis = nev.casefold()
    return "antikvarium" if any(j in kis for j in _ANTIK_JELEK) else "konyvesbolt"


def _cim(p: Mapping[str, Any]) -> str:
    utca = " ".join(x for x in (p.get("street"), p.get("housenumber")) if x)
    hely = " ".join(x for x in (p.get("postcode"), p.get("city")) if x)
    return ", ".join(x for x in (utca, hely) if x)


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    return math.hypot((lat1 - lat2) * 111.2, (lon1 - lon2) * 111.2 * math.cos(math.radians(lat1)))


def boltok_ertelmez(adat: Mapping[str, Any], varos: str, kozeppont: Optional[tuple[float, float]] = None,
                    max_km: float = BOLT_MAX_KM) -> list[Bolt]:
    """A Photon FeatureCollection boltjai: név, cím, koordináta, típus; a más városbeli találat kiszűrve: ha
    van `kozeppont`, távolság szerint (a `city` írásmódja nyelvenként eltér: Gdańsk/Gdansk, Róma/Rome), különben a `city` egyezése;
    csak bolt (`osm_key` = shop, ha meg van adva); a hibás elemet kihagyja; azonos osm azonosítót egyszer ad. Nyitvatartás: None."""
    ki: list[Bolt] = []
    latott: set = set()
    for f in adat.get("features") or []:
        try:
            p = f["properties"]
            nev = p["name"]
            lon, lat = f["geometry"]["coordinates"][:2]
            if not isinstance(nev, str) or not nev.strip():
                continue
            if p.get("osm_key") not in (None, "shop"):
                continue
            if kozeppont is not None:
                if _km(kozeppont[0], kozeppont[1], float(lat), float(lon)) > max_km:
                    continue
            elif (p.get("city") or "").casefold() != varos.casefold():
                continue
            azon = (p.get("osm_type"), p.get("osm_id")) if p.get("osm_id") is not None else (nev, lat, lon)
            if azon in latott:
                continue
            latott.add(azon)
            ki.append(Bolt(nev.strip(), _cim(p), float(lat), float(lon), _bolt_tipus(nev)))
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            continue
    return ki


def bolt_hely(b: Bolt, *, perc: int = BOLT_PERC, fontossag: int = 3) -> Hely:
    """Bolt a napi tervezőhöz: 40 perc, ismeretlen nyitvatartás (a tervező jelöli)."""
    return Hely(b.nev, perc, fontossag, None, b.lat, b.lon)
