/**
 * P12-04 : généralisation de l'écriture préalable (P11-02) aux autres saisies terrain faites « en ligne ».
 *
 * Relevé de compteur, signalement de panne, sortie de carburant et ticket de pesée passent désormais par
 * `submitThroughOutbox` : la saisie est écrite dans la MÊME file IndexedDB (`offline-outbox`, liée au tenant et au
 * compte) AVANT l'envoi, avec la même clé d'idempotence que la requête. Aucun second outbox : la reprise, le
 * verrou par compte, les états (en attente, envoyé, refusé avec motif serveur) et « Mes saisies » sont ceux de
 * l'existant (`hseOfflineSync`).
 *
 * Le corps envoyé ici est strictement celui que la synchronisation (`sendEntry`) renverra pour l'entrée écrite :
 * même clé + même corps = même empreinte côté serveur, donc un rejeu renvoie la saisie déjà créée (aucun doublon).
 *
 * Seules les routes qui acceptaient déjà `Idempotency-Key` et une heure métier différée (fenêtre serveur existante)
 * sont concernées ; voir docs/OFFLINE_FIELD_ACCEPTANCE.md, section P12-04.
 */
import { call, type Schemas } from "../api/client";
import {
  queueBreakdown,
  queueFuelIssue,
  queueMeterReading,
  queueWeighingTicket,
  submitThroughOutbox,
  type Account,
  type BreakdownDraft,
  type DirectSubmitDeps,
  type DirectSubmitResult,
  type FuelIssueDraft,
  type MeterReadingDraft,
  type WeighingTicketDraft,
} from "./hseOfflineSync";

function incomplete(): never {
  throw new Error("Accusé de réception serveur incomplet");
}

/** Relevé de compteur (heure du relevé `read_at`, fenêtre serveur `meter_backdate_tolerance`). */
export function submitMeterReading(
  account: Account,
  siteId: string,
  vehicleId: string,
  body: MeterReadingDraft,
  summary: string,
  deps?: DirectSubmitDeps,
): Promise<DirectSubmitResult<Schemas["MeterReadingOut"]>> {
  // Corps identique à celui que la synchronisation reconstruit (l'engin est dans l'URL, jamais dans le corps).
  const sent = { meter_kind: body.meter_kind, value: body.value, read_at: body.read_at };
  return submitThroughOutbox(
    (operationId) => queueMeterReading(account, siteId, vehicleId, body, summary, new Date().toISOString(), operationId),
    async (idempotencyKey) =>
      (await call("post", "/vehicles/{vehicle_id}/meter-readings", { path: { vehicle_id: vehicleId }, body: sent, idempotencyKey }))
        .data,
    (reading) => (reading?.vehicle_meter_reading_id ? { id: reading.vehicle_meter_reading_id, reference: `relevé ${reading.value}` } : incomplete()),
    deps,
  );
}

/** Signalement de panne (heure du constat `reported_at`, fenêtre serveur `field_backdate_tolerance`). */
export function submitBreakdown(
  account: Account,
  siteId: string,
  body: BreakdownDraft,
  summary: string,
  deps?: DirectSubmitDeps,
): Promise<DirectSubmitResult<Schemas["WorkOrderOut"]>> {
  return submitThroughOutbox(
    (operationId) => queueBreakdown(account, siteId, body, summary, new Date().toISOString(), operationId),
    async (idempotencyKey) => (await call("post", "/work-orders", { body, idempotencyKey })).data,
    (order) => (order?.work_order_id && order.reference ? { id: order.work_order_id, reference: order.reference } : incomplete()),
    deps,
  );
}

/** Sortie de carburant (heure de la demande `requested_at`, fenêtre serveur existante de 24 h). */
export function submitFuelIssue(
  account: Account,
  siteId: string,
  body: FuelIssueDraft,
  summary: string,
  deps?: DirectSubmitDeps,
): Promise<DirectSubmitResult<Schemas["FuelIssueOut"]>> {
  return submitThroughOutbox(
    (operationId) => queueFuelIssue(account, siteId, body, summary, new Date().toISOString(), operationId),
    async (idempotencyKey) => (await call("post", "/fuel/issues", { body, idempotencyKey })).data,
    (issue) => (issue?.fuel_issue_id ? { id: issue.fuel_issue_id, reference: `sortie ${issue.liters} L — ${issue.tank_code}` } : incomplete()),
    deps,
  );
}

/** Ticket de pesée (heure de pesée `weighed_at`, fenêtre serveur `weighing_backdate_tolerance`). */
export function submitWeighingTicket(
  account: Account,
  siteId: string,
  body: WeighingTicketDraft,
  summary: string,
  deps?: DirectSubmitDeps,
): Promise<DirectSubmitResult<Schemas["WeighingOut"]>> {
  return submitThroughOutbox(
    (operationId) => queueWeighingTicket(account, siteId, body, summary, new Date().toISOString(), operationId),
    async (idempotencyKey) => (await call("post", "/weighing-tickets", { body, idempotencyKey })).data,
    (ticket) =>
      ticket?.weighing_ticket_id && ticket.ticket_number ? { id: ticket.weighing_ticket_id, reference: ticket.ticket_number } : incomplete(),
    deps,
  );
}
