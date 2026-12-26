"""Eszköz-azonosítás a Wanderben (közös `home_common.azonosito`): a Haven ad jegyet, a Wander saját sütit.

Beállítás: `ESZKOZ_KULCS` (nélküle senki nincs azonosítva), `UTAZAS_HAVEN_BELSO` (a visszavont eszközök listája innen),
`UTAZAS_HAVEN_URL` / `_TAVOLI` (ahová a telefon megy). Az utak azonosítás nélkül is látszanak; a foglalási szám,
a cím és a nyitókód csak a háztartás azonosított eszközén."""

from __future__ import annotations

import urllib.request
from pathlib import Path
from typing import Mapping, Optional
from urllib.parse import quote, urlsplit

from home_common.azonosito import Azonositas, biztonsagos_vissza

BELSO_ENV = "UTAZAS_HAVEN_BELSO"
IDOKORLAT = 2  # mp


def azonositas(env: Mapping[str, str], adatk: Path) -> Azonositas:
    belso = (env.get(BELSO_ENV) or "").strip().rstrip("/")
    lekero = None
    if belso.startswith(("http://", "https://")):
        def lekero() -> bytes:
            with urllib.request.urlopen(belso + "/api/eszkoz/visszavont", timeout=IDOKORLAT) as r:
                return r.read(100_000)
    return Azonositas("wander", kulcs=env.get("ESZKOZ_KULCS") or "", lekero=lekero, visszavont_fajl=adatk / "eszkoz-visszavont.json")


def indito_cim(env: Mapping[str, str], host: str, vissza: str) -> Optional[str]:
    """A Haven azonosító oldala: a távoli címről érkezőnek a távoli Haven."""
    otthon = (env.get("UTAZAS_HAVEN_URL") or "").strip().rstrip("/")
    tavol = (env.get("UTAZAS_HAVEN_URL_TAVOLI") or "").strip().rstrip("/")
    alap = tavol if tavol and urlsplit(tavol).hostname == (host or "").rsplit(":", 1)[0] else otthon
    if not alap.startswith(("http://", "https://")):
        return None
    return f"{alap}/azonosit?app=wander&vissza={quote(biztonsagos_vissza(vissza), safe='')}"
