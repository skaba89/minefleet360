import { expect, it, vi } from "vitest";

import { namedFlavor } from "@protomaps/basemaps";

import { availableBasemaps, basemapAvailable, MAP_OVERLAY_COLORS, mapStyle, NEUTRAL_BACKGROUND } from "./basemap";

it("considère le fond absent si le serveur renvoie la page de l'application ou une erreur", async () => {
  expect(await basemapAvailable(vi.fn(async () => new Response("<html>", { status: 200, headers: { "content-type": "text/html" } })))).toBe(false);
  expect(await basemapAvailable(vi.fn(async () => new Response("", { status: 404 })))).toBe(false);
  expect(await basemapAvailable(vi.fn(async () => { throw new Error("réseau"); }))).toBe(false);
  expect(await basemapAvailable(vi.fn(async () => new Response("", { status: 200, headers: { "content-type": "application/octet-stream" } })))).toBe(true);
});

it("style : fond neutre sans fichier ; tuiles locales sans couche de texte avec le fichier", () => {
  expect(mapStyle(false).sources).toEqual({});
  const style = mapStyle(true);
  expect(JSON.stringify(style.sources)).toContain("pmtiles:///basemap/guinee.pmtiles");
  expect(JSON.stringify(style.sources)).toContain("OpenStreetMap");
  expect(style.layers.length).toBeGreaterThan(5);
  expect(style.layers.some((layer) => layer.type === "symbol")).toBe(false);
});

it("détecte séparément les fonds Guinée et France", async () => {
  const fetcher = vi.fn(async (url: RequestInfo | URL) =>
    new Response("", { status: String(url).includes("france") ? 200 : 404 }),
  ) as typeof fetch;
  expect(await availableBasemaps(fetcher)).toEqual(["france"]);
});

it("compose deux sources PMTiles locales avec des identifiants de couches uniques", () => {
  const style = mapStyle(["guinee", "france"]);
  expect(Object.keys(style.sources ?? {})).toEqual(["protomaps-guinee", "protomaps-france"]);
  expect(JSON.stringify(style.sources)).toContain("pmtiles:///basemap/france.pmtiles");
  expect(JSON.stringify(style.sources)).toContain("pmtiles:///basemap/guinee.pmtiles");
  const ids = style.layers.map((layer) => layer.id);
  expect(ids.length).toBe(new Set(ids).size);
  expect(style.layers.filter((layer) => layer.type === "background")).toHaveLength(1);
  expect(style.layers.some((layer) => layer.type === "symbol")).toBe(false);
  expect(style.layers.some((layer) => layer.id.startsWith("france-"))).toBe(true);
  expect(style.layers.some((layer) => layer.id.startsWith("guinee-"))).toBe(true);
});

// P11-20 : fond de carte sombre = variante « dark » du paquet déjà utilisé, sur les mêmes tuiles locales.
function luminance(hex: string): number {
  const rgb = hex.startsWith("rgba")
    ? hex.slice(5, -1).split(",").slice(0, 3).map((v) => Number(v) / 255)
    : [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const [r, g, b] = rgb.map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const contrast = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
};

it("thème clair par défaut : style identique ; sombre : mêmes couches et mêmes tuiles, couleurs de la variante sombre", () => {
  expect(mapStyle(["guinee", "france"])).toEqual(mapStyle(["guinee", "france"], "light"));
  expect(mapStyle(false).layers[0]).toMatchObject({ paint: { "background-color": "#eef1f4" } });
  const dark = mapStyle(["guinee", "france"], "dark");
  const light = mapStyle(["guinee", "france"], "light");
  expect(dark.sources).toEqual(light.sources);
  expect(dark.layers.map((l) => `${l.id}:${l.type}`)).toEqual(light.layers.map((l) => `${l.id}:${l.type}`));
  expect(JSON.stringify(dark.layers)).not.toEqual(JSON.stringify(light.layers));
  // Carte hors ligne ou sans fichier de tuiles : fond neutre sombre, aucune source.
  const neutral = mapStyle([], "dark");
  expect(neutral.sources).toEqual({});
  expect(neutral.layers).toEqual([{ id: "fond-neutre", type: "background", paint: { "background-color": NEUTRAL_BACKGROUND.dark } }]);
  expect(NEUTRAL_BACKGROUND.dark).toBe(namedFlavor("dark").earth);
});

it("sombre : tracés de l'application au moins 3:1 sur chaque surface étendue du fond sombre", () => {
  const flavor = namedFlavor("dark");
  const surfaces = [
    NEUTRAL_BACKGROUND.dark, flavor.background, flavor.earth, flavor.water, flavor.park_b, flavor.wood_b, flavor.buildings,
    flavor.highway, flavor.major, flavor.minor_a, flavor.runway, ...Object.values(flavor.landcover ?? {}),
  ];
  const lines = ["fleetZone", "leader", "zoneOutline", "drawLine", "trace", "travelled", "stop", "restrictedZone", "siteZone", "otherZone"] as const;
  const weak = lines.flatMap((name) => surfaces
    .filter((surface) => contrast(MAP_OVERLAY_COLORS.dark[name], surface) < 3)
    .map((surface) => `${name} ${MAP_OVERLAY_COLORS.dark[name]} / ${surface} : ${contrast(MAP_OVERLAY_COLORS.dark[name], surface).toFixed(2)}`));
  expect(weak).toEqual([]);
  // Mêmes noms de couleurs dans les deux thèmes.
  expect(Object.keys(MAP_OVERLAY_COLORS.dark)).toEqual(Object.keys(MAP_OVERLAY_COLORS.light));
});
