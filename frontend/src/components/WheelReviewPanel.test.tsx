import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";

import { WheelReviewPanel, type ReviewRow } from "./WheelReviewPanel";

const row: ReviewRow = {
  measurement_id: "measurement-1",
  site_id: "site-1",
  sensor_id: "sensor-1",
  source_kind: "PHYSICAL",
  review_code: "LOW_PRESSURE",
  evaluated_at: "2026-12-10T12:00:00Z",
};

it("affiche les observations physiques sans présenter les simulations comme des anomalies", () => {
  const simulated: ReviewRow = { ...row, sensor_id: "simulated-only", source_kind: "SIMULATED" };
  const html = renderToStaticMarkup(<WheelReviewPanel rows={[row, simulated]} locale="fr" />);
  expect(html).toContain("Pression basse");
  expect(html).toContain("sensor-1");
  expect(html).not.toContain("simulated-only");
  expect(html).toContain("sans alarme de sécurité en temps réel");
});

it("annonce explicitement l'absence d'événements en anglais", () => {
  expect(renderToStaticMarkup(<WheelReviewPanel rows={[]} locale="en" />)).toContain(
    "No physical review events in this sample.",
  );
});
