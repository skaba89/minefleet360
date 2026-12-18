import { afterEach, expect, it, vi } from "vitest";

import { MAP_OVERLAY_COLORS, NEUTRAL_BACKGROUND } from "./basemap";

// P11-20 : la carte suit le thème de <html> sans être recréée (sources et tracés conservés).
const fake = vi.hoisted(() => ({ paints: [] as [string, string, unknown][], styles: [] as unknown[], handlers: new Map<string, () => void>() }));
vi.mock("maplibre-gl", () => {
  class FakeMap {
    constructor(options: { style: unknown }) {
      fake.styles.push(options.style);
    }
    addControl() {}
    on(event: string, cb: () => void) {
      fake.handlers.set(event, cb);
    }
    once() {}
    isStyleLoaded() {
      return true;
    }
    getLayer(id: string) {
      return id === "fond-neutre" || id === "trace" ? { id } : undefined;
    }
    setPaintProperty(id: string, property: string, value: unknown) {
      fake.paints.push([id, property, value]);
    }
  }
  return { Map: FakeMap, NavigationControl: class {}, addProtocol: vi.fn(), setWorkerUrl: vi.fn() };
});

const { createMap, followTheme, overlayColor } = await import("./maplibre");

afterEach(() => {
  delete document.documentElement.dataset.enterpriseTheme;
  fake.paints = [];
  fake.styles = [];
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

it("crée la carte dans le thème courant puis la repeint au changement de thème, sans la recréer", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 404 })));
  document.documentElement.dataset.enterpriseTheme = "dark";
  const container = document.body.appendChild(document.createElement("div"));
  const created = await createMap(container, () => false);
  expect(JSON.stringify(fake.styles[0])).toContain(NEUTRAL_BACKGROUND.dark);
  expect(overlayColor("trace")).toBe(MAP_OVERLAY_COLORS.dark.trace);
  followTheme(created!.map, "trace", { "line-color": "trace" });
  followTheme(created!.map, "absente", { "line-color": "leader" });

  document.documentElement.dataset.enterpriseTheme = "light";
  await flush();
  expect(fake.paints).toEqual([
    ["fond-neutre", "background-color", NEUTRAL_BACKGROUND.light],
    ["trace", "line-color", MAP_OVERLAY_COLORS.light.trace],
  ]);
  expect(fake.styles).toHaveLength(1);

  // Carte retirée : plus aucune peinture.
  fake.handlers.get("remove")?.();
  fake.paints = [];
  document.documentElement.dataset.enterpriseTheme = "dark";
  await flush();
  expect(fake.paints).toEqual([]);
});

it("thème clair par défaut (aucun attribut) : couleurs historiques", () => {
  expect(overlayColor("leader")).toBe("#132338");
  expect(overlayColor("travelled")).toBe("#0667df");
});
