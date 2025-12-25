import React, { useEffect, useMemo, useRef, useState } from "react";
import { Autocomplete, GoogleMap, InfoWindow, Marker, Polyline, useLoadScript } from "@react-google-maps/api";
import {
  fetchBestRoutes,
  fetchCongestionRoutePoints,
  fetchExcelRoutes,
  fetchLocations,
  fetchMitigation,
  fetchMonitorTop,
  uploadLocationsFile,
  setAuthTokenProvider
} from "./api.js";
import { formatIso, severityColor } from "./utils.js";
import { getAccessToken, initAuth } from "./auth.js";

const LIBRARIES = ["places", "geometry"];

function SeverityLegend() {
  return (
    <div className="legend">
      <div className="dot" style={{ background: "#0aa84f" }} /> <span className="small">GREEN</span>
      <div className="dot" style={{ background: "#f6c400" }} /> <span className="small">YELLOW</span>
      <div className="dot" style={{ background: "#d10000" }} /> <span className="small">RED</span>
    </div>
  );
}

export default function App() {
  const [apiKey, setApiKey] = useState(null);
  const [cfgError, setCfgError] = useState(null);
  const [cfg, setCfg] = useState(null);
  const [authReady, setAuthReady] = useState(false);

  useEffect(() => {
    let cancelled = false;
    async function loadConfig() {
      try {
        const res = await fetch("/config");
        if (!res.ok) {
          throw new Error(`Config request failed: ${res.status}`);
        }
        const data = await res.json();
        if (!cancelled) setCfg(data || null);
        const key = data?.google_maps_js_key;
        if (!cancelled) setApiKey(key || null);

        // Auth is optional; if enabled in config, require login.
        try {
          await initAuth(data);
          setAuthTokenProvider(getAccessToken);
        } catch (e) {
          throw e;
        } finally {
          if (!cancelled) setAuthReady(true);
        }
      } catch (e) {
        if (!cancelled) setCfgError(String(e));
      }
    }
    loadConfig();
    return () => {
      cancelled = true;
    };
  }, []);

  if (cfgError) {
    return <div style={{ padding: 18 }}>Failed to load config: {cfgError}</div>;
  }

  if (apiKey === null) {
    return <div style={{ padding: 18 }}>Loading configuration...</div>;
  }

  if (cfg?.keycloak?.enabled && !authReady) {
    return <div style={{ padding: 18 }}>Authenticating…</div>;
  }

  if (!apiKey) {
    return (
      <div style={{ padding: 18 }}>
        <h3>Missing Google Maps API key</h3>
        <p>
          Set <code>GOOGLE_MAPS_JS_KEY</code> (Google Maps JavaScript API key) in the server environment.
        </p>
      </div>
    );
  }

  return <MainApp apiKey={apiKey} />;
}


function MainApp({ apiKey }) {
  const { isLoaded, loadError } = useLoadScript({
    googleMapsApiKey: apiKey,
    libraries: LIBRARIES
  });

  useEffect(() => {
    document.documentElement.dataset.theme = "light";
  }, []);

  const [mode, setMode] = useState("INFLOW"); // INFLOW | EVAC
  const [blockedSegments, setBlockedSegments] = useState("");
  const [destination, setDestination] = useState(null); // { place_id, label }

  const [originOd, setOriginOd] = useState(null); // { place_id, label }
  const [destinationOd, setDestinationOd] = useState(null); // { place_id, label }
  const [radiusM, setRadiusM] = useState(250);

  const [odRoutes, setOdRoutes] = useState([]);
  const [congestionPoints, setCongestionPoints] = useState([]);
  const [mitigationText, setMitigationText] = useState("");

  const [locationsFile, setLocationsFile] = useState(null);
  const locationsFileInputRef = useRef(null);

  const [excelData, setExcelData] = useState(null);
  const [monitorData, setMonitorData] = useState(null);
  const [locations, setLocations] = useState([]);

  const [showTraffic, setShowTraffic] = useState(true);
  const [showMonitorProbes, setShowMonitorProbes] = useState(true);
  const [showOdRoutes, setShowOdRoutes] = useState(true);
  const [showCongestionPoints, setShowCongestionPoints] = useState(true);

  const [opsOverlayOpen, setOpsOverlayOpen] = useState(false);
  const [mitigationOpen, setMitigationOpen] = useState(false);

  const [busyRefresh, setBusyRefresh] = useState(false);
  const [busyRouting, setBusyRouting] = useState(false);
  const [busyScan, setBusyScan] = useState(false);
  const [busyLocations, setBusyLocations] = useState(false);

  const [eventMsg, setEventMsg] = useState("");
  const eventTimerRef = useRef(null);

  const [alertPulse, setAlertPulse] = useState(false);
  const lastAlertKeyRef = useRef("");

  const [focusedPid, setFocusedPid] = useState(null); // "b:v"
  const [hover, setHover] = useState(null); // { position, html }

  const [lastUpdated, setLastUpdated] = useState(null);
  const [nextRefreshAt, setNextRefreshAt] = useState(0);
  const [countdown, setCountdown] = useState(0);

  const baselineRef = useRef({ top10: null, corridors: null });

  const mapRef = useRef(null);

  const trafficLayerRef = useRef(null);

  const defaultCenter = useMemo(() => ({ lat: 25.45, lng: 81.84 }), []);

  const [refreshEverySec, setRefreshEverySec] = useState(60);

  const thresholds = excelData?.thresholds || { red: 0.35, yellow: 0.15 };

  const alertItems = useMemo(() => {
    const items = Array.isArray(monitorData?.items) ? monitorData.items : [];
    const congested = items.filter((x) => x?.status === "congested");
    congested.sort((a, b) => (b?.best_route?.congestion_ratio || 0) - (a?.best_route?.congestion_ratio || 0));
    return congested;
  }, [monitorData]);

  function pushEvent(msg) {
    if (eventTimerRef.current) {
      clearTimeout(eventTimerRef.current);
      eventTimerRef.current = null;
    }
    setEventMsg(msg);
    eventTimerRef.current = setTimeout(() => {
      setEventMsg("");
      eventTimerRef.current = null;
    }, 2600);
  }

  const corridorPairToWorstPid = useMemo(() => {
    const m = new Map();
    const bundles = Array.isArray(excelData?.routes) ? excelData.routes : [];
    bundles.forEach((b, bIdx) => {
      const pairKey = `${b.start_corridor} -> ${b.end_corridor}`;
      const variants = Array.isArray(b.alternatives) ? b.alternatives : [];
      const worstPoly = b.worst?.polyline;
      const worstIdx = variants.findIndex((v) => v.polyline === worstPoly);
      if (worstIdx >= 0) m.set(pairKey, `${bIdx}:${worstIdx}`);
    });
    return m;
  }, [excelData]);

  async function refreshAll() {
    setBusyRefresh(true);
    try {
      const [locs, mon, excel] = await Promise.all([
        fetchLocations(),
        fetchMonitorTop({ limit: 10, thresholdRatio: 0.35, probeM: 1200 }),
        fetchExcelRoutes({
          destination,
          evacuation: mode === "EVAC",
          blockedSegments,
          alternatives: 3
        })
      ]);

      setLocations(Array.isArray(locs) ? locs : []);
      setMonitorData(mon);
      setExcelData(excel);

      setLastUpdated(excel?.generated_at || new Date().toISOString());
      const nr = Date.now() + refreshEverySec * 1000;
      setNextRefreshAt(nr);

      if (!blockedSegments?.trim()) {
        baselineRef.current = {
          top10: excel?.top10 || null,
          corridors: excel?.corridors || null
        };
      }

      pushEvent("Live data updated");
    } catch (e) {
      // Keep UI stable; errors can happen if key missing, quota, etc.
      // eslint-disable-next-line no-console
      console.error(e);
    } finally {
      setBusyRefresh(false);
    }
  }

  async function refreshLocationsOnly() {
    try {
      const locs = await fetchLocations();
      setLocations(Array.isArray(locs) ? locs : []);
    } catch (e) {
      // eslint-disable-next-line no-console
      console.error(e);
    }
  }

  async function runOdRoutingOnce() {
    if (!originOd?.place_id || !destinationOd?.place_id) return;
    setBusyRouting(true);
    try {
      const data = await fetchBestRoutes({
        originPlaceId: originOd.place_id,
        destinationPlaceId: destinationOd.place_id
      });
      const routes = Array.isArray(data?.all_routes) ? data.all_routes : [];
      setOdRoutes(routes);
      pushEvent(routes.length ? "Route computed" : "No routes returned");
    } catch (e) {
      // eslint-disable-next-line no-console
      console.error(e);
    } finally {
      setBusyRouting(false);
    }
  }

  async function runCongestionScanOnce() {
    if (!originOd?.place_id || !destinationOd?.place_id) return;
    setBusyScan(true);
    try {
      setMitigationText("");
      const points = await fetchCongestionRoutePoints({
        originPlaceId: originOd.place_id,
        destinationPlaceId: destinationOd.place_id,
        radiusM
      });
      const pts = Array.isArray(points) ? points : [];
      setCongestionPoints(pts);

      if (pts.length > 0) {
        const overall = pts[0]?.congestion_ratio ?? 0;
        const routeSummary = pts[0]?.matched_route_summary ?? null;
        const mit = await fetchMitigation({
          routeSummary,
          congestionRatio: overall,
          congestedPoints: pts,
          context: null
        });
        setMitigationText(mit?.output || "");
      }

      pushEvent(pts.length ? "Congestion scan complete" : "No congestion points found");
    } catch (e) {
      // eslint-disable-next-line no-console
      console.error(e);
    } finally {
      setBusyScan(false);
    }
  }

  async function uploadLocations() {
    if (!locationsFile) return;
    try {
      await uploadLocationsFile(locationsFile, { mode: "merge" });
      setLocationsFile(null);
      await refreshLocationsOnly();
    } catch (e) {
      // eslint-disable-next-line no-console
      console.error(e);
    }
  }

  async function uploadOrUpdateLocations() {
    setBusyLocations(true);
    try {
      if (locationsFile) {
        await uploadLocations();
        pushEvent("Locations updated");
      } else {
        await refreshLocationsOnly();
        pushEvent("Locations refreshed");
      }
    } finally {
      setBusyLocations(false);
    }
  }

  useEffect(() => {
    if (mitigationText?.trim()) {
      setMitigationOpen(true);
    }
  }, [mitigationText]);

  useEffect(() => {
    const key = (alertItems || [])
      .slice(0, 6)
      .map((x) => String(x?.location?.id ?? x?.location?.name ?? ""))
      .join("|");
    if (!key) return;
    if (key !== lastAlertKeyRef.current) {
      lastAlertKeyRef.current = key;
      setAlertPulse(true);
      const t = setTimeout(() => setAlertPulse(false), 900);
      return () => clearTimeout(t);
    }
  }, [alertItems]);

  useEffect(() => {
    refreshAll();
    const t = setInterval(refreshAll, refreshEverySec * 1000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, destination?.place_id, blockedSegments, refreshEverySec]);

  useEffect(() => {
    const t = setInterval(() => {
      if (!nextRefreshAt) return;
      const left = Math.max(0, Math.round((nextRefreshAt - Date.now()) / 1000));
      setCountdown(left);
    }, 500);
    return () => clearInterval(t);
  }, [nextRefreshAt]);

  const bundles = Array.isArray(excelData?.routes) ? excelData.routes : [];
  const top10 = Array.isArray(excelData?.top10) ? excelData.top10 : [];
  const corridors = Array.isArray(excelData?.corridors) ? excelData.corridors : [];

  const baselineTop10 = baselineRef.current.top10;
  const baselineCorridors = baselineRef.current.corridors;

  function fitToPolylines() {
    if (!window.google || !mapRef.current) return;
    const bounds = new window.google.maps.LatLngBounds();
    let any = false;
    bundles.forEach((b) => {
      (b.alternatives || []).forEach((v) => {
        const path = window.google.maps.geometry.encoding.decodePath(v.polyline);
        path.forEach((p) => bounds.extend(p));
        any = true;
      });
    });
    if (any) mapRef.current.fitBounds(bounds);
  }

  useEffect(() => {
    if (!isLoaded) return;
    fitToPolylines();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isLoaded, excelData?.generated_at]);

  useEffect(() => {
    if (!isLoaded || !mapRef.current || !window.google) return;
    if (!trafficLayerRef.current) {
      trafficLayerRef.current = new window.google.maps.TrafficLayer();
    }
    trafficLayerRef.current.setMap(showTraffic ? mapRef.current : null);
  }, [isLoaded, showTraffic]);

  const locationSeverityById = useMemo(() => {
    const m = new Map();
    const redThreshold = 0.35;
    const yellowThreshold = 0.15;
    const items = Array.isArray(monitorData?.items) ? monitorData.items : [];
    items.forEach((it) => {
      const id = it?.location?.id;
      if (!id) return;
      const r = it?.best_route?.congestion_ratio ?? 0;
      const sev = r >= redThreshold ? "RED" : r >= yellowThreshold ? "YELLOW" : "GREEN";
      m.set(id, sev);
    });
    return m;
  }, [monitorData]);

  if (loadError) {
    return <div style={{ padding: 18 }}>Failed to load Google Maps: {String(loadError)}</div>;
  }

  return (
    <div className="shell">
      <div className="mapWrap">
        {isLoaded && (
          <GoogleMap
            center={defaultCenter}
            zoom={13}
            mapContainerStyle={{ width: "100%", height: "100%" }}
            options={{
              fullscreenControl: false,
              mapTypeControl: false,
              streetViewControl: false,
              clickableIcons: false,
              gestureHandling: "greedy",
              styles: [
                { featureType: "poi", stylers: [{ visibility: "off" }] },
                { featureType: "transit", stylers: [{ visibility: "off" }] }
              ]
            }}
            onLoad={(m) => {
              mapRef.current = m;
            }}
          >
            {locations.map((loc) => (
              <Marker
                key={loc.id}
                position={{ lat: loc.lat, lng: loc.lon }}
                title={`${loc.name || ""}${loc.zone ? ` (${loc.zone})` : ""}`}
                options={(() => {
                  const sev = locationSeverityById.get(loc.id);
                  if (!sev || !window.google) return undefined;
                  const fill = sev === "RED" ? "#ff2d2d" : sev === "YELLOW" ? "#f6c400" : "#1aa64a";
                  return {
                    icon: {
                      path: window.google.maps.SymbolPath.CIRCLE,
                      scale: 7,
                      fillColor: fill,
                      fillOpacity: 1,
                      strokeColor: "#111",
                      strokeWeight: 1
                    }
                  };
                })()}
              />
            ))}

            {showCongestionPoints &&
              congestionPoints.map((p, idx) => {
                const loc = p.location;
                if (!loc) return null;
                const ratio = Math.max(0, Math.min(1, p.congestion_ratio ?? 0));
                const red = Math.round(255 * ratio);
                const green = Math.round(200 * (1 - ratio));
                const color = `rgb(${red},${green},0)`;
                return (
                  <Marker
                    key={`cp:${loc.id}:${idx}`}
                    position={{ lat: loc.lat, lng: loc.lon }}
                    label={String(idx + 1)}
                    options={window.google ? {
                      icon: {
                        path: window.google.maps.SymbolPath.CIRCLE,
                        scale: 8,
                        fillColor: color,
                        fillOpacity: 1,
                        strokeColor: "#111",
                        strokeWeight: 1
                      }
                    } : undefined}
                  />
                );
              })}

            {bundles.map((b, bIdx) => {
              const variants = Array.isArray(b.alternatives) ? b.alternatives : [];
              const bestPoly = b.best?.polyline;
              const worstPoly = b.worst?.polyline;

              return variants.map((v, vIdx) => {
                const pid = `${bIdx}:${vIdx}`;
                const isBest = bestPoly && v.polyline === bestPoly;
                const dashed = (!isBest) || v.blocked;
                const stroke = v.blocked ? "#6b7280" : severityColor(v.severity);

                const anyFocus = !!focusedPid;
                const isFocus = focusedPid === pid;

                const baseWeight = isBest ? 6 : 4;
                const baseOpacity = isBest ? 0.9 : 0.7;

                const strokeOpacity = !anyFocus ? baseOpacity : isFocus ? 0.95 : 0.08;
                const strokeWeight = !anyFocus ? baseWeight : isFocus ? baseWeight + 2 : 3;

                const icons = dashed
                  ? [
                      {
                        icon: {
                          path: "M 0,-1 0,1",
                          strokeOpacity: 1,
                          scale: 3
                        },
                        offset: "0",
                        repeat: "18px"
                      }
                    ]
                  : undefined;

                return (
                  <Polyline
                    key={pid}
                    path={window.google.maps.geometry.encoding.decodePath(v.polyline)}
                    options={{
                      strokeColor: stroke,
                      strokeOpacity,
                      strokeWeight,
                      icons,
                      clickable: true,
                      zIndex: isBest ? 3 : 2
                    }}
                    onMouseOver={(e) => {
                      const km = Math.round((v.distance_m || 0) / 100) / 10;
                      const delay = Math.round(v.extra_delay_min || 0);
                      const bottleneck = v.bottleneck || "-";
                      const blocked = v.blocked ? `YES (${v.blocked_by || ""})` : "NO";
                      const title = excelData?.mode === "EVAC" ? "EVACUATION ROUTE" : "ROUTE";

                      const html = (
                        `<div style="min-width:240px;">` +
                        `<b>${title} ${bIdx + 1}-${v.label}</b><br/>` +
                        `<b>${b.start_corridor} → ${b.end_corridor}</b><br/>` +
                        `severity: <b style="color:${stroke};">${v.severity}</b> | confidence: ${Math.round(v.confidence || 0)}%<br/>` +
                        `distance: ${km} km | delay: +${delay} min | ratio: ${(v.congestion_ratio || 0).toFixed(2)}<br/>` +
                        `bottleneck: ${bottleneck}<br/>` +
                        `blocked: ${blocked}` +
                        `</div>`
                      );

                      setHover({ position: e.latLng, html });
                    }}
                    onMouseOut={() => setHover(null)}
                    onClick={() => setFocusedPid(pid)}
                  />
                );
              });
            })}

            {showMonitorProbes &&
              (Array.isArray(monitorData?.items) ? monitorData.items : []).flatMap((it, itIdx) => {
                const best = it?.best_route;
                const alts = Array.isArray(it?.alternative_routes) ? it.alternative_routes : [];
                const routes = [best, ...alts].filter(Boolean);
                const locId = it?.location?.id || itIdx;

                const redThreshold = 0.35;
                const yellowThreshold = 0.15;
                const rr = best?.congestion_ratio ?? 0;
                const routeSeverity = rr >= redThreshold ? "RED" : rr >= yellowThreshold ? "YELLOW" : "GREEN";

                return routes.map((r, rIdx) => {
                  const isBest = r?.polyline && best?.polyline && r.polyline === best.polyline;
                  const stroke = routeSeverity === "RED"
                    ? "#d10000"
                    : routeSeverity === "YELLOW"
                      ? "#f6c400"
                      : isBest
                        ? "#0aa84f"
                        : "#3b82f6";
                  const weight = isBest ? 5 : 3;

                  return (
                    <Polyline
                      key={`mon:${locId}:${rIdx}`}
                      path={window.google.maps.geometry.encoding.decodePath(r.polyline)}
                      options={{
                        strokeColor: stroke,
                        strokeOpacity: 0.55,
                        strokeWeight: weight,
                        clickable: false,
                        zIndex: 1
                      }}
                    />
                  );
                });
              })}

            {showOdRoutes &&
              (() => {
                const routes = Array.isArray(odRoutes) ? odRoutes : [];
                if (routes.length === 0) return null;
                const redThreshold = 0.35;
                const yellowThreshold = 0.15;

                const normalized = routes
                  .filter((r) => r?.polyline)
                  .map((r) => {
                    const base = r.duration_s || 0;
                    const traffic = (r.duration_in_traffic_s ?? r.duration_s ?? 0);
                    const ratio = base > 0 ? Math.max(0, (traffic - base) / base) : 0;
                    return { ...r, _traffic: traffic, _ratio: ratio };
                  })
                  .sort((a, b) => (a._traffic - b._traffic));

                const best = normalized[0];

                return normalized.slice(0, 3).map((r, idx) => {
                  const isBest = best?.polyline && r.polyline === best.polyline;
                  const sev = r._ratio >= redThreshold ? "RED" : r._ratio >= yellowThreshold ? "YELLOW" : "GREEN";
                  const stroke = severityColor(sev);
                  const weight = isBest ? 7 : 5;
                  return (
                    <Polyline
                      key={`od:${idx}`}
                      path={window.google.maps.geometry.encoding.decodePath(r.polyline)}
                      options={{
                        strokeColor: stroke,
                        strokeOpacity: 0.9,
                        strokeWeight: weight,
                        clickable: false,
                        zIndex: 4
                      }}
                    />
                  );
                });
              })()}

            {hover && (
              <InfoWindow position={hover.position} onCloseClick={() => setHover(null)}>
                <div dangerouslySetInnerHTML={{ __html: hover.html }} />
              </InfoWindow>
            )}
          </GoogleMap>
        )}
      </div>

      <div className="hudTop">
        <div className="group">
          <div className="chip">
            <div className="small">Status</div>
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <div style={{ fontWeight: 900 }}>LIVE</div>
              <div className="badge live">AI‑ASSIST</div>
              <button className="btn tiny" onClick={() => setOpsOverlayOpen(true)}>
                Ops
              </button>
            </div>
            <div className="small">Updated: {formatIso(lastUpdated)}</div>
          </div>
        </div>

        <div className="group locationsGroup">
          <div className="chip">
            <div className="small">Locations</div>
            <div className="topLocationsRow">
              <input
                ref={locationsFileInputRef}
                className="fileInputHidden"
                type="file"
                accept=".csv,.xlsx,.xlsm"
                onChange={(e) => setLocationsFile(e.target.files?.[0] || null)}
              />
              <button className="btn" onClick={() => locationsFileInputRef.current?.click()}>
                Choose File
              </button>
              <div className={`filePill ${locationsFile ? "has" : ""}`}>
                <div className="name">{locationsFile?.name || "No file selected"}</div>
                {locationsFile ? (
                  <button
                    className="btn tiny"
                    onClick={() => {
                      setLocationsFile(null);
                      if (locationsFileInputRef.current) locationsFileInputRef.current.value = "";
                    }}
                    title="Clear"
                  >
                    Clear
                  </button>
                ) : null}
              </div>
              <button className="btn" onClick={uploadOrUpdateLocations} disabled={busyLocations}>
                {busyLocations ? <span className="spinner" /> : null}
                Upload/Update
              </button>
            </div>
          </div>
        </div>

        <div className="group refreshGroup">
          <div className="chip" style={{ display: "flex", gap: 12, alignItems: "center" }}>
            <div style={{ display: "flex", gap: 10, alignItems: "baseline" }}>
              <div className="small" style={{ fontWeight: 900 }}>
                Next
              </div>
              <div style={{ fontWeight: 900, fontSize: 14 }}>{countdown}s</div>
              {busyRefresh ? <span className="spinner" /> : null}
            </div>
            <div style={{ width: 1, height: 20, background: "rgba(15, 23, 42, 0.12)" }} />
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <div className="small" style={{ fontWeight: 900 }}>
                Interval
              </div>
              <select
                className="select"
                value={String(refreshEverySec)}
                onChange={(e) => setRefreshEverySec(parseInt(e.target.value, 10) || 60)}
              >
                <option value="15">15s</option>
                <option value="30">30s</option>
                <option value="60">60s</option>
                <option value="120">2m</option>
                <option value="300">5m</option>
              </select>
            </div>
            <SeverityLegend />
          </div>
        </div>
      </div>

      <div className="hudLeft">
        <div className="card">
          <div className="cardHeader">
            <h2>Controls</h2>
            <div className="small">no scroll • rapid ops</div>
            <button className="btn tiny" onClick={() => setMitigationOpen((v) => !v)}>
              {mitigationOpen ? "Hide" : "Mitigation"}
            </button>
          </div>

          <div style={{ marginBottom: 12 }}>
            <div className="small" style={{ marginBottom: 6, fontWeight: 800 }}>
              Routing (Origin → Destination)
            </div>
            {isLoaded ? (
              <ODPicker
                origin={originOd}
                destination={destinationOd}
                onOrigin={setOriginOd}
                onDestination={setDestinationOd}
                onClear={() => {
                  setOriginOd(null);
                  setDestinationOd(null);
                  setOdRoutes([]);
                  setCongestionPoints([]);
                  setMitigationText("");
                }}
              />
            ) : (
              <div className="small">Loading Places…</div>
            )}
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
              <button
                className="btn"
                onClick={runOdRoutingOnce}
                disabled={busyRouting || !originOd?.place_id || !destinationOd?.place_id}
              >
                {busyRouting ? <span className="spinner" /> : null}
                Find Route
              </button>
              <button className={`btn ${showOdRoutes ? "active" : ""}`} onClick={() => setShowOdRoutes((v) => !v)}>
                OD Overlay
              </button>
            </div>
          </div>

          <div className="kv" style={{ marginBottom: 10 }}>
            <div>
              <div className="small">Thresholds</div>
              <div style={{ fontWeight: 900 }}>
                RED ≥ {thresholds.red} | YELLOW ≥ {thresholds.yellow}
              </div>
            </div>
            <div>
              <div className="small">What-if</div>
              <div style={{ fontWeight: 900 }}>{blockedSegments?.trim() ? "ACTIVE" : "OFF"}</div>
            </div>
          </div>

          {isLoaded ? (
            <DestinationPicker
              disabled={false}
              onSelect={(p) => setDestination(p)}
              onClear={() => setDestination(null)}
            />
          ) : (
            <div>
              <div className="small" style={{ marginBottom: 6, fontWeight: 800 }}>
                Destination (for Fan‑In / Evac)
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <input
                  className="input"
                  value={""}
                  onChange={() => {}}
                  placeholder="Loading Google Maps…"
                  disabled
                />
                <button className="btn" disabled>
                  Clear
                </button>
              </div>
            </div>
          )}

          <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
            <input
              className="input"
              value={blockedSegments}
              onChange={(e) => setBlockedSegments(e.target.value)}
              placeholder="Blacklist segments (comma separated)"
            />
            <button className="btn" onClick={() => setBlockedSegments("")}>Clear</button>
          </div>

          <div className="small" style={{ marginTop: 8 }}>
            Tip: click a route in Top‑10 / Routes to focus it.
          </div>
        </div>

        {mitigationOpen ? (
          <div className={`card ${mitigationText?.trim() ? "" : "compact"}`}>
            <div className="cardHeader">
              <h2>Mitigation / Action Plan</h2>
              <div className="small">AI generated</div>
              <button className="btn tiny" onClick={() => setMitigationOpen(false)}>
                Collapse
              </button>
            </div>
            {mitigationText?.trim() ? (
              <textarea className="textarea" value={mitigationText} readOnly />
            ) : (
              <div className="small">Run a Congestion Scan to generate actions.</div>
            )}
          </div>
        ) : null}

        <div className="card compact" style={{ marginTop: "auto" }}>
          <div className="cardHeader">
            <h2>Congestion</h2>
            <div className="small">bottom-left</div>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <input
              className="input"
              style={{ width: 110 }}
              type="number"
              value={radiusM}
              onChange={(e) => setRadiusM(parseInt(e.target.value || "0", 10) || 0)}
              placeholder="Radius m"
            />
            <button
              className="btn"
              onClick={runCongestionScanOnce}
              disabled={busyScan || !originOd?.place_id || !destinationOd?.place_id}
            >
              {busyScan ? <span className="spinner" /> : null}
              Scan Points
            </button>
            <button className={`btn ${showCongestionPoints ? "active" : ""}`} onClick={() => setShowCongestionPoints((v) => !v)}>
              Points
            </button>
          </div>
        </div>

        <div className="hudSpacer" />
      </div>

      <div className="hudRight">
        <div className="card">
          <div className="cardHeader">
            <h2>AI Alerts</h2>
            <div className="small">auto‑ranked</div>
            <div className={`pulseDot ${alertPulse ? "on" : ""}`} />
          </div>

          {alertItems.length === 0 && <div className="small">No active congestion alerts.</div>}

          {alertItems.slice(0, 4).map((it, idx) => {
            const r = it.best_route?.congestion_ratio || 0;
            const sev = r >= 0.35 ? "RED" : r >= 0.15 ? "YELLOW" : "GREEN";
            const color = severityColor(sev);
            const label = it.location?.name || it.location?.zone || `ID ${it.location?.id}`;
            const delayMin = Math.max(0, Math.round(((it.best_route?.duration_in_traffic_s || 0) - (it.best_route?.duration_s || 0)) / 60));
            return (
              <div key={it.location?.id || idx} className="row" style={{ cursor: "default" }}>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 900, fontSize: 13, marginBottom: 3, color }}>
                    {idx + 1}. {label}
                  </div>
                  <div className="small">ratio {r.toFixed(2)} | delay +{delayMin} min</div>
                </div>
                <div className="badge" style={{ color }}>{sev}</div>
              </div>
            );
          })}
        </div>

        <div className="card">
          <div className="cardHeader">
            <h2>Congestion Points</h2>
            <div className="small">route‑matched</div>
          </div>

          {congestionPoints.length === 0 && <div className="small">No points loaded.</div>}

          {congestionPoints.slice(0, 6).map((p, idx) => {
            const loc = p.location;
            const label = loc?.name || loc?.zone || `ID ${loc?.id}`;
            const ratio = (p.congestion_ratio ?? 0).toFixed(2);
            const color = severityColor(
              (p.congestion_ratio ?? 0) >= 0.35 ? "RED" : (p.congestion_ratio ?? 0) >= 0.15 ? "YELLOW" : "GREEN"
            );
            return (
              <div key={`cpRow:${loc?.id || idx}`} className="row">
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 900, fontSize: 13, marginBottom: 3 }}>
                    {idx + 1}. {label}
                  </div>
                  <div className="small">
                    ratio <span style={{ color, fontWeight: 900 }}>{ratio}</span> | zone {loc?.zone || "-"}
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        <div className="card">
          <div className="cardHeader">
            <h2>Top Corridors</h2>
            <div className="small">tap to focus</div>
          </div>

          {top10.length === 0 && <div className="small">No routes yet.</div>}

          {top10.slice(0, 6).map((t, idx) => {
            const color = severityColor(t.severity);
            const pairKey = `${t.start} -> ${t.end}`;

            let delta = null;
            if (blockedSegments?.trim() && Array.isArray(baselineTop10)) {
              const b = baselineTop10.find((x) => x.start === t.start && x.end === t.end);
              if (b) {
                const d = (t.congestion_ratio || 0) - (b.congestion_ratio || 0);
                delta = `${d >= 0 ? "+" : ""}${d.toFixed(2)}`;
              }
            }

            return (
              <div
                key={pairKey}
                className="row"
                onClick={() => {
                  const pid = corridorPairToWorstPid.get(pairKey);
                  if (pid) setFocusedPid(pid);
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 900, fontSize: 13, color, marginBottom: 4 }}>
                    {idx + 1}. {t.start} → {t.end}
                  </div>
                  <div className="small">
                    delay +{Math.round(t.extra_delay_min || 0)} min | ratio {(t.congestion_ratio || 0).toFixed(2)}
                    {delta ? ` | Δ ${delta}` : ""}
                  </div>
                  <div className="small">alt: {t.suggested_alternate || "-"}</div>
                </div>
                <div style={{ textAlign: "right" }}>
                  <div className="badge" style={{ color, borderColor: "rgba(255,255,255,0.2)" }}>
                    {t.severity}
                  </div>
                  <div className="small" style={{ marginTop: 6 }}>
                    {Math.round(t.confidence || 0)}%
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        <div className="hudSpacer" />
      </div>

      <div className="brandStamp">
        <div className="logoMark" />
        <div className="brandTitle">
          <div className="name">BitLens Solutions</div>
          <div className="tag">ANALYZING TOMORROW</div>
        </div>
      </div>

      {eventMsg ? <div className="eventToast">{eventMsg}</div> : null}

      {opsOverlayOpen ? (
        <div className="overlayBackdrop" onClick={() => setOpsOverlayOpen(false)}>
          <div className="overlayPanel" onClick={(e) => e.stopPropagation()}>
            <div className="overlayHeader">
              <div style={{ fontWeight: 900 }}>Ops & Monitoring</div>
              <button className="btn tiny" onClick={() => setOpsOverlayOpen(false)}>
                Close
              </button>
            </div>
            <div className="overlayBody">
              <div className="overlaySection">
                <div className="small" style={{ fontWeight: 900, marginBottom: 8 }}>
                  Ops
                </div>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <button className={`btn ${mode === "INFLOW" ? "active" : ""}`} onClick={() => setMode("INFLOW")}>
                    Inflow
                  </button>
                  <button className={`btn ${mode === "EVAC" ? "active" : ""}`} onClick={() => setMode("EVAC")}>
                    Evac
                  </button>
                  <button className="btn" onClick={() => setFocusedPid(null)}>
                    Clear Focus
                  </button>
                </div>
              </div>

              <div className="overlaySection">
                <div className="small" style={{ fontWeight: 900, marginBottom: 8 }}>
                  Monitoring
                </div>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <button className={`btn ${showTraffic ? "active" : ""}`} onClick={() => setShowTraffic((v) => !v)}>
                    Traffic
                  </button>
                  <button className={`btn ${showMonitorProbes ? "active" : ""}`} onClick={() => setShowMonitorProbes((v) => !v)}>
                    Probes
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function ODPicker({ origin, destination, onOrigin, onDestination, onClear }) {
  return (
    <div className="odPicker">
      <PlacePicker placeholder="Origin" value={origin?.label || ""} onSelect={onOrigin} />
      <PlacePicker placeholder="Destination" value={destination?.label || ""} onSelect={onDestination} />
      <button className="btn" onClick={onClear}>
        Clear
      </button>
    </div>
  );
}

function PlacePicker({ placeholder, value, onSelect }) {
  const [ac, setAc] = useState(null);
  const [text, setText] = useState(value || "");

  useEffect(() => {
    setText(value || "");
  }, [value]);

  return (
    <Autocomplete
      onLoad={(a) => setAc(a)}
      onPlaceChanged={() => {
        if (!ac) return;
        const p = ac.getPlace();
        const placeId = p?.place_id;
        if (!placeId) return;
        const label = p?.name || p?.formatted_address || placeholder;
        setText(label);
        onSelect({ place_id: placeId, label });
      }}
    >
      <input
        className="input"
        style={{ width: 150 }}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={placeholder}
      />
    </Autocomplete>
  );
}

function DestinationPicker({ disabled, onSelect, onClear }) {
  const [ac, setAc] = useState(null);
  const [value, setValue] = useState("");

  return (
    <div>
      <div className="small" style={{ marginBottom: 6, fontWeight: 800 }}>
        Destination (for Fan‑In / Evac)
      </div>
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <Autocomplete
          onLoad={(a) => setAc(a)}
          onPlaceChanged={() => {
            if (!ac) return;
            const p = ac.getPlace();
            const placeId = p?.place_id;
            if (!placeId) return;
            const label = p?.name || p?.formatted_address || "Destination";
            setValue(label);
            onSelect({ place_id: placeId, label });
          }}
        >
          <input
            className="input"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder="Search destination…"
            disabled={disabled}
          />
        </Autocomplete>
        <button
          className="btn"
          onClick={() => {
            setValue("");
            onClear();
          }}
        >
          Clear
        </button>
      </div>
    </div>
  );
}
