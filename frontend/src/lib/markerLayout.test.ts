import { expect, it } from "vitest";

import { CLUSTER_SIZE, layoutMarkers, type MarkerBox } from "./markerLayout";

const box = (id: string, x: number, y: number, width = 48, height = 44): MarkerBox => ({ id, x, y, width, height });

/** Rectangles réellement affichés (marqueurs écartés compris, regroupés exclus). */
function shownRects(boxes: MarkerBox[], layout: ReturnType<typeof layoutMarkers>) {
  const clustered = new Set(layout.clusters.flatMap((c) => c.ids));
  const rects = boxes
    .filter((b) => !clustered.has(b.id))
    .map((b) => {
      const [dx, dy] = layout.offsets.get(b.id) ?? [0, 0];
      return { id: b.id, left: b.x + dx - b.width / 2, right: b.x + dx + b.width / 2, top: b.y + dy - b.height, bottom: b.y + dy };
    });
  for (const c of layout.clusters) {
    // Bouton de regroupement tel qu'affiché : point d'ancrage moyen plus son éventuel décalage d'affichage.
    const [dx, dy] = c.offset ?? [0, 0];
    rects.push({ id: c.ids.join("+"), left: c.x + dx - CLUSTER_SIZE / 2, right: c.x + dx + CLUSTER_SIZE / 2, top: c.y + dy - CLUSTER_SIZE, bottom: c.y + dy });
  }
  return rects;
}

function overlapping(rects: ReturnType<typeof shownRects>): string[] {
  const pairs: string[] = [];
  rects.forEach((a, i) =>
    rects.slice(i + 1).forEach((b) => {
      if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) pairs.push(`${a.id}/${b.id}`);
    }),
  );
  return pairs;
}

it("laisse à leur position les marqueurs qui ne se recouvrent pas", () => {
  const boxes = [box("a", 100, 100), box("b", 200, 100), box("c", 100, 200)];
  const layout = layoutMarkers(boxes, { allowClusters: true });
  expect(layout.offsets.size).toBe(0);
  expect(layout.clusters).toEqual([]);
});

it("écarte deux engins superposés sans qu'aucune cible ne reste recouverte, du côté où chacun se trouve", () => {
  const boxes = [box("gauche", 100, 100), box("droite", 110, 100)];
  const layout = layoutMarkers(boxes, { allowClusters: true });
  expect(layout.clusters).toEqual([]);
  expect([...layout.offsets.keys()].sort()).toEqual(["droite", "gauche"]);
  expect(overlapping(shownRects(boxes, layout))).toEqual([]);
  expect(layout.offsets.get("gauche")![0]).toBeLessThan(0);
  expect(layout.offsets.get("droite")![0]).toBeGreaterThan(0);
});

it("écarte des engins exactement au même point (même aire de chargement)", () => {
  const boxes = ["c1", "c2", "c3", "c4"].map((id) => box(id, 300, 300));
  const layout = layoutMarkers(boxes, { allowClusters: true });
  expect(layout.offsets.size).toBe(4);
  expect(overlapping(shownRects(boxes, layout))).toEqual([]);
});

it("propage l'écartement quand le cercle recouvre un voisin, sans aucun recouvrement final", () => {
  const boxes = [box("a", 200, 200), box("b", 200, 200), box("c", 200, 200), box("d", 250, 200), box("e", 330, 200)];
  const layout = layoutMarkers(boxes, { allowClusters: true });
  expect(overlapping(shownRects(boxes, layout))).toEqual([]);
});

it("regroupe au-delà de huit engins proches en un bouton qui en donne le nombre", () => {
  const boxes = Array.from({ length: 10 }, (_, i) => box(`e${i}`, 400 + i, 300));
  const layout = layoutMarkers(boxes, { allowClusters: true });
  expect(layout.clusters).toHaveLength(1);
  expect(layout.clusters[0]!.ids).toHaveLength(10);
  expect(layout.offsets.size).toBe(0);
});

it("au zoom maximal, écarte même un grand groupe (zoomer ne les séparerait plus)", () => {
  const boxes = Array.from({ length: 10 }, (_, i) => box(`e${i}`, 400, 300));
  const layout = layoutMarkers(boxes, { allowClusters: false });
  expect(layout.clusters).toEqual([]);
  expect(layout.offsets.size).toBe(10);
  expect(overlapping(shownRects(boxes, layout))).toEqual([]);
});

it("tient compte de la largeur des marqueurs étiquetés", () => {
  const boxes = [box("CAM-001", 100, 100, 130, 44), box("CAM-002", 100, 100, 130, 44), box("PEL-01", 100, 100, 110, 44)];
  const layout = layoutMarkers(boxes, { allowClusters: true });
  expect(overlapping(shownRects(boxes, layout))).toEqual([]);
});

it("déplace le moins possible : deux voisins qui se touchent sont seulement écartés de quelques pixels", () => {
  const boxes = [box("a", 100, 100), box("b", 140, 100)];
  const layout = layoutMarkers(boxes, { allowClusters: true });
  expect(overlapping(shownRects(boxes, layout))).toEqual([]);
  for (const id of ["a", "b"]) {
    const [dx, dy] = layout.offsets.get(id)!;
    expect(Math.hypot(dx, dy)).toBeLessThan(10);
  }
});

it("ne laisse aucun marqueur sous un bouton de la carte, ni ne pousse hors du cadre un marqueur qui y était", () => {
  const bounds = { left: 0, top: 0, right: 400, bottom: 300 };
  const zoomButtons = { left: 360, top: 10, right: 390, bottom: 70 };
  const boxes = [box("sous-le-zoom", 370, 60), box("coin", 30, 50), box("coin-2", 35, 50)];
  const layout = layoutMarkers(boxes, { allowClusters: true, bounds, obstacles: [zoomButtons] });
  const rects = shownRects(boxes, layout);
  expect(overlapping(rects)).toEqual([]);
  for (const r of rects) {
    expect(r.left < zoomButtons.right && zoomButtons.left < r.right && r.top < zoomButtons.bottom && zoomButtons.top < r.bottom).toBe(false);
    expect(r.left).toBeGreaterThanOrEqual(0);
    expect(r.top).toBeGreaterThanOrEqual(0);
    expect(r.right).toBeLessThanOrEqual(400);
  }
});

it("regroupe plutôt qu'écarter quand le cadre est trop petit pour séparer les engins", () => {
  const bounds = { left: 0, top: 0, right: 60, bottom: 50 };
  const boxes = [box("a", 30, 46), box("b", 30, 46)];
  const layout = layoutMarkers(boxes, { allowClusters: true, bounds });
  expect(layout.clusters).toEqual([{ ids: ["a", "b"], x: 30, y: 46 }]);
  expect(layout.offsets.size).toBe(0);
});

it("P8-07 : ne laisse jamais le bouton de regroupement sous les boutons de zoom ni hors du cadre", () => {
  const bounds = { left: 0, top: 0, right: 374, bottom: 320 };
  const zoomButtons = { left: 335, top: 10, right: 364, bottom: 70 };
  const boxes = Array.from({ length: 10 }, (_, i) => box(`e${i}`, 355 + (i % 3), 60));
  const layout = layoutMarkers(boxes, { allowClusters: true, bounds, obstacles: [zoomButtons] });
  expect(layout.clusters).toHaveLength(1);
  const rects = shownRects(boxes, layout);
  expect(overlapping(rects)).toEqual([]);
  for (const r of rects) {
    expect(r.left < zoomButtons.right && zoomButtons.left < r.right && r.top < zoomButtons.bottom && zoomButtons.top < r.bottom).toBe(false);
    expect(r.left).toBeGreaterThanOrEqual(0);
    expect(r.right).toBeLessThanOrEqual(374);
    expect(r.top).toBeGreaterThanOrEqual(0);
  }
});

it("P8-07 : au zoom maximal, des engins impossibles à écarter dans le cadre sont regroupés plutôt que superposés", () => {
  const bounds = { left: 0, top: 0, right: 374, bottom: 320 };
  const zoomButtons = { left: 335, top: 10, right: 364, bottom: 70 };
  // Aire de chargement dans le coin, sous les boutons de zoom, en écran étroit (390 px).
  for (const n of [2, 7, 10, 13]) {
    const boxes = Array.from({ length: n }, (_, i) => box(`e${String(i).padStart(2, "0")}`, 350 + (i % 4) * 5, 50 + (i % 3) * 6));
    const layout = layoutMarkers(boxes, { allowClusters: false, bounds, obstacles: [zoomButtons] });
    const rects = shownRects(boxes, layout);
    expect(overlapping(rects)).toEqual([]);
    for (const r of rects) {
      expect(r.left < zoomButtons.right && zoomButtons.left < r.right && r.top < zoomButtons.bottom && zoomButtons.top < r.bottom).toBe(false);
    }
  }
});

it("P8-07 : sur un cadre aléatoire (390 et 1440 px), aucune cible ne reste recouverte ni sous les boutons de zoom", () => {
  let seed = 7;
  const random = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
  for (let t = 0; t < 600; t++) {
    const width = random() < 0.5 ? 374 : 1424;
    const height = random() < 0.5 ? 320 : 600;
    const bounds = { left: 0, top: 0, right: width, bottom: height };
    const zoomButtons = { left: width - 39, top: 10, right: width - 10, bottom: 70 };
    const n = 2 + Math.floor(random() * 12);
    const cx = random() * width;
    const cy = 44 + random() * (height - 44);
    const spread = random() < 0.5 ? 24 : 150;
    const boxes = Array.from({ length: n }, (_, i) => box(`v${i}`, cx + (random() - 0.5) * spread, cy + (random() - 0.5) * spread, random() < 0.8 ? 48 : 110));
    const layout = layoutMarkers(boxes, { allowClusters: random() < 0.7, bounds, obstacles: [zoomButtons] });
    const rects = shownRects(boxes, layout);
    expect(overlapping(rects), `tirage ${t}`).toEqual([]);
    for (const r of rects) {
      expect(r.left < zoomButtons.right && zoomButtons.left < r.right && r.top < zoomButtons.bottom && zoomButtons.top < r.bottom, `tirage ${t}`).toBe(false);
    }
  }
});
