import { expect, it } from "vitest";

import { sensorLabel } from "./iotSensorLabels";

it("présente les capteurs en français par défaut et en anglais sur demande", () => {
  expect(sensorLabel("TPMS")).toBe("Pression des pneus (TPMS)");
  expect(sensorLabel("HUB_TEMPERATURE", "en")).toBe("Hub temperature");
  expect(sensorLabel("WHEEL_LOOSENING", "fr")).toBe("Desserrage de roue");
  expect(sensorLabel("COMBINED", "en")).toBe("Combined sensor");
});
