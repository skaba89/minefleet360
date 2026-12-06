/** Theme preference and palette foundation. No persistence or DOM mutation. */
export type EnterpriseTheme = "light" | "dark" | "system";

export function resolveEnterpriseTheme(preference: EnterpriseTheme, systemDark: boolean): "light" | "dark" {
  return preference === "system" ? (systemDark ? "dark" : "light") : preference;
}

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
