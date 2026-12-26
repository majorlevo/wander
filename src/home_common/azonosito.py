"""Eszköz-azonosítás: a Haven jegyet ad, az app ellenőrzi és saját sütit ad (csak standard könyvtár).

Szerződés: a belső szerződés 1. A Node-pár: js/azonosito.js,
közös tesztvektorok: tests/azonosito_vektorok.json (a kettőnek egyformán kell viselkednie).

- A kulcs 64 hex karakter (`ESZKOZ_KULCS`); a HMAC a belőle visszaalakított 32 bájttal számol.
- Aláírás: base64url(HMAC-SHA256(kulcs, "jegy|" vagy "suti|" + az utolsó pont előtti rész)).
- Hibás bemenetre minden függvény None-t ad, kivételt nem dob. Kulcs nélkül senki nincs azonosítva.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import string
import threading
import time
from typing import NamedTuple, Optional
from urllib.parse import parse_qs, quote, unquote

from .fajl import ir_json

APPOK = ("haven", "bite", "wander", "terkep", "loop", "forge", "canvas", "gluten")
SZEMELYEK = ("tag1", "tag2", "vendeg")
JEGY_ELET_S = 60
JEGY_TURES_S = 60              # ennyivel lehet a lejárat a vártnál távolabb (órák eltérése)
SUTI_ELET_S = 400 * 86400
SUTI_UJITAS_S = 30 * 86400
VENDEG_ELET_S = 12 * 3600
JOVO_TURES_S = 300
VISSZAVONT_IDO_S = 600
VISSZAVONT_HIBA_IDO_S = 60
MAX_ERTEK = 256                # jegy és süti-érték hossza
MAX_VISSZA = 512
MAX_QUERY = 4096
MAX_COOKIE = 16384

_HEX64 = re.compile(r"[0-9a-fA-F]{64}")
_ID = re.compile(r"[0-9a-f]{16}")
_JEGY = re.compile(r"(j1\.(tag1|tag2|vendeg)\.([0-9a-f]{16})\.([0-9]{1,12})\.([A-Za-z0-9_-]{8,64}))\.([A-Za-z0-9_-]{43})")
_SUTI = re.compile(r"(v1\.(tag1|tag2|vendeg)\.([0-9a-f]{16})\.([0-9]{1,12}))\.([A-Za-z0-9_-]{43})")


class Eszkoz(NamedTuple):
    ki: str
    eszkoz_id: str

    @property
    def csaladtag(self) -> bool:
        """Egy vagy Kettő (vendég nem)."""
        return self.ki in ("tag1", "tag2")


class Suti(NamedTuple):
    ki: str
    eszkoz_id: str
    kiadva: int


def _most(most) -> int:
    return int(time.time()) if most is None else int(most)


def _bajtok(kulcs) -> Optional[bytes]:
    if not isinstance(kulcs, str) or not _HEX64.fullmatch(kulcs.strip()):
        return None
    return bytes.fromhex(kulcs.strip())


def _alairas(kulcs: bytes, elotag: str, torzs: str) -> str:
    nyers = hmac.new(kulcs, f"{elotag}|{torzs}".encode("ascii"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(nyers).rstrip(b"=").decode("ascii")


def app_kulcs(mester, app) -> Optional[str]:
    """Az app saját kulcsa a mesterkulcsból (csak a Haven hívja)."""
    m = _bajtok(mester)
    if m is None or app not in APPOK:
        return None
    return hmac.new(m, f"app:{app}".encode("ascii"), hashlib.sha256).hexdigest()


def uj_eszkoz_id() -> str:
    return secrets.token_hex(8)


def _ervenyes_adat(ki, eszkoz_id) -> bool:
    return ki in SZEMELYEK and isinstance(eszkoz_id, str) and bool(_ID.fullmatch(eszkoz_id))


def jegy_keszit(kulcs, ki, eszkoz_id, most=None, elet_s=JEGY_ELET_S) -> Optional[str]:
    k = _bajtok(kulcs)
    if k is None or not _ervenyes_adat(ki, eszkoz_id):
        return None
    torzs = f"j1.{ki}.{eszkoz_id}.{_most(most) + elet_s}.{secrets.token_urlsafe(12)}"
    return f"{torzs}.{_alairas(k, 'jegy', torzs)}"


class Nonceok:
    """A már felhasznált jegyek, a lejáratukig memóriában (szálbiztos)."""

    def __init__(self):
        self._lejar = {}
        self._zar = threading.Lock()

    def elhasznal(self, nonce: str, lejar: int, most: int) -> bool:
        """False, ha ezt a jegyet már felhasználták."""
        with self._zar:
            for regi in [n for n, l in self._lejar.items() if l < most]:
                self._lejar.pop(regi)
            if nonce in self._lejar:
                return False
            self._lejar[nonce] = lejar
            return True


def jegy_ellenoriz(kulcs, jegy, hasznalt: Nonceok, most=None) -> Optional[Eszkoz]:
    """Érvényes, le nem járt, még fel nem használt jegy -> Eszkoz."""
    k = _bajtok(kulcs)
    if k is None or not isinstance(jegy, str) or len(jegy) > MAX_ERTEK:
        return None
    m = _JEGY.fullmatch(jegy)
    if not m or not hmac.compare_digest(_alairas(k, "jegy", m[1]), m[6]):
        return None
    most, lejar = _most(most), int(m[4])
    if most > lejar or lejar > most + JEGY_ELET_S + JEGY_TURES_S:
        return None
    if not hasznalt.elhasznal(m[5], lejar, most):
        return None
    return Eszkoz(m[2], m[3])


def suti_keszit(kulcs, ki, eszkoz_id, most=None) -> Optional[str]:
    """A süti ÉRTÉKE (a teljes Set-Cookie sort a suti_fejlec adja)."""
    k = _bajtok(kulcs)
    if k is None or not _ervenyes_adat(ki, eszkoz_id):
        return None
    torzs = f"v1.{ki}.{eszkoz_id}.{_most(most)}"
    return f"{torzs}.{_alairas(k, 'suti', torzs)}"


def suti_ellenoriz(kulcs, ertek, most=None) -> Optional[Suti]:
    k = _bajtok(kulcs)
    if k is None or not isinstance(ertek, str) or len(ertek) > MAX_ERTEK:
        return None
    m = _SUTI.fullmatch(ertek)
    if not m or not hmac.compare_digest(_alairas(k, "suti", m[1]), m[5]):
        return None
    most, kiadva = _most(most), int(m[4])
    elet = VENDEG_ELET_S if m[2] == "vendeg" else SUTI_ELET_S
    if kiadva > most + JOVO_TURES_S or most >= kiadva + elet:
        return None
    return Suti(m[2], m[3], kiadva)


def suti_nev(app: str) -> str:
    return f"eszkoz_{app}"


def suti_fejlec(app, ertek, ki, https) -> str:
    elet = VENDEG_ELET_S if ki == "vendeg" else SUTI_ELET_S
    sor = f"{suti_nev(app)}={ertek}; Max-Age={elet}; Path=/; HttpOnly; SameSite=Lax"
    return sor + "; Secure" if https else sor


def biztonsagos_vissza(vissza) -> str:
    """Csak saját, `/`-rel kezdődő út; `//`, `\\`, vezérlőkarakter (kódolva sem) -> "/".
    A szóközt és az ékezetes betűt kódolva adja vissza, hogy Location-fejlécbe tehető legyen."""
    if not isinstance(vissza, str) or not vissza or len(vissza) > MAX_VISSZA:
        return "/"
    d = vissza
    for _ in range(4):
        if not d.startswith("/") or "//" in d or "\\" in d or any(ord(c) < 32 or ord(c) == 127 for c in d):
            return "/"
        kovetkezo = unquote(d)
        if kovetkezo == d:
            break
        d = kovetkezo
    else:
        return "/"
    try:
        return quote(vissza, safe=string.punctuation)
    except UnicodeError:
        return "/"


class Visszavontak:
    """A visszavont eszközök gyorsítótára. A `lekero()` a Haven válaszát adja (dict, str vagy bytes:
    {"v":1,"visszavont":["<id>"]}); 10 percenként hívja, hibánál az utolsó ismert lista él.
    `fajl`: ha megadod, a lista újraindulás után is megmarad."""

    def __init__(self, lekero=None, fajl=None, ido_s=VISSZAVONT_IDO_S):
        self._lekero, self._fajl, self._ido = lekero, fajl, ido_s
        self._kovetkezo = 0
        self._zar = threading.Lock()
        self._lista = frozenset()
        self._betoltve = False
        if fajl:
            try:
                with open(fajl, encoding="utf-8") as f:
                    self._lista = self._olvas(f.read())
                self._betoltve = True
            except (OSError, ValueError):
                pass

    @staticmethod
    def _olvas(valasz) -> frozenset:
        if isinstance(valasz, (str, bytes)):
            valasz = json.loads(valasz)
        if not isinstance(valasz, dict) or valasz.get("v") != 1 or not isinstance(valasz.get("visszavont"), list):
            raise ValueError("ismeretlen visszavonás-lista")
        return frozenset(i for i in valasz["visszavont"] if isinstance(i, str) and _ID.fullmatch(i))

    def _frissit(self, most: int) -> None:
        if self._lekero is None or most < self._kovetkezo:
            return
        # Az első betöltést mindenki megvárja, a későbbit csak egy szál végzi.
        if not self._zar.acquire(blocking=not self._betoltve):
            return
        try:
            if most < self._kovetkezo:
                return
            try:
                lista = self._olvas(self._lekero())
            except Exception:  # a lekérő kívülről jön: bármi lehet, a régi lista marad
                self._kovetkezo = most + VISSZAVONT_HIBA_IDO_S
                return
            self._lista, self._betoltve, self._kovetkezo = lista, True, most + self._ido
            if self._fajl:
                try:
                    ir_json(self._fajl, {"v": 1, "visszavont": sorted(lista)})
                except OSError:
                    pass
        finally:
            self._zar.release()

    def visszavont(self, eszkoz_id: str, most=None) -> bool:
        self._frissit(_most(most))
        return eszkoz_id in self._lista


class Valasz(NamedTuple):
    eszkoz: Optional[Eszkoz]
    statusz: Optional[int]     # None: az app maga válaszol, a `fejlecek`-et tegye hozzá
    fejlecek: list             # [(név, érték)]


def _fejlec(fejlecek, nev: str) -> list:
    """http.server `self.headers` és sima dict is jó, a név kis-nagybetűje nem számít."""
    if fejlecek is None:
        return []
    get_all = getattr(fejlecek, "get_all", None)
    if get_all:
        return [str(v) for v in get_all(nev) or []]
    return [str(v) for k, v in fejlecek.items() if str(k).lower() == nev.lower()]


def _https(fejlecek) -> bool:
    ertekek = _fejlec(fejlecek, "X-Forwarded-Proto")
    return bool(ertekek) and ertekek[0].split(",")[0].strip().lower() == "https"


def _sutik(fejlecek, nev: str) -> list:
    talalt = []
    for sor in _fejlec(fejlecek, "Cookie"):
        for resz in sor[:MAX_COOKIE].split(";"):
            n, egyenlo, ertek = resz.strip().partition("=")
            if egyenlo and n == nev:
                talalt.append(ertek)
    return talalt[:5]


class Azonositas:
    """Egy app azonosítója; egy példány kell a folyamatra (ebben élnek a felhasznált jegyek).
    A kulcs alapból az `ESZKOZ_KULCS` környezeti változó."""

    def __init__(self, app: str, kulcs=None, lekero=None, visszavont_fajl=None):
        if app not in APPOK:
            raise ValueError("ismeretlen app-név")
        self.app = app
        self._kulcs = os.environ.get("ESZKOZ_KULCS") if kulcs is None else kulcs
        self.visszavontak = Visszavontak(lekero, visszavont_fajl)
        self._hasznalt = Nonceok()

    @property
    def be_van_allitva(self) -> bool:
        return _bajtok(self._kulcs) is not None

    def ki(self, fejlecek, https=None, most=None):
        """-> (Eszkoz vagy None, [("Set-Cookie", …)] ha a sütit meg kell újítani)."""
        most = _most(most)
        for ertek in _sutik(fejlecek, suti_nev(self.app)):
            s = suti_ellenoriz(self._kulcs, ertek, most)
            if s is None:
                continue
            if self.visszavontak.visszavont(s.eszkoz_id, most):
                return None, []
            uj = []
            if s.ki != "vendeg" and most - s.kiadva >= SUTI_UJITAS_S:
                https = _https(fejlecek) if https is None else https
                uj = [("Set-Cookie", suti_fejlec(self.app, suti_keszit(self._kulcs, s.ki, s.eszkoz_id, most), s.ki, https))]
            return Eszkoz(s.ki, s.eszkoz_id), uj
        return None, []

    def kezel(self, fejlecek, ut: str, query: str = "", https=None, most=None) -> Valasz:
        """Minden kéréshez. `ut` lehet a teljes `self.path` is. `/azonosit/be` esetén kész
        303-as választ ad (statusz nem None), különben csak megmondja, ki az eszköz."""
        ut, _, q = str(ut).partition("?")
        query = query or q
        most = _most(most)
        if ut != "/azonosit/be":
            eszkoz, uj = self.ki(fejlecek, https, most)
            return Valasz(eszkoz, None, uj)
        try:
            p = parse_qs(query[:MAX_QUERY], max_num_fields=10)
        except ValueError:
            p = {}
        fej = [("Location", biztonsagos_vissza(p.get("vissza", ["/"])[0])),
               ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"), ("Content-Length", "0")]
        e = jegy_ellenoriz(self._kulcs, p.get("jegy", [""])[0], self._hasznalt, most)
        if e is None or self.visszavontak.visszavont(e.eszkoz_id, most):
            return Valasz(None, 303, fej)  # süti nélkül; a meglévőt nem bántja
        https = _https(fejlecek) if https is None else https
        fej.append(("Set-Cookie", suti_fejlec(self.app, suti_keszit(self._kulcs, e.ki, e.eszkoz_id, most), e.ki, https)))
        return Valasz(e, 303, fej)
