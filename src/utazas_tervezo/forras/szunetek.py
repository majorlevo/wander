"""Európai iskolai szünetek az OpenHolidays API-ból (adatlicenc: ODbL, a forrás megjelölése kötelező).

Csak kézi frissítéskor fut (`szunetek-frissit`); az app a csomagban tárolt `szunetek.json`-t olvassa, internet nélkül.
Ha bármelyik ország lekérése hibás, üres vagy feltűnően szegényebb a meglévőnél, semmit nem ír felül.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from home_common.fetch import FetchError, Fetcher, Source

from .. import __version__

FORRAS_ID = "openholidays"
ALAP_URL = "https://openholidaysapi.org"
FAJL = Path(__file__).resolve().parents[1] / "szunetek.json"
ORSZAGOK = ("DE", "AT", "FR", "NL", "BE", "CH", "CZ", "SK", "LU", "PT", "PL")
NINCS_ADAT = ("IT", "ES", "HR", "SI", "HU")  # 2027-re a forrásban nincs iskolai szünet
CSOPORTOS = ("NL", "BE")  # itt a szünet-régió a `groups` mező, a `subdivisions` csak településlista
TENGERENTULI = {"FR-RU", "FR-GP", "FR-MQ", "FR-GF", "FR-YT", "FR-MA", "FR-PM", "FR-NC", "FR-PF", "FR-WF", "FR-BL", "FR-MF"}
# Ha a forrás a nyári szünetnek csak a kezdőnapját adja meg, eddig biztosan tart (óvatos alsó becslés).
NYAR_LEGALABB = (8, 22)


class SzunetHiba(Exception):
    """A letöltött adat nem használható; a meglévő fájl marad."""


def _regiok(orszag: str, x: Mapping) -> list[str]:
    if orszag in CSOPORTOS:
        return [g["code"] for g in x.get("groups") or []]
    return ["-".join(s["code"].split("-")[:2]) if orszag != "CZ" else s["code"] for s in x.get("subdivisions") or []]


def _hasznalhato(orszag: str, x: Mapping) -> bool:
    if "Exception" in (x.get("tags") or []):  # pl. néhány szigetre külön dátum
        return False
    csoportok = [g["code"] for g in x.get("groups") or []]
    return not (csoportok and all(c.endswith("-BBS") for c in csoportok))  # német szakiskolák: ne számítsanak kétszer


def _intervallum(x: Mapping) -> Optional[tuple[date, date]]:
    tol, ig = date.fromisoformat(x["startDate"]), date.fromisoformat(x["endDate"])
    nev = " ".join(n.get("text", "") for n in x.get("name") or []).lower()
    if x.get("type") == "EndOfLessons" or "start of summer" in nev:
        if tol.month not in (6, 7):
            return None
        return tol, date(tol.year, *NYAR_LEGALABB)
    if x.get("type") != "School":
        return None
    return tol, ig


def osszevon(idok: list[tuple[date, date]]) -> list[tuple[date, date]]:
    ki: list[tuple[date, date]] = []
    for tol, ig in sorted(idok):
        if ki and tol <= ki[-1][1] + timedelta(days=1):
            ki[-1] = (ki[-1][0], max(ki[-1][1], ig))
        else:
            ki.append((tol, ig))
    return ki


def alakit(orszag: str, sorok: Any) -> dict[str, list[list[str]]]:
    """API-sorok -> {régiókód: [[tól, ig], …]}. Az országos sorok minden régióra érvényesek."""
    if not isinstance(sorok, list) or not sorok:
        raise SzunetHiba(f"{orszag}: üres vagy hibás válasz")
    try:
        sorok = [x for x in sorok if _hasznalhato(orszag, x)]
        kodok = sorted({k for x in sorok for k in _regiok(orszag, x)} - TENGERENTULI) or [orszag]
        regiok: dict[str, list] = {k: [] for k in kodok}
        for x in sorok:
            idok = _intervallum(x)
            if idok is None:
                continue
            sajat = _regiok(orszag, x)
            for k in kodok if not sajat else sajat:
                if k in regiok:
                    regiok[k].append(idok)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise SzunetHiba(f"{orszag}: ismeretlen alakú válasz ({type(exc).__name__})") from exc
    ki = {k: [[a.isoformat(), b.isoformat()] for a, b in osszevon(v)] for k, v in regiok.items() if v}
    if not ki:
        raise SzunetHiba(f"{orszag}: nincs benne iskolai szünet")
    return ki


def _db(regiok: Mapping) -> int:
    return sum(len(v) for v in regiok.values())


def frissit(ev: int, ma: date, *, fajl: Path = FAJL, transport: Any = None, fetcher_kw: Optional[Mapping] = None,
            ki: Callable[[str], None] = print) -> dict:
    """Minden országot lekér (kérések között 1 mp), és csak teljes siker után ír (ideiglenes fájl + átnevezés)."""
    kw: dict = dict(fetcher_kw or {})
    if transport is not None:
        kw["transport"] = transport
    fetcher = Fetcher(f"utazas-tervezo/{__version__}", {FORRAS_ID: Source(FORRAS_ID, ALAP_URL)}, **kw)
    try:
        regi = json.loads(fajl.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        regi = {}
    regi_orszagok = regi.get("orszagok", {}) if regi.get("ev") == ev else {}
    orszagok = {}
    for cc in ORSZAGOK:
        try:
            sorok = fetcher.get(f"{ALAP_URL}/SchoolHolidays", FORRAS_ID, {
                "countryIsoCode": cc, "languageIsoCode": "EN", "validFrom": f"{ev}-01-01", "validTo": f"{ev}-12-31"}).json()
        except (FetchError, ValueError) as exc:
            raise SzunetHiba(f"{cc}: a lekérés nem sikerült ({type(exc).__name__})") from exc
        orszagok[cc] = alakit(cc, sorok)
        if _db(orszagok[cc]) < 0.7 * _db(regi_orszagok.get(cc, {})):
            raise SzunetHiba(f"{cc}: a válasz jóval kevesebb adatot ad, mint a meglévő fájl")
        ki(f"{cc}: {len(orszagok[cc])} régió, {_db(orszagok[cc])} időszak")
    adat = {"ev": ev, "lekerve": ma.isoformat(), "forras": "OpenHolidays API (openholidaysapi.org)", "licenc": "ODbL",
            "nincs_adat": list(NINCS_ADAT), "orszagok": orszagok}
    fd, tmp = tempfile.mkstemp(dir=fajl.parent, prefix=fajl.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(adat, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            f.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, fajl)
    except BaseException:
        os.unlink(tmp)  # csak a saját ideiglenes fájlunk
        raise
    return adat
