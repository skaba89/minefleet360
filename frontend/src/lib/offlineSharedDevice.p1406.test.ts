/**
 * P14-06 : cas du hors ligne non couverts jusqu'ici. File IndexedDB réelle du module (base factice en mémoire) ;
 * l'envoi au serveur est simulé. Émulation : un quota réel d'appareil n'est pas reproduit.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import {
  queueBreakdown,
  queueFuelIssue,
  queueIncident,
  queueInspection,
  queueMeterReading,
  queueWeighingTicket,
  submitThroughOutbox,
  syncAccount,
  type DirectSubmitDeps,
  type SyncDeps,
} from "./hseOfflineSync";
import { isSyncableEndpoint, listForAccount, removeEntry, updateEntry, type OutboxEntry } from "./offline-outbox";
import type { LockManagerLike } from "./offline-sync-lock";
import { queueMissionEvent } from "./offlineMissionEvents";
import { failWritesAtCommit, fakeRows, installFakeIndexedDb } from "./offlineTestIndexedDb";

const USER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const SITE = "a1a1a1a1-0000-4000-8000-000000000001";
const VEHICLE = "22222222-2222-4222-8222-222222222222";
const MISSION = "99999999-9999-4999-8999-999999999999";
const account = { tenantId: "societe-alpha", userId: USER };
const body = { site_id: SITE, category: "NEAR_MISS", title: "Constat fictif" } as unknown as Parameters<typeof queueIncident>[1];
const mission = { mission_id: MISSION, site_id: SITE, vehicle_assignment_id: "affectation-1" };

type Incident = { hse_incident_id: string; reference: string };
const created: Incident = { hse_incident_id: "inc-1", reference: "HSE-000001" };

/** Verrou exclusif partagé par les « onglets » du test, fidèle à `ifAvailable: true`. */
function sharedLocks(): LockManagerLike {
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

function apiError(status: number, code: string): ApiError {
  return new ApiError(status, { code, message_fr: "Motif fictif", details: null, request_id: null });
}

function directDeps(extra: Partial<DirectSubmitDeps> = {}): DirectSubmitDeps {
  return { update: updateEntry, remove: removeEntry, locks: sharedLocks(), now: () => Date.now(), ...extra };
}

function syncDeps(send: SyncDeps["send"], locks = sharedLocks()): SyncDeps {
  return { list: listForAccount, update: updateEntry, send, locks, now: () => Date.now(), sessionUser: () => USER };
}

const submit = (send: (key: string) => Promise<Incident>, deps: DirectSubmitDeps) =>
  submitThroughOutbox(
    (operationId) => queueIncident(account, body, new Date().toISOString(), operationId),
    send,
    (i) => ({ id: i.hse_incident_id, reference: i.reference }),
    deps,
  );

const quota = () => Promise.reject(new DOMException("Quota exceeded", "QuotaExceededError"));

let uninstall: () => void = () => undefined;
beforeEach(() => {
  uninstall = installFakeIndexedDb();
  localStorage.clear();
});
afterEach(() => uninstall());

describe("stockage plein", () => {
  it("quota dépassé à la validation de la transaction : l'enregistrement échoue, rien n'est annoncé enregistré", async () => {
    const restore = failWritesAtCommit();
    try {
      await expect(queueIncident(account, body)).rejects.toMatchObject({ name: "QuotaExceededError" });
    } finally {
      restore();
    }
    expect(await listForAccount(account)).toEqual([]);
  });

  it("plein juste après l'enregistrement : l'envoi part quand même, avec la clé de la saisie gardée sur l'appareil", async () => {
    const send = vi.fn(async (_key: string) => created);
    expect(await submit(send, directDeps({ update: quota }))).toEqual({ kind: "sent", data: created });
    const [kept] = await listForAccount(account);
    expect(send.mock.calls).toEqual([[kept!.operationId]]);
  });

  it("plein puis coupure : la saisie, déjà sur l'appareil, est annoncée en attente (sinon l'agent la refait : doublon)", async () => {
    const lost = () => Promise.reject(apiError(0, "NETWORK_ERROR"));
    expect(await submit(lost, directDeps({ update: quota }))).toEqual({ kind: "queued", reason: "network" });
    const [kept, ...others] = await listForAccount(account);
    expect(others).toEqual([]);
    const replay = vi.fn(async (_entry: OutboxEntry) => ({ id: "inc-1", reference: "HSE-000001" }));
    expect(await syncAccount(account, syncDeps(replay))).toMatchObject({ kind: "done", synchronized: 1 });
    expect(replay.mock.calls[0]![0].operationId).toBe(kept!.operationId);
  });

  it("saisie disparue de l'appareil pendant l'envoi et coupure : jamais annoncée « en attente »", async () => {
    const deps = directDeps({ update: () => Promise.reject(new Error("Opération hors ligne introuvable ou altérée")) });
    const lost = async (): Promise<Incident> => {
      // Déconnexion confirmée dans un autre onglet pendant l'envoi : la file du compte est vidée.
      const { purgeAccountOutbox } = await import("./offline-outbox");
      await purgeAccountOutbox(account);
      throw apiError(0, "NETWORK_ERROR");
    };
    await expect(submit(lost, deps)).rejects.toMatchObject({ status: 0 });
    expect(await listForAccount(account)).toEqual([]);
  });
});

describe("étapes d'une mission : ordre et dépendance", () => {
  const step = (event: "ARRIVED_LOADING" | "LOADED", minute: number) =>
    queueMissionEvent(account, mission, event, "CAM-01", crypto.randomUUID(), `2026-12-25T06:0${minute}:00.000Z`);
  const sentSteps = (send: ReturnType<typeof vi.fn>) =>
    send.mock.calls.map(([entry]) => (entry as OutboxEntry).payload.event_type);

  it("une étape en échec transitoire retient les suivantes ; elles partent ensuite dans l'ordre de saisie", async () => {
    await step("LOADED", 2);
    await step("ARRIVED_LOADING", 1);
    const send = vi.fn<SyncDeps["send"]>().mockRejectedValueOnce(apiError(503, "SERVICE_BUSY")).mockResolvedValue({ id: MISSION, reference: "ok" });
    const deps = syncDeps(send);
    expect(await syncAccount(account, deps)).toMatchObject({ synchronized: 0, waiting: 2 });
    deps.now = () => Date.now() + 120_000;
    expect(await syncAccount(account, deps)).toMatchObject({ synchronized: 2, waiting: 0 });
    expect(sentSteps(send)).toEqual(["ARRIVED_LOADING", "ARRIVED_LOADING", "LOADED"]);
  });

  it("une étape refusée n'empêche pas de présenter la suivante : le serveur la juge, son refus reste affiché", async () => {
    await step("ARRIVED_LOADING", 1);
    await step("LOADED", 2);
    const send = vi.fn<SyncDeps["send"]>().mockRejectedValue(apiError(409, "MISSION_STATE_INVALID"));
    expect(await syncAccount(account, syncDeps(send))).toMatchObject({ synchronized: 0, rejected: 2 });
    expect((await listForAccount(account)).map((e) => [e.status, e.errorCode])).toEqual([
      ["rejected", "MISSION_STATE_INVALID"],
      ["rejected", "MISSION_STATE_INVALID"],
    ]);
  });
});

it("deux onglets et un envoi direct simultanés : chaque saisie part une seule fois", async () => {
  const locks = sharedLocks();
  await queueIncident(account, body, "2026-12-25T06:00:00.000Z");
  const keys: string[] = [];
  const slow = async (key: string) => {
    keys.push(key);
    await new Promise((resolve) => setTimeout(resolve, 20));
  };
  const tab = () => syncAccount(account, syncDeps(async (e) => { await slow(e.operationId); return { id: "x", reference: "x" }; }, locks));
  await Promise.all([tab(), tab(), submit(async (key) => { await slow(key); return created; }, directDeps({ locks }))]);
  await tab();
  expect(new Set(keys).size).toBe(2);
  expect(keys).toHaveLength(2);
});

describe("données écrites sur l'appareil", () => {
  it("les sept opérations n'écrivent que la saisie et ses identifiants : ni jeton, ni nom de personne", async () => {
    const at = "2026-12-25T06:00:00.000Z";
    await queueIncident(account, body);
    await queueInspection(account, body as never, "Ronde");
    // Champs en trop dans l'objet reçu : le relevé et l'étape ne gardent que leur liste fixe.
    await queueMeterReading(account, SITE, VEHICLE, { meter_kind: "ODOMETER_KM", value: 10, read_at: at, driver_display_name: "X" } as never, "CAM-01");
    await queueMissionEvent(account, { ...mission, driver_display_name: "X" } as never, "DEPARTED", "CAM-01");
    await queueBreakdown(account, SITE, { vehicle_id: VEHICLE, reported_at: at } as never, "CAM-01");
    await queueFuelIssue(account, SITE, { liters: 10, requested_at: at } as never, "CUVE-1");
    await queueWeighingTicket(account, SITE, { ticket_number: "T1", weighed_at: at } as never, "T1");
    const rows = fakeRows("minefleet-field-outbox-v1", "operations") as unknown as OutboxEntry[];
    expect(rows).toHaveLength(7);
    const allowed = ["attempts", "createdAt", "endpoint", "operationId", "payload", "siteId", "status", "summary", "tenantId", "userId"];
    for (const row of rows) expect(allowed).toEqual(expect.arrayContaining(Object.keys(row)));
    expect(JSON.stringify(rows)).not.toMatch(/display_name|token|bearer/i);
  });

  it("un jeton glissé dans une saisie est refusé avant toute écriture", async () => {
    await expect(queueIncident(account, { ...body, access_token: "x" } as never)).rejects.toThrow("Champ sensible");
    expect(await listForAccount(account)).toEqual([]);
  });

  it("aucune autre famille n'est ouverte : personnel, affectations, approbations et stocks restent en ligne", () => {
    for (const route of ["/drivers", "/vehicle-assignments", "/fuel/receipts", "/stock/movements", "/work-orders/{work_order_id}/progress", "/vehicles/{vehicle_id}/meter-resets"]) {
      expect(isSyncableEndpoint(route)).toBe(false);
    }
  });
});
