"""Intelligens csomagoláslista-generátor cöliákiával utazóknak."""

from __future__ import annotations

from dataclasses import replace

import json
import math
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

from .models import PackingItem, PackingList, TripSpec, WeatherSummary, slugify

CAT_DOCS = "Okiratok & pénz"
CAT_CLOTHES = "Ruházat"
CAT_TECH = "Elektronika & töltők"
CAT_HYGIENE = "Higiénia & egészség"
CAT_GF = "Gluténmentes utazó-készlet"
CAT_GEAR = "Felszerelés & program"

CATEGORY_ORDER: tuple[str, ...] = (
    CAT_GF,
    CAT_DOCS,
    CAT_CLOTHES,
    CAT_TECH,
    CAT_HYGIENE,
    CAT_GEAR,
)

# Gyors nyelvi javaslat gyakori úti célokhoz (csak alapértelmezett fül kiemeléshez).
_DEST_LANG_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("becs", "wien", "salzburg", "graz", "innsbruck", "berlin", "munchen", "frankfurt", "hamburg", "zurich", "basel"), "DE"),
    (("roma", "milano", "velence", "firenze", "napoly", "bologna", "torino", "olasz", "verona"), "IT"),
    (("parizs", "lyon", "marseille", "nizza", "bordeaux", "strasbourg", "francia"), "FR"),
    (("madrid", "barcelona", "valencia", "sevilla", "malaga", "bilbao", "spanyol"), "ES"),
    (("krakko", "varso", "gdansk", "wroclaw", "zakopane", "lengyel"), "PL"),
    (("zagrab", "split", "dubrovnik", "zadar", "rijeka", "pula", "horvat"), "HR"),
    (("praga", "brno", "ostrava", "karlovy", "cseh"), "CZ"),
    (("tokio", "tokyo", "kioto", "kyoto", "oszaka", "osaka", "sapporo", "japan"), "JA"),
    (("london", "dublin", "edinburgh", "manchester", "new york", "boston", "chicago", "angol"), "EN"),
)


def suggest_card_languages(destination: str) -> tuple[str, ...]:
    """Ajánlott kártyanyelvek az úti cél alapján (elsőként a helyi, majd EN és HU)."""
    norm = slugify(destination)
    langs: list[str] = []
    for keywords, code in _DEST_LANG_HINTS:
        if any(kw in norm for kw in keywords):
            langs.append(code)
            break
    for fallback in ("EN", "HU"):
        if fallback not in langs:
            langs.append(fallback)
    return tuple(langs)


def fetch_open_meteo_summary(
    destination: str,
    start_date: date,
    days: int,
    timeout: int = 5,
) -> WeatherSummary | None:
    """Csak-olvasó, opcionális Open-Meteo előrejelzés. Offline/hiba esetén None."""
    geo_qs = urllib.parse.urlencode({"name": destination, "count": "1", "language": "hu", "format": "json"})
    geo_url = f"https://geocoding-api.open-meteo.com/v1/search?{geo_qs}"
    headers = {"User-Agent": "utazas-tervezo/0.1 (offline-first)"}
    try:
        req = urllib.request.Request(geo_url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            geo = json.loads(resp.read().decode("utf-8"))
        results = geo.get("results") or []
        if not results:
            return None
        # ~1 km-re kerekített koordináta (adatvédelmi gyakorlat szerint).
        lat = round(float(results[0]["latitude"]), 2)
        lon = round(float(results[0]["longitude"]), 2)

        end_date = start_date + timedelta(days=min(days - 1, 15))
        fc_qs = urllib.parse.urlencode({
            "latitude": f"{lat:.2f}",
            "longitude": f"{lon:.2f}",
            "daily": "temperature_2m_min,temperature_2m_max,precipitation_sum",
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "timezone": "auto",
        })
        fc_url = f"https://api.open-meteo.com/v1/forecast?{fc_qs}"
        req2 = urllib.request.Request(fc_url, headers=headers)
        with urllib.request.urlopen(req2, timeout=timeout) as resp2:
            fc = json.loads(resp2.read().decode("utf-8"))
        daily = fc.get("daily") or {}
        mins = [float(v) for v in (daily.get("temperature_2m_min") or []) if v is not None]
        maxs = [float(v) for v in (daily.get("temperature_2m_max") or []) if v is not None]
        precs = [float(v) for v in (daily.get("precipitation_sum") or []) if v is not None]
        if not mins or not maxs:
            return None
        t_min = round(min(mins), 1)
        t_max = round(max(maxs), 1)
        t_avg = round((sum(mins) + sum(maxs)) / (len(mins) + len(maxs)), 1)
        precip = round(sum(precs), 1) if precs else 0.0
        return WeatherSummary(
            source="open-meteo",
            temp_min_c=t_min,
            temp_max_c=t_max,
            temp_avg_c=t_avg,
            precipitation_mm=precip,
            note="Open-Meteo napi előrejelzés (tájékoztató jellegű).",
        )
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError):
        return None


def _effective_temp(spec: TripSpec, weather: WeatherSummary | None) -> float | None:
    if spec.temp_c is not None:
        return spec.temp_c
    if weather and weather.temp_avg_c is not None:
        return weather.temp_avg_c
    return None


def _add(
    bucket: dict[str, PackingItem],
    key: str,
    name: str,
    category: str,
    quantity: int = 1,
    unit: str = "db",
    note: str = "",
    essential: bool = False,
    tags: tuple[str, ...] = (),
) -> None:
    """Elem hozzáadása vagy darabszámának frissítése (duplikáció nélkül)."""
    if key in bucket:
        prev = bucket[key]
        bucket[key] = PackingItem(
            id=prev.id,
            name=prev.name,
            category=prev.category,
            quantity=max(prev.quantity, quantity),
            unit=prev.unit,
            note=prev.note if len(prev.note) >= len(note) else note,
            essential=prev.essential or essential,
            tags=tuple(dict.fromkeys((*prev.tags, *tags))),
        )
        return
    bucket[key] = PackingItem(
        id=key,
        name=name,
        category=category,
        quantity=max(1, quantity),
        unit=unit,
        note=note,
        essential=essential,
        tags=tags,
    )


def generate_packing_list(
    spec: TripSpec,
    weather: WeatherSummary | None = None,
    gm: bool = True,
) -> PackingList:
    """Determinisztikus, kategorizált csomagoláslista előállítása."""
    items: dict[str, PackingItem] = {}
    d = spec.days
    season = spec.season or "tavasz"
    temp = _effective_temp(spec, weather)
    rainy = bool(weather and weather.precipitation_mm is not None and weather.precipitation_mm >= 3.0)

    # 1. Gluténmentes utazó-készlet (mindig kiemelt)
    snack_packs = max(2, math.ceil(d * 1.2))
    bread_packs = max(1, math.ceil(d / 3))
    _add(
        items, "gf-cards-print", "Nyomtatott cöliákia éttermi kártyák", CAT_GF,
        quantity=2, unit="db",
        note="Laminálva vagy tokban; telefonon is legyen meg offline (kartyak.html).",
        essential=True, tags=("celiac", "alap"),
    )
    _add(
        items, "gf-bread", "Gluténmentes szeletelt kenyér / zsemle", CAT_GF,
        quantity=bread_packs, unit="csomag",
        note="Vákuumcsomagolt, tartós; összetevők ellenőrzése indulás előtt.",
        essential=True, tags=("celiac", "alap"),
    )
    _add(
        items, "gf-crackers", "GM keksz, puffasztott rizs vagy müzliszelet", CAT_GF,
        quantity=snack_packs, unit="csomag",
        note="Tartalék késés esetére vagy ha nem találsz megfelelő ételt.",
        essential=True, tags=("celiac", "alap"),
    )
    _add(
        items, "gf-zipbags", "Zárható (zip-lock) tasakok", CAT_GF,
        quantity=max(5, d + 2), unit="db",
        note="Saját élelmiszerek elkülönítéséhez, keresztszennyeződés ellen.",
        essential=True, tags=("celiac", "alap"),
    )
    _add(
        items, "gf-toaster-bag", "Kenyérpirító-tasak (toaster bag)", CAT_GF,
        quantity=2, unit="db",
        note="Közös szállodai pirító esetén csak zárt tasakban érdemes használni.",
        tags=("celiac",),
    )
    _add(
        items, "gf-cutlery", "Saját összecsukható kés / kanál / villa", CAT_GF,
        quantity=1, unit="készlet",
        note="Repülőn a kés csak feladott poggyászba mehet; kézipoggyászba műanyag/fa kanál.",
        tags=("celiac",),
    )
    _add(
        items, "gf-wipes", "Nedves törlőkendő (asztal/felület törléshez)", CAT_GF,
        quantity=1, unit="csomag",
        note="Morzsamentesítéshez vonaton, repülőn, éttermi asztalon.",
        tags=("celiac",),
    )
    _add(
        items, "gf-spread", "Kis tégelyes GM krém / mogyoróvaj / májkrém", CAT_GF,
        quantity=max(1, math.ceil(d / 3)), unit="db",
        note="Bontatlan gyári csomagolás; repülőn kézipoggyászban max. 100 ml.",
        tags=("celiac",),
    )
    _add(
        items, "gf-oats", "GM zabkása / instant rizskása tasak", CAT_GF,
        quantity=max(2, d), unit="tasak",
        note="Csak gluténmentesként jelölt zab; forró vízzel gyors reggeli.",
        tags=("celiac",),
    )
    _add(
        items, "gf-nuts", "Natúr olajos magvak / aszalt gyümölcs", CAT_GF,
        quantity=max(1, math.ceil(d / 2)), unit="csomag",
        note="Ellenőrizd a nyomokban glutén / búza jelölést.",
        tags=("celiac",),
    )
    _add(
        items, "gf-meds", "Rendszeres gyógyszerek + emésztést támogató alapcsomag", CAT_GF,
        quantity=1, unit="készlet",
        note="Eredeti dobozban, +2 nap tartalék; segédanyagok ellenőrzése.",
        essential=True, tags=("celiac", "egeszseg"),
    )
    _add(
        items, "gf-doctor-note", "Cöliákia orvosi igazolás másolata (magyar/angol)", CAT_GF,
        quantity=1, unit="db",
        note="Hasznos repülőtéri ellenőrzésnél extra élelmiszer/gyógyszer miatt.",
        tags=("celiac",),
    )

    # 2. Okiratok & pénz
    _add(items, "doc-id", "Személyi igazolvány / útlevél", CAT_DOCS, essential=True, tags=("alap",),
         note="Érvényesség ellenőrzése indulás előtt legalább 2 héttel.")
    _add(items, "doc-ehic", "EU egészségbiztosítási kártya (EK)", CAT_DOCS, essential=True, tags=("alap",))
    _add(items, "doc-insurance", "Utasbiztosítási kötvény (offline + segélyhívó)", CAT_DOCS, essential=True, tags=("alap",))
    _add(items, "doc-cards", "Bankkártya + tartalék kártya", CAT_DOCS, essential=True, tags=("alap",))
    _add(items, "doc-cash", "Készpénz (helyi valuta / euró)", CAT_DOCS, tags=("alap",),
         note="Kisebb pékségekhez, automatákhoz, jegyekhez.")
    _add(items, "doc-tickets", "Menetjegyek és szállásfoglalás (offline)", CAT_DOCS, essential=True, tags=("alap",))
    _add(items, "doc-keys", "Lakáskulcs (külön zsebben)", CAT_DOCS, essential=True, tags=("alap",))

    # 3. Ruházat (napok száma szerint)
    underwear = min(d + 2, 16)
    socks = min(d + 2, 16)
    tops = min(d + 1, 14)
    bottoms = max(1, min(math.ceil(d / 3), 5))
    layers = max(1, min(math.ceil(d / 3), 4))
    _add(items, "cl-underwear", "Alsónemű", CAT_CLOTHES, quantity=underwear, essential=True, tags=("alap",))
    _add(items, "cl-socks", "Zokni", CAT_CLOTHES, quantity=socks, unit="pár", essential=True, tags=("alap",))
    _add(items, "cl-tops", "Póló / felső", CAT_CLOTHES, quantity=tops, essential=True, tags=("alap",))
    _add(items, "cl-bottoms", "Nadrág / szoknya", CAT_CLOTHES, quantity=bottoms, essential=True, tags=("alap",))
    _add(items, "cl-sleep", "Pizsama / alvóruha", CAT_CLOTHES, quantity=1, tags=("alap",))
    _add(items, "cl-laundry-bag", "Szennyeszsák", CAT_CLOTHES, quantity=1, tags=("alap",))
    _add(items, "cl-shoes", "Kényelmes utcai cipő", CAT_CLOTHES, quantity=1, unit="pár", essential=True, tags=("alap",))
    if d >= 4:
        _add(items, "cl-shoes-spare", "Tartalék cipő", CAT_CLOTHES, quantity=1, unit="pár", tags=("alap",))

    # Évszak / hőmérséklet alapú ruházat
    is_cold = season == "tel" or (temp is not None and temp <= 8.0)
    is_mild = season in ("tavasz", "osz") or (temp is not None and 8.0 < temp <= 20.0)
    is_hot = season == "nyar" or (temp is not None and temp > 20.0)

    if is_cold:
        _add(items, "cl-coat", "Meleg télikabát", CAT_CLOTHES, essential=True, tags=("tel",))
        _add(items, "cl-sweater", "Meleg pulóver / polár", CAT_CLOTHES, quantity=layers, tags=("tel",))
        _add(items, "cl-hat", "Sapka", CAT_CLOTHES, essential=True, tags=("tel",))
        _add(items, "cl-scarf", "Sál / csősál", CAT_CLOTHES, tags=("tel",))
        _add(items, "cl-gloves", "Kesztyű", CAT_CLOTHES, unit="pár", essential=True, tags=("tel",))
        _add(items, "cl-thermal", "Aláöltözet (hőmegtartó felső/alsó)", CAT_CLOTHES,
             quantity=max(1, min(math.ceil(d / 3), 3)), unit="szett", tags=("tel",))
        _add(items, "cl-warm-socks", "Vastag / gyapjú zokni", CAT_CLOTHES,
             quantity=max(2, math.ceil(d / 2)), unit="pár", tags=("tel",))
        _add(items, "cl-boots", "Vízlepergető bakancs / téli cipő", CAT_CLOTHES, unit="pár", tags=("tel",))
    elif is_mild:
        _add(items, "cl-jacket", "Átmeneti kabát / széldzseki", CAT_CLOTHES, essential=True, tags=(season,))
        _add(items, "cl-sweater", "Vékony pulóver / kardigán", CAT_CLOTHES, quantity=layers, tags=(season,))
        _add(items, "cl-light-scarf", "Vékony sál", CAT_CLOTHES, tags=(season,))

    if is_hot:
        _add(items, "cl-shorts", "Rövidnadrág", CAT_CLOTHES, quantity=max(2, math.ceil(d / 2)), tags=("nyar",))
        _add(items, "cl-cap", "Napellenzős sapka / kalap", CAT_CLOTHES, tags=("nyar",))
        _add(items, "cl-sunglasses", "Napszemüveg", CAT_CLOTHES, tags=("nyar",))
        _add(items, "cl-sandals", "Szandál / szellős cipő", CAT_CLOTHES, unit="pár", tags=("nyar",))
        _add(items, "cl-light-layer", "Könnyű hosszú ujjú (estére / klímához)", CAT_CLOTHES, tags=("nyar",))

    if season in ("tavasz", "osz", "tel") or rainy:
        _add(items, "gear-umbrella", "Összecsukható esernyő / esőkabát", CAT_GEAR,
             note="Csapadékos időre / hirtelen záporra.", tags=("idojaras",))

    # 4. Elektronika & töltők
    _add(items, "tech-phone", "Telefon + töltőkábel + hálózati adapter", CAT_TECH, essential=True, tags=("alap",))
    _add(items, "tech-powerbank", "Powerbank (feltöltve)", CAT_TECH,
         note="Repülőn csak kézipoggyászba tehető.", tags=("alap",))
    _add(items, "tech-headphones", "Fülhallgató / fejhallgató", CAT_TECH, tags=("alap",))
    _add(items, "tech-adapter", "Utazó hálózati átalakító (ha szükséges)", CAT_TECH,
         note="Ellenőrizd a célország csatlakozóját (pl. UK, CH, JP, US).", tags=("alap",))

    # 5. Higiénia & egészség
    _add(items, "hyg-tooth", "Fogkefe + fogkrém", CAT_HYGIENE, essential=True, tags=("alap",))
    _add(items, "hyg-deo", "Dezodor", CAT_HYGIENE, tags=("alap",))
    _add(items, "hyg-shower", "Tusfürdő + sampon (utazó kiszerelés)", CAT_HYGIENE, tags=("alap",))
    _add(items, "hyg-tissues", "Papírzsebkendő", CAT_HYGIENE, quantity=max(2, d), unit="csomag", tags=("alap",))
    _add(items, "hyg-sanitizer", "Kézfertőtlenítő gél", CAT_HYGIENE,
         note="Evés előtt, különösen útközben; glutén ellen a vizes-szappanos kézmosás a leghatékonyabb.",
         tags=("alap", "celiac"))
    _add(items, "hyg-plasters", "Sebtapasz + fájdalomcsillapító", CAT_HYGIENE, tags=("alap",))
    _add(items, "hyg-lipbalm", "Ajakápoló + kézkrém", CAT_HYGIENE, tags=("alap",),
         note="Összetevők ellenőrzése ajakápolónál (cöliákia).")
    if is_hot or "strand" in spec.activities or "tura" in spec.activities:
        _add(items, "hyg-sunscreen", "Naptej (SPF 30–50+)", CAT_HYGIENE, tags=("nyar", "strand", "tura"))

    # 6. Közlekedési mód szabályai
    _add(items, "gear-bottle", "Újratölthető kulacs", CAT_GEAR, tags=("alap",),
         note="Repülőtéri ellenőrzésen üresen vidd át.")
    _add(items, "gear-daypack", "Kisebb napi hátizsák / válltáska", CAT_GEAR, essential=True, tags=("alap",))

    if spec.transport == "repulo":
        _add(items, "tr-liquid-bag", "1 literes átlátszó, zárható tasak folyadékoknak", CAT_DOCS,
             note="Max. 100 ml / flakon kézipoggyászban (krémek, fogkrém is).", essential=True, tags=("repulo",))
        _add(items, "tr-earplugs", "Füldugó + szemmaszk + nyakpárna", CAT_GEAR, tags=("repulo",))
        _add(items, "tr-luggage-tag", "Poggyászcímke + zárszerkezet", CAT_GEAR, tags=("repulo",))
        # Repülőn a GM kés megjegyzését frissítjük, plusz külön figyelmeztetés
        items["gf-cutlery"] = PackingItem(
            id="gf-cutlery",
            name="Saját utazó evőeszköz (kés csak feladott poggyászba)",
            category=CAT_GF,
            quantity=1,
            unit="készlet",
            note="Kézipoggyászba csak kanál/villa vagy műanyag/fa eszköz; fém kés a feladottba.",
            essential=False,
            tags=("celiac", "repulo"),
        )
    elif spec.transport == "vonat":
        _add(items, "tr-train-pass", "Helyjegy / bérlet / kedvezménykártya", CAT_DOCS, tags=("vonat",))
        _add(items, "tr-offline-ent", "Offline könyv / letöltött tartalom", CAT_GEAR, tags=("vonat",))
        _add(items, "tr-thermos", "Termosz forró vízhez / teához", CAT_GF,
             note="Instant GM kásához vagy teához praktikus vonaton.", tags=("vonat", "celiac"))
    elif spec.transport == "auto":
        _add(items, "tr-license", "Jogosítvány + forgalmi + zöldkártya / kötelező", CAT_DOCS, essential=True, tags=("auto",))
        _add(items, "tr-vignette", "Autópálya-matrica visszaigazolás", CAT_DOCS, tags=("auto",))
        _add(items, "tr-car-charger", "Autós USB-töltő + telefontartó", CAT_TECH, tags=("auto",))
        _add(items, "tr-cooler", "Hűtőtáska + jégakku GM élelmiszerekhez", CAT_GF,
             note="Autós útnál könnyebb friss GM felvágottat, kenyeret, szószt vinni.", tags=("auto", "celiac"))
        _add(items, "tr-car-kit", "Kötelező autós felszerelés (mellény, elakadásjelző, EÜ-doboz)", CAT_GEAR, tags=("auto",))
    elif spec.transport == "busz":
        _add(items, "tr-bus-pillow", "Nyakpárna + füldugó + vékony takaró/kendő", CAT_GEAR, tags=("busz",))
        _add(items, "tr-bus-snacks", "Extra könnyen ehető GM harapnivaló az útra", CAT_GF,
             note="Buszmegállókban ritkábban van megfelelő gluténmentes választék.", tags=("busz", "celiac"))

    # 7. Tevékenység / program szabályok
    if "varosnezes" in spec.activities:
        _add(items, "act-city-tote", "Összehajtható vászontáska (bevásárláshoz)", CAT_GEAR, tags=("varosnezes",))
        _add(items, "act-city-map", "Offline várostérkép + GM-radar linkek elmentve", CAT_TECH, tags=("varosnezes", "celiac"))

    if "tura" in spec.activities:
        _add(items, "act-hike-boots", "Túracipő / túrabakancs (betörve)", CAT_CLOTHES, unit="pár", essential=True, tags=("tura",))
        _add(items, "act-hike-rain", "Lélegző esőkabát / poncsó", CAT_CLOTHES, essential=True, tags=("tura",))
        _add(items, "act-hike-headlamp", "Fejlámpa + tartalék elem", CAT_GEAR, tags=("tura",))
        _add(items, "act-hike-firstaid", "Kis túra elsősegély + vízhólyagtapasz + kullancscsipesz", CAT_HYGIENE, tags=("tura",))
        _add(items, "act-hike-energy", "Extra GM energiaszelet / elektrolit por", CAT_GF,
             quantity=max(2, d), unit="adag", tags=("tura", "celiac"))

    if "strand" in spec.activities:
        _add(items, "act-beach-swim", "Fürdőruha", CAT_CLOTHES, quantity=2, essential=True, tags=("strand",))
        _add(items, "act-beach-towel", "Mikroszálas strandtörölköző", CAT_GEAR, tags=("strand",))
        _add(items, "act-beach-flip", "Papucs / vízi cipő", CAT_CLOTHES, unit="pár", tags=("strand",))
        _add(items, "act-beach-bag", "Vízálló telefontok / strandtáska", CAT_GEAR, tags=("strand",))

    if "uzleti" in spec.activities:
        _add(items, "act-biz-laptop", "Laptop + töltő + egér", CAT_TECH, essential=True, tags=("uzleti",))
        _add(items, "act-biz-clothes", "Ing / blúz / elegánsabb szett", CAT_CLOTHES,
             quantity=max(1, min(d, 4)), unit="szett", tags=("uzleti",))
        _add(items, "act-biz-shoes", "Elegánsabb cipő", CAT_CLOTHES, unit="pár", tags=("uzleti",))
        _add(items, "act-biz-notebook", "Jegyzetfüzet + toll", CAT_GEAR, tags=("uzleti",))

    if "otthoni_fozes" in spec.activities:
        _add(items, "act-cook-sponge", "Saját, új mosogatószivacs + kis konyharuha", CAT_GF,
             note="Apartmanban a közös szivacs gyakran morzsás/szennyezett.", essential=True, tags=("otthoni_fozes", "celiac"))
        _add(items, "act-cook-foil", "Sütőpapír és/vagy alufólia", CAT_GF,
             note="Közös tepsi, sütőrács elválasztásához.", essential=True, tags=("otthoni_fozes", "celiac"))
        _add(items, "act-cook-pasta", "GM tészta / rizs + kedvenc GM fűszer", CAT_GF,
             quantity=max(1, math.ceil(d / 3)), unit="csomag", tags=("otthoni_fozes", "celiac"))
        _add(items, "act-cook-board", "Vékony hajlítható saját vágólap", CAT_GF,
             note="Közös fa/karcos műanyag deszka helyett.", tags=("otthoni_fozes", "celiac"))

    # Rendezés kategória, majd fontosság, majd név szerint
    cat_rank = {c: idx for idx, c in enumerate(CATEGORY_ORDER)}
    if not gm:  # nincs gluténmentes utas: a gluténmentes készlet kimarad, a többi tételről a megjegyzés is
        items = {k: (replace(v, note="") if "celiac" in v.tags or "liáki" in v.note or "lutén" in v.note else v)
                 for k, v in items.items() if not k.startswith("gf-") and v.category != CAT_GF}
        items = {k: (replace(v, name=v.name.replace(" + GM-radar linkek", "")) if "GM" in v.name else v) for k, v in items.items()}

    ordered = sorted(
        items.values(),
        key=lambda it: (cat_rank.get(it.category, 99), not it.essential, it.name.lower()),
    )
    return PackingList(items=tuple(ordered))
