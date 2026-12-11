import { useState } from "react";

import { wheelReviewLabel, type WheelReviewCode } from "../lib/wheelReviewLabels";

export type ReviewRow = {
  measurement_id: string;
  sensor_id: string;
  site_id: string;
  source_kind: "PHYSICAL" | "SIMULATED";
  review_code: WheelReviewCode;
  evaluated_at: string;
};

export const REVIEW_ACTIONS = ["QUALIFIED", "ASSIGNED", "ACKNOWLEDGED", "RESOLVED"] as const;
export type ReviewAction = (typeof REVIEW_ACTIONS)[number];

export type DecisionRow = {
  measurement_id: string;
  review_code: WheelReviewCode;
  action: ReviewAction;
  note: string;
};

const ACTION_LABEL: Record<"fr" | "en", Record<ReviewAction, string>> = {
  fr: { QUALIFIED: "Qualifiée", ASSIGNED: "Affectée", ACKNOWLEDGED: "Prise en compte", RESOLVED: "Clôturée" },
  en: { QUALIFIED: "Qualified", ASSIGNED: "Assigned", ACKNOWLEDGED: "Acknowledged", RESOLVED: "Closed" },
};

const NEXT_LABEL: Record<"fr" | "en", Record<ReviewAction, string>> = {
  fr: { QUALIFIED: "Qualifier", ASSIGNED: "M'affecter", ACKNOWLEDGED: "Prendre en compte", RESOLVED: "Clôturer" },
  en: { QUALIFIED: "Qualify", ASSIGNED: "Assign to me", ACKNOWLEDGED: "Acknowledge", RESOLVED: "Close" },
};

function latestAction(rows: DecisionRow[]): ReviewAction | null {
  return rows.reduce<ReviewAction | null>((current, row) => {
    if (current === null || REVIEW_ACTIONS.indexOf(row.action) > REVIEW_ACTIONS.indexOf(current)) return row.action;
    return current;
  }, null);
}

function DecisionForm({
  locale,
  action,
  disabled,
  onDecide,
}: {
  locale: "fr" | "en";
  action: ReviewAction;
  disabled: boolean;
  onDecide: (action: ReviewAction, note: string) => void;
}) {
  const [note, setNote] = useState("");
  const en = locale === "en";
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        const value = note.trim();
        if (value) onDecide(action, value);
      }}
    >
      <label>
        {en ? "Decision note" : "Motif de la décision"}{" "}
        <input value={note} maxLength={500} onChange={(event) => setNote(event.target.value)} />
      </label>{" "}
      <button type="submit" disabled={disabled || note.trim().length === 0}>{NEXT_LABEL[locale][action]}</button>
    </form>
  );
}

export function WheelReviewPanel({
  rows,
  locale,
  decisions = [],
  canDecide = false,
  deciding = false,
  onDecide,
}: {
  rows: ReviewRow[];
  locale: "fr" | "en";
  decisions?: DecisionRow[];
  canDecide?: boolean;
  deciding?: boolean;
  onDecide?: (row: ReviewRow, action: ReviewAction, note: string) => void;
}) {
  const en = locale === "en";
  const physical = rows.filter((row) => row.source_kind === "PHYSICAL");
  return <section aria-label={en ? "Review history" : "Historique des anomalies"}>
    <p className="muted small">{en ? "Historical observations for human review, not live safety alarms." : "Observations historiques à examiner, sans alarme de sécurité en temps réel."}</p>
    {physical.length === 0 ? <p>{en ? "No physical review events in this sample." : "Aucun événement physique dans cet échantillon."}</p> :
      <>
        <table><thead><tr><th scope="col">{en ? "Review" : "Anomalie"}</th><th scope="col">Site</th><th scope="col">{en ? "Sensor" : "Capteur"}</th><th scope="col">{en ? "Evaluation time (UTC)" : "Date d’évaluation (UTC)"}</th><th scope="col">{en ? "Decision" : "Décision"}</th></tr></thead>
          <tbody>{physical.map((row) => {
            const related = decisions.filter((item) => item.measurement_id === row.measurement_id && item.review_code === row.review_code);
            const current = latestAction(related);
            return <tr key={row.measurement_id + ":" + row.review_code}><td>{wheelReviewLabel(row.review_code, locale)}</td><td>{row.site_id}</td><td>{row.sensor_id}</td><td>{Number.isFinite(Date.parse(row.evaluated_at)) ? new Date(row.evaluated_at).toLocaleString(en ? "en-GB" : "fr-FR", { timeZone: "UTC" }) : "—"}</td><td>{current ? ACTION_LABEL[locale][current] : (en ? "Pending" : "En attente")}</td></tr>;
          })}</tbody>
        </table>
        {canDecide && onDecide && physical.map((row) => {
          const current = latestAction(decisions.filter((item) => item.measurement_id === row.measurement_id && item.review_code === row.review_code));
          const next = REVIEW_ACTIONS[current === null ? 0 : REVIEW_ACTIONS.indexOf(current) + 1];
          if (!next) return null;
          return <DecisionForm key={row.measurement_id + ":" + row.review_code} locale={locale} action={next} disabled={deciding} onDecide={(action, note) => onDecide(row, action, note)} />;
        })}
      </>}
  </section>;
}
