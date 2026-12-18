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
