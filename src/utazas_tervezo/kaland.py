"""Kaland: magától összerakott többvárosos repülős lánc a tárolt EGYIRÁNYÚ árakból. Sima keresés, hálózat nélkül.

Szabályok: Budapestről indul és oda ér vissza; 3–5 város, városonként 2–4 éjszaka (állítható); a következő járat az
érkezési reptérről vagy legfeljebb 150 km-re lévő másikról indul (földi átszállás, jelezve); ugyanoda nem megy kétszer;
a sorrend nem lehet érdemben hosszabb a legrövidebbnél (nincs visszafordulás); az összár plafon alatt marad.
"""

from __future__ import annotations

from datetime import date, timedelta
from itertools import permutations
from typing import Callable, Mapping, Optional, Sequence

from .utvonal import tavolsag_km

ATSZALLAS_KM = 150
KERULO_MAX = 1.3  # a kör hossza legfeljebb ennyiszerese ugyanazon városok legrövidebb körének
LEPES_MAX = 300_000  # a keresés felső korlátja
ALAP = {"min_varos": 3, "max_varos": 5, "min_ej": 2, "max_ej": 4, "max_ar": 60000}
# mindig forgó repterek, amelyeket az oda-vissza ajánlatok nem feltétlenül hoznak
FIX_REPTEREK = ("PRG", "EIN", "TLL", "OTP", "BGY", "STN", "BRU", "BER", "RIX", "SOF")
MELLEKMONDAT = ("Külön jegyek: ha egy járat késik vagy törlik, a következőt semmi nem védi; ezért van közöttük mindig "
                "legalább egy éjszaka.")


def repterek(ajanlatok: Sequence) -> list[str]:
    """A forgatott repterek: a Budapestről ismert célok (legolcsóbb elöl) és néhány rögzített csomópont."""
    ar: dict = {}
    for a in ajanlatok:
        if a.ar is not None and (a.cel not in ar or a.ar < ar[a.cel]):
            ar[a.cel] = a.ar
    return list(dict.fromkeys([*FIX_REPTEREK, *sorted(ar, key=lambda c: (ar[c], c))]))


def keres(sorok: Sequence[Mapping], pont: Callable[[str], Optional[tuple]], tol: date, *, beallitas: Optional[Mapping] = None) -> list[dict]:
    """`sorok`: egyirányú árak; `pont(reptér)`: (lat, lon) vagy None (ismeretlen reptér: kimarad). `tol`: legkorábbi indulás.
    Visszaad: láncok [{labak: [sor], varosok: [reptér-kód], ejek: [éj], atszallas: [honnan-reptér vagy None], ar}]."""
    b = {**ALAP, **(beallitas or {})}
    koord: dict = {}

    def p(kod: str) -> Optional[tuple]:
        if kod not in koord:
            koord[kod] = pont(kod)
        return koord[kod]

    jok = [s for s in sorok if s["ar"] is not None and s["nap"] >= tol.isoformat() and p(s["honnan"]) and p(s["hova"])]
    indul: dict = {}
    for s in jok:
        indul.setdefault((s["honnan"], s["nap"]), []).append(s)
    honnanok = sorted({s["honnan"] for s in jok})
    kozeli = {a: [h for h in honnanok if tavolsag_km(p(a), p(h)) <= ATSZALLAS_KM] for a in {s["hova"] for s in jok}}
    olcso_haza = min((s["ar"] for s in jok if s["hova"] == "BUD"), default=None)
    if olcso_haza is None or p("BUD") is None:
        return []
    ki: dict = {}
    lepes = 0

    def tul_kozel(kod: str, eddig: Sequence[str]) -> bool:
        return any(tavolsag_km(p(kod), p(x)) <= ATSZALLAS_KM for x in ("BUD", *eddig))

    def rovid_kor(varosok: Sequence[str]) -> bool:
        hossz = lambda sor: sum(tavolsag_km(p(x), p(y)) for x, y in zip(("BUD", *sor), (*sor, "BUD")))  # noqa: E731
        return hossz(varosok) <= KERULO_MAX * min(hossz(s) for s in permutations(varosok))

    def lep(labak: list, varosok: list, ejek: list, atsz: list, ar: int) -> None:
        nonlocal lepes
        itt, erkezes = varosok[-1], date.fromisoformat(labak[-1]["nap"])
        for ej in range(b["min_ej"], b["max_ej"] + 1):
            nap = (erkezes + timedelta(days=ej)).isoformat()
            for repter in kozeli.get(itt, ()):
                for s in indul.get((repter, nap), ()):
                    lepes += 1
                    if lepes > LEPES_MAX:
                        return
                    uj_ar = ar + s["ar"]
                    mas = repter if repter != itt else None
                    if s["hova"] == "BUD":
                        if len(varosok) >= b["min_varos"] and uj_ar <= b["max_ar"] and rovid_kor(varosok):
                            kulcs = ">".join(varosok)
                            if kulcs not in ki or uj_ar < ki[kulcs]["ar"]:
                                ki[kulcs] = {"kulcs": kulcs, "labak": [*labak, s], "varosok": list(varosok), "ejek": [*ejek, ej],
                                             "atszallas": [*atsz, mas], "ar": uj_ar}
                    elif len(varosok) < b["max_varos"] and uj_ar + olcso_haza <= b["max_ar"] and not tul_kozel(s["hova"], varosok):
                        lep([*labak, s], [*varosok, s["hova"]], [*ejek, ej], [*atsz, mas], uj_ar)

    for s in sorted((s for s in jok if s["honnan"] == "BUD" and s["hova"] != "BUD"), key=lambda s: s["ar"]):
        if s["ar"] + olcso_haza <= b["max_ar"] and not tul_kozel(s["hova"], []):
            lep([s], [s["hova"]], [], [None], s["ar"])
    return list(ki.values())


def pontoz(lanc: Mapping, *, orszag: Callable[[str], Optional[str]], fok: Callable[[str, int], Optional[float]],
           jart: "set[str]") -> float:
    """Kisebb a jobb: ár éjszakánként; több ország és melegebb idő javít, a már látott város hátrébb sorol."""
    ejek = sum(lanc["ejek"])
    pont = lanc["ar"] / ejek
    pont -= 300 * len({orszag(c) for c in lanc["varosok"]})
    fokok = [f for c, s in zip(lanc["varosok"], lanc["labak"]) if (f := fok(c, int(s["nap"][5:7]))) is not None]
    if fokok:
        pont -= 40 * sum(fokok) / len(fokok)
    pont *= 1 + 0.5 * sum(c in jart for c in lanc["varosok"])
    return pont
