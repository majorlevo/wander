"""Foglalás beillesztése: szöveg vagy PDF → javaslat → jóváhagyás után út. A `Szolgaltatas` része.

A feltöltött fájl és a beillesztett szöveg nem tárolódik: a PDF a `pdftotext` bemenetén megy át, ideiglenes fájl nélkül.
A foglalási szám és a nyitókód csak a jóváhagyás után kerül az úthoz.
"""

from __future__ import annotations

import base64
import binascii
import json
import subprocess
from datetime import date
from typing import Mapping, Optional

from .. import foglalas
from . import kozos as k

MAX_SZOVEG = 200_000
MAX_PDF = 4 * 1024 * 1024
PDFTOTEXT = ("pdftotext", "-layout", "-q", "-l", "20", "-", "-")


class FoglalasMixin:
    def _pdf_szoveg(self, b64: object) -> str:
        try:
            adat = base64.b64decode(str(b64), validate=True)
        except (binascii.Error, ValueError):
            raise k.Hiba("A fájl nem olvasható.") from None
        if not adat.startswith(b"%PDF") or len(adat) > MAX_PDF:
            raise k.Hiba("Legfeljebb 4 MB-os PDF-et tölts fel.")
        try:
            r = subprocess.run(PDFTOTEXT, input=adat, capture_output=True, timeout=30, check=True)
        except FileNotFoundError:
            raise k.Hiba("A PDF-olvasó nincs telepítve. Illeszd be a visszaigazolás szövegét.") from None
        except (subprocess.SubprocessError, OSError):
            raise k.Hiba("Ezt a PDF-et nem tudtam elolvasni. Illeszd be a szövegét.") from None
        return r.stdout.decode("utf-8", "replace")

    def _varos_repterhez(self, kod: str) -> Optional[str]:
        if kod == "BUD" or kod in self.varosok:
            return kod
        return next((c for c, v in sorted(self.varosok.items()) if kod in v.get("repterek", ())), None)

    def foglalas_olvas(self, adat: Mapping) -> dict:
        """Javaslat a beillesztett visszaigazolásból; semmit nem ment."""
        szoveg = self._pdf_szoveg(adat["pdf"]) if adat.get("pdf") else str(adat.get("szoveg") or "")
        if not szoveg.strip():
            raise k.Hiba("Illeszd be a visszaigazolás szövegét, vagy válaszd ki a PDF-et.")
        t = foglalas.olvas(szoveg[:MAX_SZOVEG], self.varosok)
        labak = [{**x, "mod": "repulo", "honnan": self._varos_repterhez(x["honnan"]), "hova": self._varos_repterhez(x["hova"])} for x in t["repulok"]]
        labak += [{**x, "mod": "fold", "jarat": None} for x in t["vonatok"]]
        labak = sorted((x for x in labak if x["honnan"] and x["hova"]), key=lambda x: (x["nap"], x["oi"] or ""))
        for x in labak:
            x["honnan_nev"], x["hova_nev"] = self.varos_nev(x["honnan"]), self.varos_nev(x["hova"])
        szall = t["szallasok"]
        if not labak and not szall:
            raise k.Hiba("Nem találtam benne repülőt, vonatot vagy szállást. A teljes visszaigazolást illeszd be.")
        hianyzik = []
        # megállók: ahová megérkezünk, és ahonnan később továbbindulunk
        megallok = []
        for i, x in enumerate(labak):
            if x["hova"] == "BUD":
                continue
            kov = labak[i + 1]["nap"] if i + 1 < len(labak) else next((s["ig"] for s in szall if s["ig"] > x["nap"]), None)
            megallok.append({"cel": x["hova"], "tol": x["nap"], "ig": kov})
        if not megallok:
            megallok = [{"cel": s["cel"], "tol": s["tol"], "ig": s["ig"]} for s in szall]
        if not megallok or any(not m["cel"] for m in megallok):
            hianyzik.append("a város")
        if any(not m["ig"] for m in megallok):
            hianyzik.append("a hazaindulás napja")
        for m in megallok:
            m["varos"] = self.varos_nev(m["cel"]) if m["cel"] else None
        for s in szall:
            s["cel"] = s["cel"] or next((m["cel"] for m in megallok if m["ig"] and m["tol"] <= s["tol"] < m["ig"]), None)
        return {"labak": labak, "megallok": megallok, "szallasok": szall, "foglalasszam": t["foglalasszam"], "ar": t["ar"],
                "ar_idegen": t["ar_idegen"], "hianyzik": hianyzik}

    def foglalas_ment(self, adat: Mapping) -> dict:
        """A jóváhagyott javaslatból út: egy város → sima út a megadott jeggyel; több → körút. Meglévő azonos útra nem készül második."""
        labak = [x for x in adat.get("labak") or [] if isinstance(x, Mapping)][:12]
        megallok = [x for x in adat.get("megallok") or [] if isinstance(x, Mapping)][:8]
        szall = [x for x in adat.get("szallasok") or [] if isinstance(x, Mapping)][:8]
        if not megallok:
            raise k.Hiba("Hiányzik a város és a dátum.")
        napok = []
        for m in megallok:
            tol, ig = k._datum(m.get("tol")), k._datum(m.get("ig"))
            if self.varos(str(m.get("cel") or "")) is None or tol is None or ig is None or ig <= tol:
                raise k.Hiba("Minden megállóhoz kell város, érkezés és továbbindulás.")
            napok.append((str(m["cel"]).upper(), tol, ig))
        if len(napok) == 1:
            cel, tol, ig = napok[0]
            be = next((x for x in labak if x.get("hova") != "BUD"), {})
            ki = next((x for x in labak if x.get("honnan") == cel), {})
            erk = be.get("oe") if k._datumido(be.get("oe")) else f"{tol.isoformat()}T12:00"
            haza = ki.get("oi") if k._datumido(ki.get("oi")) else f"{ig.isoformat()}T12:00"
            ut = self.ut_letrehoz({"cel": cel, "erkezes": erk, "hazaindulas": haza, "utasok": adat.get("utasok")})
        else:
            par = {(x.get("honnan"), x.get("hova")): x for x in labak}
            pontok = ["BUD"] + [c for c, _, _ in napok] + ["BUD"]
            szakaszok = [dict(par.get((a, b), {})) for a, b in zip(pontok, pontok[1:])]
            ut = self.ut_letrehoz({"megallok": [{"cel": c, "ej": (ig - tol).days} for c, tol, ig in napok],
                                   "kezdet": napok[0][1].isoformat(), "szakaszok": szakaszok, "utasok": adat.get("utasok")})
        ut_id = ut["id"]
        self.megyunk_allit(ut_id, True)  # meglévő foglalásról van szó: megyünk
        for s in szall:
            megallo = next((m for m in self.tarolo.megallok(ut_id) if m["tol"] <= str(s.get("tol")) < m["ig"]), None)
            if megallo is None:
                continue
            nev = str(s.get("nev") or "")[:120] or "Foglalt szállás"
            if s.get("ar") not in (None, ""):
                self._szallas_rogzit(ut_id, {"nev": nev, "ar": s["ar"], "cim": s.get("cim")}, k.format_ts(self.ora()), megallo)
                eid = [e["id"] for e in self.tarolo.elemek(ut_id) if e["tipus"] == "szallas" and e["megallo_id"] == megallo["id"]][-1]
            else:  # az ár ismeretlen (vagy idegen pénznemű): a szállás ettől még megvan
                eid = self.tarolo.elem_hozzaad(ut_id, "szallas", nev, forras="kézi")
                self.tarolo.rogzit(eid, True)
                self.tarolo.elem_allit(eid, megallo_id=megallo["id"])
                self._szallas_hely_ment(ut_id, eid, {"cim": s.get("cim")}, megallo)
            self._titok_ment(ut_id, eid, {"kod": s.get("kod"), "ajtokod": s.get("ajtokod"), "cim": s.get("cim")})
        if adat.get("foglalasszam"):
            self._titok_ment(ut_id, 0, {"kod": adat["foglalasszam"]})
        return self.ut_reszletek(ut_id)

    def _titok_ment(self, ut_id: int, elem_id: int, adatok: Mapping) -> None:
        jo = {x: str(y)[:160] for x, y in adatok.items() if y}
        if jo:
            self.tarolo.megkotes_allit(ut_id, f"foglalas:{elem_id}", json.dumps(jo, ensure_ascii=False))

    def foglalas_adatok(self, ut_id: int) -> list:
        """Foglalási számok, címek, nyitókódok: csak a háztartás azonosított eszközének adható ki."""
        nevek = {e["id"]: e["cim"] for e in self.tarolo.elemek(ut_id)}
        ki = []
        for kulcs, ertek in self.tarolo.megkotesek(ut_id).items():
            if kulcs.startswith("foglalas:"):
                elem = int(kulcs.split(":")[1])
                if elem == 0 or elem in nevek:
                    ki.append({"nev": nevek.get(elem, "Utazás"), **json.loads(ertek)})
        return ki
