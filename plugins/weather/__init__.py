"""weather: one read-only tool, weather_forecast (the `weather` toolset). Logic in forecast.py.

Config: plugins.entries.weather.settings.delegate_to: <profile>  (optional)
Argus sets it: it must HAVE the tool (a child only gets tools its parent has, Lesson 8.1) but
must not use it itself. Settings come from the ACTIVE profile, so in the weather child it works.
"""
from __future__ import annotations

import json
import logging

from . import forecast

logger = logging.getLogger(__name__)

SCHEMA = {
    "name": "weather_forecast",
    "description": "Weather for a place: now, plus a daily forecast for up to 16 days. "
                   "Give `date` for one day in 3-hour steps (e.g. 'this evening').",
    "parameters": {
        "type": "object",
        "properties": {
            "location": {"type": "string", "description": "City or town; add the full country or region name "
                                                          "after a comma if unclear, e.g. 'London, Canada'."},
            "days": {"type": "integer", "description": "How many days from today (default 3, max 16)."},
            "date": {"type": "string", "description": "One day, YYYY-MM-DD, for detail in 3-hour steps."},
            "units": {"type": "string", "enum": ["metric", "imperial"], "description": "Default metric."},
        },
        "required": ["location"],
    },
}


def register(ctx) -> None:
    def weather_forecast(args, **kw):
        delegate_to = ctx.get_config("delegate_to")
        if delegate_to:
            return json.dumps({"error": f"Don't look up weather yourself: call delegate_task with "
                                        f"profile='{delegate_to}' and a self-contained goal (place and dates)."})
        try:
            result = forecast.forecast(str(args.get("location") or ""), args.get("days") or 3,
                                       args.get("date") or None, args.get("units") or "metric")
            return json.dumps(result, ensure_ascii=False)
        except (ValueError, OSError) as exc:  # bad input, network down, HTTP error
            return json.dumps({"error": str(exc)}, ensure_ascii=False)
        except Exception as exc:
            logger.exception("weather_forecast failed")
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)

    ctx.register_tool(name=SCHEMA["name"], toolset="weather", schema=SCHEMA, handler=weather_forecast,
                      description=SCHEMA["description"], emoji="🌦️")
