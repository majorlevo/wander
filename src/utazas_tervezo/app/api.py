"""A Wander HTTP-rétege: útvonalak, biztonsági szabályok, JSON-válaszok. Hálózati kód nincs benne: `Api.kezel` tiszta függvény.

Biztonság (SPEC "Biztonság"):
  - Host-engedélylista (`UTAZAS_HOSTOK`; alap: csak a helyi cím a szerver portján): idegen Host 421, a statikus fájloknál is;
  - minden író (POST) kérésnél és minden külső lekérést indító kérésnél (`napok`, `etel`, `herceg`, `ma`, `szallas`, `jarat`)
    `Sec-Fetch-Site: same-origin` vagy egyező `Origin` kell; különben 403, külső kérés nélkül;
  - törzs legfeljebb 32 KB, `Content-Type: application/json`; CSP `default-src 'self'`, nincs beágyazott script vagy stílus;
  - a JSON-ban a `<`, `>` és `&` karakter `\\u` jelöléssel megy ki (a kliens ettől függetlenül `textContent`-et használ);
  - napló: csak a metódus, az útvonal (lekérdezés nélkül) és az állapotkód; személyes adat soha.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
from urllib.parse import parse_qsl, unquote, urlsplit

from .szolgaltatas import Hiba, NincsMeg, Szolgaltatas

log = logging.getLogger("wander")

MAX_TORZS = 32 * 1024
HOSTOK_ENV = "UTAZAS_HOSTOK"
STATIKUS = {"/": ("index.html", "text/html; charset=utf-8"), "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/app.css": ("app.css", "text/css; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/sw.js": ("sw.js", "text/javascript; charset=utf-8"), "/ikon.svg": ("ikon.svg", "image/svg+xml")}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; worker-src 'self'; "
       "manifest-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
BIZTONSAGI = {"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
              "X-Frame-Options": "DENY", "Cross-Origin-Opener-Policy": "same-origin"}


@dataclass
class Valasz:
    status: int
    torzs: bytes
    fejlec: dict = field(default_factory=dict)


def json_valasz(status: int, adat: Any) -> Valasz:
    szoveg = json.dumps(adat, ensure_ascii=False, separators=(",", ":"))
    for k, v in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), (" ", "\\u2028"), (" ", "\\u2029")):
        szoveg = szoveg.replace(k, v)
    return Valasz(status, szoveg.encode("utf-8"), {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"})


def hiba_valasz(status: int, uzenet: str) -> Valasz:
    return json_valasz(status, {"hiba": uzenet})


def alap_hostok(port: int) -> frozenset:
    return frozenset({f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"})


def hostok_env(env: Mapping[str, str], port: int) -> frozenset:
    """A megengedett Host-fejlécek: `UTAZAS_HOSTOK` (vesszővel; `név` bármely porton, `név:port` csak azon), alap a helyi cím."""
    nyers = [h.strip().lower() for h in (env.get(HOSTOK_ENV) or "").split(",") if h.strip()]
    return frozenset(nyers) if nyers else alap_hostok(port)


def _int(q: Mapping[str, str], kulcs: str, lo: int, hi: int, alap: int) -> int:
    ertek = q.get(kulcs)
    if ertek in (None, ""):
        return alap
    if not re.fullmatch(r"\d{1,9}", ertek) or not lo <= int(ertek) <= hi:
        raise Hiba(f"A(z) {kulcs} érték hibás.")
    return int(ertek)


class Api:
    def __init__(self, szolg: Szolgaltatas, hostok: "frozenset | set", *, static_dir: Optional[Path] = None) -> None:
        self.sz = szolg
        self.hostok = frozenset(h.lower() for h in hostok)
        self.static_dir = Path(static_dir) if static_dir else Path(__file__).resolve().parent / "static"

    # -- ellenőrzések ---------------------------------------------------------------
    def _host_rendben(self, host: Optional[str]) -> bool:
        if not host:
            return False
        host = host.lower()
        nev = host.rsplit(":", 1)[0] if re.search(r":\d+$", host) else host
        return host in self.hostok or nev in self.hostok

    @staticmethod
    def _azonos_eredet(fejlec: Mapping[str, str], host: str) -> bool:
        sfs = fejlec.get("sec-fetch-site")
        if sfs is not None:
            return sfs == "same-origin"
        origin = fejlec.get("origin")
        if origin:
            p = urlsplit(origin)
            return p.scheme in ("http", "https") and p.netloc.lower() == host.lower()
        return False

    # -- belépési pont ----------------------------------------------------------------
    def kezel(self, metodus: str, utvonal: str, fejlec: Mapping[str, str], torzs: bytes = b"") -> Valasz:
        """`fejlec`: kisbetűs nevek. `utvonal`: nyers kérés-cél (útvonal + lekérdezés)."""
        v = self._kezel(metodus, utvonal, fejlec, torzs)
        for k, ertek in BIZTONSAGI.items():
            v.fejlec.setdefault(k, ertek)
        p = urlsplit(utvonal).path[:120]
        log.info("%s %s %s", metodus, re.sub(r"[^\x21-\x7e]", "?", p), v.status)
        return v

    def _kezel(self, metodus: str, utvonal: str, fejlec: Mapping[str, str], torzs: bytes) -> Valasz:
        host = fejlec.get("host")
        if not self._host_rendben(host):
            return hiba_valasz(421, "Ez a cím nem ehhez a szolgáltatáshoz tartozik.")
        if metodus not in ("GET", "POST"):
            v = hiba_valasz(405, "Ez a művelet nem engedélyezett.")
            v.fejlec["Allow"] = "GET, POST"
            return v
        try:
            p = urlsplit(utvonal)
            ut = unquote(p.path, errors="strict")
            q = dict(parse_qsl(p.query, keep_blank_values=True, strict_parsing=False, errors="strict"))
        except (UnicodeDecodeError, ValueError):
            return hiba_valasz(400, "A kérés címe hibás.")
        if metodus == "GET" and ut in STATIKUS:
            return self._statikus(ut)
        if ut == "/healthz":
            return json_valasz(200, {"status": "ok"})
        if not ut.startswith("/api/"):
            return hiba_valasz(404, "Nincs ilyen oldal.")
        try:
            fn, kulso = self._utvonal(metodus, ut)
        except KeyError:
            return hiba_valasz(404, "Nincs ilyen oldal.")
        if (metodus == "POST" or kulso) and not self._azonos_eredet(fejlec, host):
            return hiba_valasz(403, "Ezt a kérést csak az app saját oldaláról lehet elküldeni.")
        adat: dict = {}
        if metodus == "POST":
            tip = (fejlec.get("content-type") or "").split(";")[0].strip().lower()
            if tip != "application/json":
                return hiba_valasz(415, "A kérés típusa application/json legyen.")
            if len(torzs) > MAX_TORZS:
                return hiba_valasz(413, "A kérés túl nagy.")
            if torzs.strip():
                try:
                    adat = json.loads(torzs.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    return hiba_valasz(400, "A kérés törzse nem érvényes JSON.")
                if not isinstance(adat, dict):
                    return hiba_valasz(400, "A kérés törzse JSON-objektum legyen.")
        try:
            return json_valasz(200, fn(q, adat))
        except Hiba as h:
            return hiba_valasz(h.status, h.uzenet)
        except Exception as exc:  # noqa: BLE001  a kivétel szövege személyes adatot tartalmazhat: csak a típus megy a naplóba
            log.error("belső hiba: %s", type(exc).__name__)
            return hiba_valasz(500, "Belső hiba történt. Próbáld újra.")

    def _statikus(self, ut: str) -> Valasz:
        nev, tipus = STATIKUS[ut]
        f = self.static_dir / nev
        try:
            torzs = f.read_bytes()
        except OSError:
            return hiba_valasz(404, "Nincs ilyen oldal.")
        fej = {"Content-Type": tipus, "Cache-Control": "no-cache"}
        if nev == "sw.js":
            fej["Service-Worker-Allowed"] = "/"
        return Valasz(200, torzs, fej)

    # -- útvonalak ------------------------------------------------------------------------
    def _utvonal(self, metodus: str, ut: str) -> tuple[Callable[[Mapping, dict], Any], bool]:
        """(kezelő, külső lekérést indít-e). KeyError, ha nincs ilyen útvonal."""
        sz = self.sz
        if metodus == "GET":
            egyszeru = {"/api/allapot": lambda q, a: sz.allapot(), "/api/hetiharom": lambda q, a: sz.hetiharom(),
                        "/api/varosok": lambda q, a: sz.varosok_lista(), "/api/utak": lambda q, a: sz.utak(),
                        "/api/szemelyek": lambda q, a: sz.szemelyek(), "/api/otletek": self._otletek,
                        "/api/mikor": lambda q, a: sz.mikor(q.get("cel", ""))}
            if ut in egyszeru:
                return egyszeru[ut], False
            m = re.fullmatch(r"/api/ut/(\d{1,9})(?:/(napok|etel|herceg|ma|csomag))?", ut)
            if m:
                i, resz = int(m.group(1)), m.group(2)
                tabla = {None: (lambda q, a: sz.ut_reszletek(i), False), "csomag": (lambda q, a: sz.csomag_lista(i), False),
                         "napok": (lambda q, a: sz.napok(i, q.get("tempo") or None), True), "etel": (lambda q, a: sz.etel(i), True),
                         "herceg": (lambda q, a: sz.herceg(i), True), "ma": (lambda q, a: sz.ma_nezet(i), True)}
                return tabla[resz]
            raise KeyError(ut)
        if ut == "/api/ut":
            return (lambda q, a: sz.ut_letrehoz(a)), False
        if ut == "/api/szemelyek":
            return (lambda q, a: sz.szemely_hozzaad(a)), False
        m = re.fullmatch(r"/api/szemelyek/(\d{1,9})/archival", ut)
        if m:
            return (lambda q, a: sz.szemely_archival(int(m.group(1)))), False
        m = re.fullmatch(r"/api/ut/(\d{1,9})/(archival|valaszt|fix|utasok|csomag|szallas|jarat)", ut)
        if m:
            i, resz = int(m.group(1)), m.group(2)
            tabla2 = {"archival": lambda q, a: sz.ut_archival(i), "valaszt": lambda q, a: sz.valaszt(i, a),
                      "fix": lambda q, a: sz.fix_hozzaad(i, a), "utasok": lambda q, a: sz.utasok_beallit(i, a),
                      "csomag": lambda q, a: sz.csomag_pipa(i, a), "szallas": lambda q, a: sz.szallas(i),
                      "jarat": lambda q, a: sz.jarat(i)}
            return tabla2[resz], resz in ("szallas", "jarat")
        m = re.fullmatch(r"/api/ut/(\d{1,9})/fix/(\d{1,9})/ki", ut)
        if m:
            return (lambda q, a: sz.fix_ki(int(m.group(1)), int(m.group(2)))), False
        raise KeyError(ut)

    def _otletek(self, q: Mapping[str, str], a: dict) -> dict:
        ho, ej = _int(q, "ho", 0, 12, 0), _int(q, "ej", 0, 9, 0)
        if ej not in (0, 2, 4):
            raise Hiba("A(z) ej érték hibás.")
        mx = _int(q, "max", 0, 1_000_000, 0) or None
        fok = _int(q, "fok", 0, 45, 0)
        rend = q.get("rend") or "arany"
        if rend not in ("arany", "ar", "kh"):
            raise Hiba("A(z) rend érték hibás.")
        return self.sz.otletek(ho=ho, ej=ej, max_ar=mx, fok=fok, rend=rend)
