"""Unit tests for plugins/weather and plugins/news-feed (pure logic, no network, no Hermes)."""
import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path

PLUGINS = Path(__file__).resolve().parent.parent / "plugins"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


W = load("weather_forecast_logic", PLUGINS / "weather" / "forecast.py")
N = load("news_feed_logic", PLUGINS / "news-feed" / "feed.py")

LONDON = {"name": "London", "admin1": "England", "country": "United Kingdom", "country_code": "GB", "latitude": 51.5, "longitude": -0.1}
ONTARIO = {"name": "London", "admin1": "Ontario", "country": "Canada", "country_code": "CA", "latitude": 43.0, "longitude": -81.2}


def fake_weather(url, params):
    if url == W.GEOCODE:
        return {"results": [LONDON, ONTARIO]} if params["name"] == "London" else {}
    fake_weather.params = params
    dates = [f"2026-12-{22 + i}" for i in range(min(params["forecast_days"], 9))]
    n = len(dates)
    data = {"current": {"time": "2026-12-22T08:00", "temperature_2m": 5.4, "apparent_temperature": 2.0,
                        "relative_humidity_2m": 80, "weather_code": 61, "wind_speed_10m": 12},
            "daily": {"time": dates, "weather_code": [3] * n, "temperature_2m_min": [1] * n, "temperature_2m_max": [7] * n,
                      "precipitation_probability_max": [40] * n, "precipitation_sum": [0.2] * n, "wind_speed_10m_max": [20] * n,
                      "sunrise": ["x"] * n, "sunset": ["y"] * n}}
    if "hourly" in params:
        times = [f"{d}T{h:02d}:00" for d in dates for h in range(24)]
        m = len(times)
        data["hourly"] = {"time": times, "temperature_2m": [4] * m, "weather_code": [999] * m,
                          "precipitation_probability": [10] * m, "wind_speed_10m": [9] * m}
    return data


class WeatherTest(unittest.TestCase):
    def test_now_and_days_in_words(self):
        r = W.forecast("London", 2, fetch=fake_weather)
        self.assertEqual(r["place"], "London, England, United Kingdom")
        self.assertEqual(r["other_matches"], ["London, Ontario, Canada"])
        self.assertEqual(r["now"]["sky"], "light rain")
        self.assertEqual([d["weekday"] for d in r["days"]], ["Tuesday", "Wednesday"])
        self.assertNotIn("hours", r)

    def test_hint_after_comma_picks_the_other_london(self):
        for hint in ("Canada", "CA", "ontario"):
            self.assertEqual(W.forecast(f"London, {hint}", fetch=fake_weather)["place"], "London, Ontario, Canada")

    def test_one_day_in_three_hour_steps(self):
        r = W.forecast("London", day="2026-12-24", fetch=fake_weather)
        self.assertEqual([d["date"] for d in r["days"]], ["2026-12-24"])
        self.assertEqual(len(r["hours"]), 8)
        self.assertEqual(r["hours"][0]["sky"], "unknown")  # a code we don't know is never guessed

    def test_bad_input_is_refused(self):
        for kw in ({"location": ""}, {"location": "Nowhereville"}, {"location": "London, Narnia"},
                   {"location": "London", "day": "tomorrow"}, {"location": "London", "day": "2027-06-01"},
                   {"location": "London", "units": "kelvin"}):
            with self.subTest(kw), self.assertRaises(ValueError):
                W.forecast(fetch=fake_weather, **kw)

    def test_days_are_capped_and_units_passed_on(self):
        r = W.forecast("London", 99, units="imperial", fetch=fake_weather)
        self.assertEqual(fake_weather.params["forecast_days"], W.MAX_DAYS)
        self.assertEqual(fake_weather.params["temperature_unit"], "fahrenheit")
        self.assertEqual(r["units"]["temperature"], "°F")


NOW = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)


def item(title, date, source="Example Times"):
    return (f"<item><title>{title} - {source}</title><link>https://news.google.com/x</link>"
            f"<pubDate>{date}</pubDate><source url='https://e.com'>{source}</source></item>")


def feed(*items):
    return lambda url: f"<rss><channel>{''.join(items)}</channel></rss>".encode()


class NewsTest(unittest.TestCase):
    def test_recent_only_deduplicated_newest_first(self):
        r = N.headlines("space", fetch=feed(
            item("Older story", "Mon, 21 Dec 2026 20:00:00 GMT"),
            item("Newer story", "Tue, 22 Dec 2026 07:00:00 GMT"),
            item("Newer story!", "Tue, 22 Dec 2026 06:00:00 GMT", "Copycat"),
            item("Stale story", "Fri, 18 Dec 2026 07:00:00 GMT"),
            item("Undated story", "")), now=NOW)
        self.assertEqual([h["title"] for h in r["headlines"]], ["Newer story", "Older story"])
        self.assertEqual(r["headlines"][0]["source"], "Example Times")
        self.assertEqual(r["headlines"][0]["published"], "2026-12-22 07:00 UTC")

    def test_limit_keeps_the_most_relevant(self):
        r = N.headlines("x", limit=1, now=NOW, fetch=feed(
            item("Relevant", "Mon, 21 Dec 2026 20:00:00 GMT"), item("Minor", "Tue, 22 Dec 2026 07:00:00 GMT")))
        self.assertEqual([h["title"] for h in r["headlines"]], ["Relevant"])

    def test_url_is_encoded_and_windowed(self):
        self.assertIn("q=a%26b+when%3A24h", N.feed_url("a&b", 24, "GB"))
        self.assertIn("when%3A7d", N.feed_url("x", 168, "US"))
        self.assertNotIn("search", N.feed_url("", 24, "US"))

    def test_bad_input_and_bad_feeds_are_refused(self):
        with self.assertRaises(ValueError):
            N.headlines("x", country="US&x=1", fetch=feed())
        for raw in (b"<html>not closed", b"<!DOCTYPE x [<!ENTITY a 'b'>]><rss/>"):
            with self.subTest(raw), self.assertRaises(ValueError):
                N.headlines("x", fetch=lambda url: raw)

    def test_no_news_is_an_empty_list(self):
        self.assertEqual(N.headlines("x", fetch=feed(), now=NOW)["headlines"], [])


if __name__ == "__main__":
    unittest.main()
