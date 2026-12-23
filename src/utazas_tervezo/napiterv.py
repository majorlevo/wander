"""Napi program: helyek, fix események és étkezések egy napokra bontott, determinisztikus tervbe (SPEC 5.).

Garanciák (tulajdonság-teszt védi, `tests/test_napiterv.py`):
  - nyitvatartáson kívülre nem kerül program (az ismeretlen nyitvatartású hely csak 10-16 közé, jelölve);
  - fix esemény a megadott helyén marad, és semmi nem fedi át (egymást átfedő fix események: ValueError);
  - program nem szoríthat ki étkezést egy fix esemény elől;
  - étkezés legfeljebb `max_csuszas` (45) percet csúszik a megadott kezdetétől; ha így sem fér be, a kimaradtak közé kerül;
  - egy napon semmi sem fedi át egymást; a program végén `BUFFER` perc tartalék marad a következő rögzített elemig;
  - ami nem fért be, a `kimaradt` listában van; azonos bemenetre azonos kimenet (nincs véletlen, nincs halmaz-sorrend).
  - helyes fix esemény (`Fix.lat/lon`): az előtte lévő program vagy étkezés vége + az odaút ideje nem lóg bele a kezdetébe
    (programnál a `BUFFER` is), és a következő program odaútja a fix helyéről számolódik; hely nélkül a régi viselkedés.
Idők a nap perceiben (0-1440), helyi időben. A hely-távolság az `utido` függvényből jön (alap: gyaloglás légvonalból).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Optional, Sequence, Union

BUFFER = 10  # perc tartalék a program és a következő rögzített elem (fix, étkezés) között
RACS = 5  # percek a 5-ös rácsra igazodnak
ISMERETLEN_NYITVA = (10 * 60, 16 * 60)  # ismeretlen nyitvatartásnál ide tehető program (és jelölt)
ETKEZES_CSUSZAS = 45
GYALOG_MAX_KM = 2.5  # ennél messzebb (légvonalban) az alap útidő tömegközlekedést becsül
TEMPO = {"laza": (18 * 60, 30), "kozepes": (20 * 60, 15), "feszes": (21 * 60 + 30, 5)}  # (a programok vége, szünet)

Nyitva = Union[dict, str, None]  # {hétköznap(0=hétfő): (nyit, zár)} | "kulter" | None (ismeretlen)


@dataclass(frozen=True)
class Hely:
    nev: str
    perc: int
    fontossag: int  # 1-5
    nyitva: Nyitva = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    elony: float = 0.0  # finomítás azonos fontosságnál (0-20 pont, pl. ismertség), hogy ne csak a közelség döntsön


@dataclass(frozen=True)
class Fix:
    nev: str
    nap: date
    kezd: int
    veg: int
    lat: Optional[float] = None  # opcionális hely: ha megvan, az odaút beleszámít (mindkettő kell)
    lon: Optional[float] = None


@dataclass(frozen=True)
class Etkezes:
    nev: str
    nap: date
    kezd: int
    perc: int
    max_csuszas: int = ETKEZES_CSUSZAS


@dataclass(frozen=True)
class Nap:
    datum: date
    kezd: int = 9 * 60
    veg: Optional[int] = None  # a programok vége; alap: a tempó szerinti


@dataclass(frozen=True)
class Tervelem:
    nev: str
    tipus: str  # program | fix | etkezes
    kezd: int
    veg: int
    odaut_perc: int = 0
    odaut: str = ""
    nyitva: str = ""  # megjelenítendő nyitvatartás: "kulter" | "10:00-18:00" | "ismeretlen"
    ismeretlen_nyitva: bool = False
    csuszas: int = 0  # étkezésnél: a kért kezdéshez képest


@dataclass(frozen=True)
class NapiTerv:
    datum: date
    elemek: tuple[Tervelem, ...]


@dataclass(frozen=True)
class Terv:
    napok: tuple[NapiTerv, ...]
    kimaradt: tuple[str, ...]


Utido = Callable[[Optional[Hely], Hely], tuple[int, str]]


def gyalog_utido(a: Optional[Hely], b: Hely) -> tuple[int, str]:
    """Alap utazási idő: légvonal x 1,3 gyalogolva 4,6 km/h-val (min. 3 perc), `GYALOG_MAX_KM` fölött tömegközlekedés-becslés;
    koordináta nélkül 10 perc; kiinduló nélkül 0."""
    if a is None:
        return 0, ""
    if None in (a.lat, a.lon, b.lat, b.lon):
        return 10, "gyalog kb. 10 perc"
    x = (a.lat - b.lat) * 111.2  # type: ignore[operator]
    y = (a.lon - b.lon) * 111.2 * math.cos(math.radians(a.lat))  # type: ignore[arg-type]
    km = math.hypot(x, y)
    if km > GYALOG_MAX_KM:  # becslés: 15 perc várakozás és séta + 25 km/h; a valódi menetrend (Transitous) ezt felülírja
        perc = round(15 + km * 1.3 / 25 * 60)
        return perc, f"tömegközlekedéssel kb. {perc} perc (becslés)"
    perc = max(3, round(km * 1.3 / 4.6 * 60))
    return perc, f"gyalog {perc} perc"


def hhmm(perc: int) -> str:
    return f"{perc // 60:02d}:{perc % 60:02d}"


def _rács(perc: float) -> int:
    return int(math.ceil(perc / RACS) * RACS)


def _racsra(perc: int, legkesobb: int) -> int:
    """5-ös rácsra igazít (felfelé), de nem lépi túl a határt (ott a pontos érték marad)."""
    r = _rács(perc)
    return r if r <= legkesobb else perc


def _nyitasi_ablak(h: Hely, hetnap: int) -> Optional[tuple[int, int, str, bool]]:
    """(nyit, zár, felirat, ismeretlen) az adott hétköznapra; None: aznap zárva."""
    if h.nyitva == "kulter":
        return 0, 24 * 60, "kulter", False
    if h.nyitva is None:
        return ISMERETLEN_NYITVA[0], ISMERETLEN_NYITVA[1], "ismeretlen", True
    ablak = h.nyitva.get(hetnap)
    if not ablak:
        return None
    return ablak[0], ablak[1], f"{hhmm(ablak[0])}-{hhmm(ablak[1])}", False


def _atfed(a0: int, a1: int, b0: int, b1: int) -> bool:
    return a0 < b1 and b0 < a1


@dataclass
class _Allapot:
    kesz: set = field(default_factory=set)  # a már beosztott helyek indexe (az egész terv alatt)


def _ellenoriz(helyek: Sequence[Hely], fixek: Sequence[Fix], etkezesek: Sequence[Etkezes], tempo: str) -> None:
    if tempo not in TEMPO:
        raise ValueError(f"ismeretlen tempó: {tempo}")
    for h in helyek:
        if h.perc <= 0 or not 1 <= h.fontossag <= 5:
            raise ValueError(f"érvénytelen hely: {h.nev}")
    for f in fixek:
        if not 0 <= f.kezd < f.veg <= 24 * 60:
            raise ValueError(f"érvénytelen fix esemény: {f.nev}")
        if (f.lat is None) != (f.lon is None) or (f.lat is not None and not (-90 <= f.lat <= 90 and -180 <= f.lon <= 180)):
            raise ValueError(f"érvénytelen fix esemény helye: {f.nev}")
    for e in etkezesek:
        if e.perc <= 0 or not 0 <= e.kezd < 24 * 60 or e.max_csuszas < 0:
            raise ValueError(f"érvénytelen étkezés: {e.nev}")
    rend = sorted(fixek, key=lambda f: (f.nap, f.kezd, f.veg, f.nev))
    for a, b in zip(rend, rend[1:]):
        if a.nap == b.nap and _atfed(a.kezd, a.veg, b.kezd, b.veg):
            raise ValueError(f"átfedő fix események: {a.nev} és {b.nev}")


def tervez(helyek: Sequence[Hely], napok: Sequence[Nap], *, fixek: Sequence[Fix] = (),
           etkezesek: Sequence[Etkezes] = (), tempo: str = "kozepes", utido: Utido = gyalog_utido,
           kiindulas: Optional[Hely] = None) -> Terv:
    """A napi program. Mohó, determinisztikus: a rögzített elemek (fix, étkezés) közti szakaszokat a legjobb pontszámú,
    még időben beférő hellyel tölti; a pontszám a fontosság, az odaút és a várakozás szerint. Visszaadja a tervet és
    a ki nem osztott helyek (és ki nem fért étkezések) nevét."""
    _ellenoriz(helyek, fixek, etkezesek, tempo)
    nap_veg, szunet = TEMPO[tempo]
    # névsor szerint rendezve: az egyenlő pontszám mindig ugyanazt a helyet választja
    sorrend = sorted(range(len(helyek)), key=lambda i: (helyek[i].nev, helyek[i].perc, helyek[i].fontossag, i))
    allapot = _Allapot()
    napi: list[NapiTerv] = []
    kimaradt_etk: list[str] = []
    for nap in sorted(napok, key=lambda n: n.datum):
        napi_fix = sorted((f for f in fixek if f.nap == nap.datum), key=lambda f: (f.kezd, f.veg, f.nev))
        napi_etk = sorted((e for e in etkezesek if e.nap == nap.datum), key=lambda e: (e.kezd, e.nev))
        veg = nap.veg if nap.veg is not None else nap_veg
        elemek, ki = _nap_terv(helyek, sorrend, allapot, nap, napi_fix, napi_etk, veg, szunet, utido, kiindulas)
        napi.append(NapiTerv(nap.datum, tuple(elemek)))
        kimaradt_etk.extend(ki)
    kimaradt = [helyek[i].nev for i in sorrend if i not in allapot.kesz]
    return Terv(tuple(napi), tuple(kimaradt + kimaradt_etk))


def _nap_terv(helyek, sorrend, allapot, nap, napi_fix, napi_etk, nap_veg, szunet, utido, kiindulas):
    hetnap = nap.datum.weekday()
    horgonyok = sorted([("fix", f.kezd, f) for f in napi_fix] + [("etk", e.kezd, e) for e in napi_etk],
                       key=lambda h: (h[1], 0 if h[0] == "fix" else 1, h[2].nev))
    elemek: list[Tervelem] = []
    t = nap.kezd
    hely = kiindulas
    kimaradt: list[str] = []

    def utolso_limit(idx: int) -> int:
        """A program legkésőbbi vége az idx. rögzített elem előtt (és minden későbbi fix előtt) + tartalék."""
        lim = nap_veg
        for j in range(idx, len(horgonyok)):
            tip, kezd, obj = horgonyok[j]
            lim = min(lim, (kezd + (obj.max_csuszas if tip == "etk" else 0)) - BUFFER)
            if tip == "fix":
                lim = min(lim, kezd - BUFFER)
        return lim

    def fix_hely(f: Fix) -> Optional[Hely]:
        return None if f.lat is None else Hely(f.nev, 1, 3, "kulter", f.lat, f.lon)

    def kovetkezo_fix(idx: int) -> Optional[tuple[Fix, Hely]]:
        """Az idx. rögzített elemtől az első fix, ha van helye (a közelebbi hely nélküli fix előtt nincs mit számolni)."""
        for tip, _, obj in horgonyok[idx:]:
            if tip == "fix":
                h = fix_hely(obj)
                return None if h is None else (obj, h)
        return None

    def etkezes_a_fix_elott(idx: int) -> Optional[tuple[Fix, Optional[Hely], list[Etkezes]]]:
        """A következő fix (hellyel vagy anélkül) és a még előtte esedékes étkezések: a program nem veheti el az idejüket."""
        etk: list[Etkezes] = []
        for tip, _, obj in horgonyok[idx:]:
            if tip == "fix":
                return (obj, fix_hely(obj), etk) if etk else None
            etk.append(obj)
        return None

    def elveszi_az_etkezest(h: Hely, vege: int, vedett) -> bool:
        fx, fh, etk = vedett
        odaut = utido(h, fh)[0] if fh is not None else 0
        # csak az az étkezés számít, amely a kért kezdésével egyáltalán beférne a fix elé
        kell = sum(e.perc for e in etk if e.kezd + e.perc + odaut <= fx.kezd)
        return kell > 0 and _racsra(vege + BUFFER, vege + BUFFER + RACS) + kell + odaut > fx.kezd

    def tolt(limit: int, kov: Optional[tuple[Fix, Hely]] = None, vedett=None) -> None:
        nonlocal t, hely
        while True:
            legjobb = None
            for i in sorrend:
                if i in allapot.kesz:
                    continue
                h = helyek[i]
                ablak = _nyitasi_ablak(h, hetnap)
                if ablak is None:
                    continue
                nyit, zar, felirat, ismeretlen = ablak
                p, leiras = utido(hely, h)
                k = _rács(max(t + p, nyit))
                vege = k + h.perc
                if vege > zar or vege > limit:
                    continue
                if kov is not None and vege + utido(h, kov[1])[0] + BUFFER > kov[0].kezd:
                    continue  # a program végétől a fix helyéig tartó odaút nem fér bele a fix kezdetéig
                if vedett is not None and elveszi_az_etkezest(h, vege, vedett):
                    continue
                pont = h.fontossag * 10 + h.elony - p * 0.6 - (k - t - p) * 0.5 + h.perc * 0.04
                if legjobb is None or pont > legjobb[0]:
                    legjobb = (pont, i, k, p, leiras, felirat, ismeretlen)
            if legjobb is None:
                return
            _, i, k, p, leiras, felirat, ismeretlen = legjobb
            h = helyek[i]
            allapot.kesz.add(i)
            elemek.append(Tervelem(h.nev, "program", k, k + h.perc, p, leiras, felirat, ismeretlen))
            t = k + h.perc + szunet
            hely = h

    for idx, (tip, kezd, obj) in enumerate(horgonyok):
        tolt(utolso_limit(idx), kovetkezo_fix(idx), etkezes_a_fix_elott(idx))
        if tip == "fix":
            elemek.append(Tervelem(obj.nev, "fix", obj.kezd, obj.veg))
            t = max(t, obj.veg + szunet)
            if fix_hely(obj) is not None:
                hely = fix_hely(obj)  # a következő program odaútja innen számolódik
            continue
        # étkezés: a kért kezdéstől legfeljebb max_csuszas percet csúszhat, fix eseményre és más elemre nem
        latest = kezd + obj.max_csuszas
        utolso_veg = max((e.veg for e in elemek), default=nap.kezd)
        s = _racsra(max(kezd, utolso_veg + BUFFER), latest)
        kesz = False
        kov = kovetkezo_fix(idx + 1)
        while s <= latest:
            if kov is not None and s + obj.perc + utido(hely, kov[1])[0] > kov[0].kezd:
                break  # későbbi kezdés csak rosszabb: az étkezés után az odaút már nem érne a fixre
            utkozik = next((x for x in [*elemek, *(Tervelem(f.nev, "fix", f.kezd, f.veg) for f in napi_fix)]
                            if _atfed(s, s + obj.perc, x.kezd, x.veg)), None)
            if utkozik is None:
                elemek.append(Tervelem(obj.nev, "etkezes", s, s + obj.perc, csuszas=s - kezd))
                t = max(t, s + obj.perc + szunet)
                kesz = True
                break
            s = _racsra(utkozik.veg, latest)
        if not kesz:
            kimaradt.append(f"{obj.nev} ({nap.datum.isoformat()})")
    tolt(nap_veg)
    elemek.sort(key=lambda e: (e.kezd, e.veg, e.nev))
    return elemek, kimaradt
