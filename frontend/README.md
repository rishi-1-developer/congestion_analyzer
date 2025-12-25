# React Frontend (Traffic Command Center)

## Setup

1) Create env file:

```bash
cp .env.example .env
```

Put your Google Maps JS API key in `.env`:

- `VITE_GOOGLE_MAPS_KEY=...`

2) Install and run:

```bash
npm install
npm run dev
```

This runs the React UI on `http://127.0.0.1:5173`.

## Backend

Run FastAPI as you already do:

```bash
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

The Vite dev server proxies these endpoints to the backend:

- `/excel/routes`
- `/locations`
- `/monitor/top`
- `/congestion/route-points`

## Notes

- This UI uses `@react-google-maps/api` with `places` + `geometry` libraries.
- Route focus/mute: click any route row or polyline. Clear with **Clear Focus**.
