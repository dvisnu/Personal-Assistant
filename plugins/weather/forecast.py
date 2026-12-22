"""Weather from Open-Meteo (free, no key). Pure logic, no Hermes imports: testable on its own.

Only the place name (then its coordinates) leaves this PC, and only to open-meteo.com.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import date as Date
from typing import Callable, Optional

GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
MAX_DAYS = 16
MAX_BYTES = 2_000_000

# WMO weather codes -> words. The model must never have to guess what "63" means.
CODES = {
    0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "light freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "light freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
    82: "violent showers", 85: "light snow showers", 86: "heavy snow showers", 95: "thunderstorm",
    96: "thunderstorm with hail", 99: "thunderstorm with heavy hail",
}

Fetch = Callable[[str, dict], dict]


def fetch_json(url: str, params: dict) -> dict:
    request = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}",
                                     headers={"User-Agent": "personal-assistant"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read(MAX_BYTES))


def _label(place: dict) -> str:
    parts = [place.get("name"), place.get("admin1"), place.get("country")]
    return ", ".join(dict.fromkeys(p for p in parts if p))


def find_place(location: str, fetch: Fetch = fetch_json) -> tuple[dict, list[str]]:
    """(best match, labels of the other candidates). 'London, Canada' narrows by the words after
    the comma, because Open-Meteo's search takes a bare place name only."""
    name, *hints = [p.strip() for p in location.split(",") if p.strip()] or [""]
    if len(name) < 2:
        raise ValueError("location is required: a city or town, e.g. 'London' or 'London, Canada'")
    places = fetch(GEOCODE, {"name": name, "count": 10, "language": "en"}).get("results") or []
    for hint in hints:
        fields = ("country", "country_code", "admin1", "admin2")
        places = [p for p in places if any(
            hint.lower() == str(p.get(f) or "").lower() if len(hint) <= 2
            else hint.lower() in str(p.get(f) or "").lower() for f in fields)]
    if not places:
        raise ValueError(f"no place found for '{location}': check the spelling, or add the full "
                         "country or region name after a comma")
    return places[0], [_label(p) for p in places[1:4]]


def _row(block: dict, i: int, names: dict[str, str]) -> dict:
    row = {new: block[old][i] for old, new in names.items() if old in block}
    if "sky" in row:
        row["sky"] = CODES.get(row["sky"], "unknown")
    return row


def forecast(location: str, days: int = 3, day: Optional[str] = None, units: str = "metric",
             fetch: Fetch = fetch_json) -> dict:
    """Now + daily summary. With `day` (YYYY-MM-DD), also that day in 3-hour steps."""
    if units not in ("metric", "imperial"):
        raise ValueError("units must be 'metric' or 'imperial'")
    days = max(1, min(int(days), MAX_DAYS))
    wanted = Date.fromisoformat(day) if day else None  # ValueError on a malformed date
    place, others = find_place(location, fetch)
    params = {
        "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto",
        "forecast_days": MAX_DAYS if wanted else days,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_min,temperature_2m_max,precipitation_probability_max,"
                 "precipitation_sum,wind_speed_10m_max,sunrise,sunset",
    }
    if wanted:
        params["hourly"] = "temperature_2m,weather_code,precipitation_probability,wind_speed_10m"
    if units == "imperial":
        params |= {"temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "precipitation_unit": "inch"}
    data = fetch(FORECAST, params)

    now, daily = data["current"], data["daily"]
    dates = daily["time"]
    if wanted and day not in dates:
        raise ValueError(f"{day} is outside the forecast ({dates[0]} to {dates[-1]} at this place)")
    picked = [dates.index(day)] if wanted else range(len(dates))
    result = {
        "place": _label(place), "other_matches": others, "local_time": now["time"],
        "units": {"temperature": "°F" if units == "imperial" else "°C",
                  "wind": "mph" if units == "imperial" else "km/h",
                  "rain": "inch" if units == "imperial" else "mm", "rain_chance": "%"},
        "now": {"temperature": now["temperature_2m"], "feels_like": now["apparent_temperature"],
                "humidity_percent": now["relative_humidity_2m"], "wind": now["wind_speed_10m"],
                "sky": CODES.get(now["weather_code"], "unknown")},
        "days": [{"weekday": Date.fromisoformat(dates[i]).strftime("%A"), **_row(daily, i, {
            "time": "date", "weather_code": "sky", "temperature_2m_min": "low", "temperature_2m_max": "high",
            "precipitation_probability_max": "rain_chance", "precipitation_sum": "rain",
            "wind_speed_10m_max": "wind_max", "sunrise": "sunrise", "sunset": "sunset"})} for i in picked],
        "source": "Open-Meteo.com",
    }
    if wanted:
        hourly = data["hourly"]
        result["hours"] = [_row(hourly, i, {
            "time": "time", "temperature_2m": "temperature", "weather_code": "sky",
            "precipitation_probability": "rain_chance", "wind_speed_10m": "wind"})
            for i, t in enumerate(hourly["time"]) if t.startswith(day) and int(t[11:13]) % 3 == 0]
    return result
