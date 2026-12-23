"""Nyitvatartás-értelmező: az OSM `opening_hours` gyakori részhalmaza és az egyértelmű angol Wikivoyage-szöveg.

Alapelv: amit nem ért biztosan, az ISMERETLEN; soha nem talál ki nyitvatartást.

Értelmezett (OSM):
  - `24/7`, `off`/`closed` egyedül;
  - szabályok `;`-vel elválasztva, a későbbi szabály felülírja a korábbit az általa érintett napokra (OSM-szemantika);
  - napok és naptartományok (`Mo-Fr`, `We, Fr-Mo` átfordulóval), napválasztó nélkül minden nap;
  - több idősáv (`10:00-12:00,14:00-18:00`), `off`/`closed` szabály;
  - hónap- és hónaptartomány-előtag, `:` utótaggal vagy anélkül (`May-Sep Mo-Su ...`, `Apr-Sep: ...; Oct-Mar: off`);
  - `,` utáni új napválasztó = kiegészítő szabály (`Mo-Fr 10:00-12:00, Sa 10:00-14:00`);
  - éjfélen átnyúló sáv (`Fr 22:00-02:00`): a következő nap 0-tól a végéig is nyitva.
  - ünnepnap (`PH`) szabály: nem kiértékeljük (a lengyel ünnepnapokat nem ismerjük), de az eredményen `unnep_szabaly=True`.
Minden más (naplemente, hét-, évszám, `[1]`, `+`, hónap+nap dátum, megjegyzés, 24 óra feletti idő) -> ismeretlen.

Wikivoyage szabad szöveg (`hours=`): csak az egyértelmű angol forma (`Tue 10:00-13:00, Wed Fri Sat 10:00-16:00, Mon closed`)
alakul át; minden más ismeretlen, az eredeti szöveg megmarad a hívónál.

A percek a nap percei (0-1440). Eredmény: `Nyitva(allapot, savok, ...)`, ahol az állapot `nyitva` | `zarva` | `ismeretlen`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

NYITVA, ZARVA, ISMERETLEN = "nyitva", "zarva", "ismeretlen"

NAPOK = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
HONAPOK = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_NAP_RE = "(?:Mo|Tu|We|Th|Fr|Sa|Su)"
_HO_RE = "(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
_IDO = r"\d{1,2}:\d{2}"
_HONAP_ELOTAG = re.compile(rf"^({_HO_RE}(?:-{_HO_RE})?(?:\s*,\s*{_HO_RE}(?:-{_HO_RE})?)*)(?![A-Za-z0-9])\s*:?\s*")
_NAP_ELEM = rf"(?:{_NAP_RE}(?:-{_NAP_RE})?|PH)"
_NAP_LISTA = re.compile(rf"^({_NAP_ELEM}(?:\s*,\s*{_NAP_ELEM})*)(?![A-Za-z0-9])\s*")
_SAV = re.compile(rf"({_IDO})-({_IDO})")
_SAV_LISTA = re.compile(rf"^{_IDO}-{_IDO}(?:\s*,\s*{_IDO}-{_IDO})*")
_KIEGESZITO = re.compile(rf"^\s*,\s*(?={_NAP_ELEM}(?![A-Za-z0-9]))")


@dataclass(frozen=True)
class Nyitva:
    """Egy napra kiértékelt nyitvatartás. `savok`: (nyit, zár) percben, rendezve; `unnep_szabaly`: a szövegben van PH szabály
    (nem értékeltük ki); `ok`: ismeretlen esetén a miért."""

    allapot: str
    savok: tuple = ()
    unnep_szabaly: bool = False
    ok: str = ""

    @property
    def ismeretlen(self) -> bool:
        return self.allapot == ISMERETLEN

    def leghosszabb(self) -> Optional[tuple]:
        return max(self.savok, key=lambda s: (s[1] - s[0], -s[0])) if self.savok else None


@dataclass(frozen=True)
class _Szabaly:
    honapok: Optional[frozenset]  # 1-12 | None (minden hónap)
    napok: Optional[frozenset]  # 0-6 | None (minden nap)
    savok: tuple  # (nyit, zár) percben; a zár <= nyit éjfélen átnyúlót jelent
    kiegeszito: bool = False


class Ertelmezes:
    """Egy `opening_hours` szöveg értelmezése. `ok` nem üres: ismeretlen az egész."""

    def __init__(self, szabalyok: tuple, unnep: bool, ok: str = "") -> None:
        self.szabalyok, self.unnep, self.ok = szabalyok, unnep, ok

    @property
    def ismert(self) -> bool:
        return not self.ok


def _perc(szoveg: str) -> Optional[int]:
    ora, perc = (int(x) for x in szoveg.split(":"))
    if perc > 59 or ora > 24 or (ora == 24 and perc):
        return None
    return ora * 60 + perc


def _honap_halmaz(szoveg: str) -> frozenset:
    out: set = set()
    for elem in re.split(r"\s*,\s*", szoveg):
        if "-" in elem:
            a, b = (HONAPOK.index(x) + 1 for x in elem.split("-"))
            ho = a
            while True:
                out.add(ho)
                if ho == b:
                    break
                ho = ho % 12 + 1
        else:
            out.add(HONAPOK.index(elem) + 1)
    return frozenset(out)


def _nap_halmaz(szoveg: str) -> tuple:
    """(napok, volt_PH)"""
    out: set = set()
    ph = False
    for elem in re.split(r"\s*,\s*", szoveg):
        if elem == "PH":
            ph = True
        elif "-" in elem:
            a, b = (NAPOK.index(x) for x in elem.split("-"))
            n = a
            while True:
                out.add(n)
                if n == b:
                    break
                n = (n + 1) % 7
        else:
            out.add(NAPOK.index(elem))
    return frozenset(out), ph


def _szabaly_ertelmez(szoveg: str, kiegeszito: bool, unnep: list) -> list:
    """Egy szabály (esetleg kiegészítő szabályokkal) -> [_Szabaly]; ValueError, ha nem érti."""
    s = szoveg.strip()
    if not s:
        raise ValueError("üres szabály")
    honapok = None
    m = _HONAP_ELOTAG.match(s)
    if m:
        honapok = _honap_halmaz(m.group(1))
        s = s[m.end():]
    napok, ph = None, False
    m = _NAP_LISTA.match(s)
    if m:
        napok, ph = _nap_halmaz(m.group(1))
        s = s[m.end():]
    if ph:
        unnep.append(True)
    if s in ("off", "closed"):
        savok: tuple = ()
        s = ""
    elif _SAV_LISTA.match(s):
        m = _SAV_LISTA.match(s)
        lista = []
        for a, b in _SAV.findall(m.group(0)):
            pa, pb = _perc(a), _perc(b)
            if pa is None or pb is None or pa >= 24 * 60:
                raise ValueError("érvénytelen idő")
            if pa == pb:
                raise ValueError("nulla hosszú sáv")
            lista.append((pa, pb))
        savok = tuple(lista)
        s = s[m.end():]
    else:
        raise ValueError(f"nem értett rész: {s[:20]}")
    out: list = []
    if not (ph and napok is not None and not napok):  # csak PH a napválasztó: nem kiértékelhető
        out.append(_Szabaly(honapok, napok, savok, kiegeszito))
    m = _KIEGESZITO.match(s)
    if m:
        out.extend(_szabaly_ertelmez(s[m.end():], True, unnep))
    elif s.strip():
        raise ValueError(f"nem értett maradék: {s.strip()[:20]}")
    return out


def ertelmez(szoveg: Optional[str]) -> Ertelmezes:
    """OSM `opening_hours` szöveg értelmezése; nem értett vagy üres: ismeretlen (`ok`)."""
    if szoveg is None or not str(szoveg).strip():
        return Ertelmezes((), False, "nincs adat")
    s = str(szoveg).strip()
    if s == "24/7":
        return Ertelmezes((_Szabaly(None, None, ((0, 1440),)),), False)
    if re.search(r'["\[\]+]|sunrise|sunset|dawn|dusk|week|easter|SH\b|\|\||\bopen\b|\bunknown\b', s):
        return Ertelmezes((), "PH" in s, "nem támogatott szerkezet")
    unnep: list = []
    szabalyok: list = []
    try:
        for resz in s.split(";"):
            if not resz.strip():
                continue
            szabalyok.extend(_szabaly_ertelmez(resz, False, unnep))
    except ValueError as hiba:
        return Ertelmezes((), "PH" in s, str(hiba))
    if not szabalyok and not unnep:
        return Ertelmezes((), False, "nincs kiértékelhető szabály")
    return Ertelmezes(tuple(szabalyok), bool(unnep))


def _savok_napra(e: Ertelmezes, nap: date) -> list:
    """A nap saját szabályai szerinti sávok (a 24 órán túlnyúló vége még nincs levágva)."""
    savok: list = []
    for sz in e.szabalyok:
        if sz.honapok is not None and nap.month not in sz.honapok:
            continue
        if sz.napok is not None and nap.weekday() not in sz.napok:
            continue
        savok = savok + list(sz.savok) if sz.kiegeszito else list(sz.savok)
    return savok


def _egyesit(savok: list) -> tuple:
    out: list = []
    for a, b in sorted(savok):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return tuple(out)


def nap_nyitva(e: Ertelmezes, nap: date) -> Nyitva:
    """Egy dátum nyitvatartása: aznapi sávok | zárva | ismeretlen. Az éjfélen átnyúló sáv a következő napra is átnyúlik."""
    if not e.ismert:
        return Nyitva(ISMERETLEN, (), e.unnep, e.ok)
    aznap = []
    for a, b in _savok_napra(e, nap):
        aznap.append((a, b if b > a else 1440))
    for a, b in _savok_napra(e, nap - timedelta(days=1)):
        if b < a:  # tegnapi éjfélen átnyúló sáv: ma 0-tól a végéig
            aznap.append((0, b))
    savok = _egyesit([(a, b) for a, b in aznap if b > a])
    return Nyitva(NYITVA if savok else ZARVA, savok, e.unnep)


def opening_hours(szoveg: Optional[str], nap: date) -> Nyitva:
    return nap_nyitva(ertelmez(szoveg), nap)


# ---------------------------------------------------------------------------
# Wikivoyage szabad szöveg -> OSM forma, csak ha egyértelmű
# ---------------------------------------------------------------------------
_ANGOL_NAP = {"mon": "Mo", "tue": "Tu", "wed": "We", "thu": "Th", "fri": "Fr", "sat": "Sa", "sun": "Su"}
_ANGOL_NAP_RE = r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)"
_ANGOL_SZEGMENS = re.compile(
    rf"^(?P<napok>{_ANGOL_NAP_RE}(?:-{_ANGOL_NAP_RE})?(?:\s+{_ANGOL_NAP_RE}(?:-{_ANGOL_NAP_RE})?)*)\s+"
    rf"(?P<mit>closed|{_IDO}-{_IDO}(?:\s*&\s*{_IDO}-{_IDO})*)$")


def angol_szovegbol_osm(szoveg: Optional[str]) -> Optional[str]:
    """Egyértelmű angol nyitvatartás-szöveg OSM szintaxisra, különben None (= ismeretlen).
    Csak `Napok HH:MM-HH:MM` vagy `Napok closed` szegmensek, vesszővel vagy pontosvesszővel elválasztva."""
    if not szoveg or not szoveg.strip():
        return None
    out: list = []
    for seg in re.split(r"\s*[,;]\s*", szoveg.strip()):
        m = _ANGOL_SZEGMENS.match(seg.strip())
        if not m:
            return None
        napok = ",".join("-".join(_ANGOL_NAP[x.lower()] for x in elem.split("-")) for elem in m.group("napok").split())
        mit = "off" if m.group("mit") == "closed" else m.group("mit").replace("&", ",").replace(" ", "")
        out.append(f"{napok} {mit}")
    return "; ".join(out)
