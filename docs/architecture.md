# Approved Architecture

## Principles and stack

This architecture is approved for the Spotter assessment. Do not change it without the user's approval. Keep the implementation focused on assessment requirements, correctness, clarity, and a reliable demo. Avoid unnecessary paid services and dependencies; target API expenditure is ₹0 while respecting provider limits and terms.

### Frontend

- React + JavaScript + Vite.
- Leaflet with OpenStreetMap tiles for the map.
- Native browser `fetch` for backend communication and CSS for styling.

### Backend

- Django + Django REST Framework.
- Modular responsibilities for trip/routing, weather retrieval, and risk/recommendation logic.
- No application database, persistence, or authentication.

### External services

- HeiGIT/OpenRouteService for geocoding and HGV routing, using profile `driving-hgv`.
- Use the current HeiGIT API domain. Do not use deprecated `api.openrouteservice.org`.
- Open-Meteo for hourly weather forecasts.
- Leaflet/OpenStreetMap for map display and route/checkpoint overlays, with provider attribution.

## System architecture and data flow

1. The React client collects origin, destination, timezone-aware departure date/time, load weight in pounds, and checkpoint interval.
2. It sends JSON with `POST /api/trips/analyze/` to Django REST Framework.
3. Django validates the request, resolves locations and requests available routes from OpenRouteService, then samples checkpoints along actual route geometry.
4. The backend estimates checkpoint ETAs from routing segment durations where available, otherwise proportionally to distance and route duration.
5. The backend requests hourly Open-Meteo weather for checkpoint locations and arrival times, converts provider values into assessment units, and records coverage gaps.
6. Risk logic applies the approved thresholds and load rules. Recommendation logic calculates route metrics and compares eligible routes by the required lexicographic priority.
7. Django returns structured JSON. React renders route options, summaries, checkpoint details, and map/heatmap layers.

No provider response may be fabricated. Missing forecast data remains explicitly unavailable and is handled according to the approved rules in `project.md`.

## API contract

`POST /api/trips/analyze/`

Current request fields:

- `origin`: non-empty location string.
- `destination`: non-empty location string.
- `departure_datetime`: ISO 8601 date-time including an explicit timezone or UTC offset.
- `load_weight_lb`: positive decimal weight in pounds.
- `checkpoint_interval_miles`: one of `10`, `25`, or `50` (defaults to `25`).

The endpoint validates trip input, then performs geocoding, HGV route retrieval, checkpoint/ETA generation, forecast retrieval, risk calculation, and recommendation. It returns `status`, `message`, normalized `trip` data, analyzed `routes`, a structured `recommendation`, and `forecast_coverage`. Provider routing failures return a sanitized gateway error; weather failures preserve routes and mark checkpoint weather unavailable. Partial forecasts remain explicit and prevent unsafe recommendation.

## Environment variables and secrets

- The backend loads `.env` from the project root using a path derived from `backend/config/settings.py` (`BASE_DIR.parent`).
- OpenRouteService key setting is `OPENROUTESERVICE_API_KEY`.
- Keep `.env` local and out of source control. Never put keys in React code, returned JSON, logs, documentation, or screenshots.
- Do not print or copy the actual key while inspecting or documenting setup.

## Provider responsibilities, limits, and failures

### OpenRouteService

Responsible for address geocoding and road routes using `driving-hgv`. Request alternative routes where supported. Its hosted alternative-route service has a 100 km distance restriction: do not promise three alternatives for every trip distance or unlimited free routing. If longer-trip support becomes necessary, a self-hosted open-source routing engine is a possible fallback requiring approval.

Handle API errors, unsupported trips, unavailable alternatives, and distance restrictions clearly. Keep credentials server-side.

The Task 2 backend client currently uses HeiGIT Pelias `/search` for forward geocoding and the HeiGIT `/directions/driving-hgv/geojson` endpoint for HGV routes. It returns GeoJSON geometry, miles, duration seconds, and provider segment data. Alternative requests are suppressed when the straight-line origin/destination distance exceeds 100 km, and retried as a single-route request after an HTTP 400 from an alternative request. The service reports however many routes are actually returned, up to three. A live smoke check has returned successful geocoding results and three HGV routes; this confirms the tested calls worked, not universal provider availability or route coverage.

### Open-Meteo

Responsible for hourly weather forecasts at checkpoint coordinates and estimated arrival times. Convert returned values to assessment units before risk calculations. Respect forecast coverage and service terms. Mark forecasts outside coverage as unavailable; never treat missing data as Low risk or invent values.

The backend weather client requests `wind_speed_10m`, `rain`, and `snowfall` in multi-coordinate batches (up to 50 checkpoints per request), asks for wind in mph and precipitation in inches, and uses GMT forecast timestamps. It matches checkpoint ETAs to the nearest hourly forecast without interpolation. It reads the response's `hourly_units`, converts supported units when needed, and returns missing/out-of-coverage values explicitly as `None` with an availability status. Open-Meteo documents hourly rain as the preceding-hour sum in mm/inch and snowfall as the preceding-hour sum in cm/inch; the hourly interval makes these precipitation amounts usable as inches per hour for the assessment thresholds. The trip endpoint invokes the weather client across all route checkpoints in a batched workflow.

### Leaflet and OpenStreetMap

Responsible for displaying actual route geometry, checkpoints, risk and weather information. Display required attribution and respect tile usage policies.

## Checkpoint, risk, and recommendation responsibilities

- Sample checkpoints at the user-selected interval (10, 25, or 50 miles; default 25) along returned road geometry, including the route endpoint without double counting.
- Use routing segment durations for checkpoint ETAs when available; otherwise estimate proportionally from route distance and total duration.
- Use the nearest forecast hour or interpolate between surrounding hourly values.
- Combine simultaneous weather hazards at a checkpoint using the highest individual risk. Apply load-specific wind rules and retain the most restrictive resulting category.
- Assign each checkpoint's risk to the road segment from that checkpoint to the next when estimating Severe and High miles. Label these as estimated risk miles, not directly measured conditions for every point on the segment.
- Compute distance-weighted average risk with Low=0, Moderate=1, High=2, Severe=3, No Travel=4.
- Compare eligible routes lexicographically: fewest Severe miles, fewest High miles, lowest average risk, then shortest travel time.
- Disqualify routes containing No Travel segments from the normal recommendation. If all routes are affected, report that no safe route is available.
- Never treat missing forecasts as Low. Prefer fully assessed routes; if none can be fully assessed, say that a reliable recommendation cannot be made.

The heatmap slider covers hours 0–48 from departure time.

## Project directory structure

Existing files observed at documentation creation time:

```text
.
├── AGENTS.md                         # created by this task
├── docs/                             # created by this task
│   ├── architecture.md               # created by this task
│   ├── project.md                    # created by this task
│   └── progress.md                   # created by this task
├── backend/
│   ├── manage.py
│   ├── config/
│   │   ├── settings.py
│   │   └── urls.py
│   └── routing/
│       ├── apps.py
│       ├── serializers.py
│       ├── tests.py
│       ├── urls.py
│       └── views.py
├── frontend/
│   ├── package.json
│   ├── vite.config.js
│   └── src/                           # Vite starter application files
├── .venv/                             # existing backend environment
└── fs-assessment-spotter.pdf
```

Planned, not yet observed/implemented: modular route provider/client and geocoding service, checkpoint and ETA services, weather client/service, risk engine, recommendation service, production frontend components for trip form/map/heatmap, and deployment configuration. Add files only as tasks require them; this listing does not authorize implementation.
