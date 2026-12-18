import { beforeEach, describe, expect, it } from "vitest";

import {
  applyStoredThemeToDocument,
  ENTERPRISE_THEME_STORAGE_KEY,
  isEnterpriseTheme,
  loadEnterpriseTheme,
  resolveEnterpriseTheme,
  saveEnterpriseTheme,
} from "./enterpriseTheme";

beforeEach(() => localStorage.clear());

it("respects explicit theme preferences", () => {
  expect(resolveEnterpriseTheme("light", true)).toBe("light");
  expect(resolveEnterpriseTheme("dark", false)).toBe("dark");
});

it("follows the system only in automatic mode", () => {
  expect(resolveEnterpriseTheme("system", true)).toBe("dark");
  expect(resolveEnterpriseTheme("system", false)).toBe("light");
});

it("thème clair par défaut, sans rien écrire", () => {
  expect(loadEnterpriseTheme()).toBe("light");
  expect(localStorage.getItem(ENTERPRISE_THEME_STORAGE_KEY)).toBeNull();
});

it.each(["light", "dark", "system"] as const)("mémorise puis relit la préférence %s", (preference) => {
  expect(saveEnterpriseTheme(preference)).toBe(true);
  expect(localStorage.getItem(ENTERPRISE_THEME_STORAGE_KEY)).toBe(preference);
  expect(loadEnterpriseTheme()).toBe(preference);
});

it.each(["", "Dark", "sombre", "auto", "null", '"dark"', "dark "])("valeur invalide %j : thème clair et valeur effacée", (value) => {
  localStorage.setItem(ENTERPRISE_THEME_STORAGE_KEY, value);
  expect(loadEnterpriseTheme()).toBe("light");
  expect(localStorage.getItem(ENTERPRISE_THEME_STORAGE_KEY)).toBeNull();
});

it("n'écrit jamais une valeur hors liste", () => {
  expect(saveEnterpriseTheme("purple" as never)).toBe(false);
  expect(localStorage.getItem(ENTERPRISE_THEME_STORAGE_KEY)).toBeNull();
  expect(isEnterpriseTheme("dark")).toBe(true);
  expect(isEnterpriseTheme(undefined)).toBe(false);
});

it("stockage refusé ou absent : thème clair, aucune exception", () => {
  const refusing = {
    getItem: () => { throw new Error("SecurityError"); },
    setItem: () => { throw new Error("QuotaExceededError"); },
    removeItem: () => { throw new Error("SecurityError"); },
  };
  expect(loadEnterpriseTheme(refusing)).toBe("light");
  expect(saveEnterpriseTheme("dark", refusing)).toBe(false);
  expect(loadEnterpriseTheme(null)).toBe("light");
  expect(saveEnterpriseTheme("dark", null)).toBe(false);
});

// P11-20 : thème posé sur <html> avant le premier rendu (écran de chargement), clair = aucun attribut.
describe("applyStoredThemeToDocument", () => {
  const memory = (value: string | null) => ({ getItem: () => value, setItem: () => undefined, removeItem: () => undefined });
  it("pose le thème sombre mémorisé, ou « Système » sur un système sombre", () => {
    const root = document.createElement("html");
    expect(applyStoredThemeToDocument(root, memory("dark"), false)).toBe("dark");
    expect(root.dataset.enterpriseTheme).toBe("dark");
    const system = document.createElement("html");
    expect(applyStoredThemeToDocument(system, memory("system"), true)).toBe("dark");
    expect(system.dataset.enterpriseTheme).toBe("dark");
  });
  it("thème clair, absent, invalide ou stockage refusé : aucun attribut", () => {
    for (const storage of [memory("light"), memory(null), memory("violet"), null]) {
      const root = document.createElement("html");
      expect(applyStoredThemeToDocument(root, storage, false)).toBe("light");
      expect(root.dataset.enterpriseTheme).toBeUndefined();
    }
  });
});
