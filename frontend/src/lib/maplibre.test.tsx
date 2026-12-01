import { act, cleanup, render } from "@testing-library/react";
import { StrictMode, type ReactElement } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { FleetMap } from "../components/FleetMap";
import { GeofenceDrawMap } from "../components/GeofenceDrawMap";
import { GeofenceOverviewMap } from "../components/GeofenceOverviewMap";
import { TrackReplay } from "../components/TrackReplay";

// Comme MapLibre : le constructeur pose la classe de positionnement sur le conteneur, remove() la retire.
const maps = vi.hoisted(() => ({ created: 0, containers: [] as HTMLElement[] }));
vi.mock("maplibre-gl", () => {
  class FakeMap {
    container: HTMLElement;
    constructor(options: { container: HTMLElement }) {
      this.container = options.container;
      this.container.classList.add("maplibregl-map");
      maps.containers.push(this.container);
      maps.created += 1;
    }
    addControl() {}
    on() {}
    remove() {
      this.container.classList.remove("maplibregl-map");
    }
  }
  return { Map: FakeMap, NavigationControl: class {}, addProtocol: vi.fn(), setWorkerUrl: vi.fn() };
});

let answers: (() => void)[] = [];
beforeEach(() => {
  answers = [];
  maps.created = 0;
  maps.containers = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise<Response>((resolve) => answers.push(() => resolve(new Response("", { status: 404 }))))),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const point = { latitude: 10, longitude: -12, recorded_at: "2026-11-04T07:00:00Z", speed_kmh: 30, heading_deg: 90 };
const track = { points: [point, { ...point, recorded_at: "2026-11-04T07:01:00Z" }], gaps: [], stops: [] };
const cases: [string, ReactElement][] = [
  ["FleetMap", <FleetMap vehicles={[]} selectedId={null} onSelect={vi.fn()} />],
  ["GeofenceDrawMap", <GeofenceDrawMap value="" onChange={vi.fn()} />],
  ["GeofenceOverviewMap", <GeofenceOverviewMap zones={[]} />],
  ["TrackReplay", <TrackReplay track={track} timezone="Africa/Conakry" />],
];

it.each(cases)("%s : un montage annulé qui répond en dernier ne sort pas la carte de son cadre", async (_, element) => {
  render(<StrictMode>{element}</StrictMode>);
  expect(answers.length).toBe(4); // deux montages (mode strict), deux fonds de carte chacun
  await act(async () => answers.slice(2).forEach((answer) => answer()));
  await vi.waitFor(() => expect(maps.created).toBe(1));
  await act(async () => {
    answers.slice(0, 2).forEach((answer) => answer());
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
  expect(maps.containers[0]?.className).toContain("maplibregl-map");
  expect(maps.created).toBe(1);
});
