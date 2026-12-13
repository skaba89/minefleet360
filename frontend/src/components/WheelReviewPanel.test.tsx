import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";

import { availableActions, reviewState, serverReviewState, WheelReviewPanel, type ReviewRow } from "./WheelReviewPanel";

const row: ReviewRow = {
  measurement_id: "measurement-1",
  site_id: "site-1",
  sensor_id: "sensor-1",
  source_kind: "PHYSICAL",
  review_code: "LOW_PRESSURE",
  evaluated_at: "2026-12-10T12:00:00Z",
};

it("affiche les observations physiques sans présenter les simulations comme des anomalies", () => {
  const simulated: ReviewRow = { ...row, sensor_id: "simulated-only", source_kind: "SIMULATED" };
  const html = renderToStaticMarkup(<WheelReviewPanel rows={[row, simulated]} locale="fr" />);
  expect(html).toContain("Pression basse");
  expect(html).toContain("sensor-1");
  expect(html).not.toContain("simulated-only");
  expect(html).toContain("sans alarme de sécurité en temps réel");
});

it("annonce explicitement l'absence d'événements en anglais", () => {
  expect(renderToStaticMarkup(<WheelReviewPanel rows={[]} locale="en" />)).toContain(
    "No physical review events in this sample.",
  );
});

it("affiche la décision enregistrée et la prochaine action humaine", () => {
  const html = renderToStaticMarkup(
    <WheelReviewPanel
      rows={[row]}
      locale="fr"
      canDecide
      decisions={[{ measurement_id: row.measurement_id, review_code: row.review_code, action: "QUALIFIED", note: "Seuil" }]}
      onDecide={() => undefined}
    />,
  );
  expect(html).toContain("Qualifiée");
  expect(html).toContain("M&#x27;affecter");
  expect(html).toContain("sans alarme de sécurité en temps réel");
});

const base = { measurement_id: row.measurement_id, review_code: row.review_code } as const;

it("propose à un autre décideur de reprendre une anomalie affectée, sans lui proposer la prise en compte", () => {
  const html = renderToStaticMarkup(
    <WheelReviewPanel
      rows={[row]}
      locale="fr"
      canDecide
      currentUserId="user-b"
      decisions={[
        { ...base, action: "QUALIFIED", note: "Seuil", decision_id: "d1" },
        { ...base, action: "ASSIGNED", note: "Atelier", decision_id: "d2", assignee_user_id: "user-a" },
      ]}
      onDecide={() => undefined}
    />,
  );
  expect(html).toContain("Affectée");
  expect(html).toContain("Me réaffecter");
  expect(html).toContain("Motif de la réaffectation");
  expect(html).not.toContain("Prendre en compte");
  expect(html).not.toContain("Clôturer");
});

it("suit la chaîne de réaffectation : la prise en compte revient au dernier affectataire", () => {
  const decisions = [
    { ...base, action: "QUALIFIED" as const, note: "Seuil", decision_id: "d1" },
    { ...base, action: "ASSIGNED" as const, note: "Atelier", decision_id: "d2", assignee_user_id: "user-a" },
    { ...base, action: "ACKNOWLEDGED" as const, note: "Vu", decision_id: "d3", assignment_decision_id: "d2" },
    { ...base, action: "REASSIGNED" as const, note: "Relève", decision_id: "d4", assignee_user_id: "user-b", assignment_decision_id: "d2" },
  ];
  const state = reviewState(decisions);
  expect(state.status).toBe("REASSIGNED");
  expect(state.assignment?.decision_id).toBe("d4");
  expect(state.acknowledged).toBe(false);
  expect(availableActions(state, "user-b")).toEqual(["ACKNOWLEDGED"]);
  expect(availableActions(state, "user-a")).toEqual(["REASSIGNED"]);
  const acknowledged = reviewState([...decisions, { ...base, action: "ACKNOWLEDGED", note: "Relève vue", decision_id: "d5", assignment_decision_id: "d4" }]);
  expect(acknowledged.status).toBe("ACKNOWLEDGED");
  expect(availableActions(acknowledged, "user-b")).toEqual(["RESOLVED"]);
});

it("exige un motif de clôture parmi la liste fermée et l'affiche une fois clôturée", () => {
  const acknowledged = [
    { ...base, action: "QUALIFIED" as const, note: "Seuil", decision_id: "d1" },
    { ...base, action: "ASSIGNED" as const, note: "Atelier", decision_id: "d2", assignee_user_id: "user-a" },
    { ...base, action: "ACKNOWLEDGED" as const, note: "Vu", decision_id: "d3", assignment_decision_id: "d2" },
  ];
  const open = renderToStaticMarkup(
    <WheelReviewPanel rows={[row]} locale="fr" canDecide currentUserId="user-a" decisions={acknowledged} onDecide={() => undefined} />,
  );
  expect(open).toContain("Motif de clôture");
  expect(open).toContain("Pneu remplacé");
  expect(open).toContain("Clôturer");
  const closed = renderToStaticMarkup(
    <WheelReviewPanel
      rows={[row]}
      locale="en"
      canDecide
      currentUserId="user-a"
      decisions={[...acknowledged, { ...base, action: "RESOLVED", note: "Fixed", decision_id: "d4", resolution_code: "TYRE_REPLACED" }]}
      onDecide={() => undefined}
    />,
  );
  expect(closed).toContain("Closed — Tyre replaced");
  expect(closed).not.toContain("<form");
});

const serverState = {
  ...base,
  site_id: row.site_id,
  sensor_id: row.sensor_id,
  source_kind: "PHYSICAL" as const,
  measured_at: row.evaluated_at,
  evaluated_at: row.evaluated_at,
  status: "ASSIGNED" as const,
  version: 2,
  last_decision_at: row.evaluated_at,
  assignment_decision_id: "d2",
  assignee_user_id: "user-a",
  acknowledged: false,
  resolution_code: null,
  assignee_display_name: "Awa Fictive",
  assignee_eligible: true,
};

it("fait primer l'état calculé par le serveur sur une liste de décisions tronquée", () => {
  const state = serverReviewState({ ...serverState, status: "RESOLVED", acknowledged: true, resolution_code: "TYRE_REPLACED", version: 514 });
  const html = renderToStaticMarkup(
    <WheelReviewPanel
      rows={[{ ...row, state }]}
      locale="fr"
      canDecide
      currentUserId="user-a"
      decisions={[{ ...base, action: "QUALIFIED", note: "Seuil", decision_id: "d1" }]}
      onDecide={() => undefined}
    />,
  );
  expect(html).toContain("Clôturée — Pneu remplacé");
  expect(html).not.toContain("<form");
});

it("traduit chaque état du serveur en actions possibles", () => {
  const pending = serverReviewState({ ...serverState, status: null, version: 0, assignment_decision_id: null, assignee_user_id: null });
  expect(availableActions(pending, "user-a")).toEqual(["QUALIFIED"]);
  const qualified = serverReviewState({ ...serverState, status: "QUALIFIED", version: 1, assignment_decision_id: null, assignee_user_id: null });
  expect(availableActions(qualified, "user-a")).toEqual(["ASSIGNED"]);
  const assigned = serverReviewState(serverState);
  expect(availableActions(assigned, "user-a")).toEqual(["ACKNOWLEDGED"]);
  expect(availableActions(assigned, "user-a", true)).toEqual(["ACKNOWLEDGED", "REASSIGNED"]);
  const acknowledged = serverReviewState({ ...serverState, status: "ACKNOWLEDGED", acknowledged: true });
  expect(availableActions(acknowledged, "user-b", true)).toEqual(["REASSIGNED", "RESOLVED"]);
});

it("signale un affectataire qui n'est plus habilité, et seulement lui", () => {
  const render = (eligible: boolean | null) => renderToStaticMarkup(
    <WheelReviewPanel rows={[{ ...row, state: serverReviewState({ ...serverState, assignee_eligible: eligible }) }]} locale="fr" />,
  );
  expect(render(false)).toContain("Affectée — Awa Fictive");
  expect(render(false)).toContain("plus habilité sur ce site");
  expect(render(true)).not.toContain("plus habilité");
  expect(render(null)).not.toContain("plus habilité");
});
