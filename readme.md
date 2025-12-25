# Map-Based Route Congestion Analysis

This application provides a real-time map-based dashboard for analyzing and mitigating traffic congestion along specified routes. It combines a FastAPI backend for geospatial analysis with a React frontend for interactive visualization.

> **For detailed documentation, please see the [`/docs`](./docs) directory.**

---

## Key Features

- **Live Congestion Monitoring**: Interactive map displaying real-time traffic, key locations, and calculated routes.
- **Dynamic Route Analysis**: Fetches and analyzes multiple route alternatives from the Google Maps API.
- **Automated Alerting**: Probes key locations and generates alerts for high-congestion areas.
- **AI-Generated Mitigation Plans**: Provides basic, actionable steps to address detected congestion.
- **Location Management**: Upload and manage key locations via CSV or XLSX files.
- **What-If Scenarios**: Simulate the impact of road closures by blacklisting specific road segments.

---

## Getting Started

### Prerequisites

- Python 3.11+
- Node.js 20+
- Docker & Docker Compose
- A Google Maps API key with required services enabled (Directions, Places, Maps JavaScript API).

### Local Development

1.  **Clone the repository**

2.  **Setup Environment**:
    Copy the `.env.example` file to `.env` and add your Google API keys:
    ```sh
    cp .env.example .env
    # now edit .env with your keys
    ```

3.  **Backend Setup**:
    ```sh
    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    uvicorn main:app --reload --host 127.0.0.1 --port 8000
    ```

4.  **Frontend Setup** (in a new terminal):
    ```sh
    cd frontend
    npm install
    npm run dev
    ```

5.  Open your browser to `http://localhost:5173`.

### Docker

The entire application can be built and run with Docker Compose.

1.  **Ensure your `.env` file is configured** (from step 2 above).

2.  **Build and Run**:
    ```sh
    docker compose up --build
    ```

3.  The application will be available at `http://localhost:8000`.