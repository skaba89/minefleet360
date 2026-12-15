/** File IndexedDB de commandes terrain : seules les routes explicitement activées sont acceptées. */
import { assertOfflinePayloadSafe } from "./offline-payload-guard";
import { identityKey, type OfflineIdentity } from "./offline-scope";
import { requestStoragePersistenceOnce } from "./offlineStoragePersistence";

export type OutboxStatus = "pending" | "syncing" | "synchronized" | "rejected";

export interface OutboxEntry {
  operationId: string;
  tenantId: string;
  userId: string;
  siteId: string;
  endpoint: string;
  payload: Record<string, unknown>;
  createdAt: string;
  status: OutboxStatus;
  attempts: number;
  errorCode?: string;
  /** Motif du refus rédigé par le serveur. */
  errorMessage?: string;
  /** Prochaine tentative autorisée (ms epoch) après une erreur transitoire. */
  retryAt?: number | null;
  /**
   * Délai accordé quand `retryAt` a été fixé (backoff ou `Retry-After`, en ms). Une échéance plus lointaine que ce
   * délai trahit une horloge d'appareil reculée depuis : elle n'est plus fiable et ne bloque pas la file.
   */
  retryDelayMs?: number | null;
  /** Accusé de réception serveur : présent seulement après une réponse 2xx. */
  serverId?: string;
  serverReference?: string;
  syncedAt?: string;
  /** Libellé d'affichage local (ex. nom de la checklist) : jamais envoyé au serveur. */
  summary?: string;
}

/** Durée maximale de conservation locale d'une opération non synchronisée. */
export const OUTBOX_RETENTION_MS = 7 * 24 * 3600 * 1000;

const DB_NAME = "minefleet-field-outbox-v1";
const STORE = "operations";
/**
 * Saisies anciennes dont le propriétaire n'est pas certain (version 1 de la base, données altérées) : jamais
 * montrées, jamais envoyées, jamais effacées sans action explicite.
 */
const QUARANTINE = "quarantine";
/** Version 2 : magasin de quarantaine, rempli une fois à la montée de version (voir `migrateLegacy`). */
const VERSION = 2;
/** Routes autorisées explicitement : déclarations append-only et idempotentes côté serveur. */
export const HSE_INCIDENT_ENDPOINT = "/hse/incidents";
export const HSE_INSPECTION_ENDPOINT = "/hse/inspections";
/** Relevé de compteur : l'engin est dans la charge utile, l'URL réelle est résolue à l'envoi. */
export const METER_READING_ENDPOINT = "/vehicles/{vehicle_id}/meter-readings";
/** Signalement de panne (ordre de travail demandé) : création append-only et idempotente. */
export const WORK_ORDER_ENDPOINT = "/work-orders";
/** Avancement de mission différé : la mission est dans la charge utile, l'URL réelle est résolue à l'envoi. */
export const MISSION_EVENT_ENDPOINT = "/missions/{mission_id}/events";
/** Sortie de carburant (demande de ravitaillement) : création append-only et idempotente, PENDING_APPROVAL à l'arrivée. */
export const FUEL_ISSUE_ENDPOINT = "/fuel/issues";
/** Ticket de pesée (pont bascule) : création append-only et idempotente ; la dédup RM-074 reste intacte sans clé. */
export const WEIGHING_TICKET_ENDPOINT = "/weighing-tickets";
const ENABLED_ENDPOINTS: ReadonlySet<string> = new Set([
  HSE_INCIDENT_ENDPOINT,
  HSE_INSPECTION_ENDPOINT,
  METER_READING_ENDPOINT,
  WORK_ORDER_ENDPOINT,
  MISSION_EVENT_ENDPOINT,
  FUEL_ISSUE_ENDPOINT,
  WEIGHING_TICKET_ENDPOINT,
]);

/** Route synchronisable hors ligne : création append-only et idempotente côté serveur (Idempotency-Key). */
export function isSyncableEndpoint(endpoint: string): boolean {
  return ENABLED_ENDPOINTS.has(endpoint);
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const STATUSES: ReadonlySet<string> = new Set(["pending", "syncing", "synchronized", "rejected"]);
const isText = (value: unknown, max = 200): value is string => typeof value === "string" && value.length > 0 && value.length <= max;

export type QuarantineReason = "owner_unknown" | "owner_incomplete" | "invalid";

/**
 * Propriétaire certain : société (code d'espace) et compte (UUID) présents et bien formés, opération complète.
 * Sinon, le motif de la mise en quarantaine. Un compte n'est jamais deviné ni complété.
 */
export function ownerProblem(value: unknown): QuarantineReason | null {
  if (!value || typeof value !== "object") return "invalid";
  const e = value as Record<string, unknown>;
  if (!(typeof e.userId === "string" && UUID.test(e.userId))) return "owner_unknown";
  if (!isText(e.tenantId, 64)) return "owner_incomplete";
  if (
    !isText(e.operationId) ||
    !isText(e.siteId) ||
    typeof e.endpoint !== "string" ||
    !ENABLED_ENDPOINTS.has(e.endpoint) ||
    typeof e.status !== "string" ||
    !STATUSES.has(e.status) ||
    !e.payload ||
    typeof e.payload !== "object" ||
    typeof e.createdAt !== "string" ||
    !Number.isFinite(Date.parse(e.createdAt))
  ) {
    return "invalid";
  }
  return null;
}

/** Saisie en quarantaine : l'original est gardé tel quel, avec ce qu'il dit (ou non) de son auteur. */
export interface QuarantinedEntry {
  operationId: string;
  quarantinedAt: string;
  reason: QuarantineReason;
  /** Indices d'auteur lus dans l'original, sans rien deviner : null si absents ou mal formés. */
  ownerHint: { tenantId: string | null; userId: string | null };
  original: Record<string, unknown>;
}

function quarantineOf(value: Record<string, unknown>, reason: QuarantineReason, nowIso: string): QuarantinedEntry {
  return {
    operationId: String(value.operationId),
    quarantinedAt: nowIso,
    reason,
    ownerHint: {
      tenantId: isText(value.tenantId, 64) ? value.tenantId : null,
      userId: typeof value.userId === "string" && UUID.test(value.userId) ? value.userId : null,
    },
    original: value,
  };
}

/**
 * Montée de version 1 → 2, dans la transaction de version (atomique : tout ou rien). Chaque saisie dont le
 * propriétaire n'est pas certain passe en quarantaine ; les autres restent attribuées à leur auteur enregistré.
 */
function migrateLegacy(operations: IDBObjectStore, quarantine: IDBObjectStore, nowIso: string): void {
  const cursorRequest = operations.openCursor();
  cursorRequest.onsuccess = () => {
    const cursor = cursorRequest.result;
    if (!cursor) return;
    const value = cursor.value as Record<string, unknown>;
    const reason = ownerProblem(value);
    if (reason) {
      quarantine.put(quarantineOf(value, reason, nowIso));
      cursor.delete();
    }
    cursor.continue();
  };
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    if (typeof indexedDB === "undefined") {
      reject(new Error("IndexedDB indisponible"));
      return;
    }
    const request = indexedDB.open(DB_NAME, VERSION);
    request.onupgradeneeded = (event) => {
      const db = request.result;
      const fresh = !db.objectStoreNames.contains(STORE);
      if (fresh) db.createObjectStore(STORE, { keyPath: "operationId" });
      if (!db.objectStoreNames.contains(QUARANTINE)) db.createObjectStore(QUARANTINE, { keyPath: "operationId" });
      const tx = request.transaction;
      if (!fresh && tx && (event as IDBVersionChangeEvent).oldVersion < 2) {
        migrateLegacy(tx.objectStore(STORE), tx.objectStore(QUARANTINE), new Date().toISOString());
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("Ouverture IndexedDB impossible"));
  });
}

function runTransaction<T>(
  mode: IDBTransactionMode,
  operation: (store: IDBObjectStore, resolve: (value: T) => void, reject: (error: Error) => void, quarantine: IDBObjectStore) => void,
  stores: string[] = [STORE],
): Promise<T> {
  return openDb().then(
    (db) =>
      new Promise<T>((resolve, reject) => {
        const tx = db.transaction(stores, mode);
        const store = tx.objectStore(stores[0]!);
        const quarantine = stores.includes(QUARANTINE) ? tx.objectStore(QUARANTINE) : store;
        let value: T;
        let ready = false;
        let failure: Error | null = null;
        tx.oncomplete = () => {
          db.close();
          if (failure) reject(failure);
          else if (ready) resolve(value);
          else reject(new Error("Résultat IndexedDB indisponible"));
        };
        tx.onerror = () => {
          db.close();
          reject(failure ?? tx.error ?? new Error("Transaction IndexedDB échouée"));
        };
        tx.onabort = () => {
          db.close();
          reject(failure ?? tx.error ?? new Error("Transaction IndexedDB annulée"));
        };
        operation(store, (result) => {
          value = result;
          ready = true;
        }, (error) => {
          // Refus métier : la transaction est annulée, rien de ce qu'elle a commencé n'est conservé.
          failure = error;
          try {
            tx.abort();
          } catch {
            // Déjà terminée : l'erreur est rendue par oncomplete.
          }
        }, quarantine);
      }),
  );
}

export function assertAllowedEntry(entry: OutboxEntry): void {
  if (!ENABLED_ENDPOINTS.has(entry.endpoint)) {
    throw new Error("Synchronisation hors ligne indisponible pour cette opération");
  }
  assertOfflinePayloadSafe(entry.payload);
  if (
    !entry.operationId ||
    !entry.tenantId ||
    !entry.userId ||
    !entry.siteId ||
    entry.status !== "pending" ||
    entry.attempts !== 0 ||
    !Number.isFinite(Date.parse(entry.createdAt))
  ) {
    throw new Error("Opération hors ligne invalide");
  }
}

/**
 * Refuse toute écriture métier jusqu'à validation et activation d'une route spécifique. Une fois la saisie enregistrée,
 * la persistance du stockage est demandée (une fois par appareil, D-DEL-15b), sans être attendue : la saisie n'en
 * dépend jamais.
 */
export async function enqueue(entry: OutboxEntry): Promise<void> {
  assertAllowedEntry(entry);
  await runTransaction<void>("readwrite", (store, resolve, reject) => {
    const request = store.add(entry);
    request.onsuccess = () => resolve(undefined);
    request.onerror = () => reject(request.error ?? new Error("Enregistrement impossible"));
  });
  void requestStoragePersistenceOnce();
}

/** Le périmètre est toujours imposé par le compte courant, jamais depuis l'entrée stockée. */
export async function listPending(identity: OfflineIdentity): Promise<OutboxEntry[]> {
  const currentScope = identityKey(identity);
  return (await readAll())
    .filter((e) => ownerProblem(e) === null && identityKey(e) === currentScope && e.status === "pending")
    .sort((a, b) => a.createdAt.localeCompare(b.createdAt) || a.operationId.localeCompare(b.operationId));
}

function readAll(): Promise<OutboxEntry[]> {
  return runTransaction<OutboxEntry[]>("readonly", (store, resolve, reject) => {
    const request = store.getAll();
    request.onsuccess = () => resolve(request.result as OutboxEntry[]);
    request.onerror = () => reject(request.error ?? new Error("Lecture impossible"));
  });
}

function sameAccount(entry: OutboxEntry, account: { tenantId: string; userId: string }): boolean {
  if (!account.tenantId || !account.userId) throw new Error("Identité terrain incomplète");
  return entry.tenantId === account.tenantId && entry.userId === account.userId;
}

/** Saisie de ce compte, au propriétaire certain : seule forme qu'un compte peut voir, envoyer ou effacer. */
function ownedBy(entry: OutboxEntry, account: { tenantId: string; userId: string }): boolean {
  return sameAccount(entry, account) && ownerProblem(entry) === null;
}

/** Toutes les opérations d'un compte (tous sites, tous états), dans l'ordre de saisie. */
export async function listForAccount(account: { tenantId: string; userId: string }): Promise<OutboxEntry[]> {
  return (await readAll())
    .filter((e) => ownedBy(e, account))
    .sort((a, b) => a.createdAt.localeCompare(b.createdAt) || a.operationId.localeCompare(b.operationId));
}

/** Remplace une opération existante du même compte ; l'identité et la charge sont immuables. */
export async function updateEntry(entry: OutboxEntry): Promise<void> {
  await runTransaction<void>("readwrite", (store, resolve, reject) => {
    const get = store.get(entry.operationId);
    get.onsuccess = () => {
      const current = get.result as OutboxEntry | undefined;
      if (
        !current ||
        current.tenantId !== entry.tenantId ||
        current.userId !== entry.userId ||
        current.siteId !== entry.siteId ||
        current.endpoint !== entry.endpoint ||
        JSON.stringify(current.payload) !== JSON.stringify(entry.payload)
      ) {
        reject(new Error("Opération hors ligne introuvable ou altérée"));
        return;
      }
      const put = store.put(entry);
      put.onsuccess = () => resolve(undefined);
      put.onerror = () => reject(put.error ?? new Error("Mise à jour impossible"));
    };
    get.onerror = () => reject(get.error ?? new Error("Lecture impossible"));
  });
}

/** Retire une opération terminée (synchronisée ou rejetée) à la demande de son auteur. */
export async function removeEntry(account: { tenantId: string; userId: string }, operationId: string): Promise<void> {
  await runTransaction<void>("readwrite", (store, resolve, reject) => {
    const get = store.get(operationId);
    get.onsuccess = () => {
      const current = get.result as OutboxEntry | undefined;
      if (!current || !ownedBy(current, account)) {
        resolve(undefined);
        return;
      }
      if (current.status === "pending" || current.status === "syncing") {
        reject(new Error("Une opération non synchronisée ne peut pas être retirée"));
        return;
      }
      const del = store.delete(operationId);
      del.onsuccess = () => resolve(undefined);
      del.onerror = () => reject(del.error ?? new Error("Suppression impossible"));
    };
    get.onerror = () => reject(get.error ?? new Error("Lecture impossible"));
  });
}

/**
 * Saisie dont aucun envoi n'a jamais été essayé (décision déléguée D-DEL-15a) : en attente, aucun essai compté, aucune
 * erreur ni échéance de rejeu mémorisée. Lu sur les champs existants, sans montée de version IndexedDB. Toute trace
 * d'envoi (essai compté, `syncing` laissé par un onglet fermé en plein envoi, code d'erreur, échéance) en fait une
 * saisie tentée.
 */
export function neverAttempted(entry: OutboxEntry): boolean {
  return (
    entry.status === "pending" &&
    entry.attempts === 0 &&
    !entry.errorCode &&
    (entry.retryAt === undefined || entry.retryAt === null) &&
    !entry.serverId
  );
}

/**
 * Saisie que le serveur n'a pas enregistrée, refus compris : son auteur doit pouvoir la relire et la ressaisir.
 * Une saisie jamais tentée est toujours gardée (D-DEL-15a) : l'horloge de l'appareil n'est pas fiable et le serveur n'a
 * jamais eu l'occasion de la recevoir. Une saisie déjà tentée n'est plus gardée au-delà de la durée de rétention,
 * annoncée à l'écran.
 */
export function keptAfterExpiry(entry: OutboxEntry, account: { tenantId: string; userId: string }, nowMs: number): boolean {
  if (!sameAccount(entry, account) || entry.status === "synchronized") return false;
  return neverAttempted(entry) || nowMs - Date.parse(entry.createdAt) < OUTBOX_RETENTION_MS;
}

/**
 * Expiration de session : seul le compte qui expire est concerné. Ses saisies non enregistrées sont conservées pour
 * être rejouées ou relues après sa reconnexion (jamais sous un autre compte) ; ses saisies acquittées, et celles déjà
 * tentées qui ont dépassé la rétention annoncée à l'écran, sont supprimées. Une saisie jamais tentée n'est jamais
 * supprimée ici (D-DEL-15a). Les saisies des AUTRES comptes de l'appareil et la
 * quarantaine ne sont jamais touchées (tablette partagée, décision n° 12).
 */
export async function purgeOutboxKeepingPending(
  account: { tenantId: string; userId: string },
  nowMs: number = Date.now(),
): Promise<void> {
  if (!account.tenantId || !account.userId) throw new Error("Identité terrain incomplète");
  await deleteWhere((entry) => ownedBy(entry, account) && !keptAfterExpiry(entry, account, nowMs));
}

/**
 * Déconnexion volontaire (après avertissement) : toutes les saisies de CE compte sont supprimées de l'appareil.
 * Celles des autres comptes et la quarantaine restent en place.
 */
export async function purgeAccountOutbox(account: { tenantId: string; userId: string }): Promise<void> {
  if (!account.tenantId || !account.userId) throw new Error("Identité terrain incomplète");
  await deleteWhere((entry) => ownedBy(entry, account));
}

function deleteWhere(condemned: (entry: OutboxEntry) => boolean): Promise<void> {
  return runTransaction<void>("readwrite", (store, resolve, reject) => {
    const request = store.openCursor();
    request.onsuccess = () => {
      const cursor = request.result;
      if (!cursor) {
        resolve(undefined);
        return;
      }
      if (condemned(cursor.value as OutboxEntry)) cursor.delete();
      cursor.continue();
    };
    request.onerror = () => reject(request.error ?? new Error("Purge impossible"));
  });
}

/**
 * Saisies non enregistrées d'AUTRES comptes sur cet appareil : un nombre seulement, jamais leur contenu ni leur
 * auteur. Elles attendent la reconnexion de leur auteur.
 */
export async function countHeldForOtherAccounts(account: { tenantId: string; userId: string }): Promise<number> {
  if (!account.tenantId || !account.userId) throw new Error("Identité terrain incomplète");
  return (await readAll()).filter((e) => ownerProblem(e) === null && !sameAccount(e, account) && e.status !== "synchronized").length;
}

/** Ce qu'un compte connecté peut savoir d'une saisie en quarantaine : jamais son contenu. */
export interface QuarantineSummary {
  operationId: string;
  quarantinedAt: string;
  reason: QuarantineReason;
  /** Date de saisie si elle est lisible. */
  createdAt: string | null;
  endpoint: string | null;
  /** L'auteur indiqué dans l'original est ce compte : il peut reprendre la saisie (si elle est complète) ou l'effacer. */
  mine: boolean;
  /** Reprise possible : auteur reconnu et saisie complète, autorisée hors ligne et sans champ sensible. */
  claimable: boolean;
  /** Effacement explicite permis : auteur reconnu, ou aucun auteur indiqué (personne ne peut la reprendre). */
  erasable: boolean;
}

function hintMatches(q: QuarantinedEntry, account: { tenantId: string; userId: string }): boolean {
  return q.ownerHint.userId === account.userId && (q.ownerHint.tenantId === null || q.ownerHint.tenantId === account.tenantId);
}

/** Saisie reprise par son auteur reconnu : propriétaire = session courante, contenu et clé d'idempotence inchangés. */
function restored(q: QuarantinedEntry, account: { tenantId: string; userId: string }): OutboxEntry | null {
  const o = q.original;
  const status = o.status === "synchronized" || o.status === "rejected" ? o.status : "pending";
  const entry = {
    operationId: q.operationId,
    tenantId: account.tenantId,
    userId: account.userId,
    siteId: o.siteId,
    endpoint: o.endpoint,
    payload: o.payload,
    createdAt: o.createdAt,
    status,
    attempts: 0,
    ...(isText(o.summary) ? { summary: o.summary } : {}),
    ...(status !== "pending" && isText(o.serverId) ? { serverId: o.serverId } : {}),
    ...(status !== "pending" && isText(o.serverReference) ? { serverReference: o.serverReference } : {}),
    ...(status === "rejected" && isText(o.errorCode) ? { errorCode: o.errorCode } : {}),
    ...(status === "rejected" && isText(o.errorMessage, 2000) ? { errorMessage: o.errorMessage } : {}),
  } as OutboxEntry;
  if (ownerProblem(entry) !== null) return null;
  try {
    assertOfflinePayloadSafe(entry.payload);
  } catch {
    return null;
  }
  return entry;
}

export async function listQuarantine(account: { tenantId: string; userId: string }): Promise<QuarantineSummary[]> {
  if (!account.tenantId || !account.userId) throw new Error("Identité terrain incomplète");
  const all = await runTransaction<QuarantinedEntry[]>("readonly", (_store, resolve, reject, quarantine) => {
    const request = quarantine.getAll();
    request.onsuccess = () => resolve(request.result as QuarantinedEntry[]);
    request.onerror = () => reject(request.error ?? new Error("Lecture impossible"));
  }, [QUARANTINE]);
  return all
    .map((q) => {
      const mine = hintMatches(q, account);
      const createdAt = typeof q.original.createdAt === "string" && Number.isFinite(Date.parse(q.original.createdAt)) ? q.original.createdAt : null;
      const endpoint = typeof q.original.endpoint === "string" && ENABLED_ENDPOINTS.has(q.original.endpoint) ? q.original.endpoint : null;
      return {
        operationId: q.operationId,
        quarantinedAt: q.quarantinedAt,
        reason: q.reason,
        createdAt,
        endpoint,
        mine,
        claimable: mine && restored(q, account) !== null,
        erasable: mine || q.ownerHint.userId === null,
      };
    })
    .sort((a, b) => (a.createdAt ?? "").localeCompare(b.createdAt ?? "") || a.operationId.localeCompare(b.operationId));
}

/**
 * Reprise explicite par l'auteur reconnu (même compte, même société si elle est indiquée) : la saisie rejoint sa
 * file, attribuée à ce compte, et ne partira qu'avec sa session. Refusée pour tout autre compte.
 */
export async function claimQuarantined(account: { tenantId: string; userId: string }, operationId: string): Promise<void> {
  if (!account.tenantId || !account.userId) throw new Error("Identité terrain incomplète");
  await runTransaction<void>("readwrite", (store, resolve, reject, quarantine) => {
    const get = quarantine.get(operationId);
    get.onsuccess = () => {
      const q = get.result as QuarantinedEntry | undefined;
      if (!q || !hintMatches(q, account)) {
        reject(new Error("Cette saisie ne peut être reprise que par son auteur"));
        return;
      }
      const entry = restored(q, account);
      if (!entry) {
        reject(new Error("Saisie incomplète : elle ne peut pas être reprise, seulement effacée"));
        return;
      }
      const add = store.add(entry);
      add.onsuccess = () => {
        const del = quarantine.delete(operationId);
        del.onsuccess = () => resolve(undefined);
        del.onerror = () => reject(del.error ?? new Error("Reprise impossible"));
      };
      add.onerror = () => reject(add.error ?? new Error("Reprise impossible"));
    };
    get.onerror = () => reject(get.error ?? new Error("Lecture impossible"));
  }, [STORE, QUARANTINE]);
}

/**
 * Effacement explicite (l'écran demande confirmation) : permis à l'auteur reconnu, ou à tout compte connecté quand
 * l'original n'indique aucun auteur (personne ne peut alors la reprendre). Refusé sinon.
 */
export async function eraseQuarantined(account: { tenantId: string; userId: string }, operationId: string): Promise<void> {
  if (!account.tenantId || !account.userId) throw new Error("Identité terrain incomplète");
  await runTransaction<void>("readwrite", (_store, resolve, reject, quarantine) => {
    const get = quarantine.get(operationId);
    get.onsuccess = () => {
      const q = get.result as QuarantinedEntry | undefined;
      if (!q || !(hintMatches(q, account) || q.ownerHint.userId === null)) {
        reject(new Error("Cette saisie ne peut être effacée que par son auteur"));
        return;
      }
      const del = quarantine.delete(operationId);
      del.onsuccess = () => resolve(undefined);
      del.onerror = () => reject(del.error ?? new Error("Effacement impossible"));
    };
    get.onerror = () => reject(get.error ?? new Error("Lecture impossible"));
  }, [QUARANTINE]);
}
