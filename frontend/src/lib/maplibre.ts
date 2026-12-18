import "maplibre-gl/dist/maplibre-gl.css";

import * as maplibregl from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import { Protocol } from "pmtiles";

import { availableBasemaps, MAP_OVERLAY_COLORS, mapStyle, type BasemapRegion, type MapOverlayColor, type MapTheme } from "./basemap";

export const GUINEA_CENTER: [number, number] = [-11.3, 10.4];

let protocolRegistered = false;
maplibregl.setWorkerUrl(workerUrl);

export function reducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Thème courant de l'application, lu sur <html> (posé par Layout et au démarrage, main.tsx). */
export function currentMapTheme(): MapTheme {
  return typeof document !== "undefined" && document.documentElement.dataset.enterpriseTheme === "dark" ? "dark" : "light";
}

/** Couleur d'un tracé de l'application dans le thème courant. */
export function overlayColor(name: MapOverlayColor, theme: MapTheme = currentMapTheme()): string {
  return MAP_OVERLAY_COLORS[theme][name];
}

/** Nom d'une couleur de MAP_OVERLAY_COLORS, ou valeur calculée pour un thème (expression MapLibre). */
type ThemedValue = MapOverlayColor | ((theme: MapTheme) => unknown);
type ThemedPaint = Record<string, ThemedValue>;
const themedLayers = new WeakMap<maplibregl.Map, Map<string, ThemedPaint>>();

/**
 * Déclare les propriétés de peinture d'une couche de l'application qui suivent le thème (ex. `{ "line-color":
 * "leader" }`) ; elles sont réappliquées à chaque changement de thème, sans recréer la carte ni ses sources.
 */
export function followTheme(map: maplibregl.Map, layerId: string, paint: ThemedPaint): void {
  const registry = themedLayers.get(map) ?? new Map<string, ThemedPaint>();
  registry.set(layerId, paint);
  themedLayers.set(map, registry);
}

/** Repeint fond (couches de tuiles et fond neutre) et tracés déclarés ; une couche absente est ignorée. */
function repaint(map: maplibregl.Map, regions: readonly BasemapRegion[], theme: MapTheme): void {
  if (typeof map.setPaintProperty !== "function" || typeof map.getLayer !== "function") return;
  type Paint = Parameters<maplibregl.Map["setPaintProperty"]>;
  const set = (layerId: string, property: string, value: unknown) => {
    if (map.getLayer(layerId)) map.setPaintProperty(layerId, property as Paint[1], value as Paint[2]);
  };
  for (const layer of mapStyle(regions, theme).layers) {
    for (const [property, value] of Object.entries(("paint" in layer && layer.paint) || {})) set(layer.id, property, value);
  }
  for (const [layerId, paint] of themedLayers.get(map) ?? []) {
    for (const [property, value] of Object.entries(paint)) set(layerId, property, typeof value === "function" ? value(theme) : overlayColor(value, theme));
  }
}

/** Suit le thème de <html> tant que la carte vit ; style pas encore chargé : appliqué au chargement. */
function watchTheme(map: maplibregl.Map, container: HTMLElement, regions: readonly BasemapRegion[], initial: MapTheme): void {
  if (typeof MutationObserver !== "function" || typeof document === "undefined") return;
  let painted = initial;
  const observer = new MutationObserver(() => {
    if (!container.isConnected) {
      observer.disconnect();
      return;
    }
    const theme = currentMapTheme();
    if (theme === painted) return;
    painted = theme;
    const apply = () => {
      try {
        repaint(map, regions, currentMapTheme());
      } catch {
        // Carte retirée entre-temps : plus rien à repeindre.
      }
    };
    if (typeof map.isStyleLoaded === "function" && !map.isStyleLoaded()) map.once("load", apply);
    else apply();
  });
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-enterprise-theme"] });
  map.on("remove", () => observer.disconnect());
}

/**
 * Carte MapLibre sur le fond auto-hébergé s'il est servi (sinon fond neutre). Lève une erreur si WebGL est
 * indisponible : l'appelant affiche alors une alternative textuelle.
 *
 * Renvoie null si l'écran a été démonté pendant la recherche du fond : deux cartes ne doivent jamais partager un
 * conteneur, car le remove() de l'une retire la classe de positionnement de l'autre (carte par-dessus le menu).
 */
export async function createMap(
  container: HTMLElement,
  isCancelled: () => boolean,
): Promise<{ map: maplibregl.Map; withBasemap: boolean } | null> {
  const regions = await availableBasemaps();
  if (isCancelled()) return null;
  const withBasemap = regions.length > 0;
  if (withBasemap && !protocolRegistered) {
    maplibregl.addProtocol("pmtiles", new Protocol().tile);
    protocolRegistered = true;
  }
  const theme = currentMapTheme();
  const map = new maplibregl.Map({
    container,
    style: mapStyle(regions, theme),
    center: GUINEA_CENTER,
    zoom: 6,
    attributionControl: { compact: true },
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  watchTheme(map, container, regions, theme);
  return { map, withBasemap };
}
