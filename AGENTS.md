# Project instructions

## Purpose

Build the Spotter Weather-Aware Truck Routing assessment submission. The app compares available road routes using weather along the trip and truck load, then explains its recommendation. Correctness, clarity, and a working demonstration matter; the submission deadline is four days from the project kickoff context.

## Approved architecture

- Frontend: React, JavaScript, Vite, native `fetch`, and CSS.
- Map: Leaflet with OpenStreetMap tiles.
- Backend: Django and Django REST Framework.
- Routing and geocoding: HeiGIT/OpenRouteService, `driving-hgv`, using the current HeiGIT API domain (not deprecated `api.openrouteservice.org`).
- Weather: Open-Meteo.
- No application database, persistence, authentication, or unrelated features.
- Main endpoint: `POST /api/trips/analyze/`.

Do not change this architecture or add providers, frameworks, services, or features without the user's approval. The approved API expenditure target is ₹0; respect provider terms and limits.

## Scope and security

- Do not add login, registration, payments, admin dashboards, fleet management, driver tracking, truck booking, chatbots, or unrelated analytics.
- Keep API keys server-side. Read the OpenRouteService key from the project-root `.env` as `OPENROUTESERVICE_API_KEY`; never expose it in API responses, frontend code, terminal output, documentation, commits, or reports.
- Never fabricate forecasts. Clearly mark unavailable weather and provider coverage.
- Do not commit or deploy without explicit approval.
- Do not claim unverified features work.

## Development workflow

- Before starting a development task, read `docs/project.md`, `docs/architecture.md`, and `docs/progress.md`.
- Inspect existing code and relevant configuration before editing.
- Work in small, logically grouped tasks and preserve the approved architecture.
- Keep code modular and avoid unnecessary dependencies.
- Use the existing project virtual environment for backend commands: `\.venv\Scripts\python.exe` from the project root. Do not use global Python for backend checks.
- Add or update focused tests for behavior changes; run relevant tests and Django system checks with the project `.venv`.
- Report changed files and actual verification results. Distinguish completed, pending, blocked, and verified work.
- Do not install or uninstall packages unless the user explicitly authorizes it.

## Current project status

See `docs/progress.md` for verified implementation status and next task. The current backend foundation contains request validation and a placeholder response only; external integrations and route analysis are not implemented yet.
