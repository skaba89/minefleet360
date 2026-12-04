export type SensorKind = "TPMS" | "HUB_TEMPERATURE" | "WHEEL_LOOSENING" | "COMBINED";
export type SensorLocale = "fr" | "en";

const labels: Record<SensorLocale, Record<SensorKind, string>> = {
  fr: {
    TPMS: "Pression des pneus (TPMS)",
    HUB_TEMPERATURE: "Température du moyeu",
    WHEEL_LOOSENING: "Desserrage de roue",
    COMBINED: "Capteur combiné",
  },
  en: {
    TPMS: "Tyre pressure (TPMS)",
    HUB_TEMPERATURE: "Hub temperature",
    WHEEL_LOOSENING: "Wheel loosening",
    COMBINED: "Combined sensor",
  },
};

export function sensorLabel(kind: SensorKind, locale: SensorLocale = "fr"): string {
  return labels[locale][kind] ?? kind;
}
