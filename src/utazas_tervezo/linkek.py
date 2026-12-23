"""Kitöltött keresőlinkek: Ryanair, Google Flights, Booking, Airbnb. Csak hely, dátum, létszám kerül beléjük."""

from __future__ import annotations

from urllib.parse import quote, urlencode

HONNAN = "BUD"


def _nap(szoveg: str) -> str:
    return szoveg[:10]


def ryanair(cel: str, oda: str, vissza: str, felnott: int = 1) -> str:
    q = urlencode({"adults": felnott, "teens": 0, "children": 0, "infants": 0, "dateOut": _nap(oda), "dateIn": _nap(vissza),
                   "isReturn": "true", "originIata": HONNAN, "destinationIata": cel})
    return f"https://www.ryanair.com/hu/hu/trip/flights/select?{q}"


def google_flights(cel: str, oda: str, vissza: str) -> str:
    q = f"Flights to {cel} from {HONNAN} on {_nap(oda)} through {_nap(vissza)}"
    return f"https://www.google.com/travel/flights?{urlencode({'q': q, 'curr': 'HUF'}, quote_via=quote)}"


def booking(hely: str, be: str, ki: str, felnott: int = 1) -> str:
    q = urlencode({"ss": hely, "checkin": _nap(be), "checkout": _nap(ki), "group_adults": felnott, "no_rooms": 1,
                   "group_children": 0, "selected_currency": "HUF"}, quote_via=quote)
    return f"https://www.booking.com/searchresults.html?{q}"


def airbnb(hely: str, be: str, ki: str, felnott: int = 1) -> str:
    q = urlencode({"checkin": _nap(be), "checkout": _nap(ki), "adults": felnott}, quote_via=quote)
    return f"https://www.airbnb.com/s/{quote(hely, safe='')}/homes?{q}"


def mind(cel: str, hely: str, oda: str, vissza: str, felnott: int = 1) -> dict[str, str]:
    """Az út négy linkje; a szállás-keresés az érkezés és a hazaindulás napjára szól."""
    return {"ryanair": ryanair(cel, oda, vissza, felnott), "google_flights": google_flights(cel, oda, vissza),
            "booking": booking(hely, oda, vissza, felnott), "airbnb": airbnb(hely, oda, vissza, felnott)}
