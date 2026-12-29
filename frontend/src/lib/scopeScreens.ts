import { GRANTS, type Permission } from "./permissions.generated";

/**
 * Écrans du menu (Layout.tsx) et permissions qui les ouvrent (« au moins une »). Le menu appelle `can()` sans site :
 * une attribution de rôle à une portée que la permission n'accorde pas au rôle masque l'écran (écart E5 de la
 * recette du 28-12). Copie contrôlée contre Layout.tsx et AdminPages.tsx par scopeScreens.test.ts.
 */
export const MENU_SCREENS: readonly { path: string; label: string; permissions: readonly Permission[] }[] = [
  { path: "/tour-de-controle", label: "Tour de contrôle", permissions: ["supervision.signal.read"] },
  { path: "/vehicules", label: "Véhicules", permissions: ["fleet.vehicle.read"] },
  { path: "/vehicules/echeances", label: "Échéances documents", permissions: ["fleet.document.read"] },
  { path: "/flotte-gps", label: "Flotte GPS", permissions: ["fleet.vehicle.read"] },
  { path: "/flotte-gps/zones", label: "Zones GPS", permissions: ["fleet.geofence.read"] },
  { path: "/flotte-gps/alertes", label: "Alertes GPS", permissions: ["fleet.gps_alert.read"] },
  { path: "/mon-suivi", label: "Mon partage GPS", permissions: ["fleet.gps.share"] },
  { path: "/conducteurs", label: "Conducteurs", permissions: ["workforce.driver.read"] },
  { path: "/affectations", label: "Affectations", permissions: ["assignment.vehicle_assignment.read"] },
  { path: "/missions", label: "Missions", permissions: ["dispatch.mission.read"] },
  { path: "/atelier", label: "Atelier", permissions: ["maintenance.work_order.read"] },
  { path: "/atelier/fiabilite", label: "Fiabilité parc", permissions: ["maintenance.reliability.read"] },
  { path: "/maintenance", label: "Maintenance (préventif)", permissions: ["maintenance.preventive.read"] },
  {
    path: "/carburant",
    label: "Carburant",
    permissions: [
      "fuel.stock.read",
      "fuel.stock.manage",
      "fuel.issue.request",
      "fuel.stocktake.record",
      "fuel.stock.threshold",
      "fuel.purchase.read",
      "fuel.purchase.create",
    ],
  },
  { path: "/iot", label: "Équipements IoT", permissions: ["iot.registry.read"] },
  { path: "/pneus", label: "Pneus", permissions: ["maintenance.tyre.read"] },
  { path: "/pieces", label: "Pièces", permissions: ["maintenance.parts.read"] },
  {
    path: "/hse",
    label: "Sécurité (HSE)",
    permissions: [
      "hse.incident.read",
      "hse.incident.report",
      "hse.inspection.perform",
    ],
  },
  {
    path: "/hse/inspections",
    label: "Inspections HSE",
    permissions: [
      "hse.inspection.read",
      "hse.inspection.perform",
    ],
  },
  { path: "/hse/checklists", label: "Checklists HSE", permissions: ["hse.checklist.manage"] },
  { path: "/pesees", label: "Pesées", permissions: ["dispatch.weighing.read"] },
  { path: "/mine", label: "Revue minière", permissions: ["dispatch.readiness.read"] },
  { path: "/juridique", label: "Contrats & assurances", permissions: ["legal.contract.read", "legal.insurance.read"] },
  { path: "/couts", label: "Coût complet", permissions: ["cost.vehicle.read"] },
  { path: "/cockpits", label: "Cockpits", permissions: ["supervision.cockpit.read"] },
  { path: "/rapports", label: "Rapports", permissions: ["supervision.report.read"] },
  { path: "/copilote", label: "Copilote", permissions: ["supervision.copilot.ask"] },
  { path: "/pilotage-ia", label: "Pilotage IA", permissions: ["supervision.ai.read"] },
  { path: "/indicateurs", label: "Indicateurs", permissions: ["dispatch.indicators.read"] },
  { path: "/qualite-donnees", label: "Qualité des données", permissions: ["supervision.quality.read"] },
  {
    path: "/administration",
    label: "Administration",
    permissions: [
      "organization.site.create",
      "identity.user.read",
      "audit.event.read",
      "dispatch.location.manage",
      "dispatch.material.manage",
      "partner.subcontractor.read",
    ],
  },
];

function opens(permissions: readonly Permission[], role: string, scope: string): boolean {
  return permissions.some((p) => {
    const rule: Partial<Record<string, readonly string[]>> = GRANTS[p];
    return (rule[role] ?? []).includes(scope);
  });
}

/** Écrans que le rôle aurait à une autre de ses portées autorisées, mais pas à `scope`. */
export function screensHiddenAtScope(role: string, scope: string, allowedScopes: readonly string[]): string[] {
  const others = allowedScopes.filter((s) => s !== scope);
  return MENU_SCREENS.filter(
    (screen) => !opens(screen.permissions, role, scope) && others.some((o) => opens(screen.permissions, role, o)),
  ).map((screen) => screen.label);
}
