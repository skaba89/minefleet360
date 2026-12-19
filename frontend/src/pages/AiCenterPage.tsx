import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { read, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, Badge, DataState } from "../components/common";
import { can } from "../lib/permissions";
import { formatDateTime } from "../lib/time";

type Status = Schemas["AiFeature"]["status"];

export const STATUS_LABEL: Record<Status, { tone: "ok" | "warn" | "bad" | "neutral"; text: string }> = {
  ACTIVE: { tone: "ok", text: "Active" },
  DISABLED: { tone: "neutral", text: "Désactivée" },
  BUSY: { tone: "warn", text: "Occupée" },
  UNAVAILABLE: { tone: "bad", text: "Indisponible" },
  BLOCKED: { tone: "bad", text: "Bloquée" },
  NOT_QUALIFIED: { tone: "warn", text: "Non qualifiée" },
};

const OUTCOME: Record<NonNullable<Schemas["AiGatewayStatus"]["last_outcome"]>, string> = {
  OK: "réussi",
  BUSY: "saturation ou quota (429)",
  REFUSED: "refusé par la passerelle",
  UNAVAILABLE: "passerelle injoignable ou en erreur",
  INVALID_RESPONSE: "réponse invalide",
};

function StatusBadge({ status }: { status: Status }) {
  return <Badge tone={STATUS_LABEL[status].tone}>{STATUS_LABEL[status].text}</Badge>;
}

const yesNo = (value: boolean) => (value ? "oui" : "non");

/**
 * Centre de pilotage IA (FINAL99 P12-08, documentation de la passerelle IA) : état réel de la passerelle dans le processus de l'API
 * qui répond, en lecture seule. Rien n'est activé d'ici ; un service n'est jamais montré actif sans échange réussi.
 */
export function AiCenterPage() {
  const me = useMe();
  const allowed = can(me.grants, "supervision.ai.read");
  const result = useQuery({
    queryKey: ["ai-status", me.workspace_code, me.user_account_id],
    queryFn: () => read("/ai/status"),
    enabled: allowed,
    retry: false,
  });
  if (!allowed) return <AccessDenied />;
  const data = result.data;
  return (
    <section>
      <div className="page-head">
        <div>
          <h1>Pilotage IA</h1>
          <p className="muted small">
            État réel de la passerelle IA et des fonctionnalités qui l'utilisent, en lecture seule : rien n'est activé
            ni réglé depuis cet écran. <Link to="/copilote">Copilote</Link>
          </p>
        </div>
        <button type="button" onClick={() => void result.refetch()} disabled={result.isFetching}>Relire l'état</button>
      </div>
      <DataState loading={result.isLoading} error={result.error} empty={!data} emptyText="État indisponible.">
        {data && (
          <>
            <section aria-labelledby="ai-gateway" className="card" data-gateway-status={data.gateway.status}>
              <h2 id="ai-gateway">Passerelle IA <StatusBadge status={data.gateway.status} /></h2>
              <p>{data.gateway.reason}</p>
              <dl className="small">
                <dt>Activée sur le serveur</dt><dd>{yesNo(data.gateway.enabled)}</dd>
                <dt>Adresse et clé renseignées</dt><dd>{yesNo(data.gateway.configured)}</dd>
                <dt>Coupe-circuit</dt>
                <dd>{data.gateway.breaker_open ? `ouvert (encore ${data.gateway.breaker_open_remaining_s} s)` : "fermé"}</dd>
                <dt>Pause demandée par la passerelle</dt>
                <dd>{data.gateway.paused_reason ? `${data.gateway.paused_reason === "BUSY" ? "saturation" : "indisponibilité"}, encore ${data.gateway.paused_remaining_s} s` : "aucune"}</dd>
                <dt>Appel en cours</dt><dd>{yesNo(data.gateway.call_in_progress)}</dd>
                <dt>Dernier échange de ce processus</dt>
                <dd>{data.gateway.last_outcome ? OUTCOME[data.gateway.last_outcome] : "aucun depuis le démarrage"}</dd>
                <dt>Qualification</dt>
                <dd>{data.gateway.qualified ? "consignée" : "non consignée (qualification P11-04 à faire)"}</dd>
                <dt>Lu le</dt><dd>{formatDateTime(data.generated_at, me.timezone)}</dd>
              </dl>
            </section>
            <h2>Fonctionnalités IA</h2>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr><th>Fonctionnalité</th><th>Statut</th><th>Raison</th><th>Sans IA</th><th>Droit et route</th><th>Écran</th></tr>
                </thead>
                <tbody>
                  {data.features.map((f) => (
                    <tr key={f.code} data-feature={f.code} data-status={f.status}>
                      <td><strong>{f.title}</strong><br /><span className="muted small">{f.description}</span></td>
                      <td><StatusBadge status={f.status} /></td>
                      <td>{f.reason}</td>
                      <td>{f.fallback}</td>
                      <td>{f.permission}{f.route ? <><br /><span className="muted small">{f.route}</span></> : null}</td>
                      <td>{f.link ? <Link to={f.link}>Ouvrir</Link> : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <h2>Mesures</h2>
            <div className="table-scroll">
              <table>
                <thead><tr><th>Mesure</th><th>Valeur</th><th>Source</th><th>Portée</th></tr></thead>
                <tbody>
                  {data.measures.map((m) => (
                    <tr key={m.code} data-measure={m.code}>
                      <td>{m.title}</td>
                      <td>{m.measured && m.value != null ? <strong>{m.value.toLocaleString("fr-FR")}</strong> : <span className="muted">non mesuré</span>}</td>
                      <td>{m.source}</td>
                      <td>{m.scope}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <h2>Signification des statuts</h2>
            <ul className="small">
              <li><StatusBadge status="ACTIVE" /> passerelle activée et dernier échange de ce processus réussi.</li>
              <li><StatusBadge status="DISABLED" /> passerelle coupée : texte calculé par l'application.</li>
              <li><StatusBadge status="BUSY" /> pause demandée, appel en cours ou saturation.</li>
              <li><StatusBadge status="UNAVAILABLE" /> coupe-circuit ouvert ou dernier appel en échec.</li>
              <li><StatusBadge status="BLOCKED" /> dernier appel refusé (clé, portée) : intervention requise.</li>
              <li><StatusBadge status="NOT_QUALIFIED" /> rien ne prouve que la fonctionnalité marche.</li>
            </ul>
            <h2>Limites</h2>
            <ul className="small">{data.limits.map((l) => <li key={l}>{l}</li>)}</ul>
          </>
        )}
      </DataState>
    </section>
  );
}
