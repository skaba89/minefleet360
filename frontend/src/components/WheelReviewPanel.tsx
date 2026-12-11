import { wheelReviewLabel, type WheelReviewCode } from "../lib/wheelReviewLabels";

export type ReviewRow = {
  measurement_id: string;
  sensor_id: string;
  site_id: string;
  source_kind: "PHYSICAL" | "SIMULATED";
  review_code: WheelReviewCode;
  evaluated_at: string;
};

export function WheelReviewPanel({ rows, locale }: { rows: ReviewRow[]; locale: "fr" | "en" }) {
  const en = locale === "en";
  const physical = rows.filter((row) => row.source_kind === "PHYSICAL");
  return <section aria-label={en ? "Review history" : "Historique des anomalies"}>
    <p className="muted small">{en ? "Historical observations for human review, not live safety alarms." : "Observations historiques à examiner, sans alarme de sécurité en temps réel."}</p>
    {physical.length === 0 ? <p>{en ? "No physical review events in this sample." : "Aucun événement physique dans cet échantillon."}</p> :
      <table><thead><tr><th scope="col">{en ? "Review" : "Anomalie"}</th><th scope="col">Site</th><th scope="col">{en ? "Sensor" : "Capteur"}</th><th scope="col">{en ? "Evaluation time (UTC)" : "Date d’évaluation (UTC)"}</th></tr></thead>
        <tbody>{physical.map((row) => <tr key={row.measurement_id + ":" + row.review_code}><td>{wheelReviewLabel(row.review_code, locale)}</td><td>{row.site_id}</td><td>{row.sensor_id}</td><td>{Number.isFinite(Date.parse(row.evaluated_at)) ? new Date(row.evaluated_at).toLocaleString(en ? "en-GB" : "fr-FR", { timeZone: "UTC" }) : "—"}</td></tr>)}</tbody>
      </table>}
  </section>;
}
