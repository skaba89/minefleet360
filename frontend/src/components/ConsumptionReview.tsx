import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { read, type Schemas } from "../api/client";
import { formatDateTime } from "../lib/time";
import { Badge, DataState, Pager } from "./common";
import { ConsumptionFollowup, OUTCOME } from "./ConsumptionFollowup";
import { ConsumptionWorkOrder, WorkOrderTrace } from "./ConsumptionWorkOrder";

type Gap = Schemas["ConsumptionGapOut"];
const PAGE_SIZE = 10;
const PERIODS = { 7: "7 derniers jours", 30: "30 derniers jours", 90: "90 derniers jours" } as const;
const DIRECTIONS = { "": "Trop hautes et trop basses", HIGH: "Trop hautes", LOW: "Trop basses" } as const;
const number = (value: string, digits = 1) => new Intl.NumberFormat("fr-FR", { maximumFractionDigits: digits }).format(Number(value));

const signed = (value: string) => new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0, signDisplay: "exceptZero" }).format(Number(value));

/** Points à vérifier d'abord : des faits tirés des relevés, jamais une cause ni une personne. */
function checkText(gap: Gap, check: Gap["checks"][number]): string {
  const unit = gap.meter_kind === "ODOMETER" ? "km" : "h";
  switch (check) {
    case "UNMETERED_FILL":
      return `${gap.unmetered_fill_count} ravitaillement(s) sans relevé de compteur sur ${gap.fill_count} : vérifier que tous concernent cet engin.`;
    case "SHORT_INTERVAL":
      return `Période courte (${number(gap.meter_delta)} ${unit}, contre ${number(gap.usual_meter_delta)} ${unit} d'habitude) : le niveau réel du plein pèse beaucoup sur le calcul.`;
    case "LONG_INTERVAL":
      return `Période longue (${number(gap.meter_delta)} ${unit}, contre ${number(gap.usual_meter_delta)} ${unit} d'habitude) : vérifier le compteur et l'absence d'un plein entre les deux.`;
    case "REPEATED":
      return `${gap.consecutive_count}e période de suite ${gap.direction === "LOW" ? "en dessous" : "au-dessus"} de la référence : un contrôle mécanique ou du compteur est utile.`;
  }
}

interface Props {
  siteId: string | null;
  timezoneOf: (siteId: string | null) => string;
  onOpen: (vehicleId: string) => void;
  /** Droits sur le site de l'écart : lire les vérifications, en enregistrer une. */
  canRead: (siteId: string) => boolean;
  canManage: (siteId: string) => boolean;
  /** Droit existant de demander un ordre de travail sur le site. */
  canRequest: (siteId: string) => boolean;
}

/** Écarts de consommation de toute la flotte ; la décision reste humaine, dans l'atelier ou l'exploitation. */
export function ConsumptionReview({ siteId, timezoneOf, onOpen, canRead, canManage, canRequest }: Props) {
  const [reviewed, setReviewed] = useState(false);
  const [openGap, setOpenGap] = useState<string | null>(null);
  const [days, setDays] = useState(30);
  const [direction, setDirection] = useState<keyof typeof DIRECTIONS>("");
  // La page ne vaut que pour la sélection affichée.
  const selection = `${siteId}-${days}-${reviewed}-${direction}`;
  const [paging, setPaging] = useState({ selection, page: 1 });
  const page = paging.selection === selection ? paging.page : 1;
  const review = useQuery({
    queryKey: ["fuel-consumption-review", siteId, days, reviewed, direction, page],
    queryFn: () => read("/fuel/consumption-review", { query: { site_id: siteId, days, include_reviewed: reviewed, direction: direction || null, page, page_size: PAGE_SIZE } }),
  });
  const data = review.data;
  const keyOf = (gap: Gap) => `${gap.fuel_issue_id}-${gap.meter_kind}`;
  const followed = data?.items.find((gap) => keyOf(gap) === openGap);
  const unassessed = data ? data.vehicles_insufficient_history + data.vehicles_without_interval : 0;
  return (
    <section className="card" aria-label="Consommations à examiner">
      <div className="page-head">
        <div>
          <h2>Consommations à examiner</h2>
          <p className="muted">
            Périodes où un engin s'écarte de sa propre médiane : plus de 1,5 fois au-dessus, ou plus de 1,5 fois en
            dessous. C'est une observation à vérifier, pas une preuve de fraude : charge, terrain, panne, plein non
            enregistré ou erreur de saisie peuvent l'expliquer.
          </p>
        </div>
        <label>
          Période
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {Object.entries(PERIODS).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
          </select>
        </label>
        <label>
          Consommations
          <select value={direction} onChange={(e) => setDirection(e.target.value as keyof typeof DIRECTIONS)}>
            {Object.entries(DIRECTIONS).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
          </select>
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} />
          Afficher aussi les écarts traités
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
              {data.reviewed_count > 0 && ` ${data.reviewed_count} écart(s) vérifié(s) sans action restante${reviewed ? "" : ", masqué(s)"}.`}
            </p>
            {data.total === 0 ? (
              <p className="muted" role="status">
                {data.vehicles_assessed === 0 ? "Aucun engin évaluable sur cette période : la présence d'écarts est inconnue." : data.reviewed_count > 0 ? "Aucun écart restant à vérifier parmi les engins évalués." : "Aucun écart parmi les engins évalués."}
              </p>
            ) : (
              <>
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Engin</th><th scope="col">Période</th><th scope="col">Consommation</th>
                      <th scope="col">Écart estimé</th><th scope="col">À vérifier d'abord</th><th scope="col">Suite donnée</th><th scope="col">Historique</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((gap) => {
                      const unit = gap.meter_kind === "ODOMETER" ? "L/100 km" : "L/h";
                      const zone = timezoneOf(gap.site_id);
                      return (
                        <tr key={keyOf(gap)}>
                          <td>{gap.vehicle_fleet_number}</td>
                          <td>{formatDateTime(gap.interval_start_at, zone)}<br />→ {formatDateTime(gap.interval_end_at, zone)}</td>
                          <td>
                            <strong>{number(gap.rate_liters_per_unit)} {unit}</strong> ({signed(gap.excess_percent)} %)<br />
                            <span className="muted small">Référence {number(gap.comparison_median_rate ?? "0")} {unit} sur {gap.comparison_interval_count} périodes</span>
                          </td>
                          <td>{signed(gap.excess_liters)} L<br /><span className="muted small">sur {number(gap.fuel_liters, 0)} L servis</span></td>
                          <td className="wrap">
                            {gap.direction === "LOW" && <p>Vérifier qu'aucun ravitaillement ne manque et que le compteur est juste.</p>}
                            {gap.checks.length === 0 ? gap.direction === "LOW" ? null : "Rien de particulier dans les relevés." : gap.checks.map((check) => <p key={check}>{checkText(gap, check)}</p>)}
                          </td>
                          <td>
                            {gap.review === null ? "Pas encore vérifié" : (
                              <>
                                <Badge tone={gap.review.outdated ? "warn" : "neutral"}>{gap.review.outdated ? "À revérifier" : OUTCOME[gap.review.outcome]}</Badge><br />
                                <span className="muted small">le {formatDateTime(gap.review.reviewed_at, zone)}</span>
                                {gap.work_order && <><br /><WorkOrderTrace gap={gap} timeZone={zone} /></>}
                              </>
                            )}
                            {canRead(gap.site_id) && (
                              <><br /><button type="button" aria-label={`${canManage(gap.site_id) ? "Classer" : "Consulter"} l'écart de ${gap.vehicle_fleet_number}`} onClick={() => setOpenGap(keyOf(gap))}>{canManage(gap.site_id) ? "Classer" : "Consulter"}</button></>
                            )}
                          </td>
                          <td><button type="button" aria-label={`Voir l'historique de ${gap.vehicle_fleet_number}`} onClick={() => onOpen(gap.vehicle_id)}>Voir</button></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                {followed && canRequest(followed.site_id) && (
                  <ConsumptionWorkOrder key={`atelier-${openGap}`} gap={followed} timeZone={timezoneOf(followed.site_id)} />
                )}
                {followed && (
                  <ConsumptionFollowup key={openGap} gap={followed} canManage={canManage(followed.site_id)} timeZone={timezoneOf(followed.site_id)} onClose={() => setOpenGap(null)} />
                )}
                <Pager page={page} pageSize={PAGE_SIZE} total={data.total} onPage={(next) => setPaging({ selection, page: next })} />
              </>
            )}
          </>
        )}
      </DataState>
    </section>
  );
}
