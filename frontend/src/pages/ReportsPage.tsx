import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { binaryRequest, read, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, DataState, ErrorMessage } from "../components/common";
import { stamp } from "../lib/csv";
import { can } from "../lib/permissions";
import { formatDateTime } from "../lib/time";
import { useSites } from "../site/SiteContext";

type Figure = Schemas["ReportFigure"];
type ReportCode = NonNullable<Schemas["ReportOut"]["report"]>;

const PERIODS = [7, 30, 90];

const PERIOD_TEXT: Record<Figure["period"], (days: number) => string> = {
  PERIOD: (days) => `Période de ${days} jours`,
  ROLLING: (days) => `${days} derniers jours jusqu'à la lecture`,
  INSTANT: () => "État présent",
  NONE: () => "Aucune valeur calculée",
  LAST_24H: () => "24 dernières heures",
};

/** Valeur affichée : jamais un zéro inventé, jamais un chiffre sans méthode validée (même règle que les cockpits). */
export function figureValue(figure: Figure): string {
  if (figure.status === "METHOD_NOT_VALIDATED") return "Méthode non validée";
  if (figure.value == null) return "—";
  const text = Number(figure.value).toLocaleString("fr-FR", { maximumFractionDigits: figure.digits });
  const prefix = figure.status === "PARTIAL" ? "≥ " : "";
  return `${prefix}${text}${figure.unit ? ` ${figure.unit}` : ""}`;
}

function query(report: ReportCode | undefined, siteId: string | null, days: number): string {
  const params = new URLSearchParams();
  if (report) params.set("report", report);
  if (siteId) params.set("site_id", siteId);
  params.set("period_days", String(days));
  return params.toString();
}

function ExportCsv({ report, siteId, days }: { report: ReportCode | undefined; siteId: string | null; days: number }) {
  const [state, setState] = useState<{ busy: boolean; error: unknown }>({ busy: false, error: null });
  async function download() {
    setState({ busy: true, error: null });
    try {
      const response = await binaryRequest(`/reports/export?${query(report, siteId, days)}`);
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `rapport-${(report ?? "rapport").toLowerCase()}-${stamp()}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setState({ busy: false, error: null });
    } catch (error) {
      setState({ busy: false, error });
    }
  }
  return (
    <>
      <button type="button" disabled={state.busy} onClick={() => void download()}>Exporter (CSV)</button>
      {state.error !== null && <ErrorMessage error={state.error} />}
    </>
  );
}

/**
 * Rapports périodiques (FINAL99 P9-21, docs/REPORTS.md). Le serveur choisit les rapports et les sections selon les
 * rôles et les sites du compte ; chaque chiffre est celui de l'écran d'origine. Version imprimable : impression du
 * navigateur (« Enregistrer en PDF »), sans bibliothèque ajoutée.
 */
export function ReportsPage() {
  const me = useMe();
  const { siteId } = useSites();
  const [report, setReport] = useState<ReportCode | undefined>(undefined);
  const [days, setDays] = useState(30);
  const allowed = can(me.grants, "supervision.report.read");
  const exportable = can(me.grants, "supervision.report.export");
  const result = useQuery({
    queryKey: ["reports", me.workspace_code, me.user_account_id, report, siteId, days],
    queryFn: () => read("/reports", { query: { report, site_id: siteId, period_days: days } }),
    enabled: allowed,
    staleTime: 5 * 60_000,
    retry: false,
  });
  if (!allowed) return <AccessDenied />;
  const data = result.data;
  return (
    <section className="report">
      <div className="page-head">
        <div>
          <h1>Rapports périodiques</h1>
          <p className="muted small">
            Chiffres lus dans les écrans d'origine, avec les mêmes calculs et vos seuls droits. <Link to="/cockpits">Cockpits</Link>
          </p>
        </div>
      </div>
      {/* Barre masquée à l'impression (règle @media print existante de styles.css). */}
      <div className="toolbar">
        {data && data.available.length > 1 && (
          <label>
            Rapport
            <select value={data.report ?? ""} onChange={(e) => setReport(e.target.value as ReportCode)}>
              {data.available.map((r) => <option key={r.code} value={r.code}>{r.title}</option>)}
            </select>
          </label>
        )}
        <label>
          Période
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {PERIODS.map((d) => <option key={d} value={d}>{d} derniers jours</option>)}
          </select>
        </label>
        {data?.report && (
          <>
            {exportable && <ExportCsv report={data.report} siteId={siteId} days={days} />}
            <button type="button" onClick={() => window.print()}>Imprimer / PDF</button>
          </>
        )}
      </div>
      <DataState loading={result.isLoading} error={result.error} empty={!data || data.report == null} emptyText="Aucun rapport pour vos rôles.">
        {data && (
          <>
            <h2>Rapport {data.title}</h2>
            <dl className="small">
              <dt>Période</dt>
              <dd>du {formatDateTime(data.period_start, me.timezone)} au {formatDateTime(data.period_end, me.timezone)} ({data.period_days} jours)</dd>
              <dt>Sites</dt>
              <dd>{data.sites.map((s) => `${s.name} (${s.code})`).join(", ") || "Aucun site"}</dd>
              <dt>Généré le</dt>
              <dd>{formatDateTime(data.generated_at, me.timezone)}</dd>
            </dl>
            <p className="small"><strong>{data.computed_by}</strong></p>
            {data.hidden_sections.length > 0 && (
              <p role="status" className="muted small">
                Sections non autorisées avec vos droits sur ce périmètre : {data.hidden_sections.join(", ")}.
              </p>
            )}
            {data.hidden_items > 0 && (
              <p role="status" className="muted small">{data.hidden_items} élément(s) masqué(s) : vos droits ne couvrent pas leur module.</p>
            )}
            {data.sections.map((section) => (
              <section key={section.code} data-section={section.code}>
                <h3>{section.title}</h3>
                {section.figures.length > 0 && (
                  <div className="table-scroll">
                    <table>
                      <thead>
                        <tr><th>Indicateur</th><th>Valeur</th><th>Détail</th><th>Période</th><th>Définition</th></tr>
                      </thead>
                      <tbody>
                        {section.figures.map((figure) => (
                          <tr key={figure.code} data-figure={figure.code}>
                            <td>{figure.title}</td>
                            <td><strong>{figureValue(figure)}</strong></td>
                            <td>{figure.detail}</td>
                            <td>{PERIOD_TEXT[figure.period](data.period_days)}</td>
                            <td>{figure.definition}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {section.tables.map((table) => (
                  <div key={table.code} data-table={table.code}>
                    <h4>{table.title}</h4>
                    <p className="muted small">{table.definition} {PERIOD_TEXT[table.period](data.period_days)}.</p>
                    {table.rows.length === 0 ? (
                      <p className="empty-state">Aucune ligne sur ce périmètre.</p>
                    ) : (
                      <div className="table-scroll">
                        <table>
                          <thead><tr>{table.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                          <tbody>
                            {table.rows.map((row, i) => (
                              <tr key={i}>{row.map((cell, j) => <td key={j}>{cell ?? "—"}</td>)}</tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                    {table.truncated && <p className="muted small">Tableau limité aux premières lignes : écran d'origine pour la suite.</p>}
                    {table.limits.length > 0 && <ul className="small muted">{table.limits.map((l) => <li key={l}>{l}</li>)}</ul>}
                  </div>
                ))}
                <p className="small muted">Sources : {section.sources.join(" ; ")}</p>
                {section.limits.length > 0 && <ul className="small muted">{section.limits.map((l) => <li key={l}>{l}</li>)}</ul>}
              </section>
            ))}
            <h3>Limites</h3>
            <ul className="small">{data.limits.map((l) => <li key={l}>{l}</li>)}</ul>
          </>
        )}
      </DataState>
    </section>
  );
}
