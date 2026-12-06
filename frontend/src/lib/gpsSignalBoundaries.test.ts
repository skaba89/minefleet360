import { describe, expect, it } from "vitest";
import { gpsSignalState } from "./gpsSignal";

const now = Date.parse("2026-12-06T12:00:00Z");
const at = (delta: number) => new Date(now + delta).toISOString();
const point = { recorded_at: at(0), received_at: at(0), speed_kmh: 10 };

describe("GPS signal boundaries", () => {
  it("keeps the exact freshness boundary and rejects older measurements", () => {
    expect(gpsSignalState({ ...point, recorded_at: at(-120000) }, now)).toBe("moving");
    expect(gpsSignalState({ ...point, recorded_at: at(-120001) }, now)).toBe("offline");
  });

  it("rejects stale receipts and inconsistent clocks", () => {
    expect(gpsSignalState({ ...point, received_at: at(-120001) }, now)).toBe("offline");
    expect(gpsSignalState({ ...point, recorded_at: at(120000), received_at: at(-1) }, now)).toBe("offline");
  });

  it("never treats invalid speeds as known movement", () => {
    for (const speed_kmh of [null, NaN, Infinity, -1, 251]) {
      expect(gpsSignalState({ ...point, speed_kmh }, now)).toBe("unknown");
    }
  });

  it("does not display active movement after sharing stops", () => {
    expect(gpsSignalState({ ...point, source_active: false }, now)).toBe("offline");
  });
});
