import { expect, it } from "vitest";

import css from "./styles.css?raw";

/** Contrastes WCAG 2.2 AA, calculés sur la vraie feuille de style (docs/DESIGN_SYSTEM.md). */
function color(value: string): string {
  const name = /^--[\w-]+$/.test(value) ? value : null;
  const hex = name ? new RegExp(`${name}:(#[0-9a-f]{3,6})`).exec(css)?.[1] : value;
  if (!hex) throw new Error(`Jeton absent de styles.css : ${value}`);
  return hex.length === 4 ? "#" + [...hex.slice(1)].map((c) => c + c).join("") : hex;
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(color(a)), luminance(color(b))].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

it.each([
  ["--text", "--bg"],
  ["--muted", "--surface"],
  ["--muted", "--bg"],
  ["--muted", "--bad-bg"],
  ["--ok", "--ok-bg"],
  ["--warn", "--warn-bg"],
  ["--bad", "--bad-bg"],
  ["--accent-text", "--accent"],
  ["--accent-text", "--bad"],
  ["--accent", "--bg"],
  ["--nav-muted", "#10243e"],
  ["--placeholder", "--surface"],
  ["--placeholder", "#f1f6fe"],
  ["#ffffff", "--marker-moving"],
  ["#ffffff", "--marker-unknown"],
  ["#ffffff", "--marker-offline"],
])("texte %s sur %s : au moins 4,5:1", (fg, bg) => {
  expect(contrast(fg, bg)).toBeGreaterThanOrEqual(4.5);
});

it.each([
  ["--field-border", "--surface"],
  ["--field-border", "--bg"],
  ["--focus", "--bg"],
  ["--focus", "#0d283b"],
])("contour %s sur %s : au moins 3:1", (fg, bg) => {
  expect(contrast(fg, bg)).toBeGreaterThanOrEqual(3);
});

const sources = import.meta.glob<string>("./**/*.tsx", { query: "?raw", import: "default", eager: true });
const screens = Object.entries(sources).filter(([path]) => !path.includes(".test."));

it("n'utilise aucune classe absente de la feuille de style", () => {
  // Repères sans style propre ; LoginPage porte sa propre feuille (préfixe « lm- »).
  const hooks = new Set(["data-loading", "live-fleet", "login-mine"]);
  const missing = screens.flatMap(([path, source]) =>
    [...source.matchAll(/className="([^"]+)"/g)]
      .flatMap((m) => m[1]!.split(/\s+/))
      .filter((name) => !name.startsWith("lm-") && !hooks.has(name) && !new RegExp(`\\.${name}(?![\\w-])`).test(css))
      .map((name) => `${path} : ${name}`));
  expect(screens.length).toBeGreaterThan(50);
  expect(missing).toEqual([]);
});

it("affiche chaque message d'erreur écrit à la main avec le style partagé", () => {
  // IoTRegistryPage : écart connu, fichier réservé à P01/P04 (docs/qa/DESIGN_SYSTEM_AUDIT_P09A.md).
  const unstyled = screens
    .filter(([path, source]) => !path.endsWith("/IoTRegistryPage.tsx") && /<p role="alert">/.test(source))
    .map(([path]) => path);
  expect(unstyled).toEqual([]);
});

it("n'utilise aucun emoji ni pictogramme Unicode à la place d'une icône SVG", () => {
  const found = screens.filter(([, source]) => /[\u2600-\u27BF\u2B00-\u2BFF]|\p{Extended_Pictographic}/u.test(source.replace(/[©®™↔]/g, "")));
  expect(found.map(([path]) => path)).toEqual([]);
});

it("n'utilise aucun jeton non défini", () => {
  const defined = new Set([...css.matchAll(/(--[\w-]+):/g)].map((m) => m[1]));
  const used = [...css.matchAll(/var\((--[\w-]+)/g)].map((m) => m[1]);
  expect(used.length).toBeGreaterThan(0);
  expect(used.filter((name) => !defined.has(name))).toEqual([]);
});
