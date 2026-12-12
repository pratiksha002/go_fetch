"""Home-country priority: ordering only. Nothing is hidden, and the displayed match score never changes."""
from ..config import settings


def home_country(prefs: dict | None) -> str:
    """The user's choice wins (an empty string means 'no priority'); otherwise the configured default."""
    if prefs and "home_country" in prefs:
        return (prefs["home_country"] or "").strip()
    return settings.priority_country.strip()


def adjusted(score: float, country: str | None, home: str) -> float:
    return score + (settings.priority_bonus if home and (country or "").lower() == home.lower() else 0)
