// Qualité des données (P05-B) : libellés des contrôles. Un constat n'est ni une faute, ni une note.
import type { Schemas } from "../api/client";

export type QualityReport = Schemas["QualityReport"];
export type QualityCheck = Schemas["QualityCheck"];
type Code = QualityCheck["code"];

interface CheckText {
  title: string;
  /** Conséquence concrète, pour décider s'il faut corriger. */
  why: string;
  /** Ce que compte le contrôle, au singulier puis au pluriel. */
  unit: [string, string];
  link: string;
  to: (entityId: string) => string | null;
  moduleLink: string;
}

const vehicle = (id: string) => `/vehicules/${id}`;

export const CHECK: Record<Code, CheckText> = {
  VEHICLE_WITHOUT_METER_READING: {
    title: "Engins sans aucun relevé de compteur",
    why: "L'entretien préventif et les coûts par heure ou par kilomètre ne peuvent pas être calculés.",
    unit: ["engin", "engins"], to: vehicle, link: "Voir les véhicules", moduleLink: "/vehicules",
  },
  VEHICLE_METER_READING_STALE: {
    title: "Engins sans relevé de compteur sur la période",
    why: "Les échéances d'entretien reposent sur un relevé ancien.",
    unit: ["engin déjà relevé", "engins déjà relevés"], to: vehicle, link: "Voir les véhicules", moduleLink: "/vehicules",
  },
  VEHICLE_WITHOUT_RATED_PAYLOAD: {
    title: "Engins sans charge utile renseignée",
    why: "Une surcharge ne peut pas être détectée à la pesée.",
    unit: ["engin", "engins"], to: vehicle, link: "Voir les véhicules", moduleLink: "/vehicules",
  },
  WEIGHING_ENTERED_MANUALLY: {
    title: "Pesées saisies à la main",
    why: "Le poids n'a pas été mesuré par le pont-bascule, même si la saisie a été approuvée.",
    unit: ["pesée", "pesées"], to: () => null, link: "Voir les pesées", moduleLink: "/pesees",
  },
  GPS_CLOCK_SUSPECT: {
    title: "Engins dont l'horloge GPS est suspecte",
    why: "L'heure de certaines positions, et donc des trajets et alertes, peut être fausse.",
    unit: ["engin suivi", "engins suivis"], to: vehicle, link: "Voir la flotte GPS", moduleLink: "/flotte-gps",
  },
  PHYSICAL_SENSOR_WITHOUT_WHEEL: {
    title: "Capteurs physiques sans roue associée",
    why: "Leurs mesures ne peuvent être rattachées à aucun engin.",
    unit: ["capteur physique", "capteurs physiques"], to: () => null, link: "Voir les équipements IoT", moduleLink: "/iot",
  },
};

const number = new Intl.NumberFormat("fr-FR");
export const formatCount = (count: number) => number.format(count);
const counted = (count: number, [one, many]: [string, string]) => `${formatCount(count)} ${count < 2 ? one : many}`;

export function statusText(check: QualityCheck): string {
  if (check.status === "NO_DATA") return "Rien à examiner";
  return check.status === "CLEAR" ? "Aucun écart constaté" : "À revoir";
}

/** « NO_DATA » n'est jamais présenté comme un résultat conforme. */
export function statusTone(check: QualityCheck): "ok" | "warn" | "neutral" {
  return check.status === "NO_DATA" ? "neutral" : check.status === "CLEAR" ? "ok" : "warn";
}

export function resultText(check: QualityCheck): string {
  if (check.status === "NO_DATA") return "Aucune donnée : ce contrôle ne permet pas de conclure.";
  return `${formatCount(check.to_review)} à revoir sur ${counted(check.examined, CHECK[check.code].unit)}`;
}

// --- Historique (FINAL99 P7, lot 08) : états figés, jamais de score ---------------------------------------

export type HistoryRow = Schemas["HistoryRow"];
export type HistoryState = HistoryRow["state"];
export type CompareItem = Schemas["CompareItem"];
export type TrendItem = Schemas["TrendItem"];

export const STATE_TEXT: Record<HistoryState, string> = {
  CONFORME: "Conforme",
  NON_CONFORME: "Non conforme",
  DONNEES_INSUFFISANTES: "Données insuffisantes",
  NON_AUTORISE: "Non autorisé",
  NON_EVALUE: "Non évalué",
  INDISPONIBLE: "Indisponible",
};

/** Seuls CONFORME et NON_CONFORME sont des mesures ; le reste reste neutre, jamais vert. */
export function stateTone(state: HistoryState): "ok" | "warn" | "bad" | "neutral" {
  if (state === "CONFORME") return "ok";
  if (state === "NON_CONFORME") return "warn";
  return state === "INDISPONIBLE" ? "bad" : "neutral";
}

export function historyStateText(row: { state: HistoryState; masked: boolean }): string {
  return row.masked ? "Masqué : droit du module absent" : STATE_TEXT[row.state];
}

export const OUTCOME_TEXT: Record<Schemas["RunOut"]["outcome"], string> = {
  COMPLETE: "tous les contrôles autorisés ont été mesurés",
  PARTIAL: "mesure partielle : certains contrôles n'ont pas pu être mesurés",
  FAILED: "aucun contrôle n'a pu être mesuré",
};

export const DIRECTION_TEXT: Record<TrendItem["direction"], string> = {
  HAUSSE: "Plus d'anomalies",
  BAISSE: "Moins d'anomalies",
  STABLE: "Autant d'anomalies",
  INDETERMINE: "Pas assez de mesures",
};

/** Dernier résultat d'une période, avec ses compteurs seulement s'il a été mesuré. */
export function sideText(last: HistoryRow | null): string {
  if (!last) return "Aucune mesure";
  if (last.masked) return historyStateText(last);
  const counts = last.examined !== null && last.anomalies !== null && last.examined > 0
    ? ` — ${formatCount(last.anomalies)} sur ${formatCount(last.examined)}`
    : "";
  return `${STATE_TEXT[last.state]}${counts}`;
}

export function changeText(change: number | null): string {
  if (change === null) return "Non calculable";
  if (change === 0) return "Aucun écart";
  return `${change > 0 ? "+" : "−"}${formatCount(Math.abs(change))}`;
}
