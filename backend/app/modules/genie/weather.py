"""Small, keyless weather adapter used by Genie meal suggestions."""
from __future__ import annotations

import time
from dataclasses import dataclass

import httpx


CITY_COORDINATES: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "bangalore": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "new delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

_CACHE: dict[str, tuple[float, "WeatherSnapshot"]] = {}
_CACHE_SECONDS = 600


@dataclass(frozen=True)
class WeatherSnapshot:
    city: str
    temperature_c: float
    precipitation: bool
    condition: str
    meal_hint: str
    terms: tuple[str, ...]


def _condition(code: int, precipitation: bool) -> tuple[str, str, tuple[str, ...]]:
    if precipitation or code in {51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99}:
        return "rainy", "warm comfort food", ("khichdi", "noodles", "soup", "biryani", "curry")
    if code in {0, 1}:
        return "clear", "a lighter meal", ("salad", "dosa", "idli", "rice", "bowl")
    if code in {2, 3, 45, 48}:
        return "cloudy", "something comforting", ("dosa", "khichdi", "noodles", "paratha", "rice")
    return "warm", "something refreshing", ("salad", "chaat", "dosa", "bowl", "juice")


async def current_weather(city: str | None, latitude: float | None = None, longitude: float | None = None) -> WeatherSnapshot | None:
    """Return cached current conditions. Network errors deliberately degrade to None."""
    normalized = (city or "").strip().lower()
    coordinates = (latitude, longitude) if latitude is not None and longitude is not None else CITY_COORDINATES.get(normalized)
    if coordinates is None:
        return None
    cache_key = normalized or f"{coordinates[0]:.3f},{coordinates[1]:.3f}"
    cached = _CACHE.get(cache_key)
    if cached and time.monotonic() - cached[0] < _CACHE_SECONDS:
        return cached[1]
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": coordinates[0], "longitude": coordinates[1],
                    "current": "temperature_2m,weather_code,precipitation",
                    "timezone": "Asia/Kolkata",
                },
            )
            response.raise_for_status()
            current = response.json().get("current", {})
            temperature = float(current["temperature_2m"])
            code = int(current.get("weather_code", 0))
            precipitation = float(current.get("precipitation", 0) or 0) > 0
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return None
    condition, meal_hint, terms = _condition(code, precipitation)
    snapshot = WeatherSnapshot(
        city=city or "your city", temperature_c=temperature, precipitation=precipitation,
        condition=condition, meal_hint=meal_hint, terms=terms,
    )
    _CACHE[cache_key] = (time.monotonic(), snapshot)
    return snapshot

