/**
 * P12-04 : écriture préalable (P11-02) généralisée au relevé de compteur, au signalement de panne, à la sortie de
 * carburant et au ticket de pesée. File IndexedDB réelle du module (base factice en mémoire), synchronisation réelle
 * (`syncAccount` + `sendEntry`) ; seul le transport HTTP (`request`) est simulé.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, request } from "../api/client";
import { defaultSyncDeps, syncAccount, type Account, type DirectSubmitDeps, type DirectSubmitResult } from "./hseOfflineSync";
import { listForAccount, removeEntry, updateEntry } from "./offline-outbox";
import { submitBreakdown, submitFuelIssue, submitMeterReading, submitWeighingTicket } from "./offlineFieldSubmit";
import { installFakeIndexedDb } from "./offlineTestIndexedDb";

// `call` (envoi direct) et `request` (rejeu de la file) aboutissent au même transport simulé : on compare ainsi ce que
// le serveur recevrait sur les deux chemins.
vi.mock("../api/client", async (original) => {
  const actual = await original<typeof import("../api/client")>();
  const request = vi.fn();
  const call = vi.fn((method: string, template: string, options: Record<string, unknown> = {}) => {
    const params = (options.path ?? {}) as Record<string, string>;
    const path = template.replace(/\{(\w+)\}/g, (_: string, name: string) => encodeURIComponent(params[name] ?? ""));
    return request(path, { method: method.toUpperCase(), body: options.body, ifMatch: options.ifMatch, idempotencyKey: options.idempotencyKey });
  });
  return { ...actual, request, call };
});

const USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const SITE = "a1a1a1a1-0000-4000-8000-000000000001";
const VEHICLE = "22222222-2222-4222-8222-222222222222";
const accountA: Account = { tenantId: "societe-alpha", userId: USER_A };
const sameUserOtherTenant: Account = { tenantId: "societe-beta", userId: USER_A };
const accountB: Account = { tenantId: "societe-alpha", userId: USER_B };

type Case = {
  name: string;
  path: string;
  /** Corps attendu sur le réseau, identique à l'envoi direct et au rejeu. */
  wire: Record<string, unknown>;
  ack: Record<string, unknown>;
  submit: (account: Account, deps: DirectSubmitDeps) => Promise<DirectSubmitResult<unknown>>;
};

const meterBody = { meter_kind: "ODOMETER_KM" as const, value: 1050.5, read_at: "2026-12-19T06:00:00.000Z" };
const breakdownBody = {
  vehicle_id: VEHICLE,
  symptom_code: "ENGINE" as never,
  priority: "HIGH" as never,
  description: "Constat fictif",
  immobilize: false,
  reported_at: "2026-12-19T06:00:00.000Z",
};
const fuelBody = {
  fuel_tank_id: "33333333-3333-4333-8333-333333333333",
  vehicle_id: VEHICLE,
  driver_id: "44444444-4444-4444-8444-444444444444",
  liters: 120,
  meter_kind: null,
  meter_value: null,
  full_tank: false,
  requested_at: "2026-12-19T06:00:00.000Z",
};
const weighingBody = {
  rotation_id: "55555555-5555-4555-8555-555555555555",
  weighbridge_id: "66666666-6666-4666-8666-666666666666",
  ticket_number: "TK-FICTIF-001",
  gross_kg: 52000,
  tare_kg: 18000,
  weighed_at: "2026-12-19T06:00:00.000Z",
} as never;

const cases: Case[] = [
  {
    name: "relevé de compteur",
    path: `/vehicles/${VEHICLE}/meter-readings`,
    wire: meterBody,
    ack: { vehicle_meter_reading_id: "rel-1", value: 1050.5 },
    submit: (account, deps) => submitMeterReading(account, SITE, VEHICLE, meterBody, "CAM-01 — compteur", deps),
  },
  {
    name: "signalement de panne",
    path: "/work-orders",
    wire: breakdownBody,
    ack: { work_order_id: "ot-1", reference: "OT-000001" },
    submit: (account, deps) => submitBreakdown(account, SITE, breakdownBody as never, "CAM-01 — panne", deps),
  },
  {
    name: "sortie de carburant",
    path: "/fuel/issues",
    wire: fuelBody,
    ack: { fuel_issue_id: "iss-1", liters: "120", tank_code: "CUVE-1" },
    submit: (account, deps) => submitFuelIssue(account, SITE, fuelBody as never, "CUVE-1 — 120 L", deps),
  },
  {
    name: "ticket de pesée",
    path: "/weighing-tickets",
    wire: weighingBody,
    ack: { weighing_ticket_id: "tk-1", ticket_number: "TK-FICTIF-001" },
    submit: (account, deps) => submitWeighingTicket(account, SITE, weighingBody, "TK-FICTIF-001 — 52000 kg", deps),
  },
];

const freeLocks: DirectSubmitDeps["locks"] = { request: (_name, _options, callback) => callback({ name: "verrou" }) };
const directDeps: DirectSubmitDeps = { update: updateEntry, remove: removeEntry, locks: freeLocks, now: () => Date.now() };
const syncDepsFor = (account: Account) => ({ ...defaultSyncDeps, locks: freeLocks, sessionUser: () => account.userId });

function apiError(status: number, code: string): ApiError {
  return new ApiError(status, { code, message_fr: "Motif serveur fictif", details: null, request_id: null });
}

type Sent = { path: string; body: unknown; idempotencyKey?: string };
function sentCalls(): Sent[] {
  return vi.mocked(request).mock.calls.map(([path, options]) => ({
    path,
    body: options?.body,
    idempotencyKey: options?.idempotencyKey,
  }));
}

let uninstall: () => void = () => undefined;
beforeEach(() => {
  uninstall = installFakeIndexedDb();
  localStorage.clear();
});
afterEach(() => {
  uninstall();
  vi.mocked(request).mockReset();
});

describe.each(cases)("$name : écriture préalable", ({ path, wire, ack, submit }) => {
  it("la saisie est dans IndexedDB AVANT la réponse, avec la clé envoyée au serveur", async () => {
    vi.mocked(request).mockImplementation(() => new Promise(() => undefined)); // réponse jamais reçue
    void submit(accountA, directDeps);
    await vi.waitFor(() => expect(request).toHaveBeenCalledOnce());
    const [stored] = await listForAccount(accountA);
    expect(stored).toMatchObject({ status: "syncing", tenantId: accountA.tenantId, userId: accountA.userId, siteId: SITE });
    expect(sentCalls()[0]).toEqual({ path, body: wire, idempotencyKey: stored!.operationId });
  });

  it("coupure : reste en attente ; la reprise renvoie la même clé ET le même corps (aucun doublon serveur)", async () => {
    vi.mocked(request).mockRejectedValueOnce(apiError(0, "NETWORK_ERROR"));
    expect(await submit(accountA, directDeps)).toEqual({ kind: "queued", reason: "network" });
    const [pending] = await listForAccount(accountA);
    expect(pending).toMatchObject({ status: "pending", attempts: 1, errorCode: "NETWORK_ERROR" });

    vi.mocked(request).mockResolvedValueOnce({ data: ack } as never);
    expect(await syncAccount(accountA, syncDepsFor(accountA))).toEqual({ kind: "done", synchronized: 1, rejected: 0, waiting: 0 });
    const [direct, replay] = sentCalls();
    expect(replay).toEqual(direct);
    expect(replay!.idempotencyKey).toBe(pending!.operationId);
    const [done] = await listForAccount(accountA);
    expect(done).toMatchObject({ status: "synchronized", serverId: Object.values(ack)[0] });
  });

  it.each([
    [401, "AUTH_REQUIRED", "session"],
    [429, "RATE_LIMITED", "network"],
    [503, "SERVICE_UNAVAILABLE", "network"],
  ] as const)("réponse %i : la saisie reste en attente, jamais refusée", async (status, code, reason) => {
    vi.mocked(request).mockRejectedValueOnce(apiError(status, code));
    expect(await submit(accountA, directDeps)).toEqual({ kind: "queued", reason });
    const [pending] = await listForAccount(accountA);
    expect(pending).toMatchObject({ status: "pending", errorCode: status === 401 ? "SESSION_EXPIRED" : code });
  });

  it.each([
    [422, "VALIDATION_ERROR"],
    [409, "IDEMPOTENCY_KEY_REUSED"],
    [403, "FORBIDDEN"],
  ] as const)("refus %i : motif remonté au formulaire, trace « refusée » conservée, jamais rejouée (P12-04b)", async (status, code) => {
    vi.mocked(request).mockRejectedValueOnce(apiError(status, code));
    await expect(submit(accountA, directDeps)).rejects.toMatchObject({ status, code, message: "Motif serveur fictif" });
    const [refused] = await listForAccount(accountA);
    expect(refused).toMatchObject({ status: "rejected", errorCode: code, errorMessage: "Motif serveur fictif", siteId: SITE, endpoint: refused!.endpoint });
    expect(await syncAccount(accountA, syncDepsFor(accountA))).toEqual({ kind: "done", synchronized: 0, rejected: 0, waiting: 0 });
    expect(request).toHaveBeenCalledOnce();
    // Invisible pour un autre compte ou une autre société ; retirée seulement par son auteur.
    expect(await listForAccount(accountB)).toEqual([]);
    expect(await listForAccount(sameUserOtherTenant)).toEqual([]);
    await removeEntry(accountA, refused!.operationId);
    expect(await listForAccount(accountA)).toEqual([]);
  });

  it("refus constaté pendant la reprise : marqué refusé avec son motif, conservé visible, non rejoué", async () => {
    vi.mocked(request).mockRejectedValueOnce(apiError(0, "NETWORK_ERROR"));
    await submit(accountA, directDeps);
    vi.mocked(request).mockRejectedValueOnce(apiError(422, "VALIDATION_ERROR"));
    expect(await syncAccount(accountA, syncDepsFor(accountA))).toMatchObject({ kind: "done", rejected: 1 });
    const [rejected] = await listForAccount(accountA);
    expect(rejected).toMatchObject({ status: "rejected", errorCode: "VALIDATION_ERROR", errorMessage: "Motif serveur fictif" });
    await syncAccount(accountA, syncDepsFor(accountA));
    expect(request).toHaveBeenCalledTimes(2);
  });

  it("accusé reçu : saisie renvoyée au formulaire, trace locale retirée", async () => {
    vi.mocked(request).mockResolvedValueOnce({ data: ack } as never);
    expect(await submit(accountA, directDeps)).toEqual({ kind: "sent", data: ack });
    expect(await listForAccount(accountA)).toEqual([]);
  });

  it("accusé incomplet : jamais « envoyé », la saisie reste en attente (rejouable avec la même clé)", async () => {
    vi.mocked(request).mockResolvedValueOnce({ data: {} } as never);
    expect(await submit(accountA, directDeps)).toMatchObject({ kind: "queued" });
    const [pending] = await listForAccount(accountA);
    expect(pending).toMatchObject({ status: "pending" });
  });

  it("isolation : la saisie d'un compte n'est ni visible ni envoyée par un autre compte ou une autre société", async () => {
    vi.mocked(request).mockRejectedValueOnce(apiError(0, "NETWORK_ERROR"));
    await submit(accountA, directDeps);
    expect(await listForAccount(accountB)).toEqual([]);
    expect(await listForAccount(sameUserOtherTenant)).toEqual([]);
    expect(await syncAccount(accountB, syncDepsFor(accountB))).toEqual({ kind: "done", synchronized: 0, rejected: 0, waiting: 0 });
    expect(await syncAccount(sameUserOtherTenant, syncDepsFor(sameUserOtherTenant))).toMatchObject({ synchronized: 0 });
    // Session d'un autre compte ouverte : la file de A n'est pas touchée.
    expect(await syncAccount(accountA, { ...syncDepsFor(accountA), sessionUser: () => USER_B })).toEqual({ kind: "reauthenticate" });
    expect(request).toHaveBeenCalledOnce();
    expect(await listForAccount(accountA)).toHaveLength(1);
  });
});
