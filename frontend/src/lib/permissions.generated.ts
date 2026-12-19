// FICHIER GÉNÉRÉ par scripts/gen_permissions.py depuis backend/app/authz/authz_matrix.yaml.
// Ne pas modifier à la main : relancer le script après tout changement de la matrice.
export const GRANTS = {
  "analytics.fuel.export": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "analytics.maintenance.export": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "analytics.production.export": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "analytics.rotations.export": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "assignment.vehicle_assignment.create": {
    "DISPATCHER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "assignment.vehicle_assignment.end": {
    "DISPATCHER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "assignment.vehicle_assignment.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HR": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "SITE"
    ]
  },
  "assignment.vehicle_assignment.update": {
    "DISPATCHER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "audit.event.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "billing.invoice.manage": {
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ]
  },
  "billing.invoice.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "billing.plan.create": {
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ]
  },
  "billing.plan.list": {
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ]
  },
  "billing.plan.update": {
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ]
  },
  "billing.subscription.manage": {
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ]
  },
  "billing.subscription.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "cost.budget.manage": {
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ]
  },
  "cost.budget.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "cost.labour_rate.manage": {
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ]
  },
  "cost.vehicle.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.indicators.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.location.manage": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "dispatch.location.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.material.manage": {
    "OPS_MANAGER": [
      "TENANT"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "dispatch.material.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.mission.create": {
    "DISPATCHER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.mission.progress": {
    "DISPATCHER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.mission.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.readiness.approve": {
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.readiness.publish": {
    "DIRECTION": [
      "TENANT"
    ]
  },
  "dispatch.readiness.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.readiness.record": {
    "DISPATCHER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.readiness.reject": {
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.weighing.approve": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.weighing.correct": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.weighing.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "dispatch.weighing.record": {
    "DISPATCHER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "finance.revenue.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ]
  },
  "finance.tariff.manage": {
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ]
  },
  "finance.tariff.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "fleet.document.manage": {
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fleet.document.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "fleet.geofence.manage": {
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fleet.geofence.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fleet.gps.history": {
    "AUDITOR": [
      "TENANT"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "fleet.gps.manage": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fleet.gps.share": {
    "DISPATCHER": [
      "SITE"
    ],
    "DRIVER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fleet.gps_alert.manage": {
    "DISPATCHER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "fleet.gps_alert.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "fleet.gps_policy.manage": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fleet.meter.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "fleet.meter.record": {
    "DISPATCHER": [
      "SITE"
    ],
    "MECHANIC": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "SITE"
    ]
  },
  "fleet.meter.reset": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "SITE"
    ]
  },
  "fleet.vehicle.create": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fleet.vehicle.deactivate": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fleet.vehicle.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "fleet.vehicle.update": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fleet.vehicle.update_status": {
    "DISPATCHER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "SITE"
    ]
  },
  "fleet.vehicle_category.manage": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fleet.vehicle_category.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "HR": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "fuel.alert.acknowledge": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.anomaly.manage": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.anomaly.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.issue.decide": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.issue.request": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.meter.record": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.pump.manage": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.purchase.create": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.purchase.decide": {
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.purchase.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.purchase.receive": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.stock.manage": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.stock.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.stock.receive": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.stock.threshold": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.stocktake.record": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "fuel.supplier.manage": {
    "FUEL_MANAGER": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "hse.action.complete": {
    "DISPATCHER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "hse.checklist.manage": {
    "HSE": [
      "TENANT"
    ]
  },
  "hse.incident.manage": {
    "HSE": [
      "TENANT",
      "SITE"
    ]
  },
  "hse.incident.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "hse.incident.report": {
    "DISPATCHER": [
      "SITE"
    ],
    "FUEL_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "hse.inspection.perform": {
    "DISPATCHER": [
      "SITE"
    ],
    "DRIVER": [
      "SITE"
    ],
    "FUEL_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "hse.inspection.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "identity.role.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "identity.role_assignment.create": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "identity.role_assignment.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "identity.role_assignment.revoke": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "identity.session.revoke_any": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "identity.session.revoke_own": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "DRIVER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "HR": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "identity.user.create": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "identity.user.deactivate": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "identity.user.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "HR": [
      "TENANT"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "identity.user.reset_credentials": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "identity.user.reset_mfa": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "identity.user.update": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "identity.user.update_self": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "DRIVER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "HR": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "iot.binding.manage": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "iot.credential.manage": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "iot.manufacturer.create": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "iot.registry.manage": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "iot.registry.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "iot.review.decide": {
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "legal.contract.create": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "legal.contract.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "legal.contract.review": {
    "DIRECTION": [
      "TENANT"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "legal.contract.submit": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "legal.insurance.create": {
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "legal.insurance.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "maintenance.parts.consume": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.parts.issue": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.parts.manage": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.parts.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.parts.receive": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.parts.release": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.parts.reserve": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.preventive.manage": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.preventive.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "MECHANIC": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.reliability.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.tyre.fit": {
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.tyre.manage": {
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.tyre.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.work_order.execute": {
    "MECHANIC": [
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.work_order.manage": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.work_order.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "maintenance.work_order.request": {
    "DISPATCHER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "organization.site.create": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "organization.site.deactivate": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "organization.site.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HR": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "organization.site.update": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "organization.tenant.create": {
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ]
  },
  "organization.tenant.export": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "organization.tenant.list": {
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ]
  },
  "organization.tenant.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "DRIVER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "HR": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "organization.tenant.support": {
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ]
  },
  "organization.tenant.suspend": {
    "PLATFORM_ADMIN": [
      "PLATFORM"
    ]
  },
  "organization.tenant.update": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "partner.performance.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "partner.subcontractor.manage": {
    "OPS_MANAGER": [
      "TENANT"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "partner.subcontractor.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "FINANCE": [
      "TENANT"
    ],
    "HR": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "site.objective.manage": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "site.objective.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "supervision.ai.read": {
    "DIRECTION": [
      "TENANT"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "supervision.cockpit.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "supervision.copilot.ask": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "supervision.quality.configure": {
    "OPS_MANAGER": [
      "TENANT"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "supervision.quality.export": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "supervision.quality.manage": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "supervision.quality.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "supervision.quality.run": {
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "supervision.report.export": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "supervision.report.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "supervision.signal.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FINANCE": [
      "TENANT",
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HR": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "MECHANIC": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "STOREKEEPER": [
      "TENANT",
      "SITE"
    ],
    "TENANT_ADMIN": [
      "TENANT"
    ],
    "WORKSHOP_CHIEF": [
      "TENANT",
      "SITE"
    ]
  },
  "workforce.driver.create": {
    "HR": [
      "TENANT",
      "SITE"
    ]
  },
  "workforce.driver.deactivate": {
    "HR": [
      "TENANT",
      "SITE"
    ]
  },
  "workforce.driver.link_account": {
    "TENANT_ADMIN": [
      "TENANT"
    ]
  },
  "workforce.driver.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "FUEL_MANAGER": [
      "SITE"
    ],
    "HR": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "SITE"
    ]
  },
  "workforce.driver.update": {
    "HR": [
      "TENANT",
      "SITE"
    ]
  },
  "workforce.driver_license.manage": {
    "HR": [
      "TENANT",
      "SITE"
    ]
  },
  "workforce.driver_license.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "HR": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ]
  },
  "workforce.driver_qualification.manage": {
    "HR": [
      "TENANT",
      "SITE"
    ]
  },
  "workforce.driver_qualification.read": {
    "AUDITOR": [
      "TENANT"
    ],
    "DIRECTION": [
      "TENANT"
    ],
    "DISPATCHER": [
      "SITE"
    ],
    "HR": [
      "TENANT",
      "SITE"
    ],
    "HSE": [
      "TENANT",
      "SITE"
    ],
    "OPS_MANAGER": [
      "TENANT",
      "SITE"
    ],
    "WORKSHOP_CHIEF": [
      "SITE"
    ]
  },
  "workforce.driver_qualification.revoke": {
    "HR": [
      "TENANT",
      "SITE"
    ]
  }
} as const satisfies Record<string, Record<string, readonly string[]>>;

export type Permission = keyof typeof GRANTS;
