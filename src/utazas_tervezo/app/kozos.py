"""A szolgáltatás-rétegek közös segédei: hibák, bemenet-ellenőrzés, állandók."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Mapping, Optional

from home_common.fetch import format_ts  # noqa: F401  (a mixinek innen veszik)

BUDAPEST = "Europe/Budapest"
MAX_UT_NAP = 21
_DT = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d$")
_D = re.compile(r"^\d{4}-\d\d-\d\d$")


class Hiba(Exception):
    """Hiba a hívó felé: `status` HTTP-állapot, `uzenet` érthető magyar mondat (személyes adat nélkül)."""
    status = 400

    def __init__(self, uzenet: str, status: Optional[int] = None) -> None:
        super().__init__(uzenet)
        self.uzenet = uzenet
        if status is not None:
            self.status = status


class NincsMeg(Hiba):
    status = 404


def repter(v: Optional[Mapping], cel: str) -> str:
    """A város első használható repülőtere (ahol nincs saját, ott a legközelebbi a táblából)."""
    return ((v or {}).get("repterek") or [cel])[0]


def _hhmm(perc: int) -> str:
    return f"{perc // 60:02d}:{perc % 60:02d}"


def _perc(ido: str) -> int:
    return int(ido[11:13]) * 60 + int(ido[14:16])


def _hh_perc(szoveg: Any) -> Optional[int]:
    if isinstance(szoveg, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", szoveg):
        return int(szoveg[:2]) * 60 + int(szoveg[3:5])
    return None


def _datum(szoveg: Any) -> Optional[date]:
    if isinstance(szoveg, str) and _D.match(szoveg):
        try:
            return date.fromisoformat(szoveg)
        except ValueError:
            return None
    return None


def _datumido(szoveg: Any) -> Optional[datetime]:
    if isinstance(szoveg, str) and _DT.match(szoveg):
        try:
            return datetime.fromisoformat(szoveg)
        except ValueError:
            return None
    return None


def _https(url: Any) -> Optional[str]:
    return url if isinstance(url, str) and url.startswith("https://") and len(url) <= 500 and url.isascii() \
        and not any(c.isspace() for c in url) else None


def _telefon(x: str) -> Optional[str]:
    """Az első telefonszám, hívható alakban; más: None."""
    t = (x or "").split(";")[0].split(",")[0].strip()
    return t if re.fullmatch(r"\+?[0-9 ()/.-]{6,25}", t) else None


def _szoveg(x: Any, max_hossz: int, mezo: str, kotelezo: bool = False) -> Optional[str]:
    if x is None or x == "":
        if kotelezo:
            raise Hiba(f"A(z) {mezo} megadása kötelező.")
        return None
    if not isinstance(x, str):
        raise Hiba(f"A(z) {mezo} szöveg legyen.")
    x = " ".join(x.split())
    if not x and kotelezo:
        raise Hiba(f"A(z) {mezo} megadása kötelező.")
    if len(x) > max_hossz:
        raise Hiba(f"A(z) {mezo} legfeljebb {max_hossz} karakter lehet.")
    return x or None


def _egesz(x: Any, mezo: str, lo: int, hi: int) -> int:
    if isinstance(x, str) and re.fullmatch(r"\s*\d[\d\s.]*(Ft)?\s*", x, re.IGNORECASE):
        x = int(re.sub(r"[\s.]|Ft", "", x, flags=re.IGNORECASE))
    if isinstance(x, bool) or not isinstance(x, int) or not lo <= x <= hi:
        raise Hiba(f"A(z) {mezo} számmal legyen megadva ({lo}–{hi}).")
    return x


def _perc_hhmm(s: str) -> int:
    return int(s[:2]) * 60 + int(s[3:5])
