/**
 * P11-02 : une saisie faite « en ligne » est enregistrée sur l'appareil AVANT l'envoi. Ni une application suspendue en
 * plein envoi, ni une coupure, ni une session refusée (reconnexion) ne la font disparaître ; elle part ensuite une
 * seule fois, avec la même clé d'idempotence. File IndexedDB réelle du module (base factice en mémoire).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import { queueIncident, submitThroughOutbox, syncAccount, type DirectSubmitDeps, type SyncDeps } from "./hseOfflineSync";
import { listForAccount, removeEntry, updateEntry, type OutboxEntry } from "./offline-outbox";
import { purgeAfterSessionExpiry } from "./offlineLogout";
import { readJournal } from "./offlineSyncDiagnostics";
import { installFakeIndexedDb } from "./offlineTestIndexedDb";

const USER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const SITE = "a1a1a1a1-0000-4000-8000-000000000001";
const account = { tenantId: "societe-alpha", userId: USER };
const profile = { workspace_code: account.tenantId, user_account_id: USER };
const body = {
  site_id: SITE,
  category: "NEAR_MISS",
  severity: "LOW",
  title: "Constat fictif",
  description: "Constat fictif saisi avec un réseau faible.",
  occurred_at: "2026-12-18T07:00:00.000Z",
  location_note: null,
  vehicle_id: null,
  injured_count: 0,
  lost_time: false,
  immediate_actions: null,
} as Parameters<typeof queueIncident>[1];

type Incident = { hse_incident_id: string; reference: string };
const created: Incident = { hse_incident_id: "inc-1", reference: "HSE-000001" };

/** Verrou toujours libre, sauf si `busy`. */
function locks(busy = false): DirectSubmitDeps["locks"] {
  return {
    request: (_name, _options, callback) => callback(busy ? null : { name: "verrou" }),
  };
}

function directDeps(busy = false): DirectSubmitDeps {
  return { update: updateEntry, remove: removeEntry, locks: locks(busy), now: () => Date.parse("2026-12-18T07:01:00Z") };
}

function syncDeps(send: SyncDeps["send"]): SyncDeps {
  return { list: listForAccount, update: updateEntry, send, locks: locks(), now: () => Date.now(), sessionUser: () => USER };
}

const submit = (send: (key: string) => Promise<Incident>, deps = directDeps()) =>
  submitThroughOutbox(
    (operationId) => queueIncident(account, body, "2026-12-18T07:00:00.000Z", operationId),
    send,
    (i) => ({ id: i.hse_incident_id, reference: i.reference }),
    deps,
  );

function apiError(status: number, code: string): ApiError {
  return new ApiError(status, { code, message_fr: "Erreur fictive", details: null, request_id: null });
}

let uninstall: () => void = () => undefined;
beforeEach(() => {
  uninstall = installFakeIndexedDb();
  localStorage.clear();
});
afterEach(() => uninstall());

describe("envoi direct avec journal préalable", () => {
  it("la saisie est déjà sur l'appareil pendant l'envoi : une application suspendue en plein envoi ne la perd pas", async () => {
    let sentKey = "";
    void submit((key) => {
      sentKey = key;
      return new Promise<Incident>(() => undefined); // réponse jamais reçue (application suspendue ou fermée)
    });
    await vi.waitFor(() => expect(sentKey).not.toBe(""));
    const [stored] = await listForAccount(account);
    expect(stored).toMatchObject({ operationId: sentKey, status: "syncing" });

    // Réouverture : la synchronisation rejoue la même opération, avec la même clé (aucun doublon serveur).
    const send = vi.fn(async (e: OutboxEntry) => ({ id: created.hse_incident_id, reference: `${created.reference}:${e.operationId}` }));
    const result = await syncAccount(account, syncDeps(send));
    expect(result).toEqual({ kind: "done", synchronized: 1, rejected: 0, waiting: 0 });
    expect(send).toHaveBeenCalledOnce();
    expect(send.mock.calls[0]![0].operationId).toBe(sentKey);
  });

  it("coupure pendant l'envoi : saisie en attente, conservée à l'expiration de session, envoyée après reconnexion", async () => {
    const result = await submit(() => Promise.reject(apiError(0, "NETWORK_ERROR")));
    expect(result).toEqual({ kind: "queued", reason: "network" });
    const [pending] = await listForAccount(account);
    expect(pending).toMatchObject({ status: "pending", attempts: 1, errorCode: "NETWORK_ERROR" });

    await purgeAfterSessionExpiry(profile);
    expect(await listForAccount(account)).toHaveLength(1);

    const send = vi.fn(async (_entry: OutboxEntry) => ({ id: created.hse_incident_id, reference: created.reference }));
    expect(await syncAccount(account, syncDeps(send))).toMatchObject({ kind: "done", synchronized: 1 });
    expect(send.mock.calls[0]![0]).toMatchObject({ operationId: pending!.operationId });
    expect(readJournal(USER).map((r) => r.event)).toEqual(["envoi-direct-en-attente", "saisie-enregistree"]);
  });

  it("session refusée pendant l'envoi (retour à la connexion) : la saisie reste en attente pour son auteur", async () => {
    const result = await submit(() => Promise.reject(apiError(401, "AUTH_REQUIRED")));
    expect(result).toEqual({ kind: "queued", reason: "session" });
    await purgeAfterSessionExpiry(profile);
    const [kept] = await listForAccount(account);
    expect(kept).toMatchObject({ status: "pending", errorCode: "SESSION_EXPIRED" });
  });

  it("accusé reçu : la trace locale est retirée et la saisie renvoyée au formulaire", async () => {
    const result = await submit(async () => created);
    expect(result).toEqual({ kind: "sent", data: created });
    expect(await listForAccount(account)).toEqual([]);
    expect(readJournal(USER)[0]?.event).toBe("envoi-direct");
  });

  it("refus définitif (validation) : rien ne reste en file, l'erreur remonte au formulaire encore ouvert", async () => {
    await expect(submit(() => Promise.reject(apiError(422, "VALIDATION_ERROR")))).rejects.toMatchObject({ status: 422 });
    expect(await listForAccount(account)).toEqual([]);
  });

  it("autre onglet en train d'envoyer la file : la saisie y reste, jamais envoyée en double", async () => {
    const send = vi.fn(async () => created);
    expect(await submit(send, directDeps(true))).toEqual({ kind: "queued", reason: "busy" });
    expect(send).not.toHaveBeenCalled();
    const [waiting] = await listForAccount(account);
    expect(waiting).toMatchObject({ status: "pending", attempts: 0 });
  });

  it("stockage local indisponible : l'envoi direct seul est conservé (comportement antérieur)", async () => {
    const result = await submitThroughOutbox(
      () => Promise.reject(new Error("IndexedDB indisponible")),
      async () => created,
      (i) => ({ id: i.hse_incident_id, reference: i.reference }),
      directDeps(),
    );
    expect(result).toEqual({ kind: "sent", data: created });
  });
});

describe("rejeu pendant que le serveur traite encore la même clé", () => {
  it("IDEMPOTENCY_IN_PROGRESS laisse la saisie en attente au lieu de la marquer refusée", async () => {
    await queueIncident(account, body, "2026-12-18T07:00:00.000Z");
    const result = await syncAccount(account, syncDeps(() => Promise.reject(apiError(409, "IDEMPOTENCY_IN_PROGRESS"))));
    expect(result).toMatchObject({ kind: "done", synchronized: 0, rejected: 0 });
    const [entry] = await listForAccount(account);
    expect(entry).toMatchObject({ status: "pending", errorCode: "IDEMPOTENCY_IN_PROGRESS" });
  });

  it("un autre 409 reste un refus définitif", async () => {
    await queueIncident(account, body, "2026-12-18T07:00:00.000Z");
    await syncAccount(account, syncDeps(() => Promise.reject(apiError(409, "IDEMPOTENCY_KEY_REUSED"))));
    const [entry] = await listForAccount(account);
    expect(entry?.status).toBe("rejected");
  });
});
