"""Pontozás: hasznos óra, sorrend (Ft / hasznos óra), heti három út (SPEC 3-4.). Tiszta függvények, hálózat nélkül."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Callable, Optional, Sequence

from .forras.ryanair import Ajanlat

NAP_KEZD, NAP_VEG = 8 * 60, 22 * 60  # a hasznos időablak a nap 8-22 órája közt (helyi idő)
ERKEZES_UTAN, INDULAS_ELOTT = 60, 120  # érkezés + 1 óra, hazaindulás - 2 óra
MIN_ORA = 14.0
KEZD_NAP, VEG_NAP = 14, 84
HETVEGE_MAX_EJ, HOSSZABB_MIN_EJ, MELEG_FOK = 3, 4, 15.0


def _dt(szoveg: str) -> datetime:
    return datetime.fromisoformat(szoveg)


def hasznos_ora(erkezes: str, hazaindulas: str) -> float:
    """A hasznos idő órában: az érkezés + 1 órától a hazaindulás - 2 óráig terjedő szakaszból a napi 8-22 óra közti rész.
    Mindkét időpont ugyanabban a (helyi) időben, `ÉÉÉÉ-HH-NNTÓÓ:PP` alakban."""
    a = _dt(erkezes).replace(tzinfo=None)
    b = _dt(hazaindulas).replace(tzinfo=None)
    a_perc = a.timestamp() / 60 + ERKEZES_UTAN
    b_perc = b.timestamp() / 60 - INDULAS_ELOTT
    ossz = 0.0
    nap = a.date()
    while nap <= b.date():
        ny = datetime.combine(nap, datetime.min.time()).timestamp() / 60
        lo, hi = max(a_perc, ny + NAP_KEZD), min(b_perc, ny + NAP_VEG)
        if hi > lo:
            ossz += hi - lo
        nap = date.fromordinal(nap.toordinal() + 1)
    return round(ossz / 60, 4)


@dataclass(frozen=True)
class Ertekelt:
    ajanlat: Ajanlat
    ora: float  # hasznos óra
    ft_ora: float  # Ft / hasznos óra
    fok: Optional[float]  # az indulás havának átlagos napi maximuma (None: nincs adat)
    legalabb: bool = False  # igaz: a menetrend ismeretlen, az `ora` a garantált minimum (a köztes egész napok)


@dataclass(frozen=True)
class Javaslat:
    csoport: str  # hetvege | hosszabb | meleg
    ut: Ertekelt


Homerseklet = Callable[[str, int], Optional[float]]  # (cél IATA, hónap) -> °C vagy None


def ertekel(a: Ajanlat, homerseklet: Optional[Homerseklet] = None) -> Optional[Ertekelt]:
    """Hiányzó ár, óra nélküli ajánlat (`van_ora` hamis) vagy nulla hasznos óra: None (nem becslés, nem rangsorolható)."""
    if not a.van_ora:
        return None
    ora = hasznos_ora(a.oe, a.vi)
    if a.ar is None or ora <= 0:
        return None
    fok = homerseklet(a.cel, int(a.oi[5:7])) if homerseklet else None
    return Ertekelt(a, ora, a.ar / ora, fok)


EGESZ_NAP_ORA = 14.0  # 8 és 22 óra között


def ertekel_minimummal(a: Ajanlat, homerseklet: Optional[Homerseklet] = None) -> Optional[Ertekelt]:
    """Mint az `ertekel`, de óra nélküli ajánlatnál a GARANTÁLT minimummal számol: az érkezés és a hazaút napja közti egész
    napokkal ((éj - 1) x 14 óra). Ez nem becslés: bármikor megy is a gép, ennyi biztosan megvan. Egy éjszakánál nincs ilyen: None."""
    e = ertekel(a, homerseklet)
    if e is not None or a.van_ora or a.ar is None or a.ejszaka < 2:
        return e
    ora = (a.ejszaka - 1) * EGESZ_NAP_ORA
    return Ertekelt(a, ora, a.ar / ora, homerseklet(a.cel, int(a.oi[5:7])) if homerseklet else None, True)


def sorrend(ertekeltek: Sequence[Ertekelt]) -> list[Ertekelt]:
    """Legkisebb Ft / hasznos óra elöl; egyenlőségnél ár, cél, indulás (determinisztikus)."""
    return sorted(ertekeltek, key=lambda e: (e.ft_ora, e.ajanlat.ar, e.ajanlat.cel, e.ajanlat.oi))


def _hetvegi(e: Ertekelt) -> bool:
    a = e.ajanlat
    return (a.ejszaka <= HETVEGE_MAX_EJ and _dt(a.oi).weekday() in (4, 5) and _dt(a.vi).weekday() in (6, 0))


def _hosszabb(e: Ertekelt) -> bool:
    return e.ajanlat.ejszaka >= HOSSZABB_MIN_EJ


def _meleg(e: Ertekelt) -> bool:
    return e.fok is not None and e.fok >= MELEG_FOK


CSOPORTOK = (("hetvege", _hetvegi), ("hosszabb", _hosszabb), ("meleg", _meleg))


def jelolt(ajanlatok: Sequence[Ajanlat], ma: date, homerseklet: Optional[Homerseklet] = None) -> list[Ertekelt]:
    """Az indulás 14-84 napon belüli, legalább 14 hasznos órás, rangsorolható utak, Ft / hasznos óra szerint. Óra nélküli
    ajánlat (pl. a Wizz Air a Google-adatból) a garantált minimummal számít, így nem előzi meg jogtalanul a pontosat."""
    ki = []
    for a in ajanlatok:
        nap = (date.fromisoformat(a.oi[:10]) - ma).days
        if not KEZD_NAP <= nap <= VEG_NAP:
            continue
        e = ertekel_minimummal(a, homerseklet)
        if e is not None and e.ora >= MIN_ORA:
            ki.append(e)
    return sorrend(ki)


def _lt_kulcs(kod: Optional[str]) -> Optional[str]:
    """A Wizz Air két kódja (W6, W4) ugyanaz a légitársaság az útazonosításhoz."""
    return "W6" if kod in ("W6", "W4") else kod


def egyesit(ajanlatok: Sequence[Ajanlat]) -> list[Ajanlat]:
    """Ugyanaz az út két forrásból (oda-dátum + vissza-dátum + cél + légitársaság) egyszer szerepel. Az egyesített ajánlat
    a pontosabb (órát tartalmazó) forrás menetrendjét viszi, az ár pedig az olcsóbbé (ugyanabban a pénznemben), a saját
    `lekerve` idejével. Ismeretlen légitársaság csak az ugyanilyen ismeretlennel vonható össze. A sorrend a bemeneté
    (az első előfordulás helye)."""
    csoportok: dict[tuple, list[Ajanlat]] = {}
    for a in ajanlatok:
        csoportok.setdefault((a.oi[:10], a.vi[:10], a.cel, _lt_kulcs(a.legitarsasag)), []).append(a)
    ki: list[Ajanlat] = []
    for tagok in csoportok.values():
        pontos = [a for a in tagok if a.van_ora]
        alap = min(pontos or tagok, key=lambda a: (a.ar is None, a.ar if a.ar is not None else 0))
        olcso = min((a for a in tagok if a.ar is not None and a.penznem == alap.penznem),
                    key=lambda a: a.ar, default=None)
        if olcso is not None and (alap.ar is None or olcso.ar < alap.ar):
            alap = replace(alap, ar=olcso.ar, penznem=olcso.penznem, lekerve=olcso.lekerve)
        ki.append(alap)
    return ki


def oranelkuli(ajanlatok: Sequence[Ajanlat], ma: date) -> list[Ajanlat]:
    """Az indulás 14-84 napon belüli, ár nélkül nem hiányos, de óra nélküli ajánlatok: ár szerint növekvően, tájékoztatásul."""
    ki = [a for a in egyesit(ajanlatok) if not a.van_ora and a.ar is not None
          and KEZD_NAP <= (date.fromisoformat(a.oi[:10]) - ma).days <= VEG_NAP]
    return sorted(ki, key=lambda a: (a.ar, a.cel, a.oi))


def heti_harom(ajanlatok: Sequence[Ajanlat], ma: date, homerseklet: Optional[Homerseklet] = None) -> list[Javaslat]:
    """Egy hétvégi, egy hosszabb és egy meleg út, három különböző városba; csoporton belül a legkisebb Ft / hasznos óra.
    Ha egy csoportnak nincs (még nem használt városú) tagja, kimarad. A két forrásból jövő azonos utat előbb `egyesit`."""
    szurt = jelolt(egyesit(ajanlatok), ma, homerseklet)
    hasznalt: set[str] = set()
    ki: list[Javaslat] = []
    for nev, felt in CSOPORTOK:
        e = next((x for x in szurt if felt(x) and x.ajanlat.cel not in hasznalt), None)
        if e is not None:
            hasznalt.add(e.ajanlat.cel)
            ki.append(Javaslat(nev, e))
    return ki
