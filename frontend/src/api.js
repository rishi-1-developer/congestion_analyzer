let _tokenProvider = null;

export function setAuthTokenProvider(fn) {
  _tokenProvider = fn;
}

export async function fetchJson(url, options) {
  const headers = new Headers(options?.headers || undefined);
  if (_tokenProvider) {
    const token = await _tokenProvider();
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
  }

  const res = await fetch(url, { ...options, headers });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(text || `Request failed: ${res.status}`);
  }
  return res.json();
}

export function fetchLocations() {
  return fetchJson("/locations");
}

export async function uploadLocationsFile(file, { mode = "merge" } = {}) {
  const form = new FormData();
  form.append("file", file);
  const params = new URLSearchParams();
  params.set("mode", mode);
  return fetchJson(`/locations/upload?${params.toString()}`, {
    method: "POST",
    body: form
  });
}

export function fetchExcelRoutes({ destination, evacuation, blockedSegments, alternatives = 3 }) {
  const params = new URLSearchParams();
  params.set("alternatives", String(alternatives));

  if (destination?.place_id) {
    params.set("destination_place_id", destination.place_id);
    if (destination.label) params.set("destination_label", destination.label);
  }
  if (evacuation) params.set("evacuation", "true");
  if (blockedSegments?.trim()) params.set("blocked_segments", blockedSegments.trim());

  return fetchJson(`/excel/routes?${params.toString()}`);
}

export function fetchBestRoutes({ originPlaceId, destinationPlaceId }) {
  const params = new URLSearchParams();
  params.set("origin_place_id", originPlaceId);
  params.set("destination_place_id", destinationPlaceId);
  return fetchJson(`/get-routes?${params.toString()}`);
}

export function fetchCongestionRoutePoints({ originPlaceId, destinationPlaceId, radiusM = 250 }) {
  const params = new URLSearchParams();
  params.set("origin_place_id", originPlaceId);
  params.set("destination_place_id", destinationPlaceId);
  params.set("radius_m", String(radiusM));
  return fetchJson(`/congestion/route-points?${params.toString()}`);
}

export function fetchMitigation({ routeSummary, congestionRatio, congestedPoints, context = null }) {
  return fetchJson("/mitigation", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      route_summary: routeSummary ?? null,
      congestion_ratio: congestionRatio ?? 0,
      congested_points: Array.isArray(congestedPoints) ? congestedPoints : [],
      context
    })
  });
}

export function fetchMonitorTop({ limit = 10, thresholdRatio = 0.35, probeM = 1200 }) {
  const params = new URLSearchParams();
  params.set("limit", String(limit));
  params.set("threshold_ratio", String(thresholdRatio));
  params.set("probe_m", String(probeM));
  return fetchJson(`/monitor/top?${params.toString()}`);
}
