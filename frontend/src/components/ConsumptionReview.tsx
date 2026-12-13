import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { read, type Schemas } from "../api/client";
import { formatDateTime } from "../lib/time";
import { DataState, Pager } from "./common";

type Gap = Schemas["ConsumptionGapOut"];
const PAGE_SIZE = 10;
const PERIODS = { 7: "7 derniers jours", 30: "30 derniers jours", 90: "90 derniers jours" } as const;
const number = (value: string, digits = 1) => new Intl.NumberFormat("fr-FR", { maximumFractionDigits: digits }).format(Number(value));

/** Points à vérifier d'abord : des faits tirés des relevés, jamais une cause ni une personne. */
function checkText(gap: Gap, check: Gap["checks"][number]): string {
  const unit = gap.meter_kind === "ODOMETER" ? "km" : "h";
  switch (check) {
    case "UNMETERED_FILL":
      return `${gap.unmetered_fill_count} ravitaillement(s) sans relevé de compteur sur ${gap.fill_count} : vérifier que tous concernent cet engin.`;
    case "SHORT_INTERVAL":
      return `Période courte (${number(gap.meter_delta)} ${unit}, contre ${number(gap.usual_meter_delta)} ${unit} d'habitude) : le niveau réel du plein pèse beaucoup sur le calcul.`;
    case "REPEATED":
      return `${gap.consecutive_count}e période de suite au-dessus de la référence : un contrôle mécanique ou du compteur est utile.`;
  }
}

/** Écarts de consommation de toute la flotte ; la décision reste humaine, dans l'atelier ou l'exploitation. */
export function ConsumptionReview({ siteId, timezoneOf, onOpen }: { siteId: string | null; timezoneOf: (siteId: string | null) => string; onOpen: (vehicleId: string) => void }) {
  const [days, setDays] = useState(30);
  // La page ne vaut que pour la sélection affichée.
  const selection = `${siteId}-${days}`;
  const [paging, setPaging] = useState({ selection, page: 1 });
  const page = paging.selection === selection ? paging.page : 1;
  const review = useQuery({
    queryKey: ["fuel-consumption-review", siteId, days, page],
    queryFn: () => read("/fuel/consumption-review", { query: { site_id: siteId, days, page, page_size: PAGE_SIZE } }),
  });
  const data = review.data;
  const unassessed = data ? data.vehicles_insufficient_history + data.vehicles_without_interval : 0;
  return (
    <section className="card" aria-label="Consommations à examiner">
      <div className="page-head">
        <div>
          <h2>Consommations à examiner</h2>
          <p className="muted">
            Périodes où un engin a consommé plus de 1,5 fois sa propre médiane. C'est une observation à vérifier, pas une
            preuve de fraude : charge, terrain, panne ou erreur de saisie peuvent l'expliquer.
          </p>
        </div>
        <label>
          Période
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {Object.entries(PERIODS).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
          </select>
        </label>
      </div>
      <DataState loading={review.isLoading} error={review.error} empty={false}>
        {data && (
          <>
            <p>
              {data.vehicles_assessed} engin(s) évalué(s)
              {unassessed > 0 && (
                <>
                  . <strong>{unassessed} non évalué(s)</strong>, sans conclusion possible : {data.vehicles_insufficient_history} avec
                  moins de trois périodes de comparaison, {data.vehicles_without_interval} sans deux pleins complets relevés au compteur
                </>
              )}
              .
            </p>
            {data.total === 0 ? (
              <p className="muted" role="status">
                {data.vehicles_assessed === 0 ? "Aucun engin évaluable sur cette période : la présence d'écarts est inconnue." : "Aucun écart parmi les engins évalués."}
              </p>
            ) : (
              <>
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Engin</th><th scope="col">Période</th><th scope="col">Consommation</th>
                      <th scope="col">Surplus estimé</th><th scope="col">À vérifier d'abord</th><th scope="col">Historique</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((gap) => {
                      const unit = gap.meter_kind === "ODOMETER" ? "L/100 km" : "L/h";
                      const zone = timezoneOf(gap.site_id);
                      return (
                        <tr key={`${gap.fuel_issue_id}-${gap.meter_kind}`}>
                          <td>{gap.vehicle_fleet_number}</td>
                          <td>{formatDateTime(gap.interval_start_at, zone)}<br />→ {formatDateTime(gap.interval_end_at, zone)}</td>
                          <td>
                            <strong>{number(gap.rate_liters_per_unit)} {unit}</strong> (+{number(gap.excess_percent, 0)} %)<br />
                            <span className="muted small">Référence {number(gap.comparison_median_rate ?? "0")} {unit} sur {gap.comparison_interval_count} périodes</span>
                          </td>
                          <td>{number(gap.excess_liters, 0)} L<br /><span className="muted small">sur {number(gap.fuel_liters, 0)} L servis</span></td>
                          <td className="wrap">
                            {gap.checks.length === 0 ? "Rien de particulier dans les relevés." : gap.checks.map((check) => <p key={check}>{checkText(gap, check)}</p>)}
                          </td>
                          <td><button type="button" aria-label={`Voir l'historique de ${gap.vehicle_fleet_number}`} onClick={() => onOpen(gap.vehicle_id)}>Voir</button></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                <Pager page={page} pageSize={PAGE_SIZE} total={data.total} onPage={(next) => setPaging({ selection, page: next })} />
              </>
            )}
          </>
        )}
      </DataState>
    </section>
  );
}
