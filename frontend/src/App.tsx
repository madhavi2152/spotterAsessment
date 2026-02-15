import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import Map, { Layer, Marker, Source } from "react-map-gl/maplibre";

import { Card } from "./components/Card";
import { apiGet, apiPost, getApiBase } from "./lib/api";
import type { LineString } from "./lib/geojson";
import { boundsOfLineString } from "./lib/geojson";

function App() {
  const [apiOk, setApiOk] = useState<boolean | null>(null);
  const [apiErr, setApiErr] = useState<string | null>(null);
  const [planErr, setPlanErr] = useState<string | null>(null);
  const [routeLine, setRouteLine] = useState<LineString | null>(null);
  const [routeInfo, setRouteInfo] = useState<{ distanceMiles: number; durationHours: number } | null>(null);
  const [points, setPoints] = useState<{ current: [number, number]; pickup: [number, number]; dropoff: [number, number] } | null>(
    null,
  );
  const [hos, setHos] = useState<{
    segments: Array<{ start: string; end: string; status: "off" | "sb" | "driving" | "on"; label: string; durationHours: number }>;
    stops: Array<{ at: string; kind: string; label: string }>;
    eldSheets: Array<{ day: string; imageUrl: string }>;
    cycleUsedStart: number;
    cycleUsedEnd: number;
    notes: string[];
  } | null>(null);

  const schema = useMemo(
    () =>
      z.object({
        currentLocation: z.string().min(3, "Enter a city/state or address"),
        pickupLocation: z.string().min(3, "Enter a city/state or address"),
        dropoffLocation: z.string().min(3, "Enter a city/state or address"),
        currentCycleUsedHrs: z.coerce.number().min(0).max(70),
      }),
    [],
  );

  type FormValues = z.infer<typeof schema>;

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      currentLocation: "",
      pickupLocation: "",
      dropoffLocation: "",
      currentCycleUsedHrs: 0,
    },
  });

  useEffect(() => {
    (async () => {
      try {
        setApiErr(null);
        const data = await apiGet<{ ok: boolean }>("/api/health/");
        setApiOk(Boolean(data.ok));
      } catch (e) {
        setApiOk(false);
        setApiErr(e instanceof Error ? e.message : String(e));
      }
    })();
  }, []);

  const onSubmit = async (values: FormValues) => {
    type ApiResp = {
      ok: boolean;
      geocoded: {
        current: { lat: number; lon: number; label: string };
        pickup: { lat: number; lon: number; label: string };
        dropoff: { lat: number; lon: number; label: string };
      };
      route: {
        distanceMiles: number;
        durationHours: number;
        legs: Array<{ geometry: LineString }>;
      };
      hos: {
        segments: Array<{ start: string; end: string; status: "off" | "sb" | "driving" | "on"; label: string; durationHours: number }>;
        stops: Array<{ at: string; kind: string; label: string }>;
        eldSheets: Array<{ day: string; imageUrl: string }>;
        cycleUsedStart: number;
        cycleUsedEnd: number;
        notes: string[];
      };
    };

    setPlanErr(null);
    let resp: ApiResp;
    try {
      resp = await apiPost<ApiResp>("/api/plan-trip/", values);
    } catch (e) {
      setPlanErr(e instanceof Error ? e.message : String(e));
      return;
    }
    if (!resp.ok) {
      setPlanErr("Trip planning failed (ok=false).");
      return;
    }

    // Merge leg geometries into one line (simple concat; OK for visualization)
    const coords: [number, number][] = [];
    for (const leg of resp.route.legs) {
      const c = leg.geometry.coordinates;
      for (let i = 0; i < c.length; i++) {
        // avoid duplicating join point
        if (coords.length > 0 && i === 0) continue;
        coords.push(c[i]);
      }
    }
    setRouteLine({ type: "LineString", coordinates: coords });
    setRouteInfo({ distanceMiles: resp.route.distanceMiles, durationHours: resp.route.durationHours });
    setPoints({
      current: [resp.geocoded.current.lon, resp.geocoded.current.lat],
      pickup: [resp.geocoded.pickup.lon, resp.geocoded.pickup.lat],
      dropoff: [resp.geocoded.dropoff.lon, resp.geocoded.dropoff.lat],
    });
    setHos(resp.hos);
  };

  return (
    <div className="appShell">
      <div className="container">
        <div className="topbar">
          <div className="brand">
            <div className="brandTitle">Spotter • Trip Planner + ELD Logs</div>
            <div className="brandSub">Django API + React UI • HOS (property-carrying, 70/8)</div>
          </div>
          <div className="pill" title={apiErr || undefined}>
            <span className={`pillDot ${apiOk ? "ok" : ""}`} />
            API: {apiOk === null ? "checking…" : apiOk ? "connected" : "offline"}
          </div>
        </div>

        <div className="grid2">
          <Card>
            <h2 className="cardTitle">Trip inputs</h2>
            <p className="muted">
              API base: <code>{getApiBase()}</code>
            </p>
            {planErr && (
              <div className="pill" style={{ borderColor: "rgba(255,110,122,0.45)", marginTop: 10 }}>
                <span className="pillDot" />
                <span style={{ color: "var(--text)" }}>
                  <strong>Plan failed:</strong> {planErr}
                </span>
              </div>
            )}

            <form className="form" onSubmit={handleSubmit(onSubmit)}>
              <div className="field">
                <div className="labelRow">
                  <div className="label">Current location</div>
                  {errors.currentLocation && <div className="error">{errors.currentLocation.message}</div>}
                </div>
                <input placeholder="e.g., Dallas, TX" {...register("currentLocation")} />
              </div>

              <div className="field">
                <div className="labelRow">
                  <div className="label">Pickup location</div>
                  {errors.pickupLocation && <div className="error">{errors.pickupLocation.message}</div>}
                </div>
                <input placeholder="e.g., Oklahoma City, OK" {...register("pickupLocation")} />
              </div>

              <div className="field">
                <div className="labelRow">
                  <div className="label">Dropoff location</div>
                  {errors.dropoffLocation && <div className="error">{errors.dropoffLocation.message}</div>}
                </div>
                <input placeholder="e.g., Kansas City, MO" {...register("dropoffLocation")} />
              </div>

              <div className="field">
                <div className="labelRow">
                  <div className="label">Current cycle used (hrs)</div>
                  {errors.currentCycleUsedHrs && <div className="error">{errors.currentCycleUsedHrs.message}</div>}
                </div>
                <input type="number" step="0.25" min="0" max="70" {...register("currentCycleUsedHrs")} />
              </div>

              <div className="btnRow">
                <button className="primary" type="submit" disabled={isSubmitting || apiOk === false}>
                  {isSubmitting ? "Planning…" : "Plan trip"}
                </button>
                {apiOk === false && <span className="error">Start Django at `backend` :8000</span>}
              </div>
            </form>
          </Card>

          <Card>
            <h2 className="cardTitle">Map + route + ELD logs</h2>
            <p className="muted">
              {routeInfo
                ? `Route: ${routeInfo.distanceMiles.toFixed(0)} mi • ${routeInfo.durationHours.toFixed(1)} hrs (drive time)`
                : "Enter locations and click “Plan trip” to render the route."}
            </p>
            <div style={{ height: 520, borderRadius: 14, overflow: "hidden", border: "1px solid rgba(255,255,255,0.12)" }}>
              <Map
                initialViewState={{
                  longitude: points?.current[0] ?? -96.797,
                  latitude: points?.current[1] ?? 32.777,
                  zoom: 4,
                }}
                bounds={routeLine ? boundsOfLineString(routeLine) : undefined}
                fitBoundsOptions={{ padding: 40 }}
                style={{ width: "100%", height: "100%" }}
                mapStyle={{
                  version: 8,
                  sources: {
                    osm: {
                      type: "raster",
                      tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
                      tileSize: 256,
                      attribution: "© OpenStreetMap contributors",
                    },
                  },
                  layers: [{ id: "osm", type: "raster", source: "osm" }],
                }}
              >
                {routeLine && (
                  <Source id="route" type="geojson" data={{ type: "Feature", properties: {}, geometry: routeLine }}>
                    <Layer
                      id="route-line"
                      type="line"
                      paint={{
                        "line-color": "#6ea8ff",
                        "line-width": 4,
                        "line-opacity": 0.95,
                      }}
                    />
                  </Source>
                )}

                {points && (
                  <>
                    <Marker longitude={points.current[0]} latitude={points.current[1]} anchor="bottom">
                      <div className="pill">
                        <span className="pillDot ok" /> Start
                      </div>
                    </Marker>
                    <Marker longitude={points.pickup[0]} latitude={points.pickup[1]} anchor="bottom">
                      <div className="pill">Pickup</div>
                    </Marker>
                    <Marker longitude={points.dropoff[0]} latitude={points.dropoff[1]} anchor="bottom">
                      <div className="pill">Dropoff</div>
                    </Marker>
                  </>
                )}
              </Map>
            </div>
          </Card>
        </div>

        {hos && (
          <div style={{ marginTop: 16, display: "grid", gap: 16 }}>
            <Card>
              <h2 className="cardTitle">HOS plan (summary)</h2>
              <p className="muted">
                Cycle used: <code>{hos.cycleUsedStart.toFixed(1)}</code> → <code>{hos.cycleUsedEnd.toFixed(1)}</code> hrs
              </p>
              <div style={{ display: "grid", gap: 6, marginTop: 10 }}>
                {hos.stops.map((s) => (
                  <div key={`${s.at}-${s.kind}`} className="pill" style={{ justifyContent: "space-between" }}>
                    <span>
                      <strong>{s.kind}</strong> — {s.label}
                    </span>
                    <span style={{ color: "var(--muted)" }}>{new Date(s.at).toLocaleString()}</span>
                  </div>
                ))}
              </div>
              <div style={{ marginTop: 10, display: "grid", gap: 6 }}>
                {hos.notes.map((n) => (
                  <div key={n} className="muted">
                    - {n}
                  </div>
                ))}
              </div>
            </Card>

            <Card>
              <h2 className="cardTitle">ELD daily logs</h2>
              <p className="muted">Generated by drawing onto your provided `blank-paper-log.png` template.</p>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 12, marginTop: 12 }}>
                {hos.eldSheets.map((sh) => {
                  const src =
                    sh.imageUrl.startsWith("http") || sh.imageUrl.startsWith("data:")
                      ? sh.imageUrl
                      : `${getApiBase()}${sh.imageUrl}`;
                  return (
                    <a key={sh.day} href={src} target="_blank" rel="noreferrer" className="card" style={{ padding: 12 }}>
                      <div className="muted" style={{ marginBottom: 8 }}>
                        {sh.day}
                      </div>
                      <img src={src} alt={`ELD log ${sh.day}`} style={{ width: "100%", height: "auto", borderRadius: 10 }} />
                    </a>
                  );
                })}
              </div>
            </Card>
          </div>
        )}
      </div>
      </div>
  );
}

export default App;
