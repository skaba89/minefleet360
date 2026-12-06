import { wheelSeries, type WheelHistoryValue } from "../lib/wheelHistory";

type Props = {
  rows: readonly WheelHistoryValue[];
  metric: "pressure_kpa" | "temperature_c";
  locale?: "fr" | "en";
};

export function WheelHistoryChart({ rows, metric, locale = "fr" }: Props) {
  const points = wheelSeries(rows, metric);
  const values = points.flatMap((point) => point.value === null ? [] : [point.value]);
  const unit = metric === "pressure_kpa" ? "kPa" : "°C";
  const label = metric === "pressure_kpa"
    ? (locale === "fr" ? "Pression" : "Pressure")
    : (locale === "fr" ? "Température" : "Temperature");
  if (!values.length) return <p role="status">{locale === "fr" ? "Aucune mesure disponible." : "No measurements available."}</p>;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const start = points[0]!.timestamp;
  const span = Math.max(1, points[points.length - 1]!.timestamp - start);
  const x = (timestamp: number) => 36 + (timestamp - start) / span * 528;
  const y = (value: number) => max === min ? 90 : 150 - (value - min) / (max - min) * 120;
  return (
    <figure style={{ margin: 0 }}>
      <figcaption>{label} ({unit})</figcaption>
      <svg viewBox="0 0 600 180" width="100%" role="img" aria-label={label + " (" + unit + ")"}>
        <path d="M36 24V150H564" fill="none" stroke="currentColor" opacity=".35" />
        {points.map((point, index) => {
          const previous = points[index - 1];
          if (point.value === null) return null;
          return <g key={index}>
            {previous && previous.value !== null && <line x1={x(previous.timestamp)} y1={y(previous.value)} x2={x(point.timestamp)} y2={y(point.value)} stroke="#0877ee" strokeWidth="2" />}
            <circle cx={x(point.timestamp)} cy={y(point.value)} r="3" fill="#0877ee">
              <title>{new Date(point.timestamp).toISOString()} — {point.value} {unit}</title>
            </circle>
          </g>;
        })}
      </svg>
      <p className="muted small">Min : {min} {unit} · Max : {max} {unit}</p>
    </figure>
  );
}
