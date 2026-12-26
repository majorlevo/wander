"""Naptár-fájl (RFC 5545): egész napos események letöltéshez. Tiszta függvények; semmit nem küld sehová."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

IDOZONA = "Europe/Budapest"
MAX_NAP = 62


def _szoveg(x: str) -> str:
    x = "".join(c for c in x.replace("\r\n", "\n") if c == "\n" or c >= " ")
    return x.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _tordel(sor: str) -> str:
    """Legfeljebb 75 bájtos sorok (3.1); a folytatás szóközzel indul, ékezetes betű nem törik ketté."""
    ki, akt = [], ""
    for c in sor:
        if len((akt + c).encode("utf-8")) > 75:
            ki.append(akt)
            akt = " "
        akt += c
    return "\r\n".join([*ki, akt])


def ics(esemenyek: Sequence[Mapping[str, Any]], most: datetime) -> bytes:
    """Esemény: uid, cim, kezdet, veg (ÉÉÉÉ-HH-NN, a veg napja még benne van), leiras, hely."""
    belyeg = most.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    sorok = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Wander//utazas-tervezo//HU", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-TIMEZONE:{IDOZONA}"]
    for e in esemenyek:
        utan = date.fromisoformat(e["veg"]) + timedelta(days=1)  # a DTEND már nem része az eseménynek
        if e.get("ido"):  # időpontos esemény (UTC)
            idok = [f"DT{nev}:{t.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}" for nev, t in zip(("START", "END"), e["ido"])]
        else:
            idok = [f"DTSTART;VALUE=DATE:{date.fromisoformat(e['kezdet']):%Y%m%d}", f"DTEND;VALUE=DATE:{utan:%Y%m%d}"]
        sorok += ["BEGIN:VEVENT", f"UID:{e['uid']}", f"DTSTAMP:{belyeg}", *idok, f"SUMMARY:{_szoveg(e['cim'])}"]
        if e.get("leiras"):
            sorok.append(f"DESCRIPTION:{_szoveg(e['leiras'])}")
        if e.get("hely"):
            sorok.append(f"LOCATION:{_szoveg(e['hely'])}")
        sorok.append("END:VEVENT")
    sorok.append("END:VCALENDAR")
    return ("\r\n".join(_tordel(s) for s in sorok) + "\r\n").encode("utf-8")


def ut_esemeny(u: Mapping[str, Any]) -> dict:
    """Az app `ut_reszletek` adatából. Személyek neve nem kerül bele."""
    reszek = []
    oe, vi = u.get("oe") or "", u.get("vi") or ""
    if "T" in oe:
        reszek.append(f"Érkezés: {oe.replace('T', ' ')} (helyi idő)")
    if "T" in vi:
        reszek.append(f"Hazaindulás: {vi.replace('T', ' ')} (helyi idő)")
    sz = u["reszek"]["szallas"]
    if sz["kesz"] and sz["nev"]:
        reszek.append(f"Szállás: {sz['nev']}")
    return {"uid": f"wander-ut-{u['id']}@wander", "cim": f"Utazás: {u['cim']}", "kezdet": u["kezdet"], "veg": u["veg"],
            "leiras": "\n".join(reszek), "hely": u["cim"]}


def szabadsag_esemeny(kezdet: str, veg: str, kivett: Sequence[str]) -> dict:
    """ValueError, ha a dátum hibás vagy az időszak értelmetlen."""
    a, b = date.fromisoformat(kezdet), date.fromisoformat(veg)
    napok = [date.fromisoformat(x).isoformat() for x in kivett[:MAX_NAP]]
    if len(kezdet) != 10 or len(veg) != 10 or not 0 <= (b - a).days < MAX_NAP:
        raise ValueError("hibás időszak")
    return {"uid": f"wander-szabadsag-{a:%Y%m%d}-{b:%Y%m%d}@wander", "cim": f"Szabadság: {(b - a).days + 1} nap pihenés",
            "kezdet": a.isoformat(), "veg": b.isoformat(), "leiras": "Ki kell venni: " + ", ".join(napok) if napok else "", "hely": ""}
