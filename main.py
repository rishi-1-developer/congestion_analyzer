from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import csv
import io
import googlemaps
import os
import sqlite3
from datetime import datetime
from typing import Any, Literal
import re
from math import asin, atan2, cos, radians, sin, sqrt
from collections import defaultdict, deque
import json
import urllib.request

from jose import jwt
from jose.exceptions import JWTError

import openpyxl
import polyline



GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
if not GOOGLE_API_KEY:
    raise RuntimeError(
        "Missing Google API key. Set env var GOOGLE_API_KEY or provide api_key.py with google_api."
    )
gmaps = googlemaps.Client(key=GOOGLE_API_KEY)

app = FastAPI()

_DIST_DIR = os.path.join(os.path.dirname(__file__), "frontend", "dist")
_DIST_INDEX = os.path.join(_DIST_DIR, "index.html")

if os.path.isdir(_DIST_DIR):
    assets_dir = os.path.join(_DIST_DIR, "assets")
    if os.path.isdir(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

# CORS (required for FE)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_PATH = os.getenv("DB_PATH", os.path.join(os.path.dirname(__file__), "app.db"))

def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def _init_db() -> None:
    with _db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS locations (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              zone TEXT,
              name TEXT,
              lat REAL NOT NULL,
              lon REAL NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(zone, lat, lon)
            )
            """
        )

@app.on_event("startup")
def _on_startup() -> None:
    _init_db()


@app.get("/")
def root():
    if os.path.exists(_DIST_INDEX):
        return FileResponse(_DIST_INDEX)

    index_path = os.path.join(os.path.dirname(__file__), "index.html")
    if not os.path.exists(index_path):
        raise HTTPException(status_code=404, detail="index.html not found")
    return FileResponse(index_path)


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


@app.get("/config")
def config():
    maps_js_key = os.getenv("GOOGLE_MAPS_JS_KEY")

    kc_url = os.getenv("KEYCLOAK_URL")
    kc_realm = os.getenv("KEYCLOAK_REALM")
    kc_client = os.getenv("KEYCLOAK_CLIENT_ID")
    kc_enabled = bool(kc_url and kc_realm and kc_client)

    return {
        "google_maps_js_key": maps_js_key,
        "keycloak": {
            "enabled": kc_enabled,
            "url": kc_url,
            "realm": kc_realm,
            "clientId": kc_client,
            "minTokenValiditySec": int(os.getenv("KEYCLOAK_MIN_TOKEN_VALIDITY_SEC", "30")),
        },
    }


_KC_JWKS_CACHE: dict[str, Any] | None = None
_KC_JWKS_CACHE_AT: float = 0.0


def _keycloak_enabled() -> bool:
    return bool(os.getenv("KEYCLOAK_URL") and os.getenv("KEYCLOAK_REALM") and os.getenv("KEYCLOAK_CLIENT_ID"))


def _keycloak_jwks_url() -> str:
    url = os.getenv("KEYCLOAK_URL", "").rstrip("/")
    realm = os.getenv("KEYCLOAK_REALM", "")
    return f"{url}/realms/{realm}/protocol/openid-connect/certs"


def _fetch_jwks() -> dict[str, Any]:
    global _KC_JWKS_CACHE, _KC_JWKS_CACHE_AT
    now = datetime.utcnow().timestamp()
    if _KC_JWKS_CACHE and (now - _KC_JWKS_CACHE_AT) < 3600:
        return _KC_JWKS_CACHE

    jwks_url = _keycloak_jwks_url()
    with urllib.request.urlopen(jwks_url, timeout=5) as resp:
        payload = resp.read().decode("utf-8")
        jwks = json.loads(payload)
    _KC_JWKS_CACHE = jwks
    _KC_JWKS_CACHE_AT = now
    return jwks


def _pick_jwk(kid: str) -> dict[str, Any] | None:
    jwks = _fetch_jwks()
    for k in jwks.get("keys", []):
        if k.get("kid") == kid:
            return k
    return None


def _verify_bearer_token(token: str) -> dict[str, Any]:
    try:
        header = jwt.get_unverified_header(token)
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Invalid token header: {e}")

    kid = header.get("kid")
    if not kid:
        raise HTTPException(status_code=401, detail="Token missing kid")

    jwk = _pick_jwk(kid)
    if not jwk:
        raise HTTPException(status_code=401, detail="Unknown signing key")

    issuer = os.getenv("KEYCLOAK_ISSUER")
    if not issuer:
        kc_url = os.getenv("KEYCLOAK_URL", "").rstrip("/")
        kc_realm = os.getenv("KEYCLOAK_REALM", "")
        issuer = f"{kc_url}/realms/{kc_realm}"

    audience = os.getenv("KEYCLOAK_AUDIENCE") or os.getenv("KEYCLOAK_CLIENT_ID")

    try:
        claims = jwt.decode(
            token,
            jwk,
            algorithms=["RS256"],
            audience=audience,
            issuer=issuer,
            options={"verify_at_hash": False},
        )
        return claims
    except JWTError as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}")


@app.middleware("http")
async def _auth_middleware(request: Request, call_next):
    if not _keycloak_enabled():
        return await call_next(request)

    # Allow unauthenticated access to frontend + config.
    path = request.url.path
    if path in {"/", "/config", "/favicon.ico"} or path.startswith("/assets"):
        return await call_next(request)

    auth = request.headers.get("authorization") or ""
    if not auth.lower().startswith("bearer "):
        return Response(status_code=401, content="Missing Bearer token")

    token = auth.split(" ", 1)[1].strip()
    _verify_bearer_token(token)
    return await call_next(request)

class LocationOut(BaseModel):
    id: int
    zone: str | None = None
    name: str | None = None
    lat: float
    lon: float
    created_at: str

class RoutePointCongestion(BaseModel):
    location: LocationOut
    matched_route_summary: str | None
    route_duration_s: int
    route_duration_in_traffic_s: int | None
    congestion_ratio: float

class MitigationRequest(BaseModel):
    route_summary: str | None = None
    congestion_ratio: float
    congested_points: list[RoutePointCongestion]
    context: str | None = None

class MitigationResponse(BaseModel):
    output: str


class DestinationOut(BaseModel):
    place_id: str
    label: str | None = None


class RouteVariantOut(BaseModel):
    summary: str | None
    distance_m: int
    duration_s: int
    duration_in_traffic_s: int | None
    congestion_ratio: float
    extra_delay_min: float
    polyline: str
    label: str
    severity: Literal["RED", "YELLOW", "GREEN"]
    confidence: float
    blocked: bool
    blocked_by: str | None = None
    bottleneck: str | None = None


class ODBundleOut(BaseModel):
    start: LocationOut | DestinationOut
    end: LocationOut | DestinationOut
    start_corridor: str
    end_corridor: str
    mode: Literal["PAIRWISE", "FAN_IN", "EVAC"]
    worst: RouteVariantOut
    best: RouteVariantOut
    alternatives: list[RouteVariantOut]


class CorridorSummaryOut(BaseModel):
    corridor: str
    severity: Literal["RED", "YELLOW", "GREEN"]
    avg_extra_delay_min: float
    avg_congestion_ratio: float


class TopRouteSummaryOut(BaseModel):
    start: str
    end: str
    severity: Literal["RED", "YELLOW", "GREEN"]
    extra_delay_min: float
    congestion_ratio: float
    suggested_alternate: str | None = None
    confidence: float


class ExcelRoutingResponse(BaseModel):
    generated_at: str
    mode: Literal["PAIRWISE", "FAN_IN", "EVAC"]
    thresholds: dict[str, float]
    destination: DestinationOut | None
    routes: list[ODBundleOut]
    top10: list[TopRouteSummaryOut]
    corridors: list[CorridorSummaryOut]


_HISTORY_MAX = 30
_route_history: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=_HISTORY_MAX))
_route_polyline_history: dict[str, deque[str]] = defaultdict(lambda: deque(maxlen=_HISTORY_MAX))

@app.get("/get-routes")
def get_best_routes(
    origin_place_id: str = Query(...),
    destination_place_id: str = Query(...)
):
    # CORRECT FORMAT
    origin = f"place_id:{origin_place_id}"
    destination = f"place_id:{destination_place_id}"

    directions = gmaps.directions(
        origin=origin,
        destination=destination,
        mode="driving",
        alternatives=True,
        departure_time="now",
        traffic_model="best_guess",
    )

    if not directions:
        return {"error": "No routes found"}

    routes = []
    for r in directions[:3]:
        leg = r["legs"][0]
        routes.append({
            "summary": r.get("summary"),
            "distance_m": leg["distance"]["value"],
            "duration_s": leg["duration"]["value"],
            "duration_in_traffic_s": leg.get("duration_in_traffic", {}).get("value"),
            "polyline": r["overview_polyline"]["points"],
        })

    best_route = min(
        routes,
        key=lambda x: x["duration_in_traffic_s"] or x["duration_s"]
    )

    return {
        "best_route": best_route,
        "all_routes": routes,
    }

def _parse_locations_from_csv(content: bytes) -> list[dict[str, Any]]:
    text = content.decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    rows: list[dict[str, Any]] = []
    for raw in reader:
        normalized = {str(k).strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in raw.items()}
        lat = normalized.get("lat") or normalized.get("latitude")
        lon = normalized.get("lon") or normalized.get("lng") or normalized.get("longitude") or normalized.get("long")
        if lat is None or lon is None:
            continue
        zone = normalized.get("zone") or normalized.get("area")
        name = (
            normalized.get("name")
            or normalized.get("location")
            or normalized.get("location name")
            or normalized.get("location_name")
            or normalized.get("place")
            or normalized.get("place name")
            or normalized.get("place_name")
            or normalized.get("landmark")
        )
        try:
            rows.append(
                {
                    "zone": zone if zone else None,
                    "name": name if name else None,
                    "lat": _parse_coord(lat, kind="lat"),
                    "lon": _parse_coord(lon, kind="lon"),
                }
            )
        except Exception:
            continue
    return rows

def _parse_locations_from_xlsx(content: bytes) -> list[dict[str, Any]]:
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    header: list[str] = []
    rows: list[dict[str, Any]] = []
    for idx, row in enumerate(ws.iter_rows(values_only=True)):
        if idx == 0:
            header = [str(c).strip().lower() if c is not None else "" for c in row]
            continue
        data = {header[i]: row[i] for i in range(min(len(header), len(row)))}
        lat = data.get("lat") or data.get("latitude")
        lon = data.get("lon") or data.get("lng") or data.get("longitude") or data.get("long")
        if lat is None or lon is None:
            continue
        zone = data.get("zone") or data.get("area")
        name = (
            data.get("name")
            or data.get("location")
            or data.get("location name")
            or data.get("location_name")
            or data.get("place")
            or data.get("place name")
            or data.get("place_name")
            or data.get("landmark")
        )
        try:
            rows.append(
                {
                    "zone": str(zone).strip() if zone is not None and str(zone).strip() else None,
                    "name": str(name).strip() if name is not None and str(name).strip() else None,
                    "lat": _parse_coord(lat, kind="lat"),
                    "lon": _parse_coord(lon, kind="lon"),
                }
            )
        except Exception:
            continue
    return rows


_DMS_RE = re.compile(
    r"^\s*(?P<deg>-?\d+(?:\.\d+)?)\s*(?:°|d)?\s*"
    r"(?:(?P<min>\d+(?:\.\d+)?)\s*(?:'|m)?\s*)?"
    r"(?:(?P<sec>\d+(?:\.\d+)?)\s*(?:\"|s)?\s*)?"
    r"(?P<hem>[NSEW])?\s*$",
    re.IGNORECASE,
)


def _parse_coord(value: Any, *, kind: Literal["lat", "lon"]) -> float:
    if value is None:
        raise ValueError("missing")
    if isinstance(value, (int, float)):
        return float(value)

    s = str(value).strip()
    if not s:
        raise ValueError("empty")

    s = s.replace(",", "")

    try:
        return float(s)
    except Exception:
        pass

    m = _DMS_RE.match(s)
    if not m:
        raise ValueError(f"invalid coordinate: {s}")

    deg = float(m.group("deg"))
    minutes = float(m.group("min")) if m.group("min") is not None else 0.0
    seconds = float(m.group("sec")) if m.group("sec") is not None else 0.0
    hem = (m.group("hem") or "").upper()

    sign = -1.0 if deg < 0 else 1.0
    deg_abs = abs(deg)
    dec = deg_abs + (minutes / 60.0) + (seconds / 3600.0)

    if hem in {"S", "W"}:
        sign = -1.0
    if hem in {"N", "E"}:
        sign = 1.0

    out = sign * dec
    if kind == "lat" and not (-90.0 <= out <= 90.0):
        raise ValueError(f"latitude out of range: {out}")
    if kind == "lon" and not (-180.0 <= out <= 180.0):
        raise ValueError(f"longitude out of range: {out}")
    return out

@app.post("/locations/upload")
async def upload_locations(
    file: UploadFile = File(...),
    mode: Literal["merge", "replace"] = Query("merge"),
):
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Empty file")

    filename = (file.filename or "").lower()
    if filename.endswith(".csv"):
        parsed = _parse_locations_from_csv(content)
    elif filename.endswith(".xlsx") or filename.endswith(".xlsm"):
        parsed = _parse_locations_from_xlsx(content)
    else:
        raise HTTPException(status_code=400, detail="Upload .csv or .xlsx")

    if not parsed:
        raise HTTPException(
            status_code=400,
            detail="No valid rows found. Need columns: zone(optional), name(optional), lat, lon",
        )

    def _norm_zone(z: Any) -> str | None:
        if z is None:
            return None
        s = str(z).strip()
        if not s:
            return None
        return s.title()

    def _norm_name(n: Any) -> str | None:
        if n is None:
            return None
        s = str(n).strip()
        return s if s else None

    with _db() as conn:
        if mode == "replace":
            conn.execute("DELETE FROM locations")
        created_at = datetime.utcnow().isoformat()
        inserted = 0
        updated = 0
        skipped = 0
        match_m = 35.0
        for r in parsed:
            try:
                zone = _norm_zone(r.get("zone"))
                name = _norm_name(r.get("name"))
                lat = float(r["lat"])
                lon = float(r["lon"])

                if mode == "merge":
                    candidates = conn.execute(
                        "SELECT id, zone, name, lat, lon FROM locations ORDER BY id ASC"
                    ).fetchall()
                    best_row = None
                    best_d = float("inf")
                    for c in candidates:
                        d = _haversine_m(lat, lon, float(c["lat"]), float(c["lon"]))
                        if d < best_d:
                            best_d = d
                            best_row = c

                    if best_row is not None and best_d <= match_m:
                        conn.execute(
                            "UPDATE locations SET zone = ?, name = ? WHERE id = ?",
                            (zone or best_row["zone"], name or best_row["name"], int(best_row["id"])),
                        )
                        if conn.total_changes:
                            updated += 1
                        continue

                conn.execute(
                    """
                    INSERT OR IGNORE INTO locations(zone, name, lat, lon, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (zone, name, lat, lon, created_at),
                )
                if conn.total_changes:
                    inserted += 1
            except Exception:
                skipped += 1
                continue

    return {
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "total_rows": len(parsed),
    }


@app.get("/locations", response_model=list[LocationOut])
def list_locations():
    with _db() as conn:
        cur = conn.execute(
            "SELECT id, zone, name, lat, lon, created_at FROM locations ORDER BY id ASC"
        )
        return [LocationOut(**dict(r)) for r in cur.fetchall()]


@app.delete("/locations")
def delete_locations():
    with _db() as conn:
        conn.execute("DELETE FROM locations")
    return {"ok": True}


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    c = 2 * asin(sqrt(a))
    return r * c


def _offset_latlon(lat: float, lon: float, bearing_deg: float, distance_m: float) -> tuple[float, float]:
    r = 6371000.0
    brng = radians(bearing_deg)
    lat1 = radians(lat)
    lon1 = radians(lon)
    dr = distance_m / r

    lat2 = asin(sin(lat1) * cos(dr) + cos(lat1) * sin(dr) * cos(brng))
    lon2 = lon1 + atan2(sin(brng) * sin(dr) * cos(lat1), cos(dr) - sin(lat1) * sin(lat2))
    return (lat2 * 180.0 / 3.141592653589793, lon2 * 180.0 / 3.141592653589793)


class RouteOut(BaseModel):
    summary: str | None
    duration_s: int
    duration_in_traffic_s: int | None
    congestion_ratio: float
    polyline: str


class MonitorItem(BaseModel):
    location: LocationOut
    status: Literal["ok", "congested"]
    best_route: RouteOut
    alternative_routes: list[RouteOut]
    mitigation: str | None = None


class MonitorResponse(BaseModel):
    generated_at: str
    threshold_ratio: float
    items: list[MonitorItem]


def _corridor_label(loc: LocationOut) -> str:
    if loc.zone and str(loc.zone).strip():
        return str(loc.zone).strip()
    if loc.name and str(loc.name).strip():
        return str(loc.name).strip()
    return f"{round(float(loc.lat), 2)},{round(float(loc.lon), 2)}"


def _severity(ratio: float, *, red: float, yellow: float) -> Literal["RED", "YELLOW", "GREEN"]:
    if ratio >= red:
        return "RED"
    if ratio >= yellow:
        return "YELLOW"
    return "GREEN"


def _route_text_blob(r: dict[str, Any]) -> str:
    parts: list[str] = []
    if r.get("summary"):
        parts.append(str(r.get("summary")))
    leg = (r.get("legs") or [{}])[0]
    steps = leg.get("steps") or []
    for s in steps:
        hi = s.get("html_instructions")
        if hi:
            parts.append(str(hi))
    return " ".join(parts).lower()


def _highway_hint_score(r: dict[str, Any]) -> int:
    text = _route_text_blob(r)
    keys = [
        "highway",
        "expressway",
        "motorway",
        "bypass",
        "ring road",
        "ramp",
        "merge",
        "nh ",
        "nh-",
    ]
    return sum(1 for k in keys if k in text)


def _confidence_score(
    key: str,
    *,
    ratios: list[float],
    chosen_polyline: str,
    viable_count: int,
) -> float:
    if not ratios:
        return 0.0
    alt_factor = min(1.0, float(max(0, viable_count - 1)) / 2.0)
    mean = sum(ratios) / float(len(ratios))
    var = sum((x - mean) ** 2 for x in ratios) / float(len(ratios))
    std = sqrt(var)
    consistency = 1.0 - min(1.0, std / 0.25)

    hist = _route_history.get(key)
    hist_std = 0.0
    if hist and len(hist) >= 3:
        hmean = sum(hist) / float(len(hist))
        hvar = sum((x - hmean) ** 2 for x in hist) / float(len(hist))
        hist_std = sqrt(hvar)
    stability = 1.0 - min(1.0, hist_std / 0.25)

    poly_hist = _route_polyline_history.get(key)
    switch_penalty = 0.0
    if poly_hist and len(poly_hist) >= 3:
        changes = 0
        prev = None
        for p in poly_hist:
            if prev is not None and p != prev:
                changes += 1
            prev = p
        switch_penalty = min(0.25, float(changes) / float(max(1, len(poly_hist) - 1)) * 0.25)

    score = 0.50
    score += 0.20 * alt_factor
    score += 0.20 * consistency
    score += 0.10 * stability
    score -= switch_penalty
    return float(max(0.0, min(1.0, score)) * 100.0)


def _route_metrics_from_google(r: dict[str, Any]) -> tuple[int, int, int | None, float, float, str | None]:
    leg = r["legs"][0]
    distance_m = int(leg["distance"]["value"])
    duration_s = int(leg["duration"]["value"])
    duration_traffic_s = leg.get("duration_in_traffic", {}).get("value")
    duration_traffic_s = int(duration_traffic_s) if duration_traffic_s is not None else None
    if duration_traffic_s and duration_s > 0:
        congestion_ratio = max(0.0, (duration_traffic_s - duration_s) / duration_s)
        extra_delay_min = max(0.0, float(duration_traffic_s - duration_s) / 60.0)
    else:
        congestion_ratio = 0.0
        extra_delay_min = 0.0
    poly = r["overview_polyline"]["points"]
    summary = r.get("summary")
    return distance_m, duration_s, duration_traffic_s, congestion_ratio, extra_delay_min, summary


def _blocked_by_segment(r: dict[str, Any], blocked_segments: list[str]) -> str | None:
    if not blocked_segments:
        return None
    text = _route_text_blob(r)
    for seg in blocked_segments:
        if seg and seg.lower().strip() and seg.lower().strip() in text:
            return seg
    return None


def _bottleneck_hint(r: dict[str, Any]) -> str | None:
    text = _route_text_blob(r)
    keys = [
        "merge",
        "junction",
        "intersection",
        "bridge",
        "underpass",
        "roundabout",
        "toll",
    ]
    for k in keys:
        if k in text:
            return k
    return None


def _evac_choice_score(r: dict[str, Any]) -> float:
    _, duration_s, duration_traffic_s, ratio, _, _ = _route_metrics_from_google(r)
    traffic_s = duration_traffic_s if duration_traffic_s is not None else duration_s
    highway = _highway_hint_score(r)
    return float(traffic_s) + (300.0 * float(ratio)) - (120.0 * float(highway))


def _get_locations() -> list[LocationOut]:
    with _db() as conn:
        loc_rows = conn.execute(
            "SELECT id, zone, name, lat, lon, created_at FROM locations ORDER BY id ASC"
        ).fetchall()
        return [LocationOut(**dict(r)) for r in loc_rows]


@app.get("/excel/routes", response_model=ExcelRoutingResponse)
def excel_routes(
    destination_place_id: str | None = Query(None),
    destination_label: str | None = Query(None),
    evacuation: bool = Query(False),
    alternatives: int = Query(3, ge=1, le=3),
    blocked_segments: str | None = Query(None),
):
    locations = _get_locations()
    if not locations:
        return ExcelRoutingResponse(
            generated_at=datetime.utcnow().isoformat(),
            mode="PAIRWISE" if not evacuation else "EVAC",
            thresholds={"red": 0.35, "yellow": 0.15},
            destination=None,
            routes=[],
            top10=[],
            corridors=[],
        )

    if evacuation:
        if not destination_place_id:
            raise HTTPException(status_code=400, detail="destination_place_id required for evacuation mode")
        mode: Literal["PAIRWISE", "FAN_IN", "EVAC"] = "EVAC"
        thresholds = {"red": 0.25, "yellow": 0.10}
    elif destination_place_id:
        mode = "FAN_IN"
        thresholds = {"red": 0.35, "yellow": 0.15}
    else:
        mode = "PAIRWISE"
        thresholds = {"red": 0.35, "yellow": 0.15}

    blocked_list = []
    if blocked_segments and str(blocked_segments).strip():
        blocked_list = [s.strip() for s in str(blocked_segments).split(",") if s.strip()]

    destination_out = None
    if destination_place_id:
        destination_out = DestinationOut(place_id=destination_place_id, label=destination_label)

    od_pairs: list[tuple[LocationOut | DestinationOut, LocationOut | DestinationOut]] = []
    if mode == "FAN_IN":
        assert destination_out is not None
        for s in locations:
            od_pairs.append((s, destination_out))
    elif mode == "EVAC":
        assert destination_out is not None
        for e in locations:
            od_pairs.append((destination_out, e))
    else:
        # Pairwise mode: route between adjacent Excel locations in saved order.
        if len(locations) >= 2:
            for i in range(len(locations) - 1):
                od_pairs.append((locations[i], locations[i + 1]))

    bundles: list[ODBundleOut] = []

    for start_obj, end_obj in od_pairs:
        if isinstance(start_obj, DestinationOut):
            origin = f"place_id:{start_obj.place_id}"
        else:
            origin = f"{start_obj.lat},{start_obj.lon}"

        if isinstance(end_obj, DestinationOut):
            destination = f"place_id:{end_obj.place_id}"
        else:
            destination = f"{end_obj.lat},{end_obj.lon}"

        start = start_obj
        end = end_obj

        try:
            directions = gmaps.directions(
                origin=origin,
                destination=destination,
                mode="driving",
                alternatives=True,
                departure_time="now",
                traffic_model="best_guess",
            )
        except Exception:
            continue

        if not directions:
            continue

        cand = directions[: max(1, int(alternatives))]
        ratios_all: list[float] = []
        viable_count = 0
        for r in cand:
            _, _, _, ratio, _, _ = _route_metrics_from_google(r)
            ratios_all.append(float(ratio))
            if _blocked_by_segment(r, blocked_list) is None:
                viable_count += 1

        if isinstance(start, DestinationOut):
            start_corridor = str(start.label).strip() if start.label else "DESTINATION"
        else:
            start_corridor = _corridor_label(start)

        if isinstance(end, DestinationOut):
            end_corridor = str(end.label).strip() if end.label else "DESTINATION"
        else:
            end_corridor = _corridor_label(end)

        start_key = start.place_id if isinstance(start, DestinationOut) else str(start.id)
        key = f"{mode}:{start_key}->{end_corridor}"

        # Choose best variant based on mode (evacuation prefers highways and stability).
        if mode == "EVAC":
            last_poly = None
            ph = _route_polyline_history.get(key)
            if ph and len(ph) > 0:
                last_poly = ph[-1]

            def evac_score(r: dict[str, Any]) -> float:
                s = _evac_choice_score(r)
                poly = r.get("overview_polyline", {}).get("points")
                if last_poly and poly and poly != last_poly:
                    s += 300.0
                return s

            chosen_raw = min(cand, key=evac_score)
        else:
            # "Easiest" / preferred route: minimize congestion impact first, then traffic time.
            def easy_score(r: dict[str, Any]) -> tuple[float, int]:
                _, dur_s, dur_tr_s, ratio, _, _ = _route_metrics_from_google(r)
                traffic_s = int(dur_tr_s or dur_s)
                return (float(ratio), traffic_s)

            chosen_raw = min(cand, key=easy_score)

        chosen_poly = chosen_raw["overview_polyline"]["points"]
        conf = _confidence_score(key, ratios=ratios_all, chosen_polyline=chosen_poly, viable_count=viable_count)

        variants: list[RouteVariantOut] = []
        for idx, r in enumerate(cand[:3]):
            distance_m, duration_s, duration_traffic_s, ratio, extra_delay_min, summary = _route_metrics_from_google(r)
            blocked_by = _blocked_by_segment(r, blocked_list)
            variants.append(
                RouteVariantOut(
                    summary=summary,
                    distance_m=distance_m,
                    duration_s=duration_s,
                    duration_in_traffic_s=duration_traffic_s,
                    congestion_ratio=float(ratio),
                    extra_delay_min=float(extra_delay_min),
                    polyline=r["overview_polyline"]["points"],
                    label=f"R{idx + 1}",
                    severity=_severity(float(ratio), red=float(thresholds["red"]), yellow=float(thresholds["yellow"])),
                    confidence=float(conf),
                    blocked=blocked_by is not None,
                    blocked_by=blocked_by,
                    bottleneck=_bottleneck_hint(r),
                )
            )

        if not variants:
            continue

        worst = max(variants, key=lambda v: v.congestion_ratio)
        if mode == "EVAC":
            best_poly = chosen_poly
            best = next((v for v in variants if v.polyline == best_poly), variants[0])
        else:
            # Match easy_score() logic: lowest congestion first, then traffic time.
            best = min(
                variants,
                key=lambda v: (float(v.congestion_ratio), int(v.duration_in_traffic_s or v.duration_s)),
            )

        _route_history[key].append(float(best.congestion_ratio))
        _route_polyline_history[key].append(str(best.polyline))

        bundles.append(
            ODBundleOut(
                start=start,
                end=end,
                start_corridor=start_corridor,
                end_corridor=end_corridor,
                mode=mode,
                worst=worst,
                best=best,
                alternatives=variants,
            )
        )

    # Corridor aggregation based on worst route per OD bundle.
    by_corr: dict[str, list[RouteVariantOut]] = defaultdict(list)
    for b in bundles:
        corr_key = b.end_corridor if b.mode == "EVAC" else b.start_corridor
        by_corr[corr_key].append(b.worst)

    corridor_summaries: list[CorridorSummaryOut] = []
    for corr, vs in by_corr.items():
        if not vs:
            continue
        avg_ratio = sum(v.congestion_ratio for v in vs) / float(len(vs))
        avg_delay = sum(v.extra_delay_min for v in vs) / float(len(vs))
        corridor_summaries.append(
            CorridorSummaryOut(
                corridor=corr,
                severity=_severity(avg_ratio, red=float(thresholds["red"]), yellow=float(thresholds["yellow"])),
                avg_extra_delay_min=float(avg_delay),
                avg_congestion_ratio=float(avg_ratio),
            )
        )
    corridor_summaries.sort(key=lambda c: c.avg_congestion_ratio, reverse=True)

    # Top 10: dedupe by corridor corridor (start->end) keeping worst.
    worst_by_pair: dict[str, tuple[ODBundleOut, RouteVariantOut]] = {}
    for b in bundles:
        pair_key = f"{b.start_corridor} -> {b.end_corridor}"
        current = worst_by_pair.get(pair_key)
        if current is None or b.worst.congestion_ratio > current[1].congestion_ratio:
            worst_by_pair[pair_key] = (b, b.worst)

    def _top10_label(obj: LocationOut | DestinationOut, corridor_fallback: str) -> str:
        if isinstance(obj, DestinationOut):
            return str(obj.label).strip() if obj.label else (str(corridor_fallback).strip() if corridor_fallback else "DESTINATION")
        if obj.name and str(obj.name).strip():
            return str(obj.name).strip()
        if obj.zone and str(obj.zone).strip():
            return str(obj.zone).strip()
        return str(corridor_fallback).strip() if corridor_fallback else f"{round(float(obj.lat), 2)},{round(float(obj.lon), 2)}"

    top_items: list[TopRouteSummaryOut] = []
    for pair_key, (b, worst_v) in worst_by_pair.items():
        start_label = _top10_label(b.start, b.start_corridor)
        end_label = _top10_label(b.end, b.end_corridor)
        alt = None
        for v in sorted(b.alternatives, key=lambda x: x.congestion_ratio):
            if v.polyline != worst_v.polyline and not v.blocked:
                alt = v
                break
        top_items.append(
            TopRouteSummaryOut(
                start=start_label,
                end=end_label,
                severity=worst_v.severity,
                extra_delay_min=float(worst_v.extra_delay_min),
                congestion_ratio=float(worst_v.congestion_ratio),
                suggested_alternate=(alt.summary or alt.label) if alt else None,
                confidence=float(worst_v.confidence),
            )
        )

    top_items.sort(key=lambda x: x.congestion_ratio, reverse=True)
    top10 = top_items[:10]

    return ExcelRoutingResponse(
        generated_at=datetime.utcnow().isoformat(),
        mode=mode,
        thresholds=thresholds,
        destination=destination_out,
        routes=bundles,
        top10=top10,
        corridors=corridor_summaries,
    )


def _min_distance_to_path_m(lat: float, lon: float, path: list[tuple[float, float]]) -> float:
    best = float("inf")
    for plat, plon in path:
        d = _haversine_m(lat, lon, plat, plon)
        if d < best:
            best = d
    return best


@app.get("/congestion/route-points", response_model=list[RoutePointCongestion])
def congestion_points_for_route(
    origin_place_id: str = Query(...),
    destination_place_id: str = Query(...),
    radius_m: int = Query(250),
):
    origin = f"place_id:{origin_place_id}"
    destination = f"place_id:{destination_place_id}"

    directions = gmaps.directions(
        origin=origin,
        destination=destination,
        mode="driving",
        alternatives=True,
        departure_time="now",
        traffic_model="best_guess",
    )
    if not directions:
        return []

    with _db() as conn:
        loc_rows = conn.execute(
            "SELECT id, zone, name, lat, lon, created_at FROM locations"
        ).fetchall()
        locations = [LocationOut(**dict(r)) for r in loc_rows]

    matches: dict[int, RoutePointCongestion] = {}

    for r in directions[:3]:
        leg = r["legs"][0]
        duration_s = int(leg["duration"]["value"])
        duration_traffic_s = leg.get("duration_in_traffic", {}).get("value")
        duration_traffic_s = int(duration_traffic_s) if duration_traffic_s is not None else None

        if duration_traffic_s and duration_s > 0:
            congestion_ratio = max(0.0, (duration_traffic_s - duration_s) / duration_s)
        else:
            congestion_ratio = 0.0

        decoded: list[tuple[float, float]] = polyline.decode(r["overview_polyline"]["points"])
        for loc in locations:
            if _min_distance_to_path_m(loc.lat, loc.lon, decoded) <= float(radius_m):
                existing = matches.get(loc.id)
                if existing is None or congestion_ratio > existing.congestion_ratio:
                    matches[loc.id] = RoutePointCongestion(
                        location=loc,
                        matched_route_summary=r.get("summary"),
                        route_duration_s=duration_s,
                        route_duration_in_traffic_s=duration_traffic_s,
                        congestion_ratio=congestion_ratio,
                    )

    return sorted(matches.values(), key=lambda x: x.congestion_ratio, reverse=True)


@app.post("/mitigation", response_model=MitigationResponse)
def mitigation(req: MitigationRequest):
    top = req.congested_points[:8]
    lines: list[str] = []
    lines.append("Current congestion assessment")
    if req.route_summary:
        lines.append(f"Route: {req.route_summary}")
    lines.append(f"Overall congestion ratio (traffic vs normal): {req.congestion_ratio:.2f}")
    if not top:
        lines.append(
            "No congestion points matched your saved locations for this route. Consider increasing radius or uploading more points."
        )
    else:
        lines.append("Highest-risk points (near your route)")
        for i, p in enumerate(top, start=1):
            label = p.location.name or p.location.zone or f"ID {p.location.id}"
            z = f" ({p.location.zone})" if p.location.zone else ""
            lines.append(f"{i}. {label}{z} - congestion_ratio={p.congestion_ratio:.2f}")

    lines.append("\nMitigation / action plan")
    lines.append(
        "1) Avoid peak segments: reroute around the top 2-3 points if possible; choose alternative routes shown by Google Maps."
    )
    lines.append(
        "2) Stagger departures: if your operation allows, delay non-critical movement by 15-30 minutes and recheck."
    )
    lines.append(
        "3) Crowd/incident control: deploy marshals/traffic wardens near the top points; restrict lane merges; clear bottlenecks."
    )
    lines.append(
        "4) Communications: broadcast advisories with specific avoided zones and recommended alternatives."
    )
    lines.append(
        "5) Monitoring loop: refresh every 2-5 minutes; escalate if congestion_ratio stays >0.40 for >20 minutes."
    )
    if req.context:
        lines.append("\nOperator context")
        lines.append(req.context)

    return MitigationResponse(output="\n".join(lines))


def _route_to_out(r: dict[str, Any]) -> RouteOut:
    leg = r["legs"][0]
    duration_s = int(leg["duration"]["value"])
    duration_traffic_s = leg.get("duration_in_traffic", {}).get("value")
    duration_traffic_s = int(duration_traffic_s) if duration_traffic_s is not None else None
    if duration_traffic_s and duration_s > 0:
        ratio = max(0.0, (duration_traffic_s - duration_s) / duration_s)
    else:
        ratio = 0.0
    return RouteOut(
        summary=r.get("summary"),
        duration_s=duration_s,
        duration_in_traffic_s=duration_traffic_s,
        congestion_ratio=ratio,
        polyline=r["overview_polyline"]["points"],
    )


@app.get("/monitor/top", response_model=MonitorResponse)
def monitor_top_locations(
    limit: int = Query(10, ge=1, le=50),
    probe_m: int = Query(1200, ge=200, le=5000),
    threshold_ratio: float = Query(0.35, ge=0.0, le=5.0),
):
    with _db() as conn:
        loc_rows = conn.execute(
            "SELECT id, zone, name, lat, lon, created_at FROM locations ORDER BY id ASC LIMIT ?",
            (limit,),
        ).fetchall()
        locations = [LocationOut(**dict(r)) for r in loc_rows]

    items: list[MonitorItem] = []
    for loc in locations:
        # Probe route around the marker: go ~probe_m/2 north -> via marker -> ~probe_m/2 south.
        half = float(probe_m) / 2.0
        nlat, nlon = _offset_latlon(loc.lat, loc.lon, 0.0, half)
        slat, slon = _offset_latlon(loc.lat, loc.lon, 180.0, half)
        origin = f"{nlat},{nlon}"
        destination = f"{slat},{slon}"
        waypoint = f"via:{loc.lat},{loc.lon}"

        try:
            directions = gmaps.directions(
                origin=origin,
                destination=destination,
                mode="driving",
                alternatives=True,
                departure_time="now",
                traffic_model="best_guess",
                waypoints=[waypoint],
            )
        except Exception:
            continue

        if not directions:
            continue

        routes = [_route_to_out(r) for r in directions[:3]]
        best = min(routes, key=lambda x: x.duration_in_traffic_s or x.duration_s)
        status: Literal["ok", "congested"] = "congested" if best.congestion_ratio >= threshold_ratio else "ok"

        mitigation_text: str | None = None
        if status == "congested":
            # Build a short mitigation specific to the congested marker.
            label = loc.name or loc.zone or f"ID {loc.id}"
            base_s = int(best.duration_s)
            traffic_s = int(best.duration_in_traffic_s or best.duration_s)
            extra_min = max(0.0, float(traffic_s - base_s) / 60.0)

            alt = None
            for r in sorted(routes, key=lambda x: x.duration_in_traffic_s or x.duration_s):
                if r.polyline != best.polyline:
                    alt = r
                    break

            alt_line = "No better alternate found in top 3 routes."
            diversion_line = "Diversion: restrict new inflow through this point until ratio improves."
            if alt is not None:
                alt_traffic_s = int(alt.duration_in_traffic_s or alt.duration_s)
                delta_min = float(traffic_s - alt_traffic_s) / 60.0
                alt_line = (
                    f"Suggested alternate: {alt.summary or 'Alternate route'} "
                    f"(saves ~{max(0.0, delta_min):.0f} min vs current best-in-traffic)."
                )
                diversion_line = (
                    f"Diversion: avoid {label} area; divert approaching traffic via {alt.summary or 'the suggested alternate route'} "
                    f"(~{max(0.0, delta_min):.0f} min faster)."
                )

            mitigation_text = "\n".join(
                [
                    f"ALERT: Congestion detected near {label} (ID {loc.id})",
                    f"Coordinates: {loc.lat:.5f}, {loc.lon:.5f}",
                    f"Congestion ratio: {best.congestion_ratio:.2f}",
                    f"Travel time: normal ~{round(base_s/60)} min, traffic ~{round(traffic_s/60)} min (delay +{round(extra_min)} min)",
                    alt_line,
                    diversion_line,
                    "\nImmediate actions (next 0-30 min):",
                    "1) Reroute tactical traffic: divert around this point; prefer the suggested alternate if feasible.",
                    "2) Control the choke: manage merges/intersections; prevent lane-blocking and illegal parking.",
                    "3) Stagger flows: hold non-critical vehicles for 10-20 min; release in smaller batches.",
                    "4) Field response: deploy marshals, tow/incident response; clear any stalled vehicle/encroachment.",
                    "\nOperational notes:",
                    "- If ratio stays RED for >20 min, escalate (additional diversions + police support).",
                    "- Re-check every 2-5 min during peak (weather/incidents can change quickly).",
                ]
            )

        items.append(
            MonitorItem(
                location=loc,
                status=status,
                best_route=best,
                alternative_routes=[r for r in routes if r.polyline != best.polyline],
                mitigation=mitigation_text,
            )
        )

    # Rank by worst congestion first so UI can focus on top issues.
    items = sorted(items, key=lambda x: x.best_route.congestion_ratio, reverse=True)
    return MonitorResponse(
        generated_at=datetime.utcnow().isoformat(),
        threshold_ratio=float(threshold_ratio),
        items=items,
    )


@app.get("/{full_path:path}", include_in_schema=False)
def spa_fallback(full_path: str, request: Request):
    if not os.path.exists(_DIST_INDEX):
        raise HTTPException(status_code=404)

    if full_path.startswith(
        (
            "config",
            "excel",
            "locations",
            "monitor",
            "congestion",
            "get-routes",
            "mitigation",
            "docs",
            "openapi.json",
        )
    ):
        raise HTTPException(status_code=404)

    candidate = os.path.join(_DIST_DIR, full_path)
    if os.path.isfile(candidate):
        return FileResponse(candidate)
    return FileResponse(_DIST_INDEX)
