"""Körút: egy út több megállóval. A `Szolgaltatas` része (mixin).

  - egy megálló: város, érkezés napja (`tol`), továbbindulás napja (`ig`); a szakaszok `utazas` elemek (`honnan`, `hova`, `mod`),
    a szakasz a CÉL megállóhoz tartozik, a hazaútnak nincs megállója;
  - a megállónkénti nézetek (napok, étel, herceg, szállás) a meglévő egyvárosos kódot használják egy „látszat-úttal”;
  - ismeretlen ár és menetidő `None`: az összegben nem nulla, hanem külön felsorolva; vonat- és buszjegy árát nem ismerjük.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from home_common.fetch import FetchError

from .. import korut, linkek, utvonal
from . import kozos as k

MODOK = {"repulo": "repülő", "fold": "vonat vagy busz", "auto": "autó"}
MAX_MEGALLO, MAX_EJ = 6, 14
INDULAS_ALAP = "10:00"
AR_ELEVULES = timedelta(days=14)  # ennél régebbi egyirányú árat nem használunk


class KorutMixin:
    # -- városok és idők ------------------------------------------------------------------
    def varos_nev(self, cel: str) -> str:
        if cel == "BUD":
            return "Budapest"
        v = self.varos(cel)
        return utvonal.rovid_nev(v["nev"]) if v else cel

    def _zona(self, cel: str) -> str:
        return (self.varos(cel) or {}).get("zona", k.BUDAPEST)

    def _pont_kulcs(self, cel: str) -> str:
        return utvonal.BP if cel == "BUD" else f"kp:{self.terkep.varos_kod[cel]}"

    def menetido(self, a: str, b: str, *, keres: bool = False) -> Optional[utvonal.Menet]:
        """Földi menetidő két város közt a tárból; `keres`: ha nincs vagy lejárt, egy Transitous-kérés (kerettel)."""
        kulcs = utvonal.par(self._pont_kulcs(a), self._pont_kulcs(b))
        tar = self._menet()
        van = tar.mind()
        if keres and self.utv_fetcher is not None and tar.lejart(van.get(kulcs)):
            try:
                utvonal.lekerdez(self.utv_fetcher, tar, self.terkep, kulcs, self.ma())
            except (FetchError, ValueError, KeyError, TypeError, AttributeError):
                pass
            van = tar.mind()
        return van.get(kulcs)

    @staticmethod
    def erkezes_ido(oi: str, perc: int, zona_a: str, zona_b: str) -> str:
        t = datetime.fromisoformat(oi).replace(tzinfo=ZoneInfo(zona_a)) + timedelta(minutes=perc)
        return t.astimezone(ZoneInfo(zona_b)).strftime("%Y-%m-%dT%H:%M")

    def repterek_of(self, cel: str) -> list[str]:
        if cel == "BUD":
            return ["BUD"]
        v = self.varos(cel)
        return list(v.get("repterek") or self.terkep.repterek(self.terkep.varos_kod[cel])) if v else [cel]

    def egyiranyu_friss(self, tol: str) -> list:
        return self.tarolo.egyiranyu(tol, k.format_ts(self.ora() - AR_ELEVULES))

    def egyiranyu_ar(self, honnan: str, hova: str, nap: str) -> Optional[dict]:
        """A tárolt egyirányú árak közül a legolcsóbb erre a napra, a két város bármelyik repterével."""
        a, b = set(self.repterek_of(honnan)), set(self.repterek_of(hova))
        jok = [s for s in self.egyiranyu_friss(nap) if s["nap"] == nap and s["honnan"] in a and s["hova"] in b and s["ar"] is not None]
        return min(jok, key=lambda s: s["ar"], default=None)

    # -- létrehozás -------------------------------------------------------------------------
    def _korut_ellenoriz(self, adat: Mapping) -> tuple:
        lista = adat.get("megallok")
        if not isinstance(lista, list) or not 2 <= len(lista) <= MAX_MEGALLO:
            raise k.Hiba(f"A körúthoz 2–{MAX_MEGALLO} várost adj meg.")
        kezdet = k._datum(adat.get("kezdet"))
        if kezdet is None:
            raise k.Hiba("Add meg az indulás napját.")
        megallok = []
        for m in lista:
            cel = str(m.get("cel") or "").upper() if isinstance(m, Mapping) else ""
            if self.varos(cel) is None:
                raise k.Hiba("Válassz várost a listából.")
            if megallok and self.terkep.varos_kod[megallok[-1][0]] == self.terkep.varos_kod[cel]:
                raise k.Hiba("Két egymás utáni megálló ne legyen ugyanaz a város.")
            megallok.append((cel, k._egesz(m.get("ej"), "éjszakák száma", 1, MAX_EJ)))
        if sum(e for _, e in megallok) > k.MAX_UT_NAP:
            raise k.Hiba(f"Legfeljebb {k.MAX_UT_NAP} napos utat tervezek.")
        return kezdet, megallok

    def korut_letrehoz(self, adat: Mapping, idk: list) -> dict:
        kezdet, megallok = self._korut_ellenoriz(adat)
        modok = {kulcs: adat.get(kulcs) if adat.get(kulcs) in MODOK else alap
                 for kulcs, alap in (("oda", "repulo"), ("kozte", "fold"), ("haza", "repulo"))}
        adott = adat.get("szakaszok") if isinstance(adat.get("szakaszok"), list) else []
        t = self.tarolo
        nev = " · ".join(self.varos_nev(c) for c, _ in megallok)
        tol, datumok = kezdet, []
        for cel, ej in megallok:
            datumok.append((cel, tol, tol + timedelta(days=ej)))
            tol += timedelta(days=ej)
        ut_id = t.ut_letrehoz(nev, megallok[0][0], kezdet.isoformat(), tol.isoformat(), megallo=False)
        idk_m = [t.megallo_hozzaad(ut_id, i + 1, cel, a.isoformat(), b.isoformat(), nev=self.varos_nev(cel))
                 for i, (cel, a, b) in enumerate(datumok)]
        pontok = ["BUD"] + [c for c, _ in megallok] + ["BUD"]
        napok = [kezdet] + [a for _, a, _ in datumok[1:]] + [tol]
        lekerdezes = 0
        for i, nap in enumerate(napok):
            a, b = pontok[i], pontok[i + 1]
            s = adott[i] if i < len(adott) and isinstance(adott[i], Mapping) else {}
            mod = s.get("mod") if s.get("mod") in MODOK else modok["oda" if i == 0 else "haza" if i == len(napok) - 1 else "kozte"]
            oi = s.get("oi") if k._datumido(s.get("oi")) and s["oi"][:10] == nap.isoformat() else None
            oe = s.get("oe") if k._datumido(s.get("oe")) else None
            ar = s.get("ar") if isinstance(s.get("ar"), int) and not isinstance(s.get("ar"), bool) and s["ar"] >= 0 else None
            lekerve, jarat = s.get("lekerve"), s.get("jarat")
            if mod == "repulo" and ar is None:
                e = self.egyiranyu_ar(a, b, nap.isoformat())
                if e:
                    ar, lekerve, jarat = e["ar"], e["lekerve"], e["jarat"]
                    oi, oe = oi or e["indul"], oe or e["erkezik"]
            if i == 0 and not oe and k._hh_perc(adat.get("erkezes")) is not None:
                oe = f"{nap.isoformat()}T{adat['erkezes']}"
            if i == len(napok) - 1 and not oi and k._hh_perc(adat.get("hazaindulas")) is not None:
                oi = f"{nap.isoformat()}T{adat['hazaindulas']}"
            if mod != "repulo" and not oi:
                oi = f"{nap.isoformat()}T{INDULAS_ALAP}"
                m = None
                if mod == "fold":
                    m = self.menetido(a, b, keres=lekerdezes < utvonal.KATTINTAS_MAX)
                    lekerdezes += 1
                if m and m.perc is not None:
                    oe = self.erkezes_ido(oi, m.perc, self._zona(a), self._zona(b))
            cim = f"{self.varos_nev(a)} → {self.varos_nev(b)}" + (f" ({jarat})" if jarat else "")
            if isinstance(s.get("megj"), str):
                cim += f" – {s['megj'][:120]}"
            eid = t.elem_hozzaad(ut_id, "utazas", cim, kezdet=oi or nap.isoformat(), veg=oe, ar=ar,
                                 ar_ideje=(lekerve or k.format_ts(self.ora())) if ar is not None else None,
                                 forras="FR" if str(jarat or "").startswith("FR") else "kézi")
            t.elem_allit(eid, honnan=a, hova=b, mod=mod, megallo_id=idk_m[i] if i < len(idk_m) else None)
        t.utasok_beallit(ut_id, idk)
        return self.ut_reszletek(ut_id)

    # -- javaslat: sorrend, indulás napja, közlekedés ----------------------------------------
    def _ablak(self, adat: Mapping, hossz: int) -> tuple:
        """Az időablak: `tol`–`ig`, vagy `honap` (ÉÉÉÉ-HH, az út a hónapban indul); különben a következő két hónap."""
        ma = self.ora().astimezone(ZoneInfo(k.BUDAPEST)).date()
        tol, ig, honap = k._datum(adat.get("tol")), k._datum(adat.get("ig")), str(adat.get("honap") or "")
        if tol and ig:
            if ig - tol < timedelta(days=hossz) or (ig - tol).days > 92:
                raise k.Hiba(f"Az időablak legyen legalább {hossz} éj és legfeljebb három hónap.")
        elif honap:
            elso = k._datum(honap + "-01")
            if elso is None:
                raise k.Hiba("A hónap ÉÉÉÉ-HH alakú legyen.")
            tol, ig = elso, elso + timedelta(days=monthrange(elso.year, elso.month)[1] - 1 + hossz)
        else:
            tol, ig = ma + timedelta(days=14), ma + timedelta(days=74)
        return max(tol, ma + timedelta(days=1)), ig

    def korut_terv(self, adat: Mapping) -> dict:
        """Legfeljebb három változat a megadott városokra; semmit nem ment."""
        varosok = adat.get("varosok")
        if not isinstance(varosok, list) or not 2 <= len(varosok) <= 5:
            raise k.Hiba("A javaslathoz 2–5 várost adj meg.")
        varosok = [str(c).upper() for c in varosok]
        if any(self.varos(c) is None for c in varosok) or len({self.terkep.varos_kod[c] for c in varosok}) != len(varosok):
            raise k.Hiba("Különböző városokat válassz a listából.")
        osszes = k._egesz(adat.get("ejszaka") or 2 * len(varosok), "éjszakák száma", len(varosok), k.MAX_UT_NAP)
        tol, ig = self._ablak(adat, osszes)
        menetek: dict = {}
        hianyos, keresek = False, 0
        pontok = ["BUD", *varosok]
        for i, a in enumerate(pontok):
            for b in pontok[i + 1:]:
                van = self._menet().mind().get(utvonal.par(self._pont_kulcs(a), self._pont_kulcs(b)))
                keres = self.utv_fetcher is not None and self._menet().lejart(van)
                if keres and keresek >= utvonal.KATTINTAS_MAX:
                    hianyos, keres = True, False
                keresek += keres
                m = self.menetido(a, b, keres=keres)
                menetek[a, b] = menetek[b, a] = m.perc if m else None
        arak: dict = {}
        for s in self.egyiranyu_friss(tol.isoformat()):
            if s["ar"] is not None:
                arak.setdefault(s["nap"], []).append(s)
        repterek = {c: set(self.repterek_of(c)) for c in pontok}

        def valasztek(a: str, b: str, nap: date) -> list:
            ki = []
            jok = [s for s in arak.get(nap.isoformat(), ()) if s["honnan"] in repterek[a] and s["hova"] in repterek[b]]
            if jok:
                e = min(jok, key=lambda s: s["ar"])
                perc = None
                if e["indul"] and e["erkezik"]:
                    kul = datetime.fromisoformat(e["erkezik"]).replace(tzinfo=ZoneInfo(self._zona(b))) \
                        - datetime.fromisoformat(e["indul"]).replace(tzinfo=ZoneInfo(self._zona(a)))
                    perc = int(kul.total_seconds() // 60) + korut.REPTERI_RAHAGYAS
                ki.append({"mod": "repulo", "ar": e["ar"], "perc": perc, "oi": e["indul"], "oe": e["erkezik"], "lekerve": e["lekerve"], "jarat": e["jarat"]})
            if menetek[a, b] is not None:
                ki.append({"mod": "fold", "ar": None, "perc": menetek[a, b], "oi": None, "oe": None, "lekerve": None, "jarat": None})
            return ki or [{"mod": "repulo" if "BUD" in (a, b) else "fold", "ar": None, "perc": None, "oi": None, "oe": None, "lekerve": None, "jarat": None}]

        valtozatok = korut.tervez(korut.ejszakak(varosok, osszes), tol, ig, valasztek)
        for v in valtozatok:
            for s in v["szakaszok"]:
                s["honnan_nev"], s["hova_nev"] = self.varos_nev(s["honnan"]), self.varos_nev(s["hova"])
            v["cim"] = " → ".join(self.varos_nev(m["cel"]) for m in v["megallok"])
            v["ar_ismert"] = sum(s["ar"] or 0 for s in v["szakaszok"])
            v["ismeretlen_ar"] = [f"{s['honnan_nev']} → {s['hova_nev']}" for s in v["szakaszok"] if s["ar"] is None]
            v["perc"] = sum(s["perc"] or 0 for s in v["szakaszok"])
            v["ido_ismeretlen"] = sum(s["perc"] is None for s in v["szakaszok"])
        uzenet = []
        if hianyos:
            uzenet.append("Néhány menetidő még hiányzik; kérd újra, és pontosabb lesz.")
        if not arak:
            uzenet.append("Egyirányú repülőárat erre az időre még nem gyűjtöttem.")
        return {"valtozatok": valtozatok, "tol": tol.isoformat(), "ig": ig.isoformat(), "uzenet": " ".join(uzenet) or None}

    # -- megállónkénti látszat-út -------------------------------------------------------------
    def _mostani_megallo(self, megallok: Sequence[dict]) -> dict:
        """A mai naphoz tartozó megálló (átutazó napon az, ahová érkezünk); az úton kívül az első."""
        jo = megallok[0]
        for m in megallok:
            ma = self.ora().astimezone(ZoneInfo(self._zona(m["cel"]))).date().isoformat()
            if m["tol"] <= ma <= m["ig"]:
                jo = m
        return jo

    def _megallo_alap(self, alap: dict, megallo: Optional[int]) -> dict:
        lista = alap["megallok"]
        if megallo is None:
            m = self._mostani_megallo(lista)
        else:
            m = next((x for x in lista if x["id"] == megallo), None)
            if m is None:
                raise k.NincsMeg("Nincs ilyen megálló.")
        i = lista.index(m)
        szak = self._szakaszok(alap["elemek"], lista)
        be, ki = szak[i], szak[i + 1]
        ido = lambda s: s if k._datumido(s) else None  # noqa: E731
        jarat = {"oi": be and be["kezdet"], "oe": be and ido(be["veg"]), "vi": ki and ido(ki["kezdet"]), "ve": ki and ido(ki["veg"])}
        elemek = [e for e in alap["elemek"] if (e["tipus"] == "szallas" and e["megallo_id"] == m["id"])
                  or (e["tipus"] == "program" and m["tol"] <= e["kezdet"][:10] <= m["ig"])]
        return {**alap, "ut": {**alap["ut"], "cel": m["cel"], "kezdet": m["tol"], "veg": m["ig"], "cim": self.varos_nev(m["cel"])},
                "varos": self.varos(m["cel"]), "jarat": jarat, "elemek": elemek, "megallo": m, "utolso": i == len(lista) - 1,
                "erk_mod": be["mod"] if be else "repulo", "haza_mod": ki["mod"] if ki else "repulo", "be_szakasz": be}

    @staticmethod
    def _szakaszok(elemek: Sequence[dict], megallok: Sequence[dict]) -> list:
        """A szakaszok útirány szerint: [BUD→1., 1.→2., …, utolsó→BUD]; hiányzó helyén None."""
        utak = [e for e in elemek if e["tipus"] == "utazas" and e["honnan"]]
        ki = [next((e for e in utak if e["megallo_id"] == m["id"]), None) for m in megallok]
        return ki + [next((e for e in utak if e["megallo_id"] is None), None)]

    # -- a körút áttekintése ----------------------------------------------------------------
    def _szakasz_linkek(self, e: Mapping, fo: int) -> list:
        a, b, nap = e["honnan"], e["hova"], e["kezdet"][:10]
        if e["mod"] == "repulo":
            ra, rb = self.repterek_of(a)[0], self.repterek_of(b)[0]
            return [{"nev": "Ryanair", "url": linkek.ryanair_egyiranyu(ra, rb, nap, fo)},
                    {"nev": "Google Flights", "url": linkek.google_flights_egyiranyu(ra, rb, nap)}]
        q = {"api": 1, "origin": self.varos_nev(a), "destination": self.varos_nev(b),
             "travelmode": "driving" if e["mod"] == "auto" else "transit"}
        return [{"nev": "Útvonal és jegy", "url": "https://www.google.com/maps/dir/?" + urlencode(q)}]

    def korut_reszletek(self, alap: dict) -> dict:
        ut, fo, lista = alap["ut"], alap["fo"], alap["megallok"]
        szak = []
        for e in self._szakaszok(alap["elemek"], lista):
            if e is None:
                continue
            szak.append({"id": e["id"], "honnan": e["honnan"], "hova": e["hova"], "honnan_nev": self.varos_nev(e["honnan"]),
                         "hova_nev": self.varos_nev(e["hova"]), "mod": e["mod"], "mod_nev": MODOK.get(e["mod"], e["mod"]),
                         "kezdet": e["kezdet"], "veg": e["veg"], "ar": e["ar"], "ar_ideje": e["ar_ideje"],
                         "kesz": bool(e["rogzitett"]), "linkek": self._szakasz_linkek(e, fo)})
        megallok = []
        for m in lista:
            v = self.varos(m["cel"])
            sz = next((e for e in reversed(alap["elemek"]) if e["tipus"] == "szallas" and e["megallo_id"] == m["id"]), None)
            d = {"id": m["id"], "cel": m["cel"], "varos": self.varos_nev(m["cel"]), "orszag": v["orszag"], "tol": m["tol"], "ig": m["ig"],
                 "ejszaka": (date.fromisoformat(m["ig"]) - date.fromisoformat(m["tol"])).days,
                 "szallas": {"kesz": bool(sz and sz["rogzitett"]), "nev": sz["cim"] if sz else None, "ar": sz["ar"] if sz else None,
                             "link": sz["link"] if sz else None, "ar_ideje": sz["ar_ideje"] if sz else None,
                             "forras": sz["forras"] if sz else None},
                 "linkek": {x: y for x, y in linkek.mind(self.repterek_of(m["cel"])[0], v["angol"], m["tol"], m["ig"], fo).items()
                            if x in ("booking", "airbnb")},
                 "tudnivalo": self._tudnivalo(v, None), "herceg": self._herceg_cimkek(m["cel"])}
            if self.radar_link:
                d["radar_link"] = linkek.radar(self.radar_link, v["angol"])
                d["radar_link_tavoli"] = linkek.radar(self.radar_link_tavoli, v["angol"])
            fok = self.fok(m["cel"], int(m["tol"][5:7]))
            if fok is not None:
                d["fok"] = fok
            megallok.append(d)
        ismeretlen = [f"{s['honnan_nev']} → {s['hova_nev']}" for s in szak if s["ar"] is None] \
            + [f"szállás: {m['varos']}" for m in megallok if m["szallas"]["ar"] is None]
        ossz = sum(s["ar"] * fo for s in szak if s["ar"] is not None) + sum(m["szallas"]["ar"] for m in megallok if m["szallas"]["ar"] is not None)
        kesz = {"ut": bool(szak) and all(s["kesz"] for s in szak), "szallas": all(m["szallas"]["kesz"] for m in megallok),
                "napok": alap["mk"].get("kesz:napok") == "1"}
        nevek = {"ut": "Utazás", "szallas": "Szállás", "napok": "Napok"}
        return {"korut": True, "elonezet": bool(ut["elonezet"]), "id": ut["id"], "cim": ut["cim"], "cel": ut["cel"], "kezdet": ut["kezdet"],
                "veg": ut["veg"], "zona": self._zona(self._mostani_megallo(lista)["cel"]), "oi": None, "oe": None, "vi": None, "ve": None,
                "ora": None, "ora_ismeretlen": True,
                "ejszaka": (date.fromisoformat(ut["veg"]) - date.fromisoformat(ut["kezdet"])).days, "fo": fo, "utasok": alap["utasok"],
                "tempo": self._tempo(alap), "megallok": megallok, "szakaszok": szak,
                "fixek": [{"id": e["id"], "nev": e["cim"], "nap": e["kezdet"][:10], "kezd": e["kezdet"][11:16], "veg": e["veg"][11:16]}
                          for e in alap["elemek"] if e["tipus"] == "program" and e["rogzitett"]],
                "reszek": {"ut": {"kesz": kesz["ut"]},
                           "szallas": {"kesz": kesz["szallas"], "nev": " · ".join(m["szallas"]["nev"] for m in megallok if m["szallas"]["nev"]) or None},
                           "napok": {"kesz": kesz["napok"]}},
                "osszes": {"ossz": ossz, "kivalasztott": [n for x, n in nevek.items() if kesz[x]],
                           "nyitott": [n for x, n in nevek.items() if not kesz[x]], "ismeretlen_ar": ismeretlen, "fo": fo},
                "keret": self.keret()}

    def szakasz_valaszt(self, alap: Mapping, adat: Mapping, igen: bool) -> None:
        """Egy szakasz ára, időpontja és kiválasztása."""
        e = next((e for e in alap["elemek"] if e["id"] == adat.get("azon") and e["tipus"] == "utazas" and e["honnan"]), None)
        if e is None:
            raise k.NincsMeg("Nincs ilyen szakasz.")
        idok = {}
        for kulcs, mezo in (("oi", "kezdet"), ("oe", "veg")):
            if adat.get(kulcs) not in (None, ""):
                if k._datumido(adat[kulcs]) is None or (kulcs == "oi" and adat[kulcs][:10] != e["kezdet"][:10]):
                    raise k.Hiba("Az időpont ÉÉÉÉ-HH-NNTÓÓ:PP alakú legyen, az indulás napja nem változhat.")
                idok[mezo] = adat[kulcs]
        self.tarolo.elem_allit(e["id"], **idok)
        if adat.get("ar") not in (None, ""):
            self.tarolo.ar_frissit(e["id"], k._egesz(adat["ar"], "ár fejenként", 0, 9_999_999), k.format_ts(self.ora()), "kézi")
        self.tarolo.rogzit(e["id"], igen)
