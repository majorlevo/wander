"""Gyorsítótár külső válaszokhoz SQLite fájlban (vagy memóriában), TTL-lel (csak standard könyvtár).
A glutenmentes-radar cache.py-jának általánosítása.

Szabályok:
  - kulcs = SHA-256(forrás + normalizált kérés): a nyers kérés nem tárolódik;
  - a lejárt sor logikailag lejárt, fizikailag marad: NINCS DELETE, `INSERT OR REPLACE` sincs (a frissítés UPSERT);
  - a 429 és az 5xx válasz nem kerül be;
  - a TTL másodpercben adható (alap: `ttl_s`, hívásonként felülírható).
Nincs havi archiválás (a radar-féle forgatás nem általánosodott): a fájl nő, az archiválás a hívó dolga.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Union

from .fetch import (Fetcher, FetchError, Response, build_url, canonical_request, format_ts, utc_now)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS cache (
  key TEXT PRIMARY KEY CHECK (length(key) = 64),
  source_id TEXT NOT NULL,
  fetched_at TEXT NOT NULL,
  ttl_s INTEGER NOT NULL CHECK (ttl_s >= 1),
  status INTEGER NOT NULL,
  body BLOB NOT NULL
)"""


@dataclass(frozen=True)
class CacheEntry:
    status: int
    body: bytes = field(repr=False)
    fetched_at: str
    ttl_s: int
    expired: bool  # csak `allow_stale=True` mellett lehet igaz


def cache_key(source_id: str, url: str, params: Optional[Mapping[str, Any]] = None) -> str:
    return hashlib.sha256(f"{source_id}\n{canonical_request(url, params)}".encode("utf-8")).hexdigest()


def _parse(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


class Cache:
    """A gyorsítótár-fájl kezelője (nem szálbiztos: szálanként egy példány)."""

    def __init__(self, path: Union[str, Path] = ":memory:", *, ttl_s: int = 86400,
                 clock: Callable[[], datetime] = utc_now) -> None:
        if isinstance(ttl_s, bool) or not isinstance(ttl_s, int) or ttl_s < 1:
            raise ValueError("a ttl_s pozitív egész kell")
        self.ttl_s = ttl_s
        self._clock = clock
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.execute(_SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def get(self, source_id: str, url: str, params: Optional[Mapping[str, Any]] = None, *,
            allow_stale: bool = False, now: Optional[datetime] = None) -> Optional[CacheEntry]:
        moment = now if now is not None else self._clock()
        row = self.conn.execute("SELECT fetched_at, ttl_s, status, body FROM cache WHERE key = ?",
                                (cache_key(source_id, url, params),)).fetchone()
        if row is None:
            return None
        fetched_at, ttl_s, status, body = row
        expired = moment >= _parse(fetched_at) + timedelta(seconds=ttl_s)
        if expired and not allow_stale:
            return None
        return CacheEntry(int(status), bytes(body), fetched_at, int(ttl_s), expired)

    def put(self, source_id: str, url: str, status: int, body: bytes, params: Optional[Mapping[str, Any]] = None, *,
            ttl_s: Optional[int] = None, now: Optional[datetime] = None) -> bool:
        """UPSERT. A 429 és az 5xx nem kerül be: False (nem hiba)."""
        if isinstance(status, bool) or not isinstance(status, int) or not 100 <= status <= 599:
            raise ValueError("érvénytelen HTTP-állapot")
        if status == 429 or status >= 500:
            return False
        if not isinstance(body, (bytes, bytearray, memoryview)):
            raise TypeError("a válasz törzse bájt kell")
        ttl = self.ttl_s if ttl_s is None else ttl_s
        if isinstance(ttl, bool) or not isinstance(ttl, int) or ttl < 1:
            raise ValueError("a ttl_s pozitív egész kell")
        moment = now if now is not None else self._clock()
        with self.conn:
            self.conn.execute(
                "INSERT INTO cache (key, source_id, fetched_at, ttl_s, status, body) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (key) DO UPDATE SET source_id = excluded.source_id, fetched_at = excluded.fetched_at, "
                "ttl_s = excluded.ttl_s, status = excluded.status, body = excluded.body",
                (cache_key(source_id, url, params), source_id, format_ts(moment), ttl, status, bytes(body)))
        return True

    def count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0])


class CachedFetcher:
    """A Fetcher `get()` felülete gyorsítótárral: előbb a tároló, hiány esetén a hálózat; csak a 2xx válasz kerül be.
    A forrás-kapu a gyorsítótárból szolgálást is megállítja. `stale_if_error`: hálózati vagy forrás-hiba (a napi
    korlát is) esetén a lejárt találat is jó, `stale=True` jelzéssel. Offline módban a friss találat kiszolgálódik."""

    def __init__(self, fetcher: Fetcher, cache: Cache, *, stale_if_error: bool = False) -> None:
        self.fetcher, self.cache, self.stale_if_error = fetcher, cache, stale_if_error
        self._counts: Counter = Counter()

    @property
    def stats(self) -> Dict[str, int]:
        base = dict.fromkeys(("cache_hits", "cache_misses", "cache_stale", "cache_stored"), 0)
        base.update(self._counts)
        return base

    def get(self, url: str, source_id: str, params: Optional[Mapping[str, Any]] = None, *,
            ttl_s: Optional[int] = None) -> Response:
        self.fetcher.check(url, source_id, params)
        entry = self.cache.get(source_id, url, params)
        if entry is not None:
            self._counts["cache_hits"] += 1
            return self._from_entry(entry, url, source_id, params, stale=False)
        self._counts["cache_misses"] += 1
        try:
            response = self.fetcher.get(url, source_id, params)
        except FetchError:
            stale = self.cache.get(source_id, url, params, allow_stale=True) if self.stale_if_error else None
            if stale is None:
                raise
            self._counts["cache_stale"] += 1
            return self._from_entry(stale, url, source_id, params, stale=True)
        if self.cache.put(source_id, url, response.status, response.body, params, ttl_s=ttl_s):
            self._counts["cache_stored"] += 1
        return response

    @staticmethod
    def _from_entry(entry: CacheEntry, url: str, source_id: str, params: Optional[Mapping[str, Any]], *, stale: bool) -> Response:
        return Response(status=entry.status, body=entry.body, url=build_url(url, params), source_id=source_id,
                        headers={}, fetched_at=entry.fetched_at, from_cache=True, stale=stale)
