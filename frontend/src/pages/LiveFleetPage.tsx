import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";

import { get, GpsStreamAccessDenied, streamGpsSnapshots, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, DataState } from "../components/common";
import { can } from "../lib/permissions";
import { GPS_SIGNAL_LABEL, gpsSignalState, type GpsSignalState } from "../lib/gpsSignal";
import { vehicleTypeIcon } from "../lib/vehicleTypeIcon";
import { gpsRetryDelayMs } from "../lib/gpsRetry";
import { useConnectivity } from "../lib/connectivity";
import { formatDateTime } from "../lib/time";
import { FleetMap, type MapGeofence, type MapVehicle } from "../components/FleetMap";
import { useSites } from "../site/SiteContext";

interface GpsPosition {
  vehicle_id: string;
  site_id: string;
  latitude: number;
  longitude: number;
  speed_kmh: number | null;
  heading_deg?: number | null;
  accuracy_m: number | null;
  recorded_at: string;
  received_at: string;
  source?: "PHONE" | "TRACKER";
  source_active?: boolean;
}

export function LiveFleetPage() {
  const me = useMe();
  const queryClient = useQueryClient();
  const [streaming, setStreaming] = useState(false);
  const online = useConnectivity();
  const { siteId, timezoneOf } = useSites();
  const [search, setSearch] = useState("");
  const [signalFilter, setSignalFilter] = useState<GpsSignalState | "all">("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const interval = window.setInterval(() => setNow(Date.now()), 15_000);
    return () => window.clearInterval(interval);
  }, []);
  const permitted = can(me.grants, "fleet.vehicle.read", siteId);
  const gps = useQuery({
    queryKey: ["gps-latest", siteId],
    queryFn: () => get<GpsPosition[]>("/vehicles/gps/latest", siteId ? { site_id: siteId } : undefined),
    refetchInterval: streaming ? false : 15_000,
    enabled: permitted && online,
  });
  // Un flux authentifié par connexion ; en cas d'erreur, le polling reste le repli.
  useEffect(() => {
    if (!permitted || !online) {
      setStreaming(false);
      return;
    }
    const controller = new AbortController();
    let reconnect: number | undefined;
    let failures = 0;
    const connect = async () => {
      if (controller.signal.aborted) return;
      try {
        await streamGpsSnapshots<GpsPosition>(
          siteId,
          (points) => {
            if (controller.signal.aborted) return;
            queryClient.setQueryData(["gps-latest", siteId], points);
            failures = 0;
            setStreaming(true);
          },
          controller.signal,
        );
      } catch (error) {
        // Un refus permanent ne doit pas créer une boucle de reconnexions.
        if (error instanceof GpsStreamAccessDenied) {
          controller.abort();
          setStreaming(false);
          return;
        }
        // Une coupure réseau temporaire réactive le polling puis la reconnexion.
      } finally {
        if (!controller.signal.aborted) {
          setStreaming(false);
          failures += 1;
          reconnect = window.setTimeout(() => { void connect(); }, gpsRetryDelayMs(failures));
        }
      }
    };
    void connect();
    return () => {
      controller.abort();
      if (reconnect !== undefined) window.clearTimeout(reconnect);
      setStreaming(false);
    };
  }, [siteId, permitted, online, queryClient]);
  const vehicles = useQuery({ queryKey: ["gps-vehicle-labels", siteId], queryFn: () => get<{ items: Schemas["VehicleOut"][] }>("/vehicles", { site_id: siteId, page_size: 200 }), enabled: permitted });
  const categories = useQuery({
    queryKey: ["vehicle-categories"],
    queryFn: () => get<Schemas["VehicleCategoryOut"][]>("/vehicle-categories"),
    enabled: permitted,
  });
  const categoriesById = useMemo(() => new Map((categories.data ?? []).map((c) => [c.vehicle_category_id, c])), [categories.data]);
  const byId = useMemo(() => new Map((vehicles.data?.items ?? []).map((v) => [v.vehicle_id, v])), [vehicles.data]);
  const vehicleLabel = (id: string) => byId.get(id)?.registration_number || byId.get(id)?.fleet_number || id.slice(0, 8);
  const shown = useMemo(
    () => (gps.data ?? []).filter((item) => (signalFilter === "all" || gpsSignalState(item, now) === signalFilter) && [item.vehicle_id, byId.get(item.vehicle_id)?.fleet_number, byId.get(item.vehicle_id)?.registration_number].some((value) => value?.toLowerCase().includes(search.trim().toLowerCase()))),
    [gps.data, search, byId, signalFilter, now],
  );
  const visibleSelectedId = shown.some((point) => point.vehicle_id === selectedId) ? selectedId : null;
  useEffect(() => { setSelectedId(null); }, [siteId]);
  const geofences = useQuery({
    queryKey: ["gps-geofences", siteId],
    queryFn: () => get<{ site_geofence_id: string; name: string; coordinates: [number, number][] }[]>("/geofences", siteId ? { site_id: siteId } : undefined),
    enabled: permitted && can(me.grants, "fleet.geofence.read", siteId),
  });
  const zones = useMemo<MapGeofence[]>(
    () => (geofences.data ?? []).map((g) => ({ id: g.site_geofence_id, name: g.name, coordinates: g.coordinates })),
    [geofences.data],
  );
  const mapVehicles = useMemo<MapVehicle[]>(
    () =>
      shown.map((point) => {
        const state = gpsSignalState(point, now);
        return {
          id: point.vehicle_id,
          label: vehicleLabel(point.vehicle_id),
          typeIcon: vehicleTypeIcon(categoriesById.get(byId.get(point.vehicle_id)?.vehicle_category_id ?? "")),
          latitude: point.latitude,
          longitude: point.longitude,
          state,
          stateLabel: GPS_SIGNAL_LABEL[state],
          speedText: state === "offline" || state === "unknown" ? "vitesse inconnue" : `${point.speed_kmh!.toFixed(1)} km/h`,
          recordedText: Number.isFinite(Date.parse(point.recorded_at)) ? formatDateTime(point.recorded_at, timezoneOf(point.site_id)) : "—",
          headingDeg: point.heading_deg ?? null,
        };
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [shown, now, byId, categoriesById],
  );
  if (!permitted) return <AccessDenied />;

  const moving = shown.filter((item) => gpsSignalState(item, now) === "moving").length;
  const offline = shown.filter((item) => gpsSignalState(item, now) === "offline").length;
  return (
    <section className="live-fleet">
      <div className="page-head">
        <div>
          <p className="live-fleet-eyebrow">CENTRE DE SUPERVISION</p>
          <h1>Flotte GPS</h1>
          <p className="muted">Positions mesurées · {!online ? "hors connexion : dernière position connue, non actualisée" : streaming ? "flux GPS connecté" : "mode de secours : actualisation toutes les 15 secondes"} · signal ancien en rouge : la position peut ne plus être actuelle</p>
        </div>
        <button type="button" disabled={!online || gps.isFetching} onClick={() => { if (!online) return; setNow(Date.now()); void gps.refetch(); }}>
          Actualiser
        </button>
        {can(me.grants, "iot.registry.read", siteId) && <Link className="button-link" to="/iot">Équipements IoT</Link>}
        {can(me.grants, "fleet.gps.share", siteId) && <Link className="button-link" to="/mon-suivi">Partager mon téléphone</Link>}
      </div>
      <div className="live-fleet-metrics" aria-label="État des signaux GPS">
        <div className="card"><span className="muted">Véhicules et engins localisés</span><strong>{shown.length}</strong></div>
        <div className="card"><span className="muted">En mouvement</span><strong>{moving}</strong></div>
        <div className="card"><span className="muted">Signal ancien</span><strong>{offline}</strong></div>
        <div className="card"><span className="muted">Mouvement inconnu</span><strong>{shown.filter((p) => gpsSignalState(p, now) === "unknown").length}</strong></div>
        <div className="card"><span className="muted">Téléphones localisés</span><strong>{shown.filter((p) => p.source === "PHONE").length}</strong></div>
      </div>
      <div className="gps-workspace">
        <FleetMap vehicles={mapVehicles} geofences={zones} selectedId={visibleSelectedId} onSelect={setSelectedId} />
        <aside className="card" aria-label="Liste des véhicules GPS"><div className="page-head"><h2>Véhicules</h2>{visibleSelectedId && <button type="button" className="link" onClick={() => setSelectedId(null)}>Vue d'ensemble</button>}</div>
          <label htmlFor="gps-search">Rechercher un véhicule</label><input id="gps-search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Immatriculation, n° de parc…" />
          <label htmlFor="gps-signal-filter">État du signal</label>
          <select id="gps-signal-filter" value={signalFilter} onChange={(event) => {
            const value = event.target.value;
            setSignalFilter(value === "moving" || value === "stopped" || value === "offline" || value === "unknown" ? value : "all");
          }}>
            <option value="all">Tous les signaux</option>
            {Object.entries(GPS_SIGNAL_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
          <p className="muted small" role="status">{shown.length} résultat(s) sur {(gps.data ?? []).length} position(s) reçue(s)</p>
          <div className="gps-vehicle-list">{shown.map((p) => <button type="button" key={p.vehicle_id} aria-pressed={p.vehicle_id === visibleSelectedId} onClick={() => setSelectedId(p.vehicle_id)}><span className={`connection-dot gps-dot--${gpsSignalState(p, now)}`} /><span><strong>{vehicleLabel(p.vehicle_id)}</strong><small>{p.source === "PHONE" ? "Téléphone du compte" : "Traceur GPS"}{p.source_active === false ? " · partage arrêté" : ""}</small></span><span className={`gps-status gps-status--${gpsSignalState(p, now)}`}>{GPS_SIGNAL_LABEL[gpsSignalState(p, now)]}</span></button>)}</div>
        </aside>
      </div>
      {vehicles.error && <p className="muted small">Les noms du parc sont indisponibles ; les identifiants des véhicules restent affichés.</p>}
      {categories.error && <p className="muted small">Catégories indisponibles : icône générique affichée pour les véhicules concernés.</p>}
      <DataState loading={gps.isLoading} error={gps.error} empty={shown.length === 0} emptyText="Aucune position GPS disponible pour ce périmètre.">
        <div className="live-fleet-table">
          <table>
            <thead><tr><th>Véhicule</th><th>Source</th><th>État du signal</th><th>Vitesse</th><th>Coordonnées</th><th>Heure du relevé (site)</th><th>Réception (site)</th><th>Carte</th></tr></thead>
            <tbody>
              {shown.map((point) => {
                const state = gpsSignalState(point, now);
                return (
                  <tr key={point.vehicle_id}>
                    <td><Link to={`/vehicules/${point.vehicle_id}`}>{vehicleLabel(point.vehicle_id)}</Link></td>
                    <td>{point.source === "PHONE" ? "Téléphone" : "Traceur GPS"}{point.source_active === false && <small className="muted"> · arrêté</small>}</td>
                    <td><span className={`gps-status gps-status--${state}`}>{GPS_SIGNAL_LABEL[state]}</span></td>
                    <td>{state === "offline" || state === "unknown" ? "—" : `${point.speed_kmh!.toFixed(1)} km/h`}</td>
                    <td>{point.latitude.toFixed(5)}, {point.longitude.toFixed(5)}</td>
                    <td>{Number.isFinite(Date.parse(point.recorded_at)) ? formatDateTime(point.recorded_at, timezoneOf(point.site_id)) : "—"}</td>
                    <td>{Number.isFinite(Date.parse(point.received_at)) ? formatDateTime(point.received_at, timezoneOf(point.site_id)) : "—"}</td>
                    <td><button type="button" onClick={() => setSelectedId(point.vehicle_id)}>Localiser</button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </DataState>
      <p className="muted small">
        Une position ancienne ne signifie pas que le camion est actuellement à cet endroit.{" "}
        {me.is_demo
          ? "Espace de démonstration : les positions des traceurs peuvent provenir d'un émetteur simulé."
          : "Les positions sont fournies par les équipements autorisés ; aucune simulation n'est affichée ici."}
      </p>
    </section>
  );
}
