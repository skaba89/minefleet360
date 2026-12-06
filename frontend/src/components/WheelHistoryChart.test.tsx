import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { WheelHistoryChart } from "./WheelHistoryChart";
import type { WheelHistoryValue } from "../lib/wheelHistory";

const row = (minute: number, pressure: number | null): WheelHistoryValue => ({
  measured_at: new Date(Date.UTC(2026, 11, 6, 12, minute)).toISOString(),
  pressure_kpa: pressure,
  temperature_c: null,
  wheel_loose: null,
});

describe("WheelHistoryChart", () => {
  it("renders zero as a measurement and preserves missing-data gaps", () => {
    const html = renderToStaticMarkup(
      <WheelHistoryChart rows={[row(0, 0), row(1, null), row(2, 800)]} metric="pressure_kpa" />,
    );
    expect(html).toContain("Pression (kPa)");
    expect(html.match(/<circle/g)).toHaveLength(2);
    expect(html).not.toContain("<line");
  });

  it("reports missing measurements in English without creating a chart", () => {
    const html = renderToStaticMarkup(
      <WheelHistoryChart rows={[row(0, null)]} metric="temperature_c" locale="en" />,
    );
    expect(html).toContain("No measurements available.");
    expect(html).not.toContain("<svg");
  });

  it("connects consecutive measured values", () => {
    const html = renderToStaticMarkup(
      <WheelHistoryChart rows={[row(0, 750), row(1, 800)]} metric="pressure_kpa" />,
    );
    expect(html.match(/<line/g)).toHaveLength(1);
  });
});
