import { describe, expect, it } from "vitest";

import { stopEdges } from "./trackStops";

// Fixtures synthétiques (coordonnées fictives), heures UTC.
const p = (minute: number, quality = "OK") => ({
  latitude: 9.5,
  longitude: -13.7,
  speed_kmh: null,
  recorded_at: new Date(Date.UTC(2026, 11, 1, 23, 50 + minute)).toISOString(),
  quality,
});
const iso = (minute: number) => new Date(Date.UTC(2026, 11, 1, 23, 50 + minute)).toISOString();

describe("stopEdges", () => {
  it("signale un arrêt commencé avant la première position retenue et encore en cours à la dernière", () => {
    const points = [p(0), p(10), p(20), p(30)];
    expect(stopEdges(points, [], [{ start: iso(0), end: iso(30) }])).toEqual([
      ["STARTS_AT_FIRST_POSITION", "ENDS_AT_LAST_POSITION"],
    ]);
  });

  it("ignore les positions écartées par le serveur pour trouver la première et la dernière position retenue", () => {
    // Le point écarté à 0 min ne compte pas : la première position retenue est à 5 min.
    const points = [p(0, "IMPRECISE"), p(5), p(25), p(40), p(45, "IMPLAUSIBLE_JUMP")];
    expect(stopEdges(points, [], [{ start: iso(5), end: iso(25) }])).toEqual([["STARTS_AT_FIRST_POSITION"]]);
  });

  it("signale une fin d'arrêt suivie d'une interruption de réception, sans rien combler", () => {
    const points = [p(0), p(5), p(25), p(65), p(80)];
    const gaps = [{ start: iso(25), end: iso(65) }];
    expect(stopEdges(points, gaps, [{ start: iso(5), end: iso(25) }])).toEqual([["ENDS_BEFORE_GAP"]]);
  });

  it("signale un début d'arrêt juste après une interruption, même s'il ne touche pas les bords du trajet", () => {
    const points = [p(0), p(40), p(50), p(60), p(70)];
    const gaps = [{ start: iso(0), end: iso(40) }];
    expect(stopEdges(points, gaps, [{ start: iso(40), end: iso(60) }])).toEqual([["STARTS_AFTER_GAP"]]);
  });

  it("signale les deux bords d'un arrêt entre deux interruptions, sans prolonger sa durée", () => {
    const points = [p(0), p(40), p(50), p(60), p(100), p(110)];
    const gaps = [{ start: iso(0), end: iso(40) }, { start: iso(60), end: iso(100) }];
    expect(stopEdges(points, gaps, [{ start: iso(40), end: iso(60) }])).toEqual([
      ["STARTS_AFTER_GAP", "ENDS_BEFORE_GAP"],
    ]);
  });

  it("ne signale rien pour un arrêt mesuré de bout en bout, y compris à travers minuit", () => {
    const points = [p(0), p(5), p(25), p(40)];
    // 23:55 → 00:15 UTC : la date change, l'arrêt reste mesuré aux deux bouts.
    expect(stopEdges(points, [], [{ start: iso(5), end: iso(25) }])).toEqual([[]]);
  });

  it("compare des instants et non des chaînes (formats ISO différents)", () => {
    const points = [p(0), p(20)];
    const start = iso(0).replace(".000Z", "+00:00");
    expect(stopEdges(points, [], [{ start, end: iso(20) }])).toEqual([["STARTS_AT_FIRST_POSITION", "ENDS_AT_LAST_POSITION"]]);
  });
});
