import { useEffect, useState } from "react";
import { Link } from "react-router";

import { useMe } from "../auth/AuthContext";
import { useConnectivity } from "../lib/connectivity";
import { accountOf, countUnrecorded, syncAccount } from "../lib/hseOfflineSync";
import { queueIsActive } from "../lib/offlineEntryInfo";

const CHECK_MS = 15_000;

/**
 * Saisies non enregistrées par le serveur, visibles depuis toutes les pages. Les envoie en arrière-plan : sans cela,
 * une déclaration restait sur l'appareil tant que son auteur ne rouvrait pas l'écran de saisie.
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
    const check = async () => {
      const account = { tenantId, userId };
      let next = await countUnrecorded(account);
      if (next.waiting > 0 && canSync && !queueIsActive()) {
        await syncAccount(account);
        next = await countUnrecorded(account);
      }
      if (!stopped) setCount(next);
    };
    // Navigateur sans stockage local : aucune file, rien à signaler.
    const run = () => void check().catch(() => undefined);
    run();
    const timer = window.setInterval(run, CHECK_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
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
