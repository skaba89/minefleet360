/**
 * Synchronisation PWA de bout en bout dans le module réel (file IndexedDB factice en mémoire, client API réel, fetch
 * simulé) : clé d'idempotence stable entre rejeux, `Retry-After`, horloge corrigée, stockage plein, base ouverte par
 * une version plus récente. Émulation seulement : un quota réel d'appareil Android n'est pas reproduit.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "../api/client";
import { defaultSyncDeps, queueIncident, syncAccount, type SyncDeps } from "./hseOfflineSync";
import { listForAccount, updateEntry } from "./offline-outbox";
import type { LockManagerLike } from "./offline-sync-lock";
import { fakeIndexedDb, fakeRows, installFakeIndexedDb, seedFakeDatabase } from "./offlineTestIndexedDb";

const USER = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";
const SITE = "c1c1c1c1-0000-4000-8000-000000000001";
const account = { tenantId: "societe-gamma", userId: USER };
const DB = "minefleet-field-outbox-v1";
const NOW = Date.parse("2026-12-15T08:00:00Z");

function fakeJwt(sub: string): string {
  const part = (value: object) => btoa(JSON.stringify(value)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return `${part({ alg: "HS256", typ: "JWT" })}.${part({ sub, tid: "tenant", sid: "session", typ: "access" })}.signature`;
}

function incident(title: string) {
  return {
    site_id: SITE,
    category: "NEAR_MISS",
    severity: "LOW",
    title,
    description: "Constat fictif.",
    occurred_at: "2026-12-15T07:00:00.000Z",
    location_note: null,
    vehicle_id: null,
    injured_count: 0,
    lost_time: false,
    immediate_actions: null,
  } as Parameters<typeof queueIncident>[1];
}

function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
}

const busy = (headers: Record<string, string> = {}) =>
  json(503, { code: "SERVICE_BUSY", message_fr: "Service occupé", details: null, request_id: null }, headers);
const created = (n: number) => json(201, { hse_incident_id: `srv-${n}`, reference: `HSE-00000${n}` });

const locks: LockManagerLike = { request: async (name, _options, callback) => callback({ name }) };

let uninstall: () => void = () => undefined;
const fetchMock = vi.fn<typeof fetch>();
const clock = { now: NOW };
const deps = (): SyncDeps => ({ ...defaultSyncDeps, locks, now: () => clock.now });
const keysSent = () =>
  fetchMock.mock.calls.map(([, init]) => (init?.headers as Record<string, string> | undefined)?.["Idempotency-Key"]);

/** Stockage plein : chaque écriture des transactions en écriture échoue avec `QuotaExceededError`. */
function fillStorage(): () => void {
  const scope = globalThis as Record<string, unknown>;
  const real = scope.indexedDB as typeof fakeIndexedDb;
  scope.indexedDB = {
    open(name: string, version?: number) {
      const request = real.open(name, version);
      let db: { transaction: (names: string | string[], mode?: string) => unknown } | undefined;
      Object.defineProperty(request, "result", {
        configurable: true,
        get: () => db,
        set: (value: typeof db) => {
          db = value;
          if (!value) return;
          const transaction = value.transaction.bind(value);
          value.transaction = (names, mode) => {
            const tx = transaction(names, mode) as {
              objectStore: (n: string) => Record<string, unknown>;
              schedule: (request: object, compute: () => unknown) => unknown;
            };
            if (mode !== "readwrite") return tx;
            const objectStore = tx.objectStore.bind(tx);
            tx.objectStore = (storeName: string) => {
              const store = objectStore(storeName);
              const full = () =>
                tx.schedule({ onsuccess: null, onerror: null, error: null }, () => {
                  throw new DOMException("Quota de stockage atteint", "QuotaExceededError");
                });
              return new Proxy(store, {
                get(target, property) {
                  if (property === "add" || property === "put") return full;
                  const value = target[property as string];
                  return typeof value === "function" ? (value as (...args: unknown[]) => unknown).bind(target) : value;
                },
              });
            };
            return tx;
          };
        },
      });
      return request;
    },
  };
  return () => {
    scope.indexedDB = real;
  };
}

beforeEach(() => {
  uninstall = installFakeIndexedDb();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  setAccessToken(fakeJwt(USER));
  clock.now = NOW;
});

afterEach(() => {
  uninstall();
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("rejeux : clé d'idempotence et délais", () => {
  it("la même clé `Idempotency-Key` part à chaque rejeu, jusqu'à l'accusé de réception", async () => {
    const entry = await queueIncident(account, incident("Rejeu"), "2026-12-15T07:00:00.000Z");
    fetchMock
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(busy())
      .mockResolvedValueOnce(created(1));
    await syncAccount(account, deps());
    clock.now += 60_000;
    await syncAccount(account, deps());
    clock.now += 60_000;
    expect(await syncAccount(account, deps())).toEqual({ kind: "done", synchronized: 1, rejected: 0, waiting: 0 });
    expect(keysSent()).toEqual([entry.operationId, entry.operationId, entry.operationId]);
    expect((await listForAccount(account))[0]).toMatchObject({ status: "synchronized", serverReference: "HSE-000001", attempts: 3 });
  });

  it("`Retry-After` est mémorisé avec son délai dans la file et respecté ; une heure corrigée ne fige pas la file", async () => {
    await queueIncident(account, incident("Délai"), "2026-12-15T07:00:00.000Z");
    // Appareil en avance de 3 jours au moment du refus temporaire.
    clock.now = NOW + 3 * 24 * 3600 * 1000;
    fetchMock.mockResolvedValueOnce(busy({ "Retry-After": "300" }));
    await syncAccount(account, deps());
    const [stored] = await listForAccount(account);
    expect(stored).toMatchObject({ status: "pending", retryAt: clock.now + 300_000, retryDelayMs: 300_000 });
    // Toujours en avance, 1 minute plus tard : le délai demandé est respecté.
    clock.now += 60_000;
    await syncAccount(account, deps());
    expect(fetchMock).toHaveBeenCalledOnce();
    // L'heure est corrigée (recul de 3 jours) : l'échéance n'est plus crédible, la saisie repart avec la même clé.
    clock.now = NOW + 120_000;
    fetchMock.mockResolvedValueOnce(created(2));
    expect(await syncAccount(account, deps())).toMatchObject({ kind: "done", synchronized: 1 });
    expect(new Set(keysSent()).size).toBe(1);
  });
});

describe("stockage plein", () => {
  it("une saisie qui ne peut pas être enregistrée est refusée à l'écran, jamais perdue en silence ; la file reste intacte", async () => {
    await queueIncident(account, incident("Avant"), "2026-12-15T07:00:00.000Z");
    const restore = fillStorage();
    try {
      await expect(queueIncident(account, incident("Pendant"), "2026-12-15T07:05:00.000Z")).rejects.toThrow();
    } finally {
      restore();
    }
    expect((await listForAccount(account)).map((e) => e.payload.title)).toEqual(["Avant"]);
  });

  it("un accusé reçu mais impossible à noter : la passe échoue, la saisie est rejouée avec la même clé, jamais en double", async () => {
    const entry = await queueIncident(account, incident("Accusé perdu"), "2026-12-15T07:00:00.000Z");
    // Le serveur enregistre puis rend l'incident d'origine au rejeu (même clé).
    fetchMock.mockResolvedValue(created(3));
    const restore = fillStorage();
    try {
      await expect(syncAccount(account, deps())).rejects.toThrow();
    } finally {
      restore();
    }
    // Rien n'a pu être noté : la saisie est encore à envoyer, rien n'a été effacé.
    expect((await listForAccount(account))[0]).toMatchObject({ operationId: entry.operationId, status: "pending" });
    expect(await syncAccount(account, deps())).toMatchObject({ kind: "done", synchronized: 1 });
    expect((await listForAccount(account))[0]).toMatchObject({ status: "synchronized", serverReference: "HSE-000003" });
  });

  it("une mise à jour d'état refusée par le stockage ne modifie pas la saisie enregistrée", async () => {
    const entry = await queueIncident(account, incident("Inchangée"), "2026-12-15T07:00:00.000Z");
    const restore = fillStorage();
    try {
      await expect(updateEntry({ ...entry, status: "syncing" })).rejects.toThrow();
    } finally {
      restore();
    }
    expect(fakeRows(DB, "operations")).toEqual([expect.objectContaining({ operationId: entry.operationId, status: "pending" })]);
  });
});

describe("mise à jour de l'application et schéma IndexedDB", () => {
  it("une base déjà ouverte par une version plus récente refuse l'écriture au lieu de l'avaler (aucune perte silencieuse)", async () => {
    seedFakeDatabase(DB, 3, { operations: { keyPath: "operationId", rows: [] }, quarantine: { keyPath: "operationId", rows: [] } });
    await expect(queueIncident(account, incident("Retour arrière"), "2026-12-15T07:00:00.000Z")).rejects.toThrow();
  });

  it("une saisie en attente traverse la réouverture de la base par une nouvelle version du code (même schéma)", async () => {
    const entry = await queueIncident(account, incident("Avant mise à jour"), "2026-12-15T07:00:00.000Z");
    // Nouvel onglet de la nouvelle version : la base v2 est rouverte telle quelle, la saisie part avec sa clé.
    fetchMock.mockResolvedValueOnce(created(4));
    expect(await syncAccount(account, deps())).toMatchObject({ kind: "done", synchronized: 1 });
    expect(keysSent()).toEqual([entry.operationId]);
  });
});
