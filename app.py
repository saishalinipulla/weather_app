"""
Live Weather Station — Flask backend

Serves the dashboard and exposes two data routes:
  GET /api/weather   -> one-shot JSON snapshot for a lat/lon
  GET /stream         -> Server-Sent-Events feed that polls the upstream
                         weather API on an interval and pushes:
                           event: update  -> fresh readings (always)
                           event: alert   -> only when a watched
                                             condition newly trips

Weather data comes from Open-Meteo (https://open-meteo.com), a free
API that needs no key.
"""
import json
import time
from datetime import datetime, timezone

import requests
from flask import Flask, Response, render_template, request, stream_with_context

app = Flask(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
POLL_SECONDS = 45          # how often the stream re-checks the weather
REQUEST_TIMEOUT = 10

CURRENT_FIELDS = ",".join([
    "temperature_2m",
    "relative_humidity_2m",
    "apparent_temperature",
    "precipitation",
    "rain",
    "weather_code",
    "wind_speed_10m",
    "wind_gusts_10m",
    "surface_pressure",
    "is_day",
])

# WMO weather codes -> (label, icon key)
WEATHER_CODES = {
    0: ("Clear sky", "clear"),
    1: ("Mainly clear", "clear"),
    2: ("Partly cloudy", "cloud"),
    3: ("Overcast", "cloud"),
    45: ("Fog", "fog"),
    48: ("Depositing rime fog", "fog"),
    51: ("Light drizzle", "drizzle"),
    53: ("Moderate drizzle", "drizzle"),
    55: ("Dense drizzle", "drizzle"),
    56: ("Freezing drizzle", "drizzle"),
    57: ("Freezing drizzle", "drizzle"),
    61: ("Slight rain", "rain"),
    63: ("Moderate rain", "rain"),
    65: ("Heavy rain", "rain"),
    66: ("Freezing rain", "rain"),
    67: ("Freezing rain", "rain"),
    71: ("Slight snow", "snow"),
    73: ("Moderate snow", "snow"),
    75: ("Heavy snow", "snow"),
    77: ("Snow grains", "snow"),
    80: ("Slight showers", "rain"),
    81: ("Moderate showers", "rain"),
    82: ("Violent showers", "rain"),
    85: ("Slight snow showers", "snow"),
    86: ("Heavy snow showers", "snow"),
    95: ("Thunderstorm", "storm"),
    96: ("Thunderstorm, slight hail", "storm"),
    99: ("Thunderstorm, heavy hail", "storm"),
}


def describe_code(code):
    return WEATHER_CODES.get(code, ("Unknown", "cloud"))


def fetch_weather(lat, lon):
    """Pull a fresh snapshot from Open-Meteo and normalize it."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": CURRENT_FIELDS,
        "hourly": "uv_index,precipitation_probability",
        "forecast_days": 1,
        "timezone": "auto",
    }
    r = requests.get(FORECAST_URL, params=params, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    data = r.json()
    cur = data.get("current", {})

    # find the current hour's UV / rain-probability from the hourly arrays
    uv_index = None
    precip_prob = None
    try:
        hourly = data["hourly"]
        times = hourly["time"]
        current_time = cur.get("time")
        idx = times.index(current_time) if current_time in times else 0
        uv_index = hourly["uv_index"][idx]
        precip_prob = hourly["precipitation_probability"][idx]
    except (KeyError, ValueError, IndexError):
        pass

    label, icon = describe_code(cur.get("weather_code"))

    return {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "location": {"lat": lat, "lon": lon},
        "temperature": cur.get("temperature_2m"),
        "feels_like": cur.get("apparent_temperature"),
        "humidity": cur.get("relative_humidity_2m"),
        "precipitation": cur.get("precipitation"),
        "rain": cur.get("rain"),
        "precip_probability": precip_prob,
        "wind_speed": cur.get("wind_speed_10m"),
        "wind_gusts": cur.get("wind_gusts_10m"),
        "pressure": cur.get("surface_pressure"),
        "uv_index": uv_index,
        "is_day": bool(cur.get("is_day", 1)),
        "condition": label,
        "icon": icon,
        "weather_code": cur.get("weather_code"),
    }


def evaluate_alerts(snapshot, previous_flags):
    """
    Compare the snapshot against watched thresholds and only return
    alerts for conditions that were NOT already active last poll, so
    the stream doesn't spam the same alert every interval.
    Returns (alerts, new_flags).
    """
    alerts = []
    flags = {}

    code = snapshot.get("weather_code")
    wind = snapshot.get("wind_gusts") or snapshot.get("wind_speed") or 0
    temp = snapshot.get("temperature")
    uv = snapshot.get("uv_index") or 0
    precip = snapshot.get("precipitation") or 0

    flags["storm"] = code in (95, 96, 99)
    flags["high_wind"] = wind >= 40
    flags["extreme_heat"] = temp is not None and temp >= 40
    flags["extreme_cold"] = temp is not None and temp <= 0
    flags["high_uv"] = uv >= 8
    flags["raining"] = precip > 0

    messages = {
        "storm": ("severe", f"Thunderstorm activity detected — {snapshot['condition'].lower()}."),
        "high_wind": ("warning", f"High winds: gusts near {wind:.0f} km/h."),
        "extreme_heat": ("warning", f"Extreme heat: {temp:.0f}°C outside."),
        "extreme_cold": ("warning", f"Freezing conditions: {temp:.0f}°C outside."),
        "high_uv": ("info", f"High UV index ({uv:.0f}) — sun protection advised."),
        "raining": ("info", "Precipitation has started at your location."),
    }

    for key, active in flags.items():
        was_active = previous_flags.get(key, False)
        if active and not was_active:
            severity, message = messages[key]
            alerts.append({"key": key, "severity": severity, "message": message})

    return alerts, flags


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/weather")
def api_weather():
    try:
        lat = float(request.args["lat"])
        lon = float(request.args["lon"])
    except (KeyError, ValueError):
        return {"error": "lat and lon query params are required numbers"}, 400

    try:
        snapshot = fetch_weather(lat, lon)
    except requests.RequestException as exc:
        return {"error": f"upstream weather service failed: {exc}"}, 502

    alerts, _ = evaluate_alerts(snapshot, {})
    snapshot["alerts"] = alerts
    return snapshot


@app.route("/stream")
def stream():
    try:
        lat = float(request.args["lat"])
        lon = float(request.args["lon"])
    except (KeyError, ValueError):
        return {"error": "lat and lon query params are required numbers"}, 400

    def event_stream():
        previous_flags = {}
        # send an immediate snapshot so the UI isn't waiting a full interval
        while True:
            try:
                snapshot = fetch_weather(lat, lon)
                alerts, previous_flags = evaluate_alerts(snapshot, previous_flags)

                yield f"event: update\ndata: {json.dumps(snapshot)}\n\n"

                for alert in alerts:
                    yield f"event: alert\ndata: {json.dumps(alert)}\n\n"

            except requests.RequestException as exc:
                yield f"event: error\ndata: {json.dumps({'message': str(exc)})}\n\n"

            time.sleep(POLL_SECONDS)

    return Response(
        stream_with_context(event_stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


if __name__ == "__main__":
    app.run(debug=True, threaded=True, port=5000)