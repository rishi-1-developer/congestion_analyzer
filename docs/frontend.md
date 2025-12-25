# Frontend Documentation

This document provides a detailed overview of the React frontend, including its architecture, component structure, state management, and API interactions.

[<-- Back to main readme](../readme.md)

---

## 1. Overview

The frontend is a single-page application (SPA) built with **React** and **Vite**. It uses the **Google Maps JavaScript API** for all map-related rendering and interactivity. The primary goal is to provide a real-time, data-rich dashboard for operators to monitor and analyze road congestion.

---

## 2. Tech Stack

-   **Framework**: React 18
-   **Build Tool**: Vite
-   **Mapping**: `@react-google-maps/api` - A wrapper around the Google Maps JavaScript API.
-   **Styling**: Plain CSS with CSS variables for theming. No component library is used.
-   **Authentication**: Custom logic in `auth.js` to handle the Keycloak OIDC flow.

---

## 3. Project Structure

```
frontend/
├── dist/             # Build output (served by backend)
├── public/           # Static assets
└── src/
    ├── api.js        # All backend API call functions
    ├── auth.js       # Keycloak authentication logic
    ├── styles.css    # All application styles
    ├── utils.js      # Helper functions
    ├── App.jsx       # Main application component and layout
    └── main.jsx      # Entry point
```

---

## 4. Core Components & State Management

The application is largely contained within the `App.jsx` file, which holds the main state and component logic.

### `App` Component

This is the root component that initializes the application, loads configuration, and handles authentication before rendering `MainApp`.

### `MainApp` Component

This is the primary component containing all the UI and logic. It can be broken down into several key areas of state management:

**Primary State Hooks (`useState`)**

-   `mode`: `INFLOW` | `EVAC` - Controls the overall analysis mode.
-   `blockedSegments`: A string of comma-separated road names to avoid in routing.
-   `destination`: The primary destination for `FAN_IN` or `EVAC` modes.
-   `locationsFile`: The file object selected for upload.
-   `excelData`, `monitorData`, `locations`: State holders for the main data fetched from the backend.
-   `odRoutes`, `congestionPoints`, `mitigationText`: State for the ad-hoc OD routing and congestion scanning features.
-   `show*` toggles (e.g., `showTraffic`, `showOdRoutes`): Booleans to control the visibility of map layers.
-   `busy*` flags (e.g., `busyRefresh`, `busyRouting`): Booleans to show loading spinners during API calls.
-   `opsOverlayOpen`, `mitigationOpen`: State to control the visibility of UI panels.

**Derived State (`useMemo`)**

-   `alertItems`: A memoized and sorted list of congested locations derived from `monitorData`.
-   `corridorPairToWorstPid`: A memoized map for quickly focusing the map on the worst route for a given corridor pair.

**Effect Hooks (`useEffect`)**

-   **Main Data Refresh Loop**: A `useEffect` hook triggers `refreshAll()` on initial load and then sets up a `setInterval` to refetch data based on the `refreshEverySec` state. This is the core of the live dashboard functionality.
-   **Countdown Timer**: A simple `useEffect` with `setInterval` to update the `countdown` state every second.
-   **Alert Pulse**: A `useEffect` watches for changes in `alertItems` and triggers a brief CSS animation on the "AI Alerts" panel header to draw attention to new alerts.
-   **Auto-Open Mitigation**: A `useEffect` watches `mitigationText` and automatically opens the mitigation panel when new text is generated.

### UI Components

-   **HUD (Heads-Up Display)**: The main layout is divided into `.hudTop`, `.hudLeft`, and `.hudRight`. These containers hold all the control panels and data cards.
-   **Overlay Panel**: The "Ops & Monitoring" panel is a modal-like overlay that appears on top of the map.
-   **Event Toast**: A small, temporary notification that appears at the top of the screen to confirm actions like "Live data updated" or "Route computed".
-   **Place Pickers (`ODPicker`, `DestinationPicker`)**: These components use the `@react-google-maps/api` `Autocomplete` component to provide Google Places search functionality.

---

## 5. Data Flow & API Interaction

1.  **Initialization**: `App.jsx` first calls `GET /config` to fetch the Google Maps key and auth settings.
2.  **Authentication**: If Keycloak is enabled, `auth.js` handles the redirect-based OIDC login flow. The JWT access token is stored in memory.
3.  **API Calls**: All subsequent API calls are made through functions in `api.js`. An auth token provider is set up to automatically attach the `Authorization: Bearer <token>` header to each request.
4.  **Main Refresh**: The `refreshAll` function is called periodically. It makes several parallel API calls:
    -   `fetchLocations()` -> `GET /locations`
    -   `fetchMonitorTop()` -> `GET /monitor/top`
    -   `fetchExcelRoutes()` -> `GET /excel/routes`
5.  **State Update**: The results of these API calls are used to update the component's state (e.g., `setExcelData`, `setMonitorData`), which triggers a re-render of the entire UI and map overlays.
6.  **User Actions**: User interactions (e.g., clicking "Find Route", uploading a file) call specific async functions (`runOdRoutingOnce`, `uploadOrUpdateLocations`) which make the relevant API calls and update the state with the results, often showing a `busy*` spinner during the request.
