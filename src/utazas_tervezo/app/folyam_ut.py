"""„Megyünk” jelölés és a folyam (`GET /api/v1/folyam`): amit a Wander a többi appnak mond. A `Szolgaltatas` része.

Csak a „Megyünk” jelölésű út jön ki (`ut.lefoglalva`); eltett vagy visszavont útnál ugyanaz az azonosító `visszavonva`, nagyobb
`rev`-vel. Cím, ár, foglalási szám, nyitókód, személy nem mező. A `rev` állapota az út `folyam` kulcsában él."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import Mapping
from zoneinfo import ZoneInfo

from home_common import folyam

from . import kozos as k

ABLAK_NAP = 30  # ennyivel a vége után még kimegy


class FolyamMixin:
    def megyunk_allit(self, ut_id: int, igen: bool) -> None:
        self.tarolo.megkotes_allit(ut_id, "megyunk", "1" if igen else "0")

    def _folyam_adat(self, u: Mapping) -> dict:
        szakaszok = []
        for m in self.tarolo.megallok(u["id"]):
            v = self.varos(m["cel"])
            if v:
                szakaszok.append({"varos": self.varos_nev(m["cel"]), "orszag": v["cc"].upper(), "tol": m["tol"], "ig": m["ig"]})
        return {"ut_id": u["id"], "cim": u["cim"], "kezdet": u["kezdet"], "veg": u["veg"], "szakaszok": szakaszok,
                "fo": max(1, len(self.tarolo.ut_utasai(u["id"])))}

    def folyam_valasz(self) -> dict:
        t = self.tarolo
        regen = (self.ora().astimezone(ZoneInfo(k.BUDAPEST)).date() - timedelta(days=ABLAK_NAP)).isoformat()
        eltett = t.eltett_utak()
        eltett_idk = {u["id"] for u in eltett}
        ki = []
        for u in [*t.utak(), *eltett]:
            if not u["kezdet"] or not u["veg"] or u["veg"] < regen:
                continue
            mk = t.megkotesek(u["id"])
            aktiv = mk.get("megyunk") == "1" and u["id"] not in eltett_idk
            try:
                regi = json.loads(mk.get("folyam") or "null")
            except ValueError:
                regi = None
            if not aktiv and not regi:
                continue  # sosem ment ki: nincs mit visszavonni
            adat = self._folyam_adat(u)
            h = hashlib.sha256(json.dumps([aktiv, adat], sort_keys=True).encode()).hexdigest()[:16]
            if not regi or regi.get("h") != h:
                regi = {"rev": (regi or {}).get("rev", 0) + 1, "h": h, "mikor": k.format_ts(self.ora())}
                t.megkotes_allit(u["id"], "folyam", json.dumps(regi))
            ki.append(folyam.esemeny(f"wander:ut.lefoglalva:{u['id']}", "ut.lefoglalva", regi["rev"], regi["mikor"], adat,
                                     allapot="aktiv" if aktiv else "visszavonva"))
        return folyam.valasz("wander", ki, generalt=k.format_ts(self.ora()))
