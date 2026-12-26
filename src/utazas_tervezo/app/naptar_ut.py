"""Előfizethető naptár és úti határidők. A `Szolgaltatas` része.

A naptár-cím hosszú véletlen kulcsot visel (a naptárprogram sütit nem küld); a kulcs az adatkönyvtárban él (600).
Csak a „Megyünk” jelölésű utak kerülnek bele; foglalási szám, nyitókód, cím, személy nem."""

from __future__ import annotations

import hmac
import os
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Mapping, Optional
from zoneinfo import ZoneInfo

from .. import naptar
from ..deadlines import build_deadlines
from ..models import TripSpec
from . import kozos as k

KULCSFAJL = "naptar-kulcs"
ABLAK_NAP = 30
JARAT_ORA = 2  # ismeretlen érkezésnél ennyi óra hosszú az esemény
NEVEK = {"okmany": "Okmányok ellenőrzése", "biztositas": "Utasbiztosítás", "gm-ellatmany": "Gluténmentes útravaló és kártyák"}


class NaptarMixin:
    def naptar_kulcs(self) -> str:
        ut = self.adatk / KULCSFAJL
        try:
            fd = os.open(ut, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(secrets.token_urlsafe(32))
        return ut.read_text(encoding="ascii").strip()

    def naptar_kulcs_jo(self, kulcs: str) -> bool:
        jo = self.naptar_kulcs()
        return len(jo) >= 32 and hmac.compare_digest(jo.encode(), kulcs.encode("utf-8", "replace"))

    def teendok(self, ut: Mapping, idk: list) -> list[dict]:
        """A még esedékes úti határidők (a `deadlines` modulból); a GM-teendő csak GM-utasnál."""
        if not ut["kezdet"] or not ut["veg"]:
            return []
        elso, utolso = date.fromisoformat(ut["kezdet"]), date.fromisoformat(ut["veg"])
        spec = TripSpec(ut["cim"], elso, max(1, min(90, (utolso - elso).days + 1)), "repulo")
        ma = self.ora().astimezone(ZoneInfo(k.BUDAPEST)).date().isoformat()
        ki = []
        for t in build_deadlines(spec)["items"]:
            fajta = t["id"].rsplit(":", 1)[-1]
            if fajta in NEVEK and t["due_date"] >= ma and (fajta != "gm-ellatmany" or self._gm_kell(idk)):
                ki.append({"kulcs": fajta, "cim": NEVEK[fajta], "nap": t["due_date"]})
        return ki

    def _utc(self, helyi: str, cel: str) -> datetime:
        return datetime.fromisoformat(helyi).replace(tzinfo=ZoneInfo(self._zona(cel))).astimezone(timezone.utc)

    def _jarat_esemeny(self, uid: str, honnan: str, hova: str, indul: Optional[str], erkezik: Optional[str]) -> Optional[dict]:
        if not indul or not k._datumido(indul):
            return None
        a = self._utc(indul, honnan)
        b = self._utc(erkezik, hova) if erkezik and k._datumido(erkezik) else None
        if b is None or b <= a:
            b = a + timedelta(hours=JARAT_ORA)
            leiras = "Az érkezés ideje nincs megadva."
        else:
            leiras = ""
        return {"uid": uid, "cim": f"{self.varos_nev(honnan)} → {self.varos_nev(hova)}", "kezdet": indul[:10], "veg": indul[:10],
                "ido": (a, b), "leiras": leiras, "hely": ""}

    def naptar_esemenyek(self) -> list[dict]:
        regen = (self.ora().astimezone(ZoneInfo(k.BUDAPEST)).date() - timedelta(days=ABLAK_NAP)).isoformat()
        ki = []
        for u in self.tarolo.utak():
            if not u["veg"] or u["veg"] < regen or self.tarolo.megkotesek(u["id"]).get("megyunk") != "1":
                continue
            d = self.ut_reszletek(u["id"])
            ki.append(naptar.ut_esemeny(d))
            a = self._ut_egesz(u["id"])
            if d.get("korut"):
                jaratok = [(f"wander-elem-{s['id']}@wander", s["honnan"], s["hova"], s["kezdet"], s["veg"]) for s in d["szakaszok"]]
            else:
                jaratok = [(f"wander-ut-{u['id']}-oda@wander", "BUD", u["cel"], d.get("oi"), d.get("oe")),
                           (f"wander-ut-{u['id']}-vissza@wander", u["cel"], "BUD", d.get("vi"), d.get("ve"))]
                if a["jarat"].get("kezi"):  # kézzel megadott út: az érkezés és a hazaindulás ismert, az indulás nem
                    jaratok = [(jaratok[0][0], u["cel"], u["cel"], d.get("oe"), None), (jaratok[1][0], u["cel"], "BUD", d.get("vi"), None)]
            ki += [e for e in (self._jarat_esemeny(*j) for j in jaratok) if e]
            for e in a["elemek"]:
                if e["tipus"] != "program" or not e["rogzitett"] or not k._datumido(e["kezdet"]) or not k._datumido(e["veg"]):
                    continue
                m = next((m for m in a["megallok"] if m["tol"] <= e["kezdet"][:10] <= m["ig"]), None)
                cel = m["cel"] if m else u["cel"]
                ki.append({"uid": f"wander-elem-{e['id']}@wander", "cim": e["cim"], "kezdet": e["kezdet"][:10], "veg": e["kezdet"][:10],
                           "ido": (self._utc(e["kezdet"], cel), self._utc(e["veg"], cel)), "leiras": "", "hely": self.varos_nev(cel)})
            ki += [{"uid": f"wander-teendo-{u['id']}-{t['kulcs']}@wander", "cim": f"{t['cim']} ({u['cim']})", "kezdet": t["nap"], "veg": t["nap"],
                    "leiras": "", "hely": ""} for t in self.teendok(a["ut"], a["utasok"])]
        return ki
