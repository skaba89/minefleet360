// Tour de contrôle : libellés des signaux. Les valeurs d'origine sont affichées telles quelles, dans le
// vocabulaire de leur module ; rien n'est converti ni requalifié ici.
import { formatDateTime } from "./time";
import type { Schemas } from "../api/client";
import {
  DOCUMENT_TYPES,
  HSE_CATEGORY,
  HSE_SEVERITY,
  HSE_STATUS,
  HSE_RESULT,
  label,
  QUALIFICATION_TYPES,
  SYMPTOMS,
  TYRE_ALERTS,
  TYRE_STATUS,
  VEHICLE_REASONS,
  VEHICLE_STATUS,
  WORK_ORDER_PRIORITY,
  WORK_ORDER_STATUS,
} from "./labels";
import { wheelReviewLabel, type WheelReviewCode } from "./wheelReviewLabels";

export type Signal = Schemas["SignalOut"];
export type SourceCoverage = Schemas["SourceCoverage"];

export const SOURCE: Record<Signal["source"], string> = {
  GPS_ALERT: "Alertes GPS et zones",
  WHEEL_REVIEW: "Revues de roue",
  FUEL_PUMP_ANOMALY: "Écarts de pompe carburant",
  FUEL_STOCK_ALERT: "Seuils de stock carburant",
  WORK_ORDER: "Pannes (ordres de travail)",
  VEHICLE_IMMOBILIZED: "Engins immobilisés",
  HSE_INCIDENT: "Incidents HSE",
  MAINTENANCE_DUE: "Échéances d'entretien",
  TYRE_ALERT: "Alertes de pneus",
  VEHICLE_DOCUMENT: "Documents d'engins échus",
  HSE_ACTION: "Actions HSE en retard",
  GPS_QUARANTINE: "Positions GPS en quarantaine",
  DRIVER_LICENSE: "Permis échus",
  DRIVER_QUALIFICATION: "Habilitations échues",
  HSE_INSPECTION: "Inspections non conformes sans suite",
  DATA_QUALITY_ANOMALY: "Anomalies de qualité des données",
};

export const CATEGORY: Record<Signal["category"], string> = {
  GEOLOCATION: "GPS et zones",
  WHEEL: "Roues (Smart Wheel)",
  FUEL: "Carburant",
  MAINTENANCE: "Maintenance et immobilisation",
  HSE: "Sécurité (HSE)",
  DOCUMENT: "Documents",
  DRIVER: "Conducteurs",
  DATA_QUALITY: "Qualité des données",
};

export const NATURE: Record<Signal["nature"], string> = {
  STATISTICAL_OBSERVATION: "Observation statistique",
  TECHNICAL_ANOMALY: "Anomalie technique",
  DECLARED_INCIDENT: "Incident déclaré",
  DECLARED_STATUS: "État déclaré",
  DEADLINE: "Échéance dépassée",
};

export const STATE: Record<Signal["state"], string> = {
  NEW: "À prendre en compte",
  IN_PROGRESS: "En traitement",
  UNTRACKED: "Suivi non enregistré par la source",
};

export const SEVERITY_FILTER: Record<string, string> = {
  CRITICAL: "Critique",
  HIGH: "Haute / élevée",
  MEDIUM: "Moyenne (HSE)",
  NORMAL: "Normale (atelier)",
  LOW: "Basse / faible",
  NONE: "Non attribuée par la source",
};

const CODE: Record<string, string> = {
  OVERSPEED: "Excès de vitesse",
  RESTRICTED_ZONE_ENTRY: "Entrée en zone interdite",
  SITE_BOUNDARY_EXIT: "Sortie de la limite du site",
  SIGNAL_LOST: "Perte de signal",
  LEGACY_UNQUALIFIED: "Écart de pompe non qualifié",
  METER_VOLUME_EXCEEDS_APPROVED_ISSUES: "Compteur de pompe supérieur aux sorties approuvées",
  APPROVED_ISSUES_EXCEED_METER_VOLUME: "Sorties approuvées supérieures au compteur de pompe",
  LOW_STOCK: "Stock sous le seuil",
  ACTION_OVERDUE: "Action corrective en retard",
  INSPECTION_FAILED: "Inspection non conforme (critique), sans suite enregistrée",
  FUTURE_TIMESTAMP: "Positions refusées : horloge du traceur en avance",
};

const SOURCE_STATE: Record<string, string> = {
  ONGOING: "En cours",
  ENDED: "Terminée, non prise en compte",
  ACKNOWLEDGED: "Prise en compte",
  UNREVIEWED: "Non examinée",
  QUALIFIED: "Qualifiée",
  ASSIGNED: "Affectée",
  OPEN: "Ouvert",
  JUSTIFIED: "Justifié",
  ACTIVE: "Active",
  DUE: "À planifier",
  SCHEDULED: "Ordre de travail planifié",
  EXPIRED: "Échu, non renouvelé",
  PENDING: "En attente de décision",
  IN_PROGRESS: "En cours",
};

const LINK: Record<Signal["source"], string> = {
  GPS_ALERT: "Traiter dans Alertes GPS",
  WHEEL_REVIEW: "Examiner dans Équipements IoT",
  FUEL_PUMP_ANOMALY: "Traiter dans Carburant",
  FUEL_STOCK_ALERT: "Traiter dans Carburant",
  WORK_ORDER: "Ouvrir l'ordre de travail",
  VEHICLE_IMMOBILIZED: "Ouvrir la fiche de l'engin",
  HSE_INCIDENT: "Ouvrir l'incident",
  MAINTENANCE_DUE: "Traiter dans Maintenance",
  TYRE_ALERT: "Ouvrir la fiche du pneu",
  VEHICLE_DOCUMENT: "Ouvrir la fiche de l'engin",
  HSE_ACTION: "Ouvrir le dossier HSE",
  GPS_QUARANTINE: "Ouvrir la fiche de l'engin",
  DRIVER_LICENSE: "Ouvrir la fiche du conducteur",
  DRIVER_QUALIFICATION: "Ouvrir la fiche du conducteur",
  HSE_INSPECTION: "Ouvrir l'inspection",
  DATA_QUALITY_ANOMALY: "Traiter dans Qualité des données",
};

/** Signal que personne n'a pris en compte dans les délais (docs/CONTROL_TOWER.md). */
export const REMINDER: Record<NonNullable<Signal["reminder"]>, string> = {
  REMINDER: "Rappel : pas encore traité",
  ESCALATED: "Escalade : toujours pas traité",
};

const DUE_TRIGGER: Record<string, string> = {
  KM: "kilomètres",
  HOURS: "heures moteur",
  DAYS: "calendrier",
  INITIAL: "entretien initial",
};

/** Échéance du module : une date limite (document, entretien, action HSE) est échue le lendemain à 0 h, heure du site. */
export function dueText(s: Signal, timeZone: string): string {
  if (!s.due_at) return "Aucune date enregistrée";
  if (s.nature !== "DEADLINE") return formatDateTime(s.due_at, timeZone);
  return formatDateTime(new Date(Date.parse(s.due_at) - 1).toISOString(), timeZone).split(" ")[0]!;
}

export function signalTitle(s: Signal): string {
  switch (s.source) {
    case "WORK_ORDER":
      return `Panne : ${label(SYMPTOMS, s.code)}`;
    case "VEHICLE_IMMOBILIZED":
      return s.code ? `Engin immobilisé : ${label(VEHICLE_REASONS, s.code)}` : "Engin immobilisé (motif non renseigné)";
    case "HSE_INCIDENT":
      return label(HSE_CATEGORY, s.code);
    case "WHEEL_REVIEW":
      return wheelReviewLabel(s.code as WheelReviewCode, "fr");
    case "MAINTENANCE_DUE":
      return `Entretien à échéance : ${label(DUE_TRIGGER, s.code)}`;
    case "TYRE_ALERT":
      return `Pneu : ${label(TYRE_ALERTS, s.code)}`;
    case "VEHICLE_DOCUMENT":
      return `Document échu : ${label(DOCUMENT_TYPES, s.code)}`;
    case "DRIVER_LICENSE":
      return `Permis échu : catégorie ${s.code}`;
    case "DRIVER_QUALIFICATION":
      return `Habilitation échue : ${label(QUALIFICATION_TYPES, s.code)}`;
    default:
      return label(CODE, s.code);
  }
}

export function signalSeverity(s: Signal): string {
  if (s.severity === null) return "Criticité non attribuée";
  return `Criticité : ${label(s.source === "HSE_INCIDENT" ? HSE_SEVERITY : WORK_ORDER_PRIORITY, s.severity)}`;
}

export function severityTone(s: Signal): "bad" | "warn" | "neutral" {
  if (s.severity === "CRITICAL" || s.severity === "HIGH") return "bad";
  return s.severity === "MEDIUM" ? "warn" : "neutral";
}

export function signalState(s: Signal): string {
  if (s.source === "WORK_ORDER") return label(WORK_ORDER_STATUS, s.source_state);
  if (s.source === "HSE_INCIDENT") return label(HSE_STATUS, s.source_state);
  if (s.source === "VEHICLE_IMMOBILIZED") return label(VEHICLE_STATUS, s.source_state);
  if (s.source === "TYRE_ALERT") return label(TYRE_STATUS, s.source_state);
  if (s.source === "HSE_INSPECTION") return label(HSE_RESULT, s.source_state);
  return label(SOURCE_STATE, s.source_state);
}

export function signalLink(s: Signal): string {
  return LINK[s.source];
}

/** Modules sans désignation : le responsable est la personne qui a pris l'alerte en compte. */
const TAKEN_CHARGE: ReadonlySet<Signal["source"]> = new Set(["GPS_ALERT", "FUEL_STOCK_ALERT"]);

export function responsibleText(s: Signal, currentUserId: string): string {
  const { status, user_id, display_name } = s.responsible;
  if (TAKEN_CHARGE.has(s.source) && user_id !== currentUserId) {
    if (status === "UNASSIGNED") return "Personne ne l'a encore prise en compte";
    if (status === "ASSIGNED") return "Prise en compte par une autre personne";
  }
  if (status === "UNASSIGNED") return "Aucun responsable désigné";
  if (status === "HIDDEN") return "Non communiqué à votre rôle";
  if (status === "UNTRACKED") return "Non suivi par la source";
  if (user_id === currentUserId) return "Vous";
  return display_name ?? "Désigné (voir le module)";
}

export function provenanceText(s: Signal): string {
  if (s.provenance === "PHYSICAL") return "Mesure physique";
  if (s.provenance === "SIMULATED") return "Mesure simulée";
  return "Non précisée par la source";
}

export type SiteOverview = Schemas["SiteOverview"];
export type SiteSource = Schemas["SiteSourceOverview"];

/** Somme des compteurs lus ; une source non lue n'est jamais comptée zéro en silence. */
function tally(sources: SiteSource[], field: "open" | "critical"): string {
  const known = sources.filter((s) => s.status === "AVAILABLE");
  if (known.length === 0) return sources.some((s) => s.status === "NO_DATA") ? "Aucune mesure" : "Non consulté";
  const total = known.reduce((sum, s) => sum + (s[field] ?? 0), 0);
  return known.length < sources.length ? `${total} (partiel)` : String(total);
}

export function categoryCount(site: SiteOverview, category: SiteSource["category"]): string {
  return tally(site.sources.filter((s) => s.category === category), "open");
}

/** Seuls l'atelier et le HSE attribuent une criticité : les autres sources n'entrent pas dans ce total. */
export function criticalCount(site: SiteOverview): string {
  return tally(site.sources.filter((s) => s.source === "WORK_ORDER" || s.source === "HSE_INCIDENT"), "critical");
}

export function measureAge(measuredAt: string, now: string): string {
  const minutes = Math.floor((Date.parse(now) - Date.parse(measuredAt)) / 60_000);
  if (minutes < 0) return "Horodatée dans le futur";
  if (minutes < 1) return "Il y a moins d'une minute";
  if (minutes < 60) return `Il y a ${minutes} min`;
  if (minutes < 48 * 60) return `Il y a ${Math.floor(minutes / 60)} h`;
  return `Il y a ${Math.floor(minutes / 1440)} jours`;
}
