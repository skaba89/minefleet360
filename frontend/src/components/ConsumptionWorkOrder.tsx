import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import { call, type Schemas } from "../api/client";
import { label, SYMPTOMS, WORK_ORDER_PRIORITY, WORK_ORDER_STATUS } from "../lib/labels";
import { formatDateTime } from "../lib/time";
import { ErrorMessage } from "./common";

type Gap = Schemas["ConsumptionGapOut"];
const TERMINAL = ["CLOSED", "REJECTED", "CANCELLED"];
const number = (value: string) => new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 }).format(Number(value));

/** Des faits tirés des relevés, sans cause ni personne : l'atelier établit le diagnostic. */
function draft(gap: Gap, timeZone: string): string {
  const unit = gap.meter_kind === "ODOMETER" ? "L/100 km" : "L/h";
  return (
    `Consommation à contrôler : ${number(gap.rate_liters_per_unit)} ${unit} du ${formatDateTime(gap.interval_start_at, timeZone)} ` +
    `au ${formatDateTime(gap.interval_end_at, timeZone)}, pour une référence de ${number(gap.comparison_median_rate ?? "0")} ${unit}. ` +
    `${gap.direction === "LOW" ? "Manque" : "Surplus"} estimé : ${number(gap.excess_liters.replace("-", ""))} L. Observation tirée des relevés, cause non établie.`
  );
}

/** Demande à l'atelier déjà faite : l'ordre lui-même n'est montré qu'à qui peut le lire. */
export function WorkOrderTrace({ gap, timeZone }: { gap: Gap; timeZone: string }) {
  const order = gap.work_order;
  if (!order) return null;
  const sent = `le ${formatDateTime(order.linked_at, timeZone)}`;
  if (!order.work_order_id) return <span className="muted small">Transmis à l'atelier {sent}</span>;
  return (
    <span className="small">
      Atelier : <Link to={`/atelier/${order.work_order_id}`}>OT-{String(order.number).padStart(6, "0")}</Link>, {label(WORK_ORDER_STATUS, order.status ?? "").toLowerCase()}
    </span>
  );
}

/** Demande de contrôle mécanique : ordre de travail ordinaire, créé par une personne, sans immobiliser l'engin. */
export function ConsumptionWorkOrder({ gap, timeZone }: { gap: Gap; timeZone: string }) {
  const queryClient = useQueryClient();
  const [symptom, setSymptom] = useState("OTHER");
  const [priority, setPriority] = useState("NORMAL");
  const [description, setDescription] = useState(() => draft(gap, timeZone));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const order = gap.work_order;
  if (gap.review?.outcome !== "MECHANICAL_CHECK" || gap.review.outdated) return null;
  if (order && !TERMINAL.includes(order.status ?? "")) return null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await call("post", "/work-orders", {
        body: {
          vehicle_id: gap.vehicle_id,
          symptom_code: symptom as Schemas["WorkOrderCreate"]["symptom_code"],
          priority: priority as Schemas["WorkOrderCreate"]["priority"],
          description: description.trim(),
          immobilize: false,
          fuel_gap: { fuel_issue_id: gap.fuel_issue_id, meter_kind: gap.meter_kind },
        },
      });
    } catch (err) {
      setError(err);
    } finally {
      // Après un refus aussi : un collègue a peut-être déjà transmis cet écart.
      await queryClient.invalidateQueries({ queryKey: ["fuel-consumption-review"] });
      setSaving(false);
    }
  }

  return (
    <>
    <h3>Demander un contrôle de {gap.vehicle_fleet_number} à l'atelier</h3>
    <form className="toolbar" aria-label="Demander un contrôle à l'atelier" onSubmit={(e) => void submit(e)}>
      <label>
        Organe à contrôler
        <select value={symptom} onChange={(e) => setSymptom(e.target.value)}>
          {Object.entries(SYMPTOMS).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
        </select>
      </label>
      <label>
        Priorité
        <select value={priority} onChange={(e) => setPriority(e.target.value)}>
          {Object.entries(WORK_ORDER_PRIORITY).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
        </select>
      </label>
      <label>
        Demande à l'atelier
        <textarea required maxLength={2000} rows={5} cols={48} value={description} onChange={(e) => setDescription(e.target.value)} />
      </label>
      <button type="submit" disabled={saving || description.trim() === ""}>{saving ? "Envoi…" : "Créer l'ordre de travail"}</button>
      <p className="muted small">L'engin n'est pas immobilisé. La demande suit ensuite l'approbation habituelle de l'atelier.</p>
      {error !== null && <ErrorMessage error={error} />}
    </form>
    </>
  );
}
