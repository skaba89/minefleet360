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

export const REVIEW_ACTIONS = ["QUALIFIED", "ASSIGNED", "REASSIGNED", "ACKNOWLEDGED", "RESOLVED"] as const;
export type ReviewAction = (typeof REVIEW_ACTIONS)[number];

export const RESOLUTION_CODES = [
  "PRESSURE_CORRECTED",
  "TYRE_REPLACED",
  "WHEEL_RETIGHTENED",
  "SENSOR_FAULT_CONFIRMED",
  "FALSE_ALARM_VERIFIED",
  "REFERRED_TO_MAINTENANCE",
] as const;
export type ResolutionCode = (typeof RESOLUTION_CODES)[number];

export type DecisionRow = {
  measurement_id: string;
  review_code: WheelReviewCode;
  action: ReviewAction;
  note: string;
  decision_id?: string;
  assignee_user_id?: string | null;
  assignment_decision_id?: string | null;
  resolution_code?: ResolutionCode | null;
};

export type DecisionExtra = { assignment_decision_id?: string; resolution_code?: ResolutionCode };

const ACTION_LABEL: Record<"fr" | "en", Record<ReviewAction, string>> = {
  fr: { QUALIFIED: "Qualifiée", ASSIGNED: "Affectée", REASSIGNED: "Réaffectée", ACKNOWLEDGED: "Prise en compte", RESOLVED: "Clôturée" },
  en: { QUALIFIED: "Qualified", ASSIGNED: "Assigned", REASSIGNED: "Reassigned", ACKNOWLEDGED: "Acknowledged", RESOLVED: "Closed" },
};

const NEXT_LABEL: Record<"fr" | "en", Record<ReviewAction, string>> = {
  fr: { QUALIFIED: "Qualifier", ASSIGNED: "M'affecter", REASSIGNED: "Me réaffecter", ACKNOWLEDGED: "Prendre en compte", RESOLVED: "Clôturer" },
  en: { QUALIFIED: "Qualify", ASSIGNED: "Assign to me", REASSIGNED: "Reassign to me", ACKNOWLEDGED: "Acknowledge", RESOLVED: "Close" },
};

const RESOLUTION_LABEL: Record<"fr" | "en", Record<ResolutionCode, string>> = {
  fr: {
    PRESSURE_CORRECTED: "Pression corrigée",
    TYRE_REPLACED: "Pneu remplacé",
    WHEEL_RETIGHTENED: "Serrage de roue repris",
    SENSOR_FAULT_CONFIRMED: "Défaut capteur confirmé",
    FALSE_ALARM_VERIFIED: "Fausse alerte vérifiée",
    REFERRED_TO_MAINTENANCE: "Transmise à la maintenance",
  },
  en: {
    PRESSURE_CORRECTED: "Pressure corrected",
    TYRE_REPLACED: "Tyre replaced",
    WHEEL_RETIGHTENED: "Wheel retightened",
    SENSOR_FAULT_CONFIRMED: "Sensor fault confirmed",
    FALSE_ALARM_VERIFIED: "False alarm verified",
    REFERRED_TO_MAINTENANCE: "Referred to maintenance",
  },
};

export type ReviewState = {
  status: ReviewAction | null;
  qualified: boolean;
  assignment: DecisionRow | null;
  acknowledged: boolean;
  resolved: DecisionRow | null;
};

/** État courant d'une anomalie : la dernière affectation de la chaîne ASSIGNED → REASSIGNED fait foi. */
export function reviewState(rows: DecisionRow[]): ReviewState {
  const resolved = rows.find((row) => row.action === "RESOLVED") ?? null;
  const assigned = rows.find((row) => row.action === "ASSIGNED") ?? null;
  let assignment = assigned;
  for (let guard = 0; assignment && guard < rows.length; guard += 1) {
    const current: DecisionRow = assignment;
    const next = rows.find((row) => row.action === "REASSIGNED" && !!current.decision_id && row.assignment_decision_id === current.decision_id);
    if (!next) break;
    assignment = next;
  }
  const acknowledged = !!assignment && rows.some((row) => row.action === "ACKNOWLEDGED" && (
    (!!assignment?.decision_id && row.assignment_decision_id === assignment.decision_id)
    || (!row.assignment_decision_id && assignment === assigned)
  ));
  const qualified = rows.some((row) => row.action === "QUALIFIED");
  const status: ReviewAction | null = resolved ? "RESOLVED" : acknowledged ? "ACKNOWLEDGED" : assignment ? assignment.action : qualified ? "QUALIFIED" : null;
  return { status, qualified, assignment, acknowledged, resolved };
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
  onDecide: (action: ReviewAction, note: string, resolution?: ResolutionCode) => void;
}) {
  const [note, setNote] = useState("");
  const [resolution, setResolution] = useState<ResolutionCode | "">("");
  const en = locale === "en";
  const needsCode = action === "RESOLVED";
  const ready = note.trim().length > 0 && (!needsCode || resolution !== "");
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        const value = note.trim();
        if (!ready) return;
        onDecide(action, value, needsCode && resolution !== "" ? resolution : undefined);
      }}
    >
      {needsCode && <><label>
        {en ? "Resolution" : "Motif de clôture"}{" "}
        <select value={resolution} required onChange={(event) => setResolution(event.target.value as ResolutionCode | "")}>
          <option value="">{en ? "Choose…" : "Choisir…"}</option>
          {RESOLUTION_CODES.map((code) => <option key={code} value={code}>{RESOLUTION_LABEL[locale][code]}</option>)}
        </select>
      </label>{" "}</>}
      <label>
        {action === "REASSIGNED" ? (en ? "Reassignment reason" : "Motif de la réaffectation") : (en ? "Decision note" : "Motif de la décision")}{" "}
        <input value={note} maxLength={500} onChange={(event) => setNote(event.target.value)} />
      </label>{" "}
      <button type="submit" disabled={disabled || !ready}>{NEXT_LABEL[locale][action]}</button>
    </form>
  );
}

/** Actions humaines encore possibles pour l'utilisateur courant, dans l'ordre d'affichage. */
export function availableActions(state: ReviewState, currentUserId: string | undefined): ReviewAction[] {
  if (state.resolved) return [];
  if (!state.qualified) return ["QUALIFIED"];
  if (!state.assignment) return ["ASSIGNED"];
  const mine = !!currentUserId && state.assignment.assignee_user_id === currentUserId;
  const actions: ReviewAction[] = [];
  if (mine && !state.acknowledged) actions.push("ACKNOWLEDGED");
  if (!mine && state.assignment.decision_id) actions.push("REASSIGNED");
  if (state.acknowledged) actions.push("RESOLVED");
  return actions;
}

export function WheelReviewPanel({
  rows,
  locale,
  decisions = [],
  canDecide = false,
  deciding = false,
  currentUserId,
  onDecide,
}: {
  rows: ReviewRow[];
  locale: "fr" | "en";
  decisions?: DecisionRow[];
  canDecide?: boolean;
  deciding?: boolean;
  currentUserId?: string;
  onDecide?: (row: ReviewRow, action: ReviewAction, note: string, extra?: DecisionExtra) => void;
}) {
  const en = locale === "en";
  const physical = rows.filter((row) => row.source_kind === "PHYSICAL");
  return <section aria-label={en ? "Review history" : "Historique des anomalies"}>
    <p className="muted small">{en ? "Historical observations for human review, not live safety alarms." : "Observations historiques à examiner, sans alarme de sécurité en temps réel."}</p>
    {physical.length === 0 ? <p>{en ? "No physical review events in this sample." : "Aucun événement physique dans cet échantillon."}</p> :
      <>
        <table><thead><tr><th scope="col">{en ? "Review" : "Anomalie"}</th><th scope="col">Site</th><th scope="col">{en ? "Sensor" : "Capteur"}</th><th scope="col">{en ? "Evaluation time (UTC)" : "Date d’évaluation (UTC)"}</th><th scope="col">{en ? "Decision" : "Décision"}</th></tr></thead>
          <tbody>{physical.map((row) => {
            const state = reviewState(decisions.filter((item) => item.measurement_id === row.measurement_id && item.review_code === row.review_code));
            const code = state.resolved?.resolution_code;
            return <tr key={row.measurement_id + ":" + row.review_code}><td>{wheelReviewLabel(row.review_code, locale)}</td><td>{row.site_id}</td><td>{row.sensor_id}</td><td>{Number.isFinite(Date.parse(row.evaluated_at)) ? new Date(row.evaluated_at).toLocaleString(en ? "en-GB" : "fr-FR", { timeZone: "UTC" }) : "—"}</td><td>{state.status ? ACTION_LABEL[locale][state.status] : (en ? "Pending" : "En attente")}{code ? " — " + RESOLUTION_LABEL[locale][code] : ""}</td></tr>;
          })}</tbody>
        </table>
        {canDecide && onDecide && physical.map((row) => {
          const state = reviewState(decisions.filter((item) => item.measurement_id === row.measurement_id && item.review_code === row.review_code));
          return availableActions(state, currentUserId).map((next) => <DecisionForm key={row.measurement_id + ":" + row.review_code + ":" + next} locale={locale} action={next} disabled={deciding} onDecide={(action, note, resolution) => onDecide(row, action, note, action === "REASSIGNED" ? { assignment_decision_id: state.assignment?.decision_id } : action === "RESOLVED" ? { resolution_code: resolution } : undefined)} />);
        })}
      </>}
  </section>;
}
