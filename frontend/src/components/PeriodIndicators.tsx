import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { read, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { can } from "../lib/permissions";
import { formatDateTime } from "../lib/time";
import { useSites } from "../site/SiteContext";

const PERIODS = [7, 30, 90];
// Calculs plus lourds que les comptages instantanés : jamais relancés automatiquement.
const STALE = 5 * 60_000;

/**
 * `value` absent : donnée inconnue, `detail` dit pourquoi. Jamais remplacée par zéro.
 * `raw` et `unit` : grandeur comparable d'une période à l'autre ; absents quand la comparaison tromperait.
 */
interface Figure { value?: string; detail: string; raw?: number; unit?: string; digits?: number }
interface State { isPending: boolean; isError: boolean }
type Objectives = Schemas["EvaluationOut"];
type IndicatorCode = Schemas["IndicatorEvaluation"]["indicator"];
interface Tile { label: string; to: string; query: State; figure: () => Figure; before?: { query: State; figure: () => Figure }; code?: IndicatorCode }

const number = (value: number | string, digits = 1) =>
  Number(value).toLocaleString("fr-FR", { maximumFractionDigits: digits });

const measure = (value: number | string, unit: string, detail: string, digits = 1): Figure =>
  ({ value: `${number(value, digits)} ${unit}`, detail, raw: Number(value), unit, digits });

const signed = (value: number, digits: number) => {
  const text = number(Math.abs(value), digits);
  return Number(Math.abs(value).toFixed(digits)) === 0 ? text : `${value > 0 ? "+" : "−"}${text}`;
};

/** Écart entre deux périodes de même durée. Un fait, sans jugement : une hausse n'est ni bonne ni mauvaise en soi. */
export function evolution(now: Figure, before: Figure): string {
  if (before.value === undefined) return `Période précédente : ${before.detail.toLowerCase()}`;
  const previous = `avant : ${before.value}`;
  if (now.value === undefined) return `Pas de comparaison (${previous})`;
  if (now.raw === undefined || before.raw === undefined) return `Pas de comparaison, données incomplètes (${previous})`;
  if (now.unit !== before.unit) return `Pas de comparaison, unités différentes (${previous})`;
  const gap = now.raw - before.raw;
  const digits = now.digits ?? 1;
  // Un pourcentage s'écarte en points ; une référence nulle n'a pas d'évolution relative.
  if (now.unit === "%") return `${signed(gap, digits)} point(s) (${previous})`;
  const relative = before.raw > 0 ? `, ${signed((gap / before.raw) * 100, 1)} %` : "";
  return `${signed(gap, digits)} ${now.unit}${relative} (${previous})`;
}

/**
 * Écart à l'objectif du site (docs/OBJECTIFS_SITES.md) : valeur, cible et écart, sans jugement ni couleur. Aucun
 * écart si l'objectif a changé pendant la période, si la donnée manque, si les unités ou devises diffèrent, ou si
 * l'objectif d'un total vaut pour une autre durée que la période affichée.
 */
export function objectiveLine(figure: Figure, evaluation: Objectives["indicators"][number] | undefined, days: number): string | null {
  if (!evaluation) return null;
  if (evaluation.status === "NOT_DEFINED") return "Objectif non défini";
  const target = (v: Schemas["ObjectiveVersion"]) => {
    const wish = v.direction === "DECREASE" ? "baisse souhaitée" : "hausse souhaitée";
    return `${number(v.target_value ?? 0, 3)} ${v.unit}${v.period_days ? ` sur ${v.period_days} jours` : ""} (${wish})`;
  };
  const o = evaluation.objective;
  if (evaluation.status === "CHANGED_DURING_PERIOD" || !o || o.target_value == null || !o.unit) {
    // Pour information seulement : comparer la période entière à un objectif qui ne l'a pas couverte tromperait.
    const last = evaluation.in_force_at_end;
    const known = last && last.action === "DEFINE" ? ` (en vigueur à la fin : ${target(last)})` : "";
    return `Objectif modifié pendant la période : pas d'écart${known}`;
  }
  const goal = `Objectif : ${target(o)}`;
  if (o.period_days && o.period_days !== days) return `${goal} ; pas d'écart sur ${days} jours`;
  if (figure.value === undefined) return `${goal} ; pas d'écart : donnée absente`;
  if (figure.raw === undefined) return `${goal} ; pas d'écart : données incomplètes`;
  if (figure.unit !== o.unit) return `${goal} ; pas d'écart : unités différentes`;
  const digits = figure.digits ?? 1;
  const gap = figure.raw - Number(o.target_value);
  return `${goal} ; écart : ${signed(gap, digits)} ${o.unit === "%" ? "point(s)" : o.unit}`;
}

/** Tuiles qui ont un objectif possible (les autres, comme la qualité des données, n'en ont pas). */
const OBJECTIVE_CODE: Record<string, IndicatorCode> = {
  "Disponibilité technique": "TECHNICAL_AVAILABILITY",
  "Temps moyen entre pannes": "MTBF",
  "Délai de remise en service": "MTTR",
  "Utilisation des engins": "UTILIZATION",
  "Productivité": "PRODUCTIVITY",
  "Temps de rotation": "CYCLE_TIME",
  "Carburant distribué": "FUEL_DISTRIBUTED",
  "Coût d'exploitation": "OPERATING_COST",
};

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
    // Un minimum ne se compare pas : l'écart viendrait peut-être des seules dépenses non valorisées.
    ...(partial ? {} : { raw: total, unit: currency, digits: 0 }),
    detail: partial ? "Minimum : certaines dépenses ne sont pas valorisées" : estimated ? "Carburant et pneus estimés" : "Dépenses enregistrées",
  };
}

export function cycleFigure(rows: Schemas["IndicatorRow"][]): Figure {
  const timed = rows.filter((r) => r.avg_cycle_seconds != null);
  const rotations = timed.reduce((sum, r) => sum + r.rotations_completed, 0);
  if (!rotations) return { detail: "Aucune rotation terminée" };
  const seconds = timed.reduce((sum, r) => sum + r.avg_cycle_seconds! * r.rotations_completed, 0);
  return measure(seconds / rotations / 60, "min", `Moyenne de ${number(rotations)} rotation(s) terminée(s)`, 0);
}

type Reliability = Schemas["ReliabilityOut"];
const RELIABILITY: [string, (totals: Reliability["totals"] | undefined) => Figure][] = [
  ["Disponibilité technique", (t) => t?.availability_percent == null
    ? { detail: "Aucun engin en service sur la période" }
    : measure(t.availability_percent, "%", `Selon les ordres de travail, ${t.vehicles} engin(s)`)],
  ["Temps moyen entre pannes", (t) => t?.mtbf_hours == null
    ? { detail: "Aucune panne signalée" }
    : measure(t.mtbf_hours, "h", `${t.failures} panne(s) signalée(s)`, 0)],
  ["Délai de remise en service", (t) => t?.mttr_hours == null
    ? { detail: "Aucune panne clôturée" }
    : measure(t.mttr_hours, "h", "Du signalement à la clôture")],
  ["Utilisation des engins", (t) => t?.utilization_percent == null
    ? { detail: "Relevés d'horamètre insuffisants" }
    : measure(t.utilization_percent, "%", `Horamètre relevé sur ${t.metered_vehicles} engin(s) sur ${t.vehicles}`)],
];
const productivity = (t: Reliability["totals"] | undefined): Figure => t?.tonnes_per_operating_hour == null
  ? { detail: "Pesées ou relevés d'horamètre insuffisants" }
  : measure(t.tonnes_per_operating_hour, "t/h", `${number(t.measured_tonnes ?? 0)} t pesées, par heure moteur`);
const fuelFigure = (liters: string | undefined): Figure => Number(liters ?? 0) === 0
  ? { detail: "Aucune sortie de cuve enregistrée" }
  : measure(liters!, "L", "Sorties de cuve approuvées", 0);

/** Les quatre lectures datées d'une période. `data-quality` n'en fait pas partie : il contrôle l'état présent. */
function usePeriod(period: { from: string; to: string }, allowed: Record<"reliability" | "dispatch" | "fuel" | "costs", boolean>, active: boolean) {
  const me = useMe();
  const { siteId } = useSites();
  const { from, to } = period;
  const options = (name: keyof typeof allowed) => ({
    staleTime: STALE, retry: false, enabled: active && allowed[name],
    queryKey: ["period-indicators", name, me.workspace_code, me.user_account_id, siteId, from, to],
  });
  return {
    reliability: useQuery({ ...options("reliability"), queryFn: () => read("/maintenance/reliability", { query: { site_id: siteId, from, to } }) }),
    dispatch: useQuery({ ...options("dispatch"), queryFn: () => read("/dispatch-indicators", { query: { site_id: siteId, period_start: from, period_end: to } }) }),
    fuel: useQuery({ ...options("fuel"), queryFn: () => read("/fuel/dashboard", { query: { site_id: siteId, from, to } }) }),
    costs: useQuery({ ...options("costs"), queryFn: () => read("/costs/vehicles", { query: { site_id: siteId, from, to } }) }),
  };
}

const iso = (ms: number) => new Date(ms).toISOString();
/** Arrêté commun aux deux périodes, pour qu'elles se touchent sans se chevaucher ; arrondi pour réutiliser le cache. */
const cutoff = () => Math.floor(Date.now() / STALE) * STALE;

/** Indicateurs sur une période : mêmes calculs que les écrans détaillés (docs/INDICATORS.md), selon les droits. */
export function PeriodIndicators() {
  const me = useMe();
  const { siteId } = useSites();
  const [{ days, end }, setPeriod] = useState(() => ({ days: 30, end: cutoff() }));
  const [compare, setCompare] = useState(false);
  const allowed = {
    reliability: can(me.grants, "maintenance.reliability.read", siteId),
    dispatch: can(me.grants, "dispatch.indicators.read", siteId),
    fuel: can(me.grants, "fuel.stock.read", siteId),
    costs: can(me.grants, "cost.vehicle.read", siteId),
  };
  const canQuality = can(me.grants, "supervision.quality.read", siteId);
  // Objectifs : par site seulement ; le serveur ne rend que ceux des indicateurs que le compte lit.
  const canObjectives = can(me.grants, "site.objective.read", siteId);
  const length = days * 86_400_000;
  const now = usePeriod({ from: iso(end - length), to: iso(end) }, allowed, true);
  // Lue seulement à la demande : elle double le nombre de calculs.
  const before = usePeriod({ from: iso(end - 2 * length), to: iso(end - length) }, allowed, compare);
  const quality = useQuery({
    staleTime: STALE, retry: false, enabled: canQuality,
    queryKey: ["period-indicators", "quality", me.workspace_code, me.user_account_id, siteId, days],
    queryFn: () => read("/data-quality/report", { query: { site_id: siteId, period_days: days } }),
  });

  const objectives = useQuery({
    staleTime: STALE, retry: false, enabled: canObjectives && siteId != null,
    queryKey: ["period-indicators", "objectives", me.workspace_code, me.user_account_id, siteId, end, days],
    queryFn: () => read("/sites/{site_id}/objectives/evaluation", { path: { site_id: siteId! }, query: { from: iso(end - length), to: iso(end) } }),
  });
  const evaluations = new Map((objectives.data?.indicators ?? []).map((i) => [i.indicator, i]));

  const tiles: Tile[] = [];
  const add = <K extends keyof typeof allowed>(name: K, label: string, to: string, figure: (data: (typeof now)[K]["data"]) => Figure) =>
    tiles.push({ label, to, query: now[name], figure: () => figure(now[name].data), before: { query: before[name], figure: () => figure(before[name].data) }, code: OBJECTIVE_CODE[label] });
  if (allowed.reliability) {
    for (const [label, figure] of RELIABILITY) add("reliability", label, "/atelier/fiabilite", (data) => figure(data?.totals));
    // Le serveur ne livre le tonnage qu'aux comptes autorisés à lire les indicateurs dispatch.
    if (now.reliability.data?.tonnage_visible) add("reliability", "Productivité", "/atelier/fiabilite", (data) => productivity(data?.totals));
  }
  if (allowed.dispatch) add("dispatch", "Temps de rotation", "/indicateurs", (data) => cycleFigure(data?.rows ?? []));
  if (allowed.fuel) add("fuel", "Carburant distribué", "/carburant", (data) => fuelFigure(data?.distributed_liters));
  if (allowed.costs) add("costs", "Coût d'exploitation", "/couts", (data) => costFigure(data?.sites ?? []));
  if (canQuality) {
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
          <p className="muted small">
            Du {formatDateTime(iso(end - length), me.timezone)} au {formatDateTime(iso(end), me.timezone)}
            {compare && `, comparé aux ${days} jours précédents`}.
          </p>
          {canObjectives && (
            <p className="muted small">
              {siteId == null ? "Les objectifs se fixent par site : choisissez un site pour les voir. " : objectives.isError ? "Objectifs indisponibles : lecture en échec. " : ""}
              <Link to="/objectifs-sites">Objectifs par site</Link>
            </p>
          )}
        </div>
        <label>
          Période
          <select value={days} onChange={(e) => setPeriod({ days: Number(e.target.value), end: cutoff() })}>
            {PERIODS.map((d) => <option key={d} value={d}>{d} derniers jours</option>)}
          </select>
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={compare} onChange={(e) => setCompare(e.target.checked)} /> Comparer à la période précédente
        </label>
      </div>
      <div className="dashboard-metrics">
        {tiles.map(({ label, to, query, figure, before: past, code }) => {
          const shown: Figure = query.isPending ? { detail: "Chargement…" } : query.isError ? { detail: "Indisponible : lecture en échec" } : figure();
          const goal = code && !query.isPending && !query.isError ? objectiveLine(shown, evaluations.get(code), days) : null;
          return (
            <Link className="metric-card" key={label} to={to}>
              <div><span>{label}</span><strong>{shown.value ?? "—"}</strong><small>{shown.detail}</small>
                {goal && <small>{goal}</small>}
                {compare && !query.isPending && !query.isError && <small className="evolution">{!past ? "Constat actuel, sans comparaison" : past.query.isPending ? "Comparaison en cours…" : past.query.isError ? "Période précédente indisponible" : evolution(figure(), past.figure())}</small>}
              </div>
            </Link>
          );
        })}
      </div>
    </section>
  );
}
