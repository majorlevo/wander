"""A Wander HTTP-szervere (csak standard könyvtár): a kérést az `Api.kezel` dönti el, itt csak a socket és a törzs-olvasás van."""

from __future__ import annotations

import logging
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Mapping, Optional

from .api import BIZTONSAGI, Api, Valasz, hiba_valasz, hostok_env, torzs_korlat
from .szolgaltatas import Szolgaltatas

log = logging.getLogger("wander")
KLIENSEK_ENV = "UTAZAS_KLIENSEK"  # honnan jöhet kérés (IP-k vesszővel; pl. csak a saját proxy); üres: bárhonnan


class _Kezelo(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # minden kérés után bezár: egy lassú kapcsolat nem tart fenn semmit
    timeout = 15

    def log_message(self, format: str, *args) -> None:  # noqa: A002  a naplót az Api írja (útvonal és állapot, személyes adat nélkül)
        return

    def _kuld(self, v: Valasz) -> None:
        self.send_response(v.status)
        self.send_header("Content-Length", str(len(v.torzs)))
        for k, ertek in v.fejlec.items():
            self.send_header(k, ertek)
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(v.torzs)

    def send_error(self, code: int, message: Optional[str] = None, explain: Optional[str] = None) -> None:
        v = hiba_valasz(code, "A kérés nem értelmezhető.")
        for k, e in BIZTONSAGI.items():
            v.fejlec.setdefault(k, e)
        self._kuld(v)

    def _fogad(self) -> None:
        api: Api = self.server.api  # type: ignore[attr-defined]
        szolg: Szolgaltatas = api.sz
        try:
            kliensek = self.server.kliensek  # type: ignore[attr-defined]
            if kliensek and self.client_address[0] not in kliensek and self.path != "/healthz":  # az életjel adatot nem ad
                self._kuld(hiba_valasz(403, "Ez a szolgáltatás csak a saját címén érhető el."))
                return
            if len(self.headers.get_all("host") or []) > 1:
                self._kuld(hiba_valasz(421, "Ez a cím nem ehhez a szolgáltatáshoz tartozik."))
                return
            torzs = b""
            if self.command == "POST":
                if self.headers.get("transfer-encoding"):
                    self._kuld(hiba_valasz(411, "A kérés hossza kötelező."))
                    return
                hossz = self.headers.get("content-length") or "0"
                if not re.fullmatch(r"\d{1,9}", hossz):
                    self._kuld(hiba_valasz(400, "A kérés hossza hibás."))
                    return
                if int(hossz) > torzs_korlat(self.path):
                    self._kuld(hiba_valasz(413, "A kérés túl nagy."))
                    return
                torzs = self.rfile.read(int(hossz))
            fejlec = {k.lower(): v for k, v in self.headers.items()}
            self._kuld(api.kezel(self.command, self.path, fejlec, torzs))
        finally:
            szolg.close()  # a szál saját SQLite-kapcsolatai itt záródnak

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _fogad


class Szerver(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, cim: tuple, szolg: Szolgaltatas, hostok: Optional[frozenset] = None, static_dir: Optional[Path] = None) -> None:
        super().__init__(cim, _Kezelo)
        self.kliensek = frozenset(x.strip() for x in (szolg.env.get(KLIENSEK_ENV) or "").split(",") if x.strip())
        self.api = Api(szolg, hostok if hostok is not None else hostok_env(szolg.env, self.server_port), static_dir=static_dir)


def epit(szolg: Szolgaltatas, host: str = "127.0.0.1", port: int = 8100, *, hostok: Optional[frozenset] = None,
         static_dir: Optional[Path] = None) -> Szerver:
    return Szerver((host, port), szolg, hostok, static_dir)


def fut(env: Mapping[str, str], host: str, port: int) -> int:
    """Az `app` parancs: az adatkönyvtár a `UTAZAS_ADATKONYVTAR` változóból; hiányzó kulcs, radar vagy elérhetőség nem akadály."""
    from .szolgaltatas import ADATK_ENV
    adatk = env.get(ADATK_ENV)
    if not adatk:
        print(f"Hiba: a {ADATK_ENV} környezeti változó nincs beállítva (az adatkönyvtár helye).", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    env = {"UTAZAS_HAZTARTAS": "~/.local/share/haztartas/haztartas.json", **env}
    szolg = Szolgaltatas(Path(adatk), env=env)
    srv = epit(szolg, host, port)
    a = szolg.allapot()
    print(f"Wander: http://{host}:{srv.server_port}/  (SerpApi-kulcs: {'van' if a['kulcs'] else 'nincs'}, radar: "
          f"{'van' if a['radar'] else 'nincs'}, Kis herceg-katalógus: {'van' if a['katalogus'] else 'nincs'}, "
          f"közlekedés: {'van' if a['kozlekedes'] else 'nincs'}). Engedélyezett Host: {', '.join(sorted(srv.api.hostok))}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0
