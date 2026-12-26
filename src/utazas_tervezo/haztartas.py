"""A háztartás tagjai (ki utazik alapból, ki eszik gluténmentesen) a közös fájlból: `UTAZAS_HAZTARTAS`.

A fájlt a közös `home_common.haztartas` olvassa. Ha meg van adva, de hiányzik vagy hibás: mindenkit gluténmentesnek veszünk.
A jelölés csak szigoríthat: `gm: false` senkiről nem veszi le a mentett gluténmentes jelet."""

from __future__ import annotations

from typing import Mapping, Optional

from home_common.haztartas import betolt

ENV = "UTAZAS_HAZTARTAS"


def olvas(env: Mapping[str, str]) -> "tuple[list[dict], bool]":
    """(tagok, hibás). Beállítás nélkül ([], False); beállított, de hiányzó vagy hibás fájlnál ([], True)."""
    ut = (env.get(ENV) or "").strip()
    if not ut:
        return [], False
    h = betolt(ut)
    if h.hibas:
        return [], True
    return [{"nev": " ".join(t.nev.split())[:60], "gm": t.gm} for t in h.tagok], False


def gm_kell(hibas: bool, utasok: "list[Optional[dict]]") -> bool:
    """Kell-e gluténmentes készlet: ha a háztartás-fájl hibás, nincs ismert utas, vagy bárkiről nem tudjuk biztosan, hogy nem."""
    return hibas or not utasok or any(u is None or u.get("gluten") is None or bool(u.get("gluten")) for u in utasok)
