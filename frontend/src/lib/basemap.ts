import { layers, namedFlavor } from "@protomaps/basemaps";
import type { StyleSpecification } from "maplibre-gl";

/** Regional PMTiles are self-hosted: GPS coordinates are never sent to external tile providers. */
export const BASEMAP_PATH = "/basemap/guinee.pmtiles";
export const FRANCE_BASEMAP_PATH = "/basemap/france.pmtiles";
export const OSM_ATTRIBUTION = "© contributeurs OpenStreetMap (ODbL)";
export type BasemapRegion = "guinee" | "france";
export const BASEMAPS: Record<BasemapRegion, string> = {
  guinee: BASEMAP_PATH,
  france: FRANCE_BASEMAP_PATH,
};

async function archiveAvailable(path: string, fetcher: typeof fetch): Promise<boolean> {
  try {
    const response = await fetcher(path, { method: "HEAD" });
    const type = response.headers.get("content-type") ?? "";
    return response.ok && !type.includes("text/html");
  } catch {
    return false;
  }
}

/** Backwards-compatible single-region check used in existing tests. */
export async function basemapAvailable(fetcher: typeof fetch = fetch): Promise<boolean> {
  return archiveAvailable(BASEMAP_PATH, fetcher);
}

/** Check each optional regional file independently; one missing archive must not hide another. */
export async function availableBasemaps(fetcher: typeof fetch = fetch): Promise<BasemapRegion[]> {
  const [guinee, france] = await Promise.all([
    archiveAvailable(BASEMAP_PATH, fetcher),
    archiveAvailable(FRANCE_BASEMAP_PATH, fetcher),
  ]);
  return [ ...(guinee ? (["guinee"] as const) : []), ...(france ? (["france"] as const) : []) ];
}

/** Thème de la carte : suit le thème de l'application (attribut `data-enterprise-theme` posé sur <html>). */
export type MapTheme = "light" | "dark";

/**
 * Fond neutre (sans tuiles, ou sous les tuiles). Sombre : couleur « earth » de la variante sombre livrée avec
 * @protomaps/basemaps (aucune tuile ni teinte inventée).
 */
export const NEUTRAL_BACKGROUND: Record<MapTheme, string> = { light: "#eef1f4", dark: namedFlavor("dark").earth };

/**
 * Couleurs des tracés posés par l'application sur la carte (zones, traits des engins écartés, relecture de trajet).
 * Clair : valeurs historiques inchangées. Sombre : jetons du thème sombre de styles.css, contraste ≥ 3:1 sur les
 * couleurs de la variante sombre du fond (vérifié par basemap.test.ts).
 */
export const MAP_OVERLAY_COLORS = {
  light: {
    fleetZone: "#2f6fb0", leader: "#132338", leaderHalo: "#ffffff",
    restrictedZone: "#c14444", siteZone: "#2d70ba", otherZone: "#16856e", zoneOutline: "#285a59",
    drawFill: "#1d8f7a", drawLine: "#126a5a",
    trace: "#8a99ab", travelled: "#0667df", stop: "#e5a126", stopHalo: "#fff",
  },
  dark: {
    fleetZone: "#8bc4ff", leader: "#eef4fa", leaderHalo: "#0d1828",
    restrictedZone: "#ff9fa9", siteZone: "#8bc4ff", otherZone: "#77e3ac", zoneOutline: "#b8c9dd",
    drawFill: "#3fd08a", drawLine: "#77e3ac",
    trace: "#a9bbd0", travelled: "#8bc4ff", stop: "#ffc35c", stopHalo: "#0d1828",
  },
} as const satisfies Record<MapTheme, Record<string, string>>;
export type MapOverlayColor = keyof (typeof MAP_OVERLAY_COLORS)["light"];

/**
 * Combine disjoint regional tiles into one MapLibre style with unique sources and layer IDs.
 * Keep a single neutral background. Exclude symbol layers (no local glyphs yet).
 * Thème sombre : mêmes tuiles locales, mêmes couches (identifiants identiques), variante de couleurs « dark » du
 * paquet @protomaps/basemaps ; un changement de thème ne modifie donc que les propriétés de peinture.
 */
export function mapStyle(regions: boolean | readonly BasemapRegion[], theme: MapTheme = "light"): StyleSpecification {
  const available: readonly BasemapRegion[] = typeof regions === "boolean" ? (regions ? ["guinee"] : []) : regions;
  const background = NEUTRAL_BACKGROUND[theme];
  if (available.length === 0) {
    return {
      version: 8,
      sources: {},
      layers: [{ id: "fond-neutre", type: "background", paint: { "background-color": background } }],
    };
  }

  const sources: StyleSpecification["sources"] = {};
  const baseLayers: StyleSpecification["layers"] = [
    { id: "fond-neutre", type: "background", paint: { "background-color": background } },
  ];
  for (const region of available) {
    const sourceId = `protomaps-${region}`;
    sources[sourceId] = {
      type: "vector",
      url: `pmtiles://${BASEMAPS[region]}`,
      attribution: OSM_ATTRIBUTION,
    };
    for (const layer of layers(sourceId, namedFlavor(theme), { lang: "fr" })) {
      if (layer.type === "symbol" || layer.type === "background") continue;
      baseLayers.push({ ...layer, id: `${region}-${layer.id}` });
    }
  }
  return { version: 8, sources, layers: baseLayers };
}
