import { clearOfflineDrafts, listOfflineDrafts } from "./offlineDrafts";
import { clearFieldProfile, loadFieldProfile } from "./offlineFieldProfile";
import { clearInspectionKit, loadInspectionKit } from "./offlineInspectionKit";
import { resetSyncAttempts } from "./offlineSyncDiagnostics";
import {
  countHeldForOtherAccounts,
  listForAccount,
  listQuarantine,
  purgeAccountOutbox,
  purgeOutboxKeepingPending,
} from "./offline-outbox";

type Profile = { workspace_code: string; user_account_id: string };

/**
 * Déconnexion volontaire (après avertissement) : brouillons, profil terrain, kit d'inspection et file locale de CE
 * compte sont effacés. Sur une tablette partagée, les saisies des autres comptes et la quarantaine restent en place :
 * elles attendent leur auteur (décision n° 12).
 */
export async function purgeDraftsForSignedOutUser(profile: Profile): Promise<void> {
  // Le journal des tentatives (heures, compteurs) est gardé en mémoire de l'onglet : le compte suivant ne le voit pas.
  resetSyncAttempts();
  clearFieldProfile(profile);
  clearInspectionKit(profile);
  // AllSettled garantit que la seconde purge est tentée même si la première échoue.
  const results = await Promise.allSettled([
    clearOfflineDrafts(`${profile.workspace_code}:${profile.user_account_id}`),
    purgeAccountOutbox({ tenantId: profile.workspace_code, userId: profile.user_account_id }),
  ]);
  if (results.some((result) => result.status === "rejected")) {
    throw new Error("La suppression des données locales n'a pas pu être confirmée");
  }
}

/**
 * Expiration de session (non choisie par l'utilisateur) : brouillons purgés, mais les déclarations terrain
 * en attente de CE compte sont conservées pour être synchronisées après sa reconnexion. Elles ne
 * contiennent aucun jeton et ne peuvent être rejouées que sous la même identité. Les saisies des autres comptes ne
 * sont jamais touchées.
 */
export async function purgeAfterSessionExpiry(profile: Profile): Promise<void> {
  resetSyncAttempts();
  const results = await Promise.allSettled([
    clearOfflineDrafts(`${profile.workspace_code}:${profile.user_account_id}`),
    purgeOutboxKeepingPending({ tenantId: profile.workspace_code, userId: profile.user_account_id }),
  ]);
  if (results.some((result) => result.status === "rejected")) {
    throw new Error("La suppression des données locales n'a pas pu être confirmée");
  }
}

/**
 * Ce que l'appareil contient pour un compte au moment où il demande à se déconnecter (P8-09). Les nombres décrivent
 * exactement ce que `purgeDraftsForSignedOutUser` efface (saisies et brouillons de CE compte, son profil terrain et son
 * kit d'inspection) et ce qu'elle laisse (saisies des autres comptes, quarantaine).
 */
export interface LogoutInventory {
  /** Saisies de ce compte en attente d'envoi (y compris un envoi interrompu). Supprimées. */
  waiting: number;
  /** Saisies de ce compte refusées par le serveur, gardées pour relecture. Supprimées. */
  rejected: number;
  /** Brouillons de note d'atelier de ce compte. Supprimés. */
  drafts: number;
  /** Trace locale de saisies déjà enregistrées par le serveur. Supprimée (rien ne se perd côté serveur). */
  recorded: number;
  /** Profil terrain (démarrage hors ligne) appartenant à ce compte. Supprimé. */
  fieldProfile: boolean;
  /** Kit d'inspection hors ligne de ce compte. Supprimé. */
  inspectionKit: boolean;
  /** Saisies non enregistrées d'autres comptes de l'appareil (nombre seulement). Conservées ; null si illisible. */
  otherAccounts: number | null;
  /** Saisies en quarantaine sur l'appareil. Conservées ; null si illisible. */
  quarantined: number | null;
}

/** Saisies qui seraient perdues : en attente, refusées, brouillons. Au-delà de zéro, la déconnexion demande confirmation. */
export function unsentCount(inventory: LogoutInventory): number {
  return inventory.waiting + inventory.rejected + inventory.drafts;
}

/** Même situation à risque : sert à exiger une nouvelle lecture si elle a changé entre l'annonce et la confirmation. */
export function sameUnsent(a: LogoutInventory, b: LogoutInventory): boolean {
  return a.waiting === b.waiting && a.rejected === b.rejected && a.drafts === b.drafts;
}

/**
 * Relit l'appareil. Échoue si la file ou les brouillons de ce compte sont illisibles : on ne peut alors rien annoncer
 * de sûr. Les compteurs des autres comptes et de la quarantaine sont seulement informatifs (null s'ils sont illisibles).
 */
export async function inventoryBeforeLogout(profile: Profile): Promise<LogoutInventory> {
  const account = { tenantId: profile.workspace_code, userId: profile.user_account_id };
  const stored = loadFieldProfile();
  const fieldProfile = stored?.workspace_code === profile.workspace_code && stored.user_account_id === profile.user_account_id;
  if (typeof indexedDB === "undefined") {
    // Navigateur sans IndexedDB : aucune saisie ni brouillon n'a pu y être enregistré.
    return { waiting: 0, rejected: 0, drafts: 0, recorded: 0, fieldProfile, inspectionKit: loadInspectionKit(profile) !== null, otherAccounts: 0, quarantined: 0 };
  }
  const [entries, drafts] = await Promise.all([
    listForAccount(account),
    listOfflineDrafts(`${profile.workspace_code}:${profile.user_account_id}`),
  ]);
  const [others, quarantine] = await Promise.allSettled([countHeldForOtherAccounts(account), listQuarantine(account)]);
  return {
    waiting: entries.filter((e) => e.status === "pending" || e.status === "syncing").length,
    rejected: entries.filter((e) => e.status === "rejected").length,
    drafts: drafts.length,
    recorded: entries.filter((e) => e.status === "synchronized").length,
    fieldProfile,
    inspectionKit: loadInspectionKit(profile) !== null,
    otherAccounts: others.status === "fulfilled" ? others.value : null,
    quarantined: quarantine.status === "fulfilled" ? quarantine.value.length : null,
  };
}

export type LogoutItemKey = keyof LogoutInventory;
export interface LogoutItem {
  key: LogoutItemKey;
  text: string;
}

/**
 * Texte de l'avertissement, dérivé du seul inventaire : chaque ligne « supprimé » correspond à une catégorie effacée
 * par `purgeDraftsForSignedOutUser`, chaque ligne « conservé » à une catégorie qu'elle ne touche pas
 * (vérifié par `offlineLogout.inventory.test.ts`).
 */
export function describeLogout(inventory: LogoutInventory): { removed: LogoutItem[]; kept: LogoutItem[] } {
  const removed: LogoutItem[] = [];
  const kept: LogoutItem[] = [];
  if (inventory.waiting > 0) removed.push({ key: "waiting", text: `${inventory.waiting} saisie(s) en attente d'envoi, jamais reçues par le serveur` });
  if (inventory.rejected > 0) removed.push({ key: "rejected", text: `${inventory.rejected} saisie(s) refusée(s) par le serveur, conservées jusqu'ici pour relecture` });
  if (inventory.drafts > 0) removed.push({ key: "drafts", text: `${inventory.drafts} brouillon(s) de note d'atelier` });
  if (inventory.recorded > 0) {
    removed.push({ key: "recorded", text: `la trace locale de ${inventory.recorded} saisie(s) déjà enregistrée(s) (elles restent sur le serveur)` });
  }
  if (inventory.fieldProfile) removed.push({ key: "fieldProfile", text: "votre profil terrain (démarrage hors ligne de l'application)" });
  if (inventory.inspectionKit) removed.push({ key: "inspectionKit", text: "votre kit d'inspection hors ligne" });
  if (inventory.otherAccounts) {
    kept.push({ key: "otherAccounts", text: `${inventory.otherAccounts} saisie(s) d'autres comptes de cette tablette, qui attendent leur auteur` });
  }
  if (inventory.quarantined) {
    kept.push({ key: "quarantined", text: `${inventory.quarantined} ancienne(s) saisie(s) mise(s) de côté (quarantaine), jamais effacée(s) sans action explicite` });
  }
  return { removed, kept };
}
