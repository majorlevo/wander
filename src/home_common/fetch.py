"""Udvarias, kapuzott HTTP GET külső forrásokhoz (csak standard könyvtár). A glutenmentes-radar fetch.py-jának általánosítása.

Szabályok:
  - azonosító User-Agent (kötelező), host-onként legfeljebb 1 kérés / `min_interval_s`, időkorlát, méretkorlát;
  - 429 / 5xx / hálózati hiba után visszalépéses újrapróbálás (a `Retry-After`-t tiszteli, felső korláttal); más 4xx-nél nincs;
  - csak https (kivétel: `Source.internal_http`, a saját belső szolgáltatás a saját hostján és portján; tesztekhez a http://127.0.0.1); átirányítás csak azonos hostra és https-re;
  - nincs proxy, nincs süti, nincs IP- vagy fejléc-forgatás;
  - forrás-kapu: csak regisztrált, engedélyezett, `access == "api"` forrás olvasható, és az URL hostja a forrás hostja kell legyen;
  - opcionális napi korlát (`DailyCounter`) forrásonként: a korlát elfogyása vagy `halt_statuses` (alap 403, 429) válasz után
    a forrás aznapra leáll (QuotaExceeded), nincs újrapróbálás és nincs kerülőút;
  - opcionális `url_guard`: a hívó adatvédelmi ellenőrzése a végleges URL-re (kivételt dob, ha tiltott);
  - a naplóba és a hibaüzenetbe csak a host kerül, lekérdezés és útvonal soha.
`offline=True` mellett minden hálózati hívás OfflineError. Az óra, az alvás és a transport injektálható.
"""

from __future__ import annotations

import email.utils
import http.client
import json
import logging
import math
import os
import re
import socket
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional, Tuple

log = logging.getLogger(__name__)

MAX_URL_LENGTH = 8000
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_DEFAULT_PORTS = {"http": 80, "https": 443}
_READ_CHUNK = 64 * 1024


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def format_ts(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# kivételek
# ---------------------------------------------------------------------------
class FetchError(Exception):
    """Lekérési hiba."""


class SourceError(FetchError):
    """A forrás nem használható."""


class SourceForbidden(SourceError):
    """A forrás programból nem olvasható, ismeretlen, vagy az URL nem a forrás hostjára mutat."""


class SourceDisabled(SourceError):
    """A forrás ki van kapcsolva."""


class QuotaExceeded(SourceError):
    """A forrás napi korlátja elfogyott, vagy a forrás aznapra leállt (403/429)."""


class OfflineError(FetchError):
    """Offline módban nincs hálózati hívás."""


class UrlRefused(FetchError):
    """Az URL nem engedett."""


class RedirectRefused(FetchError):
    """Idegen hostra, nem https-re vagy túl sokszor átirányító válasz."""


class ResponseTooLarge(FetchError):
    """A válasz a `max_bytes` korlátnál nagyobb."""


class NetworkError(FetchError):
    """Hálózati hiba az újrapróbálások után."""


class FetchTimeout(NetworkError):
    """Időtúllépés."""


class HTTPStatusError(FetchError):
    """Nem sikeres HTTP-állapot."""

    def __init__(self, message: str, *, status: int, retry_after: Optional[float] = None, attempts: int = 1) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.attempts = attempts


# ---------------------------------------------------------------------------
# napi számláló (újraindítás után is él: JSON-fájl)
# ---------------------------------------------------------------------------
class DailyCounter:
    """Napi kérésszámláló fájlban (`{"nap": "ÉÉÉÉ-HH-NN", "db": N, "leallt": "ok" | null}`), atomikus írással.
    A nap az injektált óra UTC dátuma; új napon a számláló nulláról indul. A fájl hibás tartalma = korlát elfogyott
    (inkább ne kérdezzen, mint túllépje)."""

    def __init__(self, path: "str | Path", limit: int, *, clock: Callable[[], datetime] = utc_now) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("a limit pozitív egész kell")
        self.path = Path(path)
        self.limit = limit
        self._clock = clock
        self._lock = threading.Lock()

    def _today(self) -> str:
        return self._clock().astimezone(timezone.utc).date().isoformat()

    def _load(self) -> Dict[str, Any]:
        today = self._today()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("nap") == today:
                return {"nap": today, "db": int(data.get("db", 0)), "leallt": data.get("leallt")}
        except FileNotFoundError:
            pass
        except (ValueError, OSError, AttributeError, TypeError):
            return {"nap": today, "db": self.limit, "leallt": "hibás számlálófájl"}
        return {"nap": today, "db": 0, "leallt": None}

    def _save(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)  # csak a saját ideiglenes fájlunk
            except OSError:
                pass
            raise

    def used(self) -> int:
        with self._lock:
            return self._load()["db"]

    def halted(self) -> Optional[str]:
        """Az aznapi leállás oka, ha van."""
        with self._lock:
            return self._load()["leallt"]

    def remaining(self) -> int:
        with self._lock:
            data = self._load()
            return 0 if data["leallt"] else max(0, self.limit - data["db"])

    def take(self) -> None:
        """Egy kérés lefoglalása a hálózati hívás ELŐTT; QuotaExceeded, ha leállt vagy elfogyott."""
        with self._lock:
            data = self._load()
            if data["leallt"]:
                raise QuotaExceeded(f"a forrás aznapra leállt ({data['leallt']})")
            if data["db"] >= self.limit:
                raise QuotaExceeded(f"a napi korlát elfogyott ({self.limit})")
            data["db"] += 1
            self._save(data)

    def halt(self, reason: str) -> None:
        """A forrás aznapra leáll."""
        with self._lock:
            data = self._load()
            data["leallt"] = reason
            self._save(data)


# ---------------------------------------------------------------------------
# adatok
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Source:
    """Egy engedélyezett külső forrás."""

    id: str
    base_url: str
    access: str = "api"  # csak az "api" olvasható programból
    enabled: bool = True
    disabled_reason: Optional[str] = None
    quota: Optional[DailyCounter] = None
    halt_statuses: FrozenSet[int] = frozenset({403, 429})  # csak `quota` mellett számít
    internal_http: bool = False  # saját, belső hálózati szolgáltatás: titkosítatlan http is mehet, de csak a `base_url` hostjára és portjára


@dataclass(frozen=True)
class TransportRequest:
    url: str
    headers: Mapping[str, str]
    timeout_s: float
    max_bytes: int


@dataclass(frozen=True)
class RawResponse:
    status: int
    headers: Mapping[str, str]  # kisbetűs fejléc-nevek
    body: bytes = b""


Transport = Callable[[TransportRequest], RawResponse]


@dataclass(frozen=True)
class Response:
    """Sikeres (2xx) válasz; a gyorsítótárból jövőn `from_cache`, lejártból `stale` is igaz."""

    status: int
    body: bytes = field(repr=False)
    url: str = field(repr=False)
    source_id: str = ""
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    fetched_at: str = ""  # UTC időbélyeg
    from_cache: bool = False
    stale: bool = False

    def text(self) -> str:
        match = re.search(r"charset=([\w.-]+)", self.headers.get("content-type", ""), re.IGNORECASE)
        charset = match.group(1) if match else "utf-8"
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.text())


# ---------------------------------------------------------------------------
# URL-segédek
# ---------------------------------------------------------------------------
def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, (str, int)):
        return unicodedata.normalize("NFC", str(value)).strip()
    raise TypeError(f"nem támogatott paraméter-érték: {type(value).__name__}")


def _param_pairs(params: Optional[Mapping[str, Any]]) -> List[Tuple[str, str]]:
    pairs: List[Tuple[str, str]] = []
    for key, value in (params or {}).items():
        if value is None:
            continue
        for item in value if isinstance(value, (list, tuple)) else [value]:
            pairs.append((_text(key), _text(item)))
    return pairs


def build_url(url: str, params: Optional[Mapping[str, Any]] = None) -> str:
    """Az URL és a paraméterek összefűzése (RFC 3986, %20); a töredéket (#) elhagyja."""
    parts = urllib.parse.urlsplit(url)
    pairs = _param_pairs(params)
    if pairs:
        extra = urllib.parse.urlencode(pairs, quote_via=urllib.parse.quote)
        parts = parts._replace(query=f"{parts.query}&{extra}" if parts.query else extra)
    return urllib.parse.urlunsplit(parts._replace(fragment=""))


def canonical_request(url: str, params: Optional[Mapping[str, Any]] = None) -> str:
    """Normalizált kérés-szöveg a gyorsítótár-kulcshoz (kisbetűs séma/host, rendezett paraméterek, NFC)."""
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    netloc = host if port in (None, _DEFAULT_PORTS.get(scheme)) else f"{host}:{port}"
    own = [(_text(k), _text(v)) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)]
    query = "&".join(
        f"{urllib.parse.quote(k, safe='')}={urllib.parse.quote(v, safe='')}" for k, v in sorted(own + _param_pairs(params))
    )
    return f"{scheme}://{netloc}{parts.path or '/'}" + (f"?{query}" if query else "")


def parse_retry_after(value: Optional[str], now: datetime) -> Optional[float]:
    """A `Retry-After` másodpercben (szám vagy HTTP-dátum). Érvénytelen: None."""
    if not value or not value.strip():
        return None
    text = value.strip()
    try:
        seconds = float(text)
    except ValueError:
        try:
            moment = email.utils.parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None
        if moment is None:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        seconds = (moment - now).total_seconds()
    if not math.isfinite(seconds):
        return None
    return max(0.0, seconds)


# ---------------------------------------------------------------------------
# a tényleges transport (urllib; átirányítást NEM követ, azt a Fetcher ellenőrzi)
# ---------------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def urllib_transport(request: TransportRequest) -> RawResponse:
    """Egyetlen HTTP GET (átirányítás, proxy, süti nélkül); időkorláttal és méretkorláttal."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    http_request = urllib.request.Request(request.url, headers=dict(request.headers), method="GET")
    started = time.monotonic()
    try:
        try:
            response = opener.open(http_request, timeout=request.timeout_s)
        except urllib.error.HTTPError as err:
            response = err
        try:
            headers = {name.lower(): value for name, value in response.headers.items()}
            declared = headers.get("content-length", "")
            if declared.isdigit() and int(declared) > request.max_bytes:
                raise ResponseTooLarge(f"a válasz mérete ({declared} bájt) meghaladja a korlátot ({request.max_bytes})")
            chunks: List[bytes] = []
            total = 0
            while True:
                chunk = response.read(min(_READ_CHUNK, request.max_bytes + 1 - total))
                if not chunk:
                    break
                total += len(chunk)
                if total > request.max_bytes:
                    raise ResponseTooLarge(f"a válasz meghaladja a korlátot ({request.max_bytes} bájt)")
                chunks.append(chunk)
                if time.monotonic() - started > request.timeout_s:
                    raise FetchTimeout("a letöltés túllépte az időkorlátot")
            return RawResponse(int(response.status), headers, b"".join(chunks))
        finally:
            response.close()
    except FetchError:
        raise
    except urllib.error.URLError as err:
        if isinstance(err.reason, (socket.timeout, TimeoutError)):
            raise FetchTimeout("időtúllépés") from None
        raise NetworkError(f"hálózati hiba: {_describe(err.reason)}") from None
    except (socket.timeout, TimeoutError):
        raise FetchTimeout("időtúllépés") from None
    except (http.client.HTTPException, OSError) as exc:
        raise NetworkError(f"hálózati hiba: {_describe(exc)}") from None


def _describe(reason: object) -> str:
    detail = getattr(reason, "strerror", None) or str(reason)
    return f"{type(reason).__name__}: {detail}" if detail else type(reason).__name__


# ---------------------------------------------------------------------------
# a Fetcher
# ---------------------------------------------------------------------------
class Fetcher:
    """Udvarias HTTP GET kapuzott forrásokhoz. Szálbiztos: hostonként egyszerre egy kérés fut."""

    def __init__(
        self,
        user_agent: str,
        sources: Mapping[str, Source],
        *,
        min_interval_s: float = 1.0,
        timeout_s: float = 30.0,
        max_bytes: int = 5_000_000,
        retries: int = 2,
        url_guard: Optional[Callable[[str], None]] = None,
        transport: Optional[Transport] = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = utc_now,
        offline: bool = False,
        allow_loopback_http: bool = False,
        backoff_s: float = 2.0,
        max_wait_s: float = 30.0,
        max_redirects: int = 3,
    ) -> None:
        if not isinstance(user_agent, str) or not user_agent.strip() or not user_agent.isascii():
            raise ValueError("azonosító (ASCII) User-Agent kell")
        self.sources = dict(sources)
        self.min_interval_s, self.timeout_s, self.max_bytes, self.retries = min_interval_s, timeout_s, max_bytes, retries
        self._url_guard = url_guard
        self._transport: Transport = transport or urllib_transport
        self._clock, self._sleep, self._now = clock, sleep, now
        self._offline = offline
        self._allow_loopback_http = allow_loopback_http
        self._backoff_s, self._max_wait_s, self._max_redirects = backoff_s, max_wait_s, max_redirects
        self._headers = {"User-Agent": user_agent.strip(), "Accept-Encoding": "identity"}
        self._lock = threading.Lock()
        self._host_locks: Dict[str, threading.Lock] = {}
        self._last_request: Dict[str, float] = {}
        self._stats: Counter = Counter()

    @property
    def stats(self) -> Dict[str, float]:
        base = dict.fromkeys(
            ("requests", "ok", "retries", "rate_limited", "server_errors", "client_errors", "timeouts",
             "network_errors", "redirects", "refused", "throttled", "waited_s", "bytes", "halted"), 0)
        with self._lock:
            base.update(self._stats)
        return base

    def check(self, url: str, source_id: str, params: Optional[Mapping[str, Any]] = None) -> str:
        """Hálózat nélkül ellenőrzi a kérést (URL-szabályok, őr, forrás-kapu); a végleges URL-t adja."""
        return self._prepare(url, source_id, params)[0]

    def get(self, url: str, source_id: str, params: Optional[Mapping[str, Any]] = None) -> Response:
        """Lekéri az URL-t a `source_id` forrás nevében; 2xx esetén Response, különben FetchError."""
        final_url, host = self._prepare(url, source_id, params)
        if self._offline:
            self._count("refused")
            raise OfflineError("offline mód: hálózati hívás nincs")
        with self._host_lock(host):
            return self._get_with_retries(final_url, self.sources[source_id], host)

    # -- belső --------------------------------------------------------------
    def _count(self, key: str, amount: float = 1) -> None:
        with self._lock:
            self._stats[key] += amount

    def _host_lock(self, host: str) -> threading.Lock:
        with self._lock:
            return self._host_locks.setdefault(host, threading.Lock())

    def _prepare(self, url: str, source_id: str, params: Optional[Mapping[str, Any]]) -> Tuple[str, str]:
        try:
            final_url = build_url(url, params)
            parts = self._validate_url(final_url)
            host = (parts.hostname or "").lower()
            if self._url_guard is not None:
                self._url_guard(f"{parts.path}?{parts.query}")
            self._gate(source_id, host)
        except FetchError:
            self._count("refused")
            raise
        except (TypeError, ValueError) as exc:
            self._count("refused")
            raise UrlRefused(f"érvénytelen kérés: {type(exc).__name__}") from None
        return final_url, host

    def _validate_url(self, url: str) -> urllib.parse.SplitResult:
        if not isinstance(url, str) or not url or len(url) > MAX_URL_LENGTH:
            raise UrlRefused("érvénytelen URL")
        if not url.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in url):
            raise UrlRefused("az URL nem lehet szóközös, vezérlőkaraktert vagy nem ASCII karaktert tartalmazó (százalékos kódolás kell)")
        try:
            parts = urllib.parse.urlsplit(url)
            parts.port  # noqa: B018
        except ValueError:
            raise UrlRefused("az URL alakja érvénytelen") from None
        host = (parts.hostname or "").lower()
        if not host:
            raise UrlRefused("az URL-ből hiányzik a host")
        if parts.username is not None or parts.password is not None:
            raise UrlRefused("az URL nem tartalmazhat hitelesítő adatot")
        scheme = parts.scheme.lower()
        if scheme == "https" or (scheme == "http" and self._allow_loopback_http and host == "127.0.0.1"):
            return parts
        if scheme == "http" and any(self._same_origin(s.base_url, parts) for s in self.sources.values() if s.internal_http):
            return parts
        raise UrlRefused("csak https URL engedett")

    @staticmethod
    def _same_origin(base_url: str, parts: urllib.parse.SplitResult) -> bool:
        base = urllib.parse.urlsplit(base_url)
        return base.scheme == "http" and (base.hostname or "").lower() == (parts.hostname or "").lower() and (base.port or 80) == (parts.port or 80)

    def _gate(self, source_id: str, host: str) -> None:
        info = self.sources.get(source_id)
        if info is None:
            raise SourceForbidden(f"ismeretlen forrás: {source_id}")
        if info.access != "api":
            raise SourceForbidden(f"a(z) {source_id} forrás programból nem olvasható (access={info.access})")
        if not info.enabled:
            raise SourceDisabled(f"a(z) {source_id} forrás ki van kapcsolva ({info.disabled_reason or 'ok nélkül'})")
        expected = (urllib.parse.urlsplit(info.base_url).hostname or "").lower() if info.base_url else ""
        if not expected or host != expected:
            raise SourceForbidden(f"a kérés hostja ({host}) nem a(z) {source_id} forrásé")

    def _pace(self, host: str) -> None:
        now = self._clock()
        last = self._last_request.get(host)
        if last is not None and now < last + self.min_interval_s:
            wait = last + self.min_interval_s - now
            self._count("throttled")
            self._wait(wait)
            now = max(self._clock(), last + self.min_interval_s)
        self._last_request[host] = now

    def _wait(self, seconds: float) -> None:
        self._count("waited_s", seconds)
        self._sleep(seconds)

    def _backoff(self, attempt: int) -> float:
        return min(self._backoff_s * (2 ** (attempt - 1)), self._max_wait_s)

    def _get_with_retries(self, url: str, source: Source, host: str) -> Response:
        attempts = self.retries + 1
        for attempt in range(1, attempts + 1):
            try:
                raw, final_url = self._request(url, source)
            except NetworkError as exc:
                self._count("timeouts" if isinstance(exc, FetchTimeout) else "network_errors")
                error: FetchError = exc
                wait = self._backoff(attempt)
            else:
                status = raw.status
                if 200 <= status < 300:
                    self._count("ok")
                    self._count("bytes", len(raw.body))
                    return Response(status, raw.body, final_url, source.id, dict(raw.headers), format_ts(self._now()))
                if source.quota is not None and status in source.halt_statuses:
                    source.quota.halt(f"HTTP {status}")
                    self._count("halted")
                    raise QuotaExceeded(f"a forrás aznapra leállt (HTTP {status}, {host})")
                if status == 429 or status >= 500:
                    self._count("rate_limited" if status == 429 else "server_errors")
                    retry_after = parse_retry_after(raw.headers.get("retry-after"), self._now())
                    error = HTTPStatusError(f"HTTP {status} ({host})", status=status, retry_after=retry_after, attempts=attempt)
                    if retry_after is not None and retry_after > self._max_wait_s:
                        raise error
                    wait = retry_after if retry_after is not None else self._backoff(attempt)
                else:
                    self._count("client_errors")
                    raise HTTPStatusError(f"HTTP {status} ({host})", status=status, attempts=attempt)
            log.info("lekérés sikertelen (%s, %d/%d. kísérlet): %s", host, attempt, attempts, type(error).__name__)
            if attempt == attempts:
                raise error
            self._count("retries")
            self._wait(wait)
        raise AssertionError("elérhetetlen")  # pragma: no cover

    def _request(self, url: str, source: Source) -> Tuple[RawResponse, str]:
        origin = urllib.parse.urlsplit(url)
        origin_key = ((origin.hostname or "").lower(), origin.port or _DEFAULT_PORTS.get(origin.scheme.lower()))
        current = url
        for _hop in range(self._max_redirects + 1):
            if source.quota is not None:
                source.quota.take()  # minden tényleges hálózati kérés (újrapróbálás, átirányítás is) számít
            self._pace((urllib.parse.urlsplit(current).hostname or "").lower())
            self._count("requests")
            self._count(f"source.{source.id}")
            raw = self._transport(TransportRequest(current, self._headers, self.timeout_s, self.max_bytes))
            if raw.status not in REDIRECT_STATUSES:
                return raw, current
            current = self._redirect_target(current, raw, origin_key)
            self._count("redirects")
        self._count("refused")
        raise RedirectRefused("túl sok átirányítás")

    def _redirect_target(self, current: str, raw: RawResponse, origin_key: Tuple[str, Optional[int]]) -> str:
        try:
            location = raw.headers.get("location", "")
            if not location:
                raise RedirectRefused("az átirányításból hiányzik a Location fejléc")
            target = urllib.parse.urljoin(current, location)
            try:
                parts = self._validate_url(target)
            except UrlRefused as exc:
                raise RedirectRefused(f"átirányítás elutasítva: {exc}") from None
            key = ((parts.hostname or "").lower(), parts.port or _DEFAULT_PORTS.get(parts.scheme.lower()))
            if key != origin_key:
                raise RedirectRefused(f"átirányítás idegen hostra elutasítva ({key[0]})")
            if self._url_guard is not None:
                self._url_guard(f"{parts.path}?{parts.query}")
            return urllib.parse.urlunsplit(parts._replace(fragment=""))
        except FetchError:
            self._count("refused")
            raise
