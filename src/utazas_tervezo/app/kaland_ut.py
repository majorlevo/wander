"""Kaland az appban: a soron lévő ajánlat, „Mást” / „Ezt kérem”, napló és a reggeli kártya adata. A `Szolgaltatas` része."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Mapping, Optional
from zoneinfo import ZoneInfo

from home_common.fajl import ir_json

from .. import kaland, linkek
from . import kozos as k

KALAND_AR_ELEVULES = timedelta(days=21)  # a forgatás ennyi idő alatt ér körbe
KARTYA_NAPOK, KARTYA_SURGOS_NAPOK, SURGOS_ARANY = 14, 7, 0.75
BEALLITAS = "kaland-beallitas.json"
KARTYA_ENV, KARTYA_FAJL = "UTAZAS_KALAND_KARTYA", "~/.local/state/wander/kaland-kartya.json"


class KalandMixin:
    def kaland_beallitas(self, adat: Optional[Mapping] = None) -> dict:
        utvonal = self.adatk / BEALLITAS
        try:
            b = {**kaland.ALAP, **{x: int(y) for x, y in json.loads(utvonal.read_text(encoding="utf-8")).items() if x in kaland.ALAP}}
        except (OSError, ValueError, TypeError, AttributeError):
            b = dict(kaland.ALAP)
        if adat is None:
            return b
        for kulcs, (also, felso) in {"min_ej": (1, 7), "max_ej": (1, 7), "max_ar": (10000, 500000), "min_varos": (2, 5), "max_varos": (2, 5)}.items():
            if adat.get(kulcs) not in (None, ""):
                b[kulcs] = k._egesz(adat[kulcs], kulcs, also, felso)
        if b["min_ej"] > b["max_ej"] or b["min_varos"] > b["max_varos"]:
            raise k.Hiba("A legkisebb érték nem lehet nagyobb a legnagyobbnál.")
        utvonal.write_text(json.dumps(b), encoding="utf-8")
        for r in self.tarolo.kaland_lista():  # a régi beállítással készült nyitott ajánlat már nem érvényes
            if r["allapot"] == "uj":
                self.tarolo.kaland_allit(r["id"], allapot="elavult")
        return b

    def _jart_varosok(self) -> set:
        ma = self.ora().date().isoformat()
        return {m["cel"] for u in self.tarolo.utak() if u["veg"] and u["veg"] < ma for m in self.tarolo.megallok(u["id"])}

    def _kaland_jeloltek(self) -> list:
        """A most összerakható láncok, a legjobb elöl."""
        ma = self.ora().astimezone(ZoneInfo(k.BUDAPEST)).date()
        sorok = self.tarolo.egyiranyu((ma + timedelta(days=10)).isoformat(), k.format_ts(self.ora() - KALAND_AR_ELEVULES))

        def pont(kod: str) -> Optional[tuple]:
            v = self.varos(kod)
            if kod == "BUD":
                return (47.4979, 19.0402)
            return (v["lat"], v["lon"]) if v else None

        jart = self._jart_varosok()
        lancok = kaland.keres(sorok, pont, ma + timedelta(days=10), beallitas=self.kaland_beallitas())
        return sorted(lancok, key=lambda l: (kaland.pontoz(l, orszag=lambda c: self.varos(c)["orszag"], fok=self.fok, jart=jart), l["kulcs"]))

    def _kaland_adat(self, lanc: Mapping) -> dict:
        pontok = ["BUD", *lanc["varosok"], "BUD"]
        labak = []
        for i, (s, mas) in enumerate(zip(lanc["labak"], lanc["atszallas"])):
            a, b = pontok[i], pontok[i + 1]
            labak.append({"honnan": a, "hova": b, "honnan_nev": self.varos_nev(a), "hova_nev": self.varos_nev(b), "mod": "repulo",
                          "nap": s["nap"], "oi": s["indul"], "oe": s["erkezik"], "ar": s["ar"], "lekerve": s["lekerve"], "jarat": s["jarat"],
                          "megj": f"indulás innen: {self.varos_nev(mas)} (földi átszállás, jegye nincs benne)" if mas else None,
                          "link": linkek.ryanair_egyiranyu(s["honnan"], s["hova"], s["nap"], 1)})
        cim = " → ".join(["Budapest", *[self.varos_nev(c) for c in lanc["varosok"]], "Budapest"])
        return {"cim": cim, "kezdet": labak[0]["nap"], "veg": labak[-1]["nap"], "ejszaka": sum(lanc["ejek"]), "ar": lanc["ar"],
                "megallok": [{"cel": c, "ej": e, "varos": self.varos_nev(c)} for c, e in zip(lanc["varosok"], lanc["ejek"])],
                "labak": labak, "kockazat": kaland.MELLEKMONDAT}

    def _kaland_nyitott(self) -> Optional[dict]:
        ma = self.ora().astimezone(ZoneInfo(k.BUDAPEST)).date()
        for r in reversed(self.tarolo.kaland_lista()):
            if r["allapot"] != "uj":
                continue
            adat = json.loads(r["adat"])
            if date.fromisoformat(adat["kezdet"]) > ma + timedelta(days=3):
                return {"id": r["id"], **adat}
            self.tarolo.kaland_allit(r["id"], allapot="elavult")
        return None

    def _kaland_uj(self) -> Optional[dict]:
        for lanc in self._kaland_jeloltek():
            adat = self._kaland_adat(lanc)
            azon = self.tarolo.kaland_ment(lanc["kulcs"], json.dumps(adat, ensure_ascii=False), lanc["ar"] // max(1, sum(lanc["ejek"])))
            if azon is not None:  # ami egyszer kiment, nem jön újra
                return {"id": azon, **adat}
        return None

    def kaland_ajanlat(self) -> dict:
        a = self._kaland_nyitott() or self._kaland_uj()
        uzenet = None
        if a is None:
            uzenet = ("Még gyűlnek az egyirányú árak, pár nap múlva lesz mit ajánlani." if not self.tarolo.egyiranyu(self.ora().date().isoformat())
                      else "Most nincs új kaland a beállított keretben.")
        return {"ajanlat": a, "uzenet": uzenet, "beallitas": self.kaland_beallitas()}

    def _kaland_sor(self, azon: object) -> dict:
        r = next((r for r in self.tarolo.kaland_lista() if r["id"] == azon and r["allapot"] == "uj"), None)
        if r is None:
            raise k.NincsMeg("Ez az ajánlat már nem elérhető.")
        return r

    def kaland_mas(self, adat: Mapping) -> dict:
        self.tarolo.kaland_allit(self._kaland_sor(adat.get("id"))["id"], allapot="masik")
        return self.kaland_ajanlat()

    def kaland_kerem(self, adat: Mapping) -> dict:
        r = self._kaland_sor(adat.get("id"))
        a = json.loads(r["adat"])
        ut = self.ut_letrehoz({"megallok": a["megallok"], "kezdet": a["kezdet"], "szakaszok": a["labak"], "utasok": adat.get("utasok")})
        self.tarolo.kaland_allit(r["id"], allapot="elfogadva", ut_id=ut["id"])
        return ut

    def kaland_kartya(self) -> dict:
        """A reggeli kártya adata: kéthetente egy; hetente csak akkor, ha legalább 25%-kal olcsóbb a megszokottnál."""
        sorok = self.tarolo.kaland_lista()
        utolso = max((r["kartyan"] for r in sorok if r["kartyan"]), default=None)
        kora = (self.ora() - datetime.fromisoformat(utolso.replace("Z", "+00:00"))).days if utolso else None
        if kora is not None and kora < KARTYA_SURGOS_NAPOK:
            return {"v": 1, "kaland": None}
        a = self._kaland_nyitott() or self._kaland_uj()
        if a is None:
            return {"v": 1, "kaland": None}
        if kora is not None and kora < KARTYA_NAPOK:
            elozo = [r["ar_per_nap"] for r in sorok if r["id"] != a["id"] and r["ar_per_nap"]]
            if not elozo or a["ar"] / max(1, a["ejszaka"]) > SURGOS_ARANY * median(elozo):
                return {"v": 1, "kaland": None}
        self.tarolo.kaland_allit(a["id"], kartyan=k.format_ts(self.ora()))
        self._kartya_fajl(a)
        return {"v": 1, "kaland": {x: a[x] for x in ("id", "cim", "kezdet", "veg", "ejszaka", "ar", "kockazat")}
                | {"lekerve": min(s["lekerve"] for s in a["labak"])}}

    def _kartya_fajl(self, a: Mapping) -> None:
        """A reggeli kártya fájlja. Csak új kártyánál íródik: az olvasó a módosítás idejéből tudja, mikor avult el."""
        link = (self.env.get("UTAZAS_WANDER_LINK") or "").strip() or a["labak"][0]["link"]
        ir_json(Path(self.env.get(KARTYA_ENV) or KARTYA_FAJL).expanduser(),
                {"cim": a["cim"], "ar_ft": a["ar"], "allomasok": [m["varos"] for m in a["megallok"]], "link": link})
