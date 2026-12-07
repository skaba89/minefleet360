import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { WheelHistoryPanel } from "./WheelHistoryPanel";

describe("WheelHistoryPanel", () => {
  it("renders both measured metrics without inventing values", () => {
    const html = renderToStaticMarkup(<WheelHistoryPanel rows={[{
      measured_at: "2026-12-07T08:00:00Z",
      pressure_kpa: 800,
      temperature_c: 25,
      wheel_loose: null,
    }]} />);
    expect(html).toContain("Pression (kPa)");
    expect(html).toContain("Température (°C)");
    expect(html).toContain("800 kPa");
    expect(html).toContain("25 °C");
  });

  it("shows English empty state", () => {
    const html = renderToStaticMarkup(<WheelHistoryPanel rows={[]} locale="en" />);
    expect(html).toContain("Measurement history");
    expect(html).toContain("No measurements available.");
  });
});
