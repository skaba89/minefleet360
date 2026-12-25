/** Verrou navigateur exclusif : refus fermé si Web Locks est absent. */
import { identityKey, type OfflineIdentity } from "./offline-scope";

export interface LockManagerLike {
  request<T>(
    name: string,
    options: { mode: "exclusive"; ifAvailable: true },
    callback: (lock: { name: string } | null) => Promise<T>,
  ): Promise<T>;
}

/** Vrai si le navigateur sait réserver l'envoi à un seul onglet. Sans cela, la file n'est jamais envoyée d'ici. */
export function webLocksAvailable(): boolean {
  return typeof navigator !== "undefined" && Boolean((navigator as { locks?: unknown }).locks);
}

/** Dit à la place de « déjà en cours dans un autre onglet » quand la vraie cause est le navigateur. */
export const NO_WEB_LOCKS_TEXT =
  "Ce navigateur ne permet pas l'envoi automatique : vos saisies restent sur cet appareil. Mettez le navigateur à jour, puis rouvrez l'application.";

/** Aucun fallback localStorage : il ne serait pas atomique entre onglets. */
export async function withExclusiveOfflineSync<T>(
  identity: OfflineIdentity,
  locks: LockManagerLike | null,
  work: () => Promise<T>,
): Promise<{ acquired: true; result: T } | { acquired: false }> {
  const scope = identityKey(identity);
  if (!locks) return { acquired: false };
  const name = `minefleet-offline-sync:${scope}`;
  return locks.request(name, { mode: "exclusive", ifAvailable: true }, async (lock) => {
    if (!lock) return { acquired: false };
    return { acquired: true, result: await work() };
  });
}
