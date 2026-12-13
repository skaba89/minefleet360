import { expect, it } from "vitest";

import { responsibleText } from "./controlTower";

const text = (source: string, status: string, user_id: string | null = null, display_name: string | null = null) =>
  responsibleText({ source, responsible: { status, user_id, display_name } } as Parameters<typeof responsibleText>[0], "moi");

it("parle de prise en compte pour les alertes sans désignation, et garde les autres libellés", () => {
  for (const source of ["GPS_ALERT", "FUEL_STOCK_ALERT"]) {
    expect(text(source, "UNASSIGNED")).toBe("Personne ne l'a encore prise en compte");
    expect(text(source, "ASSIGNED", "u2")).toBe("Prise en compte par une autre personne");
    expect(text(source, "ASSIGNED", "moi")).toBe("Vous");
  }
  expect(text("WORK_ORDER", "UNASSIGNED")).toBe("Aucun responsable désigné");
  expect(text("WORK_ORDER", "ASSIGNED", "u2", "Mécanicien Fictif")).toBe("Mécanicien Fictif");
  expect(text("WHEEL_REVIEW", "ASSIGNED", "u2")).toBe("Désigné (voir le module)");
});
