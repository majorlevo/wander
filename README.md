# Wander

*A self-hosted, personal trip planner for one household: cheap flights, stays, opening-hours-aware day plans, public transport and gluten-free places. Python standard library only, no build step, no tracking. The interface is in Hungarian. Non-commercial.*

Saját szerveren futó, személyes utazástervező, egy háztartásnak.

- **Hova menjek?** Olcsó oda-vissza utak Budapestről, a városban ténylegesen tölthető órákkal és a szokásos időjárással.
- **Tudom, hova / Már van jegyem.** Mikor érdemes menni, vagy terv a meglévő foglalás köré.
- **Napi terv** nyitvatartással, távolsággal, fix programokkal. Sima, determinisztikus algoritmus, nyelvi modell nélkül. Látnivaló nem szoríthat ki étkezést.
- **Mikor vegyek ki szabadságot?** Kevés szabadnapból hosszú pihenés 2027-ben, jelzéssel, mikor van tele Európa iskolai szünet miatt.
- **Étteremkártya** 10 nyelven cöliákiásoknak, csomaglista, „Ma” nézet internet nélkül is.

> **Cöliákia figyelmeztetés:** összetevők és keresztszennyeződés ellenőrzése szükséges (cöliákia). A kártyák és a helyek jelzései tájékoztató jellegűek. A nem magyar kártyák fordítása ellenőrizetlen. Minden étkezés előtt kérdezz rá az összetevőkre és az elkészítésre.

## Indítás

Python 3.12 kell, más semmi.

```bash
export PYTHONPATH=src UTAZAS_ADATKONYVTAR=~/.local/share/wander
python3 -m utazas_tervezo app --port 8101      # http://127.0.0.1:8101
python3 -m utazas_tervezo otletek --szaraz     # a heti három út mintaadatból, hálózat nélkül
python3 -m unittest discover -s tests
```

Az appban nincs belépés: ne tedd ki az internetre. Beállítások (környezeti változók), mind elhagyható:

| Változó | Mire jó |
|---|---|
| `UTAZAS_SERPAPI_KULCSFAJL` | a SerpApi-kulcsot tartalmazó fájl (járat- és szálláskeresés, csak gombnyomásra) |
| `UTAZAS_ELERHETOSEG` | elérhetőség a Transitous felé; nélküle becsült útidők |
| `UTAZAS_HOSTOK`, `UTAZAS_KLIENSEK` | megengedett Host-fejlécek és kliens-címek |
| `UTAZAS_RADAR_URL` | saját gluténmentes helykereső címe |
| `UTAZAS_KISHERCEG_KATALOGUS` | saját Kis herceg-gyűjtemény katalógusa (JSON) |
| `UTAZAS_RADAR_LINK`, `UTAZAS_RADAR_LINK_TAVOLI` | a helykereső címe, ahová a telefon megy (https) |
| `UTAZAS_HAZTARTAS` | háztartás-fájl: `{"v":1,"tagok":[{"id","nev","gm"}]}`; hibás fájlnál mindenki gluténmentes |
| `UTAZAS_HAVEN_URL`, `_TAVOLI`, `UTAZAS_HAVEN_BELSO`, `ESZKOZ_KULCS` | visszalépő és eszköz-azonosítás (saját központi oldalhoz; nélkülük kimarad) |
| `UTAZAS_KALAND_KARTYA`, `UTAZAS_WANDER_LINK` | a `kaland --kartya` kimeneti fájlja és a benne lévő link |

Körút (több város), magától ajánlott „Kaland” lánc egyirányú járatokból, foglalás beillesztése szövegből vagy PDF-ből
(a PDF-hez `pdftotext` kell), előfizethető naptár a „Megyünk” utakról, `/api/v1/folyam` más appoknak.

## Adatforrások

- Menetrendek: [Transitous](https://transitous.org) ([források](https://transitous.org/sources/)), napi legfeljebb 200 kérés, 7 napos gyorsítótár.
- Látnivalók, boltok: © [OpenStreetMap](https://www.openstreetmap.org/copyright) közreműködői (ODbL), Overpass és Photon; [Wikivoyage](https://en.wikivoyage.org) (CC BY-SA); [Wikidata](https://www.wikidata.org) (CC0).
- Iskolai szünetek: [OpenHolidays API](https://www.openholidaysapi.org) ([ODbL](https://opendatacommons.org/licenses/odbl/1-0/)); a `szunetek.json` ennek kivonata, ugyanezen licenc alatt. Frissítés: `python3 -m utazas_tervezo szunetek-frissit`.
- Időjárás: [Open-Meteo](https://open-meteo.com) (CC BY 4.0).
- Repülőjegyek: a Ryanair nyilvános ajánlatkeresője (nem hivatalos felület, magáncélra, napi legfeljebb 10 kérés) és a SerpApi.

Minden forrás napi vagy havi kerettel, gyorsítótárral fut; 403 vagy 429 után aznapra leáll. Ha használod, tartsd be a szolgáltatások feltételeit. A `tests/fixtures` kis, kivonatolt mintákat tartalmaz.

## Licenc

MIT, lásd `LICENSE`. Az adatokra a források saját licence érvényes.
