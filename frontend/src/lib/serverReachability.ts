/**
 * Joignabilité constatée du serveur, en complément de `navigator.onLine`.
 *
 * Essai iPhone réel du 17-12-2026 : application installée rouverte avec le réseau, requêtes de l'API en 200, mais une
 * déclaration hors ligne jamais envoyée. `navigator.onLine` peut rester faux dans une application installée iOS après
 * un passage en mode avion ; l'envoi en attendait alors le retour indéfiniment. Une réponse HTTP reçue APRÈS le
 * dernier événement « offline » prouve que le réseau est là. Une coupure (événement « offline ») efface cette preuve.
 */
type Listener = () => void;

let lastResponseAt = 0;
let lastOfflineEventAt = 0; // dernière coupure : événement « offline » ou requête échouée faute de réseau
const listeners = new Set<Listener>();

function notify(): void {
  for (const listener of [...listeners]) listener();
}

/** Appelé par le client API pour toute réponse HTTP reçue, quel que soit son statut. */
export function markServerResponse(now = Date.now()): void {
  const wasReachable = serverRecentlyReachable();
  lastResponseAt = now;
  if (!wasReachable) notify();
}

/**
 * Coupure annoncée par le navigateur, ou requête échouée faute de réseau : la preuve de joignabilité précédente ne
 * vaut plus. Une application iOS reprise après une mise en veille ne reçoit pas toujours l'événement « offline ».
 */
export function markNetworkFailure(now = Date.now()): void {
  lastOfflineEventAt = now;
  notify();
}

/** Vrai si une réponse du serveur est arrivée depuis la dernière coupure annoncée. */
export function serverRecentlyReachable(): boolean {
  return lastResponseAt > 0 && lastResponseAt > lastOfflineEventAt;
}

export function lastServerResponseAt(): number | null {
  return lastResponseAt > 0 ? lastResponseAt : null;
}

export function onServerReachabilityChange(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Pour les tests uniquement. */
export function resetServerReachability(): void {
  lastResponseAt = 0;
  lastOfflineEventAt = 0;
}

if (typeof window !== "undefined") {
  window.addEventListener("offline", () => markNetworkFailure());
}
