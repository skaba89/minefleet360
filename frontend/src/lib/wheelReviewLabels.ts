export type WheelReviewCode =
  | "SIGNAL_REVIEW"
  | "INVALID_PRESSURE"
  | "LOW_PRESSURE"
  | "HIGH_PRESSURE"
  | "INVALID_TEMPERATURE"
  | "HIGH_TEMPERATURE"
  | "LOOSENING_REVIEW";

const labels: Record<WheelReviewCode, readonly [string, string]> = {
  SIGNAL_REVIEW: ["Signal à vérifier", "Signal needs review"],
  INVALID_PRESSURE: ["Pression invalide", "Invalid pressure"],
  LOW_PRESSURE: ["Pression basse", "Low pressure"],
  HIGH_PRESSURE: ["Pression haute", "High pressure"],
  INVALID_TEMPERATURE: ["Température invalide", "Invalid temperature"],
  HIGH_TEMPERATURE: ["Température haute", "High temperature"],
  LOOSENING_REVIEW: ["Desserrage à vérifier", "Loosening needs review"],
};

export function wheelReviewLabel(code: WheelReviewCode, locale: "fr" | "en"): string {
  return labels[code][locale === "fr" ? 0 : 1];
}
