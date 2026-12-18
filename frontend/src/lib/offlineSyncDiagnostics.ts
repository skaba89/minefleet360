/**
 * Diagnostic de la synchronisation hors ligne, sans donnée métier ni personnelle : seulement des états, des heures et
 * des compteurs. Il sert à qualifier un appareil réel (essai iPhone du 17-12-2026) en lisant l'écran « Mes saisies ».
 */
export type SyncTrigger = "minuterie" | "premier-plan" | "reseau" | "bouton" | "ouverture";

export interface SyncAttemptRecord {
  at: number;
  trigger: SyncTrigger;
  /** « non-tente » : rien n'a été lancé (hors ligne, file vide, autre écran déjà en charge, session absente). */
  outcome: "envoye" | "en-attente" | "session" | "verrou" | "erreur" | "non-tente";
  detail: string;
}

type Listener = () => void;
const MAX_RECORDS = 10;
let records: SyncAttemptRecord[] = [];
const listeners = new Set<Listener>();

export function recordSyncAttempt(record: SyncAttemptRecord): void {
  records = [record, ...records].slice(0, MAX_RECORDS);
  for (const listener of [...listeners]) listener();
}

export function recentSyncAttempts(): readonly SyncAttemptRecord[] {
  return records;
}

export function onSyncAttempt(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/**
 * Vide le journal des tentatives. Appelé à la déconnexion et à l'expiration de session (`offlineLogout.ts`) : sans
 * cela, le compte suivant du même onglet lirait les heures et compteurs d'envoi du précédent (P9-25).
 */
export function resetSyncAttempts(): void {
  records = [];
}

/**
 * Journal de l'appareil (P11-02), conservé après fermeture ou redémarrage de l'application, contrairement au journal
 * des tentatives ci-dessus (mémoire de l'onglet). Essai iPhone du 18-12-2026 : après reconnexion, ni le serveur ni
 * l'appareil ne montraient la saisie, et rien ne permettait de dire si elle avait été enregistrée, purgée ou jamais
 * créée. Chaque événement ne porte qu'une heure, un type et un code ou un nombre : jamais de contenu de saisie, de
 * jeton, de cookie ni d'identifiant de personne. Il est rangé sous le compte concerné : le compte suivant d'une
 * tablette partagée ne le voit pas (P9-25).
 */
export type JournalEvent =
  | "session-renouvelee"
  | "session-refusee"
  | "session-reseau"
  | "session-perdue"
  | "saisie-enregistree"
  | "envoi-direct"
  | "envoi-direct-en-attente"
  | "envoi-direct-refuse"
  | "purge-expiration"
  | "purge-deconnexion";

export interface JournalRecord {
  at: number;
  event: JournalEvent;
  /** Code d'erreur ou nombre, jamais de texte libre. */
  detail?: string;
}

const JOURNAL_PREFIX = "minefleet-sync-journal-v1:";
export const JOURNAL_MAX = 30;
const SAFE_DETAIL = /^[A-Za-z0-9_:. -]{0,60}$/;
const journalListeners = new Set<Listener>();

function journalKey(userId: string): string {
  return `${JOURNAL_PREFIX}${userId}`;
}

export function readJournal(userId: string | null | undefined): JournalRecord[] {
  if (!userId || typeof localStorage === "undefined") return [];
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(journalKey(userId)) ?? "[]");
    if (!Array.isArray(raw)) return [];
    return raw.filter(
      (r): r is JournalRecord =>
        !!r && typeof r === "object" && typeof (r as JournalRecord).at === "number" && typeof (r as JournalRecord).event === "string",
    );
  } catch {
    return [];
  }
}

/** Ajoute un événement ; un stockage plein ou absent ne bloque jamais la saisie ni l'envoi. */
export function appendJournal(userId: string | null | undefined, event: JournalEvent, detail?: string | number, at = Date.now()): void {
  if (!userId || typeof localStorage === "undefined") return;
  const text = detail === undefined ? undefined : String(detail);
  const record: JournalRecord = { at, event, ...(text !== undefined && SAFE_DETAIL.test(text) ? { detail: text } : {}) };
  try {
    localStorage.setItem(journalKey(userId), JSON.stringify([record, ...readJournal(userId)].slice(0, JOURNAL_MAX)));
  } catch {
    return;
  }
  for (const listener of [...journalListeners]) listener();
}

export function onJournalChange(listener: Listener): () => void {
  journalListeners.add(listener);
  return () => journalListeners.delete(listener);
}
