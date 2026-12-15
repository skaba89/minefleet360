import { describe, expect, it } from "vitest";

import { assertAllowedEntry, enqueue, keptAfterExpiry, listPending, OUTBOX_RETENTION_MS } from "./offline-outbox";

const entry = {
  operationId: "f3d97219-6907-43af-a166-8aa61483e7fe",
  tenantId: "tenant-a",
  userId: "user-a",
  siteId: "site-a",
  endpoint: "/api/v1/work-orders",
  payload: { message: "test" },
  createdAt: "2026-11-01T12:00:00Z",
  status: "pending" as const,
  attempts: 0,
};

describe("outbox désactivée par défaut", () => {
  it("refuse une opération tant que sa route n'est pas autorisée", () => {
    expect(() => assertAllowedEntry(entry)).toThrow("indisponible");
  });

  it("ne persiste rien pour une route non autorisée", async () => {
    await expect(enqueue(entry)).rejects.toThrow("indisponible");
  });

  it("refuse de lire la file sans identité vérifiée", async () => {
    await expect(listPending({ tenantId: "", userId: "user-a", siteId: "site-a" })).rejects.toThrow("incomplète");
    await expect(listPending({ tenantId: "tenant-a", userId: "", siteId: "site-a" })).rejects.toThrow("incomplète");
  });
});

describe("expiration de session", () => {
  const account = { tenantId: "tenant-a", userId: "user-a" };
  const now = Date.parse(entry.createdAt) + 3600_000;

  it("garde tout ce que le serveur n'a pas enregistré, refus compris", () => {
    for (const status of ["pending", "syncing", "rejected"] as const) {
      expect(keptAfterExpiry({ ...entry, status }, account, now), status).toBe(true);
    }
    expect(keptAfterExpiry({ ...entry, status: "synchronized" }, account, now)).toBe(false);
  });

  it("ne garde ni la saisie d'un autre compte ni une saisie déjà tentée trop ancienne", () => {
    expect(keptAfterExpiry(entry, { ...account, userId: "user-b" }, now)).toBe(false);
    expect(keptAfterExpiry(entry, { ...account, tenantId: "tenant-b" }, now)).toBe(false);
    const tried = { ...entry, attempts: 1, errorCode: "NETWORK_ERROR" };
    expect(keptAfterExpiry(tried, account, Date.parse(entry.createdAt) + OUTBOX_RETENTION_MS)).toBe(false);
    // D-DEL-15a : la même saisie, jamais tentée, n'est pas supprimée par l'expiration (voir offlineRetention.test.ts).
    expect(keptAfterExpiry(entry, account, Date.parse(entry.createdAt) + OUTBOX_RETENTION_MS)).toBe(true);
  });
});
