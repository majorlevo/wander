"""Körút-javaslat: városok + éjszakák + időablak → legfeljebb három változat (sorrend, indulás napja, közlekedés).

Tiszta számítás, hálózat nélkül. Az árat csak a tárolt EGYIRÁNYÚ repülőárakból vesszük (oda-vissza árból sosem osztunk);
a vonat, busz és autó ára ismeretlen. Az ismeretlen ár és menetidő sosem nulla: külön számoljuk és felsoroljuk.
"""

from __future__ import annotations

from datetime import date, timedelta
from itertools import permutations
from typing import Callable, Mapping, Optional, Sequence

REPTERI_RAHAGYAS = 210  # perc: kijutás, biztonsági ellenőrzés, bejutás a célvárosba
ORA_ERTEK = 3000  # Ft: ennyit ér egy megspórolt utazóóra a „legjobb arány” rangsorban
ISMERETLEN_AR_BUNTETES = 25000  # Ft: csak a rangsorhoz, sehol nem jelenik meg árként
ISMERETLEN_PERC = 12 * 60  # perc: csak a rangsorhoz
NEVEK = (("olcso", "Legolcsóbb"), ("rovid", "Legkevesebb utazás"), ("arany", "Legjobb arány"))


def ejszakak(varosok: Sequence[str], osszes: int) -> dict:
    """Az éjszakák egyenlő elosztása (a maradék az első városoké)."""
    alap, maradek = divmod(osszes, len(varosok))
    return {c: alap + (1 if i < maradek else 0) for i, c in enumerate(varosok)}


def _koltseg(x: Mapping, cel: str) -> tuple:
    ar, perc = x["ar"], x["perc"]
    if cel == "olcso":
        return (ar is None, ar or 0, perc is None, perc or 0)
    if cel == "rovid":
        return (perc is None, perc or 0, ar is None, ar or 0)
    return ((ISMERETLEN_AR_BUNTETES if ar is None else ar) + (ISMERETLEN_PERC if perc is None else perc) * ORA_ERTEK // 60,)


def tervez(ejek: Mapping[str, int], tol: date, ig: date, valasztek: Callable[[str, str, date], list]) -> list[dict]:
    """`valasztek(honnan, hova, nap)`: a láb lehetőségei [{mod, ar, perc, oi, oe, lekerve, jarat}] (legalább egy).
    Az ablakba beleférő minden indulási napot és sorrendet végignéz."""
    varosok = list(ejek)
    hossz = sum(ejek.values())
    indulasok = [tol + timedelta(days=i) for i in range(max(0, (ig - tol).days - hossz) + 1)] if (ig - tol).days >= hossz else []
    tar: dict = {}
    legjobb: dict = {}
    for sorrend in permutations(varosok):
        pontok = ("BUD", *sorrend, "BUD")
        for kezdet in indulasok:
            napok = [kezdet]
            for c in sorrend:
                napok.append(napok[-1] + timedelta(days=ejek[c]))
            labak = []
            for a, b, nap in zip(pontok, pontok[1:], napok):
                k = (a, b, nap)
                if k not in tar:
                    tar[k] = valasztek(a, b, nap)
                labak.append(tar[k])
            for cel, _ in NEVEK:
                valasztott = [min(l, key=lambda x: _koltseg(x, cel)) for l in labak]
                ar_hiany = sum(x["ar"] is None for x in valasztott)
                ido_hiany = sum(x["perc"] is None for x in valasztott)
                ar = sum(x["ar"] or 0 for x in valasztott)
                perc = sum(x["perc"] or 0 for x in valasztott)
                if cel == "olcso":
                    pont = (ar_hiany, ar, ido_hiany, perc)
                elif cel == "rovid":
                    pont = (ido_hiany, perc, ar_hiany, ar)
                else:
                    pont = (sum(_koltseg(x, cel)[0] for x in valasztott),)
                if cel not in legjobb or pont < legjobb[cel][0]:
                    legjobb[cel] = (pont, sorrend, kezdet, napok, valasztott)
    ki: list = []
    for cel, nev in NEVEK:
        if cel not in legjobb:
            continue
        _, sorrend, kezdet, napok, valasztott = legjobb[cel]
        kulcs = (sorrend, kezdet, tuple(x["mod"] for x in valasztott))
        van = next((v for v in ki if v["kulcs"] == kulcs), None)
        if van:
            van["cimkek"].append(nev)
            continue
        pontok = ("BUD", *sorrend, "BUD")
        ki.append({"kulcs": kulcs, "cimkek": [nev], "kezdet": kezdet.isoformat(), "veg": napok[-1].isoformat(),
                   "megallok": [{"cel": c, "ej": ejek[c]} for c in sorrend],
                   "szakaszok": [{**x, "honnan": a, "hova": b, "nap": n.isoformat()} for x, a, b, n in zip(valasztott, pontok, pontok[1:], napok)]})
    for v in ki:
        del v["kulcs"]
    return ki
