// Libellés français des énumérations (D-01 : valeurs anglaises côté API, français dans l'interface).

export const VEHICLE_STATUS: Record<string, string> = {
  AVAILABLE: "Disponible",
  IN_MAINTENANCE: "En maintenance",
  IMMOBILIZED: "Immobilisé",
  OUT_OF_SERVICE: "Hors service",
  RETIRED: "Réformé",
};

export const DRIVER_STATUS: Record<string, string> = {
  ACTIVE: "Actif",
  UNAVAILABLE: "Indisponible",
  SUSPENDED: "Suspendu",
  INACTIVE: "Inactif",
};

export const ASSIGNMENT_STATUS: Record<string, string> = {
  PLANNED: "Planifiée",
  ACTIVE: "Active",
  SUSPENDED: "Suspendue",
  COMPLETED: "Terminée",
  CANCELLED: "Annulée",
};

export const SUSPEND_REASONS: Record<string, string> = {
  BREAKDOWN: "Panne",
  DRIVER_ABSENT: "Conducteur absent",
  SAFETY: "Sécurité",
  WEATHER: "Météo",
  OPERATIONS: "Contrainte d'exploitation",
  OTHER: "Autre",
};

export const END_REASONS: Record<string, string> = {
  END_OF_SHIFT: "Fin de poste",
  BREAKDOWN: "Panne",
  REASSIGNMENT: "Réaffectation",
  NON_COMPLIANCE: "Non-conformité",
  SAFETY_STOP: "Arrêt pour raison de sécurité (automatique)",
  OTHER: "Autre",
};

export const CANCEL_REASONS: Record<string, string> = {
  PLAN_CHANGED: "Planning modifié",
  DRIVER_UNAVAILABLE: "Conducteur indisponible",
  VEHICLE_UNAVAILABLE: "Véhicule indisponible",
  ENTRY_ERROR: "Erreur de saisie",
  OTHER: "Autre",
};

// Motifs d'inéligibilité (D-29), de non-conformité (US-1.25) et avertissements.
export const ISSUES: Record<string, string> = {
  ASSIGNMENT_NOT_ACTIVE: "Affectation pas encore active (prise de poste à faire)",
  ASSIGNMENT_ENDED: "Affectation terminée",
  ASSIGNMENT_SITE_MISMATCH: "Véhicule et conducteur ne sont pas sur le même site",
  ASSIGNMENT_BACKDATED: "Début trop ancien (antidatage interdit)",
  ASSIGNMENT_TOO_FAR_AHEAD: "Début trop lointain (au-delà de l'horizon de planification)",
  DRIVER_NOT_ACTIVE: "Conducteur non actif",
  VEHICLE_NOT_AVAILABLE: "Véhicule non disponible",
  VEHICLE_CATEGORY_WITHOUT_DRIVER: "Cette catégorie d'engin ne se conduit pas",
  DRIVER_LICENSE_MISSING: "Aucun permis enregistré",
  DRIVER_LICENSE_CATEGORY_MISSING: "Catégorie de permis insuffisante",
  DRIVER_LICENSE_EXPIRED: "Permis expiré ou non valide",
  DRIVER_LICENSE_EXPIRES_BEFORE_END: "Le permis expire avant la fin de l'affectation",
  DRIVER_QUALIFICATION_MISSING: "Habilitation de conduite manquante",
  DRIVER_QUALIFICATION_EXPIRED: "Habilitation expirée ou non valide",
  DRIVER_QUALIFICATION_EXPIRES_BEFORE_END: "L'habilitation expire avant la fin de l'affectation",
  LICENSE_EXPIRED: "Permis expiré ou non valide",
  QUALIFICATION_EXPIRED: "Habilitation expirée ou non valide",
  LICENSE_EXPIRING: "Permis bientôt expiré",
  QUALIFICATION_EXPIRING: "Habilitation bientôt expirée",
  NEXT_EXPIRY: "Prochaine échéance",
  VEHICLE_DOCUMENT_EXPIRED: "Document du véhicule échu ou retiré (assurance, visite…)",
  VEHICLE_DOCUMENT_EXPIRES_BEFORE_END: "Un document du véhicule expire avant la fin de l'affectation",
  VEHICLE_DOCUMENT_EXPIRING: "Document du véhicule bientôt échu",
  VEHICLE_DOCUMENT_MISSING: "Document exigé du véhicule jamais saisi",
  VEHICLE_DOCUMENT_NOT_YET_VALID: "Document du véhicule pas encore valide",
};

export function label(map: Record<string, string>, code: string | null | undefined): string {
  if (!code) return "—";
  return map[code] ?? code;
}

// --- Parc ----------------------------------------------------------------------------------------------

export const VEHICLE_REASONS: Record<string, string> = {
  BREAKDOWN: "Panne",
  ACCIDENT: "Accident",
  DOCUMENT_EXPIRED: "Document expiré",
  AWAITING_PARTS: "En attente de pièces",
  SAFETY_BAN: "Interdiction de sécurité",
  PREVENTIVE_MAINTENANCE: "Maintenance préventive",
  RECEPTION_IN_PROGRESS: "Réception en cours",
  END_OF_LIFE: "Fin de vie",
  TOTAL_LOSS: "Perte totale",
  SOLD: "Vendu",
  OTHER: "Autre",
};

export const OWNERSHIP: Record<string, string> = {
  OWNED: "En propre",
  LEASED: "En location",
  SUBCONTRACTED: "Sous-traité",
};

export const FUEL: Record<string, string> = {
  DIESEL: "Gazole",
  PETROL: "Essence",
  ELECTRIC: "Électrique",
  OTHER: "Autre",
};

// --- Personnel -----------------------------------------------------------------------------------------

export const EMPLOYMENT: Record<string, string> = {
  EMPLOYEE: "Salarié",
  TEMP_AGENCY: "Intérimaire",
  SUBCONTRACTOR: "Sous-traitant",
};

export const UNAVAILABILITY_REASONS: Record<string, string> = {
  LEAVE: "Congé",
  TRAINING: "Formation",
  OTHER: "Autre",
};

export const SUSPENSION_REASONS: Record<string, string> = {
  HSE_DECISION: "Décision HSE",
  INVESTIGATION: "Enquête en cours",
  LICENSE_ISSUE: "Problème de permis",
  OTHER: "Autre",
};

export const QUALIFICATION_TYPES: Record<string, string> = {
  DRIVING_AUTHORIZATION: "Habilitation de conduite",
  SAFETY_TRAINING: "Formation sécurité",
  OTHER: "Autre",
};

export const DOCUMENT_STATUS: Record<string, string> = {
  VALID: "Valide",
  SUSPENDED: "Suspendu",
  WITHDRAWN: "Retiré",
  REVOKED: "Révoqué",
};

// Validité DÉRIVÉE des dates et du statut (D-03), calculée par le serveur.
export const VALIDITY: Record<string, string> = {
  VALID: "Valide",
  EXPIRING: "Expire bientôt",
  EXPIRED: "Expiré",
  NOT_YET_VALID: "Pas encore valide",
  SUSPENDED: "Suspendu",
  WITHDRAWN: "Retiré",
  REVOKED: "Révoqué",
};

export const VALIDITY_TONE: Record<string, "ok" | "warn" | "bad" | "neutral"> = {
  VALID: "ok",
  EXPIRING: "warn",
  EXPIRED: "bad",
  NOT_YET_VALID: "neutral",
  SUSPENDED: "bad",
  WITHDRAWN: "bad",
  REVOKED: "bad",
};

// --- Dispatch (lot 2a) --------------------------------------------------------------------------------

export const MISSION_STATUS: Record<string, string> = {
  PLANNED: "Planifiée",
  ASSIGNED: "Affectée",
  EN_ROUTE_EMPTY: "En route à vide",
  LOADING: "En chargement",
  EN_ROUTE_LOADED: "En route chargé",
  UNLOADING: "En déchargement",
  SUSPENDED: "Suspendue",
  COMPLETED: "Terminée",
  CANCELLED: "Annulée",
};

export const MISSION_TONE: Record<string, "ok" | "warn" | "bad" | "neutral"> = {
  PLANNED: "neutral",
  ASSIGNED: "neutral",
  EN_ROUTE_EMPTY: "ok",
  LOADING: "ok",
  EN_ROUTE_LOADED: "ok",
  UNLOADING: "ok",
  SUSPENDED: "warn",
  COMPLETED: "neutral",
  CANCELLED: "neutral",
};

// Libellé de l'action qui déclenche l'événement (boutons) et de l'événement lui-même (chronologie).
export const MISSION_EVENTS: Record<string, string> = {
  CREATED: "Mission créée",
  DEPARTED: "Départ",
  ARRIVED_LOADING: "Arrivée au chargement",
  LOADED: "Chargement terminé",
  ARRIVED_UNLOADING: "Arrivée au déchargement",
  UNLOADED: "Déchargé, rotation suivante",
  COMPLETED: "Mission terminée",
  SUSPENDED: "Suspension",
  RESUMED: "Reprise",
  REASSIGNED: "Réaffectation",
  CANCELLED: "Annulation",
  REOPENED: "Réouverture",
};

export const MISSION_REASONS: Record<string, string> = {
  BREAKDOWN: "Panne",
  HSE_STOP: "Arrêt HSE",
  WEATHER: "Météo",
  ROAD_BLOCKED: "Piste coupée",
  DRIVER_UNAVAILABLE: "Conducteur indisponible",
  PLAN_CHANGED: "Planning modifié",
  ENTRY_ERROR: "Erreur de saisie",
  OTHER: "Autre",
};

export const LOCATION_KINDS: Record<string, string> = {
  LOADING_POINT: "Point de chargement",
  DUMP_POINT: "Point de déchargement",
  STOCKPILE: "Stock",
  CRUSHER: "Concasseur",
  WEIGHBRIDGE: "Pont-bascule",
  PORT: "Port",
  OTHER: "Autre",
};

export const ROTATION_STATUS: Record<string, string> = {
  OPEN: "En cours",
  COMPLETED: "Terminée",
  ABORTED: "Interrompue",
};

/** Durée en heures et minutes (cycle de rotation). */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")}`;
}

// --- Pesées (lot 2b) -----------------------------------------------------------------------------------

export const WEIGHING_SOURCE: Record<string, string> = {
  WEIGHBRIDGE: "Pont-bascule",
  MANUAL_DEGRADED: "Saisie manuelle (pont en panne)",
};

export const WEIGHING_STATUS: Record<string, string> = {
  VALID: "Valide",
  PENDING_APPROVAL: "À approuver",
  VOIDED: "Annulée",
};

export const WEIGHING_TONE: Record<string, "ok" | "warn" | "bad" | "neutral"> = {
  VALID: "ok",
  PENDING_APPROVAL: "warn",
  VOIDED: "neutral",
};

export const DEGRADED_REASONS: Record<string, string> = {
  WEIGHBRIDGE_DOWN: "Pont-bascule en panne",
  POWER_OUTAGE: "Coupure de courant",
  CALIBRATION: "Étalonnage en cours",
  NETWORK_DOWN: "Réseau indisponible",
  OTHER: "Autre",
};

export const VOID_REASONS: Record<string, string> = {
  ENTRY_ERROR: "Erreur de saisie",
  WRONG_ROTATION: "Mauvaise rotation",
  WRONG_VEHICLE: "Mauvais véhicule",
  DUPLICATE: "Doublon",
  CALIBRATION_ISSUE: "Pont mal étalonné",
  OTHER: "Autre",
};

/** Masse en tonnes (affichage) à partir de kilogrammes entiers (stockage). */
export function formatTonnes(kg: number | null | undefined): string {
  if (kg === null || kg === undefined) return "—";
  return `${(kg / 1000).toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} t`;
}

// --- Compteurs et documents des véhicules (lot 2c) -----------------------------------------------------

export const METER_KINDS: Record<string, string> = {
  ODOMETER_KM: "Compteur kilométrique (km)",
  HOUR_METER: "Compteur horaire (h)",
};

export const RESET_REASONS: Record<string, string> = {
  METER_REPLACED: "Compteur remplacé",
  ROLLOVER: "Compteur revenu à zéro",
  ENTRY_ERROR: "Correction d'une erreur de saisie",
};

export const DOCUMENT_TYPES: Record<string, string> = {
  INSURANCE: "Assurance",
  TECHNICAL_INSPECTION: "Visite technique",
  INTERNAL_INSPECTION: "Inspection technique interne",
  LIFTING_INSPECTION: "Vérification de levage",
  ROAD_PERMIT: "Autorisation de transport / de circuler",
  REGISTRATION: "Carte grise",
  SITE_ACCESS_PERMIT: "Autorisation d'accès au site",
  OTHER: "Autre",
};

export const WITHDRAW_REASONS: Record<string, string> = {
  REPLACED: "Remplacé par un nouveau document",
  LOST: "Perdu",
  REVOKED_BY_AUTHORITY: "Retiré par l'autorité",
  ENTRY_ERROR: "Erreur de saisie",
  OTHER: "Autre",
};

// --- Atelier et maintenance (lot 3a) -------------------------------------------------------------------

export const WORK_ORDER_STATUS: Record<string, string> = {
  REQUESTED: "Demandé",
  APPROVED: "Approuvé",
  ASSIGNED: "Assigné",
  IN_PROGRESS: "En cours",
  AWAITING_PARTS: "En attente de pièces",
  QUALITY_CHECK: "Contrôle qualité",
  CLOSED: "Clôturé",
  REJECTED: "Rejeté",
  CANCELLED: "Annulé",
};

export const WORK_ORDER_TONE: Record<string, "ok" | "warn" | "bad" | "neutral"> = {
  REQUESTED: "warn",
  APPROVED: "warn",
  ASSIGNED: "warn",
  IN_PROGRESS: "ok",
  AWAITING_PARTS: "bad",
  QUALITY_CHECK: "ok",
  CLOSED: "neutral",
  REJECTED: "neutral",
  CANCELLED: "neutral",
};

export const WORK_ORDER_PRIORITY: Record<string, string> = {
  CRITICAL: "Critique",
  HIGH: "Haute",
  NORMAL: "Normale",
  LOW: "Basse",
};

export const SYMPTOMS: Record<string, string> = {
  ENGINE: "Moteur",
  BRAKES: "Freinage",
  TYRES: "Pneumatiques",
  HYDRAULICS: "Hydraulique",
  ELECTRICAL: "Électricité",
  TRANSMISSION: "Transmission",
  STEERING: "Direction",
  COOLING: "Refroidissement",
  BODY: "Carrosserie, benne",
  SAFETY_EQUIPMENT: "Équipement de sécurité",
  SERVICE: "Entretien",
  OTHER: "Autre",
};

export const WORK_ORDER_REASONS: Record<string, string> = {
  DUPLICATE: "Doublon",
  NOT_A_FAULT: "Pas de panne constatée",
  OUT_OF_SCOPE: "Hors du périmètre de l'atelier",
  PLAN_CHANGED: "Planning modifié",
  PARTS_ORDERED: "Pièces commandées",
  PARTS_OUT_OF_STOCK: "Pièces en rupture",
  SUPPLIER_DELAY: "Retard fournisseur",
  FAULT_PERSISTS: "Défaut persistant",
  INCOMPLETE_WORK: "Travaux incomplets",
  SAFETY_CONCERN: "Problème de sécurité",
  OTHER: "Autre",
};

export const WORK_ORDER_EVENTS: Record<string, string> = {
  REQUESTED: "Signalement",
  APPROVED: "Approbation",
  REJECTED: "Rejet",
  ASSIGNED: "Assignation",
  STARTED: "Début d'intervention",
  AWAITING_PARTS: "Attente de pièces",
  RESUMED: "Reprise",
  SUBMITTED: "Travaux terminés",
  NOTED: "Compte rendu modifié",
  QC_FAILED: "Contrôle non conforme",
  CLOSED: "Remise en service",
  CANCELLED: "Annulation",
};

// --- HSE (lot HSE-1) ---------------------------------------------------------------------------------

export const HSE_CATEGORY: Record<string, string> = {
  INJURY: "Blessure",
  NEAR_MISS: "Presque-accident",
  VEHICLE_COLLISION: "Collision / accrochage d'engin",
  PROPERTY_DAMAGE: "Dommage matériel",
  ENVIRONMENT: "Atteinte à l'environnement",
  SPILL: "Déversement (carburant, huile…)",
  FIRE: "Incendie / départ de feu",
  UNSAFE_CONDITION: "Situation dangereuse",
  OTHER: "Autre",
};

export const HSE_SEVERITY: Record<string, string> = {
  LOW: "Faible",
  MEDIUM: "Moyenne",
  HIGH: "Élevée",
  CRITICAL: "Critique",
};

export const HSE_SEVERITY_TONE: Record<string, "ok" | "warn" | "bad" | "neutral"> = {
  LOW: "neutral",
  MEDIUM: "warn",
  HIGH: "bad",
  CRITICAL: "bad",
};

export const HSE_STATUS: Record<string, string> = {
  REPORTED: "Déclaré",
  INVESTIGATING: "En enquête",
  CLOSED: "Clôturé",
  CANCELLED: "Annulé",
};

export const HSE_TONE: Record<string, "ok" | "warn" | "bad" | "neutral"> = {
  REPORTED: "warn",
  INVESTIGATING: "warn",
  CLOSED: "ok",
  CANCELLED: "neutral",
};

export const HSE_CANCEL_REASONS: Record<string, string> = {
  DUPLICATE: "Doublon",
  NOT_AN_INCIDENT: "Pas un incident",
  ENTRY_ERROR: "Erreur de saisie",
  OTHER: "Autre",
};

export const HSE_ACTION_STATUS: Record<string, string> = {
  OPEN: "À réaliser",
  DONE: "Réalisée, à vérifier",
  VERIFIED: "Vérifiée",
  CANCELLED: "Annulée",
};

export const HSE_ACTION_TONE: Record<string, "ok" | "warn" | "bad" | "neutral"> = {
  OPEN: "warn",
  DONE: "warn",
  VERIFIED: "ok",
  CANCELLED: "neutral",
};

export const HSE_ACTION_REASONS: Record<string, string> = {
  INEFFECTIVE: "Inefficace",
  INCOMPLETE: "Incomplète",
  NO_LONGER_RELEVANT: "Plus pertinente",
  DUPLICATE: "Doublon",
  OTHER: "Autre",
};

export const HSE_EVENTS: Record<string, string> = {
  REPORTED: "Déclaration",
  INVESTIGATION_STARTED: "Enquête ouverte",
  NOTED: "Enquête mise à jour",
  CLOSED: "Clôture",
  CANCELLED: "Annulation",
  ACTION_ADDED: "Action corrective ajoutée",
  ACTION_COMPLETED: "Action déclarée réalisée",
  ACTION_VERIFIED: "Action vérifiée",
  ACTION_REOPENED: "Action rouverte",
  ACTION_CANCELLED: "Action annulée",
};

// --- Pneumatiques ------------------------------------------------------------------------------------

export const TYRE_STATUS: Record<string, string> = {
  IN_STOCK: "En stock",
  MOUNTED: "Monté",
  IN_REPAIR: "En réparation",
  SCRAPPED: "Mis au rebut",
};

export const TYRE_TONE: Record<string, "ok" | "warn" | "bad" | "neutral"> = {
  IN_STOCK: "neutral",
  MOUNTED: "ok",
  IN_REPAIR: "warn",
  SCRAPPED: "neutral",
};

export const TYRE_CATEGORY: Record<string, string> = {
  STEER: "Directeur",
  DRIVE: "Moteur",
  TRAILER: "Remorque",
  ALL_POSITION: "Toutes positions",
};

export const TYRE_ALERTS: Record<string, string> = {
  TREAD_AT_LIMIT: "Sculpture à la limite de rebut",
  TREAD_LOW: "Sculpture proche de la limite",
  PRESSURE_DEVIATION: "Pression hors tolérance (±10 %)",
  INSPECTION_OVERDUE: "Contrôle en retard (> 30 jours)",
};

export const TYRE_DISMOUNT_REASONS: Record<string, string> = {
  ROTATION: "Permutation",
  WEAR: "Usure",
  DAMAGE: "Dommage",
  PUNCTURE: "Crevaison",
  REPAIR: "Pour réparation",
  VEHICLE_MAINTENANCE: "Maintenance de l'engin",
  OTHER: "Autre",
};

export const TYRE_SCRAP_REASONS: Record<string, string> = {
  WORN_OUT: "Usé",
  IRREPARABLE_DAMAGE: "Dommage irréparable",
  AGE: "Vieillissement",
  OTHER: "Autre",
};

export const TYRE_EVENTS: Record<string, string> = {
  REGISTERED: "Enregistrement",
  MOUNTED: "Montage",
  DISMOUNTED: "Démontage",
  INSPECTED: "Contrôle",
  SENT_TO_REPAIR: "Envoi en réparation",
  REPAIRED: "Retour de réparation",
  RETREADED: "Rechapage",
  SCRAPPED: "Mise au rebut",
};

// --- HSE-2 : inspections -----------------------------------------------------------------------------

export const HSE_TARGET: Record<string, string> = {
  PRE_SHIFT: "Prise de poste",
  VEHICLE: "Engin",
  WORK_AREA: "Zone de travail",
};

export const HSE_ANSWER: Record<string, string> = {
  COMPLIANT: "Conforme",
  NON_COMPLIANT: "Non conforme",
  NOT_APPLICABLE: "Sans objet",
};

export const HSE_RESULT: Record<string, string> = { PASS: "Conforme", FAIL: "Non conforme (critique)" };

// --- Mine : rapports de préparation et revue ---------------------------------------------------

export const MINING_STAGE: Record<string, string> = {
  TECHNICAL: "Étape technique",
  HSE: "Étape HSE",
};

export const MINING_DECISION: Record<string, string> = {
  APPROVED: "Approuvé",
  REJECTED: "Rejeté",
};

export const MINING_DECISION_TONE: Record<string, "ok" | "bad" | "neutral"> = {
  APPROVED: "ok",
  REJECTED: "bad",
};

export const MINING_TOLERANCE_STATUS: Record<string, string> = {
  PROPOSED: "Proposée",
  APPROVED: "Approuvée",
  RETIRED: "Retirée",
};

export const MINING_TOLERANCE_STATUS_TONE: Record<string, "ok" | "bad" | "neutral"> = {
  PROPOSED: "neutral",
  APPROVED: "ok",
  RETIRED: "bad",
};

/** Motif d'affectation, suivi du document concerné quand l'API le transmet (droit de lecture des documents). */
export function issueLabel(issue: { code: string; doc_type?: string | null }): string {
  const text = label(ISSUES, issue.code);
  return issue.doc_type ? `${text} : ${label(DOCUMENT_TYPES, issue.doc_type)}` : text;
}
