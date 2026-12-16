# Project Requirements and Approved Decisions

## Assessment objective

Build a React and Django weather-aware truck-routing application. A user supplies trip details and load weight; the app analyzes three route options where available, checks weather along each route at estimated arrival times, calculates risk, recommends a route, and presents the findings on a map.

## User inputs and required results

Inputs:

- Origin and destination.
- Departure date and time (API input must include timezone or UTC offset).
- Truck load weight in pounds.
- Checkpoint interval selected from 10, 25, or 50 miles; approved default is 25 miles.

Results:

- Three route options where available.
- Actual route geometry, distance, and travel time.
- Weather checkpoints sampled along routes and their estimated arrival times.
- Weather conditions and risk levels at checkpoints.
- Route summaries and best-route recommendation.
- Route map and weather heatmap with a 0–48-hour slider (hour 0 is departure time).
- Clear indication of unavailable forecast data and provider coverage.

The final submission deliverables are a GitHub repository, a deployed application, and a 5–10-minute Loom walkthrough.

## Weather risk rules

The following non-overlapping intervals are approved for implementation.

### Wind

| Wind speed | Risk |
|---|---|
| `<25 mph` | Low |
| `25–<35 mph` | Moderate |
| `35–<45 mph` | High |
| `45–<55 mph` | Severe |
| `≥55 mph` | No Travel |

### Rain

| Rain intensity | Risk |
|---|---|
| `<0.10 in/hr` | Low |
| `0.10–<0.25 in/hr` | Moderate |
| `0.25–<0.50 in/hr` | High |
| `0.50–1.00 in/hr` | Severe |
| `>1.00 in/hr` | No Travel |

### Snow

| Snow intensity | Risk |
|---|---|
| `<0.5 in/hr` | Low |
| `0.5–<1.0 in/hr` | Moderate |
| `1.0–<2.0 in/hr` | High |
| `2.0–3.0 in/hr` | Severe |
| `>3.0 in/hr` | No Travel |

## Load-specific wind rules

- Wind `≥55 mph`: No Travel for any load.
- Wind `45–54 mph` and load weight `>30,000 lb`: No Travel.
- Wind `35–44 mph` and load weight `>40,000 lb`: Severe.
- When rules interact, use the most restrictive resulting category.

## Checkpoint weather and ETA decisions

- Place checkpoints along actual returned route geometry at the selected interval; include the endpoint and prevent double counting.
- Use route-provider segment durations for checkpoint ETA where available.
- Otherwise estimate checkpoint ETA proportionally from route distance and total route duration.
- Retrieve hourly weather for checkpoint coordinates and estimated arrival times.
- Use the nearest forecast hour or interpolate between surrounding hourly values.
- Convert all provider weather values to assessment units before applying thresholds.
- Missing forecast data is unavailable, never Low risk. Show coverage and do not fabricate values.

## Risk aggregation and estimated route metrics

- At a checkpoint with multiple weather hazards, use the highest individual hazard risk.
- Apply the PDF load-specific wind rules; the most restrictive result wins.
- Estimate Severe and High miles by assigning each checkpoint risk to the road segment from that checkpoint to the next. Include the route endpoint and prevent double counting.
- These are **estimated risk miles** derived from checkpoint samples, not direct measurement of every road point.
- Calculate distance-weighted average risk with scores: Low=0, Moderate=1, High=2, Severe=3, No Travel=4.

## Route recommendation

Preserve this exact lexicographic priority; do not convert it into a weighted score:

1. Fewest Severe miles.
2. Fewest High miles.
3. Lowest average risk.
4. Shortest travel time.

Disqualify routes containing No Travel segments from normal recommendation. If all three routes are affected, report that no safe route is available. Prefer fully assessed routes when weather data is missing. If no route can be fully assessed, state that a reliable recommendation cannot be made.

## Approved architecture and providers

- React + JavaScript + Vite, native `fetch`, CSS.
- Django + Django REST Framework; modular routing, weather, risk, and recommendation responsibilities.
- Leaflet + OpenStreetMap with attribution.
- HeiGIT/OpenRouteService for geocoding and `driving-hgv` routing, using its current HeiGIT API domain, not deprecated `api.openrouteservice.org`.
- Open-Meteo for hourly weather.
- Target API expenditure ₹0; honor service terms and limits.
- OpenRouteService hosted alternative-route distance restriction is 100 km. Three alternatives are not guaranteed at all distances. Self-hosted open-source routing is a possible fallback only if needed and approved.
- API endpoint: `POST /api/trips/analyze/`.
- Root `.env` variable: `OPENROUTESERVICE_API_KEY`; never expose or print the value.

## Scope restrictions

Do not add database persistence, authentication, login/registration, payments, admin dashboards, fleet management, driver tracking, truck booking, chatbots, unrelated analytics, unnecessary paid services, or unapproved dependencies. Do not fabricate forecasts or claim unsupported API behavior. Do not change architecture without approval.

## Assessment evaluation weights

- 40% Routes, weather, risk, and recommendation logic.
- 40% UI, map and heatmap smoothness and performance.
- 15% Code quality.
- 5% Documentation and walkthrough.
