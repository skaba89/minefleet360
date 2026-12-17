import { beforeEach, expect, it } from "vitest";

import {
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
