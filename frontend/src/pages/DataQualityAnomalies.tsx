import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { binaryRequest, call, read, type Schemas } from "../api/client";
import { Badge, DataState, ErrorMessage, Pager } from "../components/common";
import { stamp } from "../lib/csv";
import {
  ANOMALY_EVENT, ANOMALY_STATUS, CHECK, anomalyTone, formatCount, parameterText,
  type AnomalyStatus, type QualityAnomaly, type QualityCheck,
} from "../lib/dataQuality";
import { can } from "../lib/permissions";
import { formatDateTime } from "../lib/time";

type Code = QualityCheck["code"];
type Grant = Schemas["GrantOut"];
const PAGE_SIZE = 20;
const CODES = Object.keys(CHECK) as Code[];
const STATUSES = Object.keys(ANOMALY_STATUS) as AnomalyStatus[];

function ExportAnomalies({ siteId, check, status }: { siteId: string | null; check: Code | ""; status: AnomalyStatus | "" }) {
  const [state, setState] = useState<{ busy: boolean; error: unknown; truncated: boolean }>({ busy: false, error: null, truncated: false });
  async function download() {
    setState({ busy: true, error: null, truncated: false });
    try {
      const params = new URLSearchParams();
      if (siteId) params.set("site_id", siteId);
      if (check) params.set("check_code", check);
      if (status) params.set("status", status);
      const qs = params.toString();
      const response = await binaryRequest(`/data-quality/anomalies/export${qs ? `?${qs}` : ""}`);
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `qualite-donnees-anomalies-${stamp()}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setState({ busy: false, error: null, truncated: response.headers.get("X-Export-Truncated") === "true" });
    } catch (error) {
      setState({ busy: false, error, truncated: false });
    }
  }
  return (
    <>
      <button type="button" disabled={state.busy} onClick={() => void download()}>Exporter les anomalies (CSV)</button>
      {state.truncated && <p className="muted small" role="status">Export limité aux 5 000 anomalies les plus récentes.</p>}
      {state.error !== null && <ErrorMessage error={state.error} />}
    </>
  );
}

/** Détail, lignage et cycle d'une anomalie ; actions réservées au droit de traitement. */
function AnomalyDetail({ anomaly, manage, timezone, onChanged }: {
  anomaly: QualityAnomaly;
  manage: boolean;
  timezone: string;
  onChanged: () => void;
}) {
  const id = anomaly.anomaly_id;
  const [comment, setComment] = useState("");
  const [assignee, setAssignee] = useState("");
  const detail = useQuery({
    queryKey: ["data-quality-anomaly", id],
    queryFn: () => read("/data-quality/anomalies/{data_quality_anomaly_id}", { path: { data_quality_anomaly_id: id } }),
  });
  const closed = anomaly.status === "RESOLVED" || anomaly.status === "IGNORED";
  const people = useQuery({
    queryKey: ["data-quality-anomaly-assignees", id],
    queryFn: () => read("/data-quality/anomalies/{data_quality_anomaly_id}/assignees", { path: { data_quality_anomaly_id: id } }),
    enabled: manage && !closed,
  });
  const version = detail.data?.version ?? anomaly.version;
  const act = useMutation({
    mutationFn: (action: "START" | "RESOLVE" | "IGNORE") =>
      call("post", "/data-quality/anomalies/{data_quality_anomaly_id}/transitions", {
        path: { data_quality_anomaly_id: id },
        body: { action, version, comment: comment.trim() || null },
      }),
    onSuccess: () => { setComment(""); onChanged(); void detail.refetch(); },
  });
  const assign = useMutation({
    mutationFn: () =>
      call("post", "/data-quality/anomalies/{data_quality_anomaly_id}/assignments", {
        path: { data_quality_anomaly_id: id },
        body: { assignee_user_id: assignee, version },
      }),
    onSuccess: () => { setAssignee(""); onChanged(); void detail.refetch(); },
  });
  const data = detail.data;
  const status = data?.status ?? anomaly.status;
  return (
    <div className="card" aria-label={`Anomalie ${anomaly.reference}`}>
      <DataState loading={detail.isLoading} error={detail.error} empty={false}>
        {data && (
          <>
            <h4>Lignage</h4>
            <ul>
              <li>Règle : {data.lineage.rule || "règle modifiée depuis la détection (voir la version)"}</li>
              <li>Contrôle {data.lineage.check_code}, version {formatCount(data.lineage.check_version)}, domaine {data.lineage.domain}</li>
              <li>Tables lues : {data.lineage.data_source}</li>
              <li>Période examinée : {formatDateTime(data.lineage.period_start, timezone)} – {formatDateTime(data.lineage.period_end, timezone)}</li>
              {data.lineage.parameters.map((p) => <li key={p.code}>Paramètre {parameterText(p)}</li>)}
            </ul>
            <h4>Historique</h4>
            <ol aria-label="Historique de l'anomalie">
              {data.events.map((event) => (
                <li key={event.seq}>
                  {formatDateTime(event.occurred_at, timezone)} — {ANOMALY_EVENT[event.event_type]} par {event.actor.display_name ?? "compte non affiché"}
                  {event.assignee && event.event_type === "ASSIGNED" ? ` → ${event.assignee.display_name ?? "compte non affiché"}` : ""}
                  {event.comment ? ` : « ${event.comment} »` : ""}
                </li>
              ))}
            </ol>
          </>
        )}
      </DataState>
      {manage && !closed && (
        <div className="filters">
          <label>
            Commentaire (motif obligatoire pour écarter, 10 caractères au moins)
            <textarea value={comment} maxLength={2000} onChange={(e) => setComment(e.target.value)} />
          </label>
          {status === "OPEN" && <button type="button" disabled={act.isPending} onClick={() => act.mutate("START")}>Prendre en charge</button>}
          <button type="button" disabled={act.isPending} onClick={() => act.mutate("RESOLVE")}>Marquer résolue</button>
          <button type="button" disabled={act.isPending || comment.trim().length < 10} onClick={() => act.mutate("IGNORE")}>Écarter avec ce motif</button>
          <label>
            Responsable
            <select value={assignee} onChange={(e) => setAssignee(e.target.value)}>
              <option value="">Choisir une personne</option>
              {(people.data?.items ?? []).map((p) => <option key={p.user_account_id} value={p.user_account_id}>{p.display_name}</option>)}
            </select>
          </label>
          <button type="button" disabled={!assignee || assign.isPending} onClick={() => assign.mutate()}>Affecter</button>
        </div>
      )}
      {act.error !== null && <ErrorMessage error={act.error} />}
      {assign.error !== null && <ErrorMessage error={assign.error} />}
    </div>
  );
}

/**
 * Anomalies suivies (FINAL99 P9-08) : une ligne « à revoir » d'un contrôle devient une anomalie avec son lignage,
 * un responsable et un cycle (ouverte, en cours, résolue, écartée avec motif) en ajout seul.
 */
export function DataQualityAnomalies({ grants, siteId, days, timezone, siteCode }: {
  grants: readonly Grant[];
  siteId: string | null;
  days: number;
  timezone: string;
  siteCode: (id: string) => string;
}) {
  const queryClient = useQueryClient();
  const [check, setCheck] = useState<Code | "">("");
  const [status, setStatus] = useState<AnomalyStatus | "">("");
  const [mine, setMine] = useState(false);
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const manage = can(grants, "supervision.quality.manage", siteId);
  const allowExport = can(grants, "supervision.quality.export", siteId);
  const list = useQuery({
    queryKey: ["data-quality-anomalies", siteId, check, status, mine, page],
    queryFn: () => read("/data-quality/anomalies", {
      query: { site_id: siteId, check_code: check || null, status: status ? [status] : null, mine, page, page_size: PAGE_SIZE },
    }),
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["data-quality-anomalies"] });
  const scan = useMutation({
    mutationFn: () => call("post", "/data-quality/anomalies/scan", { body: { site_id: siteId!, period_days: days } }),
    onSuccess: refresh,
  });
  const opened = scan.data?.data.items.reduce((sum, item) => sum + item.opened, 0);
  return (
    <section className="card" aria-label="Anomalies suivies">
      <h2>Anomalies suivies</h2>
      <p className="muted small">
        Ouvrir les anomalies d'un site transforme chaque ligne à revoir en anomalie à traiter, avec la règle et les
        paramètres qui l'ont signalée. Une donnée écartée n'est pas signalée de nouveau ; si une donnée résolue reste
        en défaut, une nouvelle anomalie est ouverte. La correction se fait toujours dans le module concerné.
      </p>
      <div className="filters">
        {manage && (siteId ? (
          <button type="button" disabled={scan.isPending} onClick={() => scan.mutate()}>
            Ouvrir les anomalies du site {siteCode(siteId)} ({days} jours)
          </button>
        ) : <p className="muted small">Choisissez un site pour ouvrir ses anomalies.</p>)}
        {allowExport && <ExportAnomalies siteId={siteId} check={check} status={status} />}
      </div>
      {opened !== undefined && (
        <p role="status">
          {formatCount(opened)} {opened < 2 ? "anomalie ouverte" : "anomalies ouvertes"}.
          {scan.data?.data.items.some((i) => i.truncated) ? " Limite par contrôle atteinte : relancez pour continuer." : ""}
        </p>
      )}
      {scan.error !== null && <ErrorMessage error={scan.error} />}
      <div className="filters">
        <label>
          Contrôle
          <select value={check} onChange={(e) => { setCheck(e.target.value as Code | ""); setPage(1); }}>
            <option value="">Tous les contrôles</option>
            {CODES.map((code) => <option key={code} value={code}>{CHECK[code].title}</option>)}
          </select>
        </label>
        <label>
          État
          <select value={status} onChange={(e) => { setStatus(e.target.value as AnomalyStatus | ""); setPage(1); }}>
            <option value="">Tous les états</option>
            {STATUSES.map((value) => <option key={value} value={value}>{ANOMALY_STATUS[value]}</option>)}
          </select>
        </label>
        <label>
          <input type="checkbox" checked={mine} onChange={(e) => { setMine(e.target.checked); setPage(1); }} /> Qui me sont affectées
        </label>
      </div>
      <DataState loading={list.isLoading} error={list.error} empty={(list.data?.items.length ?? 0) === 0} emptyText="Aucune anomalie suivie sur ce périmètre.">
        {list.data && (
          <>
            <table>
              <thead>
                <tr>
                  <th scope="col">Donnée</th>
                  <th scope="col">Contrôle</th>
                  <th scope="col">Site</th>
                  <th scope="col">État</th>
                  <th scope="col">Responsable</th>
                  <th scope="col">Détectée</th>
                  <th scope="col"><span className="sr-only">Détail</span></th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((item) => {
                  const to = CHECK[item.lineage.check_code].to(item.entity_id);
                  return (
                    <tr key={item.anomaly_id}>
                      <td>{to ? <Link to={to}>{item.reference}</Link> : item.reference}</td>
                      <td>{CHECK[item.lineage.check_code].title}</td>
                      <td>{siteCode(item.site_id)}</td>
                      <td><Badge tone={anomalyTone(item.status)}>{ANOMALY_STATUS[item.status]}</Badge></td>
                      <td>{item.assignee ? item.assignee.display_name ?? "Compte non affiché" : "Personne"}</td>
                      <td>{formatDateTime(item.detected_at, timezone)}</td>
                      <td>
                        <button type="button" aria-expanded={open === item.anomaly_id} onClick={() => setOpen(open === item.anomaly_id ? null : item.anomaly_id)}>
                          {open === item.anomaly_id ? "Fermer" : "Détail"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {open && list.data.items.some((i) => i.anomaly_id === open) && (
              <AnomalyDetail
                key={open}
                anomaly={list.data.items.find((i) => i.anomaly_id === open)!}
                manage={manage}
                timezone={timezone}
                onChanged={refresh}
              />
            )}
            <Pager page={page} pageSize={PAGE_SIZE} total={list.data.total} onPage={setPage} />
          </>
        )}
      </DataState>
    </section>
  );
}
