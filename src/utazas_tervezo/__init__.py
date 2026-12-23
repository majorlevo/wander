"""Gluténmentes Utazás- & Csomagolás-Összerakó (utazas-tervezo)."""

__version__ = "0.1.0"

# glutenmentes-radar/CONTRACTS.md tiltott szavak (kisbetűs, ékezetes és ékezet nélküli ellenőrzéshez).
FORBIDDEN_WORDS: tuple[str, ...] = (
    "garantált",
    "garantalt",
    "biztonságos",
    "biztonsagos",
    "guaranteed",
    "safe",
)

CELIAC_DISCLAIMER: str = (
    "összetevők és keresztszennyeződés ellenőrzése szükséges (cöliákia)"
)

TRANSLATION_NOTICE_HU: str = "ellenőrizetlen fordítás"
