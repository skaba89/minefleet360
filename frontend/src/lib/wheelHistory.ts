/** Unit-safe presentation helpers for future wheel telemetry charts. */
export type WheelHistoryValue = {
  measured_at: string;
  pressure_kpa: number | null;
  temperature_c: number | null;
  wheel_loose: boolean | null;
};

export function wheelSeries(rows: readonly WheelHistoryValue[], metric: "pressure_kpa" | "temperature_c") {
  return rows
    .map((row) => ({ timestamp: Date.parse(row.measured_at), value: row[metric] }))
    .filter((point) => Number.isFinite(point.timestamp))
    .sort((a, b) => a.timestamp - b.timestamp)
    .map((point) => ({
      timestamp: point.timestamp,
      value: point.value !== null && Number.isFinite(point.value) ? point.value : null,
    }));
}
