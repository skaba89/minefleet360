import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, Map as MapLibreMap, Marker } from "maplibre-gl";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

import type { GpsSignalState } from "../lib/gpsSignal";
import { createMap, followTheme, overlayColor, reducedMotion } from "../lib/maplibre";
import { CLUSTER_SIZE, layoutMarkers, type MarkerBox, type Rect } from "../lib/markerLayout";
import { compass } from "../lib/replay";
import { fleetIconHref, type FleetIconName } from "../lib/vehicleTypeIcon";

/** Engin à afficher : position **mesurée** (jamais estimée), état du signal et textes déjà formatés. */
export interface MapVehicle {
  id: string;
  label: string;
  typeIcon?: FleetIconName;
  latitude: number;
  longitude: number;
  state: GpsSignalState;
  stateLabel: string;
  speedText: string;
  recordedText: string;
  /** Cap **mesuré** par l'équipement (degrés, 0 = nord) ; null s'il n'est pas transmis. */
  headingDeg?: number | null;
}

export interface MapGeofence {
  id: string;
  name: string;
  coordinates: [number, number][];
}

const MOVE_MS = 800;
/** En dessous de ce zoom, les engins sont des points (étiquette au survol, au focus ou à la sélection). */
const LABEL_ZOOM = 11;
/** Taille minimale d'un marqueur (styles.css) : sert quand le navigateur ne l'a pas encore mesuré. */
const MARKER_MIN_WIDTH = 48;
const MARKER_MIN_HEIGHT = 44;
/** Mention ajoutée au libellé d'un marqueur affiché à l'écart de sa position mesurée. */
const DISPLACED_NOTE = " · affiché à l'écart de sa position mesurée (engins proches)";

function validPosition(v: MapVehicle): boolean {
  return Number.isFinite(v.latitude) && Number.isFinite(v.longitude) && Math.abs(v.latitude) <= 85.051129 && Math.abs(v.longitude) <= 180;
}

/**
 * Transition **visuelle** entre deux positions mesurées : le marqueur glisse de l'ancienne vers la nouvelle, puis
 * s'arrête exactement sur la mesure. Aucune position intermédiaire n'est affichée comme mesurée ni enregistrée.
 */
const animationFrames = new WeakMap<Marker, number>();

function cancelGlide(marker: Marker) {
  const frame = animationFrames.get(marker);
  if (frame !== undefined) cancelAnimationFrame(frame);
  animationFrames.delete(marker);
}

function glide(marker: Marker, to: [number, number]) {
  cancelGlide(marker);
  const from = marker.getLngLat();
  if (reducedMotion() || (from.lng === to[0] && from.lat === to[1])) {
    marker.setLngLat(to);
    return;
  }
  const start = performance.now();
  const step = (time: number) => {
    const t = Math.min(1, (time - start) / MOVE_MS);
    marker.setLngLat([from.lng + (to[0] - from.lng) * t, from.lat + (to[1] - from.lat) * t]);
    if (t < 1) animationFrames.set(marker, requestAnimationFrame(step));
    else animationFrames.delete(marker);
  };
  animationFrames.set(marker, requestAnimationFrame(step));
}

/** Silhouette de l'engin (SVG local, décorative : le libellé accessible nomme déjà l'engin). */
function typeIconElement(v: MapVehicle): SVGSVGElement {
  const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.setAttribute("class", "fleet-marker-type-icon");
  icon.setAttribute("viewBox", "0 0 40 32");
  icon.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", fleetIconHref(v.typeIcon ?? "fleet"));
  icon.appendChild(use);
  return icon;
}

/** Libellé du bouton de regroupement : nombre d'engins, noms, et part de dernières positions connues (jamais « en direct »). */
function clusterTitle(members: MapVehicle[]): string {
  const stale = members.filter((v) => v.state === "offline").length;
  const staleText = stale > 0 ? ` — dont ${stale} en dernière position connue (signal ancien)` : "";
  return `${members.length} engins proches : ${members.map((v) => v.label).join(", ")}${staleText}`;
}

function showHeading(v: MapVehicle): v is MapVehicle & { headingDeg: number } {
  return v.state === "moving" && v.headingDeg != null && Number.isFinite(v.headingDeg);
}

function markerTitle(v: MapVehicle): string {
  const heading = showHeading(v) ? ` · cap ${Math.round(v.headingDeg)}° (${compass(v.headingDeg)})` : "";
  return `${v.label} · ${v.stateLabel} · ${v.speedText}${heading} · position mesurée ${v.recordedText}`;
}

/** Traits des marqueurs écartés : de la position mesurée (point) au centre du marqueur affiché, sous les marqueurs. */
type LeaderFeature =
  | { type: "Feature"; properties: Record<string, never>; geometry: { type: "LineString"; coordinates: [number, number][] } }
  | { type: "Feature"; properties: Record<string, never>; geometry: { type: "Point"; coordinates: [number, number] } };

/**
 * Classes d'état du marqueur. Ne JAMAIS réécrire `className` : MapLibre y a mis `maplibregl-marker`
 * (position absolue). Sans elle, les marqueurs se suivaient dans le flux de la page et chacun était décalé de la
 * largeur des précédents : la carte n'affichait plus la position mesurée et les marqueurs se recouvraient.
 */
function setStateClasses(button: HTMLElement, classes: string[]) {
  for (const name of [...button.classList]) if (name.startsWith("fleet-")) button.classList.remove(name);
  button.classList.add(...classes);
}

function geofenceData(geofences: MapGeofence[]) {
  return {
    type: "FeatureCollection" as const,
    features: geofences.map((g) => ({
      type: "Feature" as const,
      properties: { name: g.name },
      geometry: { type: "Polygon" as const, coordinates: [g.coordinates] },
    })),
  };
}

export function FleetMap({
  vehicles,
  geofences = [],
  selectedId,
  onSelect,
}: {
  vehicles: MapVehicle[];
  geofences?: MapGeofence[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const markers = useRef(new Map<string, { marker: Marker; button: HTMLButtonElement; vehicle: MapVehicle }>());
  const clusterMarkers = useRef(new Map<string, { marker: Marker; button: HTMLButtonElement; ids: string[] }>());
  /** Regroupement dont la liste est ouverte (identifiants des engins, et bouton auquel rendre le focus). */
  const [openCluster, setOpenCluster] = useState<{ key: string; ids: string[] } | null>(null);
  const openClusterRef = useRef(openCluster);
  openClusterRef.current = openCluster;
  const clusterListId = useId();
  const clusterList = useRef<HTMLDivElement>(null);
  const focusListOnOpen = useRef(false);
  const selectedRef = useRef(selectedId);
  selectedRef.current = selectedId;
  const relayoutRef = useRef<() => void>(() => {});
  const [spread, setSpread] = useState(false);
  const fitted = useRef(false);
  const locationMarker = useRef<Marker | null>(null);
  const locationRequest = useRef(0);
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;
  const [ready, setReady] = useState(false);
  const [withBasemap, setWithBasemap] = useState<boolean | null>(null);
  const [failure, setFailure] = useState(false);
  const [locating, setLocating] = useState(false);
  const [locationMessage, setLocationMessage] = useState("");
  const [followSelected, setFollowSelected] = useState(true);
  const lastFollowed = useRef<{ id: string; longitude: number; latitude: number } | null>(null);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      if (!container.current) return;
      try {
        const created = await createMap(container.current, () => cancelled);
        if (!created) return;
        const { map, withBasemap: available } = created;
        if (cancelled) {
          map.remove();
          return;
        }
        setWithBasemap(available);
        const toggleLabels = () => container.current?.classList.toggle("fleet-map--labels", map.getZoom() >= LABEL_ZOOM);
        // Pendant un zoom, la disposition des engins proches suit à chaque image ; à la fin, les étiquettes
        // apparaissent ou disparaissent, ce qui change la taille des marqueurs : nouvelle disposition.
        let frame: number | null = null;
        map.on("zoom", () => {
          if (frame !== null || typeof requestAnimationFrame !== "function") return;
          frame = requestAnimationFrame(() => {
            frame = null;
            relayoutRef.current();
          });
        });
        map.on("zoomend", () => {
          toggleLabels();
          relayoutRef.current();
        });
        map.on("resize", () => relayoutRef.current());
        map.on("load", () => {
          toggleLabels();
          map.addSource("geofences", { type: "geojson", data: geofenceData([]) });
          // P11-20 : couleurs des tracés selon le thème (MAP_OVERLAY_COLORS), réappliquées à chaque changement.
          map.addLayer({ id: "geofences-fill", type: "fill", source: "geofences", paint: { "fill-color": overlayColor("fleetZone"), "fill-opacity": 0.08 } });
          followTheme(map, "geofences-fill", { "fill-color": "fleetZone" });
          map.addLayer({ id: "geofences-line", type: "line", source: "geofences", paint: { "line-color": overlayColor("fleetZone"), "line-width": 1.5 } });
          followTheme(map, "geofences-line", { "line-color": "fleetZone" });
          // Sous les marqueurs (HTML, toujours au-dessus du canevas) : le trait sort de derrière le marqueur écarté.
          map.addSource("marker-leaders", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
          map.addLayer({ id: "marker-leaders-line", type: "line", source: "marker-leaders", filter: ["==", ["geometry-type"], "LineString"], paint: { "line-color": overlayColor("leader"), "line-width": 2 } });
          followTheme(map, "marker-leaders-line", { "line-color": "leader" });
          map.addLayer({ id: "marker-leaders-point", type: "circle", source: "marker-leaders", filter: ["==", ["geometry-type"], "Point"], paint: { "circle-radius": 4, "circle-color": overlayColor("leader"), "circle-stroke-color": overlayColor("leaderHalo"), "circle-stroke-width": 2 } });
          followTheme(map, "marker-leaders-point", { "circle-color": "leader", "circle-stroke-color": "leaderHalo" });
          if (!cancelled) setReady(true);
        });
        mapRef.current = map;
      } catch {
        // WebGL indisponible (vieil appareil, navigateur restreint) : la liste des engins reste utilisable.
        if (!cancelled) setFailure(true);
      }
    })();
    return () => {
      cancelled = true;
      locationRequest.current++;
      locationMarker.current?.remove();
      locationMarker.current = null;
      for (const { marker } of markers.current.values()) {
        cancelGlide(marker);
        marker.remove();
      }
      markers.current.clear();
      for (const { marker } of clusterMarkers.current.values()) marker.remove();
      clusterMarkers.current.clear();
      mapRef.current?.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const shown = vehicles.filter(validPosition);
    const seen = new Set<string>();
    for (const v of shown) {
      seen.add(v.id);
      const target: [number, number] = [v.longitude, v.latitude];
      let entry = markers.current.get(v.id);
      if (!entry) {
        const button = document.createElement("button");
        button.type = "button";
        button.addEventListener("click", () => onSelectRef.current(v.id));
        const marker = new maplibregl.Marker({ element: button, anchor: "bottom" }).setLngLat(target).addTo(map);
        entry = { marker, button, vehicle: v };
        markers.current.set(v.id, entry);
      } else {
        entry.vehicle = v;
        glide(entry.marker, target);
      }
      setStateClasses(entry.button, ["fleet-marker", `fleet-marker--${v.state}`, ...(v.id === selectedId ? ["fleet-marker--selected"] : [])]);
      const icon = typeIconElement(v);
      const text = document.createElement("span");
      text.className = "fleet-marker-label";
      text.textContent = v.label;
      if (showHeading(v)) {
        // Flèche orientée selon le cap mesuré (jamais affichée si l'équipement ne l'envoie pas).
        const arrow = document.createElement("span");
        arrow.className = "fleet-marker-arrow";
        arrow.setAttribute("aria-hidden", "true");
        arrow.style.transform = `rotate(${v.headingDeg}deg)`;
        entry.button.replaceChildren(icon, arrow, text);
      } else {
        entry.button.replaceChildren(icon, text);
      }
      entry.button.title = markerTitle(v);
      entry.button.setAttribute("aria-label", markerTitle(v));
      entry.button.setAttribute("aria-pressed", String(v.id === selectedId));
    }
    for (const [id, entry] of markers.current) {
      if (!seen.has(id)) {
        cancelGlide(entry.marker);
        entry.marker.remove();
        markers.current.delete(id);
      }
    }
    if (!fitted.current && shown.length > 0) {
      fitted.current = true;
      const bounds = new maplibregl.LngLatBounds();
      for (const v of shown) bounds.extend([v.longitude, v.latitude]);
      // Marge haute et droite : un marqueur (ancré par le bas) ne doit pas passer sous les boutons de zoom.
      map.fitBounds(bounds, { padding: { top: 90, right: 80, bottom: 40, left: 60 }, maxZoom: 14, duration: 0 });
    }
    relayoutRef.current();
  }, [vehicles, selectedId, ready]);

  /**
   * Engins proches (WCAG 2.5.8) : la position mesurée de chaque marqueur reste celle de l'engin ; seuls un décalage
   * d'affichage en pixels (signalé par un trait et dans le libellé) ou un regroupement (avec le nombre d'engins)
   * évitent qu'un marqueur en recouvre un autre.
   */
  relayoutRef.current = () => {
    const map = mapRef.current;
    if (!map) return;
    const boxes: MarkerBox[] = [];
    for (const [id, { vehicle, button }] of markers.current) {
      // Point mesuré (jamais la position intermédiaire d'une animation).
      const point = map.project([vehicle.longitude, vehicle.latitude]);
      button.hidden = false;
      boxes.push({
        id,
        x: point.x,
        y: point.y,
        width: Math.max(button.offsetWidth, MARKER_MIN_WIDTH),
        height: Math.max(button.offsetHeight, MARKER_MIN_HEIGHT),
      });
    }
    // Cadre de la carte et boutons de zoom (pixels relatifs au conteneur) : rien d'écarté dehors ni dessous.
    const frame = container.current?.getBoundingClientRect();
    const bounds: Rect | undefined = frame && frame.width > 0 && frame.height > 0 ? { left: 0, top: 0, right: frame.width, bottom: frame.height } : undefined;
    const obstacles: Rect[] = frame
      ? Array.from(container.current!.querySelectorAll(".maplibregl-ctrl")).map((control) => {
          const r = control.getBoundingClientRect();
          return { left: r.left - frame.left, top: r.top - frame.top, right: r.right - frame.left, bottom: r.bottom - frame.top };
        }).filter((r) => r.right > r.left && r.bottom > r.top)
      : [];
    const layout = layoutMarkers(boxes, { allowClusters: map.getZoom() < map.getMaxZoom() - 0.5, bounds, obstacles });
    const clustered = new Set(layout.clusters.flatMap((c) => c.ids));
    const leaders: LeaderFeature[] = [];
    for (const [id, { marker, button, vehicle }] of markers.current) {
      const offset = layout.offsets.get(id);
      marker.setOffset(offset ?? [0, 0]);
      button.hidden = clustered.has(id);
      if (offset || clustered.has(id)) {
        // Le décalage est calculé sur la mesure : un glissement en cours ferait passer ce marqueur sur ses voisins.
        // Il saute donc directement sur la position mesurée (jamais sur une position intermédiaire).
        cancelGlide(marker);
        marker.setLngLat([vehicle.longitude, vehicle.latitude]);
      }
      button.classList.toggle("fleet-marker--displaced", offset !== undefined);
      if (offset) {
        const box = boxes.find((b) => b.id === id)!;
        const shown = map.unproject([box.x + offset[0], box.y + offset[1] - box.height / 2]);
        const measured: [number, number] = [vehicle.longitude, vehicle.latitude];
        leaders.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [measured, [shown.lng, shown.lat]] } });
        leaders.push({ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: measured } });
      }
      const label = markerTitle(vehicle) + (offset ? DISPLACED_NOTE : "");
      button.title = label;
      button.setAttribute("aria-label", label);
    }
    const kept = new Set<string>();
    for (const cluster of layout.clusters) {
      const key = cluster.ids.join("|");
      kept.add(key);
      const members = cluster.ids.map((id) => markers.current.get(id)!.vehicle);
      const lng = members.reduce((sum, v) => sum + v.longitude, 0) / members.length;
      const lat = members.reduce((sum, v) => sum + v.latitude, 0) / members.length;
      let entry = clusterMarkers.current.get(key);
      if (!entry) {
        const button = document.createElement("button");
        button.type = "button";
        // Le regroupement ouvre (ou ferme) la liste de ses engins, chacun sélectionnable au clavier.
        button.addEventListener("click", () => {
          const open = openClusterRef.current?.key === key;
          focusListOnOpen.current = !open;
          setOpenCluster(open ? null : { key, ids: entry!.ids });
        });
        entry = { marker: new maplibregl.Marker({ element: button, anchor: "bottom" }).setLngLat([lng, lat]).addTo(map), button, ids: cluster.ids };
        clusterMarkers.current.set(key, entry);
      } else {
        entry.marker.setLngLat([lng, lat]);
      }
      const selected = selectedRef.current !== null && cluster.ids.includes(selectedRef.current);
      const stale = members.some((v) => v.state === "offline");
      setStateClasses(entry.button, ["fleet-marker", "fleet-cluster", ...(stale ? ["fleet-cluster--stale"] : []), ...(selected ? ["fleet-marker--selected"] : [])]);
      entry.button.textContent = String(members.length);
      entry.marker.setOffset(cluster.offset ?? [0, 0]);
      if (cluster.offset) {
        // Bouton déplacé (bouton de zoom, bord) : un trait le relie au centre du groupe, comme un marqueur écarté.
        const shown = map.unproject([cluster.x + cluster.offset[0], cluster.y + cluster.offset[1] - CLUSTER_SIZE / 2]);
        leaders.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [[lng, lat], [shown.lng, shown.lat]] } });
      }
      const label = `${clusterTitle(members)} — afficher la liste`;
      entry.button.title = label;
      entry.button.setAttribute("aria-label", label);
      entry.button.setAttribute("aria-expanded", String(openClusterRef.current?.key === key));
      entry.button.setAttribute("aria-controls", clusterListId);
    }
    for (const [key, entry] of clusterMarkers.current) {
      if (!kept.has(key)) {
        entry.marker.remove();
        clusterMarkers.current.delete(key);
      }
    }
    (map.getSource("marker-leaders") as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features: leaders });
    setSpread(layout.offsets.size > 0 || layout.clusters.length > 0);
  };

  // Liste ouverte : aria-expanded suit, le focus entre dans la liste à l'ouverture.
  useEffect(() => {
    for (const [key, { button }] of clusterMarkers.current) button.setAttribute("aria-expanded", String(openCluster?.key === key));
    if (openCluster && focusListOnOpen.current) {
      focusListOnOpen.current = false;
      clusterList.current?.querySelector<HTMLButtonElement>("button")?.focus();
    }
  }, [openCluster]);

  const openMembers = openCluster ? openCluster.ids.map((id) => vehicles.find((v) => v.id === id && validPosition(v))).filter((v): v is MapVehicle => v !== undefined) : [];
  // Plus aucun engin du groupe n'est transmis : la liste se ferme.
  useEffect(() => {
    if (openCluster && openMembers.length === 0) setOpenCluster(null);
  }, [openCluster, openMembers.length]);

  function closeClusterList() {
    const key = openCluster?.key;
    setOpenCluster(null);
    if (key) clusterMarkers.current.get(key)?.button.focus();
  }

  function onClusterListKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      closeClusterList();
    }
  }

  function zoomOnOpenCluster() {
    const map = mapRef.current;
    if (!map || openMembers.length === 0) return;
    const bounds = new maplibregl.LngLatBounds();
    for (const v of openMembers) bounds.extend([v.longitude, v.latitude]);
    map.fitBounds(bounds, { padding: 80, maxZoom: map.getMaxZoom(), duration: reducedMotion() ? 0 : 500 });
  }

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    (map.getSource("geofences") as GeoJSONSource | undefined)?.setData(geofenceData(geofences));
  }, [geofences, ready]);

  useEffect(() => {
    const map = mapRef.current;
    const target = vehicles.find((v) => v.id === selectedId && validPosition(v));
    if (!followSelected || !target) {
      lastFollowed.current = null;
      return;
    }
    if (!map || !ready) return;
    const previous = lastFollowed.current;
    if (previous?.id === target.id && previous.longitude === target.longitude && previous.latitude === target.latitude) return;
    // Follow only received GPS measurements; never estimate a missing position.
    map.easeTo({ center: [target.longitude, target.latitude], zoom: Math.max(map.getZoom(), 13), duration: reducedMotion() ? 0 : 600 });
    lastFollowed.current = { id: target.id, longitude: target.longitude, latitude: target.latitude };
  }, [selectedId, vehicles, ready, followSelected]);

  function locateMe() {
    if (!mapRef.current || !ready || locating) return;
    if (!window.isSecureContext || !navigator.geolocation) {
      setLocationMessage("Localisation indisponible : un navigateur compatible et HTTPS sont nécessaires.");
      return;
    }
    const requestId = ++locationRequest.current;
    setLocating(true);
    setLocationMessage("Recherche de votre position…");
    navigator.geolocation.getCurrentPosition((position) => {
      if (locationRequest.current !== requestId || !mapRef.current) return;
      setLocating(false);
      const { latitude, longitude, accuracy } = position.coords;
      if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 85.051129 || Math.abs(longitude) > 180) {
        setLocationMessage("Position reçue invalide ou hors des limites de la carte.");
        return;
      }
      fitted.current = true;
      setFollowSelected(false);
      locationMarker.current?.remove();
      const marker = document.createElement("span");
      marker.textContent = "●";
      marker.style.cssText = "color:#1769d1;background:white;border:2px solid #1769d1;border-radius:50%;width:24px;height:24px;text-align:center;line-height:20px;box-shadow:0 0 0 5px #1769d144";
      marker.setAttribute("role", "img");
      marker.setAttribute("aria-label", "Votre position");
      marker.title = "Votre position";
      locationMarker.current = new maplibregl.Marker({ element: marker }).setLngLat([longitude, latitude]).addTo(mapRef.current);
      mapRef.current.easeTo({ center: [longitude, latitude], zoom: 15, duration: reducedMotion() ? 0 : 600 });
      setLocationMessage(`Votre position mesurée${Number.isFinite(accuracy) ? ` · précision ±${Math.round(accuracy)} m` : ""}. Fond détaillé disponible uniquement dans les régions installées.`);
    }, (error) => {
      if (locationRequest.current !== requestId) return;
      setLocating(false);
      setLocationMessage(error.code === 1 ? "Localisation refusée : autorisez-la dans les réglages du navigateur." : error.code === 3 ? "Délai de localisation dépassé : réessayez dans une zone dégagée." : "Position indisponible : vérifiez le GPS et réessayez.");
    }, { enableHighAccuracy: true, maximumAge: 0, timeout: 15000 });
  }

  return (
    <section className="card fleet-map" aria-label="Carte des engins">
      <button type="button" disabled={!ready || failure || locating} onClick={locateMe}>
        {locating ? "Localisation…" : "Ma position"}
      </button>
      {locationMessage && <p role="status" className="muted small">{locationMessage}</p>}
      {selectedId && (
        <button type="button" aria-pressed={followSelected} onClick={() => setFollowSelected((value) => !value)}>
          {followSelected ? "Suivi automatique activé" : "Activer le suivi automatique"}
        </button>
      )}
      {failure ? (
        <p role="status">Carte indisponible sur cet appareil (WebGL). La liste des engins reste à jour.</p>
      ) : (
        <div ref={container} className="fleet-map-canvas" data-testid="fleet-map" />
      )}
      {openCluster && openMembers.length > 0 && !failure && (
        <div ref={clusterList} id={clusterListId} role="region" aria-label={clusterTitle(openMembers)} className="fleet-cluster-list" onKeyDown={onClusterListKeyDown}>
          <p className="fleet-cluster-list-title"><strong>{openMembers.length} engins proches</strong> · positions mesurées, signal ancien signalé</p>
          <ul>
            {openMembers.map((v) => (
              <li key={v.id}>
                <button
                  type="button"
                  className={`fleet-cluster-item fleet-cluster-item--${v.state}`}
                  aria-label={markerTitle(v)}
                  aria-pressed={v.id === selectedId}
                  onClick={() => onSelect(v.id)}
                >
                  <svg className="fleet-marker-type-icon" viewBox="0 0 40 32" aria-hidden="true"><use href={fleetIconHref(v.typeIcon ?? "fleet")} /></svg>
                  <span><strong>{v.label}</strong> · {v.stateLabel} · {v.speedText}<br /><span className="small">position mesurée {v.recordedText}</span></span>
                </button>
              </li>
            ))}
          </ul>
          <div className="fleet-cluster-list-actions">
            {mapRef.current && mapRef.current.getZoom() < mapRef.current.getMaxZoom() - 0.5 && (
              <button type="button" onClick={zoomOnOpenCluster}>Zoomer sur ce groupe</button>
            )}
            <button type="button" onClick={closeClusterList}>Fermer la liste</button>
          </div>
        </div>
      )}
      {spread && !failure && (
        <p className="muted small">
          Engins proches : écartés pour rester sélectionnables (un trait relie chacun à sa position mesurée) ou
          regroupés avec leur nombre (cliquer pour afficher la liste de ces engins). Les positions affichées en liste sont les positions mesurées.
        </p>
      )}
      {withBasemap === false && !failure && (
        <p className="muted small">
          Fond de carte non installé sur ce serveur : positions et zones affichées sur un fond neutre.
        </p>
      )}
    </section>
  );
}
