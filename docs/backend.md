# Backend Documentation

This document provides a detailed overview of the FastAPI backend, including its architecture, API endpoints, data models, and core logic.

[<-- Back to main readme](../readme.md)

---

## 1. Overview

The backend is a Python application built with the **FastAPI** framework. Its primary responsibilities are:

-   Serving the React frontend application.
-   Providing a REST API for interacting with the Google Maps API for routing and traffic data.
-   Managing a local database of key locations.
-   Performing congestion analysis and generating mitigation advice.
-   Handling optional user authentication via Keycloak.

---

## 2. Tech Stack

-   **Framework**: FastAPI
-   **Geospatial Services**: Google Maps API (Directions, Places)
-   **Database**: SQLite (for simplicity and portability)
-   **Authentication**: python-jose for JWT validation (optional, with Keycloak)
-   **Data Parsing**: `openpyxl` for Excel files, `csv` for CSV files.

---

## 3. Database Schema

The application uses a single SQLite database (`app.db` by default) with one primary table.

### `locations` table

Stores the user-uploaded locations of interest.

| Column       | Type    | Description                                                 |
| :----------- | :------ | :---------------------------------------------------------- |
| `id`         | INTEGER | Primary Key, Auto-incrementing.                             |
| `zone`       | TEXT    | An optional, user-defined zone or area name.                |
| `name`       | TEXT    | An optional, user-defined name for the location.            |
| `lat`        | REAL    | Latitude of the location (WGS 84).                          |
| `lon`        | REAL    | Longitude of the location (WGS 84).                         |
| `created_at` | TEXT    | ISO 8601 timestamp of when the record was created.          |

---

## 4. API Endpoints

### Configuration

#### `GET /config`

Provides the frontend with necessary configuration, primarily the Google Maps JavaScript API key and Keycloak settings.

-   **Response (`200 OK`)**: `application/json`
    ```json
    {
      "google_maps_js_key": "AIza...",
      "keycloak": {
        "enabled": true,
        "url": "https://...",
        "realm": "my-realm",
        "clientId": "my-client"
      }
    }
    ```

### Location Management

#### `GET /locations`

Retrieves all saved locations from the database.

-   **Response (`200 OK`)**: `application/json` - A list of `LocationOut` objects.

#### `POST /locations/upload`

Uploads a `.csv` or `.xlsx` file to add or update locations.

-   **Query Parameters**:
    -   `mode`: `merge` (default) or `replace`. `merge` updates nearby locations, while `replace` deletes all existing data before inserting.
-   **Request Body**: `multipart/form-data` with a `file` field.
-   **Response (`200 OK`)**: `application/json`
    ```json
    {
      "inserted": 50,
      "updated": 5,
      "skipped": 2,
      "total_rows": 57
    }
    ```

#### `DELETE /locations`

Deletes all locations from the database.

-   **Response (`200 OK`)**: `application/json`

### Routing & Analysis

#### `GET /get-routes`

Performs a simple Origin-Destination (OD) route lookup.

-   **Query Parameters**:
    -   `origin_place_id`: Google Maps Place ID for the origin.
    -   `destination_place_id`: Google Maps Place ID for the destination.
-   **Response (`200 OK`)**: `application/json` - Contains the best route and a list of alternatives.

#### `GET /excel/routes`

This is the core endpoint for large-scale analysis, simulating routes between all saved locations.

-   **Query Parameters**:
    -   `destination_place_id` (optional): If provided, runs in "Fan-In" mode (all locations to this destination).
    -   `evacuation` (optional, boolean): If `true`, runs in "Evac" mode (this destination to all locations).
    -   `blocked_segments` (optional, string): Comma-separated list of road names to avoid.
-   **Response (`200 OK`)**: `ExcelRoutingResponse` - A complex object containing all route bundles, top 10 congested corridors, and corridor summaries.

#### `GET /congestion/route-points`

Finds which saved locations are near a given OD route.

-   **Query Parameters**:
    -   `origin_place_id`
    -   `destination_place_id`
    -   `radius_m` (integer, default `250`): The search radius in meters around the route polylines.
-   **Response (`200 OK`)**: A list of `RoutePointCongestion` objects.

#### `POST /mitigation`

Generates a simple, rule-based mitigation plan.

-   **Request Body**: `MitigationRequest`
-   **Response (`200 OK`)**: `MitigationResponse` containing the plan as a string.

#### `GET /monitor/top`

Probes the top `N` saved locations to check for ambient congestion.

-   **Query Parameters**:
    -   `limit` (integer, default `10`): Number of locations to check.
    -   `probe_m` (integer, default `1200`): The distance around a point to create a probe route.
    -   `threshold_ratio` (float, default `0.35`): The congestion ratio above which a location is marked as "congested".
-   **Response (`200 OK`)**: `MonitorResponse` containing the status for each probed location.

---

## 5. Core Logic

-   **Congestion Ratio**: The core metric is calculated as `(duration_in_traffic - duration_without_traffic) / duration_without_traffic`. A value of `0.5` means the route takes 50% longer than it would in ideal conditions.
-   **Severity Scoring**: A simple threshold system (`RED` > 0.35, `YELLOW` > 0.15) is used to classify congestion levels.
-   **Route Choice (Evac vs. Normal)**: In normal modes, the "best" route is the one with the lowest congestion ratio, then lowest time. In `EVAC` mode, the logic also factors in a `_highway_hint_score` to prefer major roads and penalizes route-switching to maintain stability.
-   **Confidence Score**: A heuristic score (`0-100%`) is calculated based on the variance between alternative routes, the historical stability of the chosen route, and the number of viable alternatives. It provides a rough measure of how reliable the "best" route suggestion is.

---

## 6. Authentication

-   Authentication is **optional** and controlled by `KEYCLOAK_*` environment variables.
-   If enabled, a `_auth_middleware` intercepts all API requests (except for `/`, `/config`, and `/assets/*`).
-   It expects an `Authorization: Bearer <token>` header.
-   It validates the JWT against the Keycloak instance's public keys (JWKS), checking the signature, issuer, and audience.
