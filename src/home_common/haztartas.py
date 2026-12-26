"""Háztartás: ki lakik itt és ki gluténmentes (Wander, Bite). Csak standard könyvtár.

~/.local/share/haztartas/haztartas.json:
    {"v":1,"tagok":[{"id":"tag1","nev":"Egy","gm":false},{"id":"tag2","nev":"Kettő","gm":true}]}

Glutén: hiányzó vagy bármiben hibás fájlnál mindenkit gluténmentesnek veszünk (`hibas=True`).
A `gm: false` soha nem old fel semmit közös ételnél vagy útnál, ha van `gm: true` tag.
"""
import json
import os
import re
from pathlib import Path
from typing import NamedTuple

ALAP_FAJL = "~/.local/share/haztartas/haztartas.json"
_ID = re.compile(r"[a-z0-9_-]{1,32}")
_MAX = 64 * 1024


class Tag(NamedTuple):
    id: str
    nev: str
    gm: bool


SZIGORU = (Tag("tag1", "Egy", True), Tag("tag2", "Kettő", True))


class Haztartas(NamedTuple):
    tagok: tuple
    hibas: bool = False        # True: a fájl nem olvasható, a szigorú alap él

    def tag(self, id_: str):
        return next((t for t in self.tagok if t.id == id_), None)

    def gm_kell(self, ids=None) -> bool:
        """Kell-e gluténmentes? `ids` nélkül: a háztartásra. Egyetlen, ismert, nem GM-es
        embernél False; ismeretlen résztvevőnél True; közös ételnél vagy útnál (2+ fő) a
        háztartás bármelyik GM-es tagja dönt."""
        haz = self.hibas or not self.tagok or any(t.gm for t in self.tagok)
        if ids is None:
            return haz
        egyedi = {ids} if isinstance(ids, str) else set(ids)
        if not egyedi:
            return haz
        tagok = [self.tag(i) for i in egyedi]
        if any(t is None for t in tagok):
            return True
        if len(tagok) == 1:
            return tagok[0].gm
        return haz or any(t.gm for t in tagok)


def _olvas(adat) -> tuple:
    if not isinstance(adat, dict) or type(adat.get("v")) is not int or adat["v"] != 1:
        raise ValueError("ismeretlen verzió")
    lista = adat.get("tagok")
    if not isinstance(lista, list) or not lista:
        raise ValueError("nincs tag")
    tagok = []
    for t in lista:
        if not (isinstance(t, dict) and isinstance(t.get("id"), str) and _ID.fullmatch(t["id"])
                and isinstance(t.get("nev"), str) and t["nev"].strip() and type(t.get("gm")) is bool):
            raise ValueError("hibás tag")
        tagok.append(Tag(t["id"], t["nev"].strip(), t["gm"]))
    if len({t.id for t in tagok}) != len(tagok):
        raise ValueError("kétszer szereplő tag")
    return tuple(tagok)


def betolt(fajl=None) -> Haztartas:
    """Soha nem dob kivételt. `fajl` nélkül a HAZTARTAS_FAJL környezeti változó vagy az alap hely."""
    ut = Path(os.path.expanduser(str(fajl or os.environ.get("HAZTARTAS_FAJL") or ALAP_FAJL)))
    try:
        with open(ut, "rb") as f:
            nyers = f.read(_MAX + 1)
        if len(nyers) > _MAX:
            raise ValueError("túl nagy")
        return Haztartas(_olvas(json.loads(nyers.decode("utf-8-sig"))))
    except (OSError, ValueError, RecursionError):
        return Haztartas(SZIGORU, hibas=True)
