import { clearOfflineDrafts } from "./offlineDrafts";
import { clearFieldProfile } from "./offlineFieldProfile";
import { clearInspectionKit } from "./offlineInspectionKit";
import { purgeAccountOutbox, purgeOutboxKeepingPending } from "./offline-outbox";

type Profile = { workspace_code: string; user_account_id: string };

/**
 * Déconnexion volontaire (après avertissement) : brouillons, profil terrain, kit d'inspection et file locale de CE
 * compte sont effacés. Sur une tablette partagée, les saisies des autres comptes et la quarantaine restent en place :
 * elles attendent leur auteur (décision n° 12).
 */
export async function purgeDraftsForSignedOutUser(profile: Profile): Promise<void> {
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
  const results = await Promise.allSettled([
    clearOfflineDrafts(`${profile.workspace_code}:${profile.user_account_id}`),
    purgeOutboxKeepingPending({ tenantId: profile.workspace_code, userId: profile.user_account_id }),
  ]);
  if (results.some((result) => result.status === "rejected")) {
    throw new Error("La suppression des données locales n'a pas pu être confirmée");
  }
}
