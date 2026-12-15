/**
 * Stockage persistant (décision déléguée D-DEL-15b) : au premier enregistrement d'une saisie hors ligne, le navigateur
 * est prié UNE fois de ne pas effacer de lui-même les données du site (`navigator.storage.persist()`), par exemple
 * quand l'appareil manque de place. La demande ne bloque jamais la saisie : API absente, refus ou erreur, la saisie est
 * déjà enregistrée. Le résultat est consigné sur l'appareil (aucune donnée personnelle) pour être affiché avec la file.
 */
export type StoragePersistence = "granted" | "denied" | "unavailable";

const KEY = "minefleet-storage-persistence";
const EVENT = "minefleet:storage-persistence";
const VALUES: ReadonlySet<string> = new Set(["granted", "denied", "unavailable"]);

type StorageManagerLike = { persist?: () => Promise<boolean> };

function local(): Storage | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

/** Résultat consigné de la demande, ou null si elle n'a pas encore été faite sur cet appareil. */
export function storagePersistence(): StoragePersistence | null {
  const value = local()?.getItem(KEY) ?? null;
  return value !== null && VALUES.has(value) ? (value as StoragePersistence) : null;
}

function record(result: StoragePersistence): void {
  try {
    local()?.setItem(KEY, result);
  } catch {
    // Stockage plein ou interdit : le résultat n'est pas consigné, la saisie n'en dépend pas.
  }
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent<StoragePersistence>(EVENT, { detail: result }));
}

function browserStorage(): StorageManagerLike | undefined {
  return typeof navigator !== "undefined" ? (navigator as { storage?: StorageManagerLike }).storage : undefined;
}

let inFlight: Promise<StoragePersistence> | null = null;

/**
 * Demande la persistance une seule fois par appareil (le résultat consigné vaut réponse ensuite). Ne rejette jamais.
 * `storage` est injectable pour les tests ; par défaut, `navigator.storage`.
 */
export function requestStoragePersistenceOnce(storage: StorageManagerLike | undefined = browserStorage()): Promise<StoragePersistence> {
  const known = storagePersistence();
  if (known !== null) return Promise.resolve(known);
  if (inFlight) return inFlight;
  inFlight = (async (): Promise<StoragePersistence> => {
    let result: StoragePersistence;
    if (!storage || typeof storage.persist !== "function") {
      result = "unavailable";
    } else {
      try {
        result = (await storage.persist()) ? "granted" : "denied";
      } catch {
        result = "denied";
      }
    }
    record(result);
    return result;
  })().finally(() => {
    inFlight = null;
  });
  return inFlight;
}

/** Abonnement au résultat (affichage) ; renvoie la fonction de désabonnement. */
export function onStoragePersistenceChange(listener: (result: StoragePersistence) => void): () => void {
  if (typeof window === "undefined") return () => undefined;
  const handler = (event: Event) => listener((event as CustomEvent<StoragePersistence>).detail);
  window.addEventListener(EVENT, handler);
  return () => window.removeEventListener(EVENT, handler);
}

/** Texte affiché avec la file locale ; null tant que la demande n'a pas été faite. */
export function storagePersistenceText(result: StoragePersistence | null): string | null {
  if (result === "granted") return "Le navigateur s'est engagé à conserver les saisies de cet appareil, même s'il manque de place.";
  if (result === "denied") {
    return "Le navigateur n'a pas garanti la conservation des saisies s'il manque de place : synchronisez dès que possible et ne videz pas les données du site.";
  }
  if (result === "unavailable") {
    return "Ce navigateur ne permet pas de protéger les saisies contre un nettoyage automatique : synchronisez dès que possible.";
  }
  return null;
}
