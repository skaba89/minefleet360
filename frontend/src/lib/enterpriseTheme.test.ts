import { expect, it } from "vitest";

import { resolveEnterpriseTheme } from "./enterpriseTheme";

it("respects explicit theme preferences", () => {
  expect(resolveEnterpriseTheme("light", true)).toBe("light");
  expect(resolveEnterpriseTheme("dark", false)).toBe("dark");
});

it("follows the system only in automatic mode", () => {
  expect(resolveEnterpriseTheme("system", true)).toBe("dark");
  expect(resolveEnterpriseTheme("system", false)).toBe("light");
});
