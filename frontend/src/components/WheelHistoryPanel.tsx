import { WheelHistoryChart } from "./WheelHistoryChart";
import type { WheelHistoryValue } from "../lib/wheelHistory";

type Props = {
  rows: readonly WheelHistoryValue[];
  locale?: "fr" | "en";
};

export function WheelHistoryPanel({ rows, locale = "fr" }: Props) {
  return (
    <section className="card" aria-label={locale === "fr" ? "Historique des mesures" : "Measurement history"}>
      <h2>{locale === "fr" ? "Historique des mesures" : "Measurement history"}</h2>
      <p className="muted">{locale === "fr" ? "Mesures historiques fournies, sans conclusion de sécurité mécanique." : "Supplied historical measurements, not a mechanical safety assessment."}</p>
      <p className="muted small">{locale === "fr" ? "Enregistrements reçus" : "Records received"} : {rows.length.toLocaleString(locale === "fr" ? "fr-FR" : "en-GB")}</p>
      <WheelHistoryChart rows={rows} metric="pressure_kpa" locale={locale} />
      <WheelHistoryChart rows={rows} metric="temperature_c" locale={locale} />
    </section>
  );
}
