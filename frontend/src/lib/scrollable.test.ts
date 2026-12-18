import { afterEach, expect, it, vi } from "vitest";

import { fitTables, markScrollable, watchScrollable } from "./scrollable";

afterEach(() => document.body.replaceChildren());

/** jsdom ne calcule pas la mise en page : dimensions simulées. */
function page(scrollWidth: number, content = "<tr><td>x</td></tr>") {
  const main = document.createElement("main");
  main.innerHTML = `<table style="overflow-x:auto"><tbody>${content}</tbody></table>`;
  document.body.append(main);
  const table = main.querySelector("table")!;
  const size = (width: number) => Object.defineProperty(table, "scrollWidth", { value: width, configurable: true });
  Object.defineProperty(table, "clientWidth", { value: 300, configurable: true });
  size(scrollWidth);
  return { main, table, size };
}

it("rend atteignable un tableau qui déborde, puis le retire quand il tient", () => {
  const { main, table, size } = page(600);
  markScrollable(main);
  expect(table.getAttribute("tabindex")).toBe("0");
  size(300);
  markScrollable(main);
  expect(table.hasAttribute("tabindex")).toBe(false);
});

it("n'ajoute pas d'arrêt si le tableau contient déjà un lien", () => {
  const { main, table } = page(600, '<tr><td><a href="/x">x</a></td></tr>');
  markScrollable(main);
  expect(table.hasAttribute("tabindex")).toBe(false);
});

it("compte un tableau dont les seuls boutons sont désactivés", () => {
  const { main, table } = page(600, "<tr><td><button disabled>x</button></td></tr>");
  markScrollable(main);
  expect(table.tabIndex).toBe(0);
});

it("ne retire pas le focus d'une zone en cours de lecture", () => {
  const { main, table, size } = page(600);
  markScrollable(main);
  table.focus();
  size(300);
  markScrollable(main);
  expect(document.activeElement).toBe(table);
  expect(table.tabIndex).toBe(0);
});

it("suit le contenu chargé ensuite, jusqu'au démontage", async () => {
  const { main, table } = page(600);
  const stop = watchScrollable(main)!;
  await vi.waitFor(() => expect(table.getAttribute("tabindex")).toBe("0"));
  table.tBodies[0]!.innerHTML = '<tr><td><a href="/x">x</a></td></tr>';
  await vi.waitFor(() => expect(table.hasAttribute("tabindex")).toBe(false));
  stop();
  table.tBodies[0]!.innerHTML = "<tr><td>x</td></tr>";
  await new Promise((resolve) => setTimeout(resolve, 60));
  expect(table.hasAttribute("tabindex")).toBe(false);
});

it("P9-24 : un tableau qui tient dans son cadre passe en pleine largeur, et en sort dès qu'il déborde", () => {
  const { main, table, size } = page(280);
  markScrollable(main);
  expect(table.classList.contains("table-fits")).toBe(true);
  // Mesure faite sans la classe (affichage bloc) : un contenu devenu trop large rend le défilement interne.
  size(600);
  markScrollable(main);
  expect(table.classList.contains("table-fits")).toBe(false);
  expect(table.getAttribute("tabindex")).toBe("0");
  size(300);
  fitTables(main);
  expect(table.classList.contains("table-fits")).toBe(true);
});
