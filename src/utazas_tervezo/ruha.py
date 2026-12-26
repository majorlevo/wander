"""Mit vegyek fel: réteg-szabályok egy táblában, hőérzet, eső, szél és UV alapján; sétálós városnézéshez, felnőtteknek.

A `clo` értékek SZOKÁSOS, TÁBLÁZATOS BECSLÉSEK (ASHRAE 55 jellegű ruházati hőszigetelés), nem mérések: arra valók, hogy a
sávok sorrendje ellenőrizhető legyen (hidegebb hőérzethez sosem kevesebb ruha). Általános tájékoztatás, nem orvosi tanács.
Személyes (egészségi) adatot nem használ. Tiszta függvények, hálózat nélkül.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

# darab -> (név, clo-becslés)
DARABOK: dict[str, tuple[str, float]] = {
    "polo": ("rövid ujjú póló", 0.08),
    "hosszu_ujju": ("hosszú ujjú felső", 0.20),
    "rovidnadrag": ("rövidnadrág vagy szoknya", 0.08),
    "konnyu_nadrag": ("könnyű hosszúnadrág", 0.15),
    "nadrag": ("hosszúnadrág", 0.24),
    "alaoltozet": ("meleg aláöltözet", 0.30),
    "vekony_pulover": ("vékony pulóver", 0.25),
    "pulover": ("meleg pulóver vagy polár", 0.35),
    "vastag_pulover": ("vastag polár", 0.45),
    "dzseki": ("könnyű dzseki", 0.35),
    "atmeneti_kabat": ("átmeneti kabát", 0.45),
    "telikabat": ("télikabát", 0.70),
    "vastag_kabat": ("vastag télikabát", 0.80),
    "vekony_sal": ("vékony sál", 0.04),
    "sapka": ("meleg sapka", 0.03),
    "sal": ("sál", 0.04),
    "kesztyu": ("kesztyű", 0.05),
    "vastag_zokni": ("vastag zokni", 0.03),
}

# Hőérzet-sávok, a melegtől a hideg felé. Egy sor: (ettől a hőérzettől °C, alapréteg, középső, külső, kiegészítő).
# A sáv alsó határa még a sávhoz tartozik. Az utolsó sor mindent lefed, ami hidegebb.
SAVOK: tuple[tuple[float, tuple, tuple, tuple, tuple], ...] = (
    (27, ("polo", "rovidnadrag"), (), (), ()),
    (22, ("polo", "konnyu_nadrag"), (), (), ()),
    (17, ("polo", "konnyu_nadrag"), ("vekony_pulover",), (), ()),
    (12, ("hosszu_ujju", "nadrag"), ("vekony_pulover",), ("dzseki",), ()),
    (7, ("hosszu_ujju", "nadrag"), ("pulover",), ("atmeneti_kabat",), ("vekony_sal",)),
    (1, ("hosszu_ujju", "nadrag"), ("pulover",), ("telikabat",), ("sapka",)),
    (-6, ("alaoltozet", "hosszu_ujju", "nadrag"), ("pulover",), ("telikabat",), ("sapka", "sal", "kesztyu")),
    (-273, ("alaoltozet", "hosszu_ujju", "nadrag"), ("vastag_pulover",), ("vastag_kabat",), ("sapka", "sal", "kesztyu", "vastag_zokni")),
)

# Kiegészítő küszöbök
ESO_KABAT = 50  # % esély: esőkabát vagy esernyő
ESO_ESERNYO = 30  # % esély: összecsukható esernyő a biztonság kedvéért
SZELES = 35  # km/h napi legnagyobb szél: külső réteg kell, az esernyő rosszul bírja
SZEL_HATAR_FOK = 22  # ennél melegebb hőérzetnél a szél nem indokol külön kabátot
UV_VEDELEM = 3  # WHO: 3-tól védekezni érdemes (naptej, napszemüveg)
UV_KALAP = 6  # erős UV: kalap vagy napellenzős sapka is
HOSEG = 30  # hőérzet: ettől víz is jusson eszünkbe
NAGY_INGAS = 8  # °C hőérzet-különbség a nap leghidegebb és délutáni szakasza között


def sav(hoerzet: float) -> int:
    """A sáv sorszáma (0 = legmelegebb)."""
    for i, s in enumerate(SAVOK):
        if hoerzet >= s[0]:
            return i
    return len(SAVOK) - 1


def clo(i: int) -> float:
    """Egy sáv becsült hőszigetelése (fehérnemű, zokni, cipő nélkül)."""
    return round(sum(DARABOK[k][1] for csoport in SAVOK[i][1:] for k in csoport), 2)


def _nevek(kulcsok: Sequence[str]) -> list[str]:
    return [DARABOK[k][0] for k in kulcsok]


def nap_ruha(hideg: Optional[float], meleg: Optional[float], *, eso: Optional[float] = None, szel: Optional[float] = None,
             uv: Optional[float] = None, havazas: bool = False) -> Optional[dict]:
    """Egy nap öltözéke. `hideg`: a nap leghűvösebb napszakának hőérzete (erre öltözünk), `meleg`: a délutáni.
    Hőérzet nélkül None (nem találgatunk)."""
    if hideg is None:
        return None
    meleg = hideg if meleg is None else max(meleg, hideg)
    i, j = sav(hideg), sav(meleg)
    _, alap, kozep, kulso, kieg = SAVOK[i]
    alap_n, kozep_n, kulso_n, kieg_n = _nevek(alap), _nevek(kozep), _nevek(kulso), _nevek(kieg)
    szeles = szel is not None and szel >= SZELES
    if szeles and not kulso and hideg < SZEL_HATAR_FOK:
        kulso_n.append("szélálló dzseki")
    if eso is not None and eso >= ESO_KABAT:
        if szeles:
            kulso_n.append("kapucnis esőkabát (szélben az esernyő kevés)")
        else:
            kieg_n.append("esernyő vagy kapucnis esőkabát")
    elif eso is not None and eso >= ESO_ESERNYO:
        kieg_n.append("összecsukható esernyő a biztonság kedvéért")
    if havazas or (hideg < 1 and eso is not None and eso >= ESO_KABAT):
        kieg_n.append("vízálló, jól tapadó cipő")
    if uv is not None and uv >= UV_VEDELEM:
        kieg_n += ["naptej", "napszemüveg"]
    if uv is not None and uv >= UV_KALAP:
        kieg_n.append("kalap vagy napellenzős sapka")
    if meleg >= HOSEG:
        kieg_n.append("kulacs víz")
    # délután levehető: ami a melegebb sávban már nem kell (csak ha az egész réteg elmarad)
    levehet: list[str] = []
    _, _, kozep2, kulso2, kieg2 = SAVOK[j]
    if j < i:
        if kulso and not kulso2 and not (szeles and meleg < SZEL_HATAR_FOK):
            levehet += _nevek(kulso)
        if kozep and not kozep2:
            levehet += _nevek(kozep)
        levehet += _nevek([k for k in kieg if k not in kieg2 and k != "vastag_zokni"])
    return {"alap": alap_n, "kozepso": kozep_n, "kulso": kulso_n, "kiegeszito": kieg_n, "levehet": levehet,
            "nagy_ingas": meleg - hideg >= NAGY_INGAS, "clo": clo(i)}


def ruha_darab(napok_szama: int) -> dict[str, int]:
    """Hány darab menjen (a csomaglista azonosítói szerint). A ruhatanács és a csomaglista is ebből számol."""
    valtas = min(napok_szama + 1, 5)
    return {"cl-underwear": valtas, "cl-socks": valtas, "cl-tops": min(napok_szama, 4),
            "cl-bottoms": 1, "cl-sweater": 1, "cl-shorts": 1}


def ut_ruha(napok: Sequence[Mapping[str, Any]]) -> Optional[dict]:
    """Az egész útra: mit viselj utazáskor (a legvastagabbat), és mi menjen a 40×30×20 cm-es kézipoggyászba.
    `napok`: a nézet napjai (`ruha`, `hideg`, `pakol_hideg`); öltözék nélküli nap kimarad. A tanács a napi jellemző
    értékekből jön (ugyanaz, mint a napoknál); a „szokásos” napok hidegebb szélét csak megjegyzés jelzi."""
    jo = [n for n in napok if n.get("ruha")]
    if not jo:
        return None
    hidegek = [n["hideg"] for n in jo]
    melegek = [n["meleg"] if n.get("meleg") is not None else n["hideg"] for n in jo]
    i = sav(min(hidegek))
    _, _, kozep, kulso, kieg = SAVOK[i]
    if i >= 2:
        viseld = _nevek(kulso) + _nevek(kozep) + ["hosszúnadrág", "zárt, bejáratott cipő"]
    else:  # meleg út: nincs mit „a legvastagabbként” felvenni, csak a repülő hűvöse számít
        viseld = ["könnyű hosszúnadrág", "vékony hosszú ujjú (a gépen hűvös lehet)", "zárt, bejáratott cipő"]

    db = len(jo)
    szamok = ruha_darab(len(napok))  # az út minden napja, az elmúlt és az adat nélküli is
    felso = "póló" if max(melegek) >= 17 else "hosszú ujjú felső"
    taska = [f"{szamok['cl-tops']} db {felso}", f"{szamok['cl-underwear']} váltás fehérnemű és zokni", "1 tartalék nadrág", "pizsama"]
    osszes: list[str] = []  # minden további darab, amit valamelyik nap kér
    for h, m in zip(hidegek, melegek):
        for t in (h, m):
            _, alap, koz, kul, ki = SAVOK[sav(t)]
            osszes += [k for k in (*alap, *koz, *kul, *ki) if k not in ("polo", "hosszu_ujju", "nadrag", "konnyu_nadrag")]
    viselt = set(kulso) | set(kozep)
    if "rovidnadrag" in osszes:
        taska.append("rövidnadrág vagy szoknya")
    if "vekony_pulover" in osszes and "vekony_pulover" not in viselt:
        taska.append("1 vékony pulóver")
    if "dzseki" in osszes and not kulso:
        taska.append("könnyű dzseki")
    for k in ("alaoltozet", "sapka", "sal", "kesztyu", "vastag_zokni", "vekony_sal"):
        if k in osszes:
            taska.append(DARABOK[k][0])
    kiegek = [x for n in jo for x in n["ruha"]["kiegeszito"] + n["ruha"]["kulso"]]
    if any("eső" in x or "esernyő" in x for x in kiegek):
        taska.append("összecsukható esernyő vagy vékony esőkabát")
    if "naptej" in kiegek:
        taska += ["naptej (legfeljebb 100 ml-es flakon)", "napszemüveg"]
    if "kalap vagy napellenzős sapka" in kiegek:
        taska.append("kalap vagy napellenzős sapka")
    megj = []
    if db > 4:
        megj.append("40×30×20 cm-be nagyjából 4 napnyi ruha fér: hosszabb útra moss ki pár darabot, vagy vegyél nagyobb poggyászt.")
    szelso = [n["pakol_hideg"] for n in jo if n.get("tipus") == "szokasos" and n.get("pakol_hideg") is not None]
    if szelso and sav(min(szelso)) > i:
        megj.append(f"A hidegebb napokon a hőérzet {round(min(szelso))} °C körül is lehet: indulás előtt nézd meg újra az előrejelzést.")
    if i >= 6:
        megj.append("A vastag holmi sok helyet foglal: amit lehet, viseld vagy tedd a kabát zsebébe.")
    return {"viseld": viseld, "taska": taska, "megjegyzes": megj}


# ---------------------------------------------------------------------------
# A csomaglista ruha-részének pontosítása (a `packing.py` azonosítóival; új azonosító nincs)
# ---------------------------------------------------------------------------
# azonosító -> (név, kategória, egység, fontos), ha az időadat szerint kell, de az alaplistában nincs rajta
POTOLHATO: dict[str, tuple[str, str, str, bool]] = {
    "cl-coat": ("Meleg télikabát", "Ruházat", "db", True),
    "cl-sweater": ("Vékony pulóver / kardigán", "Ruházat", "db", False),
    "cl-jacket": ("Átmeneti kabát / széldzseki", "Ruházat", "db", True),
    "cl-hat": ("Sapka", "Ruházat", "db", True),
    "cl-scarf": ("Sál / csősál", "Ruházat", "db", False),
    "cl-light-scarf": ("Vékony sál", "Ruházat", "db", False),
    "cl-gloves": ("Kesztyű", "Ruházat", "pár", True),
    "cl-thermal": ("Aláöltözet (hőmegtartó felső/alsó)", "Ruházat", "szett", False),
    "cl-warm-socks": ("Vastag / gyapjú zokni", "Ruházat", "pár", False),
    "cl-boots": ("Vízlepergető bakancs / téli cipő", "Ruházat", "pár", False),
    "cl-shorts": ("Rövidnadrág", "Ruházat", "db", False),
    "cl-sandals": ("Szandál / szellős cipő", "Ruházat", "pár", False),
    "cl-light-layer": ("Könnyű hosszú ujjú (estére / klímához)", "Ruházat", "db", False),
    "cl-cap": ("Napellenzős sapka / kalap", "Ruházat", "db", False),
    "cl-sunglasses": ("Napszemüveg", "Ruházat", "db", False),
    "gear-umbrella": ("Összecsukható esernyő / esőkabát", "Felszerelés & program", "db", False),
    "hyg-sunscreen": ("Naptej (SPF 30–50+)", "Higiénia & egészség", "db", False),
}


def csomag_igeny(napok: Sequence[Mapping[str, Any]], *, szelen: bool = False) -> dict[str, bool]:
    """Azonosító -> kell-e az időadat szerint. Amiről nincs adat (pl. UV), az kimarad: ott az alaplista dönt.
    Csak akkor ad bármit, ha az út MINDEN hátralévő napjára van öltözék (részadatból nem veszünk le tételt).
    `szelen`: a „szokásos” napok hidegebb szélével számol (amit ez kér, azt nem vesszük le a listáról)."""
    hatra = [n for n in napok if n.get("tipus") != "elmult"]
    if not hatra or not all(n.get("ruha") for n in hatra):
        return {}
    hidegek = [n["hideg"] if not szelen or n.get("pakol_hideg") is None else n["pakol_hideg"] for n in hatra]
    melegek = [n["meleg"] if n.get("meleg") is not None else n["hideg"] for n in hatra]
    savok = {sav(t) for t in hidegek + melegek}
    van = lambda k: any(k in csoport for i in savok for csoport in SAVOK[i][1:])  # noqa: E731
    hideg = min(hidegek)
    esos = any((n.get("eso_esely") or 0) >= ESO_ESERNYO for n in hatra)
    ki = {
        "cl-coat": van("telikabat") or van("vastag_kabat"),
        "cl-sweater": any(van(k) for k in ("vekony_pulover", "pulover", "vastag_pulover")),
        "cl-jacket": van("dzseki") or van("atmeneti_kabat"),
        "cl-hat": van("sapka"),
        "cl-scarf": van("sal"),
        "cl-light-scarf": van("vekony_sal"),
        "cl-gloves": van("kesztyu"),
        "cl-thermal": van("alaoltozet"),
        "cl-warm-socks": van("vastag_zokni") or hideg < 1,
        "cl-boots": any(n.get("ho") for n in hatra) or (hideg < 1 and esos),
        "cl-shorts": max(melegek) >= 24,
        "cl-sandals": max(melegek) >= 27,
        "cl-light-layer": max(melegek) >= 22 and hideg >= 17,
    }
    if all(n.get("eso_esely") is not None for n in hatra):
        ki["gear-umbrella"] = esos
    uvk = [(n.get("uv") or {}).get("max") for n in hatra]
    if all(u is not None for u in uvk):
        ki["hyg-sunscreen"] = ki["cl-sunglasses"] = max(uvk) >= UV_VEDELEM
        ki["cl-cap"] = max(uvk) >= UV_KALAP
    return ki


def csomag_pontosit(lista: dict, napok: Sequence[Mapping[str, Any]], pipak: set, napok_szama: int) -> bool:
    """A `PackingList.to_dict()` alakú listát helyben pontosítja. Kipipált tétel sosem kerül le; meglévő azonosító,
    név és darabszám nem változik. True, ha volt időadat, amihez igazítani lehetett."""
    igeny = csomag_igeny(napok)
    if not igeny:
        return False
    tartando = csomag_igeny(napok, szelen=True)  # amit a hidegebb szél kér, az marad (de magától nem kerül fel)
    van = set()
    for kat in lista["categories"]:
        kat["items"] = [t for t in kat["items"] if igeny.get(t["id"], True) or tartando.get(t["id"]) or t["id"] in pipak]
        van |= {t["id"] for t in kat["items"]}
    for azon, kell in igeny.items():
        if kell and azon not in van:
            potol(lista, azon, napok_szama)
    lista["categories"] = [k for k in lista["categories"] if k["items"]]
    lista["total_items"] = sum(len(k["items"]) for k in lista["categories"])
    return True


def potol(lista: dict, azon: str, napok_szama: int) -> None:
    nev, kategoria, egyseg, fontos = POTOLHATO[azon]
    db = {"cl-sweater": max(1, min(-(-napok_szama // 3), 4)), "cl-shorts": max(2, -(-napok_szama // 2)),
          "cl-thermal": max(1, min(-(-napok_szama // 3), 3)), "cl-warm-socks": max(2, -(-napok_szama // 2))}.get(azon, 1)
    kat = next((k for k in lista["categories"] if k["name"] == kategoria), None)
    if kat is None:
        kat = {"name": kategoria, "items": []}
        lista["categories"].append(kat)
    kat["items"].append({"id": azon, "name": nev, "category": kategoria, "quantity": db, "unit": egyseg, "note": "",
                         "essential": fontos, "tags": ["idojaras"]})
