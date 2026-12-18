import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { FleetMap, type MapVehicle } from "./FleetMap";

// jsdom n'a pas de WebGL : MapLibre est simulé ; les marqueurs HTML (vrais boutons) sont rendus dans le conteneur.
const calls = vi.hoisted(() => ({
  setData: vi.fn(), setLeaders: vi.fn(), fitBounds: vi.fn(), easeTo: vi.fn(), addProtocol: vi.fn(), positions: new Map<HTMLElement, [number, number]>(),
  offsets: new Map<HTMLElement, [number, number]>(), zoom: 6, handlers: new Map<string, (() => void)[]>(),
}));
vi.mock("maplibre-gl", () => {
  class FakeMap {
    container: HTMLElement;
    constructor(options: { container: HTMLElement }) {
      this.container = options.container;
    }
    addControl() {}
    on(event: string, cb: () => void) {
      if (event === "load") setTimeout(cb, 0);
      else calls.handlers.set(event, [...(calls.handlers.get(event) ?? []), cb]);
    }
    // Projection simplifiée (1 pixel = 0,001°) : assez pour séparer ou superposer des marqueurs de 48 px.
    project([lng, lat]: [number, number]) {
      return { x: (lng + 180) * 1000, y: (90 - lat) * 1000 };
    }
    unproject([x, y]: [number, number]) {
      return { lng: x / 1000 - 180, lat: 90 - y / 1000 };
    }
    getMaxZoom() {
      return 19;
    }
    addSource() {}
    addLayer() {}
    getSource(id: string) {
      // Les traits des engins écartés ont leur propre source : les zones restent observées par `setData`.
      return { setData: id === "marker-leaders" ? calls.setLeaders : calls.setData };
    }
    fitBounds(...args: unknown[]) {
      calls.fitBounds(...args);
    }
    easeTo(...args: unknown[]) {
      calls.easeTo(...args);
    }
    getZoom() {
      return calls.zoom;
    }
    remove() {}
  }
  class FakeMarker {
    element: HTMLElement;
    lngLat = { lng: 0, lat: 0 };
    constructor(options: { element: HTMLElement }) {
      this.element = options.element;
      // Comme MapLibre : la classe porte la position absolue du marqueur (maplibre-gl.css).
      this.element.classList.add("maplibregl-marker");
    }
    setLngLat(value: [number, number]) {
      this.lngLat = { lng: value[0], lat: value[1] };
      calls.positions.set(this.element, value);
      return this;
    }
    getLngLat() {
      return this.lngLat;
    }
    setOffset(value: [number, number]) {
      calls.offsets.set(this.element, value);
      return this;
    }
    addTo(map: FakeMap) {
      map.container.appendChild(this.element);
      return this;
    }
    remove() {
      this.element.remove();
    }
  }
  class LngLatBounds {
    extend() {
      return this;
    }
  }
  const api = { Map: FakeMap, Marker: FakeMarker, LngLatBounds, NavigationControl: class {}, addProtocol: calls.addProtocol, setWorkerUrl: vi.fn() };
  return api;
});

const truck = (extra: Partial<MapVehicle> = {}): MapVehicle => ({
  id: "v1", label: "CAM-01", latitude: 10.1, longitude: -12.9, state: "moving", stateLabel: "En mouvement",
  speedText: "32.0 km/h", recordedText: "04/11/2026 08:00", ...extra,
});

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 404 })));
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  calls.positions.clear();
  calls.offsets.clear();
  calls.handlers.clear();
  calls.zoom = 6;
  calls.fitBounds.mockReset();
  calls.setData.mockReset();
  calls.setLeaders.mockReset();
  calls.easeTo.mockReset();
  calls.addProtocol.mockReset();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("place chaque engin à sa position mesurée, avec un libellé accessible complet", async () => {
  render(<FleetMap vehicles={[truck(), truck({ id: "v2", label: "CAM-02", state: "offline", stateLabel: "Signal ancien ou invalide", speedText: "vitesse inconnue" })]} selectedId={null} onSelect={vi.fn()} />);
  const fresh = await screen.findByRole("button", { name: /CAM-01 · En mouvement · 32.0 km\/h · position mesurée 04\/11\/2026 08:00/ });
  const stale = screen.getByRole("button", { name: /CAM-02 · Signal ancien ou invalide/ });
  expect(fresh.className).toContain("fleet-marker--moving");
  expect(stale.className).toContain("fleet-marker--offline");
  expect(calls.positions.get(fresh)).toEqual([-12.9, 10.1]);
  expect(calls.fitBounds).toHaveBeenCalled();
  // Fond absent : aucun protocole PMTiles enregistré, fond neutre annoncé.
  expect(calls.addProtocol).not.toHaveBeenCalled();
  expect(screen.getByText(/Fond de carte non installé/)).toBeTruthy();
});

it("déplace le marqueur sur la nouvelle mesure et met à jour son état", async () => {
  const { rerender } = render(<FleetMap vehicles={[truck()]} selectedId={null} onSelect={vi.fn()} />);
  const marker = await screen.findByRole("button", { name: /CAM-01/ });
  rerender(<FleetMap vehicles={[truck({ latitude: 10.2, longitude: -12.8, state: "offline", stateLabel: "Signal ancien ou invalide" })]} selectedId={null} onSelect={vi.fn()} />);
  expect(calls.positions.get(marker)).toEqual([-12.8, 10.2]); // animation réduite : saut direct sur la mesure
  expect(marker.getAttribute("aria-label")).toMatch(/Signal ancien ou invalide/);
});

it("ignore une position invalide et retire un engin qui n'est plus transmis", async () => {
  const { rerender } = render(<FleetMap vehicles={[truck(), truck({ id: "bad", label: "BAD", latitude: 120 })]} selectedId={null} onSelect={vi.fn()} />);
  await screen.findByRole("button", { name: /CAM-01/ });
  expect(screen.queryByRole("button", { name: /BAD/ })).toBeNull();
  rerender(<FleetMap vehicles={[]} selectedId={null} onSelect={vi.fn()} />);
  await waitFor(() => expect(screen.queryByRole("button", { name: /CAM-01/ })).toBeNull());
});

it("sélectionne un engin au clic et affiche les zones des sites", async () => {
  const onSelect = vi.fn();
  render(<FleetMap vehicles={[truck()]} geofences={[{ id: "g1", name: "Carrière", coordinates: [[-13, 10], [-12.9, 10], [-12.9, 10.1], [-13, 10]] }]} selectedId={null} onSelect={onSelect} />);
  fireEvent.click(await screen.findByRole("button", { name: /CAM-01/ }));
  expect(onSelect).toHaveBeenCalledWith("v1");
  await waitFor(() => expect(calls.setData).toHaveBeenCalled());
  const data = calls.setData.mock.calls.at(-1)![0] as { features: { properties: { name: string } }[] };
  expect(data.features[0]!.properties.name).toBe("Carrière");
});

it("enregistre le protocole PMTiles quand le fond auto-hébergé est servi", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 200, headers: { "content-type": "application/octet-stream" } })));
  render(<FleetMap vehicles={[truck()]} selectedId={null} onSelect={vi.fn()} />);
  await act(async () => {});
  await screen.findByRole("button", { name: /CAM-01/ });
  expect(screen.queryByText(/Fond de carte non installé/)).toBeNull();
});

it("oriente une flèche selon le cap mesuré, seulement en mouvement et si l'équipement l'envoie", async () => {
  render(<FleetMap vehicles={[
    truck({ headingDeg: 92 }),
    truck({ id: "v2", label: "CAM-02", headingDeg: null }),
    truck({ id: "v3", label: "CAM-03", state: "stopped", stateLabel: "À l'arrêt", headingDeg: 180 }),
  ]} selectedId={null} onSelect={vi.fn()} />);
  const moving = await screen.findByRole("button", { name: /CAM-01 · En mouvement · 32.0 km\/h · cap 92° \(E\)/ });
  expect((moving.querySelector(".fleet-marker-arrow") as HTMLElement).style.transform).toBe("rotate(92deg)");
  for (const name of [/CAM-02/, /CAM-03/]) {
    const marker = screen.getByRole("button", { name });
    expect(marker.querySelector(".fleet-marker-arrow")).toBeNull();
    expect(marker.getAttribute("aria-label")).not.toMatch(/cap/);
  }
});

it("shows the category pictogram for each fleet vehicle without changing its GPS status", async () => {
  render(<FleetMap vehicles={[
    truck({ typeIcon: "dump-truck" }),
    truck({ id: "v2", label: "PEL-01", typeIcon: "excavator", state: "offline", stateLabel: "Signal ancien" }),
  ]} selectedId={null} onSelect={vi.fn()} />);
  const truckMarker = await screen.findByRole("button", { name: /CAM-01/ });
  const excavatorMarker = screen.getByRole("button", { name: /PEL-01/ });
  expect(truckMarker.querySelector(".fleet-marker-type-icon use")?.getAttribute("href")).toBe("/fleet-icons.svg#dump-truck");
  expect(excavatorMarker.querySelector(".fleet-marker-type-icon use")?.getAttribute("href")).toBe("/fleet-icons.svg#excavator");
  expect(excavatorMarker.className).toContain("fleet-marker--offline");
  expect(calls.positions.get(excavatorMarker)).toEqual([-12.9, 10.1]);
});

it("conserve chaque silhouette SVG pendant les nouvelles mesures et changements d'état GPS", async () => {
  const onSelect = vi.fn();
  const { rerender } = render(
    <FleetMap
      vehicles={[
        truck({ typeIcon: "dump-truck", state: "moving" }),
        truck({ id: "exc", label: "PEL-01", typeIcon: "excavator", latitude: 10.3, longitude: -12.7 }),
      ]}
      selectedId="v1"
      onSelect={onSelect}
    />,
  );
  const selected = await screen.findByRole("button", { name: /CAM-01/ });
  const excavator = screen.getByRole("button", { name: /PEL-01/ });
  expect(selected.querySelector("use")?.getAttribute("href")).toBe("/fleet-icons.svg#dump-truck");
  expect(excavator.querySelector("use")?.getAttribute("href")).toBe("/fleet-icons.svg#excavator");
  expect(selected.className).toContain("fleet-marker--selected");

  rerender(
    <FleetMap
      vehicles={[
        truck({ typeIcon: "dump-truck", latitude: 10.4, longitude: -12.5, state: "offline", stateLabel: "Signal ancien ou invalide" }),
        truck({ id: "exc", label: "PEL-01", typeIcon: "excavator", latitude: 10.5, longitude: -12.6 }),
      ]}
      selectedId="v1"
      onSelect={onSelect}
    />,
  );
  expect(calls.positions.get(selected)).toEqual([-12.5, 10.4]);
  expect(calls.positions.get(excavator)).toEqual([-12.6, 10.5]);
  expect(selected.querySelector("use")?.getAttribute("href")).toBe("/fleet-icons.svg#dump-truck");
  expect(excavator.querySelector("use")?.getAttribute("href")).toBe("/fleet-icons.svg#excavator");
  expect(selected.className).toContain("fleet-marker--offline");
  expect(selected.className).toContain("fleet-marker--selected");
  fireEvent.click(excavator);
  expect(onSelect).toHaveBeenCalledWith("exc");
});

it("met à jour l'icône quand la catégorie du véhicule change, sans déplacer sa position", async () => {
  const { rerender } = render(
    <FleetMap vehicles={[truck({ typeIcon: "road-truck" })]} selectedId={null} onSelect={vi.fn()} />,
  );
  const marker = await screen.findByRole("button", { name: /CAM-01/ });
  expect(marker.querySelector("use")?.getAttribute("href")).toBe("/fleet-icons.svg#road-truck");
  rerender(
    <FleetMap vehicles={[truck({ typeIcon: "tanker" })]} selectedId={null} onSelect={vi.fn()} />,
  );
  expect(marker.querySelector("use")?.getAttribute("href")).toBe("/fleet-icons.svg#tanker");
  expect(calls.positions.get(marker)).toEqual([-12.9, 10.1]);
});

it("utilise une silhouette SVG locale de repli si la catégorie n'est pas disponible", async () => {
  render(<FleetMap vehicles={[truck()]} selectedId={null} onSelect={vi.fn()} />);
  const marker = await screen.findByRole("button", { name: /CAM-01/ });
  expect(marker.querySelector("use")?.getAttribute("href")).toBe("/fleet-icons.svg#fleet");
  expect(marker.querySelector(".fleet-marker-type-icon")?.getAttribute("aria-hidden")).toBe("true");
});

it("suit les nouvelles positions mesurées du véhicule sélectionné sans interpolation fictive", async () => {
  const { rerender } = render(<FleetMap vehicles={[truck()]} selectedId="v1" onSelect={vi.fn()} />);
  await screen.findByRole("button", { name: /CAM-01/ });
  await waitFor(() => expect(calls.easeTo).toHaveBeenCalled());
  expect(calls.easeTo.mock.lastCall?.[0]).toMatchObject({ center: [-12.9, 10.1] });
  calls.easeTo.mockClear();

  rerender(<FleetMap vehicles={[truck({ latitude: 10.2, longitude: -12.8 })]} selectedId="v1" onSelect={vi.fn()} />);
  await waitFor(() => expect(calls.easeTo).toHaveBeenCalledTimes(1));
  expect(calls.easeTo.mock.lastCall?.[0]).toMatchObject({ center: [-12.8, 10.2] });
  calls.easeTo.mockClear();

  // Only the visual signal status changes: no camera movement without a new GPS measure.
  rerender(<FleetMap vehicles={[truck({ latitude: 10.2, longitude: -12.8, state: "offline" })]} selectedId="v1" onSelect={vi.fn()} />);
  expect(calls.easeTo).not.toHaveBeenCalled();
});

it("permet de suspendre et reprendre le suivi GPS du véhicule sans arrêter son marqueur", async () => {
  const { rerender } = render(<FleetMap vehicles={[truck()]} selectedId="v1" onSelect={vi.fn()} />);
  await screen.findByRole("button", { name: /CAM-01/ });
  const toggle = screen.getByRole("button", { name: "Suivi automatique activé" });
  fireEvent.click(toggle);
  expect(screen.getByRole("button", { name: "Activer le suivi automatique" }).getAttribute("aria-pressed")).toBe("false");
  calls.easeTo.mockClear();

  rerender(<FleetMap vehicles={[truck({ latitude: 10.3, longitude: -12.7 })]} selectedId="v1" onSelect={vi.fn()} />);
  expect(calls.easeTo).not.toHaveBeenCalled();
  expect(calls.positions.get(screen.getByRole("button", { name: /CAM-01/ }))).toEqual([-12.7, 10.3]);

  fireEvent.click(screen.getByRole("button", { name: "Activer le suivi automatique" }));
  await waitFor(() => expect(calls.easeTo).toHaveBeenCalledTimes(1));
  expect(calls.easeTo.mock.lastCall?.[0]).toMatchObject({ center: [-12.7, 10.3] });
});

it("écarte deux engins superposés sans changer leur position mesurée, et le signale", async () => {
  render(<FleetMap vehicles={[truck(), truck({ id: "v2", label: "CAM-02" })]} selectedId={null} onSelect={vi.fn()} />);
  const first = await screen.findByRole("button", { name: /CAM-01/ });
  const second = screen.getByRole("button", { name: /CAM-02/ });
  // Position géographique inchangée : seul l'affichage est décalé (en pixels).
  expect(calls.positions.get(first)).toEqual([-12.9, 10.1]);
  expect(calls.positions.get(second)).toEqual([-12.9, 10.1]);
  const [ax, ay] = calls.offsets.get(first)!;
  const [bx, by] = calls.offsets.get(second)!;
  // Marqueurs de 48 × 44 px : séparés horizontalement ou verticalement, aucune cible recouverte.
  expect(Math.abs(ax - bx) >= 48 || Math.abs(ay - by) >= 44).toBe(true);
  for (const marker of [first, second]) {
    expect(marker.className).toContain("fleet-marker--displaced");
    expect(marker.getAttribute("aria-label")).toMatch(/affiché à l'écart de sa position mesurée/);
  }
  // Un trait par marqueur écarté, partant de la position mesurée, et un point sur cette position.
  const leaders = calls.setLeaders.mock.calls.at(-1)![0] as { features: { geometry: { type: string; coordinates: unknown } }[] };
  const lines = leaders.features.filter((f) => f.geometry.type === "LineString");
  expect(lines).toHaveLength(2);
  for (const line of lines) expect((line.geometry.coordinates as [number, number][])[0]).toEqual([-12.9, 10.1]);
  expect(leaders.features.filter((f) => f.geometry.type === "Point").map((f) => f.geometry.coordinates)).toEqual([[-12.9, 10.1], [-12.9, 10.1]]);
  // La mention suit une mise à jour d'état postérieure au placement des marqueurs : l'attendre (instabilité CI sous charge).
  expect(await screen.findByText(/Engins proches/)).toBeTruthy();
});

it("n'écarte pas des engins éloignés et ne montre alors aucune mention d'écart", async () => {
  render(<FleetMap vehicles={[truck(), truck({ id: "v2", label: "CAM-02", latitude: 10.3, longitude: -12.7 })]} selectedId={null} onSelect={vi.fn()} />);
  const first = await screen.findByRole("button", { name: /CAM-01/ });
  expect(calls.offsets.get(first) ?? [0, 0]).toEqual([0, 0]);
  expect(first.className).not.toContain("fleet-marker--displaced");
  expect((calls.setLeaders.mock.calls.at(-1)![0] as { features: unknown[] }).features).toEqual([]);
  expect(first.getAttribute("aria-label")).not.toMatch(/écart/);
  expect(screen.queryByText(/Engins proches/)).toBeNull();
});

it("regroupe un grand nombre d'engins proches en un bouton qui en donne le nombre et zoome sur eux", async () => {
  const many = Array.from({ length: 10 }, (_, i) => truck({ id: `v${i}`, label: `CAM-${String(i).padStart(2, "0")}`, longitude: -12.9 + i * 0.000001 }));
  const onSelect = vi.fn();
  render(<FleetMap vehicles={many} selectedId={null} onSelect={onSelect} />);
  const cluster = await screen.findByRole("button", { name: /^10 engins proches : CAM-00, CAM-01/ });
  expect(cluster.textContent).toBe("10");
  expect(cluster.getAttribute("aria-label")).not.toMatch(/dernière position connue/);
  // Les engins regroupés ne sont plus des cibles séparées sur la carte (ils restent dans la liste de la page).
  expect(screen.queryByRole("button", { name: /^CAM-03/ })).toBeNull();
  calls.fitBounds.mockClear();
  // P8-07 : le bouton ouvre d'abord la liste des engins ; le zoom sur le groupe y reste proposé.
  fireEvent.click(cluster);
  expect(calls.fitBounds).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Zoomer sur ce groupe" }));
  expect(calls.fitBounds).toHaveBeenCalledTimes(1);
  expect(onSelect).not.toHaveBeenCalled();
  expect(screen.getByText(/Engins proches/)).toBeTruthy();
});

it("au zoom maximal, écarte les engins au lieu de les regrouper", async () => {
  calls.zoom = 19;
  const many = Array.from({ length: 10 }, (_, i) => truck({ id: `v${i}`, label: `CAM-${String(i).padStart(2, "0")}` }));
  render(<FleetMap vehicles={many} selectedId={null} onSelect={vi.fn()} />);
  await screen.findByRole("button", { name: /^CAM-00/ });
  expect(screen.getAllByRole("button", { name: /^CAM-/ })).toHaveLength(10);
  expect(screen.queryByRole("button", { name: /^\d+ engins proches/ })).toBeNull();
});

it("recalcule la disposition après un zoom de la carte", async () => {
  render(<FleetMap vehicles={[truck(), truck({ id: "v2", label: "CAM-02", latitude: 10.1001 })]} selectedId={null} onSelect={vi.fn()} />);
  const first = await screen.findByRole("button", { name: /CAM-01/ });
  expect(first.className).toContain("fleet-marker--displaced");
  // Au zoom maximal la projection écarte les deux mesures (simulé ici par une projection agrandie).
  calls.zoom = 19;
  const map = (await import("maplibre-gl")).Map.prototype as unknown as { project: (p: [number, number]) => { x: number; y: number } };
  const original = map.project;
  map.project = ([lng, lat]) => ({ x: (lng + 180) * 1_000_000, y: (90 - lat) * 1_000_000 });
  try {
    act(() => calls.handlers.get("zoomend")?.forEach((cb) => cb()));
    expect(first.className).not.toContain("fleet-marker--displaced");
    expect(calls.offsets.get(first)).toEqual([0, 0]);
  } finally {
    map.project = original;
  }
});

it("garde la classe MapLibre de position absolue : le marqueur reste sur sa position mesurée", async () => {
  const { rerender } = render(<FleetMap vehicles={[truck(), truck({ id: "v2", label: "CAM-02", latitude: 10.3 })]} selectedId={null} onSelect={vi.fn()} />);
  const first = await screen.findByRole("button", { name: /CAM-01/ });
  rerender(<FleetMap vehicles={[truck({ state: "offline", stateLabel: "Signal ancien" }), truck({ id: "v2", label: "CAM-02", latitude: 10.3 })]} selectedId="v1" onSelect={vi.fn()} />);
  // Une réécriture de className retirait `maplibregl-marker` : le marqueur quittait sa position (flux de la page).
  for (const marker of screen.getAllByRole("button", { name: /^CAM-0/ })) expect(marker.classList.contains("maplibregl-marker")).toBe(true);
  expect(first.classList.contains("fleet-marker--offline")).toBe(true);
  expect(first.classList.contains("fleet-marker--moving")).toBe(false);
  expect(first.classList.contains("fleet-marker--selected")).toBe(true);
});

it("P8-07 : le regroupement ouvre au clavier une liste des engins, silhouettes et état du signal compris", async () => {
  const many = Array.from({ length: 10 }, (_, i) =>
    truck({
      id: `v${i}`, label: `CAM-${String(i).padStart(2, "0")}`, longitude: -12.9 + i * 0.000001, typeIcon: i === 1 ? "excavator" : "dump-truck",
      ...(i === 1 ? { state: "offline" as const, stateLabel: "Signal ancien ou invalide", speedText: "vitesse inconnue", recordedText: "04/11/2026 06:12" } : {}),
    }),
  );
  const onSelect = vi.fn();
  render(<FleetMap vehicles={many} selectedId={null} onSelect={onSelect} />);
  const cluster = await screen.findByRole("button", { name: /^10 engins proches : CAM-00, CAM-01/ });
  // Une dernière position connue n'est jamais confondue avec une position en direct, même regroupée.
  expect(cluster.getAttribute("aria-label")).toMatch(/dont 1 en dernière position connue/);
  expect(cluster.getAttribute("aria-expanded")).toBe("false");
  calls.fitBounds.mockClear();
  fireEvent.click(cluster);
  expect(cluster.getAttribute("aria-expanded")).toBe("true");
  const list = screen.getByRole("region", { name: /10 engins proches/ });
  expect(cluster.getAttribute("aria-controls")).toBe(list.id);
  expect(calls.fitBounds).not.toHaveBeenCalled();
  const items = within(list).getAllByRole("button", { name: /^CAM-/ });
  expect(items).toHaveLength(10);
  // Le focus passe dans la liste : chaque engin est atteignable au clavier.
  expect(document.activeElement).toBe(items[0]);
  const stale = within(list).getByRole("button", { name: /^CAM-01 · Signal ancien ou invalide · vitesse inconnue · position mesurée 04\/11\/2026 06:12/ });
  expect(stale.className).toContain("fleet-cluster-item--offline");
  expect(stale.querySelector("use")?.getAttribute("href")).toBe("/fleet-icons.svg#excavator");
  expect(items[0]!.querySelector("use")?.getAttribute("href")).toBe("/fleet-icons.svg#dump-truck");
  // Les entrées de la liste ne sont pas des marqueurs posés sur la carte.
  expect(stale.classList.contains("fleet-marker")).toBe(false);
  fireEvent.click(stale);
  expect(onSelect).toHaveBeenCalledWith("v1");
  fireEvent.click(within(list).getByRole("button", { name: "Zoomer sur ce groupe" }));
  expect(calls.fitBounds).toHaveBeenCalledTimes(1);
  // Échap ferme la liste et rend le focus au bouton de regroupement.
  fireEvent.keyDown(within(list).getAllByRole("button")[0]!, { key: "Escape" });
  expect(screen.queryByRole("region", { name: /10 engins proches/ })).toBeNull();
  expect(cluster.getAttribute("aria-expanded")).toBe("false");
  expect(document.activeElement).toBe(cluster);
});

it("P8-07 : deux engins proches qui bougent sautent sur leur nouvelle mesure, sans glissement qui les superposerait", async () => {
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  // Animation possible mais jamais jouée ici : seule une position posée sans animation est visible.
  vi.stubGlobal("requestAnimationFrame", vi.fn(() => 1));
  vi.stubGlobal("cancelAnimationFrame", vi.fn());
  const { rerender } = render(<FleetMap vehicles={[truck(), truck({ id: "v2", label: "CAM-02" })]} selectedId={null} onSelect={vi.fn()} />);
  const first = await screen.findByRole("button", { name: /^CAM-01/ });
  const second = screen.getByRole("button", { name: /^CAM-02/ });
  rerender(<FleetMap vehicles={[truck({ latitude: 10.2, longitude: -12.8 }), truck({ id: "v2", label: "CAM-02", latitude: 10.2, longitude: -12.8 })]} selectedId={null} onSelect={vi.fn()} />);
  // Le décalage d'affichage est calculé sur la mesure : le marqueur doit y être tout de suite.
  expect(calls.positions.get(first)).toEqual([-12.8, 10.2]);
  expect(calls.positions.get(second)).toEqual([-12.8, 10.2]);
  expect(first.className).toContain("fleet-marker--displaced");
});

it("P8-07 : un engin isolé continue de glisser vers sa nouvelle mesure", async () => {
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal("requestAnimationFrame", vi.fn((cb: FrameRequestCallback) => frames.push(cb)));
  vi.stubGlobal("cancelAnimationFrame", vi.fn());
  const { rerender } = render(<FleetMap vehicles={[truck()]} selectedId={null} onSelect={vi.fn()} />);
  const marker = await screen.findByRole("button", { name: /^CAM-01/ });
  rerender(<FleetMap vehicles={[truck({ latitude: 10.2, longitude: -12.8 })]} selectedId={null} onSelect={vi.fn()} />);
  expect(calls.positions.get(marker)).toEqual([-12.9, 10.1]);
  expect(frames.length).toBeGreaterThan(0);
});

it("P9-15 (#1033) : un groupe contenant une dernière position connue est marqué comme tel, sinon non", async () => {
  const many = (staleIndex: number | null) =>
    Array.from({ length: 10 }, (_, i) =>
      truck({
        id: `v${i}`, label: `CAM-${String(i).padStart(2, "0")}`, longitude: -12.9 + i * 0.000001,
        ...(i === staleIndex ? { state: "offline" as const, stateLabel: "Signal ancien ou invalide" } : {}),
      }),
    );
  const { rerender } = render(<FleetMap vehicles={many(null)} selectedId={null} onSelect={vi.fn()} />);
  const cluster = await screen.findByRole("button", { name: /^10 engins proches/ });
  expect(cluster.classList.contains("fleet-cluster--stale")).toBe(false);
  rerender(<FleetMap vehicles={many(4)} selectedId={null} onSelect={vi.fn()} />);
  expect(cluster.classList.contains("fleet-cluster--stale")).toBe(true);
  expect(cluster.getAttribute("aria-label")).toMatch(/dont 1 en dernière position connue \(signal ancien\)/);
  // La classe MapLibre de position absolue survit au changement d'état du groupe.
  expect(cluster.classList.contains("maplibregl-marker")).toBe(true);
});

it("P9-15 (#1033) : la liste d'un groupe se ferme quand plus aucun de ses engins n'est transmis", async () => {
  const many = Array.from({ length: 10 }, (_, i) => truck({ id: `v${i}`, label: `CAM-${String(i).padStart(2, "0")}`, longitude: -12.9 + i * 0.000001 }));
  const { rerender } = render(<FleetMap vehicles={many} selectedId={null} onSelect={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: /^10 engins proches/ }));
  expect(screen.getByRole("region", { name: /10 engins proches/ })).toBeTruthy();
  // Positions devenues invalides : aucune position de remplacement, la liste disparaît.
  rerender(<FleetMap vehicles={many.map((v) => ({ ...v, latitude: Number.NaN }))} selectedId={null} onSelect={vi.fn()} />);
  await waitFor(() => expect(screen.queryByRole("region", { name: /engins proches/ })).toBeNull());
  expect(screen.queryByRole("button", { name: /engins proches/ })).toBeNull();
});
