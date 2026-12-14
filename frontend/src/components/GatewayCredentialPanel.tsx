import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { ApiError, call, read, type Schemas } from "../api/client";
import type { SensorLocale } from "../lib/iotSensorLabels";
import { formatDateTime } from "../lib/time";
import { Badge, DataState } from "./common";

type Credential = Schemas["CredentialOut"];
const DAY = 24 * 60 * 60 * 1000;
/** Mêmes bornes que le serveur, qui reste seul juge. */
const MAX_USABLE = 2;
const LIST_LIMIT = 100;
const EXPIRES_SOON_DAYS = 14;

const STATUS: Record<Credential["status"], { tone: "ok" | "warn" | "neutral"; text: [string, string] }> = {
  USABLE: { tone: "ok", text: ["Utilisable", "Usable"] },
  EXPIRED: { tone: "warn", text: ["Expiré", "Expired"] },
  REVOKED: { tone: "neutral", text: ["Révoqué", "Revoked"] },
};

interface Props {
  gateway: Schemas["GatewayOut"];
  timeZone: string;
  locale?: SensorLocale;
  onClose: () => void;
}

/**
 * Identifiants machine d'une passerelle (P04-C) : émission, remplacement, révocation.
 *
 * Le jeton complet n'existe que dans la réponse d'émission. Il reste dans l'état de ce panneau, jamais dans le
 * cache des requêtes, le stockage du navigateur ou l'adresse, et disparaît avec lui.
 */
export function GatewayCredentialPanel({ gateway, timeZone, locale = "fr", onClose }: Props) {
  const t = (fr: string, en: string) => (locale === "en" ? en : fr);
  const [days, setDays] = useState(90);
  const [issued, setIssued] = useState<{ id: string; token: string } | null>(null);
  const [copied, setCopied] = useState<"" | "done" | "failed">("");
  const [confirming, setConfirming] = useState<string | null>(null);
  const path = { gateway_id: gateway.gateway_id };
  const list = useQuery({
    queryKey: ["iot-gateway-credentials", gateway.gateway_id],
    queryFn: () => read("/iot/gateways/{gateway_id}/credentials", { path }),
    gcTime: 0,
  });
  // Après un échec aussi : une réponse perdue peut avoir créé ou révoqué un identifiant.
  const onSettled = () => void list.refetch();
  const issue = useMutation({
    mutationFn: async (expiresInDays: number) => {
      const { data } = await call("post", "/iot/gateways/{gateway_id}/credentials", { path, body: { expires_in_days: expiresInDays } });
      setIssued({ id: data.credential_id, token: data.token }); // rien n'est renvoyé au cache des mutations
    },
    retry: false, // chaque nouvel essai créerait un autre identifiant
    onSettled,
  });
  const revoke = useMutation({
    mutationFn: async (credentialId: string) => {
      await call("post", "/iot/gateways/{gateway_id}/credentials/{credential_id}/revoke", { path: { ...path, credential_id: credentialId } });
    },
    onSuccess: (_data, credentialId) => setIssued((now) => (now?.id === credentialId ? null : now)),
    onSettled: () => {
      setConfirming(null);
      onSettled();
    },
  });
  const items = list.data ?? [];
  const usable = items.filter((item) => item.status === "USABLE").length;
  const busy = issue.isPending || revoke.isPending || list.isFetching;
  const error = issue.error ?? revoke.error;
  // Réponse perdue ou erreur du serveur : contrairement à un refus, l'identifiant peut exister.
  const maybeIssued = !!issue.error && !(issue.error instanceof ApiError && issue.error.status >= 400 && issue.error.status < 500);
  const eligible = gateway.status === "REGISTERED" && gateway.source_kind === "PHYSICAL";
  const date = (iso: string | null) => formatDateTime(iso, timeZone);
  const daysLeft = (item: Credential) => Math.ceil((Date.parse(item.expires_at) - Date.now()) / DAY);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    revoke.reset();
    setCopied("");
    issue.mutate(days);
  };
  const copy = async () => {
    if (!issued) return;
    try {
      await navigator.clipboard.writeText(issued.token);
      setCopied("done");
    } catch {
      setCopied("failed");
    }
  };

  return (
    <section className="card" aria-labelledby="gateway-credentials-heading">
      <h2 id="gateway-credentials-heading">{t("Identifiants machine", "Machine credentials")} : {gateway.external_id}</h2>
      <p className="muted small">
        {t(
          "Un identifiant permet à la passerelle d'envoyer ses mesures. Son émission et sa révocation sont inscrites au journal d'audit. Sa présence ne prouve pas que la passerelle est connectée.",
          "A credential lets the gateway send its measurements. Issuing and revoking are recorded in the audit log. Having one does not prove that the gateway is connected.",
        )}
      </p>
      <button type="button" onClick={onClose}>{t("Fermer les identifiants", "Close credentials")}</button>
      {issued && (
        <div className="secret-once" role="region" aria-label={t("Nouveau jeton", "New token")}>
          <p><strong>{t("Copiez ce jeton maintenant : il ne sera plus jamais affiché.", "Copy this token now: it will never be shown again.")}</strong></p>
          <p><code>{issued.token}</code></p>
          <div className="filters">
            <button type="button" onClick={() => void copy()}>{t("Copier le jeton", "Copy token")}</button>
            <button type="button" onClick={() => { setIssued(null); setCopied(""); }}>{t("J'ai enregistré le jeton", "I have saved the token")}</button>
          </div>
          <p role="status">
            {copied === "done" && t("Jeton copié. Videz le presse-papiers après usage.", "Token copied. Clear the clipboard after use.")}
            {copied === "failed" && t("Copie refusée par le navigateur : sélectionnez le jeton à la main.", "The browser refused to copy: select the token by hand.")}
          </p>
          <p className="muted small">{t("Ne l'envoyez ni par courriel ni par messagerie. Perdu, il se remplace : révoquez-le et émettez-en un autre.", "Do not send it by e-mail or chat. If lost, revoke it and issue another one.")}</p>
        </div>
      )}
      {error && (
        <p className="error" role="alert">
          {error instanceof ApiError && error.status > 0 ? error.message : t("Réponse non reçue.", "No response received.")}
          {maybeIssued &&
            ` ${t("Un identifiant a pu être créé sans que son jeton s'affiche : s'il figure dans la liste, révoquez-le.", "A credential may have been created without showing its token: if it is listed, revoke it.")}`}
        </p>
      )}
      <DataState loading={list.isLoading} error={list.error} empty={false}>
        {items.length === 0 ? <p>{t("Aucun identifiant : cette passerelle ne peut pas envoyer de mesures.", "No credential: this gateway cannot send measurements.")}</p> : (
          <table>
            <thead><tr>
              <th scope="col">{t("Identifiant", "Credential")}</th><th scope="col">{t("État", "Status")}</th><th scope="col">{t("Émis le", "Issued on")}</th>
              <th scope="col">{t("Expire le", "Expires on")}</th><th scope="col">{t("Révoqué le", "Revoked on")}</th><th scope="col">Action</th>
            </tr></thead>
            <tbody>
              {items.map((item) => {
                const short = item.credential_id.slice(0, 8);
                const left = daysLeft(item);
                return (
                  <tr key={item.credential_id}>
                    <td><code>{short}</code></td>
                    <td><Badge tone={STATUS[item.status].tone}>{t(...STATUS[item.status].text)}</Badge></td>
                    <td>{date(item.created_at)}</td>
                    <td>
                      {date(item.expires_at)}
                      {item.status === "USABLE" && left <= EXPIRES_SOON_DAYS && <div className="small"><strong>{t(`Expire dans ${left} jour(s)`, `Expires in ${left} day(s)`)}</strong></div>}
                    </td>
                    <td>{date(item.revoked_at)}</td>
                    <td>
                      {item.status !== "USABLE" ? "—" : confirming === item.credential_id ? (
                        <div role="group" aria-label={t(`Confirmer la révocation de ${short}`, `Confirm revoking ${short}`)}>
                          <p>
                            <strong>{t("Définitif.", "Permanent.")}</strong>{" "}
                            {usable === 1
                              ? t("C'est le seul identifiant utilisable : la passerelle sera refusée dès son prochain envoi, et ses mesures ne seront plus reçues.", "This is the only usable credential: the gateway will be refused at its next message and its measurements will no longer be received.")
                              : t("Vérifiez que la passerelle utilise déjà l'autre identifiant, sinon ses mesures ne seront plus reçues.", "Check that the gateway already uses the other credential, otherwise its measurements will no longer be received.")}
                          </p>
                          <button type="button" disabled={busy} onClick={() => { issue.reset(); revoke.mutate(item.credential_id); }}>{t("Révoquer définitivement", "Revoke permanently")}</button>
                          <button type="button" onClick={() => setConfirming(null)}>{t("Annuler", "Cancel")}</button>
                        </div>
                      ) : (
                        <button type="button" disabled={busy} aria-label={t(`Révoquer ${short}`, `Revoke ${short}`)} onClick={() => setConfirming(item.credential_id)}>{t("Révoquer", "Revoke")}</button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        {items.length === LIST_LIMIT && <p className="muted small">{t(`Les ${LIST_LIMIT} identifiants les plus récents sont affichés.`, `The ${LIST_LIMIT} most recent credentials are shown.`)}</p>}
        {!eligible ? (
          <p role="note">{t("Seule une passerelle physique en service reçoit un identifiant.", "Only a physical gateway in service can receive a credential.")}</p>
        ) : usable >= MAX_USABLE ? (
          <p role="note">{t("Deux identifiants sont utilisables, le maximum : révoquez l'ancien une fois la passerelle reconfigurée.", "Two credentials are usable, the maximum: revoke the old one once the gateway is reconfigured.")}</p>
        ) : (
          <form className="filters" aria-label={t("Émettre un identifiant", "Issue a credential")} onSubmit={submit}>
            <label>{t("Durée de validité (jours)", "Validity (days)")}
              <input type="number" required min={1} max={365} step={1} value={days || ""} onChange={(e) => setDays(e.target.valueAsNumber || 0)} />
            </label>
            <button type="submit" disabled={busy || !!issued}>{usable ? t("Émettre le remplaçant", "Issue the replacement") : t("Émettre un identifiant", "Issue a credential")}</button>
            {usable > 0 && <p className="muted small">{t("L'identifiant actuel reste valable jusqu'à sa révocation : reconfigurez la passerelle, puis révoquez-le.", "The current credential stays valid until revoked: reconfigure the gateway, then revoke it.")}</p>}
          </form>
        )}
      </DataState>
    </section>
  );
}
