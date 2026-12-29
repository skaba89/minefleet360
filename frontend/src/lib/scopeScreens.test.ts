import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { MENU_SCREENS, screensHiddenAtScope } from "./scopeScreens";

describe("écrans masqués selon la portée d'attribution (E5)", () => {
  it("un gestionnaire carburant attribué à la société perd ses écrans de site", () => {
    const hidden = screensHiddenAtScope("FUEL_MANAGER", "TENANT", ["TENANT", "SITE"]);
    expect(hidden).toEqual(expect.arrayContaining(["Carburant", "Véhicules", "Conducteurs", "Affectations"]));
    expect(screensHiddenAtScope("FUEL_MANAGER", "SITE", ["TENANT", "SITE"])).toEqual([]);
  });

  it("chef d'atelier, mécanicien et magasinier à la société : écrans réservés au site", () => {
    expect(screensHiddenAtScope("WORKSHOP_CHIEF", "TENANT", ["TENANT", "SITE"])).toEqual(["Conducteurs", "Affectations"]);
    expect(screensHiddenAtScope("MECHANIC", "TENANT", ["TENANT", "SITE"])).toEqual(["Atelier", "Maintenance (préventif)"]);
    expect(screensHiddenAtScope("STOREKEEPER", "TENANT", ["TENANT", "SITE"])).toEqual([
      "Véhicules",
      "Échéances documents",
      "Flotte GPS",
    ]);
  });

  it("dans l'autre sens : HSE et FINANCE attribués à un site perdent des écrans de société", () => {
    expect(screensHiddenAtScope("HSE", "SITE", ["TENANT", "SITE"])).toEqual(["Checklists HSE", "Administration"]);
    expect(screensHiddenAtScope("FINANCE", "SITE", ["TENANT", "SITE"])).toEqual(["Administration"]);
  });

  it("aucun avertissement quand la portée ne change rien", () => {
    expect(screensHiddenAtScope("HR", "SITE", ["TENANT", "SITE"])).toEqual([]);
    expect(screensHiddenAtScope("DIRECTION", "TENANT", ["TENANT"])).toEqual([]);
  });

  it("la liste suit le menu réel (Layout.tsx, et AdminPages.tsx pour canAdminister)", () => {
    const layout = ["src/components/Layout.tsx", "src/pages/AdminPages.tsx"]
      .map((file) => readFileSync(resolve(process.cwd(), file), "utf8"))
      .join("\n");
    for (const screen of MENU_SCREENS) {
      expect(layout, screen.path).toContain(`to: "${screen.path}"`);
      for (const permission of screen.permissions) expect(layout, permission).toContain(`"${permission}"`);
    }
  });
});
