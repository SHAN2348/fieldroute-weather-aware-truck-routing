import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import { GeoJSON, MapContainer, Marker, Polyline, Popup, TileLayer, useMap } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import './App.css'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '')

const initialForm = {
  origin: '',
  destination: '',
  departure: '',
  loadWeight: '',
  checkpointInterval: '25',
}

function getErrorMessage(body, status) {
  if (typeof body?.message === 'string') return body.message
  if (typeof body?.detail === 'string') return body.detail
  if (body && typeof body === 'object') {
    const firstError = Object.entries(body).find(([, value]) => Array.isArray(value) && value.length)
    if (firstError) return `${firstError[0].replaceAll('_', ' ')}: ${firstError[1][0]}`
  }
  return `Trip analysis could not be completed (HTTP ${status}). Please try again.`
}

const RISK_MILE_FIELDS = [
  { label: 'Low', key: 'low_miles' },
  { label: 'Moderate', key: 'moderate_miles' },
  { label: 'High', key: 'high_miles' },
  { label: 'Severe', key: 'severe_miles' },
  { label: 'No Travel', key: 'no_travel_miles' },
]

const originIcon = L.divIcon({ className: 'map-marker map-marker-origin', html: '<span>O</span>', iconSize: [28, 28], iconAnchor: [14, 14] })
const destinationIcon = L.divIcon({ className: 'map-marker map-marker-destination', html: '<span>D</span>', iconSize: [28, 28], iconAnchor: [14, 14] })

const WEATHER_METRICS = {
  wind: { label: 'Wind', key: 'wind_speed_mph', unit: 'mph' },
  rain: { label: 'Rain', key: 'rain_in_per_hour', unit: 'in/hr' },
  snowfall: { label: 'Snowfall', key: 'snowfall_in_per_hour', unit: 'in/hr' },
}

const WEATHER_LEVELS = [
  { key: 'low', label: 'Low' },
  { key: 'moderate', label: 'Moderate' },
  { key: 'high', label: 'High' },
  { key: 'severe', label: 'Severe' },
  { key: 'no-travel', label: 'No Travel' },
  { key: 'unavailable', label: 'Unavailable' },
]

const WEATHER_THRESHOLDS = {
  wind: ['<25 mph', '25–<35 mph', '35–<45 mph', '45–<55 mph', '≥55 mph'],
  rain: ['<0.10 in/hr', '0.10–<0.25 in/hr', '0.25–<0.50 in/hr', '0.50–1.00 in/hr', '>1.00 in/hr'],
  snowfall: ['<0.5 in/hr', '0.5–<1.0 in/hr', '1.0–<2.0 in/hr', '2.0–3.0 in/hr', '>3.0 in/hr'],
}

const EARTH_RADIUS_MILES = 3958.7613
const WEATHER_SEGMENT_COLORS = {
  low: '#667a60',
  moderate: '#b59a48',
  high: '#d38635',
  severe: '#c35b31',
  'no-travel': '#762f2a',
  unavailable: '#77766e',
}

function findHourlyForecast(checkpoint, hourOffset) {
  if (!Array.isArray(checkpoint?.hourly_forecast)) return null
  return checkpoint.hourly_forecast.find((sample) => sample?.hour_offset === hourOffset) || null
}

function classifyWeatherValue(metricKey, value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 'unavailable'
  if (metricKey === 'wind') {
    if (value < 25) return 'low'
    if (value < 35) return 'moderate'
    if (value < 45) return 'high'
    if (value < 55) return 'severe'
    return 'no-travel'
  }
  if (metricKey === 'rain') {
    if (value < 0.10) return 'low'
    if (value < 0.25) return 'moderate'
    if (value < 0.50) return 'high'
    if (value <= 1.00) return 'severe'
    return 'no-travel'
  }
  if (metricKey === 'snowfall') {
    if (value < 0.5) return 'low'
    if (value < 1.0) return 'moderate'
    if (value < 2.0) return 'high'
    if (value <= 3.0) return 'severe'
    return 'no-travel'
  }
  return 'unavailable'
}

function checkpointWeatherAtHour(checkpoint, hourOffset, metricKey) {
  const sample = findHourlyForecast(checkpoint, hourOffset)
  const value = sample?.weather?.[WEATHER_METRICS[metricKey]?.key]
  const sampleHasWeather = sample?.status === 'available' || sample?.status === 'partial'
  const level = sampleHasWeather ? classifyWeatherValue(metricKey, value) : 'unavailable'
  return { sample, value: level === 'unavailable' ? null : value, level }
}

function formatMetricValue(value, metric) {
  return typeof value === 'number' && Number.isFinite(value)
    ? `${value.toLocaleString(undefined, { maximumFractionDigits: 2 })} ${metric.unit}`
    : 'Unavailable'
}

function formatForecastTimestamp(value) {
  return typeof value === 'string' && !Number.isNaN(Date.parse(value)) ? value : 'Unavailable'
}

function checkpointRiskLabel(checkpoint) {
  const risk = checkpoint?.risk
  const riskLabel = risk?.overall
  return risk?.status === 'available'
    && ['Low', 'Moderate', 'High', 'Severe', 'No Travel'].includes(riskLabel)
    ? riskLabel
    : 'Unavailable'
}

function checkpointWeatherIcon(level) {
  const label = WEATHER_LEVELS.find((item) => item.key === level)?.label || 'Unavailable'
  const markerText = level === 'unavailable' ? '?' : ''
  return L.divIcon({
    className: 'weather-checkpoint-icon',
    html: `<span class="weather-checkpoint-dot weather-checkpoint-dot-${level}" aria-label="${label}">${markerText}</span>`,
    iconSize: [20, 20],
    iconAnchor: [10, 10],
  })
}

function formatMiles(value) {
  const miles = Number(value)
  return value === null || value === undefined || !Number.isFinite(miles)
    ? '—'
    : `${miles.toLocaleString(undefined, { maximumFractionDigits: 1 })} mi`
}

function formatDuration(seconds) {
  const duration = Number(seconds)
  if (seconds === null || seconds === undefined || !Number.isFinite(duration) || duration < 0) return '—'
  const minutes = Math.round(duration / 60)
  const hours = Math.floor(minutes / 60)
  const remainder = minutes % 60
  return hours ? `${hours} hr ${remainder} min` : `${remainder} min`
}

function highestAssessedRisk(metrics) {
  const assessedMiles = Number(metrics?.assessed_miles)
  if (!Number.isFinite(assessedMiles) || assessedMiles <= 0) return 'Unavailable'
  return [...RISK_MILE_FIELDS].reverse().find(({ key }) => Number(metrics[key]) > 0)?.label || 'Unavailable'
}

function checkpointCoverage(checkpoints) {
  return checkpoints.reduce((counts, checkpoint) => {
    const status = checkpoint.weather_status || checkpoint.status
    if (status === 'available') counts.available += 1
    else if (status === 'partial') counts.partial += 1
    else counts.unavailable += 1
    return counts
  }, { available: 0, partial: 0, unavailable: 0 })
}

function validLineString(geometry) {
  return geometry?.type === 'LineString'
    && Array.isArray(geometry.coordinates)
    && geometry.coordinates.length >= 2
    && geometry.coordinates.every((coordinate) => Array.isArray(coordinate)
      && coordinate.length >= 2
      && Number.isFinite(coordinate[0])
      && Number.isFinite(coordinate[1])
      && coordinate[0] >= -180 && coordinate[0] <= 180
      && coordinate[1] >= -90 && coordinate[1] <= 90)
}

function checkpointPosition(checkpoint) {
  const latitude = checkpoint?.latitude
  const longitude = checkpoint?.longitude
  if (typeof latitude !== 'number' || typeof longitude !== 'number'
    || !Number.isFinite(latitude) || !Number.isFinite(longitude)
    || latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) return null
  return [latitude, longitude]
}

function routeDistanceMiles(first, second) {
  const radians = Math.PI / 180
  const [longitude1, latitude1] = first.map((value) => value * radians)
  const [longitude2, latitude2] = second.map((value) => value * radians)
  const latitudeDelta = latitude2 - latitude1
  const longitudeDelta = longitude2 - longitude1
  const haversine = Math.sin(latitudeDelta / 2) ** 2
    + Math.cos(latitude1) * Math.cos(latitude2) * Math.sin(longitudeDelta / 2) ** 2
  return 2 * EARTH_RADIUS_MILES * Math.asin(Math.min(1, Math.sqrt(haversine)))
}

function interpolateRouteCoordinate(start, end, fraction) {
  if (fraction <= 0) return start
  if (fraction >= 1) return end

  const radians = Math.PI / 180
  const [longitude1, latitude1] = start.map((value) => value * radians)
  const [longitude2, latitude2] = end.map((value) => value * radians)
  const angle = routeDistanceMiles(start, end) / EARTH_RADIUS_MILES
  if (angle < 1e-12) return start

  const sinAngle = Math.sin(angle)
  const startWeight = Math.sin((1 - fraction) * angle) / sinAngle
  const endWeight = Math.sin(fraction * angle) / sinAngle
  const x = startWeight * Math.cos(latitude1) * Math.cos(longitude1)
    + endWeight * Math.cos(latitude2) * Math.cos(longitude2)
  const y = startWeight * Math.cos(latitude1) * Math.sin(longitude1)
    + endWeight * Math.cos(latitude2) * Math.sin(longitude2)
  const z = startWeight * Math.sin(latitude1) + endWeight * Math.sin(latitude2)
  return [
    Math.atan2(y, x) / radians,
    Math.atan2(z, Math.sqrt(x * x + y * y)) / radians,
  ]
}

function routeCumulativeMiles(coordinates) {
  const cumulative = [0]
  for (let index = 1; index < coordinates.length; index += 1) {
    cumulative.push(cumulative[index - 1] + routeDistanceMiles(coordinates[index - 1], coordinates[index]))
  }
  return cumulative
}

function routeCoordinateAtDistance(coordinates, cumulativeMiles, distanceMiles) {
  if (distanceMiles <= 0) return coordinates[0]
  if (distanceMiles >= cumulativeMiles[cumulativeMiles.length - 1]) return coordinates[coordinates.length - 1]
  for (let index = 0; index < coordinates.length - 1; index += 1) {
    const startDistance = cumulativeMiles[index]
    const endDistance = cumulativeMiles[index + 1]
    if (distanceMiles <= endDistance && endDistance > startDistance) {
      return interpolateRouteCoordinate(
        coordinates[index],
        coordinates[index + 1],
        (distanceMiles - startDistance) / (endDistance - startDistance),
      )
    }
  }
  return coordinates[coordinates.length - 1]
}

function checkpointRouteSegments(route, checkpoints, hourOffset, metricKey) {
  if (!validLineString(route?.geometry) || checkpoints.length < 2) return []

  const coordinates = route.geometry.coordinates
  const cumulativeMiles = routeCumulativeMiles(coordinates)
  const totalMiles = cumulativeMiles[cumulativeMiles.length - 1]
  if (!Number.isFinite(totalMiles) || totalMiles <= 0) return []

  const samples = checkpoints.map((checkpoint) => ({
    checkpoint,
    distanceMiles: checkpoint?.distance_from_origin_miles,
    reading: checkpointWeatherAtHour(checkpoint, hourOffset, metricKey),
  }))
  if (samples.some(({ distanceMiles }, index) => (
    typeof distanceMiles !== 'number'
    || !Number.isFinite(distanceMiles)
    || distanceMiles < 0
    || distanceMiles > totalMiles + 0.01
    || (index > 0 && distanceMiles <= samples[index - 1].distanceMiles)
  ))) return []

  return samples.slice(0, -1).flatMap((upstream, index) => {
    const downstream = samples[index + 1]
    if (downstream.distanceMiles <= upstream.distanceMiles) return []

    const startDistance = Math.min(upstream.distanceMiles, totalMiles)
    const endDistance = Math.min(downstream.distanceMiles, totalMiles)
    const startCoordinate = routeCoordinateAtDistance(coordinates, cumulativeMiles, startDistance)
    const endCoordinate = routeCoordinateAtDistance(coordinates, cumulativeMiles, endDistance)
    const interiorCoordinates = coordinates.filter((_, coordinateIndex) => (
      cumulativeMiles[coordinateIndex] > startDistance + 1e-7
      && cumulativeMiles[coordinateIndex] < endDistance - 1e-7
    ))
    const upstreamPosition = checkpointPosition(upstream.checkpoint)
    const downstreamPosition = checkpointPosition(downstream.checkpoint)
    const lineCoordinates = [
      upstreamPosition ? [upstreamPosition[1], upstreamPosition[0]] : startCoordinate,
      ...interiorCoordinates,
      downstreamPosition ? [downstreamPosition[1], downstreamPosition[0]] : endCoordinate,
    ].filter((coordinate, coordinateIndex, allCoordinates) => (
      coordinateIndex === 0
      || coordinate[0] !== allCoordinates[coordinateIndex - 1][0]
      || coordinate[1] !== allCoordinates[coordinateIndex - 1][1]
    ))

    if (lineCoordinates.length < 2) return []
    return [{
      key: `${route.id || 'route'}-weather-segment-${index + 1}`,
      positions: lineCoordinates.map(([longitude, latitude]) => [latitude, longitude]),
      level: upstream.reading.level,
    }]
  })
}

function RouteMapViewport({ routes, selectedRoute }) {
  const map = useMap()

  useEffect(() => {
    const selectedGeometry = validLineString(selectedRoute?.geometry)
      ? selectedRoute.geometry.coordinates.map(([longitude, latitude]) => [latitude, longitude])
      : []
    const selectedCheckpoints = (Array.isArray(selectedRoute?.checkpoints) ? selectedRoute.checkpoints : [])
      .map(checkpointPosition)
      .filter(Boolean)
    const fallbackGeometry = routes.find((route) => validLineString(route.geometry))
    const boundsPoints = selectedGeometry.length
      ? selectedGeometry
      : selectedCheckpoints.length
        ? selectedCheckpoints
        : (fallbackGeometry?.geometry.coordinates || []).map(([longitude, latitude]) => [latitude, longitude])

    if (!boundsPoints.length) return
    if (boundsPoints.length === 1) map.setView(boundsPoints[0], 11)
    else map.fitBounds(L.latLngBounds(boundsPoints).pad(0.12), { maxZoom: 13 })
  }, [map, routes, selectedRoute])

  return null
}

function ForecastControls({ selectedHour, selectedMetric, requestedTime, onSelectHour, onSelectMetric }) {
  const thresholds = WEATHER_THRESHOLDS[selectedMetric]

  return (
    <div className="heatmap-controls">
      <div className="forecast-hour-control">
        <div className="forecast-control-heading">
          <label htmlFor="forecast-hour-slider">Forecast hour</label>
          <strong>H+{selectedHour} <span>/ 48</span></strong>
        </div>
        <input
          id="forecast-hour-slider"
          type="range"
          min="0"
          max="48"
          step="1"
          value={selectedHour}
          onChange={(event) => onSelectHour(Number(event.target.value))}
          aria-valuetext={`Hour ${selectedHour} from departure; ${requestedTime ? formatForecastTimestamp(requestedTime) : 'requested time unavailable'}`}
        />
        <div className="forecast-hour-meta">
          <span>DEPARTURE</span>
          <time>{requestedTime ? formatForecastTimestamp(requestedTime) : 'Requested time unavailable'}</time>
          <span>+48 HOURS</span>
        </div>
      </div>
      <div className="weather-metric-control">
        <label htmlFor="weather-metric-select">Show condition</label>
        <select id="weather-metric-select" value={selectedMetric} onChange={(event) => onSelectMetric(event.target.value)}>
          <option value="wind">Wind · mph</option>
          <option value="rain">Rain · in/hr</option>
          <option value="snowfall">Snowfall · in/hr</option>
        </select>
      </div>
    </div>
  )
}

function CheckpointWeatherDetails({ checkpoints, selectedHour, selectedMetric }) {
  const metric = WEATHER_METRICS[selectedMetric]

  return (
    <details className="checkpoint-weather-details">
      <summary>Checkpoint readings <span>{checkpoints.length} samples · H+{selectedHour}</span></summary>
      {checkpoints.length ? (
        <div className="checkpoint-weather-table-wrap">
          <table className="checkpoint-weather-table">
            <thead><tr><th>Distance</th><th>Estimated arrival</th><th>Arrival risk</th><th>{metric.label}</th><th>Heatmap level</th><th>Requested time</th><th>Provider time</th><th>Availability</th></tr></thead>
            <tbody>
              {checkpoints.map((checkpoint, index) => {
                const reading = checkpointWeatherAtHour(checkpoint, selectedHour, selectedMetric)
                const sample = reading.sample
                const level = WEATHER_LEVELS.find((item) => item.key === reading.level)?.label || 'Unavailable'
                const arrivalRisk = checkpointRiskLabel(checkpoint)
                return (
                  <tr key={checkpoint.checkpoint_id || checkpoint.sequence || index}>
                    <td>{formatMiles(checkpoint.distance_from_origin_miles)}</td>
                    <td>{formatForecastTimestamp(checkpoint.estimated_arrival_time)}</td>
                    <td><span className={`weather-level-pill weather-level-${arrivalRisk.toLowerCase().replaceAll(' ', '-')}`}>{arrivalRisk}</span></td>
                    <td>{formatMetricValue(reading.value, metric)}</td>
                    <td><span className={`weather-level-pill weather-level-${reading.level}`}>{level}</span></td>
                    <td>{formatForecastTimestamp(sample?.requested_time)}</td>
                    <td>{formatForecastTimestamp(sample?.forecast_time)}</td>
                    <td>{sample?.status || 'unavailable'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : <p className="checkpoint-table-empty">No checkpoint readings were returned for this route.</p>}
    </details>
  )
}

function WeatherLegend({ selectedMetric }) {
  const thresholds = WEATHER_THRESHOLDS[selectedMetric]

  return (
    <div className="weather-legend" aria-label={`${WEATHER_METRICS[selectedMetric].label} intensity legend`}>
      {WEATHER_LEVELS.map((level, index) => (
        <span key={level.key} className="weather-legend-item">
          <i className={`weather-legend-swatch weather-checkpoint-dot-${level.key}`} aria-hidden="true" />
          <b>{level.label}</b>
          <small>{index < thresholds.length ? thresholds[index] : 'No usable sample'}</small>
        </span>
      ))}
    </div>
  )
}

function RouteMap({ routes, selectedRoute, selectedIndex, trip, onSelectRoute, selectedHour, selectedMetric, onSelectHour, onSelectMetric }) {
  const selectedGeometryValid = validLineString(selectedRoute?.geometry)
  const selectedCheckpoints = Array.isArray(selectedRoute?.checkpoints) ? selectedRoute.checkpoints : []
  const checkpointMarkers = selectedCheckpoints
    .map((checkpoint) => ({
      checkpoint,
      position: checkpointPosition(checkpoint),
      reading: checkpointWeatherAtHour(checkpoint, selectedHour, selectedMetric),
    }))
    .filter(({ position }) => position)
  const selectedWeatherSegments = selectedGeometryValid
    ? checkpointRouteSegments(selectedRoute, selectedCheckpoints, selectedHour, selectedMetric)
    : []
  const otherValidGeometry = routes.some((route) => route.id !== selectedRoute?.id && validLineString(route.geometry))
  const anyValidGeometry = routes.some((route) => validLineString(route.geometry))
  const hasMapCoordinates = anyValidGeometry || checkpointMarkers.length > 0
  const selectedCoordinates = selectedGeometryValid
    ? selectedRoute.geometry.coordinates
    : checkpointMarkers.map(({ position }) => [position[1], position[0]])
  const visualRoutes = [
    ...routes.filter((route) => route.id !== selectedRoute?.id),
    ...routes.filter((route) => route.id === selectedRoute?.id),
  ]
  const fallbackRoute = routes.find((route) => validLineString(route.geometry))
  const initialCoordinate = selectedCoordinates[0] || fallbackRoute?.geometry.coordinates[0]
  const initialCenter = initialCoordinate ? [initialCoordinate[1], initialCoordinate[0]] : null
  const selectedRisk = highestAssessedRisk(selectedRoute?.risk_metrics)
  const selectedForecastSample = selectedCheckpoints
    .map((checkpoint) => findHourlyForecast(checkpoint, selectedHour))
    .find((sample) => sample?.requested_time)
  const requestedTime = selectedForecastSample?.requested_time

  const routeHeading = (
    <div className="route-map-heading">
      <div>
        <p className="section-index">03 <span>/</span> ROAD VIEW</p>
        <h3 id="route-map-title">Route map &amp; checkpoint weather</h3>
      </div>
      <div className="selected-route-detail" aria-live="polite">
        <span>SHOWING ROUTE {selectedIndex + 1}</span>
        <strong>{formatMiles(selectedRoute.distance_miles)} <i>/</i> {formatDuration(selectedRoute.duration_seconds)}</strong>
        <small>{selectedRisk === 'Unavailable' ? 'Risk assessment unavailable' : `${selectedRisk} estimated risk`}</small>
      </div>
    </div>
  )

  if (!hasMapCoordinates || !initialCenter) {
    return (
      <section className="route-map-section" aria-labelledby="route-map-title">
        {routeHeading}
        <ForecastControls selectedHour={selectedHour} selectedMetric={selectedMetric} requestedTime={requestedTime} onSelectHour={onSelectHour} onSelectMetric={onSelectMetric} />
        <p className="map-unavailable">Map unavailable: the API returned no valid route geometry or checkpoint coordinates to display.</p>
        <CheckpointWeatherDetails checkpoints={selectedCheckpoints} selectedHour={selectedHour} selectedMetric={selectedMetric} />
      </section>
    )
  }

  return (
    <section className="route-map-section" aria-labelledby="route-map-title">
      {routeHeading}
      <ForecastControls selectedHour={selectedHour} selectedMetric={selectedMetric} requestedTime={requestedTime} onSelectHour={onSelectHour} onSelectMetric={onSelectMetric} />
      <p className="heatmap-method-note">Checkpoint-sampled weather: each colored route segment uses the selected metric and forecast-hour sample from its upstream checkpoint. The color represents that sample only; conditions between checkpoints are not continuously measured or interpolated.</p>
      {!selectedGeometryValid && (
        <p className="map-geometry-note" role="status">
          The selected route has no valid LineString geometry. Available checkpoint positions are shown where possible{otherValidGeometry ? '; other valid routes remain selectable on the map.' : '.'}
        </p>
      )}
      <div className="route-map-frame">
        <MapContainer center={initialCenter} zoom={7} scrollWheelZoom className="route-map">
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <RouteMapViewport routes={routes} selectedRoute={selectedRoute} />
          {visualRoutes
            .filter((route) => route.id !== selectedRoute.id && validLineString(route.geometry))
            .map((route, index) => (
              <GeoJSON
                key={route.id || `other-map-route-${index + 1}`}
                data={route.geometry}
                style={() => ({ color: '#58615a', weight: 3, opacity: 0.62, dashArray: '7 8' })}
                eventHandlers={{ click: () => onSelectRoute(route.id) }}
              />
            ))}
          {selectedGeometryValid && selectedWeatherSegments.length > 0
            ? selectedWeatherSegments.map((segment) => (
              <Polyline
                key={segment.key}
                positions={segment.positions}
                pathOptions={{
                  color: WEATHER_SEGMENT_COLORS[segment.level] || WEATHER_SEGMENT_COLORS.unavailable,
                  weight: 6,
                  opacity: 0.96,
                  lineCap: 'round',
                  lineJoin: 'round',
                  ...(segment.level === 'unavailable' ? { dashArray: '4 7' } : {}),
                }}
                eventHandlers={{ click: () => onSelectRoute(selectedRoute.id) }}
              />
            ))
            : selectedGeometryValid && (
              <GeoJSON
                key={selectedRoute.id || 'selected-map-route'}
                data={selectedRoute.geometry}
                style={() => ({ color: '#b34e2b', weight: 6, opacity: 0.95 })}
                eventHandlers={{ click: () => onSelectRoute(selectedRoute.id) }}
              />
            )}
          {checkpointMarkers.map(({ checkpoint, position, reading }, markerIndex) => {
            const metric = WEATHER_METRICS[selectedMetric]
            const sample = reading.sample
            const levelLabel = WEATHER_LEVELS.find((item) => item.key === reading.level)?.label || 'Unavailable'
            const arrivalRisk = checkpointRiskLabel(checkpoint)
            return (
            <Marker key={checkpoint.checkpoint_id || checkpoint.sequence || markerIndex} position={position} icon={checkpointWeatherIcon(reading.level)}>
              <Popup>
                <div className="weather-popup">
                  <p className="weather-popup-kicker">CHECKPOINT {checkpoint.sequence ?? markerIndex + 1}</p>
                  <strong>{formatMiles(checkpoint.distance_from_origin_miles)} from origin</strong>
                  <dl>
                    <div><dt>{metric.label}</dt><dd>{formatMetricValue(reading.value, metric)}</dd></div>
                    <div><dt>Heatmap level</dt><dd>{levelLabel}</dd></div>
                    <div><dt>Estimated arrival</dt><dd>{formatForecastTimestamp(checkpoint.estimated_arrival_time)}</dd></div>
                    <div><dt>Arrival risk</dt><dd>{arrivalRisk}</dd></div>
                    <div><dt>Requested</dt><dd>{formatForecastTimestamp(sample?.requested_time)}</dd></div>
                    <div><dt>Provider forecast</dt><dd>{formatForecastTimestamp(sample?.forecast_time)}</dd></div>
                    <div><dt>Availability</dt><dd>{sample?.status || 'unavailable'}</dd></div>
                  </dl>
                </div>
              </Popup>
            </Marker>
            )
          })}
          {selectedCoordinates.length > 0 && (
            <>
              <Marker position={[selectedCoordinates[0][1], selectedCoordinates[0][0]]} icon={originIcon}>
                <Popup>Origin · {trip?.origin || 'Trip start'}</Popup>
              </Marker>
              <Marker position={[selectedCoordinates[selectedCoordinates.length - 1][1], selectedCoordinates[selectedCoordinates.length - 1][0]]} icon={destinationIcon}>
                <Popup>Destination · {trip?.destination || 'Trip end'}</Popup>
              </Marker>
            </>
          )}
        </MapContainer>
      </div>
      <div className="map-legend" aria-label="Map legend">
        <span><i className="legend-route-weather" /> Selected route / sampled weather</span>
        <span><i className="legend-route-other" /> Other routes</span>
        <span><i className="legend-origin" /> Origin</span>
        <span><i className="legend-destination" /> Destination</span>
        <span><i className="legend-checkpoint" /> Weather checkpoint</span>
      </div>
      <WeatherLegend selectedMetric={selectedMetric} />
      <CheckpointWeatherDetails checkpoints={selectedCheckpoints} selectedHour={selectedHour} selectedMetric={selectedMetric} />
    </section>
  )
}

function RouteCard({ route, index, isRecommended, isSelected, onSelect }) {
  const metrics = route.risk_metrics || {}
  const checkpoints = Array.isArray(route.checkpoints) ? route.checkpoints : []
  const weatherCounts = checkpointCoverage(checkpoints)
  const assessmentStatus = metrics.assessment_status || 'unknown'
  const overallRisk = highestAssessedRisk(metrics)
  const riskDescription = assessmentStatus === 'fully_assessed'
    ? 'Overall estimated risk'
    : Number(metrics.assessed_miles) > 0
      ? 'Highest risk on assessed segments'
      : 'No assessed segments'

  return (
    <article className={`route-card${isRecommended ? ' route-card-recommended' : ''}${isSelected ? ' route-card-selected' : ''}`}>
      <header className="route-card-heading">
        <div>
          <p className="route-card-index">OPTION / {String(index + 1).padStart(2, '0')}</p>
          <h3>{route.name || route.label || `Route ${index + 1}`}</h3>
        </div>
        <div className="route-card-actions">
          {isRecommended && <span className="route-badge route-badge-recommended">RECOMMENDED</span>}
          <button type="button" className="route-select-button" aria-pressed={isSelected} onClick={onSelect}>
            {isSelected ? 'ON MAP' : 'SHOW ON MAP'}
          </button>
        </div>
      </header>

      <div className="route-primary-metrics">
        <div><span>DISTANCE</span><strong>{formatMiles(route.distance_miles)}</strong></div>
        <div><span>EST. TRAVEL TIME</span><strong>{formatDuration(route.duration_seconds)}</strong></div>
        <div className="route-overall-risk">
          <span>{riskDescription}</span>
          <strong>{overallRisk}</strong>
        </div>
      </div>

      <div className="route-risk-block">
        <div className="route-subheading">
          <h4>Estimated risk miles</h4>
          <span>ASSESSMENT / {assessmentStatus.replaceAll('_', ' ').toUpperCase()}</span>
        </div>
        <dl className="risk-mile-list">
          {RISK_MILE_FIELDS.map(({ label, key }) => (
            <div key={key}>
              <dt>{label}</dt>
              <dd>{formatMiles(metrics[key])}</dd>
            </div>
          ))}
        </dl>
      </div>

      <dl className="route-secondary-metrics">
        <div><dt>ASSESSED</dt><dd>{formatMiles(metrics.assessed_miles)}</dd></div>
        <div><dt>UNASSESSED</dt><dd>{formatMiles(metrics.unassessed_miles)}</dd></div>
        <div>
          <dt>AVERAGE RISK SCORE</dt>
          <dd>{metrics.average_risk_score === null || metrics.average_risk_score === undefined
            ? '—'
            : `${metrics.average_risk_score} / 4`}</dd>
        </div>
      </dl>

      <footer className="route-weather-status">
        <span>WEATHER COVERAGE</span>
        <p>
          {checkpoints.length
            ? `${weatherCounts.available} available · ${weatherCounts.partial} partial · ${weatherCounts.unavailable} unavailable checkpoints`
            : 'No checkpoint coverage data'}
        </p>
      </footer>
    </article>
  )
}

function RecommendationResults({ analysis }) {
  const routes = Array.isArray(analysis.routes) ? analysis.routes : []
  const recommendation = analysis.recommendation || {}
  const recommendedId = recommendation.recommended_route_id
  const recommendedIndex = routes.findIndex((route) => route.id === recommendedId)
  const initialSelectedId = recommendedIndex >= 0 ? recommendedId : routes[0]?.id
  const [selectedRouteId, setSelectedRouteId] = useState(initialSelectedId)
  const [selectedHour, setSelectedHour] = useState(0)
  const [selectedMetric, setSelectedMetric] = useState('wind')
  const selectedRouteIndex = routes.findIndex((route) => route.id === selectedRouteId)
  const selectedIndex = selectedRouteIndex >= 0 ? selectedRouteIndex : (recommendedIndex >= 0 ? recommendedIndex : 0)
  const selectedRoute = routes[selectedIndex]
  const coverage = analysis.forecast_coverage || {}

  useEffect(() => {
    setSelectedRouteId(initialSelectedId)
  }, [analysis, initialSelectedId])

  let title = 'Recommendation unavailable'
  if (!routes.length || recommendation.status === 'no_routes') title = 'No route options available'
  else if (recommendation.status === 'no_safe_route') title = 'No safe route available'
  else if (recommendation.status === 'unreliable') title = 'No reliable recommendation'
  else if (recommendation.status === 'recommended' && recommendedIndex >= 0) {
    title = `Recommended: Route ${recommendedIndex + 1}`
  }

  const coverageStatus = coverage.status
    ? coverage.status.replaceAll('_', ' ')
    : 'unknown'
  const reason = recommendation.message || analysis.message

  return (
    <section className="results-section" aria-labelledby="results-title" aria-live="polite">
      <div className="results-heading">
        <div>
          <p className="section-index">02 <span>/</span> ROUTE ANALYSIS</p>
          <h2 id="results-title">Routes for this trip</h2>
        </div>
        <span className="results-count">{routes.length} OPTION{routes.length === 1 ? '' : 'S'} RETURNED</span>
      </div>

      <div className={`recommendation-summary recommendation-${recommendation.status || 'unknown'}`}>
        <div className="recommendation-title-block">
          <span className="recommendation-kicker">ROUTE RECOMMENDATION</span>
          <h3>{title}</h3>
          <p>{reason || 'The backend did not provide a recommendation reason.'}</p>
        </div>
        <dl className="forecast-summary">
          <div><dt>FORECAST COVERAGE</dt><dd className="coverage-status">{coverageStatus.toUpperCase()}</dd></div>
          <div><dt>CHECKPOINTS</dt><dd>{coverage.available_checkpoints ?? '—'} available</dd></div>
          <div><dt>PARTIAL / UNAVAILABLE</dt><dd>{coverage.partial_checkpoints ?? '—'} / {coverage.unavailable_checkpoints ?? '—'}</dd></div>
        </dl>
      </div>

      {selectedRoute && (
        <RouteMap
          routes={routes}
          selectedRoute={selectedRoute}
          selectedIndex={selectedIndex}
          trip={analysis.trip}
          onSelectRoute={setSelectedRouteId}
          selectedHour={selectedHour}
          selectedMetric={selectedMetric}
          onSelectHour={setSelectedHour}
          onSelectMetric={setSelectedMetric}
        />
      )}

      {routes.length ? (
        <div className="route-cards">
          {routes.map((route, index) => (
            <RouteCard
              key={route.id || `route-${index + 1}`}
              route={route}
              index={index}
              isRecommended={recommendation.status === 'recommended' && route.id === recommendedId}
              isSelected={index === selectedIndex}
              onSelect={() => setSelectedRouteId(route.id)}
            />
          ))}
        </div>
      ) : (
        <p className="no-routes-note">No route cards are available because the API returned no routes.</p>
      )}
    </section>
  )
}

function App() {
  const [form, setForm] = useState(initialForm)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [retryableError, setRetryableError] = useState(false)
  const [analysis, setAnalysis] = useState(null)
  const tripFormRef = useRef(null)

  function updateField(event) {
    const { name, value } = event.target
    setForm((current) => ({ ...current, [name]: value }))
    if (error) {
      setError('')
      setRetryableError(false)
    }
  }

  async function submitTrip(event) {
    event.preventDefault()
    setError('')
    setRetryableError(false)
    setAnalysis(null)

    const loadWeight = Number(form.loadWeight)
    if (!form.origin.trim() || !form.destination.trim() || !form.departure || !Number.isFinite(loadWeight) || loadWeight <= 0) {
      setError('Add both locations, a departure time, and a load weight greater than zero.')
      return
    }

    const departureDate = new Date(form.departure)
    if (Number.isNaN(departureDate.getTime())) {
      setError('Enter a valid departure date and time.')
      return
    }

    const payload = {
      origin: form.origin.trim(),
      destination: form.destination.trim(),
      departure_datetime: departureDate.toISOString(),
      load_weight_lb: String(form.loadWeight),
      checkpoint_interval_miles: Number(form.checkpointInterval),
    }

    setLoading(true)
    try {
      const response = await fetch(`${API_BASE_URL}/api/trips/analyze/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      const body = await response.json().catch(() => null)
      if (!response.ok) throw new Error(getErrorMessage(body, response.status))
      setAnalysis(body)
    } catch (requestError) {
      setError(requestError instanceof TypeError
        ? `Could not reach the trip service at ${API_BASE_URL}. Check that Django is running and VITE_API_BASE_URL is correct.`
        : requestError.message || 'Trip analysis could not be completed. Please try again.')
      setRetryableError(true)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="site-shell">
      <header className="masthead">
        <a className="brand" href="#top" aria-label="Fieldroute home">
          <span className="brand-mark" aria-hidden="true">F</span>
          <span className="brand-name">FIELDROUTE</span>
        </a>
        <div className="masthead-meta">
          <span>WEATHER-AWARE DISPATCH</span>
          <span className="meta-divider" aria-hidden="true" />
          <span>HEAVY GOODS VEHICLES</span>
        </div>
      </header>

      <main id="top">
        <section className="intro" aria-labelledby="page-title">
          <p className="eyebrow"><span className="eyebrow-rule" /> ROUTE PLANNING / 01</p>
          <h1 id="page-title">Every mile<br />has a <em>forecast.</em></h1>
          <p className="intro-copy">Build a trip plan around the road ahead. Set your departure and cargo details to compare HGV routes against the weather expected along the way.</p>
        </section>

        <div className="planning-layout">
          <section className="form-panel" aria-labelledby="trip-details-title">
            <div className="panel-heading">
              <div>
                <p className="section-index">01 <span>/</span> TRIP DETAILS</p>
                <h2 id="trip-details-title">Start with the essentials</h2>
              </div>
              <span className="required-note"><b aria-hidden="true">*</b> REQUIRED</span>
            </div>

            <form ref={tripFormRef} onSubmit={submitTrip} noValidate aria-busy={loading}>
              <div className="location-grid">
                <div className="field-group">
                  <label htmlFor="origin">Origin <span aria-hidden="true">*</span></label>
                  <input id="origin" name="origin" type="text" autoComplete="street-address" placeholder="City, state or address" value={form.origin} onChange={updateField} required maxLength={255} />
                </div>
                <div className="field-group">
                  <label htmlFor="destination">Destination <span aria-hidden="true">*</span></label>
                  <input id="destination" name="destination" type="text" autoComplete="street-address" placeholder="City, state or address" value={form.destination} onChange={updateField} required maxLength={255} />
                </div>
              </div>

              <div className="field-grid">
                <div className="field-group">
                  <label htmlFor="departure">Departure date &amp; time <span aria-hidden="true">*</span></label>
                  <input id="departure" name="departure" type="datetime-local" value={form.departure} onChange={updateField} required />
                  <small>We’ll send your local time as its exact UTC equivalent.</small>
                </div>
                <div className="field-group">
                  <label htmlFor="loadWeight">Cargo load <span aria-hidden="true">*</span></label>
                  <div className="input-with-unit">
                    <input id="loadWeight" name="loadWeight" type="number" inputMode="decimal" min="0.01" step="0.01" placeholder="e.g. 28,000" value={form.loadWeight} onChange={updateField} required />
                    <span>LB</span>
                  </div>
                </div>
              </div>

              <div className="form-bottom">
                <div className="field-group interval-field">
                  <label htmlFor="checkpointInterval">Weather checkpoint interval</label>
                  <div className="select-wrap">
                    <select id="checkpointInterval" name="checkpointInterval" value={form.checkpointInterval} onChange={updateField}>
                      <option value="10">Every 10 miles</option>
                      <option value="25">Every 25 miles</option>
                      <option value="50">Every 50 miles</option>
                    </select>
                    <span aria-hidden="true">⌄</span>
                  </div>
                </div>
                <button className="submit-button" type="submit" disabled={loading} aria-describedby={loading ? 'trip-request-status' : undefined}>
                  <span>{loading ? 'ANALYZING TRIP' : 'ANALYZE MY ROUTE'}</span>
                  <span className={`button-arrow${loading ? ' is-loading' : ''}`} aria-hidden="true">↗</span>
                </button>
              </div>
            </form>

            <div className="feedback">
              {loading && <p id="trip-request-status" className="feedback-loading" role="status">Analyzing your route and checkpoint weather…</p>}
              {error && (
                <div className="feedback-error" role="alert">
                  <p>{error}</p>
                  {retryableError && (
                    <button className="retry-button" type="button" onClick={() => tripFormRef.current?.requestSubmit()}>
                      TRY AGAIN
                    </button>
                  )}
                </div>
              )}
              {analysis && (
                <div className="feedback-success" role="status">
                  <span className="success-kicker">ANALYSIS COMPLETE</span>
                  <p>{analysis.message || 'Trip analysis returned.'}</p>
                  <span className="success-count">{analysis.routes?.length ?? 0} route option{analysis.routes?.length === 1 ? '' : 's'} returned</span>
                </div>
              )}
            </div>
          </section>

          <aside className="dispatch-note" aria-labelledby="dispatch-note-title">
            <p className="note-label">THE FIELD NOTE <span>№ 01</span></p>
            <div className="note-illustration" aria-hidden="true">
              <span className="sun-disc" />
              <span className="road-line road-line-one" />
              <span className="road-line road-line-two" />
              <span className="road-dash" />
              <span className="note-coordinate">41° 52′ N<br />87° 38′ W</span>
            </div>
            <h2 id="dispatch-note-title">A clearer picture before the engine turns.</h2>
            <p>We compare available heavy-vehicle routes with hourly conditions at points along the drive, timed to your estimated arrival.</p>
            <div className="note-divider" />
            <dl className="note-facts">
              <div><dt>ROUTE PROFILE</dt><dd>HGV / HEAVY GOODS</dd></div>
              <div><dt>WEATHER WINDOW</dt><dd>HOURLY FORECAST</dd></div>
              <div><dt>CHECKPOINTS</dt><dd>10 / 25 / 50 MI</dd></div>
            </dl>
          </aside>
        </div>
        {analysis && <RecommendationResults analysis={analysis} />}
      </main>

      <footer className="site-footer">
        <span>FIELDROUTE <span className="footer-dot">/</span> WEATHER-AWARE TRUCK ROUTING</span>
        <span>PLAN WITH THE CONDITIONS IN VIEW</span>
      </footer>
    </div>
  )
}

export default App
