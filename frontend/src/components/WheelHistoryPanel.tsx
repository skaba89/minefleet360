import { WheelHistoryChart } from "./WheelHistoryChart";
import type { WheelHistoryValue } from "../lib/wheelHistory";

type Props = {
  rows: readonly WheelHistoryValue[];
  locale?: "fr" | "en";
};

export function WheelHistoryPanel({ rows, locale = "fr" }: Props) {
  const pressureCount = rows.filter((row) => row.pressure_kpa !== null && Number.isFinite(row.pressure_kpa) && Number.isFinite(Date.parse(row.measured_at))).length;
  const temperatureCount = rows.filter((row) => row.temperature_c !== null && Number.isFinite(row.temperature_c) && Number.isFinite(Date.parse(row.measured_at))).length;
  return (
    <section className="card" aria-label={locale === "fr" ? "Historique des mesures" : "Measurement history"}>
      <h2>{locale === "fr" ? "Historique des mesures" : "Measurement history"}</h2>
      <p className="muted">{locale === "fr" ? "Mesures historiques fournies, sans conclusion de sécurité mécanique." : "Supplied historical measurements, not a mechanical safety assessment."}</p>
      <p className="muted small">{locale === "fr" ? "Enregistrements reçus" : "Records received"} : {rows.length.toLocaleString(locale === "fr" ? "fr-FR" : "en-GB")}</p>
      <p className="muted small">{locale === "fr" ? "Mesures exploitables" : "Usable measurements"} : {locale === "fr" ? "pression" : "pressure"} {pressureCount}/{rows.length} · {locale === "fr" ? "température" : "temperature"} {temperatureCount}/{rows.length}</p>
      <WheelHistoryChart rows={rows} metric="pressure_kpa" locale={locale} />
      <WheelHistoryChart rows={rows} metric="temperature_c" locale={locale} />
    </section>
  );
}
