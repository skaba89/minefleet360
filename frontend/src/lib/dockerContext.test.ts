import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

/**
 * L'image Web exécute `npm run build` (`tsc --noEmit`) sur le contexte filtré par `.dockerignore`.
 * Un dossier de tests compilé par `tsconfig.json` mais copié dans l'image peut importer un dossier exclu
 * (cas de `e2e-demo` → `e2e`) : la CI passe sur le dépôt complet, l'image échoue. Tout dossier de tests
 * de bout en bout inclus par `tsconfig.json` doit donc être exclu de l'image.
 */
describe("contexte de construction de l'image Web", () => {
  const read = (name: string) =>
    readFileSync(resolve(process.cwd(), name), "utf8");
  const ignored = new Set(
    read(".dockerignore")
      .split("\n")
      .map((line) => line.trim().replace(/\/$/, ""))
      .filter((line) => line && !line.startsWith("#")),
  );
  const include: string[] = JSON.parse(read("tsconfig.json")).include;

  it("exclut de l'image chaque dossier e2e compilé par tsconfig", () => {
    const e2eDirs = include.filter((entry) => /^e2e/.test(entry));
    expect(e2eDirs.length).toBeGreaterThan(0);
    for (const dir of e2eDirs) expect(ignored, dir).toContain(dir);
  });
});
