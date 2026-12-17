import { useEffect, useState } from "react";

import type { Account } from "../lib/hseOfflineSync";
import { listForAccount, type OutboxEntry } from "../lib/offline-outbox";
import { onSyncAttempt, recentSyncAttempts, type SyncAttemptRecord } from "../lib/offlineSyncDiagnostics";
import { isOnline } from "../lib/connectivity";
import { lastServerResponseAt, onServerReachabilityChange, serverRecentlyReachable } from "../lib/serverReachability";
import { formatDateTime } from "../lib/time";

const TRIGGER: Record<SyncAttemptRecord["trigger"], string> = {
  minuterie: "minuterie",
  "premier-plan": "retour au premier plan ou du réseau",
  reseau: "retour du réseau",
  bouton: "bouton",
  ouverture: "ouverture",
};
const OUTCOME: Record<SyncAttemptRecord["outcome"], string> = {
  envoye: "envoyé",
  "en-attente": "toujours en attente",
  session: "session à renouveler",
  verrou: "envoi déjà en cours ailleurs",
  erreur: "erreur",
  "non-tente": "non tenté",
};

interface Snapshot {
  browserOnline: boolean | null;
  serverReachable: boolean;
  detectedOnline: boolean;
  lastResponse: number | null;
  locks: boolean;
  standalone: boolean;
  serviceWorker: boolean;
  visibility: string;
}

function snapshot(): Snapshot {
  const nav = typeof navigator === "undefined" ? undefined : navigator;
  return {
    browserOnline: nav ? nav.onLine : null,
    serverReachable: serverRecentlyReachable(),
    detectedOnline: isOnline(),
    lastResponse: lastServerResponseAt(),
    locks: Boolean(nav && (nav as { locks?: unknown }).locks),
    standalone:
      (typeof window !== "undefined" && window.matchMedia?.("(display-mode: standalone)").matches === true) ||
      (nav as { standalone?: boolean } | undefined)?.standalone === true,
    serviceWorker: Boolean(nav?.serviceWorker?.controller),
    visibility: typeof document === "undefined" ? "inconnue" : document.visibilityState,
  };
}

const iso = (ms: number | null | undefined) => (ms ? new Date(ms).toISOString() : null);
const yesNo = (value: boolean | null) => (value === null ? "inconnu" : value ? "oui" : "non");

/**
 * Diagnostic de synchronisation, pour qualifier un appareil réel. Aucun contenu de saisie (titre, description, lieu)
 * ni identifiant de personne : seulement des états, des compteurs et des heures.
 */
export function SyncDiagnostics({ account, timeZone }: { account: Account; timeZone: string }) {
  const { tenantId, userId } = account;
  const [state, setState] = useState(snapshot);
  const [attempts, setAttempts] = useState(recentSyncAttempts);
  const [entries, setEntries] = useState<OutboxEntry[]>([]);

  useEffect(() => {
    let active = true;
    const refresh = () => {
      setState(snapshot());
      setAttempts(recentSyncAttempts());
      listForAccount({ tenantId, userId }).then(
        (list) => active && setEntries(list.filter((e) => e.status !== "synchronized")),
        () => active && setEntries([]),
      );
    };
    refresh();
    const timer = window.setInterval(refresh, 5_000);
    const stopAttempts = onSyncAttempt(refresh);
    const stopReach = onServerReachabilityChange(refresh);
    return () => {
      active = false;
      window.clearInterval(timer);
      stopAttempts();
      stopReach();
    };
  }, [tenantId, userId]);

  return (
    <details className="card">
      <summary>Diagnostic de synchronisation</summary>
      <p className="muted">
        À lire lors d'un essai sur appareil : états et heures seulement, aucun contenu de saisie.
      </p>
      <dl>
        <dt>Réseau annoncé par le navigateur</dt><dd>{yesNo(state.browserOnline)}</dd>
        <dt>Réponse du serveur depuis la dernière coupure</dt><dd>{yesNo(state.serverReachable)}</dd>
        <dt>Réseau retenu par l'application</dt><dd>{yesNo(state.detectedOnline)}</dd>
        <dt>Dernière réponse du serveur</dt><dd>{formatDateTime(iso(state.lastResponse), timeZone)}</dd>
        <dt>Application installée</dt><dd>{yesNo(state.standalone)}</dd>
        <dt>Service worker actif</dt><dd>{yesNo(state.serviceWorker)}</dd>
        <dt>Verrou d'envoi disponible</dt><dd>{yesNo(state.locks)}</dd>
        <dt>Visibilité</dt><dd>{state.visibility}</dd>
      </dl>
      <h3>Saisies non envoyées : {entries.length}</h3>
      {entries.length > 0 && (
        <ul>
          {entries.map((entry, index) => (
            <li key={entry.operationId}>
              n° {index + 1} · état {entry.status} · {entry.attempts} tentative(s)
              {entry.errorCode ? ` · code ${entry.errorCode}` : ""}
              {entry.retryAt ? ` · prochaine tentative ${formatDateTime(iso(entry.retryAt), timeZone)}` : ""}
            </li>
          ))}
        </ul>
      )}
      <h3>Dernières tentatives</h3>
      {attempts.length === 0 ? (
        <p className="muted">Aucune tentative depuis l'ouverture de l'application.</p>
      ) : (
        <ul>
          {attempts.map((attempt, index) => (
            <li key={`${attempt.at}-${index}`}>
              {formatDateTime(iso(attempt.at), timeZone)} · {TRIGGER[attempt.trigger]} · {OUTCOME[attempt.outcome]} · {attempt.detail}
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}
