/** Préférence de thème (clair, sombre, système) et palette sombre de référence. */
export type EnterpriseTheme = "light" | "dark" | "system";

/** Clé dédiée, préférence d'appareil (aucune donnée personnelle) ; valeur validée à la lecture. */
export const ENTERPRISE_THEME_STORAGE_KEY = "minefleet-theme-v1";

export function resolveEnterpriseTheme(preference: EnterpriseTheme, systemDark: boolean): "light" | "dark" {
  return preference === "system" ? (systemDark ? "dark" : "light") : preference;
}

export function isEnterpriseTheme(value: unknown): value is EnterpriseTheme {
  return value === "light" || value === "dark" || value === "system";
}

type ThemeStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

function defaultStorage(): ThemeStorage | null {
  try {
    return typeof window !== "undefined" ? window.localStorage : null;
  } catch {
    // Stockage refusé (navigation privée stricte, politique du navigateur) : thème clair, rien n'échoue.
    return null;
  }
}

/** Préférence mémorisée ; « light » si absente, illisible ou invalide (valeur invalide effacée). */
export function loadEnterpriseTheme(storage: ThemeStorage | null = defaultStorage()): EnterpriseTheme {
  if (!storage) return "light";
  try {
    const stored = storage.getItem(ENTERPRISE_THEME_STORAGE_KEY);
    if (stored === null) return "light";
    if (isEnterpriseTheme(stored)) return stored;
    storage.removeItem(ENTERPRISE_THEME_STORAGE_KEY);
  } catch {
    // Lecture impossible : on garde le thème clair validé.
  }
  return "light";
}

/** Mémorise la préférence ; une valeur hors liste n'est jamais écrite. Renvoie false si le stockage refuse. */
export function saveEnterpriseTheme(preference: EnterpriseTheme, storage: ThemeStorage | null = defaultStorage()): boolean {
  if (!storage || !isEnterpriseTheme(preference)) return false;
  try {
    storage.setItem(ENTERPRISE_THEME_STORAGE_KEY, preference);
    return true;
  } catch {
    return false;
  }
}

/** Palette sombre de référence ; les jetons CSS de `[data-enterprise-theme=dark]` (styles.css) en dérivent. */
export const DARK_ENTERPRISE_PALETTE = {
  background: "#0d1828",
  surface: "#16263a",
  text: "#eef4fa",
  muted: "#b8c9dd",
  border: "#40556d",
  accent: "#8bc4ff",
  focus: "#e8c17a",
  positive: "#77e3ac",
  warning: "#ffd080",
  danger: "#ff9fa9",
} as const;
