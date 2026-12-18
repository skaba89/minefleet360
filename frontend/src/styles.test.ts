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

/** P8-18 : jetons du thème sombre, lus dans le bloc `[data-enterprise-theme=dark] {` de la vraie feuille. */
const darkBlock = /\n\[data-enterprise-theme=dark\] \{([^}]+)\}/.exec(css)?.[1] ?? "";
const mapBlock = /\[data-enterprise-theme=dark\] \.maplibregl-map \{([^}]+)\}/.exec(css)?.[1] ?? "";
function token(block: string, value: string): string {
  if (!value.startsWith("--")) return value;
  const hex = new RegExp(`${value}:(#[0-9a-f]{3,6})`).exec(block)?.[1];
  if (!hex) throw new Error(`Jeton sombre absent : ${value}`);
  return hex;
}
const darkContrast = (fg: string, bg: string, block = darkBlock) => contrast(token(block, fg), token(block, bg));

it("le thème sombre redéfinit tous les jetons de couleur du thème clair (sauf la barre latérale, déjà sombre)", () => {
  const root = /:root \{([^}]+)\}/.exec(css)![1]!;
  const light = [...root.matchAll(/(--[\w-]+):#/g)].map((m) => m[1]!).filter((name) => name !== "--nav-muted");
  const missing = light.filter((name) => !new RegExp(`${name}:#`).test(darkBlock));
  expect(light.length).toBeGreaterThan(30);
  expect(missing).toEqual([]);
  expect(darkBlock).toContain("color-scheme:dark");
});

it.each([
  ["--text", "--bg"],
  ["--text", "--surface"],
  ["--text", "--hover-bg"],
  ["--muted", "--surface"],
  ["--muted", "--bg"],
  ["--muted", "--bad-bg"],
  ["--muted", "--table-head-bg"],
  ["--muted", "--row-hover"],
  ["--table-head-text", "--table-head-bg"],
  ["--badge-neutral", "--line-soft"],
  ["--ok", "--ok-bg"],
  ["--warn", "--warn-bg"],
  ["--bad", "--bad-bg"],
  ["--ok", "--surface"],
  ["--warn", "--surface"],
  ["--bad", "--surface"],
  ["--accent-text", "--accent"],
  ["--accent-text", "--accent-hover"],
  ["--on-danger", "--bad"],
  ["--accent", "--bg"],
  ["--accent", "--surface"],
  ["--link", "--surface"],
  ["--chart-axis", "--surface"],
  ["--placeholder", "--surface"],
  ["--placeholder", "--field-bg-soft"],
])("sombre : texte %s sur %s au moins 4,5:1", (fg, bg) => {
  expect(darkContrast(fg, bg)).toBeGreaterThanOrEqual(4.5);
});

it.each([
  ["--field-border", "--surface"],
  ["--field-border", "--bg"],
  ["--field-border", "--field-bg-soft"],
  ["--focus", "--bg"],
  ["--focus", "--surface"],
  ["--focus", "#0d283b"],
  ["--chart-blue", "--surface"],
  ["--chart-green", "--surface"],
  // Liste des engins d'un regroupement (hors carte) : contour d'état sur fond sombre.
  ["--marker-moving", "--surface"],
  ["--marker-unknown", "--surface"],
  ["--marker-offline", "--surface"],
  ["--marker-stopped", "--surface"],
  // Couleurs des graphiques encore écrites dans les .tsx (FleetDashboard, WheelHistoryChart).
  ["#18b878", "--surface"],
  ["#ffad26", "--surface"],
  ["#6685ad", "--surface"],
  ["#ef5665", "--surface"],
  ["#1784ef", "--surface"],
  ["#0877ee", "--surface"],
])("sombre : contour ou graphique %s sur %s au moins 3:1", (fg, bg) => {
  expect(darkContrast(fg, bg)).toBeGreaterThanOrEqual(3);
});

it.each([
  ["--marker-moving", "#ffffff"],
  ["--marker-unknown", "#ffffff"],
  ["--marker-offline", "#ffffff"],
  ["--focus", "#eef1f4"],
])("sombre, carte au fond clair : %s sur %s au moins 3:1", (fg, bg) => {
  expect(darkContrast(fg, bg, mapBlock)).toBeGreaterThanOrEqual(3);
});

/** P9-24 : bloc des corrections résiduelles, de son titre à la fin de la feuille. */
const residualBlock = css.slice(css.indexOf("/* P9-24 — Corrections résiduelles"));

it("P9-24 : les corrections résiduelles n'écrivent aucune couleur en dur (jetons, même règle en clair et en sombre)", () => {
  expect(residualBlock.length).toBeGreaterThan(500);
  const colors = residualBlock.replace(/\/\*[\s\S]*?\*\//g, "").match(/#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(/gi) ?? [];
  expect(colors).toEqual([]);
});

it("P9-24 : en-tête jusqu'à 900 px en trois rangées, cibles tactiles de 44 px", () => {
  const header = /@media \(max-width:900px\) \{\n  \.shell \.topbar \{ row-gap:0;([\s\S]*?)\n\}/.exec(residualBlock)?.[1] ?? "";
  // Retour à la ligne forcé avant le site, puis site et thème sur la même rangée, compte en dernier.
  expect(header).toMatch(/\.shell \.topbar::before \{ content:""; order:2; flex-basis:100%/);
  expect(header).toMatch(/\.shell \.site-picker \{ order:3; flex:1 1 0;/);
  expect(header).toMatch(/\.shell \.theme-picker \{ order:4; flex:0 0 auto;/);
  expect(header).toMatch(/\.shell \.menu-toggle,\.shell \.notification-link \{ min-width:44px; min-height:44px; \}/);
  expect(residualBlock).toMatch(/@media \(pointer:coarse\) and \(min-width:701px\) \{\n  button,select,textarea,input:not\(\[type=checkbox\]\):not\(\[type=radio\]\) \{ min-height:44px; \}/);
});

it("P9-24 : un tableau qui tient dans son cadre reprend la pleine largeur ; l'initiale ne reste pas seule", () => {
  expect(residualBlock).toMatch(/@media \(max-width:1180px\) \{ table\.table-fits \{ display:table; \} \}/);
  // Le nom est masqué jusqu'à 1180 px (règle d'origine) : l'initiale l'est sur la même plage.
  expect(css).toMatch(/@media \(max-width:1180px\) \{[^\n]*\.user-name \{ display:none; \}/);
  expect(residualBlock).toMatch(/@media \(max-width:1180px\) \{ \.shell \.user-avatar \{ display:none; \} \}/);
});

it("P9-24 : au-delà de 900 px, la barre passe à la ligne plutôt que de couper les liens du compte", () => {
  const wide = /@media \(min-width:901px\) \{([\s\S]*?)\n\}/.exec(css)?.[1] ?? "";
  expect(wide).toMatch(/\.shell \{ grid-template-rows:minmax\(66px,auto\) minmax\(0,1fr\); \}/);
  expect(wide).toMatch(/\.shell \.topbar \{ flex-wrap:wrap;/);
  expect(wide).toMatch(/\.shell \.user a,\.shell \.user button \{ white-space:nowrap; \}/);
});

/** P11-20 : bloc de finalisation, de son titre à la fin de la feuille (compris dans le contrôle « sans couleur » P9-24). */
const finalBlock = css.slice(css.indexOf("/* P11-20 — Finalisation du design premium"));

it("P11-20 : pages publiques hors connexion toujours sur les jetons sombres mesurés, fond « nuit minière »", () => {
  expect(finalBlock.length).toBeGreaterThan(500);
  expect(css).toMatch(/\n\.login,\n\[data-enterprise-theme=dark\] \{/);
  expect(finalBlock).toMatch(/\.login \{ color:var\(--text\); background:linear-gradient\(180deg,var\(--night-veil\),var\(--night-veil-deep\)\),var\(--night-base\) url\('\/assets\/login-mine\.webp'\)/);
  // Texte de la carte : jetons sombres déjà mesurés ; titre sur la surface de la carte.
  expect(darkContrast("--text", "--surface")).toBeGreaterThanOrEqual(4.5);
  expect(darkContrast("--link", "--surface")).toBeGreaterThanOrEqual(4.5);
  expect(darkContrast("--bad", "--bad-bg")).toBeGreaterThanOrEqual(4.5);
  expect(darkContrast("--ok", "--ok-bg")).toBeGreaterThanOrEqual(4.5);
});

it("P11-20 : écran de chargement centré, aux jetons du thème, sans animation si l'utilisateur la refuse", () => {
  expect(finalBlock).toMatch(/#root > p\.center\[role=status\] \{ min-height:100vh;[^}]*color:var\(--muted\); \}/);
  expect(finalBlock).toMatch(/@media \(prefers-reduced-motion:no-preference\) \{\n  #root > p\.center\[role=status\]::before \{ animation:/);
  expect(darkContrast("--muted", "--bg")).toBeGreaterThanOrEqual(4.5);
  expect(contrast("--muted", "--bg")).toBeGreaterThanOrEqual(4.5);
  // L'indicateur (contour non textuel) se distingue du fond dans les deux thèmes.
  expect(contrast("--accent", "--bg")).toBeGreaterThanOrEqual(3);
  expect(darkContrast("--accent", "--bg")).toBeGreaterThanOrEqual(3);
});

it("P11-20 : cibles tactiles de 44 px des cockpits et de la qualité des données ; définitions des rapports à la ligne", () => {
  const touch = /@media \(pointer:coarse\) \{\n  \.metric-card details > summary([\s\S]*?)\n\}/.exec(finalBlock)?.[0] ?? "";
  expect(touch).toMatch(/\.metric-card details > summary \{ min-height:44px;/);
  expect(touch).toMatch(/\.metric-card a \{ display:inline-flex; align-items:center; min-height:44px; \}/);
  expect(touch).toMatch(/\.quality-check a \{ min-height:44px; \}/);
  expect(finalBlock).toMatch(/section\[data-section\] > \.table-scroll td:last-child \{ white-space:normal;/);
  // Toute taille d'écran : cibles d'au moins 24 px (WCAG 2.5.8) pour le résumé et le lien des cartes de cockpit.
  expect(finalBlock).toMatch(/\n\.metric-card details > summary \{ min-height:32px;/);
  expect(finalBlock).toMatch(/\n\.metric-card div > a \{ display:inline-flex; align-items:center; min-height:32px; \}/);
});
