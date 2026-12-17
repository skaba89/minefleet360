import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { Fact } from "./forms";

afterEach(() => cleanup());

const value = (container: HTMLElement) => container.querySelector("dd")?.textContent;

// P8-18 : la fiche mission affichait « Échéance » sans valeur (parties conditionnelles toutes vides).
it("affiche un tiret quand toutes les parties de la valeur sont vides", () => {
  const due: string | null = null;
  const overdue = false;
  const { container } = render(
    <dl>
      <Fact label="Échéance">
        {due}
        {overdue && <span> (dépassée)</span>}
      </Fact>
    </dl>,
  );
  expect(value(container)).toBe("—");
});

it("conserve les valeurs nulles numériques et le texte présent", () => {
  const { container, rerender } = render(<dl><Fact label="Rotations">{0}</Fact></dl>);
  expect(value(container)).toBe("0");
  rerender(<dl><Fact label="Échéance">{"17/12/2026 08:47"}{false}</Fact></dl>);
  expect(value(container)).toBe("17/12/2026 08:47");
  rerender(<dl><Fact label="Motif">{undefined}</Fact></dl>);
  expect(value(container)).toBe("—");
});
