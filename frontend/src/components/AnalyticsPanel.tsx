import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { binaryRequest, read } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { stamp } from "../lib/csv";
import { can, type Permission } from "../lib/permissions";
import { formatDateTime } from "../lib/time";
import { useSites } from "../site/SiteContext";
import { DataState, ErrorMessage, Pager } from "./common";

/**
 * Analyse jour par jour lue dans les data marts (`/analytics/{fait}`, FINAL99 P11-11/P12-12), affichée dans l'écran
 * d'origine du fait : même permission de lecture, mêmes sites. L'export CSV demande la permission `analytics.*.export`
 * et reste journalisé côté serveur. Fermé par défaut : aucune requête tant que l'utilisateur ne l'ouvre pas.
 */
export type AnalyticsFact = "production" | "fuel" | "maintenance" | "availability" | "rotations";

type Format = "text" | "int" | "tonnes" | "liters" | "hours" | "minutes" | "money" | "datetime";
interface Column {
  key: string;
  label: string;
  format: Format;
}

interface FactSpec {
  title: string;
  read: Permission;
  export: Permission;
  columns: Column[];
}

const SITE: Column = { key: "site_code", label: "Site", format: "text" };
const DAY: Column = { key: "day", label: "Jour (heure du site)", format: "text" };
const VEHICLE: Column = { key: "fleet_number", label: "Engin", format: "text" };

export const ANALYTICS_FACTS: Record<AnalyticsFact, FactSpec> = {
  production: {
    title: "Production par jour et par matière",
    read: "dispatch.indicators.read",
    export: "analytics.production.export",
    columns: [
      DAY,
      SITE,
      { key: "material_code", label: "Matière", format: "text" },
      { key: "rotations_completed", label: "Rotations terminées", format: "int" },
      { key: "measured_rotations", label: "Rotations pesées", format: "int" },
      { key: "measured_net_kg", label: "Net pesé (t)", format: "tonnes" },
      { key: "pending_rotations", label: "Pesées en attente", format: "int" },
      { key: "unweighed_rotations", label: "Sans pesée", format: "int" },
      { key: "overload_tickets", label: "Surcharges", format: "int" },
    ],
  },
  rotations: {
    title: "Rotations terminées, une ligne par rotation",
    read: "dispatch.indicators.read",
    export: "analytics.rotations.export",
    columns: [
      DAY,
      SITE,
      VEHICLE,
      { key: "origin_code", label: "Origine", format: "text" },
      { key: "destination_code", label: "Destination", format: "text" },
      { key: "material_code", label: "Matière", format: "text" },
      { key: "loading_seconds", label: "Chargement (min)", format: "minutes" },
      { key: "haul_seconds", label: "Trajet (min)", format: "minutes" },
      { key: "unloading_seconds", label: "Déchargement (min)", format: "minutes" },
      { key: "cycle_seconds", label: "Cycle (min)", format: "minutes" },
      { key: "unloaded_at", label: "Déchargée le", format: "datetime" },
    ],
  },
  fuel: {
    title: "Sorties de carburant par engin et par jour",
    read: "fuel.stock.read",
    export: "analytics.fuel.export",
    columns: [
      DAY,
      SITE,
      VEHICLE,
      { key: "issues_requested", label: "Demandes", format: "int" },
      { key: "approved_issues", label: "Approuvées", format: "int" },
      { key: "approved_liters", label: "Litres approuvés", format: "liters" },
      { key: "pending_issues", label: "En attente", format: "int" },
      { key: "pending_liters", label: "Litres en attente", format: "liters" },
      { key: "rejected_issues", label: "Refusées", format: "int" },
    ],
  },
  maintenance: {
    title: "Ordres de travail clôturés par engin et par jour",
    read: "maintenance.reliability.read",
    export: "analytics.maintenance.export",
    columns: [
      DAY,
      SITE,
      VEHICLE,
      { key: "work_orders_closed", label: "OT clôturés", format: "int" },
      { key: "corrective_closed", label: "Dont correctifs", format: "int" },
      { key: "corrective_repair_seconds", label: "Réparation (h)", format: "hours" },
      { key: "labour_minutes", label: "Main-d'œuvre (min)", format: "int" },
      { key: "parts_cost_known", label: "Pièces valorisées", format: "money" },
      { key: "parts_issues_unvalued", label: "Sorties non valorisées", format: "int" },
    ],
  },
  availability: {
    title: "Disponibilité par engin et par jour",
    read: "maintenance.reliability.read",
    export: "analytics.maintenance.export",
    columns: [
      DAY,
      SITE,
      VEHICLE,
      { key: "service_seconds", label: "En service (h)", format: "hours" },
      { key: "downtime_seconds", label: "Immobilisé (h)", format: "hours" },
      { key: "failures", label: "Pannes", format: "int" },
    ],
  },
};

const PAGE_SIZE = 50;
const NUMBER = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
const PRECISE = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 3 });

type Row = Record<string, unknown>;

/** Valeur affichée ; absente (`null`) → « — », jamais 0 : l'absence de donnée n'est pas une mesure nulle. */
export function formatCell(row: Row, column: Column, timeZone: string): string {
  const raw = row[column.key];
  if (raw === null || raw === undefined || raw === "") return "—";
  const value = typeof raw === "number" ? raw : Number(raw);
  switch (column.format) {
    case "text":
      return String(raw);
    case "datetime":
      return formatDateTime(String(raw), timeZone);
    case "int":
      return Number.isFinite(value) ? NUMBER.format(value) : "—";
    case "tonnes":
      return Number.isFinite(value) ? PRECISE.format(value / 1000) : "—";
    case "liters":
      return Number.isFinite(value) ? PRECISE.format(value) : "—";
    case "hours":
      return Number.isFinite(value) ? NUMBER.format(value / 3600) : "—";
    case "minutes":
      return Number.isFinite(value) ? NUMBER.format(value / 60) : "—";
    case "money": {
      const currency = typeof row.parts_currency === "string" ? row.parts_currency : "";
      return Number.isFinite(value) ? `${PRECISE.format(value)} ${currency}`.trim() : "—";
    }
  }
}

function dayInput(date: Date): string {
  return date.toISOString().slice(0, 10);
}

interface PageData {
  items: Row[];
  total: number;
  limits: string[];
  freshness: { computed_at: string; last_source_at: string | null };
  provenance: { grain: string; day_basis: string };
}

function readFact(fact: AnalyticsFact, params: { from: string; to: string; siteId: string | null; page: number }) {
  const query = { from: params.from, to: params.to, site_id: params.siteId, page: params.page, page_size: PAGE_SIZE };
  // Une route par fait : chemins littéraux pour garder le typage du contrat OpenAPI.
  switch (fact) {
    case "production":
      return read("/analytics/production", { query });
    case "rotations":
      return read("/analytics/rotations", { query });
    case "fuel":
      return read("/analytics/fuel", { query });
    case "maintenance":
      return read("/analytics/maintenance", { query });
    case "availability":
      return read("/analytics/availability", { query });
  }
}

function ExportButton({ fact, from, to, siteId }: { fact: AnalyticsFact; from: string; to: string; siteId: string | null }) {
  const [state, setState] = useState<{ busy: boolean; error: unknown }>({ busy: false, error: null });
  async function download() {
    setState({ busy: true, error: null });
    try {
      const params = new URLSearchParams({ from, to });
      if (siteId) params.set("site_id", siteId);
      const response = await binaryRequest(`/analytics/${fact}/export?${params.toString()}`);
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `analytique-${fact}-${from}-${to}-${stamp()}.csv`;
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
      <button type="button" disabled={state.busy} onClick={() => void download()}>
        Exporter (CSV)
      </button>
      {state.error !== null && <ErrorMessage error={state.error} />}
    </>
  );
}

function OpenPanel({ fact, spec }: { fact: AnalyticsFact; spec: FactSpec }) {
  const me = useMe();
  const { siteId, timezoneOf } = useSites();
  const today = new Date();
  const [from, setFrom] = useState(dayInput(new Date(today.getTime() - 29 * 86_400_000)));
  const [to, setTo] = useState(dayInput(today));
  const [page, setPage] = useState(1);
  const exportable = can(me.grants, spec.export, siteId);
  const valid = from !== "" && to !== "" && from <= to;
  const result = useQuery({
    queryKey: ["analytics", fact, me.workspace_code, me.user_account_id, siteId, from, to, page],
    queryFn: () => readFact(fact, { from, to, siteId, page }) as Promise<PageData>,
    enabled: valid,
    staleTime: 5 * 60_000,
    retry: false,
  });
  const data = result.data;
  return (
    <>
      <div className="toolbar">
        <label>
          Du
          <input type="date" value={from} max={to} onChange={(e) => { setFrom(e.target.value); setPage(1); }} />
        </label>
        <label>
          Au
          <input type="date" value={to} min={from} onChange={(e) => { setTo(e.target.value); setPage(1); }} />
        </label>
        {exportable && valid && <ExportButton fact={fact} from={from} to={to} siteId={siteId} />}
      </div>
      {!valid && <p className="error" role="alert">Période invalide : la date de début doit précéder la date de fin.</p>}
      <DataState loading={result.isLoading} error={result.error} empty={data?.items.length === 0} emptyText="Aucune ligne sur cette période et ce périmètre.">
        {data && (
          <>
            <div className="table-scroll">
              <table data-fact={fact}>
                <thead>
                  <tr>{spec.columns.map((c) => <th key={c.key}>{c.label}</th>)}</tr>
                </thead>
                <tbody>
                  {data.items.map((row, i) => (
                    <tr key={i}>{spec.columns.map((c) => <td key={c.key}>{formatCell(row, c, timezoneOf(typeof row.site_id === "string" ? row.site_id : null))}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={page} pageSize={PAGE_SIZE} total={data.total} onPage={setPage} />
            <p className="muted small">
              Grain : {data.provenance.grain} ; jour : {data.provenance.day_basis}. Calculé le {formatDateTime(data.freshness.computed_at, me.timezone)}
              {data.freshness.last_source_at ? `, dernière donnée source du ${formatDateTime(data.freshness.last_source_at, me.timezone)}` : ", aucune donnée source sur la période"}.
            </p>
            {data.limits.length > 0 && <ul className="small muted">{data.limits.map((l) => <li key={l}>{l}</li>)}</ul>}
          </>
        )}
      </DataState>
    </>
  );
}

export function AnalyticsPanel({ fact }: { fact: AnalyticsFact }) {
  const me = useMe();
  const { siteId } = useSites();
  const [open, setOpen] = useState(false);
  const spec = ANALYTICS_FACTS[fact];
  if (!can(me.grants, spec.read, siteId)) return null;
  return (
    <section aria-label={spec.title}>
      <h2>{spec.title}</h2>
      <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        {open ? "Masquer l'analyse" : "Afficher l'analyse jour par jour"}
      </button>
      {open && <OpenPanel fact={fact} spec={spec} />}
    </section>
  );
}
