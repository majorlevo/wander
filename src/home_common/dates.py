"""Budapesti idő és dátum: egy helyen az időzóna (a gép rendszeridőzónája UTC lehet)."""
import calendar
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Budapest")
UTC = ZoneInfo("UTC")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def now() -> datetime:
    return datetime.now(TZ)


def today() -> date:
    return now().date()


def to_local_date(value) -> date:
    """datetime vagy ISO-szöveg ('Z' is jó) -> budapesti naptári nap. Naiv időpont: UTC.
    Csak dátumot tartalmazó szöveg/date változatlanul megy át."""
    if isinstance(value, str):
        s = value.strip()
        if len(s) == 10:
            return parse_date(s)
        value = datetime.fromisoformat(s.replace("Z", "+00:00").replace("z", "+00:00"))
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(TZ).date()
    if isinstance(value, date):
        return value
    raise TypeError("datetime, date vagy ISO-szöveg kell")


def parse_date(text: str) -> date:
    """Szigorú ISO-dátum (ÉÉÉÉ-HH-NN). ValueError hibánál."""
    if not isinstance(text, str):
        raise ValueError("szöveg kell (ÉÉÉÉ-HH-NN)")
    s = text.strip()
    if not _ISO_DATE.fullmatch(s):
        raise ValueError(f"nem ÉÉÉÉ-HH-NN dátum: {s[:20]!r}")
    return date.fromisoformat(s)


def _clamp(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def add_months(d: date, n: int) -> date:
    """n hónappal későbbi nap; ha nincs ilyen nap, a hónap utolsó napja (jan 31 + 1 = feb 28/29)."""
    year, month0 = divmod(d.year * 12 + d.month - 1 + n, 12)
    return _clamp(year, month0 + 1, d.day)


def next_yearly(start: date, today_: date) -> date:
    """A start éves évfordulójának első előfordulása, amely nem előbbi today_-nél.
    Feb 29 nem szökőévben feb 28."""
    year = max(today_.year, start.year)
    cand = _clamp(year, start.month, start.day)
    if cand < today_:
        cand = _clamp(year + 1, start.month, start.day)
    return cand
