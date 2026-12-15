import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { ApiError, binaryRequest, call, read, type Schemas } from "../api/client";
import { Badge, DataState, ErrorMessage, Pager } from "../components/common";
import { stamp } from "../lib/csv";
import {
  CHECK, DIRECTION_TEXT, OUTCOME_TEXT, changeText, formatCount, historyStateText, sideText, stateTone,
  type QualityCheck,
} from "../lib/dataQuality";
import { can } from "../lib/permissions";
import { formatDateTime } from "../lib/time";

type Code = QualityCheck["code"];
type Grant = Schemas["GrantOut"];
const PAGE_SIZE = 20;
const CODES = Object.keys(CHECK) as Code[];

/** Exécution sur la société entière : seulement avec une attribution de portée société. */
function canRunHere(grants: readonly Grant[], siteId: string | null): boolean {
  if (!can(grants, "supervision.quality.run", siteId)) return false;
  return siteId !== null || can(grants.filter((g) => g.scope_type !== "SITE"), "supervision.quality.run");
}

function query(siteId: string | null, extra: Record<string, unknown> = {}): string {
  const params = new URLSearchParams();
  if (siteId) params.set("site_id", siteId);
  for (const [key, value] of Object.entries(extra)) if (value) params.set(key, String(value));
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

function ExportButton({ siteId, check }: { siteId: string | null; check: Code | "" }) {
  const [state, setState] = useState<{ busy: boolean; error: unknown; truncated: boolean }>({ busy: false, error: null, truncated: false });
  async function download() {
    setState({ busy: true, error: null, truncated: false });
    try {
      const response = await binaryRequest(`/data-quality/history/export${query(siteId, { check_code: check })}`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `qualite-donnees-historique-${stamp()}.csv`;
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
      <button type="button" disabled={state.busy} onClick={() => void download()}>Exporter l'historique (CSV)</button>
      {state.truncated && <p className="muted small" role="status">Export limité aux 5 000 lignes les plus récentes : choisissez un contrôle pour réduire le volume.</p>}
      {state.error !== null && <ErrorMessage error={state.error} />}
    </>
  );
}

/**
 * Historique de la qualité (FINAL99 P7, lots 08-09) : mesures figées, comparaison de deux périodes, sens de
 * l'évolution. Aucun score ; « données insuffisantes » n'est jamais présenté comme conforme.
 */
export function DataQualityHistory({
  grants, siteId, days, timezone, siteCode,
}: {
  grants: readonly Grant[];
  siteId: string | null;
  days: number;
  timezone: string;
  siteCode: (id: string) => string;
}) {
  const queryClient = useQueryClient();
  const [check, setCheck] = useState<Code | "">("");
  const [page, setPage] = useState(1);
  // Une même mesure réessayée après une coupure garde sa clé : le serveur ne l'enregistre qu'une fois.
  const pendingKey = useRef<string | null>(null);
  const allowRun = canRunHere(grants, siteId);
  const allowExport = can(grants, "supervision.quality.export", siteId);

  const history = useQuery({
    queryKey: ["data-quality-history", siteId, check, page],
    queryFn: () => read("/data-quality/history", { query: { site_id: siteId, check_code: check || null, page, page_size: PAGE_SIZE } }),
  });
  const compare = useQuery({
    queryKey: ["data-quality-compare", siteId],
    queryFn: () => read("/data-quality/history/compare", { query: { site_id: siteId } }),
  });
  const trend = useQuery({
    queryKey: ["data-quality-trend", siteId],
    queryFn: () => read("/data-quality/history/trend", { query: { site_id: siteId } }),
  });
  const run = useMutation({
    mutationFn: () => {
      pendingKey.current ??= crypto.randomUUID();
      return call("post", "/data-quality/runs", {
        body: { site_id: siteId, period_days: days },
        idempotencyKey: pendingKey.current,
      });
    },
    onSuccess: () => {
      pendingKey.current = null;
      void queryClient.invalidateQueries({ queryKey: ["data-quality-history"] });
      void queryClient.invalidateQueries({ queryKey: ["data-quality-compare"] });
      void queryClient.invalidateQueries({ queryKey: ["data-quality-trend"] });
    },
    onError: (error) => {
      if (!(error instanceof ApiError) || error.status !== 0) pendingKey.current = null;
    },
  });

  const directions = new Map((trend.data?.items ?? []).map((item) => [item.code, item]));
  const perimeter = siteId ? `site ${siteCode(siteId)}` : "société entière";
  const done = run.data?.data;
  return (
    <section className="card" aria-label="Historique">
      <h2>Historique</h2>
      <p className="muted small">
        Une mesure enregistre les totaux de chaque contrôle à cet instant, sans exemple. Elle n'est jamais recalculée :
        une donnée arrivée plus tard n'apparaît que dans les mesures suivantes.
      </p>
      <div className="filters">
        {allowRun && (
          <button type="button" disabled={run.isPending} onClick={() => run.mutate()}>
            Enregistrer une mesure ({perimeter}, {days} jours)
          </button>
        )}
        {allowExport && <ExportButton siteId={siteId} check={check} />}
      </div>
      {done && (
        <p role="status">
          Mesure enregistrée le {formatDateTime(done.period_end, timezone)} : {OUTCOME_TEXT[done.outcome]}.
        </p>
      )}
      {run.error !== null && <ErrorMessage error={run.error} />}

      <h3>Comparaison ({perimeter})</h3>
      <DataState loading={compare.isLoading || trend.isLoading} error={compare.error ?? trend.error} empty={false}>
        {compare.data && (
          <table>
            <caption className="muted small">
              Dernier résultat de chaque période : {formatDateTime(compare.data.a.start, timezone)} – {formatDateTime(compare.data.a.end, timezone)},
              puis jusqu'au {formatDateTime(compare.data.b.end, timezone)}. Le sens porte sur les 90 derniers jours ; il ne dit pas si la situation est bonne.
            </caption>
            <thead>
              <tr>
                <th scope="col">Contrôle</th>
                <th scope="col">Période précédente</th>
                <th scope="col">Période récente</th>
                <th scope="col">Écart d'anomalies</th>
                <th scope="col">Sens</th>
              </tr>
            </thead>
            <tbody>
              {compare.data.items.map((item) => {
                const way = directions.get(item.code);
                return (
                  <tr key={item.code}>
                    <th scope="row">{CHECK[item.code].title}</th>
                    <td>{item.masked ? "Non autorisé" : sideText(item.a.last)}</td>
                    <td>{item.masked ? "Non autorisé" : sideText(item.b.last)}</td>
                    <td>{changeText(item.anomalies_change)}</td>
                    <td>{way ? `${DIRECTION_TEXT[way.direction]} (${formatCount(way.measured_points)} ${way.measured_points < 2 ? "mesure" : "mesures"})` : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </DataState>

      <h3>Mesures enregistrées</h3>
      <label>
        Contrôle
        <select value={check} onChange={(e) => { setCheck(e.target.value as Code | ""); setPage(1); }}>
          <option value="">Tous les contrôles</option>
          {CODES.map((code) => <option key={code} value={code}>{CHECK[code].title}</option>)}
        </select>
      </label>
      <DataState loading={history.isLoading} error={history.error} empty={(history.data?.items.length ?? 0) === 0} emptyText="Aucune mesure enregistrée sur ce périmètre.">
        {history.data && (
          <>
            <table>
              <thead>
                <tr>
                  <th scope="col">Date</th>
                  <th scope="col">Périmètre</th>
                  <th scope="col">Contrôle</th>
                  <th scope="col">Résultat</th>
                  <th scope="col">Examinées</th>
                  <th scope="col">Anomalies</th>
                </tr>
              </thead>
              <tbody>
                {history.data.items.map((row) => (
                  <tr key={`${row.run_id}-${row.code}`}>
                    <td>{formatDateTime(row.executed_at, timezone)}</td>
                    <td>{row.site_id ? siteCode(row.site_id) : "Société entière"}</td>
                    <td>{CHECK[row.code].title}</td>
                    <td><Badge tone={row.masked ? "neutral" : stateTone(row.state)}>{historyStateText(row)}</Badge></td>
                    <td>{row.examined === null ? "—" : formatCount(row.examined)}</td>
                    <td>{row.anomalies === null ? "—" : formatCount(row.anomalies)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Pager page={page} pageSize={PAGE_SIZE} total={history.data.total} onPage={setPage} />
          </>
        )}
      </DataState>
    </section>
  );
}
