import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, Map as MapLibreMap, Marker } from "maplibre-gl";
import { useEffect, useRef, useState } from "react";

import type { GpsSignalState } from "../lib/gpsSignal";
import { createMap, reducedMotion } from "../lib/maplibre";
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

function showHeading(v: MapVehicle): v is MapVehicle & { headingDeg: number } {
  return v.state === "moving" && v.headingDeg != null && Number.isFinite(v.headingDeg);
}

function markerTitle(v: MapVehicle): string {
  const heading = showHeading(v) ? ` · cap ${Math.round(v.headingDeg)}° (${compass(v.headingDeg)})` : "";
  return `${v.label} · ${v.stateLabel} · ${v.speedText}${heading} · position mesurée ${v.recordedText}`;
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
  const markers = useRef(new Map<string, { marker: Marker; button: HTMLButtonElement }>());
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
        map.on("zoomend", toggleLabels);
        map.on("load", () => {
          toggleLabels();
          map.addSource("geofences", { type: "geojson", data: geofenceData([]) });
          map.addLayer({ id: "geofences-fill", type: "fill", source: "geofences", paint: { "fill-color": "#2f6fb0", "fill-opacity": 0.08 } });
          map.addLayer({ id: "geofences-line", type: "line", source: "geofences", paint: { "line-color": "#2f6fb0", "line-width": 1.5 } });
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
        entry = { marker, button };
        markers.current.set(v.id, entry);
      } else {
        glide(entry.marker, target);
      }
      entry.button.className = `fleet-marker fleet-marker--${v.state}${v.id === selectedId ? " fleet-marker--selected" : ""}`;
      const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      icon.setAttribute("class", "fleet-marker-type-icon");
      icon.setAttribute("viewBox", "0 0 40 32");
      icon.setAttribute("aria-hidden", "true");
      const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
      use.setAttribute("href", fleetIconHref(v.typeIcon ?? "fleet"));
      icon.appendChild(use);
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
      map.fitBounds(bounds, { padding: 60, maxZoom: 14, duration: 0 });
    }
  }, [vehicles, selectedId, ready]);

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
      {withBasemap === false && !failure && (
        <p className="muted small">
          Fond de carte non installé sur ce serveur : positions et zones affichées sur un fond neutre.
        </p>
      )}
    </section>
  );
}
