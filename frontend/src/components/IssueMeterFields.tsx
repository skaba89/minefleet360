import { useQuery } from "@tanstack/react-query";

import { read, type Schemas } from "../api/client";

export type IssueMeterKind = NonNullable<Schemas["IssueCreate"]["meter_kind"]>;

const KINDS: { kind: IssueMeterKind; text: string; unit: string }[] = [
  { kind: "ODOMETER", text: "Kilométrique (km)", unit: "km" },
  { kind: "HOUR_METER", text: "Horaire (h)", unit: "h" },
];

/** Compteurs du véhicule selon sa catégorie ; `null` tant qu'ils sont inconnus (chargement, hors ligne). */
export function useVehicleMeters(vehicleId: string | undefined): IssueMeterKind[] | null {
  const vehicle = useQuery({
    queryKey: ["vehicle", vehicleId, "issue-meters"],
    enabled: vehicleId !== undefined,
    queryFn: () => read("/vehicles/{vehicle_id}", { path: { vehicle_id: vehicleId ?? "" } }),
  });
  const categories = useQuery({ queryKey: ["vehicle-categories"], queryFn: () => read("/vehicle-categories") });
  const category = categories.data?.find((c) => c.vehicle_category_id === vehicle.data?.vehicle_category_id);
  if (!category) return null;
  return KINDS.map((k) => k.kind).filter((k) => (k === "ODOMETER" ? category.has_odometer : category.has_hour_meter));
}

/** Un seul compteur possible : il est retenu d'office ; sinon, le choix de l'utilisateur s'il est valable. */
export function issueMeterKind(meters: IssueMeterKind[] | null, chosen: "" | IssueMeterKind): "" | IssueMeterKind {
  if (meters === null) return chosen;
  if (meters.length === 1) return meters[0] ?? "";
  return chosen !== "" && meters.includes(chosen) ? chosen : "";
}

/** Relevé joint à une demande de ravitaillement : obligatoire dès que le véhicule possède un compteur. */
export function IssueMeterFields({ vehicleSelected, meters, kind, value, onKind, onValue }: {
  vehicleSelected: boolean;
  meters: IssueMeterKind[] | null;
  kind: "" | IssueMeterKind;
  value: string;
  onKind: (kind: "" | IssueMeterKind) => void;
  onValue: (value: string) => void;
}) {
  if (!vehicleSelected) return null;
  if (meters?.length === 0) return <p className="muted small">Ce véhicule n'a pas de compteur : aucun relevé à saisir.</p>;
  const options = KINDS.filter((k) => meters === null || meters.includes(k.kind));
  return <>
    <label>Compteur<select required={meters !== null} value={kind} onChange={(e) => onKind(e.target.value as "" | IssueMeterKind)}>
      {meters?.length !== 1 && <option value="">{meters === null ? "Non renseigné" : "Choisir un compteur"}</option>}
      {options.map((k) => <option key={k.kind} value={k.kind}>{k.text}</option>)}
    </select></label>
    {meters === null && <p className="muted small">Relevé obligatoire si le véhicule possède un compteur.</p>}
    {kind && <label>Valeur ({KINDS.find((k) => k.kind === kind)?.unit})<input required type="number" min="0" step="0.1" value={value} onChange={(e) => onValue(e.target.value)} /></label>}
  </>;
}
