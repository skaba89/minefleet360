/** Présentation d'une saisie de la file locale : nature, contenu relisible, lien. Aucun envoi, aucun stockage. */
import { formatDateTime } from "./time";
import { HSE_ANSWER, HSE_CATEGORY, HSE_SEVERITY, label, METER_KINDS, MISSION_EVENTS, SYMPTOMS, WORK_ORDER_PRIORITY } from "./labels";
import {
  FUEL_ISSUE_ENDPOINT,
  HSE_INCIDENT_ENDPOINT,
  HSE_INSPECTION_ENDPOINT,
  METER_READING_ENDPOINT,
  MISSION_EVENT_ENDPOINT,
  neverAttempted,
  OUTBOX_RETENTION_MS,
  WEIGHING_TICKET_ENDPOINT,
  WORK_ORDER_ENDPOINT,
  type OutboxEntry,
} from "./offline-outbox";

const KIND: Record<string, string> = {
  [HSE_INSPECTION_ENDPOINT]: "Inspection",
  [METER_READING_ENDPOINT]: "Relevé de compteur",
  [WORK_ORDER_ENDPOINT]: "Signalement de panne",
  [MISSION_EVENT_ENDPOINT]: "Étape de mission",
  [FUEL_ISSUE_ENDPOINT]: "Demande de ravitaillement",
  [WEIGHING_TICKET_ENDPOINT]: "Ticket de pesée",
};

/** Nature d'une saisie seule, sans aucun texte saisi (mode hors ligne non authentifié, quarantaine). */
export function endpointKind(endpoint: string | null): string {
  if (endpoint === HSE_INCIDENT_ENDPOINT) return "Incident HSE";
  return (endpoint && KIND[endpoint]) || "Saisie";
}

/**
 * Titre sans texte libre : pour un incident, sa nature et sa catégorie seulement (le titre saisi peut décrire des
 * faits ou des personnes) ; pour les autres saisies, le libellé local construit par l'application (checklist,
 * numéro de mission, cuve…), qui ne contient rien de rédigé par l'agent.
 */
export function entryTitleWithoutFreeText(entry: OutboxEntry): string {
  if (entry.endpoint === HSE_INCIDENT_ENDPOINT) {
    return `Incident HSE — ${label(HSE_CATEGORY, entry.payload.category as string | undefined)}`;
  }
  return entryTitle(entry);
}

export function entryTitle(entry: OutboxEntry): string {
  if (entry.endpoint === HSE_INCIDENT_ENDPOINT) {
    return `${String(entry.payload.title ?? "Incident")} — ${label(HSE_CATEGORY, entry.payload.category as string | undefined)}`;
  }
  return `${KIND[entry.endpoint] ?? "Saisie"}${entry.summary ? ` — ${entry.summary}` : ""}`;
}

/** Écran de l'élément créé ou modifié ; les sorties et les pesées n'ont pas de fiche propre. */
export function entryLink(entry: OutboxEntry): string | null {
  if (!entry.serverId) return null;
  switch (entry.endpoint) {
    case METER_READING_ENDPOINT: return `/vehicules/${String(entry.payload.vehicle_id ?? "")}`;
    case WORK_ORDER_ENDPOINT: return `/atelier/${entry.serverId}`;
    case MISSION_EVENT_ENDPOINT: return `/missions/${entry.serverId}`;
    case FUEL_ISSUE_ENDPOINT: return "/carburant";
    case WEIGHING_TICKET_ENDPOINT: return "/pesees";
    case HSE_INSPECTION_ENDPOINT: return `/hse/inspections/${entry.serverId}`;
    case HSE_INCIDENT_ENDPOINT: return `/hse/${entry.serverId}`;
    default: return null;
  }
}

type Render = (value: unknown) => string;
const text: Render = String;
const coded = (map: Record<string, string>): Render => (value) => label(map, String(value));
const yes: Render = (value) => (value ? "Oui" : "Non");
/** Seuls ces champs sont montrés : les identifiants techniques n'aident pas à ressaisir. */
const FIELDS: [key: string, name: string, render: Render | "date"][] = [
  ["title", "Titre", text],
  ["event_type", "Étape", coded(MISSION_EVENTS)],
  ["severity", "Gravité", coded(HSE_SEVERITY)],
  ["description", "Description", text],
  ["symptom_code", "Symptôme", coded(SYMPTOMS)],
  ["priority", "Priorité", coded(WORK_ORDER_PRIORITY)],
  ["occurred_at", "Survenu le", "date"],
  ["reported_at", "Constaté le", "date"],
  ["performed_at", "Réalisée le", "date"],
  ["read_at", "Relevé le", "date"],
  ["requested_at", "Demandé le", "date"],
  ["weighed_at", "Pesé le", "date"],
  ["location_note", "Lieu", text],
  ["area_note", "Zone", text],
  ["injured_count", "Blessés", text],
  ["lost_time", "Arrêt de travail", yes],
  ["immediate_actions", "Mesures immédiates", text],
  ["meter_kind", "Compteur", coded(METER_KINDS)],
  ["value", "Valeur", text],
  ["liters", "Litres", text],
  ["meter_value", "Relevé du compteur", text],
  ["full_tank", "Plein complet", yes],
  ["ticket_number", "Numéro du ticket", text],
  ["gross_kg", "Poids brut (kg)", text],
  ["tare_kg", "Tare (kg)", text],
  ["immobilize", "Immobiliser l'engin", yes],
  ["note", "Note", text],
];

/** Contenu saisi, pour ressaisir une déclaration refusée sans l'avoir perdue. */
export function entryDetails(entry: OutboxEntry, timeZone: string): [string, string][] {
  const { payload } = entry;
  const rows = FIELDS.flatMap(([key, name, render]): [string, string][] => {
    const value = payload[key];
    if (value === null || value === undefined || value === "") return [];
    return [[name, render === "date" ? formatDateTime(String(value), timeZone) : render(value)]];
  });
  if (Array.isArray(payload.answers)) {
    const answers = payload.answers as { item_key: string; result: string; comment?: string | null }[];
    for (const a of answers) rows.push([a.item_key, `${label(HSE_ANSWER, a.result)}${a.comment ? ` : ${a.comment}` : ""}`]);
  }
  return rows;
}

/**
 * Date à partir de laquelle une expiration de session effacera la saisie de l'appareil ; null pour une saisie jamais
 * tentée, que l'expiration ne supprime jamais (D-DEL-15a).
 */
export const erasedAfter = (entry: OutboxEntry): string | null =>
  neverAttempted(entry) ? null : new Date(Date.parse(entry.createdAt) + OUTBOX_RETENTION_MS).toISOString();

/** Files affichées qui synchronisent déjà : l'envoi d'arrière-plan leur laisse la main. */
let activeQueues = 0;
export const queueIsActive = () => activeQueues > 0;
export function registerQueue(): () => void {
  activeQueues += 1;
  return () => { activeQueues -= 1; };
}
