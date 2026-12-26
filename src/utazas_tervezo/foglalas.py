"""Foglalás-visszaigazolás beolvasása szövegből (repülő, vonat, szállás). Sima minták, hálózat nélkül.

Amit nem talál meg biztosan, az hiányzik (None): nincs becslés és nincs átváltás (idegen pénznemű ár nem lesz forint).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Mapping, Optional

HONAPOK = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "maj": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "szep": 9, "oct": 10,
           "okt": 10, "nov": 11, "dec": 12}
_HO = "(" + "|".join(sorted(HONAPOK, key=len, reverse=True)) + ")[a-z]*\\.?"
DATUM = re.compile(rf"\b(?:(20\d\d)[-./] ?(\d\d?)[-./] ?(\d\d?)"                 # 2027-03-01, 2027. 03. 01
                   rf"|(20\d\d)\.? ?{_HO} ?(\d\d?)\b"                            # 2027. marcius 1
                   rf"|(\d\d?)(?:st|nd|rd|th)?[ -]{_HO}[ ,-]+(20\d\d|\d\d\b)"   # 1 Mar 2027, 01 Mar 27
                   rf"|{_HO} (\d\d?)(?:st|nd|rd|th)?,? (20\d\d)"                 # March 1, 2027
                   rf"|(\d\d?)[/.](\d\d?)[/.](20\d\d))", re.I)                   # 01/03/2027 (nap elöl)
IDO = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")
JARAT = re.compile(r"\b(FR|W6|W4|W9|LH|OS|KL|AF|BA|LX|U2|EJU|EZY|VY|LO|AY|SK|TK|KM)\s?(\d{2,4})\b")
REPTER = re.compile(r"(?<![A-Za-z])\(?([A-Z]{3})\)?(?![A-Za-z])")
SZALLAS_JEL = re.compile(r"check[- ]?in|bejelentkez[eé]s|check[- ]?out|kijelentkez[eé]s", re.I)
VONAT_JEL = re.compile(r"\b(vonat|train|railjet|eurocity|intercity|flixbus|regiojet|ice \d|ec \d|rj \d)\b", re.I)


def egyszeru(s: str) -> str:
    """Ékezet nélküli, kisbetűs alak (ugyanolyan hosszú, hogy a találat helye megmaradjon)."""
    return "".join(unicodedata.normalize("NFD", c)[0] for c in s).lower()


def datumok(szoveg: str) -> list[tuple[int, str]]:
    """(hely, ISO-dátum) sorban."""
    ki = []
    for m in DATUM.finditer(egyszeru(szoveg)):
        g = m.groups()
        try:
            if g[0]:
                e, h, n = int(g[0]), int(g[1]), int(g[2])
            elif g[3]:
                e, h, n = int(g[3]), HONAPOK[g[4]], int(g[5])
            elif g[6]:
                e, h, n = int(g[8]), HONAPOK[g[7]], int(g[6])
            elif g[9]:
                e, h, n = int(g[11]), HONAPOK[g[9]], int(g[10])
            else:
                e, h, n = int(g[14]), int(g[13]), int(g[12])
            ki.append((m.start(), date(e + 2000 if e < 100 else e, h, n).isoformat()))
        except (ValueError, KeyError):
            continue
    return ki


def varos_keres(szoveg: str, varosok: Mapping[str, dict]) -> list[tuple[int, str]]:
    """A szövegben említett ismert városok: (hely, kód); a magyar és az angol név is számít."""
    s = egyszeru(szoveg)
    ki = []
    for kod, v in varosok.items():
        for nev in {v["nev"].split(" (")[0], v["angol"].split(",")[0]}:
            for m in re.finditer(rf"(?<![a-z]){re.escape(egyszeru(nev))}(?![a-z])", s):
                ki.append((m.start(), kod))
    return sorted(set(ki))


def ar_keres(szoveg: str) -> tuple[Optional[int], Optional[str]]:
    """A végösszeg: (forint, None), idegen pénznemnél (None, „43,20 EUR”), ha nincs: (None, None)."""
    penz = r"(HUF|Ft|EUR|€|GBP|£|CZK|PLN|RON|CHF|USD|\$)"
    m = re.search(rf"(?:total(?: price| paid| amount)?|fizetend[őo]|v[ée]g[öo]sszeg|teljes [áa]r|[öo]sszesen|amount paid)\s*(?:\([^)]*\))?\s*:?\s*"
                  rf"(?:{penz}\s*)?(\d[\d  .,]*)\s*(?:{penz})?", szoveg, re.I)
    if not m or not (m.group(1) or m.group(3)):
        return None, None
    p = (m.group(1) or m.group(3)).upper()
    szam = m.group(2).strip(" .,")
    if p in ("HUF", "FT"):
        egesz = re.sub(r"[,.]\d{2}$", "", szam)
        return int(re.sub(r"\D", "", egesz)), None
    return None, f"{szam} {p}"


def _kod(szoveg: str, minta: str) -> Optional[str]:
    m = re.search(rf"(?:{minta})\s*(?:is)?\s*[:#]?\s*\n?\s*([A-Z0-9][A-Z0-9.\-]{{3,19}})", szoveg, re.I)
    return m.group(1).strip(".-") if m and any(c.isdigit() or c.isupper() for c in m.group(1)) else None


def jaratok(szoveg: str, ismert_repterek: "set[str]") -> list[dict]:
    """Repülő-lábak: járatszám körüli dátum, két repülőtér-kód és két időpont."""
    talalat = list(JARAT.finditer(szoveg))
    dat = datumok(szoveg)
    ki = []
    for i, m in enumerate(talalat):
        veg = talalat[i + 1].start() if i + 1 < len(talalat) else min(len(szoveg), m.end() + 600)
        szakasz = szoveg[m.end():veg]
        kodok = [x.group(1) for x in REPTER.finditer(szakasz) if x.group(1) in ismert_repterek]
        idok = [f"{int(a):02d}:{b}" for a, b in IDO.findall(szakasz)]
        nap = next((d for h, d in dat if m.end() <= h < veg), None) or next((d for h, d in reversed(dat) if h < m.start()), None)
        if len(kodok) < 2 or nap is None:  # a kódok és a dátum a járatszám előtt is állhatnak
            elott = szoveg[(talalat[i - 1].end() if i else 0):m.start()]
            kodok = kodok if len(kodok) >= 2 else [x.group(1) for x in REPTER.finditer(elott) if x.group(1) in ismert_repterek][-2:]
            idok = idok or [f"{int(a):02d}:{b}" for a, b in IDO.findall(elott)][-2:]
        if len(kodok) < 2 or nap is None:
            continue
        lab = {"jarat": m.group(1) + m.group(2), "honnan": kodok[0], "hova": kodok[1], "nap": nap,
               "oi": f"{nap}T{idok[0]}" if idok else None, "oe": f"{nap}T{idok[1]}" if len(idok) > 1 else None}
        if not any((x["jarat"], x["nap"]) == (lab["jarat"], lab["nap"]) for x in ki):
            ki.append(lab)
    return sorted(ki, key=lambda x: (x["nap"], x["oi"] or ""))


def vonatok(szoveg: str, varosok: Mapping[str, dict]) -> list[dict]:
    """Vonat- vagy buszjegy: soronként „Honnan → Hová” (vagy From/To), a közelében dátum és időpontok."""
    if not VONAT_JEL.search(szoveg):
        return []
    sorok = szoveg.split("\n")
    dat_elotte: Optional[str] = None
    ki = []
    for i, sor in enumerate(sorok):
        d = datumok(sor)
        dat_elotte = d[0][1] if d else dat_elotte
        hely = varos_keres(sor, varosok)
        if not (len(hely) >= 2 and re.search(r"→|->|–|—| - | to ", sor)):
            continue
        kornyek = "\n".join(sorok[i:i + 3])
        nap = dat_elotte or next((x for _, x in datumok(kornyek)), None)
        if nap is None:
            continue
        idok = [f"{int(a):02d}:{b}" for a, b in IDO.findall(kornyek)]
        ki.append({"honnan": hely[0][1], "hova": hely[-1][1], "nap": nap, "oi": f"{nap}T{idok[0]}" if idok else None,
                   "oe": f"{nap}T{idok[1]}" if len(idok) > 1 else None})
    return ki


def szallasok(szoveg: str, varosok: Mapping[str, dict]) -> list[dict]:
    """Szállás: check-in és check-out dátum, név, cím, végösszeg, foglalási szám, nyitókód."""
    if not SZALLAS_JEL.search(szoveg):
        return []
    dat = datumok(szoveg)

    def utan(minta: str) -> Optional[str]:
        m = re.search(minta, szoveg, re.I)
        return next((d for h, d in dat if m.end() <= h < m.end() + 120), None) if m else None

    tol = utan(r"check[- ]?in|bejelentkez[eé]s")
    ig = utan(r"check[- ]?out|kijelentkez[eé]s")
    if not tol or not ig or ig <= tol:
        return []
    nev = re.search(r"(?:your booking (?:at|is confirmed at)|booking confirmation for|reservation at|foglal[áa]sa? (?:itt|a k[öo]vetkez[őo] sz[áa]ll[áa]son)|"
                    r"sz[áa]ll[áa]s(?: neve)?|property|you'?re staying at|accommodation)\s*:?[ \t]*([^\n]{3,100})", szoveg, re.I)
    cim = re.search(r"(?:^|\n)[ \t]*(?:address|c[íi]m|location|getting there)\s*:?[ \t]*\n?[ \t]*([^\n]{5,160})", szoveg, re.I)
    ar, idegen = ar_keres(szoveg)
    hol = varos_keres((cim.group(1) if cim else "") + "\n" + szoveg, varosok)
    return [{"nev": nev.group(1).strip(" .!") if nev else None, "cim": cim.group(1).strip() if cim else None, "tol": tol, "ig": ig,
             "cel": next((k for _, k in hol if k != "BUD"), None), "ar": ar, "ar_idegen": idegen,
             "kod": _kod(szoveg, r"confirmation (?:number|code)|reservation code|booking (?:number|reference)|foglal[áa]si (?:sz[áa]m|k[óo]d)|visszaigazol[áa]si sz[áa]m"),
             "ajtokod": _kod(szoveg, r"door code|entry code|key ?box code|lockbox code|pin code|ajt[óo]k[óo]d|kapuk[óo]d|kulcssz[ée]f k[óo]dja?")}]


def olvas(szoveg: str, varosok: Mapping[str, dict]) -> dict:
    """{repulok, vonatok, szallasok, foglalasszam, ar, ar_idegen}: amit a szövegben talált."""
    repterek = set(varosok) | {r for v in varosok.values() for r in v.get("repterek", ())} | {"BUD"}
    rep = jaratok(szoveg, repterek)
    szall = szallasok(szoveg, varosok)
    ar, idegen = ar_keres(szoveg) if rep or not szall else (None, None)
    return {"repulok": rep, "vonatok": [] if rep else vonatok(szoveg, varosok), "szallasok": szall,
            "foglalasszam": _kod(szoveg, r"booking reference|reservation (?:number|code)|confirmation code|foglal[áa]si (?:sz[áa]m|k[óo]d)|PNR") if rep or not szall else None,
            "ar": ar, "ar_idegen": idegen}
