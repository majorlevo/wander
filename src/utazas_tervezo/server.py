"""Helyi, csak-stdlib HTTP szerver (`serve` parancs)."""

from __future__ import annotations

import json
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .models import TripSpec
from .planner import build_trip_plan, load_trip_plan_from_json, write_trip_outputs
from .render import render_cards_html, render_empty_index_html, render_trip_html

MAX_BODY_BYTES = 32 * 1024

_CSP = (
    "default-src 'none'; "
    "style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "base-uri 'none'; "
    "form-action 'self'"
)


class _TripHandler(BaseHTTPRequestHandler):
    out_dir: Path
    radar_url: str | None

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Csendesebb naplózás, személyes úti célok felesleges kiírása nélkül.
        return

    def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", _CSP)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", raw)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/healthz":
            self._send_json(HTTPStatus.OK, {"status": "ok"})
            return

        if path in ("/", "/utazas.html"):
            plan_json = self.out_dir / "utazas.json"
            if plan_json.is_file():
                try:
                    plan = load_trip_plan_from_json(plan_json)
                    html_doc = render_trip_html(plan, interactive_server=True)
                except (OSError, ValueError, KeyError):
                    html_doc = render_empty_index_html()
            else:
                html_doc = render_empty_index_html()
            self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", html_doc.encode("utf-8"))
            return

        if path in ("/kartyak.html", "/cards"):
            cards_file = self.out_dir / "kartyak.html"
            if cards_file.is_file():
                data = cards_file.read_bytes()
            else:
                data = render_cards_html().encode("utf-8")
            self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", data)
            return

        if path in ("/utazas.json", "/deadlines.json"):
            target = self.out_dir / path.lstrip("/")
            if not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Fájl nem található."})
                return
            self._send_bytes(HTTPStatus.OK, "application/json; charset=utf-8", target.read_bytes())
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Ismeretlen útvonal."})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path != "/api/plan":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Ismeretlen útvonal."})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Érvénytelen Content-Length."})
            return
        if length <= 0 or length > MAX_BODY_BYTES:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "A kérés mérete érvénytelen."})
            return

        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Hibás JSON."})
            return
        if not isinstance(payload, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "JSON objektum szükséges."})
            return

        try:
            dest = str(payload.get("destination") or "").strip()
            start = date.fromisoformat(str(payload.get("start_date") or "").strip())
            days = int(payload.get("days") or 0)
            transport = str(payload.get("transport") or "vonat").strip()
            season_raw = str(payload.get("season") or "").strip()
            season = season_raw if season_raw else None
            acts_raw = payload.get("activities") or []
            if not isinstance(acts_raw, list):
                raise ValueError("Az activities mező lista legyen.")
            activities = tuple(str(a).strip() for a in acts_raw if str(a).strip())
            temp_val = payload.get("temp_c")
            temp_c = None if temp_val in (None, "") else float(temp_val)

            spec = TripSpec(
                destination=dest,
                start_date=start,
                days=days,
                transport=transport,
                season=season,
                activities=activities,
                temp_c=temp_c,
            )
        except (ValueError, TypeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            return

        plan = build_trip_plan(spec, radar_base_url=self.radar_url, fetch_weather=False, probe_radar=False)
        write_trip_outputs(plan, self.out_dir)
        self._send_json(HTTPStatus.OK, {"ok": True, "trip_id": spec.trip_id})


def create_server(host: str, port: int, out_dir: Path, radar_url: str | None = None) -> ThreadingHTTPServer:
    """ThreadingHTTPServer példányosítása adott kimeneti könyvtárral."""
    out_dir.mkdir(parents=True, exist_ok=True)

    class Handler(_TripHandler):
        pass

    Handler.out_dir = out_dir
    Handler.radar_url = radar_url
    return ThreadingHTTPServer((host, port), Handler)


def serve(host: str, port: int, out_dir: Path, radar_url: str | None = None) -> None:
    """Szerver indítása Ctrl+C-ig."""
    srv = create_server(host, port, out_dir, radar_url)
    bound_host, bound_port = srv.server_address[0], srv.server_address[1]
    print(f"utazas-tervezo fut: http://{bound_host}:{bound_port}/ (könyvtár: {out_dir})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
