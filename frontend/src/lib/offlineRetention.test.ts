/**
 * Décision déléguée D-DEL-15a (15 décembre 2026) : une saisie hors ligne JAMAIS tentée (aucun envoi essayé) n'est
 * jamais supprimée par la règle d'expiration des 7 jours, quelle que soit l'heure de l'appareil. Les saisies déjà
 * tentées gardent la règle de la décision #990 ; la déconnexion volontaire (purge par compte, #1004) ne change pas.
 * File IndexedDB réelle du module (base factice en mémoire), client API réel (fetch simulé).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "../api/client";
import { queueIncident, syncAccount, defaultSyncDeps } from "./hseOfflineSync";
import { keptAfterExpiry, listForAccount, neverAttempted, OUTBOX_RETENTION_MS, purgeOutboxKeepingPending, type OutboxEntry } from "./offline-outbox";
import { erasedAfter } from "./offlineEntryInfo";
import { purgeAfterSessionExpiry, purgeDraftsForSignedOutUser } from "./offlineLogout";
import type { LockManagerLike } from "./offline-sync-lock";
import { installFakeIndexedDb } from "./offlineTestIndexedDb";

const USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const SITE = "a1a1a1a1-0000-4000-8000-000000000001";
const profileA = { workspace_code: "societe-alpha", user_account_id: USER_A };
const accountA = { tenantId: profileA.workspace_code, userId: USER_A };
const accountB = { tenantId: "societe-beta", userId: USER_B };
const SAVED_AT = "2026-12-01T07:00:00.000Z";
const DAY = 24 * 3600 * 1000;

const base: OutboxEntry = {
  operationId: "f3d97219-6907-43af-a166-8aa61483e7fe",
  tenantId: accountA.tenantId,
  userId: USER_A,
  siteId: SITE,
  endpoint: "/hse/incidents",
  payload: { title: "test" },
  createdAt: SAVED_AT,
  status: "pending",
  attempts: 0,
};

function incident(title: string) {
  return {
    site_id: SITE,
    category: "NEAR_MISS",
    severity: "LOW",
    title,
    description: "Constat fictif saisi hors ligne.",
    occurred_at: SAVED_AT,
    location_note: null,
    vehicle_id: null,
    injured_count: 0,
    lost_time: false,
    immediate_actions: null,
  } as Parameters<typeof queueIncident>[1];
}

function fakeJwt(sub: string): string {
  const part = (value: object) => btoa(JSON.stringify(value)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return `${part({ alg: "HS256", typ: "JWT" })}.${part({ sub, tid: "tenant", sid: "session", typ: "access" })}.signature`;
}

const locks: LockManagerLike = { request: async (name, _options, callback) => callback({ name }) };

let uninstall: () => void = () => undefined;
const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  uninstall = installFakeIndexedDb();
  localStorage.clear();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  setAccessToken(null);
});

afterEach(() => {
  uninstall();
  vi.unstubAllGlobals();
  setAccessToken(null);
});

const titles = (entries: { payload: Record<string, unknown> }[]) => entries.map((e) => e.payload.title).sort();

describe("D-DEL-15a : saisie jamais tentée", () => {
  it("reconnaît une saisie jamais tentée sans nouveau champ ni montée de version", () => {
    expect(neverAttempted(base)).toBe(true);
    // Toute trace d'envoi compte comme une tentative.
    expect(neverAttempted({ ...base, attempts: 1 })).toBe(false);
    expect(neverAttempted({ ...base, status: "syncing" })).toBe(false); // envoi commencé (onglet fermé en plein envoi)
    expect(neverAttempted({ ...base, errorCode: "NETWORK_ERROR" })).toBe(false);
    expect(neverAttempted({ ...base, retryAt: Date.parse(SAVED_AT) + 1000 })).toBe(false);
    expect(neverAttempted({ ...base, status: "rejected" })).toBe(false);
    expect(neverAttempted({ ...base, status: "synchronized" })).toBe(false);
    expect(neverAttempted({ ...base, retryAt: null, retryDelayMs: null })).toBe(true);
  });

  it("n'est jamais supprimée par l'expiration, quel que soit l'âge mesuré à l'horloge de l'appareil", () => {
    for (const ageMs of [OUTBOX_RETENTION_MS, OUTBOX_RETENTION_MS + 1, 30 * DAY, 3650 * DAY]) {
      expect(keptAfterExpiry(base, accountA, Date.parse(SAVED_AT) + ageMs), `${ageMs} ms`).toBe(true);
    }
    // Horloge d'appareil reculée (date de saisie dans le futur) : gardée aussi.
    expect(keptAfterExpiry(base, accountA, Date.parse(SAVED_AT) - 365 * DAY)).toBe(true);
  });

  it("les saisies déjà tentées gardent la règle des 7 jours", () => {
    const old = Date.parse(SAVED_AT) + OUTBOX_RETENTION_MS;
    const recent = Date.parse(SAVED_AT) + OUTBOX_RETENTION_MS - 1;
    for (const attempted of [
      { ...base, attempts: 1, errorCode: "NETWORK_ERROR" },
      { ...base, status: "syncing" as const },
      { ...base, status: "rejected" as const, attempts: 1 },
    ]) {
      expect(keptAfterExpiry(attempted, accountA, recent), attempted.status).toBe(true);
      expect(keptAfterExpiry(attempted, accountA, old), attempted.status).toBe(false);
    }
  });

  it("ne protège ni une saisie acquittée ni la saisie d'un autre compte", () => {
    expect(keptAfterExpiry(base, accountB, Date.parse(SAVED_AT))).toBe(false);
    expect(keptAfterExpiry({ ...base, status: "synchronized", attempts: 1 }, accountA, Date.parse(SAVED_AT))).toBe(false);
  });

  it("l'écran n'annonce pas d'effacement à l'expiration pour une saisie jamais tentée", () => {
    expect(erasedAfter(base)).toBeNull();
    expect(erasedAfter({ ...base, attempts: 1, errorCode: "NETWORK_ERROR" })).toBe(new Date(Date.parse(SAVED_AT) + OUTBOX_RETENTION_MS).toISOString());
  });
});

describe("D-DEL-15a : purge à l'expiration de session (IndexedDB)", () => {
  it("garde la saisie jamais tentée d'il y a 30 jours, supprime celle tentée du même âge", async () => {
    await queueIncident(accountA, incident("jamais tentée"), SAVED_AT);
    await queueIncident(accountA, incident("tentée"), "2026-12-01T07:01:00.000Z");
    // Un envoi essayé sur « tentée » seulement, coupé par le réseau : le chemin réel de synchronisation l'enregistre.
    const entries = await listForAccount(accountA);
    const tried = entries.find((e) => e.payload.title === "tentée")!;
    setAccessToken(fakeJwt(USER_A));
    fetchMock.mockImplementation(async () => {
      throw new TypeError("Failed to fetch");
    });
    const result = await syncAccount(accountA, {
      ...defaultSyncDeps,
      locks,
      list: async () => [tried],
      now: () => Date.parse("2026-12-01T07:02:00.000Z"),
    });
    expect(result.kind).toBe("done");
    const after = await listForAccount(accountA);
    expect(after.find((e) => e.payload.title === "tentée")!.attempts).toBe(1);
    expect(neverAttempted(after.find((e) => e.payload.title === "jamais tentée")!)).toBe(true);

    await purgeOutboxKeepingPending(accountA, Date.parse(SAVED_AT) + 30 * DAY);
    expect(titles(await listForAccount(accountA))).toEqual(["jamais tentée"]);
  });

  it("purgeAfterSessionExpiry (horloge réelle) garde une saisie jamais tentée datée d'un an", async () => {
    await queueIncident(accountA, incident("ancienne"), "2025-12-01T07:00:00.000Z");
    await purgeAfterSessionExpiry(profileA);
    expect(titles(await listForAccount(accountA))).toEqual(["ancienne"]);
  });

  it("la déconnexion volontaire supprime toujours toutes les saisies du compte, jamais tentées comprises (#1004)", async () => {
    await queueIncident(accountA, incident("jamais tentée"), SAVED_AT);
    await queueIncident(accountB, incident("autre compte"), SAVED_AT);
    await purgeDraftsForSignedOutUser(profileA);
    expect(await listForAccount(accountA)).toEqual([]);
    expect(titles(await listForAccount(accountB))).toEqual(["autre compte"]);
  });
});
