import { useState } from "react";

import type { Schemas } from "../api/client";
import { wheelReviewLabel, type WheelReviewCode } from "../lib/wheelReviewLabels";

export type ReviewRow = {
  measurement_id: string;
  sensor_id: string;
  site_id: string;
  source_kind: "PHYSICAL" | "SIMULATED";
  review_code: WheelReviewCode;
  evaluated_at: string;
  /** État calculé par le serveur sur tout l'historique : il prime sur une liste de décisions, toujours bornée. */
  state?: ReviewState;
};

export type Assignee = Schemas["ReviewAssignee"];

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

export type DecisionExtra = { assignee_user_id?: string; assignment_decision_id?: string; resolution_code?: ResolutionCode };

const ACTION_LABEL: Record<"fr" | "en", Record<ReviewAction, string>> = {
  fr: { QUALIFIED: "Qualifiée", ASSIGNED: "Affectée", REASSIGNED: "Réaffectée", ACKNOWLEDGED: "Prise en compte", RESOLVED: "Clôturée" },
  en: { QUALIFIED: "Qualified", ASSIGNED: "Assigned", REASSIGNED: "Reassigned", ACKNOWLEDGED: "Acknowledged", RESOLVED: "Closed" },
};

const NEXT_LABEL: Record<"fr" | "en", Record<ReviewAction, string>> = {
  fr: { QUALIFIED: "Qualifier", ASSIGNED: "M'affecter", REASSIGNED: "Me réaffecter", ACKNOWLEDGED: "Prendre en compte", RESOLVED: "Clôturer" },
  en: { QUALIFIED: "Qualify", ASSIGNED: "Assign to me", REASSIGNED: "Reassign to me", ACKNOWLEDGED: "Acknowledge", RESOLVED: "Close" },
};

const ASSIGN_LABEL: Record<"fr" | "en", Partial<Record<ReviewAction, string>>> = {
  fr: { ASSIGNED: "Affecter", REASSIGNED: "Réaffecter" },
  en: { ASSIGNED: "Assign", REASSIGNED: "Reassign" },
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
  assignment: Pick<DecisionRow, "decision_id" | "assignee_user_id"> | null;
  acknowledged: boolean;
  resolved: Pick<DecisionRow, "resolution_code"> | null;
  assigneeName?: string | null;
  /** Faux : compte désactivé ou droits révoqués depuis l'affectation. Absent : inconnu ou sans objet. */
  assigneeEligible?: boolean | null;
};

/** État courant tel que calculé par le serveur, sans dépendre d'une liste de décisions tronquée. */
export function serverReviewState(item: Schemas["WheelReviewState"]): ReviewState {
  return {
    status: item.status,
    qualified: item.status !== null,
    assignment: item.assignment_decision_id ? { decision_id: item.assignment_decision_id, assignee_user_id: item.assignee_user_id } : null,
    acknowledged: item.acknowledged,
    resolved: item.status === "RESOLVED" ? { resolution_code: item.resolution_code } : null,
    assigneeName: item.assignee_display_name,
    assigneeEligible: item.assignee_eligible,
  };
}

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
  subject,
  assignees,
  currentUserId,
  disabled,
  onDecide,
}: {
  locale: "fr" | "en";
  action: ReviewAction;
  subject: string;
  /** Personnes proposées pour une affectation ; absent : seule l'affectation à soi-même est possible. */
  assignees?: Assignee[];
  currentUserId?: string;
  disabled: boolean;
  onDecide: (action: ReviewAction, note: string, extra: DecisionExtra) => void;
}) {
  const [note, setNote] = useState("");
  const [assignee, setAssignee] = useState("");
  const [resolution, setResolution] = useState<ResolutionCode | "">("");
  const en = locale === "en";
  const needsCode = action === "RESOLVED";
  const choices = action === "ASSIGNED" || action === "REASSIGNED" ? assignees : undefined;
  const chosen = choices?.find((person) => person.user_account_id === assignee);
  const ready = note.trim().length > 0 && (!needsCode || resolution !== "") && (!choices || !!chosen);
  return (
    <form
      aria-label={NEXT_LABEL[locale][action] + " — " + subject}
      onSubmit={(event) => {
        event.preventDefault();
        const value = note.trim();
        if (!ready) return;
        onDecide(action, value, {
          ...(needsCode && resolution !== "" ? { resolution_code: resolution } : {}),
          ...(chosen ? { assignee_user_id: chosen.user_account_id } : {}),
        });
      }}
    >
      <span className="muted small">{subject}</span>{" "}
      {choices && <><label>
        {en ? "Assignee" : "Affectataire"}{" "}
        <select value={chosen ? assignee : ""} required onChange={(event) => setAssignee(event.target.value)}>
          <option value="">{en ? "Choose…" : "Choisir…"}</option>
          {choices.map((person) => <option key={person.user_account_id} value={person.user_account_id}>{assigneeLabel(person, choices, currentUserId, locale)}</option>)}
        </select>
      </label>{" "}</>}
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
      <button type="submit" disabled={disabled || !ready}>{(choices && ASSIGN_LABEL[locale][action]) ?? NEXT_LABEL[locale][action]}</button>
    </form>
  );
}

/** Nom affiché ; des homonymes sont départagés par le début de leur identifiant. */
function assigneeLabel(person: Assignee, all: Assignee[], currentUserId: string | undefined, locale: "fr" | "en"): string {
  const homonym = all.some((other) => other !== person && other.display_name === person.display_name);
  const me = person.user_account_id === currentUserId ? (locale === "en" ? " (me)" : " (moi)") : "";
  return person.display_name + (homonym ? " — " + person.user_account_id.slice(0, 8) : "") + me;
}

/**
 * Actions humaines encore possibles pour l'utilisateur courant, dans l'ordre d'affichage.
 * `canAssignOthers` : l'annuaire propose quelqu'un d'autre que l'affectataire en cours.
 */
export function availableActions(state: ReviewState, currentUserId: string | undefined, canAssignOthers = false): ReviewAction[] {
  if (state.resolved) return [];
  if (!state.qualified) return ["QUALIFIED"];
  if (!state.assignment) return ["ASSIGNED"];
  const mine = !!currentUserId && state.assignment.assignee_user_id === currentUserId;
  const actions: ReviewAction[] = [];
  if (mine && !state.acknowledged) actions.push("ACKNOWLEDGED");
  if ((!mine || canAssignOthers) && state.assignment.decision_id) actions.push("REASSIGNED");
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
  assignees,
  onDecide,
}: {
  rows: ReviewRow[];
  locale: "fr" | "en";
  decisions?: DecisionRow[];
  canDecide?: boolean;
  deciding?: boolean;
  currentUserId?: string;
  assignees?: Assignee[];
  onDecide?: (row: ReviewRow, action: ReviewAction, note: string, extra?: DecisionExtra) => void;
}) {
  const en = locale === "en";
  const physical = rows.filter((row) => row.source_kind === "PHYSICAL").map((row) => ({
    row,
    state: row.state ?? reviewState(decisions.filter((item) => item.measurement_id === row.measurement_id && item.review_code === row.review_code)),
    evaluated: Number.isFinite(Date.parse(row.evaluated_at)) ? new Date(row.evaluated_at).toLocaleString(en ? "en-GB" : "fr-FR", { timeZone: "UTC" }) : "—",
  }));
  return <section aria-label={en ? "Review history" : "Historique des anomalies"}>
    <p className="muted small">{en ? "Historical observations for human review, not live safety alarms." : "Observations historiques à examiner, sans alarme de sécurité en temps réel."}</p>
    {physical.length === 0 ? <p>{en ? "No physical review events in this sample." : "Aucun événement physique dans cet échantillon."}</p> :
      <>
        <table><thead><tr><th scope="col">{en ? "Review" : "Anomalie"}</th><th scope="col">Site</th><th scope="col">{en ? "Sensor" : "Capteur"}</th><th scope="col">{en ? "Evaluation time (UTC)" : "Date d’évaluation (UTC)"}</th><th scope="col">{en ? "Decision" : "Décision"}</th></tr></thead>
          <tbody>{physical.map(({ row, state, evaluated }) => {
            const code = state.resolved?.resolution_code;
            return <tr key={row.measurement_id + ":" + row.review_code}><td>{wheelReviewLabel(row.review_code, locale)}</td><td>{row.site_id}</td><td>{row.sensor_id}</td><td>{evaluated}</td><td>
              {state.status ? ACTION_LABEL[locale][state.status] : (en ? "Pending" : "En attente")}{code ? " — " + RESOLUTION_LABEL[locale][code] : ""}
              {!state.resolved && state.assigneeName ? " — " + state.assigneeName : ""}
              {state.assigneeEligible === false && <p role="note">{en ? "Assignee disabled or no longer authorized on this site: reassign." : "Affectataire désactivé ou plus habilité sur ce site : à réaffecter."}</p>}
            </td></tr>;
          })}</tbody>
        </table>
        {canDecide && onDecide && physical.map(({ row, state, evaluated }) => {
          const others = assignees?.filter((person) => person.user_account_id !== state.assignment?.assignee_user_id);
          return availableActions(state, currentUserId, !!others?.length).map((next) => <DecisionForm
            key={[row.measurement_id, row.review_code, next, state.assignment?.decision_id].join(":")}
            locale={locale}
            action={next}
            subject={wheelReviewLabel(row.review_code, locale) + ", " + evaluated}
            assignees={others}
            currentUserId={currentUserId}
            disabled={deciding}
            onDecide={(action, note, extra) => onDecide(row, action, note, action === "REASSIGNED" ? { ...extra, assignment_decision_id: state.assignment?.decision_id } : extra)}
          />);
        })}
      </>}
  </section>;
}
