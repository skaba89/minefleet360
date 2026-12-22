/**
 * Tablette partagée (décision n° 12 du 14 décembre 2026) : deux comptes de deux sociétés, plusieurs sites, sur le
 * même navigateur. File IndexedDB réelle du module (base factice en mémoire), client API réel (fetch simulé).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { parseRetryAfter, request, setAccessToken } from "../api/client";
import { defaultSyncDeps, queueIncident, syncAccount } from "./hseOfflineSync";
import {
  claimQuarantined,
  countHeldForOtherAccounts,
  eraseQuarantined,
  listForAccount,
  listPending,
  listQuarantine,
  removeEntry,
} from "./offline-outbox";
import { loadFieldProfile, saveFieldProfile } from "./offlineFieldProfile";
import { purgeAfterSessionExpiry, purgeDraftsForSignedOutUser } from "./offlineLogout";
import type { LockManagerLike } from "./offline-sync-lock";
import { fakeRows, installFakeIndexedDb, seedFakeDatabase } from "./offlineTestIndexedDb";

const USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const SITE_A1 = "a1a1a1a1-0000-4000-8000-000000000001";
const SITE_A2 = "a2a2a2a2-0000-4000-8000-000000000002";
const SITE_B1 = "b1b1b1b1-0000-4000-8000-000000000003";
const profileA = { workspace_code: "societe-alpha", user_account_id: USER_A };
const profileB = { workspace_code: "societe-beta", user_account_id: USER_B };
const accountA = { tenantId: profileA.workspace_code, userId: USER_A };
const accountB = { tenantId: profileB.workspace_code, userId: USER_B };

/** Jeton d'accès factice au format JWT : seul `sub` compte côté navigateur (le serveur vérifie la signature). */
function fakeJwt(sub: string): string {
  const part = (value: object) => btoa(JSON.stringify(value)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return `${part({ alg: "HS256", typ: "JWT" })}.${part({ sub, tid: "tenant", sid: "session", typ: "access" })}.signature`;
}

function incident(siteId: string, title: string) {
  return {
    site_id: siteId,
    category: "NEAR_MISS",
    severity: "LOW",
    title,
    description: "Constat fictif saisi sur une tablette partagée.",
    occurred_at: "2026-12-15T07:00:00.000Z",
    location_note: null,
    vehicle_id: null,
    injured_count: 0,
    lost_time: false,
    immediate_actions: null,
  } as Parameters<typeof queueIncident>[1];
}

function memoryLocks(): LockManagerLike {
  const held = new Set<string>();
  return {
    async request(name, _options, callback) {
      if (held.has(name)) return callback(null);
      held.add(name);
      try {
        return await callback({ name });
      } finally {
        held.delete(name);
      }
    },
  };
}

function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
}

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

// Saisies datées par rapport à l'horloge réelle : la purge de fin de session efface ce qui a plus de 7 jours
// (OUTBOX_RETENTION_MS). Une date fixe faisait échouer le test 7 jours plus tard (22-12-2026, toutes branches).
const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

async function seedBothAccounts() {
  await queueIncident(accountA, incident(SITE_A1, "A site 1"), minutesAgo(62));
  await queueIncident(accountA, incident(SITE_A2, "A site 2"), minutesAgo(61));
  await queueIncident(accountB, incident(SITE_B1, "B site 1"), minutesAgo(60));
}

const titles = (entries: { payload: Record<string, unknown> }[]) => entries.map((e) => e.payload.title).sort();

describe("tablette partagée : deux comptes, deux sociétés, plusieurs sites", () => {
  it("chaque compte ne voit que ses propres saisies, sur tous ses sites", async () => {
    await seedBothAccounts();
    expect(titles(await listForAccount(accountA))).toEqual(["A site 1", "A site 2"]);
    expect(titles(await listForAccount(accountB))).toEqual(["B site 1"]);
    // Même identifiant de compte, autre société : rien.
    expect(await listForAccount({ tenantId: "societe-beta", userId: USER_A })).toEqual([]);
  });

  it("l'expiration de session de A conserve les saisies en attente de B (autre société)", async () => {
    await seedBothAccounts();
    await purgeAfterSessionExpiry(profileA);
    expect(titles(await listForAccount(accountB))).toEqual(["B site 1"]);
    // Celles de A restent aussi, pour sa reconnexion.
    expect(titles(await listForAccount(accountA))).toEqual(["A site 1", "A site 2"]);
  });

  it("la déconnexion volontaire de A n'efface que les saisies de A", async () => {
    await seedBothAccounts();
    await purgeDraftsForSignedOutUser(profileA);
    expect(await listForAccount(accountA)).toEqual([]);
    expect(titles(await listForAccount(accountB))).toEqual(["B site 1"]);
  });

  it("reconnexion de A après expiration, puis de B : chacun retrouve sa file intacte", async () => {
    await seedBothAccounts();
    await purgeAfterSessionExpiry(profileA);
    await purgeAfterSessionExpiry(profileB);
    expect(titles(await listForAccount(accountA))).toEqual(["A site 1", "A site 2"]);
    expect(titles(await listForAccount(accountB))).toEqual(["B site 1"]);
  });

  it("la file de A n'est jamais envoyée avec le jeton de B", async () => {
    await seedBothAccounts();
    setAccessToken(fakeJwt(USER_B)); // changement de compte sur la tablette : la session courante est celle de B
    fetchMock.mockImplementation(async () => json(201, { hse_incident_id: "x", reference: "HSE-000001" }));
    const result = await syncAccount(accountA, { ...defaultSyncDeps, locks: memoryLocks() });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.kind).toBe("reauthenticate");
    expect((await listForAccount(accountA)).every((e) => e.status === "pending")).toBe(true);
  });

  it("un rafraîchissement qui rapporte la session d'un autre compte n'est jamais utilisé pour rejouer la requête", async () => {
    setAccessToken(fakeJwt(USER_A));
    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) return json(200, { access_token: fakeJwt(USER_B), token_type: "bearer" });
      return json(401, { code: "UNAUTHENTICATED", message_fr: "Session expirée", details: null, request_id: null });
    });
    await expect(request("/hse/incidents", { method: "POST", body: {}, idempotencyKey: "k" })).rejects.toMatchObject({ status: 401 });
    const resourceCalls = fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/hse/incidents"));
    expect(resourceCalls).toHaveLength(1);
    const auth = (resourceCalls[0]![1]!.headers as Record<string, string>).Authorization;
    expect(auth).toBe(`Bearer ${fakeJwt(USER_A)}`);
  });

  it("une synchronisation de A ne repart pas sous B après un rafraîchissement d'un autre onglet", async () => {
    await queueIncident(accountA, incident(SITE_A1, "A site 1"), "2026-12-15T07:00:00.000Z");
    setAccessToken(fakeJwt(USER_A));
    // Le jeton de A a expiré ; un autre onglet a connecté B : le cookie de rafraîchissement est désormais celui de B.
    fetchMock.mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) return json(200, { access_token: fakeJwt(USER_B), token_type: "bearer" });
      const auth = (init?.headers as Record<string, string> | undefined)?.Authorization;
      if (auth === `Bearer ${fakeJwt(USER_B)}`) return json(201, { hse_incident_id: "x", reference: "HSE-000002" });
      return json(401, { code: "UNAUTHENTICATED", message_fr: "Session expirée", details: null, request_id: null });
    });
    const result = await syncAccount(accountA, { ...defaultSyncDeps, locks: memoryLocks() });
    const sentAsB = fetchMock.mock.calls.filter(
      ([url, init]) => String(url).endsWith("/hse/incidents") && (init?.headers as Record<string, string>).Authorization === `Bearer ${fakeJwt(USER_B)}`,
    );
    expect(sentAsB).toHaveLength(0);
    expect(result.kind).toBe("reauthenticate");
    expect((await listForAccount(accountA))[0]!.status).toBe("pending");
  });
});

const unauthorized = { code: "UNAUTHENTICATED", message_fr: "Session expirée", details: null, request_id: null };
const deps = () => ({ ...defaultSyncDeps, locks: memoryLocks() });

describe("rejeu : seulement avec la session de l'auteur", () => {
  it("la file de A part avec la session de A, sur ses deux sites, et laisse celle de B en attente", async () => {
    await seedBothAccounts();
    setAccessToken(fakeJwt(USER_A));
    let n = 0;
    fetchMock.mockImplementation(async () => json(201, { hse_incident_id: `id-${++n}`, reference: `HSE-00000${n}` }));
    const result = await syncAccount(accountA, deps());
    expect(result).toEqual({ kind: "done", synchronized: 2, rejected: 0, waiting: 0 });
    for (const [, init] of fetchMock.mock.calls) {
      expect((init!.headers as Record<string, string>).Authorization).toBe(`Bearer ${fakeJwt(USER_A)}`);
    }
    expect((await listForAccount(accountB))[0]!.status).toBe("pending");
  });

  it("sans session (jeton absent ou illisible), rien n'est envoyé", async () => {
    await seedBothAccounts();
    setAccessToken("jeton-opaque");
    expect((await syncAccount(accountA, deps())).kind).toBe("reauthenticate");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("une requête liée à un auteur n'est pas émise sous une autre session", async () => {
    setAccessToken(fakeJwt(USER_B));
    await expect(request("/hse/incidents", { method: "POST", body: {}, asUser: USER_A })).rejects.toMatchObject({
      status: 401,
      code: "SESSION_ACCOUNT_MISMATCH",
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("un rafraîchissement pour le même compte rejoue la requête normalement", async () => {
    setAccessToken(fakeJwt(USER_A));
    let first = true;
    fetchMock.mockImplementation(async (input) => {
      if (String(input).endsWith("/auth/refresh")) return json(200, { access_token: fakeJwt(USER_A), token_type: "bearer" });
      if (first) {
        first = false;
        return json(401, unauthorized);
      }
      return json(201, { ok: true });
    });
    await expect(request("/hse/incidents", { method: "POST", body: {}, asUser: USER_A })).resolves.toMatchObject({ data: { ok: true } });
  });

  it("refus du serveur (403, droit révoqué) : saisie marquée refusée, conservée et relisible par son auteur seulement", async () => {
    await seedBothAccounts();
    setAccessToken(fakeJwt(USER_A));
    fetchMock.mockImplementation(async () => json(403, { code: "PERMISSION_DENIED", message_fr: "Droit retiré", details: null, request_id: null }));
    const result = await syncAccount(accountA, deps());
    expect(result).toEqual({ kind: "done", synchronized: 0, rejected: 2, waiting: 0 });
    const mine = await listForAccount(accountA);
    expect(mine.map((e) => [e.status, e.errorCode])).toEqual([["rejected", "PERMISSION_DENIED"], ["rejected", "PERMISSION_DENIED"]]);
    // L'expiration ne l'efface pas ; B ne la voit toujours pas.
    await purgeAfterSessionExpiry(profileA);
    expect(await listForAccount(accountA)).toHaveLength(2);
    expect(titles(await listForAccount(accountB))).toEqual(["B site 1"]);
  });

  it("Retry-After en secondes : la saisie attend le délai demandé, sans perte", async () => {
    await queueIncident(accountA, incident(SITE_A1, "A site 1"), "2026-12-15T07:00:00.000Z");
    setAccessToken(fakeJwt(USER_A));
    fetchMock.mockImplementation(async () => json(429, { code: "RATE_LIMITED", message_fr: "Trop de requêtes", details: null, request_id: null }, { "Retry-After": "120" }));
    const now = Date.parse("2026-12-15T08:00:00Z");
    const result = await syncAccount(accountA, { ...deps(), now: () => now });
    expect(result).toEqual({ kind: "done", synchronized: 0, rejected: 0, waiting: 1 });
    const [entry] = await listForAccount(accountA);
    expect(entry!.status).toBe("pending");
    expect(entry!.retryAt).toBe(now + 120_000);
    // Avant l'échéance : aucune nouvelle requête.
    fetchMock.mockClear();
    await syncAccount(accountA, { ...deps(), now: () => now + 60_000 });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("Retry-After en date HTTP est compris, borné, et toute autre forme ignorée", () => {
    const now = Date.parse("2026-12-15T08:00:00Z");
    expect(parseRetryAfter("Tue, 15 Dec 2026 08:02:00 GMT", now)).toBe(120);
    expect(parseRetryAfter("Tue, 15 Dec 2026 07:00:00 GMT", now)).toBe(0);
    expect(parseRetryAfter("30", now)).toBe(30);
    expect(parseRetryAfter("demain", now)).toBeNull();
    expect(parseRetryAfter("-5", now)).toBeNull();
    expect(parseRetryAfter(null, now)).toBeNull();
  });

  it("plusieurs onglets : un seul envoi par compte à la fois, deux comptes ne se bloquent pas", async () => {
    await seedBothAccounts();
    const locks = memoryLocks();
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    setAccessToken(fakeJwt(USER_A));
    fetchMock.mockImplementation(async () => {
      await gate;
      return json(201, { hse_incident_id: "x", reference: "HSE-000009" });
    });
    const first = syncAccount(accountA, { ...defaultSyncDeps, locks });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(await syncAccount(accountA, { ...defaultSyncDeps, locks })).toEqual({ kind: "locked" });
    // L'autre compte n'est pas bloqué par le verrou de A (sa session est absente de cet onglet : rien ne part).
    expect(await syncAccount(accountB, { ...defaultSyncDeps, locks })).toEqual({ kind: "reauthenticate" });
    release();
    expect((await first).kind).toBe("done");
  });

  it("l'effacement explicite d'une saisie refusée n'est permis qu'à son auteur", async () => {
    await seedBothAccounts();
    setAccessToken(fakeJwt(USER_B));
    fetchMock.mockImplementation(async () => json(422, { code: "VALIDATION_ERROR", message_fr: "Invalide", details: null, request_id: null }));
    await syncAccount(accountB, deps());
    const [rejected] = await listForAccount(accountB);
    expect(rejected!.status).toBe("rejected");
    await removeEntry(accountA, rejected!.operationId); // A ne peut pas : sans effet
    expect(await listForAccount(accountB)).toHaveLength(1);
    await removeEntry(accountB, rejected!.operationId);
    expect(await listForAccount(accountB)).toHaveLength(0);
  });
});

describe("autres données locales de la tablette", () => {
  it("la file d'un site reste distincte de celle d'un autre site du même compte", async () => {
    await seedBothAccounts();
    const site1 = await listPending({ ...accountA, siteId: SITE_A1 });
    expect(titles(site1)).toEqual(["A site 1"]);
    expect(await listPending({ ...accountB, siteId: SITE_A1 })).toEqual([]);
  });

  it("le nombre de saisies d'autres comptes est connu, jamais leur contenu", async () => {
    await seedBothAccounts();
    expect(await countHeldForOtherAccounts(accountB)).toBe(2);
    expect(await countHeldForOtherAccounts(accountA)).toBe(1);
  });

  it("la déconnexion de A ne retire pas le profil terrain enregistré par B", async () => {
    saveFieldProfile({ ...profileB, display_name: "Agent B", timezone: "Africa/Conakry", sites: [{ site_id: SITE_B1, code: "B1", name: "Site B", timezone: null }] });
    await purgeDraftsForSignedOutUser(profileA);
    expect(loadFieldProfile()?.user_account_id).toBe(USER_B);
    await purgeDraftsForSignedOutUser(profileB);
    expect(loadFieldProfile()).toBeNull();
  });
});

describe("anciennes données sans propriétaire certain : quarantaine", () => {
  const DB = "minefleet-field-outbox-v1";
  const legacy = (operationId: string, extra: Record<string, unknown>) => ({
    operationId,
    tenantId: "societe-alpha",
    userId: USER_A,
    siteId: SITE_A1,
    endpoint: "/hse/incidents",
    payload: { site_id: SITE_A1, title: `Ancienne ${operationId}`, description: "Saisie d'une version précédente." },
    createdAt: "2026-12-10T07:00:00.000Z",
    status: "pending",
    attempts: 0,
    ...extra,
  });

  function seedLegacy() {
    seedFakeDatabase(DB, 1, {
      operations: {
        keyPath: "operationId",
        rows: [
          legacy("ok-a", {}),
          legacy("sans-compte", { userId: "" }),
          legacy("sans-societe", { tenantId: "" }),
          legacy("compte-illisible", { userId: "agent-terrain" }),
          legacy("route-inconnue", { endpoint: "/fuel/transfers" }),
          legacy("autre-auteur", { userId: USER_B, tenantId: undefined }),
        ],
      },
    });
  }

  it("migration : seule la saisie au propriétaire certain reste attribuée ; aucune n'est perdue ni montrée à un autre", async () => {
    seedLegacy();
    expect((await listForAccount(accountA)).map((e) => e.operationId)).toEqual(["ok-a"]);
    expect(await listForAccount(accountB)).toEqual([]);
    const quarantined = fakeRows(DB, "quarantine");
    expect(quarantined.map((q) => q.operationId).sort()).toEqual(["autre-auteur", "compte-illisible", "route-inconnue", "sans-compte", "sans-societe"]);
    expect(fakeRows(DB, "operations").map((e) => e.operationId)).toEqual(["ok-a"]);
  });

  it("la quarantaine n'expose jamais le contenu, et indique qui peut reprendre ou effacer", async () => {
    seedLegacy();
    const forA = await listQuarantine(accountA);
    expect(JSON.stringify(forA)).not.toContain("Ancienne");
    const byId = Object.fromEntries(forA.map((q) => [q.operationId, q]));
    expect(byId["sans-societe"]).toMatchObject({ mine: true, claimable: true, erasable: true, reason: "owner_incomplete" });
    expect(byId["route-inconnue"]).toMatchObject({ mine: true, claimable: false, erasable: true, reason: "invalid" });
    expect(byId["sans-compte"]).toMatchObject({ mine: false, claimable: false, erasable: true, reason: "owner_unknown" });
    expect(byId["compte-illisible"]).toMatchObject({ mine: false, claimable: false, erasable: true });
    expect(byId["autre-auteur"]).toMatchObject({ mine: false, claimable: false, erasable: false });
  });

  it("reprise par l'auteur reconnu : la saisie rejoint sa file et ne part qu'avec sa session", async () => {
    seedLegacy();
    await expect(claimQuarantined(accountB, "sans-societe")).rejects.toThrow("son auteur");
    await claimQuarantined(accountA, "sans-societe");
    const mine = await listForAccount(accountA);
    expect(mine.map((e) => [e.operationId, e.tenantId, e.userId, e.status])).toContainEqual(["sans-societe", "societe-alpha", USER_A, "pending"]);
    expect((await listQuarantine(accountA)).map((q) => q.operationId)).not.toContain("sans-societe");
    // Clé d'idempotence inchangée : un envoi déjà reçu par le serveur n'est pas dupliqué.
    setAccessToken(fakeJwt(USER_A));
    fetchMock.mockImplementation(async () => json(201, { hse_incident_id: "x", reference: "HSE-000010" }));
    await syncAccount(accountA, deps());
    const keys = fetchMock.mock.calls.map(([, init]) => (init!.headers as Record<string, string>)["Idempotency-Key"]);
    expect(keys).toContain("sans-societe");
  });

  it("une saisie incomplète ne peut pas être reprise, seulement effacée", async () => {
    seedLegacy();
    await expect(claimQuarantined(accountA, "route-inconnue")).rejects.toThrow("seulement effacée");
    expect((await listQuarantine(accountA)).map((q) => q.operationId)).toContain("route-inconnue");
  });

  it("effacement explicite : refusé pour la saisie d'un autre auteur, permis sans auteur indiqué", async () => {
    seedLegacy();
    await expect(eraseQuarantined(accountA, "autre-auteur")).rejects.toThrow("son auteur");
    await eraseQuarantined(accountA, "sans-compte");
    await eraseQuarantined(accountB, "autre-auteur");
    expect((await listQuarantine(accountA)).map((q) => q.operationId).sort()).toEqual(["compte-illisible", "route-inconnue", "sans-societe"]);
  });

  it("ni l'expiration ni la déconnexion ne touchent la quarantaine", async () => {
    seedLegacy();
    await purgeAfterSessionExpiry(profileA);
    await purgeDraftsForSignedOutUser(profileA);
    expect(fakeRows(DB, "quarantine")).toHaveLength(5);
    expect(await listForAccount(accountA)).toEqual([]);
  });
});
