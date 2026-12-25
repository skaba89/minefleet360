/**
 * Saisies terrain hors ligne (incidents et inspections HSE, relevés de compteur, signalements de panne) :
 * file outbox de bout en bout.
 *
 * - La saisie est enregistrée dans l'outbox IndexedDB, liée au tenant, au compte et au site.
 * - La synchronisation est déclenchée explicitement (retour du réseau, bouton, minuterie), sous verrou
 *   Web Locks exclusif par compte : deux onglets n'envoient jamais la même file en parallèle.
 * - Chaque envoi porte `Idempotency-Key = operationId` : le serveur crée l'incident une seule fois, revérifie
 *   l'authentification, le droit de déclarer et le site, et renvoie l'incident d'origine en cas de rejeu.
 * - Une opération n'est « synchronisée » qu'après une réponse 2xx portant la référence serveur.
 * - Une opération ne part qu'avec la session de son auteur (`asUser`) : sur une tablette partagée, le jeton d'un
 *   compte ne sert jamais à envoyer la saisie d'un autre, même après un rafraîchissement venu d'un autre onglet.
 */
import { ApiError, request, sessionSubject, type Schemas } from "../api/client";
import {
  enqueue,
  FUEL_ISSUE_ENDPOINT,
  HSE_INCIDENT_ENDPOINT,
  HSE_INSPECTION_ENDPOINT,
  isSyncableEndpoint,
  listForAccount,
  METER_READING_ENDPOINT,
  removeEntry,
  MISSION_EVENT_ENDPOINT,
  WEIGHING_TICKET_ENDPOINT,
  WORK_ORDER_ENDPOINT,
  updateEntry,
  type OutboxEntry,
} from "./offline-outbox";
import { label, MISSION_STATUS } from "./labels";
import { withExclusiveOfflineSync, type LockManagerLike } from "./offline-sync-lock";
import { transitionAfterResponse } from "./offline-sync-state";
import { appendJournal } from "./offlineSyncDiagnostics";

export type IncidentDraft = Schemas["IncidentCreate"];
export type InspectionDraft = Schemas["InspectionCreate"];
export type Account = { tenantId: string; userId: string };

export interface SyncDeps {
  list: (account: Account) => Promise<OutboxEntry[]>;
  update: (entry: OutboxEntry) => Promise<void>;
  send: (entry: OutboxEntry) => Promise<{ id: string; reference: string }>;
  locks: LockManagerLike | null;
  now: () => number;
  /** Compte de la session ouverte (claim `sub`) : la file d'un autre compte n'est jamais touchée. */
  sessionUser?: () => string | null;
}

export type SyncResult =
  | { kind: "locked" }
  | { kind: "done"; synchronized: number; rejected: number; waiting: number }
  | { kind: "reauthenticate" };

export function accountOf(me: { workspace_code: string; user_account_id: string }): Account {
  return { tenantId: me.workspace_code, userId: me.user_account_id };
}

export async function queueIncident(
  account: Account,
  body: IncidentDraft,
  nowIso = new Date().toISOString(),
  operationId: string = crypto.randomUUID(),
): Promise<OutboxEntry> {
  const entry: OutboxEntry = {
    operationId,
    tenantId: account.tenantId,
    userId: account.userId,
    siteId: body.site_id,
    endpoint: HSE_INCIDENT_ENDPOINT,
    payload: { ...body },
    createdAt: nowIso,
    status: "pending",
    attempts: 0,
  };
  await enqueue(entry);
  return entry;
}

/**
 * Inspection HSE saisie sans réseau (ou dont la réponse s'est perdue) : même file, même clé d'idempotence.
 * `summary` (nom de la checklist) sert seulement à l'affichage local ; il n'est jamais envoyé.
 */
export async function queueInspection(
  account: Account,
  body: InspectionDraft,
  summary: string,
  nowIso = new Date().toISOString(),
  operationId: string = crypto.randomUUID(),
): Promise<OutboxEntry> {
  const entry: OutboxEntry = {
    operationId,
    tenantId: account.tenantId,
    userId: account.userId,
    siteId: body.site_id,
    endpoint: HSE_INSPECTION_ENDPOINT,
    payload: { ...body },
    createdAt: nowIso,
    status: "pending",
    attempts: 0,
    summary: summary.slice(0, 200),
  };
  await enqueue(entry);
  return entry;
}

export type MeterReadingDraft = Schemas["MeterReadingCreate"] & { read_at: string };

/**
 * Relevé de compteur saisi sans réseau : l'engin voyage dans la charge utile locale et n'est jamais envoyé
 * dans le corps (il est dans l'URL). `read_at` est obligatoire : l'heure du relevé, pas celle de l'envoi.
 */
export async function queueMeterReading(
  account: Account,
  siteId: string,
  vehicleId: string,
  body: MeterReadingDraft,
  summary: string,
  nowIso = new Date().toISOString(),
  operationId: string = crypto.randomUUID(),
): Promise<OutboxEntry> {
  const entry: OutboxEntry = {
    operationId,
    tenantId: account.tenantId,
    userId: account.userId,
    siteId,
    endpoint: METER_READING_ENDPOINT,
    payload: { vehicle_id: vehicleId, meter_kind: body.meter_kind, value: body.value, read_at: body.read_at },
    createdAt: nowIso,
    status: "pending",
    attempts: 0,
    summary: summary.slice(0, 200),
  };
  await enqueue(entry);
  return entry;
}

export type BreakdownDraft = Schemas["WorkOrderCreate"] & { reported_at: string };

/**
 * Signalement de panne saisi sans réseau : `reported_at` porte l'heure du constat ; une panne bloquante
 * n'immobilise l'engin qu'à la synchronisation (l'écran le signale).
 */
export async function queueBreakdown(
  account: Account,
  siteId: string,
  body: BreakdownDraft,
  summary: string,
  nowIso = new Date().toISOString(),
  operationId: string = crypto.randomUUID(),
): Promise<OutboxEntry> {
  const entry: OutboxEntry = {
    operationId,
    tenantId: account.tenantId,
    userId: account.userId,
    siteId,
    endpoint: WORK_ORDER_ENDPOINT,
    payload: { ...body },
    createdAt: nowIso,
    status: "pending",
    attempts: 0,
    summary: summary.slice(0, 200),
  };
  await enqueue(entry);
  return entry;
}

export type FuelIssueDraft = Schemas["IssueCreate"];

/**
 * Sortie de carburant (demande de ravitaillement) saisie sans réseau : `requested_at` porte l'heure de la
 * demande. La sortie arrive PENDING_APPROVAL : l'approbation reste un contrôle séparé, jamais contourné.
 */
export async function queueFuelIssue(
  account: Account,
  siteId: string,
  body: FuelIssueDraft,
  summary: string,
  nowIso = new Date().toISOString(),
  operationId: string = crypto.randomUUID(),
): Promise<OutboxEntry> {
  const entry: OutboxEntry = {
    operationId,
    tenantId: account.tenantId,
    userId: account.userId,
    siteId,
    endpoint: FUEL_ISSUE_ENDPOINT,
    payload: { ...body },
    createdAt: nowIso,
    status: "pending",
    attempts: 0,
    summary: summary.slice(0, 200),
  };
  await enqueue(entry);
  return entry;
}

export type WeighingTicketDraft = Schemas["WeighingCreate"];

/**
 * Ticket de pesée saisi sans réseau au pont bascule : le numéro de ticket imprimé et l'heure de la pesée
 * voyagent dans la charge utile ; le tonnage reste soumis à l'approbation (ajout seul, RM-073) et la
 * dédup métier RM-074 (pont + numéro) reste intacte pour les renvois sans clé.
 */
export async function queueWeighingTicket(
  account: Account,
  siteId: string,
  body: WeighingTicketDraft,
  summary: string,
  nowIso = new Date().toISOString(),
  operationId: string = crypto.randomUUID(),
): Promise<OutboxEntry> {
  const entry: OutboxEntry = {
    operationId,
    tenantId: account.tenantId,
    userId: account.userId,
    siteId,
    endpoint: WEIGHING_TICKET_ENDPOINT,
    payload: { ...body },
    createdAt: nowIso,
    status: "pending",
    attempts: 0,
    summary: summary.slice(0, 200),
  };
  await enqueue(entry);
  return entry;
}

/** Saisies que le serveur n'a pas enregistrées : à envoyer, ou refusées et encore à relire par leur auteur. */
export async function countUnrecorded(account: Account): Promise<{ waiting: number; rejected: number }> {
  const entries = await listForAccount(account);
  const rejected = entries.filter((e) => e.status === "rejected").length;
  return { waiting: entries.filter((e) => e.status === "pending" || e.status === "syncing").length, rejected };
}

/** Essais accordés à une étape de mission dont la version change entre la relecture et l'envoi. */
const MAX_VERSION_RETRIES = 5;

/**
 * Étape de mission : la version est relue juste avant chaque envoi, donc `VERSION_CONFLICT` dit seulement qu'une
 * autre personne a écrit entre les deux requêtes. L'étape n'a pas été jugée : elle est représentée, jamais forcée.
 */
function lostVersionRace(entry: OutboxEntry, error: unknown): boolean {
  return entry.endpoint === MISSION_EVENT_ENDPOINT && error instanceof ApiError && error.code === "VERSION_CONFLICT" &&
    entry.attempts < MAX_VERSION_RETRIES;
}

async function sendEntry(entry: OutboxEntry): Promise<{ id: string; reference: string }> {
  if (entry.endpoint === MISSION_EVENT_ENDPOINT) {
    const { mission_id: missionId, ...body } = entry.payload;
    if (typeof missionId !== "string" || !/^[0-9a-f-]{36}$/i.test(missionId)) throw new Error("Mission invalide");
    const path = `/missions/${missionId}`;
    // Version courante relue à l'envoi : l'événement est appliqué s'il reste compatible avec l'état
    // (transition, ordre chronologique, affectation attendue revérifiés par le serveur), jamais forcé.
    const current = await request<Schemas["MissionOut"]>(path, { method: "GET", asUser: entry.userId });
    const { data } = await request<Schemas["MissionOut"]>(`${path}/events`, {
      method: "POST",
      body,
      ifMatch: current.etag,
      asUser: entry.userId,
    });
    if (!data?.mission_id) throw new Error("Accusé de réception serveur incomplet");
    return { id: data.mission_id, reference: label(MISSION_STATUS, data.status) };
  }
  if (entry.endpoint === WORK_ORDER_ENDPOINT) {
    const { data } = await request<Schemas["WorkOrderOut"]>(entry.endpoint, {
      method: "POST",
      body: entry.payload,
      idempotencyKey: entry.operationId,
      asUser: entry.userId,
    });
    if (!data?.work_order_id || !data.reference) throw new Error("Accusé de réception serveur incomplet");
    return { id: data.work_order_id, reference: data.reference };
  }
  if (entry.endpoint === METER_READING_ENDPOINT) {
    const { vehicle_id: vehicleId, ...body } = entry.payload;
    if (typeof vehicleId !== "string" || !/^[0-9a-f-]{36}$/i.test(vehicleId)) throw new Error("Engin invalide");
    const { data } = await request<Schemas["MeterReadingOut"]>(`/vehicles/${vehicleId}/meter-readings`, {
      method: "POST",
      body,
      idempotencyKey: entry.operationId,
      asUser: entry.userId,
    });
    if (!data?.vehicle_meter_reading_id) throw new Error("Accusé de réception serveur incomplet");
    return { id: data.vehicle_meter_reading_id, reference: `relevé ${data.value}` };
  }
  if (entry.endpoint === HSE_INSPECTION_ENDPOINT) {
    const { data } = await request<Schemas["InspectionOut"]>(entry.endpoint, {
      method: "POST",
      body: entry.payload,
      idempotencyKey: entry.operationId,
      asUser: entry.userId,
    });
    if (!data?.hse_inspection_id || !data.reference) throw new Error("Accusé de réception serveur incomplet");
    return { id: data.hse_inspection_id, reference: data.reference };
  }
  if (entry.endpoint === FUEL_ISSUE_ENDPOINT) {
    const { data } = await request<Schemas["FuelIssueOut"]>(entry.endpoint, {
      method: "POST",
      body: entry.payload,
      idempotencyKey: entry.operationId,
      asUser: entry.userId,
    });
    if (!data?.fuel_issue_id) throw new Error("Accusé de réception serveur incomplet");
    return { id: data.fuel_issue_id, reference: `sortie ${data.liters} L — ${data.tank_code}` };
  }
  if (entry.endpoint === WEIGHING_TICKET_ENDPOINT) {
    const { data } = await request<Schemas["WeighingOut"]>(entry.endpoint, {
      method: "POST",
      body: entry.payload,
      idempotencyKey: entry.operationId,
      asUser: entry.userId,
    });
    if (!data?.weighing_ticket_id || !data?.ticket_number) throw new Error("Accusé de réception serveur incomplet");
    return { id: data.weighing_ticket_id, reference: data.ticket_number };
  }
  if (entry.endpoint !== HSE_INCIDENT_ENDPOINT) throw new Error("Opération hors ligne non prise en charge");
  const { data } = await request<Schemas["IncidentOut"]>(entry.endpoint, {
    method: "POST",
    body: entry.payload,
    idempotencyKey: entry.operationId,
    asUser: entry.userId,
  });
  if (!data?.hse_incident_id || !data.reference) throw new Error("Accusé de réception serveur incomplet");
  return { id: data.hse_incident_id, reference: data.reference };
}

function browserLocks(): LockManagerLike | null {
  const locks = typeof navigator !== "undefined" ? (navigator as { locks?: unknown }).locks : undefined;
  return (locks as LockManagerLike | undefined) ?? null;
}

export const defaultSyncDeps: SyncDeps = {
  list: listForAccount,
  update: updateEntry,
  send: sendEntry,
  locks: browserLocks(),
  now: () => Date.now(),
  sessionUser: sessionSubject,
};

/**
 * Échéance de rejeu encore à attendre. Une horloge qui avance ne laisse jamais plus que le délai accordé : s'il reste
 * davantage, l'heure de l'appareil a reculé depuis (correction au retour du réseau, réglage manuel) et le temps
 * réellement écoulé est inconnu. L'échéance est alors ignorée : un essai de plus, idempotent (même clé), plutôt
 * qu'une file figée aussi longtemps que l'écart d'horloge. Une saisie enregistrée avant cette règle (sans délai
 * mémorisé) garde son échéance d'origine.
 */
function retryStillDue(entry: OutboxEntry, nowMs: number): boolean {
  if (!entry.retryAt || entry.retryAt <= nowMs) return false;
  const granted = entry.retryDelayMs;
  if (typeof granted === "number" && Number.isFinite(granted) && granted >= 0) return entry.retryAt - nowMs <= granted;
  return true;
}

/** Statut HTTP d'un échec : null pour une coupure réseau ou une réponse inexploitable (rejouable). */
function statusOf(error: unknown): number | null {
  if (error instanceof ApiError) return error.status === 0 ? null : error.status;
  return null;
}

/**
 * Même clé encore en cours de traitement côté serveur (réponse perdue puis rejeu immédiat) : rien n'a été jugé, la
 * saisie est rejouée plus tard au lieu d'être marquée refusée (409 générique).
 */
function stillInProgress(error: unknown): boolean {
  return error instanceof ApiError && error.code === "IDEMPOTENCY_IN_PROGRESS";
}

export type DirectSubmitResult<T> = { kind: "sent"; data: T } | { kind: "queued"; reason: "network" | "session" | "busy" };

export interface DirectSubmitDeps {
  update: (entry: OutboxEntry) => Promise<void>;
  remove: (account: Account, operationId: string) => Promise<void>;
  locks: LockManagerLike | null;
  now: () => number;
}

const defaultDirectDeps: DirectSubmitDeps = {
  update: updateEntry,
  remove: removeEntry,
  locks: browserLocks(),
  now: () => Date.now(),
};

/** Refus définitif du serveur (la saisie elle-même est en cause) ; tout le reste est rejouable avec la même clé. */
function definitiveRefusal(error: unknown): error is ApiError {
  if (!(error instanceof ApiError) || stillInProgress(error)) return false;
  const status = error.status;
  return status >= 400 && status < 500 && status !== 401 && status !== 408 && status !== 429;
}

/** La saisie est-elle encore dans la file de l'appareil ? Une file illisible vaut « non » : rien n'est alors promis. */
async function stillOnDevice(account: Account, operationId: string): Promise<boolean> {
  try {
    return (await listForAccount(account)).some((e) => e.operationId === operationId);
  } catch {
    return false;
  }
}

/**
 * Envoi direct d'une saisie terrain AVEC journal préalable (P11-02). Avant, la saisie faite « en ligne » n'existait
 * qu'en mémoire jusqu'à la réponse du serveur, et n'entrait dans la file qu'après une coupure constatée. Si la
 * requête restait pendante (réseau faible) puis que l'application était suspendue ou fermée, ou si la session était
 * déclarée perdue pendant l'envoi (retour à l'écran de connexion), la saisie disparaissait sans trace : ni sur le
 * serveur, ni « en attente » sur l'appareil.
 *
 * Désormais : 1) la saisie est d'abord enregistrée dans la file IndexedDB (même clé d'idempotence que l'envoi) ;
 * 2) elle est envoyée sous le verrou d'envoi du compte ; 3) l'accusé du serveur la retire de la file. Une coupure,
 * une erreur serveur ou une session à renouveler la laissent « en attente » : elle repart seule, sans doublon (même
 * clé). Un refus définitif (validation, droit) remonte l'erreur au formulaire, encore ouvert, et la saisie reste
 * sur l'appareil marquée « refusée » avec son motif (P12-04b), jamais rejouée, retirée seulement par son auteur.
 * Si le stockage local est indisponible, l'envoi direct seul est conservé (comportement antérieur).
 */
export async function submitThroughOutbox<T>(
  persist: (operationId: string) => Promise<OutboxEntry>,
  send: (idempotencyKey: string) => Promise<T>,
  ack: (data: T) => { id: string; reference: string },
  deps: DirectSubmitDeps = defaultDirectDeps,
): Promise<DirectSubmitResult<T>> {
  const operationId = crypto.randomUUID();
  let entry: OutboxEntry;
  try {
    entry = await persist(operationId);
  } catch {
    return { kind: "sent", data: await send(operationId) };
  }
  const account = { tenantId: entry.tenantId, userId: entry.userId };
  appendJournal(account.userId, "saisie-enregistree", entry.endpoint.replace(/[{}]/g, "").split("/").filter(Boolean).join("."));
  const run = async (): Promise<DirectSubmitResult<T>> => {
    try {
      await deps.update({ ...entry, status: "syncing" });
    } catch (error) {
      // P14-06 : stockage plein juste après l'enregistrement. La saisie est sur l'appareil et partira de toute façon :
      // rendre une erreur la ferait refaire, donc enregistrer deux fois. L'envoi continue avec la même clé.
      if (!(await stillOnDevice(account, operationId))) throw error;
    }
    let data: T;
    let receipt: { id: string; reference: string };
    try {
      data = await send(operationId);
      receipt = ack(data);
    } catch (error) {
      const code = error instanceof ApiError ? error.code : "NETWORK_ERROR";
      if (definitiveRefusal(error)) {
        // P12-04b : la saisie refusée RESTE sur l'appareil, « refusée » avec le motif du serveur, comme un refus reçu
        // pendant une reprise. Fermer le formulaire ne la fait plus disparaître : son auteur la relit dans « Mes
        // saisies » et ne la retire que par une action explicite. Elle n'est jamais rejouée (la reprise ne prend que
        // les saisies en attente). Aucune donnée de plus que la saisie déjà écrite avant l'envoi.
        try {
          await deps.update({
            ...entry,
            status: "rejected",
            attempts: 1,
            retryAt: null,
            retryDelayMs: null,
            errorCode: code,
            errorMessage: error.message.slice(0, 2000),
          });
        } catch {
          // Stockage local devenu indisponible au moment du refus (cas dégradé, documenté) : le motif reste affiché au
          // formulaire ouvert. La saisie demeure « syncing » ; si le stockage revient, la reprise la renvoie UNE fois
          // avec la même clé, le serveur la juge à nouveau et elle est alors marquée « refusée » (aucun doublon).
        }
        appendJournal(account.userId, "envoi-direct-refuse", code);
        throw error;
      }
      const session = error instanceof ApiError && error.status === 401;
      try {
        await deps.update({
          ...entry,
          status: "pending",
          attempts: 1,
          retryAt: null,
          retryDelayMs: null,
          errorCode: session ? "SESSION_EXPIRED" : code,
        });
      } catch {
        // Même cas : « en attente » n'est annoncé que si la saisie est encore sur l'appareil (elle y est rejouable).
        if (!(await stillOnDevice(account, operationId))) throw error;
      }
      appendJournal(account.userId, "envoi-direct-en-attente", session ? "SESSION_EXPIRED" : code);
      return { kind: "queued", reason: session ? "session" : "network" };
    }
    try {
      await deps.update({
        ...entry,
        status: "synchronized",
        attempts: 1,
        retryAt: null,
        retryDelayMs: null,
        serverId: receipt.id,
        serverReference: receipt.reference,
        syncedAt: new Date(deps.now()).toISOString(),
      });
      // Accusé reçu : la trace locale n'apporte rien (l'écran ouvre directement la saisie enregistrée).
      await deps.remove(account, operationId);
    } catch {
      // Stockage local indisponible après l'accusé : l'opération reste « syncing » et son rejeu (même clé) renverra la
      // saisie déjà enregistrée, sans doublon. Le formulaire ne doit pas inviter à la refaire.
    }
    appendJournal(account.userId, "envoi-direct");
    return { kind: "sent", data };
  };
  if (!deps.locks) return run();
  const lockScope = { tenantId: account.tenantId, userId: account.userId, siteId: "*" };
  const locked = await withExclusiveOfflineSync(lockScope, deps.locks, run);
  // Un autre onglet envoie déjà la file de ce compte : la saisie y est, elle partira avec elle (jamais en double).
  return locked.acquired ? locked.result : { kind: "queued", reason: "busy" };
}

/**
 * Synchronise la file du compte, dans l'ordre de saisie. Une erreur transitoire arrête la passe (l'ordre
 * est préservé) ; un rejet définitif est marqué et la passe continue ; un 401 interrompt tout.
 */
export async function syncAccount(account: Account, deps: SyncDeps = defaultSyncDeps): Promise<SyncResult> {
  // Session d'un autre compte (changement de compte, autre onglet) : la file reste intacte, rien n'est envoyé.
  const authorSession = () => !deps.sessionUser || deps.sessionUser() === account.userId;
  if (!authorSession()) return { kind: "reauthenticate" };
  const lockScope = { tenantId: account.tenantId, userId: account.userId, siteId: "*" };
  const locked = await withExclusiveOfflineSync(lockScope, deps.locks, async (): Promise<SyncResult> => {
    let synchronized = 0;
    let rejected = 0;
    // Relue sous verrou : un autre onglet a pu terminer des opérations entre-temps.
    const queue = (await deps.list(account)).filter((e) => e.status === "pending" || e.status === "syncing");
    for (let index = 0; index < queue.length; index += 1) {
      const entry = queue[index]!;
      if (!isSyncableEndpoint(entry.endpoint) || entry.tenantId !== account.tenantId || entry.userId !== account.userId) {
        continue;
      }
      // Une opération « syncing » orpheline (onglet fermé en plein envoi) est rejouable : la clé est stable.
      if (entry.status === "pending" && retryStillDue(entry, deps.now())) {
        return { kind: "done", synchronized, rejected, waiting: queue.length - index };
      }
      if (!authorSession()) return { kind: "reauthenticate" };
      await deps.update({ ...entry, status: "syncing" });
      try {
        const ack = await deps.send(entry);
        await deps.update({
          ...entry,
          status: "synchronized",
          attempts: entry.attempts + 1,
          retryAt: null,
          retryDelayMs: null,
          errorCode: undefined,
          serverId: ack.id,
          serverReference: ack.reference,
          syncedAt: new Date(deps.now()).toISOString(),
        });
        synchronized += 1;
      } catch (error) {
        const now = deps.now();
        const outcome = transitionAfterResponse(
          entry.attempts,
          lostVersionRace(entry, error) || stillInProgress(error) ? null : statusOf(error),
          now,
          error instanceof ApiError ? error.retryAfterSeconds ?? undefined : undefined,
        );
        if (outcome.state === "rejected") {
          const code = error instanceof ApiError ? error.code : outcome.errorCode ?? "REJECTED";
          await deps.update({
            ...entry, status: "rejected", attempts: outcome.attempts, retryAt: null, retryDelayMs: null, errorCode: code,
            errorMessage: error instanceof ApiError ? error.message : undefined,
          });
          rejected += 1;
          continue;
        }
        if (outcome.state === "reauthenticate") {
          await deps.update({
            ...entry, status: "pending", attempts: outcome.attempts, retryAt: null, retryDelayMs: null, errorCode: "SESSION_EXPIRED",
          });
          return { kind: "reauthenticate" };
        }
        await deps.update({
          ...entry,
          status: "pending",
          attempts: outcome.attempts,
          retryAt: outcome.retryAt,
          retryDelayMs: outcome.retryAt === null ? null : outcome.retryAt - now,
          errorCode: error instanceof ApiError ? error.code : "NETWORK_ERROR",
        });
        return { kind: "done", synchronized, rejected, waiting: queue.length - index };
      }
    }
    return { kind: "done", synchronized, rejected, waiting: 0 };
  });
  return locked.acquired ? locked.result : { kind: "locked" };
}
