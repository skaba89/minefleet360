import { WheelHistoryChart } from "./WheelHistoryChart";
import type { WheelHistoryValue } from "../lib/wheelHistory";

type Props = {
  rows: readonly WheelHistoryValue[];
  locale?: "fr" | "en";
};

export function WheelHistoryPanel({ rows, locale = "fr" }: Props) {
  const pressureCount = rows.filter((row) => row.pressure_kpa !== null && Number.isFinite(row.pressure_kpa) && Number.isFinite(Date.parse(row.measured_at))).length;
  const temperatureCount = rows.filter((row) => row.temperature_c !== null && Number.isFinite(row.temperature_c) && Number.isFinite(Date.parse(row.measured_at))).length;
  const times = rows.map((row) => Date.parse(row.measured_at)).filter(Number.isFinite);
  const looseningCount = rows.filter((row) => row.wheel_loose === true && Number.isFinite(Date.parse(row.measured_at))).length;
  const formatDate = (time: number) => new Date(time).toISOString();
  return (
    <section className="card" aria-label={locale === "fr" ? "Historique des mesures" : "Measurement history"}>
      <h2>{locale === "fr" ? "Historique des mesures" : "Measurement history"}</h2>
      <p className="muted">{locale === "fr" ? "Mesures historiques fournies, sans conclusion de sécurité mécanique." : "Supplied historical measurements, not a mechanical safety assessment."}</p>
      <p className="muted small">{locale === "fr" ? "Enregistrements reçus" : "Records received"} : {rows.length.toLocaleString(locale === "fr" ? "fr-FR" : "en-GB")}</p>
      <p className="muted small">{locale === "fr" ? "Mesures exploitables" : "Usable measurements"} : {locale === "fr" ? "pression" : "pressure"} {pressureCount}/{rows.length} · {locale === "fr" ? "température" : "temperature"} {temperatureCount}/{rows.length}</p>
      <div className="dashboard-metrics">
        <div className="metric-card"><div><span>{locale === "fr" ? "Signaux de desserrage reçus" : "Received loosening signals"}</span><strong>{rows.some((row) => row.wheel_loose !== null && Number.isFinite(Date.parse(row.measured_at))) ? looseningCount : "—"}</strong><small>{locale === "fr" ? "Historique fourni, pas une alerte active" : "Supplied history, not an active alarm"}</small></div></div>
      </div>
      {times.length > 0 && <p className="muted small">{locale === "fr" ? "Période des mesures (UTC)" : "Measurement period (UTC)"} : {formatDate(Math.min(...times))} — {formatDate(Math.max(...times))}</p>}
      <WheelHistoryChart rows={rows} metric="pressure_kpa" locale={locale} />
      <WheelHistoryChart rows={rows} metric="temperature_c" locale={locale} />
    </section>
  );
}
