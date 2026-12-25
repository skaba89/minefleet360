import { useEffect, useId, useRef, useState } from "react";

import { useConnectivity } from "../lib/connectivity";
import { accountOf, syncAccount } from "../lib/hseOfflineSync";
import { NO_WEB_LOCKS_TEXT, webLocksAvailable } from "../lib/offline-sync-lock";
import { describeLogout, inventoryBeforeLogout, sameUnsent, unsentCount, type LogoutInventory } from "../lib/offlineLogout";

interface Owner {
  workspace_code: string;
  user_account_id: string;
  mfa_enrollment_required?: boolean;
}

/**
 * Confirmation de déconnexion quand des saisies n'ont pas quitté l'appareil (P8-09). Le texte est dérivé de
 * l'inventaire (`describeLogout`) : il annonce ce que `purgeDraftsForSignedOutUser` efface et ce qu'elle conserve.
 * Ordre des actions : « Envoyer maintenant » (si le réseau est là), « Annuler », puis la suppression, qui exige de
 * cocher une case. `initial` vaut null si le stockage local n'a pas pu être lu.
 */
export function LogoutConfirmDialog({
  owner,
  initial,
  onCancel,
  onConfirm,
}: {
  owner: Owner;
  initial: LogoutInventory | null;
  onCancel: () => void;
  onConfirm: () => Promise<void>;
}) {
  const online = useConnectivity();
  const ref = useRef<HTMLDialogElement>(null);
  const firstAction = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  const summaryId = useId();
  const [inventory, setInventory] = useState<LogoutInventory | null>(initial);
  const [busy, setBusy] = useState<"send" | "confirm" | null>(null);
  const [understood, setUnderstood] = useState(false);
  const [status, setStatus] = useState("");

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    // Fenêtre modale native (focus piégé, Échap) ; repli sur l'attribut `open` si le navigateur ne la gère pas.
    try {
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
    } catch {
      dialog.setAttribute("open", "");
    }
    firstAction.current?.focus();
    return () => {
      if (typeof dialog.close === "function" && dialog.open) dialog.close();
    };
  }, []);

  const unsent = inventory ? unsentCount(inventory) : null;
  const canSend = online && !owner.mfa_enrollment_required && (inventory === null || inventory.waiting > 0);
  const mustAcknowledge = unsent !== 0;
  const { removed, kept } = inventory ? describeLogout(inventory) : { removed: [], kept: [] };

  async function sendNow() {
    setBusy("send");
    setStatus("Envoi en cours…");
    try {
      const result = await syncAccount(accountOf(owner));
      const next = await inventoryBeforeLogout(owner);
      setInventory(next);
      setUnderstood(false);
      if (result.kind === "locked") setStatus(webLocksAvailable() ? "Un envoi est déjà en cours sur cet appareil : réessayez dans un instant." : NO_WEB_LOCKS_TEXT);
      else if (result.kind === "reauthenticate") setStatus("Session expirée : rien n'a été envoyé. Reconnectez-vous pour envoyer vos saisies.");
      else {
        const parts = [`${result.synchronized} saisie(s) envoyée(s)`];
        if (result.rejected > 0) parts.push(`${result.rejected} refusée(s) par le serveur`);
        if (next.waiting > 0) parts.push(`${next.waiting} toujours en attente (réseau ou serveur indisponible)`);
        setStatus(`${parts.join(", ")}.`);
      }
    } catch {
      setStatus("Envoi impossible pour le moment : vos saisies restent sur l'appareil.");
    } finally {
      setBusy(null);
    }
  }

  async function confirm() {
    setBusy("confirm");
    // Relu juste avant : si la situation a changé depuis l'annonce, rien n'est supprimé sans nouvelle lecture.
    const fresh = await inventoryBeforeLogout(owner).catch(() => null);
    if (fresh && (inventory === null || !sameUnsent(fresh, inventory))) {
      setInventory(fresh);
      setUnderstood(false);
      setStatus("Les saisies présentes sur l'appareil ont changé : relisez avant de confirmer.");
      setBusy(null);
      return;
    }
    await onConfirm();
  }

  let summary: string;
  if (inventory === null) {
    summary = "Les saisies de cet appareil n'ont pas pu être lues : celles de votre compte qui s'y trouveraient seraient supprimées.";
  } else if (unsent === 0) {
    summary = "Plus aucune saisie en attente ni refusée sur cet appareil : vous pouvez vous déconnecter sans rien perdre.";
  } else {
    summary = `${inventory.waiting} saisie(s) en attente d'envoi et ${inventory.rejected} saisie(s) refusée(s) conservée(s) sur cet appareil${
      inventory.drafts > 0 ? `, et ${inventory.drafts} brouillon(s)` : ""
    }. Si vous vous déconnectez, elles seront supprimées de cet appareil.`;
  }

  return (
    <dialog
      ref={ref}
      className="card"
      role="alertdialog"
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby={summaryId}
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) onCancel();
      }}
    >
      <h2 id={titleId}>Se déconnecter de cet appareil ?</h2>
      <p id={summaryId}>{summary}</p>
      {removed.length > 0 && (
        <>
          <h3>Supprimé de cet appareil à la déconnexion</h3>
          <ul aria-label="Supprimé de cet appareil">
            {removed.map((item) => <li key={item.key}>{item.text}</li>)}
          </ul>
        </>
      )}
      <h3>Conservé</h3>
      <ul aria-label="Conservé">
        {kept.map((item) => <li key={item.key}>{item.text}</li>)}
        <li>tout ce que le serveur a déjà enregistré, consultable après reconnexion</li>
      </ul>
      {!online && (
        <p className="muted">
          Pas de réseau : l'envoi reprendra au retour du réseau. La déconnexion doit aussi être confirmée par le serveur ;
          tant qu'elle ne l'est pas, rien n'est supprimé et votre session reste ouverte.
        </p>
      )}
      <p role="status" aria-live="polite">{status}</p>
      <div className="actions">
        {canSend && (
          <button ref={firstAction} type="button" className="primary" disabled={busy !== null} onClick={() => void sendNow()}>
            Envoyer maintenant
          </button>
        )}
        <button ref={canSend ? undefined : firstAction} type="button" disabled={busy !== null} onClick={onCancel}>
          Annuler
        </button>
      </div>
      {mustAcknowledge && (
        <label>
          <input type="checkbox" checked={understood} disabled={busy !== null} onChange={(e) => setUnderstood(e.target.checked)} />{" "}
          Je comprends que ces saisies seront définitivement supprimées de cet appareil
        </label>
      )}
      <button
        type="button"
        className={mustAcknowledge ? "danger" : "primary"}
        disabled={busy !== null || (mustAcknowledge && !understood)}
        onClick={() => void confirm()}
      >
        {mustAcknowledge ? "Supprimer de l'appareil et se déconnecter" : "Se déconnecter"}
      </button>
    </dialog>
  );
}
