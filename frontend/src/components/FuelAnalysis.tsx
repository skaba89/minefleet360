import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { read, type Schemas } from "../api/client";
import { Badge, DataState } from "./common";

type Analysis = Schemas["FuelAnalysisOut"];
type Check = Schemas["RobustCheckOut"];
type Tank = Schemas["FuelTankForecastOut"];

const PERIODS = { 30: "30 derniers jours", 90: "90 derniers jours" } as const;

const number = (value: string | number, digits = 1) => new Intl.NumberFormat("fr-FR", { maximumFractionDigits: digits }).format(Number(value));
const liters = (value: string) => `${number(value)} L`;
const range = (low: string | null, high: string | null, unit: string) => low === null || high === null ? "" : ` (${number(low)} à ${number(high)} ${unit})`;

function CheckBadge({ check, unit }: { check: Check; unit: string }) {
  const sample = `${check.sample_size} point(s) de comparaison`;
  if (check.status === "INSUFFICIENT_DATA") {
    return <Badge tone="neutral">Données insuffisantes · {check.sample_size}/{check.minimum_sample_size}</Badge>;
  }
  const detail = `Valeur ${number(check.value, 2)} ${unit}, médiane ${number(check.median ?? "0", 2)} ${unit}, écart absolu médian ${number(check.mad ?? "0", 2)}, score ${check.score === null ? "non calculable" : number(check.score, 2)} · ${sample}`;
  if (check.status === "WITHIN_RANGE") return <span title={detail}><Badge tone="ok">Habituel</Badge></span>;
  return <span title={detail}><Badge tone="warn">{check.status === "DEVIATION_HIGH" ? "Écart haut à vérifier" : "Écart bas à vérifier"}</Badge></span>;
}

function forecastText(tank: Tank): string {
  if (tank.status === "INSUFFICIENT_DATA") return `Données insuffisantes : ${tank.history_days} j d’historique sur ${tank.minimum_history_days} j requis`;
  if (tank.status === "NO_RECENT_CONSUMPTION") return "Aucune sortie sur les 28 derniers jours";
  return `${liters(tank.daily_mean_liters ?? "0")}/j${range(tank.daily_low_liters, tank.daily_high_liters, "L/j")}`;
}

function errorText(tank: Tank): string {
  if (tank.folds.length === 0) return "—";
  const share = tank.error_share === null ? "non mesurable" : `${number(Number(tank.error_share) * 100, 0)} %`;
  return `${share} sur ${tank.folds.length} semaine(s) de test`;
}

function Replenishment({ tank }: { tank: Tank }) {
  const plan = tank.replenishment;
  if (plan.status === "NOT_COMPUTED") return <Badge tone="neutral">Non calculé</Badge>;
  const incoming = plan.incoming_liters === null ? "commandes en cours non visibles" : `commandes en cours ${liters(plan.incoming_liters)}`;
  const explanation = `Point de commande = stock de sécurité ${liters(plan.safety_stock_liters)} + consommation haute pendant ${plan.lead_time_days} j ${liters(plan.lead_time_demand_liters ?? "0")} = ${liters(plan.reorder_point_liters ?? "0")}. Position = disponible + ${incoming} = ${liters(plan.stock_position_liters ?? "0")}.`;
  return <div>
    {plan.status === "REORDER_SUGGESTED"
      ? <Badge tone="bad">Suggéré : {liters(plan.suggested_liters ?? "0")}</Badge>
      : <Badge tone="ok">Point de commande dans {number(plan.days_until_reorder_point ?? "0")} j</Badge>}
    <p className="muted small">{explanation}</p>
  </div>;
}

/** Analyses carburant déterministes (P9-13) : écarts statistiques, prévision évaluée, suggestion de réapprovisionnement. */
export function FuelAnalysis({ siteId, enabled }: { siteId: string | null; enabled: boolean }) {
  const [periodDays, setPeriodDays] = useState<keyof typeof PERIODS>(30);
  const [leadTime, setLeadTime] = useState(3);
  const analysis = useQuery({
    queryKey: ["fuel-analysis", siteId, periodDays, leadTime],
    enabled,
    queryFn: async () => {
      const end = new Date();
      const start = new Date(end.getTime() - periodDays * 24 * 60 * 60 * 1000);
      const data = await read("/fuel/dashboard", { query: { site_id: siteId, from: start.toISOString(), to: end.toISOString(), analysis: true, lead_time_days: leadTime } });
      return data.analysis ?? null;
    },
  });
  if (!enabled) return null;
  const data: Analysis | null | undefined = analysis.data;
  const siteName = (id: string) => data?.sites.find((site) => site.site_id === id)?.site_code ?? "—";
  return <section className="card" aria-labelledby="fuel-analysis-title">
    <div className="page-head">
      <div>
        <h2 id="fuel-analysis-title">Analyse de la consommation et des stocks</h2>
        <p className="muted small">Calcul déterministe, sans intelligence artificielle. Un écart est une anomalie à vérifier, jamais une conclusion sur une personne. Les seuils sont des valeurs de travail non validées.</p>
      </div>
      <div className="toolbar">
        <label>Période<select aria-label="Période de l’analyse" value={periodDays} onChange={(event) => setPeriodDays(Number(event.target.value) as keyof typeof PERIODS)}>{Object.entries(PERIODS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <label>Délai d’approvisionnement (jours)<input type="number" min={1} max={60} value={leadTime} aria-label="Délai d’approvisionnement en jours" onChange={(event) => { const value = Number(event.target.value); if (Number.isInteger(value) && value >= 1 && value <= 60) setLeadTime(value); }} /></label>
      </div>
    </div>
    <DataState loading={analysis.isLoading} error={analysis.error} empty={false}>
      {data && <>
        <h3>Cuves : prévision et réapprovisionnement</h3>
        <p className="muted small">Moyenne journalière des {data.parameters.forecast_train_days} derniers jours, évaluée en l’appliquant aux {data.parameters.forecast_test_days} jours suivants sur le passé ({data.parameters.forecast_minimum_folds} à {data.parameters.forecast_max_folds} essais). Suggestion seulement : aucune commande n’est créée.</p>
        {data.tanks.length === 0 ? <p className="empty-state">Aucune cuve dans votre périmètre.</p> : <div className="table-scroll"><table>
          <thead><tr><th>Cuve</th><th>Disponible</th><th>Consommation prévue</th><th>Erreur en test</th><th>Couverture</th><th>Réapprovisionnement</th></tr></thead>
          <tbody>{data.tanks.map((tank) => <tr key={tank.fuel_tank_id}>
            <td>{tank.tank_code}<br /><span className="muted small">{siteName(tank.site_id)}</span></td>
            <td>{liters(tank.available_liters)}</td>
            <td>{forecastText(tank)}</td>
            <td>{errorText(tank)}{tank.high_error && <> <Badge tone="warn">Prévision peu fiable</Badge></>}</td>
            <td>{tank.days_of_cover === null ? "—" : `${number(tank.days_of_cover)} j${range(tank.days_of_cover_low, tank.days_of_cover_high, "j")}`}</td>
            <td><Replenishment tank={tank} /></td>
          </tr>)}</tbody>
        </table></div>}

        <h3>Sites</h3>
        <p className="muted small">Volume distribué sur les 7 derniers jours de la période, comparé aux semaines précédentes du site (au moins {data.parameters.site_minimum_weeks} semaines). Un volume inhabituel peut refléter l’activité.</p>
        {data.sites.length === 0 ? <p className="empty-state">Aucun site avec cuve ou ravitaillement.</p> : <div className="table-scroll"><table>
          <thead><tr><th>Site</th><th>Volume de la période</th><th>Semaine écoulée</th><th>Engins évalués</th><th>Engins avec écart</th><th>Historique insuffisant</th></tr></thead>
          <tbody>{data.sites.map((site) => <tr key={site.site_id}>
            <td>{site.site_code}</td>
            <td>{liters(site.distributed_liters)}</td>
            <td>{liters(site.weekly.value)} <CheckBadge check={site.weekly} unit="L" /></td>
            <td>{site.vehicles_assessed} / {site.vehicles_with_fills}</td>
            <td>{site.vehicles_with_deviation}</td>
            <td>{site.vehicles_insufficient_history}</td>
          </tr>)}</tbody>
        </table></div>}

        <h3>Engins</h3>
        <p className="muted small">Chaque période entre pleins complets est comparée aux {data.parameters.vehicle_history_intervals} périodes précédentes au plus du même engin (au moins {data.parameters.vehicle_minimum_intervals}) : médiane et écart absolu médian, écart au-delà d’un score de {number(data.parameters.robust_score_threshold)}.</p>
        {data.vehicles.length === 0 ? <p className="empty-state">Aucun ravitaillement approuvé sur la période.</p> : <div className="table-scroll"><table>
          <thead><tr><th>Engin</th><th>Volume</th><th>Périodes évaluées</th><th>Écarts</th><th>Dernière période</th></tr></thead>
          <tbody>{data.vehicles.map((vehicle) => {
            const unit = vehicle.meter_kind === "ODOMETER" ? "L/100 km" : "L/h";
            return <tr key={vehicle.vehicle_id}>
              <td>{vehicle.vehicle_fleet_number}</td>
              <td>{liters(vehicle.liters)}</td>
              <td>{vehicle.intervals_assessed} / {vehicle.intervals_in_period}</td>
              <td>{vehicle.deviation_count}</td>
              <td>{vehicle.latest === null ? <span className="muted">Pas de période complète</span> : <>{number(vehicle.latest.value, 2)} {unit} <CheckBadge check={vehicle.latest} unit={unit} /></>}</td>
            </tr>;
          })}</tbody>
        </table></div>}
        {data.vehicles_total > data.vehicles.length && <p className="muted small">{data.vehicles.length} engins affichés sur {data.vehicles_total}, écarts d’abord.</p>}
      </>}
    </DataState>
  </section>;
}
