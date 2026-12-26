"""A Wander HTTP-rétege: útvonalak, biztonsági szabályok, JSON-válaszok. Hálózati kód nincs benne: `Api.kezel` tiszta függvény.

Biztonság (SPEC "Biztonság"):
  - Host-engedélylista (`UTAZAS_HOSTOK`; alap: csak a helyi cím a szerver portján): idegen Host 421, a statikus fájloknál is;
  - minden író (POST) kérésnél és minden külső lekérést indító kérésnél (`napok`, `etel`, `herceg`, `ma`, `idojaras`, `hogyan`, `szallas`, `jarat`)
    `Sec-Fetch-Site: same-origin` vagy egyező `Origin` kell; különben 403, külső kérés nélkül;
  - törzs legfeljebb 32 KB, `Content-Type: application/json`; CSP `default-src 'self'`, nincs beágyazott script vagy stílus;
  - a JSON-ban a `<`, `>` és `&` karakter `\\u` jelöléssel megy ki (a kliens ettől függetlenül `textContent`-et használ);
  - napló: csak a metódus, az útvonal (lekérdezés nélkül) és az állapotkód; személyes adat soha.
"""

from __future__ import annotations

import json
import logging
import threading
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
from urllib.parse import parse_qsl, unquote, urlsplit

from .. import naptar
from . import ki_vagy
from .szolgaltatas import Hiba, NincsMeg, Szolgaltatas

log = logging.getLogger("wander")

MAX_TORZS = 32 * 1024
NAGY_TORZS = {"/api/foglalas/olvas": 6 * 1024 * 1024}  # PDF feltöltése (base64)


def torzs_korlat(ut: str) -> int:
    return NAGY_TORZS.get(ut.partition("?")[0], MAX_TORZS)


HOSTOK_ENV = "UTAZAS_HOSTOK"
STATIKUS = {"/": ("index.html", "text/html; charset=utf-8"), "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/app.css": ("app.css", "text/css; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/sw.js": ("sw.js", "text/javascript; charset=utf-8"), "/ikon.svg": ("ikon.svg", "image/svg+xml"),
            "/haven.js": ("haven.js", "text/javascript; charset=utf-8"),
            "/wander.webmanifest": ("wander.webmanifest", "application/manifest+json"),
            "/ikon-180.png": ("ikon-180.png", "image/png"), "/ikon-512.png": ("ikon-512.png", "image/png")}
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
        self.azon = ki_vagy.azonositas(szolg.env, szolg.adatk)
        self._ki = threading.local()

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
        p = re.sub(r"^(/api/naptar/)[^/]+", r"\1…", urlsplit(utvonal).path)[:120].replace("…", "***")
        log.info("%s %s %s", metodus, re.sub(r"[^\x21-\x7e]", "?", p), v.status)
        return v

    def _kezel(self, metodus: str, utvonal: str, fejlec: Mapping[str, str], torzs: bytes) -> Valasz:
        host = fejlec.get("host")
        if not self._host_rendben(host):
            return hiba_valasz(421, "Ez a cím nem ehhez a szolgáltatáshoz tartozik.")
        azon = self.azon.kezel(fejlec, utvonal)
        if azon.statusz:  # /azonosit/be: a Haven jegyéből saját süti
            return Valasz(azon.statusz, b"", dict(azon.fejlecek))
        self._ki.eszkoz = azon.eszkoz
        v = self._kezel_ut(metodus, utvonal, fejlec, torzs, host)
        v.fejlec.update(dict(azon.fejlecek))  # a süti megújítása
        return v

    def csaladtag(self) -> bool:
        e = getattr(self._ki, "eszkoz", None)
        return bool(e and e.csaladtag)

    def _foglalas(self, ut_id: int) -> dict:
        self.sz._ut_vagy_404(ut_id)
        adatok = self.sz.foglalas_adatok(ut_id)
        if self.csaladtag():
            return {"rejtett": False, "adatok": adatok}
        return {"rejtett": True, "adatok": [], "db": len(adatok)}

    def _naptar_cim(self) -> dict:
        """Az előfizetés címe: beállított azonosításnál csak a háztartás eszközének."""
        if self.azon.be_van_allitva and not self.csaladtag():
            return {"rejtett": True}
        return {"rejtett": False, "ut": f"/api/naptar/{self.sz.naptar_kulcs()}/naptar.ics"}

    def _kezel_ut(self, metodus: str, utvonal: str, fejlec: Mapping[str, str], torzs: bytes, host: str) -> Valasz:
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
        if metodus == "GET" and ut == "/haven.js":
            return self._haven_js()
        if metodus == "GET" and ut == "/azonosit/indit":
            cim = ki_vagy.indito_cim(self.sz.env, host, q.get("vissza", "/"))
            return Valasz(303, b"", {"Location": cim, "Cache-Control": "no-store"}) if cim else hiba_valasz(404, "Az azonosítás nincs beállítva.")
        if metodus == "GET" and ut in STATIKUS:
            return self._statikus(ut)
        if ut == "/healthz":
            return json_valasz(200, {"status": "ok"})
        if not ut.startswith("/api/"):
            return hiba_valasz(404, "Nincs ilyen oldal.")
        m = re.fullmatch(r"/api/naptar/([A-Za-z0-9_-]{20,100})/naptar\.ics", ut)
        if metodus == "GET" and m:  # előfizetés: a kulcs az útvonalban azonosít
            if not self.sz.naptar_kulcs_jo(m.group(1)):
                return hiba_valasz(404, "Nincs ilyen oldal.")
            return Valasz(200, naptar.ics(self.sz.naptar_esemenyek(), self.sz.ora()),
                          {"Content-Type": "text/calendar; charset=utf-8", "Cache-Control": "no-store"})
        if metodus == "GET" and ut.endswith(".ics"):
            try:
                return self._naptar(ut, q)
            except Hiba as h:
                return hiba_valasz(h.status, h.uzenet)
        try:
            fn, kulso = self._utvonal(metodus, ut, q)
        except KeyError:
            return hiba_valasz(404, "Nincs ilyen oldal.")
        except Hiba as h:
            return hiba_valasz(h.status, h.uzenet)
        if (metodus == "POST" or kulso) and not self._azonos_eredet(fejlec, host):
            return hiba_valasz(403, "Ezt a kérést csak az app saját oldaláról lehet elküldeni.")
        adat: dict = {}
        if metodus == "POST":
            tip = (fejlec.get("content-type") or "").split(";")[0].strip().lower()
            if tip != "application/json":
                return hiba_valasz(415, "A kérés típusa application/json legyen.")
            if len(torzs) > torzs_korlat(utvonal):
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

    def _haven_js(self) -> Valasz:
        """A „‹ Haven” visszalépő: a két cím beállításból (`UTAZAS_HAVEN_URL`, `UTAZAS_HAVEN_URL_TAVOLI`) kerül a fájlba."""
        v = self._statikus("/haven.js")
        if v.status == 200:
            for jel, nev in (("__OTTHON__", "UTAZAS_HAVEN_URL"), ("__TAVOLI__", "UTAZAS_HAVEN_URL_TAVOLI")):
                cim = self.sz.env.get(nev) or ""
                if not re.fullmatch(r"https://[A-Za-z0-9._:/-]{1,200}", cim):
                    cim = ""
                v.torzs = v.torzs.replace(jel.encode(), cim.encode())
        return v

    def _naptar(self, ut: str, q: Mapping[str, str]) -> Valasz:
        """Naptár-fájl letöltése; a tárolóból vagy a kérés dátumaiból, külső lekérés nélkül."""
        m = re.fullmatch(r"/api/ut/(\d{1,9})/naptar\.ics", ut)
        if m:
            u = self.sz.ut_reszletek(int(m.group(1)))
            fajl, adat = f"wander-ut-{u['id']}.ics", naptar.ut_esemeny(u)
        elif ut == "/api/szabadsag/naptar.ics":
            try:
                adat = naptar.szabadsag_esemeny(q.get("kezdet", ""), q.get("veg", ""), [x for x in q.get("kivett", "").split(",") if x])
            except ValueError:
                raise Hiba("A dátum hibás.") from None
            fajl = f"wander-szabadsag-{q['kezdet']}.ics"
        else:
            return hiba_valasz(404, "Nincs ilyen oldal.")
        return Valasz(200, naptar.ics([adat], self.sz.ora()), {
            "Content-Type": "text/calendar; charset=utf-8", "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="{fajl}"'})

    # -- útvonalak ------------------------------------------------------------------------
    def _utvonal(self, metodus: str, ut: str, q: Mapping[str, str]) -> tuple[Callable[[Mapping, dict], Any], bool]:
        """(kezelő, külső lekérést indít-e). KeyError, ha nincs ilyen útvonal."""
        sz = self.sz
        if metodus == "GET":
            egyszeru = {"/api/allapot": lambda q, a: sz.allapot(), "/api/hetiharom": lambda q, a: sz.hetiharom(),
                        "/api/varosok": lambda q, a: sz.varosok_lista(), "/api/utak": lambda q, a: sz.utak(),
                        "/api/szemelyek": lambda q, a: sz.szemelyek(), "/api/otletek": self._otletek,
                        "/api/mikor": lambda q, a: sz.mikor(q.get("cel", "")),
                        "/api/szabadsag": self._szabadsag, "/api/naptar": lambda q, a: self._naptar_cim(), "/api/v1/folyam": lambda q, a: sz.folyam_valasz(), "/api/kaland": lambda q, a: sz.kaland_ajanlat()}
            if ut == "/api/hogyan":
                return (lambda q, a: sz.hogyan(q.get("cel", ""))), True
            if ut in egyszeru:
                return egyszeru[ut], False
            m = re.fullmatch(r"/api/ut/(\d{1,9})(?:/(napok|etel|herceg|ma|csomag|idojaras|foglalas))?", ut)
            if m:
                i, resz = int(m.group(1)), m.group(2)
                m_id = _int(q, "m", 1, 10 ** 9, 0) or None
                tabla = {None: (lambda q, a: sz.ut_reszletek(i), False), "csomag": (lambda q, a: sz.csomag_lista(i), False),
                         "napok": (lambda q, a: sz.napok(i, q.get("tempo") or None, m_id), True), "etel": (lambda q, a: sz.etel(i, m_id), True),
                         "herceg": (lambda q, a: sz.herceg(i, m_id), True), "ma": (lambda q, a: sz.ma_nezet(i), True),
                         "idojaras": (lambda q, a: sz.idojaras(i), True), "foglalas": (lambda q, a: self._foglalas(i), False)}
                return tabla[resz]
            raise KeyError(ut)
        if ut == "/api/ut":
            return (lambda q, a: sz.ut_letrehoz(a)), False
        if ut in ("/api/kaland/mas", "/api/kaland/kerem"):
            fn = sz.kaland_mas if ut.endswith("mas") else sz.kaland_kerem
            return (lambda q, a: fn(a)), False
        if ut in ("/api/foglalas/olvas", "/api/foglalas/ment"):
            fn = sz.foglalas_olvas if ut.endswith("olvas") else sz.foglalas_ment
            return (lambda q, a: fn(a)), False
        if ut == "/api/kaland/beallitas":
            return (lambda q, a: (sz.kaland_beallitas(a), sz.kaland_ajanlat())[1]), False
        if ut == "/api/korut/terv":
            return (lambda q, a: sz.korut_terv(a)), True
        if ut == "/api/szemelyek":
            return (lambda q, a: sz.szemely_hozzaad(a)), False
        m = re.fullmatch(r"/api/szemelyek/(\d{1,9})/archival", ut)
        if m:
            return (lambda q, a: sz.szemely_archival(int(m.group(1)))), False
        m = re.fullmatch(r"/api/ut/(\d{1,9})/(archival|vissza|ment|valaszt|fix|utasok|csomag|szallas|jarat)", ut)
        if m:
            i, resz = int(m.group(1)), m.group(2)
            tabla2 = {"archival": lambda q, a: sz.ut_archival(i), "vissza": lambda q, a: sz.ut_visszahoz(i),
                      "ment": lambda q, a: sz.ut_ment(i), "valaszt": lambda q, a: sz.valaszt(i, a),
                      "fix": lambda q, a: sz.fix_hozzaad(i, a), "utasok": lambda q, a: sz.utasok_beallit(i, a),
                      "csomag": lambda q, a: sz.csomag_pipa(i, a), "szallas": lambda q, a: sz.szallas(i, a.get("megallo") if isinstance(a.get("megallo"), int) else None),
                      "jarat": lambda q, a: sz.jarat(i)}
            return tabla2[resz], resz in ("szallas", "jarat")
        m = re.fullmatch(r"/api/ut/(\d{1,9})/fix/(\d{1,9})/ki", ut)
        if m:
            return (lambda q, a: sz.fix_ki(int(m.group(1)), int(m.group(2)))), False
        raise KeyError(ut)

    def _szabadsag(self, q: Mapping[str, str], a: dict) -> dict:
        return self.sz.szabadsag(nap=_int(q, "nap", 1, 40, 20), hosszu=_int(q, "hosszu", 0, 3, 1), kellemes=bool(_int(q, "kellemes", 0, 1, 1)))

    def _otletek(self, q: Mapping[str, str], a: dict) -> dict:
        ho, ej = _int(q, "ho", 0, 12, 0), _int(q, "ej", 0, 9, 0)
        if ej not in (0, 2, 4):
            raise Hiba("A(z) ej érték hibás.")
        mx = _int(q, "max", 0, 1_000_000, 0) or None
        fok = _int(q, "fok", 0, 45, 0)
        rend = q.get("rend") or "arany"
        if rend not in ("arany", "ar", "kh"):
            raise Hiba("A(z) rend érték hibás.")
        tol, ig = q.get("tol") or "", q.get("ig") or ""
        if any(x and not re.fullmatch(r"\d{4}-\d\d-\d\d", x) for x in (tol, ig)):
            raise Hiba("A dátum hibás.")
        return self.sz.otletek(tol=tol, ig=ig, ho=ho, ej=ej, max_ar=mx, fok=fok, rend=rend)
