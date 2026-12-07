import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { WheelHistoryPanel } from "./WheelHistoryPanel";

describe("history coverage", () => {
  it("reports actual period and historical loosening signals", () => {
    const html = renderToStaticMarkup(<WheelHistoryPanel locale="en" rows={[
      { measured_at: "2026-12-07T08:00:00Z", pressure_kpa: null, temperature_c: null, wheel_loose: true },
      { measured_at: "2026-12-07T09:00:00Z", pressure_kpa: null, temperature_c: null, wheel_loose: false },
    ]} />);
    expect(html).toContain("Received loosening signals");
    expect(html).toContain("<strong>1</strong>");
    expect(html).toContain("2026-12-07T08:00:00.000Z");
    expect(html).toContain("2026-12-07T09:00:00.000Z");
  });
  it("does not interpret missing signals as zero", () => {
    const html = renderToStaticMarkup(<WheelHistoryPanel locale="en" rows={[]} />);
    expect(html).toContain("<strong>—</strong>");
    expect(html).not.toContain("Measurement period (UTC)");
  });
});
