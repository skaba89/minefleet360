import { useEffect, useState } from "react";
import { Link } from "react-router";

import { useMe } from "../auth/AuthContext";
import { onForegroundOrReconnect, useConnectivity } from "../lib/connectivity";
import { accountOf, countUnrecorded, syncAccount } from "../lib/hseOfflineSync";
import { queueIsActive } from "../lib/offlineEntryInfo";
import { recordSyncAttempt, type SyncTrigger } from "../lib/offlineSyncDiagnostics";

const CHECK_MS = 15_000;

/**
 * Saisies non enregistrées par le serveur, visibles depuis toutes les pages. Les envoie en arrière-plan : sans cela,
 * une déclaration restait sur l'appareil tant que son auteur ne rouvrait pas l'écran de saisie.
 *
 * Déclenchement : à l'ouverture, toutes les 15 s, et dès le retour au premier plan ou du réseau. Une application
 * installée iOS reprend sans relancer la minuterie ni recevoir « online » (essai iPhone réel du 17-12-2026).
 */
export function OfflineQueueStatus() {
  const me = useMe();
  const online = useConnectivity();
  const { tenantId, userId } = accountOf(me);
  // Avant l'enrôlement obligatoire du second facteur, le serveur refuse tout : envoyer ferait rejeter les saisies.
  const canSync = online && !me.mfa_enrollment_required;
  const [count, setCount] = useState({ waiting: 0, rejected: 0 });

  useEffect(() => {
    let stopped = false;
    let running = false;
    const check = async (trigger: SyncTrigger) => {
      if (running) return;
      running = true;
      try {
        const account = { tenantId, userId };
        let next = await countUnrecorded(account);
        if (next.waiting > 0) {
          if (!canSync) {
            recordSyncAttempt({ at: Date.now(), trigger, outcome: "non-tente", detail: "réseau non détecté ou second facteur à enrôler" });
          } else if (queueIsActive()) {
            recordSyncAttempt({ at: Date.now(), trigger, outcome: "non-tente", detail: "l'écran des saisies envoie lui-même" });
          } else {
            const result = await syncAccount(account);
            next = await countUnrecorded(account);
            recordSyncAttempt({
              at: Date.now(),
              trigger,
              outcome: result.kind === "reauthenticate" ? "session" : result.kind === "locked" ? "verrou" : next.waiting > 0 ? "en-attente" : "envoye",
              detail: result.kind === "done" ? `${result.synchronized} envoyée(s), ${result.rejected} refusée(s), ${next.waiting} en attente` : result.kind,
            });
          }
        }
        if (!stopped) setCount(next);
      } catch (error) {
        recordSyncAttempt({ at: Date.now(), trigger, outcome: "erreur", detail: error instanceof Error ? error.name : "inconnue" });
      } finally {
        running = false;
      }
    };
    void check("ouverture");
    const timer = window.setInterval(() => void check("minuterie"), CHECK_MS);
    const stopForeground = onForegroundOrReconnect(() => void check("premier-plan"));
    return () => {
      stopped = true;
      window.clearInterval(timer);
      stopForeground();
    };
  }, [tenantId, userId, canSync]);

  const { waiting, rejected } = count;
  if (waiting + rejected === 0) return null;
  const parts = [waiting > 0 && `${waiting} saisie(s) à envoyer`, rejected > 0 && `${rejected} refusée(s)`].filter(Boolean);
  return (
    <Link to="/mes-saisies" className={`connectivity-status ${rejected > 0 ? "connectivity-status--offline" : "queue-waiting"}`}>
      {parts.join(", ")}
    </Link>
  );
}
