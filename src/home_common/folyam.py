"""„Folyam”: egy app mit mond a többinek (`GET /api/v1/folyam?utan=<kurzor>`), csak standard könyvtár.

Szerződés: a belső szerződés 2.

Gazda (aki kiadja): a saját adataiból számolja a választ, profil paraméter nincs, Egy-táblát nem nyit.
    valasz("wander", [esemeny("wander:ut.lefoglalva:7", "ut.lefoglalva", 1, mikor, adat)])
Az `utan` figyelmen kívül hagyható (a teljes 30 napos ablak adható): a fogyasztó (id, rev) szerint szűr.

Fogyasztó:
    f = Fogyaszto("~/.local/share/<app>/folyam-wander.json")
    f.feldolgoz(lekert_valasz(f.kurzor), kezel)   # kezel(esemeny) kivétele: a kurzor nem lép
"""
import json
import os
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from .dates import TZ, now
from .fajl import ir_json

VERZIO = 1
ALAP_ERVENYES_S = 900
_TIPUS = re.compile(r"[a-z0-9_]+(\.[a-z0-9_]+)+")
_FORRAS = re.compile(r"[a-z0-9_-]{1,32}")
_ALLAPOT = ("aktiv", "visszavonva")

# Mezőnév-darabok, amelyek nem mehetnek ki (ár, nyitókód, kor, lakcím, étrendi és egészségadat, Egy).
# A `cim` a címet (megnevezést) jelenti, a lakcím `lakcim`/`utca`.
TILTOTT = frozenset("""ar arak ara vegosszeg osszeg koltseg dij price amount ft huf eur
nyitokod atvevokod csomagkod kod code pin jelszo password token titok secret
kor eletkor szuletes szuletett birthday age
lakcim utca hazszam iranyitoszam koordinata koordinatak lat lon lng latitude longitude address
kcal kaloria feherje zsir szenhidrat rost etrend dieta allergia testsuly suly egeszseg tunet
megjegyzes profil tag1""".split())


def _darabok(nev: str) -> list:
    """'nyitóKód_2' -> ['nyito', 'kod', '2']"""
    nev = re.sub(r"(?<=[a-z0-9áéíóöőúüű])(?=[A-ZÁÉÍÓÖŐÚÜŰ])", "_", nev)
    nev = unicodedata.normalize("NFKD", nev.lower())
    nev = "".join(c for c in nev if not unicodedata.combining(c))
    return [d for d in re.split(r"[^a-z0-9]+", nev) if d]


def tiltott_mezok(adat) -> list:
    """A tiltott mezőnevek az adatban, bármilyen mélyen."""
    talalt = []
    if isinstance(adat, dict):
        for nev, ertek in adat.items():
            if not isinstance(nev, str) or TILTOTT.intersection(_darabok(nev)):
                talalt.append(str(nev))
            talalt += tiltott_mezok(ertek)
    elif isinstance(adat, (list, tuple)):
        for ertek in adat:
            talalt += tiltott_mezok(ertek)
    return talalt


def _idopont(text) -> datetime:
    if not isinstance(text, str):
        raise ValueError("az időpont ISO-szöveg kell")
    d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=TZ)


def _ellenorzott_esemeny(e) -> dict:
    """Csak a szerződés mezői maradnak (az ismeretlent kihagyja). ValueError hibánál."""
    if not isinstance(e, dict):
        raise ValueError("az esemény nem objektum")
    hianyzik = [m for m in ("id", "tipus", "rev", "mikor", "cimke", "allapot", "adat") if m not in e]
    if hianyzik:
        raise ValueError(f"hiányzó mező: {', '.join(hianyzik)}")
    if not isinstance(e["id"], str) or not 0 < len(e["id"]) <= 200:
        raise ValueError("érvénytelen id")
    if not isinstance(e["tipus"], str) or not _TIPUS.fullmatch(e["tipus"]):
        raise ValueError("érvénytelen típus")
    if type(e["rev"]) is not int or e["rev"] < 1:
        raise ValueError("a rev pozitív egész")
    _idopont(e["mikor"])
    if e["cimke"] != "kozos":
        raise ValueError("a folyam csak közös adatot vihet (cimke: kozos)")
    if e["allapot"] not in _ALLAPOT:
        raise ValueError("az állapot aktiv vagy visszavonva")
    if not isinstance(e["adat"], dict):
        raise ValueError("az adat objektum")
    tiltott = tiltott_mezok(e["adat"])
    if tiltott:
        raise ValueError(f"tiltott mező a folyamban: {', '.join(tiltott)}")
    return {m: e[m] for m in ("id", "tipus", "rev", "mikor", "cimke", "allapot", "adat")}


def esemeny(id_, tipus, rev, mikor, adat, allapot="aktiv") -> dict:
    """Egy esemény a gazdánál. `mikor`: datetime vagy ISO-szöveg. Hibánál ValueError."""
    if isinstance(mikor, datetime):
        mikor = (mikor if mikor.tzinfo else mikor.replace(tzinfo=TZ)).isoformat(timespec="seconds")
    return _ellenorzott_esemeny({"id": id_, "tipus": tipus, "rev": rev, "mikor": mikor,
                                 "cimke": "kozos", "allapot": allapot, "adat": adat})


def valasz(forras, esemenyek, kurzor=None, ervenyes_s=ALAP_ERVENYES_S, generalt=None) -> dict:
    """A teljes válasz. Alap kurzor: a generálás ideje."""
    generalt = generalt or now().isoformat(timespec="seconds")
    return ellenoriz({"v": VERZIO, "forras": forras, "generalt": generalt, "ervenyes_s": ervenyes_s,
                      "kurzor": generalt if kurzor is None else kurzor, "esemenyek": list(esemenyek)})


def ellenoriz(v) -> dict:
    """Ellenőrzött, a szerződés mezőire szűkített válasz. ValueError hibánál vagy ismeretlen `v`-nél."""
    if isinstance(v, (str, bytes)):
        v = json.loads(v)
    if not isinstance(v, dict) or type(v.get("v")) is not int or v["v"] != VERZIO:
        raise ValueError("ismeretlen folyam-verzió")
    if not isinstance(v.get("forras"), str) or not _FORRAS.fullmatch(v["forras"]):
        raise ValueError("érvénytelen forrás")
    _idopont(v.get("generalt"))
    if type(v.get("ervenyes_s")) is not int or v["ervenyes_s"] < 1:
        raise ValueError("az ervenyes_s pozitív egész")
    if not isinstance(v.get("kurzor"), str) or len(v["kurzor"]) > 200:
        raise ValueError("érvénytelen kurzor")
    if not isinstance(v.get("esemenyek"), list):
        raise ValueError("az esemenyek lista")
    return {**{m: v[m] for m in ("v", "forras", "generalt", "ervenyes_s", "kurzor")},
            "esemenyek": [_ellenorzott_esemeny(e) for e in v["esemenyek"]]}


class TomegesValtozas(Exception):
    """A fék megállította a feldolgozást: semmi nem történt, a kurzor nem lépett."""


class Fogyaszto:
    """Egy forrás fogyasztójának állapota egy JSON-fájlban: kurzor, (id, rev) napló, frissesség.
    Az első futás csak látottnak jelöl (nincs visszamenő művelet). Egy fájlt egy folyamat írjon."""

    def __init__(self, fajl):
        self.fajl = Path(os.path.expanduser(str(fajl)))
        self.allapot = self._betolt()

    def _betolt(self):
        try:
            nyers = self.fajl.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        try:
            a = json.loads(nyers)
            if not isinstance(a.get("latott"), dict) or not isinstance(a.get("kurzor"), str):
                raise ValueError
            return a
        except (ValueError, AttributeError):
            # Sérült állapot: félretesszük, és első futásként indulunk (nem csinál semmit visszamenőleg).
            self.fajl.replace(self.fajl.with_name(f"{self.fajl.name}.hibas-{int(time.time())}"))
            return None

    @property
    def elso_futas(self) -> bool:
        return self.allapot is None

    @property
    def kurzor(self) -> str:
        return self.allapot["kurzor"] if self.allapot else ""

    @property
    def utoljara(self):
        """Az utolsó sikeresen feldolgozott adat ideje (datetime), vagy None."""
        if not self.allapot or not self.allapot.get("adat_ideje"):
            return None
        return datetime.fromtimestamp(self.allapot["adat_ideje"], TZ)

    def friss(self, most=None) -> bool:
        """False: „régi adat” (nem lehet zöld)."""
        if not self.allapot or not self.allapot.get("adat_ideje"):
            return False
        most = time.time() if most is None else most
        return most - self.allapot["adat_ideje"] <= self.allapot.get("ervenyes_s", ALAP_ERVENYES_S)

    def feldolgoz(self, nyers_valasz, kezel, fek=None, most=None) -> list:
        """A még nem látott (id, rev) eseményekre hívja `kezel(e)`-t (a visszavonás is ilyen:
        `e["allapot"] == "visszavonva"`), és visszaadja őket. Ha `kezel` kivételt dob, a már kész
        események megjegyezve maradnak, a kurzor nem lép, a kivétel továbbmegy.
        `fek`: ennél több új eseménynél TomegesValtozas, művelet nélkül."""
        v = ellenoriz(nyers_valasz)
        most = time.time() if most is None else most
        adat_ideje = min(most, _idopont(v["generalt"]).timestamp())
        elso = self.allapot is None
        a = self.allapot or {"v": VERZIO, "kurzor": "", "latott": {}}
        latott = dict(a["latott"])
        uj = {}
        for e in v["esemenyek"]:
            if e["rev"] > latott.get(e["id"], 0) and (e["id"] not in uj or e["rev"] > uj[e["id"]]["rev"]):
                uj[e["id"]] = e
        uj = list(uj.values())
        if not elso and fek is not None and len(uj) > fek:
            raise TomegesValtozas(f"{len(uj)} új esemény egyszerre (fék: {fek})")
        kesz = []
        try:
            for e in uj:
                if not elso:
                    kezel(e)
                    kesz.append(e)
                latott[e["id"]] = e["rev"]
        except BaseException:
            if not elso:
                self._ment({**a, "latott": latott})
            raise
        self._ment({"v": VERZIO, "kurzor": v["kurzor"], "latott": latott,
                    "adat_ideje": adat_ideje, "ervenyes_s": v["ervenyes_s"]})
        return kesz

    def _ment(self, allapot: dict) -> None:
        ir_json(self.fajl, allapot)
        self.allapot = allapot
