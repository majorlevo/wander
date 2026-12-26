"""Parancssori felület (`python3 -m utazas_tervezo`)."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping, Sequence
from zoneinfo import ZoneInfo

from . import __version__
from .cards import LANGUAGE_CODES, list_cards
from .models import ACTIVITIES, SEASONS, TRANSPORTS, TripSpec
from . import kaland, pontozas
from .forras import ryanair, serpapi
from .planner import build_trip_plan, write_trip_outputs
from .radar import RADAR_ENV
from .render import render_cards_html
from .server import serve

DEFAULT_OUT_DIR = Path("~/.local/state/utazas-tervezo")


def _resolve_out(raw: str | None) -> Path:
    return Path(os.path.expanduser(raw if raw else str(DEFAULT_OUT_DIR))).resolve()


def _parse_activities(raw_values: list[str] | None) -> tuple[str, ...]:
    if not raw_values:
        return ("varosnezes",)
    acts: list[str] = []
    for chunk in raw_values:
        for part in chunk.split(","):
            name = part.strip()
            if name:
                acts.append(name)
    return tuple(acts) if acts else ("varosnezes",)


CSOMAG_GYOKER = Path(__file__).resolve().parents[2]  # a forrásfa gyökere (src/utazas_tervezo -> projekt)
ALAP_FIXTURE = ("tests/fixtures/ryanair/teljes-dec.json", "tests/fixtures/ryanair/csonka-jan.json")
ALAP_HOMERSEKLET = "src/utazas_tervezo/homerseklet.json"  # havi átlagos nappali maximum, Open-Meteo (CC BY 4.0)
ADATKONYVTAR_ENV = "UTAZAS_ADATKONYVTAR"
HETNAPOK = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")
CSOPORT_NEV = {"hetvege": "Hétvégi", "hosszabb": "Hosszabb", "meleg": "Meleg"}


def _homerseklet_fuggveny(utvonal: Path):
    """Cél, hónap -> átlagos napi maximum a vázlat-adatfájlból (nincs fájl vagy adat: None, nem becslés)."""
    try:
        varosok = json.loads(utvonal.read_text(encoding="utf-8")).get("varosok", {})
    except (OSError, ValueError):
        varosok = {}
    return lambda cel, honap: (varosok.get(cel) or {}).get("t", {}).get(str(honap))


def otletek_szaraz(fixture_utak: Sequence[str] | None, ma: date, homerseklet_ut: str | None,
                   lekerve: str | None, ki=print) -> int:
    """Heti három út a mentett (fixture) Ryanair-válaszokból, hálózat nélkül."""
    utak = [Path(p) if Path(p).is_absolute() else CSOMAG_GYOKER / p for p in (fixture_utak or ALAP_FIXTURE)]
    ajanlatok: list = []
    for ut in utak:
        try:
            adat = json.loads(ut.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"Hiba: a fixture nem olvasható ({ut.name}): {type(exc).__name__}", file=sys.stderr)
            return 2
        ido = lekerve or datetime.fromtimestamp(ut.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        ajanlatok += ryanair.ertelmez(adat, ido)
    hom = _homerseklet_fuggveny(Path(homerseklet_ut) if homerseklet_ut else CSOMAG_GYOKER / ALAP_HOMERSEKLET)
    javaslatok = pontozas.heti_harom(ajanlatok, ma, hom)
    ki(f"Heti három út (szárazon, fixture-ből, hálózat nélkül; ma: {ma.isoformat()}; {len(ajanlatok)} ajánlat)")
    _kiir_harom(javaslatok, ki)
    return 0


def _kiir_harom(javaslatok, ki=print) -> None:
    if not javaslatok:
        ki("Nincs a feltételeknek megfelelő út.")
        return
    for j in javaslatok:
        a, e = j.ut.ajanlat, j.ut
        ejsz = f"{a.ejszaka} éj"
        fok = f"{e.fok:g} °C" if e.fok is not None else "hőmérséklet ismeretlen"
        ki(f"{CSOPORT_NEV[j.csoport]}: {a.varos} ({a.cel})  {a.oi[:10]} {HETNAPOK[datetime.fromisoformat(a.oi).weekday()]}"
           f" - {a.vi[:10]} {HETNAPOK[datetime.fromisoformat(a.vi).weekday()]}  {ejsz}")
        ki(f"    {a.ar:,} Ft/fő".replace(",", " ") + f"  ·  {"legalább " if e.legalabb else ""}{e.ora:.1f} hasznos óra  ·  {e.ft_ora:.0f} Ft/óra  ·  {fok}"
           f"  ·  ár lekérve: {a.lekerve}")


DEALS_TERV = (  # heti legfeljebb 3 hívás: hétvégi hossz, hosszabb hossz, Wizz Air
    {"ejszaka": (2, 3)}, {"ejszaka": (4, 7)}, {"ejszaka": (2, 5), "legitarsasag": "W4"})


def otletek_elo(env: Mapping[str, str], ma: date, homerseklet_ut: str | None, ki=print, hiba=None, *,
                transport=None, ora=None, fetcher_kw: Mapping | None = None) -> int:
    """Élő mód: Ryanair-forgatás (napi 10 kérés) + legfeljebb heti 3 SerpApi-deals hívás, utána a heti három út a tárolt
    ajánlatokból. Az adatkönyvtár és a kulcsfájl a környezetből jön; hiányzó beállítás: érthető hibaüzenet, 2-es kilépési kód.
    A hálózati/forrás-hibák jegyzetként kerülnek a kimenetre, a futás a többi forrással megy tovább."""
    hiba = hiba or (lambda szoveg: print(szoveg, file=sys.stderr))
    adatk = env.get(ADATKONYVTAR_ENV)
    if not adatk:
        hiba(f"Hiba: a {ADATKONYVTAR_ENV} környezeti változó nincs beállítva (az adatkönyvtár helye); "
             "hálózat nélkül a --szaraz móddal próbálható.")
        return 2
    try:
        kulcs = serpapi.kulcs_betolt(env)
    except serpapi.NincsKulcs as exc:
        hiba(f"Hiba: {exc}")
        return 2
    from home_common.cache import Cache, CachedFetcher
    from home_common.fetch import FetchError, Fetcher, QuotaExceeded, utc_now
    from .tarolo import Tarolo

    ora = ora or utc_now
    adat = Path(adatk).expanduser()
    try:
        adat.mkdir(parents=True, exist_ok=True)
        tarolo = Tarolo(adat / "utazas.sqlite")
        cache = Cache(adat / "gyorsitotar.sqlite", ttl_s=12 * 3600, clock=ora)
    except (OSError, sqlite3.Error) as exc:
        hiba(f"Hiba: az adatkönyvtár nem használható ({type(exc).__name__})")
        return 2
    ry_forras = ryanair.forras(adat / "ryanair-szamlalo.json", ora=ora)
    sp_forras = serpapi.forras(adat / "serpapi-havi-szamlalo.json", ora=ora)
    kw = dict(fetcher_kw or {})  # tesztben: sleep, min_interval_s
    if transport is not None:
        kw["transport"] = transport
    fetcher = Fetcher(f"utazas-tervezo/{__version__}", {ryanair.FORRAS_ID: ry_forras, serpapi.FORRAS_ID: sp_forras},
                      now=ora, **kw)
    jegyzetek: list[str] = []

    _, ry_jegyzet, _ = ryanair.frissit_es_tarol(
        CachedFetcher(fetcher, cache, stale_if_error=True), ryanair.Forgatas(adat / "ryanair-forgatas.json"), tarolo, ma=ma,
        potlas=ryanair.PotlasiSor(adat / "ryanair-potlas.json"), legfeljebb=ryanair.NAPI_KORLAT - ryanair.EGYIRANYU_NAPI)
    jegyzetek += [f"Ryanair: {j}" for j in ry_jegyzet]
    # egyirányú árak a kalandhoz és a körúthoz, ugyanabból a napi keretből
    repterek = kaland.repterek(tarolo.ajanlatok(ma=ma.isoformat()))
    db, egy_jegyzet = ryanair.egyiranyu_gyujt(CachedFetcher(fetcher, cache, stale_if_error=True), adat / "ryanair-egyiranyu.json",
                                              tarolo, repterek=repterek, ma=ma)
    ki(f"Egyirányú árak: {db} frissült ({len(repterek)} reptér forog)")
    jegyzetek += [f"Ryanair egyirányú: {j}" for j in egy_jegyzet]

    kliens = serpapi.Kliens(fetcher, cache, kulcs)
    heti = serpapi.heti_deals_szamlalo(adat / "serpapi-heti-deals.json", ora=ora)
    tol, ig = ma + timedelta(days=pontozas.KEZD_NAP), ma + timedelta(days=pontozas.VEG_NAP)
    for terv in DEALS_TERV:
        try:
            deals, regi = kliens.deals(tol, ig, heti_keret=heti, **terv)
        except QuotaExceeded as exc:
            jegyzetek.append(f"SerpApi deals: {exc}")
            break
        except FetchError as exc:
            jegyzetek.append(f"SerpApi deals: {type(exc).__name__}: {exc}")
            continue
        tarolo.ajanlat_ment(serpapi.AJANLAT_FORRAS, serpapi.HONNAN, deals)
        if regi:
            jegyzetek.append("SerpApi deals: régi adat (a frissítés nem sikerült)")

    ajanlatok = tarolo.ajanlatok(ma=ma.isoformat())
    hom = _homerseklet_fuggveny(Path(homerseklet_ut) if homerseklet_ut else CSOMAG_GYOKER / ALAP_HOMERSEKLET)
    ki(f"Heti három út (élő; ma: {ma.isoformat()}; {len(ajanlatok)} tárolt ajánlat; "
       f"SerpApi-keret: {sp_forras.quota.remaining()} hívás maradt a hónapban)")
    _kiir_harom(pontozas.heti_harom(ajanlatok, ma, hom), ki)
    oranelkuli = pontozas.oranelkuli(ajanlatok, ma)[:5]
    if oranelkuli:
        ki("Óra nélküli olcsó utak (a hasznos óra ismeretlen, ezért nincs rangsorolva):")
        for a in oranelkuli:
            ki(f"    {a.varos} ({a.cel})  {a.oi[:10]} - {a.vi[:10]}  {a.ar:,} Ft/fő".replace(",", " ")
               + f"  ·  ár lekérve: {a.lekerve}")
    for j in jegyzetek:
        ki(f"Jegyzet: {j}")
    return 0


def utvonal_gyujt(env: Mapping[str, str], max_db: int, *, ora=None, transport=None, fetcher_kw=None,
                  ki=print, hiba=lambda s: print(s, file=sys.stderr)) -> int:
    """0: rendben (akkor is, ha nincs szabad keret); 1: hiba miatt megállt (a régi adat marad); 2: beállítási hiba."""
    from home_common.fetch import DailyCounter, Fetcher, Source, utc_now
    from . import utvonal
    from .forras import kozlekedes as koz
    from .tarolo import Tarolo
    ora = ora or utc_now
    adatk = env.get(ADATKONYVTAR_ENV)
    ugynok = koz.ugynok(env.get(koz.ELERHETOSEG_KORNYEZETI_VALTOZO) or "")
    if not adatk or not ugynok:
        hiba(f"Hiba: a {ADATKONYVTAR_ENV} és a {koz.ELERHETOSEG_KORNYEZETI_VALTOZO} környezeti változó is kell")
        return 2
    adat = Path(adatk).expanduser()
    kvota = DailyCounter(adat / "keretek" / "transitous.json", koz.NAPI_KORLAT, clock=ora)
    kw = {"timeout_s": 60.0, "max_bytes": 15_000_000, "retries": 1, "now": ora, **(fetcher_kw or {})}
    if transport is not None:
        kw["transport"] = transport
    fetcher = Fetcher(ugynok, {koz.FORRAS_ID: Source(koz.FORRAS_ID, koz.ALAP_URL, quota=kvota)}, **kw)
    ma = ora().astimezone(ZoneInfo(utvonal.BUDAPEST)).date()
    try:
        varosok = json.loads((Path(__file__).resolve().parent / "varosok.json").read_text(encoding="utf-8"))
        terkep = utvonal.Terkep(varosok)
        tarolo = Tarolo(adat / "utazas.sqlite")
        tar = utvonal.Menetidok(adat / utvonal.ADATFAJL, ora=ora)
        parok = utvonal.fontossagi_lista(terkep, tarolo.ajanlatok(ma=ma.isoformat()))
        if kvota.halted():
            hiba(f"Útvonal: a forrás mára leállt ({kvota.halted()})")
            return 1
        szabad = max(0, min(max_db, kvota.remaining() - utvonal.TARTALEK))
        db, hatra, gond = utvonal.gyujt(fetcher, tar, terkep, parok, ma, szabad)
    except (OSError, ValueError, sqlite3.Error, RuntimeError) as exc:
        hiba(f"Hiba: az útvonal-gyűjtés nem futott le ({type(exc).__name__})")
        return 1
    ki(f"Útvonal: {db} menetidő frissült, {hatra} vár még (mai maradék keret: {kvota.remaining()})")
    if gond:
        hiba(f"Útvonal: megállt hiba miatt: {gond}")
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="utazas-tervezo",
        description="Gluténmentes Utazás- & Csomagolás-Összerakó (offline)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--out",
        default=str(DEFAULT_OUT_DIR),
        help="Kimeneti könyvtár (alap: ~/.local/state/utazas-tervezo)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # plan
    p_plan = sub.add_parser("plan", help="Új utazásterv, csomagoláslista, kártyák és határidők generálása")
    p_plan.add_argument("--dest", required=True, help="Úti cél (város / régió)")
    p_plan.add_argument("--start", required=True, help="Indulás dátuma (YYYY-MM-DD)")
    p_plan.add_argument("--days", required=True, type=int, help="Napok száma (1-90)")
    p_plan.add_argument("--transport", default="vonat", choices=TRANSPORTS, help="Közlekedési mód")
    p_plan.add_argument("--season", default=None, choices=SEASONS, help="Évszak (alap: dátumból)")
    p_plan.add_argument(
        "--activities",
        action="append",
        help=f"Programok vesszővel elválasztva ({', '.join(ACTIVITIES)})",
    )
    p_plan.add_argument("--temp-c", type=float, default=None, help="Várható átlaghőmérséklet (°C)")
    p_plan.add_argument("--fetch-weather", action="store_true", help="Opcionális Open-Meteo előrejelzés (csak olvasás)")
    p_plan.add_argument("--radar-url", default=None, help=f"glutenmentes-radar alap URL (alap: a {RADAR_ENV} környezeti változó; ha nincs, nincs radar-link)")
    p_plan.add_argument("--probe-radar", action="store_true", help="glutenmentes-radar /healthz ellenőrzése")
    p_plan.add_argument("--profile", default="home", help="emlekezteto-motor profil neve")
    p_plan.add_argument("--out", default=argparse.SUPPRESS, help="Kimeneti könyvtár felülírása")

    # cards
    p_cards = sub.add_parser("cards", help="10 nyelvű nyomtatható cöliákia kártyalap generálása")
    p_cards.add_argument(
        "--lang",
        default=None,
        help=f"Nyelvkódok vesszővel (alap: mind a 10: {', '.join(LANGUAGE_CODES)})",
    )
    p_cards.add_argument("--dest", default=None, help="Opcionális úti cél a fejlécbe")
    p_cards.add_argument("--out", default=argparse.SUPPRESS, help="Kimeneti könyvtár felülírása")

    # serve
    p_serve = sub.add_parser("serve", help="Helyi webes nézet és „+ Új utazás” szerkesztő indítása")
    p_serve.add_argument("--host", default="127.0.0.1", help="Figyelő cím (alap: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8100, help="Port (alap: 8100)")
    p_serve.add_argument("--radar-url", default=None, help=f"glutenmentes-radar alap URL (alap: a {RADAR_ENV} környezeti változó)")
    p_serve.add_argument("--out", default=argparse.SUPPRESS, help="Kimeneti könyvtár felülírása")

    # otletek
    p_otl = sub.add_parser("otletek", help="Heti három út javaslata a Ryanair olcsó utakból")
    p_otl.add_argument("--szaraz", action="store_true", help="Mentett (fixture) válaszokból, hálózat nélkül; nélküle élő lekérés (UTAZAS_ADATKONYVTAR, UTAZAS_SERPAPI_KULCSFAJL)")
    p_otl.add_argument("--fixture", action="append", default=None, help="Ryanair-válasz JSON (többször is; alap: a két mintafájl)")
    p_otl.add_argument("--ma", default=None, help="A számítás napja (YYYY-MM-DD; alap: ma)")
    p_otl.add_argument("--homerseklet", default=None, help="Havi hőmérséklet-táblázat JSON (alap: a csomag homerseklet.json-ja)")
    p_otl.add_argument("--lekerve", default=None, help="A fixture lekérésének ideje (alap: a fájl módosítási ideje)")
    p_otl.add_argument("--out", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    # szunetek-frissit
    p_szun = sub.add_parser("szunetek-frissit", help="Az európai iskolai szünetek kézi frissítése (OpenHolidays API, ODbL)")
    p_szun.add_argument("--ev", type=int, default=2027, help="Naptári év (alap: 2027)")
    p_szun.add_argument("--ki", default=None, help="Kimeneti fájl (alap: a csomag szunetek.json-ja)")
    p_szun.add_argument("--out", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    # utvonal-gyujt
    p_kal = sub.add_parser("kaland", help="A soron lévő kaland-ajánlat (adatkönyvtár: UTAZAS_ADATKONYVTAR; hálózat nélkül)")
    p_kal.add_argument("--kartya", action="store_true", help="A reggeli kártya fájlja és JSON-ja: kéthetente egy, hetente csak sokkal olcsóbb")
    p_kal.add_argument("--out", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p_utv = sub.add_parser("utvonal-gyujt", help="A hiányzó és lejárt menetidők gyűjtése a tárolt ajánlatok alapján (Transitous)")
    p_utv.add_argument("--max", type=int, default=60, help="Legfeljebb ennyi kérés (alap: 60); a napi keretből 100 a felületé marad")
    p_utv.add_argument("--out", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    # app
    p_app = sub.add_parser("app", help="A Wander app indítása (az adatkönyvtár: UTAZAS_ADATKONYVTAR; kulcs, radar, elérhetőség nélkül is indul)")
    p_app.add_argument("--host", default="127.0.0.1", help="Figyelő cím (alap: 127.0.0.1)")
    p_app.add_argument("--port", type=int, default=8101, help="Port (alap: 8101)")
    p_app.add_argument("--out", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    out_dir = _resolve_out(getattr(args, "out", str(DEFAULT_OUT_DIR)))

    if args.command == "plan":
        try:
            start = date.fromisoformat(args.start)
            spec = TripSpec(
                destination=args.dest,
                start_date=start,
                days=args.days,
                transport=args.transport,
                season=args.season,
                activities=_parse_activities(args.activities),
                temp_c=args.temp_c,
            )
        except ValueError as exc:
            print(f"Hiba: {exc}", file=sys.stderr)
            return 2

        plan = build_trip_plan(
            spec,
            radar_base_url=args.radar_url,
            fetch_weather=args.fetch_weather,
            probe_radar=args.probe_radar,
            profile=args.profile,
        )
        paths = write_trip_outputs(plan, out_dir)
        print(f"Kész: {spec.destination} ({spec.start_date.isoformat()}, {spec.days} nap)")
        print(f"Csomagolási tételek: {len(plan.packing.items)} db")
        for label, path in paths.items():
            print(f"  - {label}: {path}")
        return 0

    if args.command == "otletek":
        try:
            ma = date.fromisoformat(args.ma) if args.ma else date.today()
        except ValueError as exc:
            print(f"Hiba: {exc}", file=sys.stderr)
            return 2
        if not args.szaraz:
            return otletek_elo(os.environ, ma, args.homerseklet)
        return otletek_szaraz(args.fixture, ma, args.homerseklet, args.lekerve)

    if args.command == "szunetek-frissit":
        from .forras import szunetek
        try:
            szunetek.frissit(args.ev, date.today(), fajl=Path(args.ki) if args.ki else szunetek.FAJL)
        except szunetek.SzunetHiba as exc:
            print(f"Hiba: {exc}. A meglévő fájl változatlan.", file=sys.stderr)
            return 1
        print("Kész.")
        return 0

    if args.command == "cards":
        codes = [c.strip() for c in args.lang.split(",") if c.strip()] if args.lang else None
        try:
            selected = list_cards(codes)
        except ValueError as exc:
            print(f"Hiba: {exc}", file=sys.stderr)
            return 2
        out_dir.mkdir(parents=True, exist_ok=True)
        cards_path = out_dir / "kartyak.html"
        cards_path.write_text(render_cards_html(selected, trip_dest=args.dest), encoding="utf-8")
        print(f"Kártyák kiírva ({len(selected)} nyelv): {cards_path}")
        return 0

    if args.command == "kaland":
        adatk = os.environ.get(ADATKONYVTAR_ENV)
        if not adatk:
            print(f"Hiba: a {ADATKONYVTAR_ENV} környezeti változó nincs beállítva.", file=sys.stderr)
            return 2
        from .app.szolgaltatas import Szolgaltatas
        sz = Szolgaltatas(adatk, env=os.environ)
        try:
            print(json.dumps(sz.kaland_kartya() if args.kartya else sz.kaland_ajanlat(), ensure_ascii=False))
        finally:
            sz.close()
        return 0

    if args.command == "utvonal-gyujt":
        return utvonal_gyujt(os.environ, args.max)

    if args.command == "app":
        from .app.szerver import fut
        return fut(os.environ, args.host, args.port)

    if args.command == "serve":
        serve(args.host, args.port, out_dir, args.radar_url)
        return 0

    return 2
