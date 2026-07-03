# Station — Live Weather Monitoring

A Flask app that watches the weather at your current location in real time
and pushes browser notifications when conditions change (storms, high wind,
extreme temperatures, high UV, rain starting).

## How it works

- **Location**: the browser's Geolocation API asks the user for permission,
  then sends the coordinates to the server.
- **Live data**: weather comes from [Open-Meteo](https://open-meteo.com)
  (free, no API key required).
- **Real-time updates**: the server opens a Server-Sent-Events (`/stream`)
  connection that re-polls the weather every 45 seconds and pushes updates
  straight to the page — no manual refresh needed.
- **Notifications**: when a watched condition newly trips (e.g. a
  thunderstorm starts, wind gusts pass 40 km/h, UV index hits 8+), the
  server emits an `alert` event. The browser shows it as an in-page toast,
  logs it to the station log, and — if the user granted permission — as a
  native OS notification via the `Notification` API.

## Run it locally

```bash
pip install -r requirements.txt
python app.py
```

Then open **http://localhost:5000** in a browser (Chrome/Edge/Firefox all
support Geolocation + Notifications; Safari needs HTTPS for notifications
outside localhost).

Click **"Enable location & alerts"**, grant both browser prompts, and the
dashboard starts live-updating.

## Notes / things you may want to tune

- `POLL_SECONDS` in `app.py` controls how often the server re-checks the
  weather (default 45s). Lower it for a snappier demo, raise it to be
  gentler on the upstream API.
- Alert thresholds live in `evaluate_alerts()` in `app.py` — adjust wind,
  temperature, and UV cutoffs to taste.
- The current build keeps alert state in memory per stream connection, so
  it's suited to a single-instance / demo deployment. For multi-worker
  production deployments you'd want to move that state (and consider
  WebSockets or a message broker) to something shared, e.g. Redis.
- Reverse geocoding (turning coordinates into a place name) calls a free
  public API (BigDataCloud) directly from the browser — no key needed.