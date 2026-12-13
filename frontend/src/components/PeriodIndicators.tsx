import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { read, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { can } from "../lib/permissions";
import { useSites } from "../site/SiteContext";

const PERIODS = [7, 30, 90];
// Calculs plus lourds que les comptages instantanés : jamais relancés automatiquement.
const STALE = 5 * 60_000;

/** `value` absent : donnée inconnue, `detail` dit pourquoi. Jamais remplacée par zéro. */
interface Figure { value?: string; detail: string }
interface Tile { label: string; to: string; query: { isPending: boolean; isError: boolean }; figure: () => Figure }

const number = (value: number | string, digits = 1) =>
  Number(value).toLocaleString("fr-FR", { maximumFractionDigits: digits });

export function costFigure(sites: Schemas["SiteCost"][]): Figure {
  const currencies = new Set(sites.flatMap((s) => (s.currency ? [s.currency] : [])));
  const unvalued = sites.some((s) => s.total_status === "INSUFFICIENT");
  if (currencies.size > 1) return { detail: "Plusieurs devises, sans conversion" };
  const [currency] = currencies;
  if (!currency) return { detail: unvalued ? "Dépenses constatées mais non valorisées" : "Aucune dépense enregistrée" };
  const total = sites.reduce((sum, s) => sum + (s.currency ? Number(s.total) : 0), 0);
  const partial = unvalued || sites.some((s) => s.total_status === "PARTIAL");
  const estimated = sites.some((s) => s.total_status === "ESTIMATED");
  return {
    value: `${number(total, 0)} ${currency}`,
    detail: partial ? "Minimum : certaines dépenses ne sont pas valorisées" : estimated ? "Carburant et pneus estimés" : "Dépenses enregistrées",
  };
}

export function cycleFigure(rows: Schemas["IndicatorRow"][]): Figure {
  const timed = rows.filter((r) => r.avg_cycle_seconds != null);
  const rotations = timed.reduce((sum, r) => sum + r.rotations_completed, 0);
  if (!rotations) return { detail: "Aucune rotation terminée" };
  const seconds = timed.reduce((sum, r) => sum + r.avg_cycle_seconds! * r.rotations_completed, 0);
  return { value: `${number(seconds / rotations / 60, 0)} min`, detail: `Moyenne de ${number(rotations)} rotation(s) terminée(s)` };
}

/** Indicateurs sur une période : mêmes calculs que les écrans détaillés (docs/INDICATORS.md), selon les droits. */
export function PeriodIndicators() {
  const me = useMe();
  const { siteId } = useSites();
  const [days, setDays] = useState(30);
  const key = (name: string) => ["period-indicators", name, me.workspace_code, me.user_account_id, siteId, days];
  const range = () => {
    const to = new Date();
    return { from: new Date(to.getTime() - days * 86_400_000).toISOString(), to: to.toISOString() };
  };
  const options = { staleTime: STALE, retry: false } as const;
  const allowed = {
    reliability: can(me.grants, "maintenance.reliability.read", siteId),
    dispatch: can(me.grants, "dispatch.indicators.read", siteId),
    fuel: can(me.grants, "fuel.stock.read", siteId),
    costs: can(me.grants, "cost.vehicle.read", siteId),
    quality: can(me.grants, "supervision.quality.read", siteId),
  };
  const reliability = useQuery({
    ...options, queryKey: key("reliability"), enabled: allowed.reliability,
    queryFn: () => read("/maintenance/reliability", { query: { site_id: siteId, ...range() } }),
  });
  const dispatch = useQuery({
    ...options, queryKey: key("dispatch"), enabled: allowed.dispatch,
    queryFn: () => {
      const { from, to } = range();
      return read("/dispatch-indicators", { query: { site_id: siteId, period_start: from, period_end: to } });
    },
  });
  const fuel = useQuery({
    ...options, queryKey: key("fuel"), enabled: allowed.fuel,
    queryFn: () => read("/fuel/dashboard", { query: { site_id: siteId, ...range() } }),
  });
  const costs = useQuery({
    ...options, queryKey: key("costs"), enabled: allowed.costs,
    queryFn: () => read("/costs/vehicles", { query: { site_id: siteId, ...range() } }),
  });
  const quality = useQuery({
    ...options, queryKey: key("quality"), enabled: allowed.quality,
    queryFn: () => read("/data-quality/report", { query: { site_id: siteId, period_days: days } }),
  });

  const totals = reliability.data?.totals;
  const tiles: Tile[] = [];
  if (allowed.reliability) {
    const base = { to: "/atelier/fiabilite", query: reliability };
    tiles.push(
      {
        ...base, label: "Disponibilité technique",
        figure: () => totals?.availability_percent == null
          ? { detail: "Aucun engin en service sur la période" }
          : { value: `${number(totals.availability_percent)} %`, detail: `Selon les ordres de travail, ${totals.vehicles} engin(s)` },
      },
      {
        ...base, label: "Temps moyen entre pannes",
        figure: () => totals?.mtbf_hours == null
          ? { detail: "Aucune panne signalée" }
          : { value: `${number(totals.mtbf_hours, 0)} h`, detail: `${totals.failures} panne(s) signalée(s)` },
      },
      {
        ...base, label: "Délai de remise en service",
        figure: () => totals?.mttr_hours == null
          ? { detail: "Aucune panne clôturée" }
          : { value: `${number(totals.mttr_hours)} h`, detail: "Du signalement à la clôture" },
      },
      {
        ...base, label: "Utilisation des engins",
        figure: () => totals?.utilization_percent == null
          ? { detail: "Relevés d'horamètre insuffisants" }
          : { value: `${number(totals.utilization_percent)} %`, detail: `Horamètre relevé sur ${totals.metered_vehicles} engin(s) sur ${totals.vehicles}` },
      },
    );
    // Le serveur ne livre le tonnage qu'aux comptes autorisés à lire les indicateurs dispatch.
    if (reliability.data?.tonnage_visible) {
      tiles.push({
        ...base, label: "Productivité",
        figure: () => totals?.tonnes_per_operating_hour == null
          ? { detail: "Pesées ou relevés d'horamètre insuffisants" }
          : { value: `${number(totals.tonnes_per_operating_hour)} t/h`, detail: `${number(totals.measured_tonnes ?? 0)} t pesées, par heure moteur` },
      });
    }
  }
  if (allowed.dispatch) tiles.push({ label: "Temps de rotation", to: "/indicateurs", query: dispatch, figure: () => cycleFigure(dispatch.data?.rows ?? []) });
  if (allowed.fuel) {
    tiles.push({
      label: "Carburant distribué", to: "/carburant", query: fuel,
      figure: () => Number(fuel.data?.distributed_liters ?? 0) === 0
        ? { detail: "Aucune sortie de cuve enregistrée" }
        : { value: `${number(fuel.data!.distributed_liters, 0)} L`, detail: "Sorties de cuve approuvées" },
    });
  }
  if (allowed.costs) tiles.push({ label: "Coût d'exploitation", to: "/couts", query: costs, figure: () => costFigure(costs.data?.sites ?? []) });
  if (allowed.quality) {
    tiles.push({
      label: "Données à vérifier", to: "/qualite-donnees", query: quality,
      figure: () => {
        const run = (quality.data?.checks ?? []).filter((c) => c.status !== "NO_DATA");
        if (run.length === 0) return { detail: "Rien à contrôler" };
        const review = run.filter((c) => c.status === "TO_REVIEW").length;
        return { value: `${review} / ${run.length}`, detail: "Contrôles de qualité avec un constat" };
      },
    });
  }
  if (tiles.length === 0) return null;

  return (
    <section className="card" aria-label="Indicateurs sur la période">
      <div className="page-head">
        <div>
          <h2>Indicateurs sur la période</h2>
          <p className="muted small">Mêmes calculs que les écrans détaillés. Un tiret signale une donnée absente, pas un zéro.</p>
        </div>
        <label>
          Période
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {PERIODS.map((d) => <option key={d} value={d}>{d} derniers jours</option>)}
          </select>
        </label>
      </div>
      <div className="dashboard-metrics">
        {tiles.map(({ label, to, query, figure }) => {
          const shown: Figure = query.isPending ? { detail: "Chargement…" } : query.isError ? { detail: "Indisponible : lecture en échec" } : figure();
          return (
            <Link className="metric-card" key={label} to={to}>
              <div><span>{label}</span><strong>{shown.value ?? "—"}</strong><small>{shown.detail}</small></div>
            </Link>
          );
        })}
      </div>
    </section>
  );
}
