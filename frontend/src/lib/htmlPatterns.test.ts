import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, it } from "vitest";

// P13-12 : les navigateurs compilent l'attribut HTML `pattern` avec le drapeau « v ». Dans ce mode, « - » littéral et
// « / » doivent être échappés dans une classe ; sinon le motif est rejeté (« Invalid regular expression ») et
// silencieusement ignoré : le contrôle de format disparaît sans erreur visible.
function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.tsx$/.test(entry.name) && !entry.name.includes(".test.") ? [path] : [];
  });
}

it("chaque attribut pattern des écrans est une expression valide en mode « v »", () => {
  const found: string[] = [];
  const invalid: string[] = [];
  for (const file of sources(join(process.cwd(), "src"))) {
    for (const match of readFileSync(file, "utf8").matchAll(/pattern="([^"]*)"/g)) {
      found.push(match[1]!);
      try {
        new RegExp(`^(?:${match[1]})$`, "v");
      } catch {
        invalid.push(`${file} : ${match[1]}`);
      }
    }
  }
  expect(found.length).toBeGreaterThan(5);
  expect(invalid).toEqual([]);
});
