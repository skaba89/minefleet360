import { describe, expect, it } from "vitest";

import { wheelSeries } from "./wheelHistory";

describe("wheel history series", () => {
  it("preserves zero and missing values and orders measurements chronologically", () => {
    const rows = [
      { measured_at: "2026-12-06T12:00:00Z", pressure_kpa: null, temperature_c: 25, wheel_loose: null },
      { measured_at: "2026-12-06T11:00:00Z", pressure_kpa: 0, temperature_c: null, wheel_loose: false },
      { measured_at: "invalid", pressure_kpa: 800, temperature_c: 30, wheel_loose: null },
    ];
    expect(wheelSeries(rows, "pressure_kpa")).toEqual([
      { timestamp: Date.parse(rows[1]!.measured_at), value: 0 },
      { timestamp: Date.parse(rows[0]!.measured_at), value: null },
    ]);
    expect(wheelSeries(rows, "temperature_c").map((point) => point.value)).toEqual([null, 25]);
  });
});
