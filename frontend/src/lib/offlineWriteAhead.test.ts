/**
 * P11-02 : une saisie faite « en ligne » est enregistrée sur l'appareil AVANT l'envoi. Ni une application suspendue en
 * plein envoi, ni une coupure, ni une session refusée (reconnexion) ne la font disparaître ; elle part ensuite une
 * seule fois, avec la même clé d'idempotence. File IndexedDB réelle du module (base factice en mémoire).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import { queueIncident, queueInspection, submitThroughOutbox, syncAccount, type DirectSubmitDeps, type SyncDeps } from "./hseOfflineSync";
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

// Dates relatives à l'horloge réelle : la purge de fin de session efface les saisies de plus de 7 jours
// (OUTBOX_RETENTION_MS). Une date fixe aurait fait échouer ces tests à partir du 25-12-2026.
const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

function directDeps(busy = false): DirectSubmitDeps {
  return { update: updateEntry, remove: removeEntry, locks: locks(busy), now: () => Date.now() };
}

function syncDeps(send: SyncDeps["send"]): SyncDeps {
  return { list: listForAccount, update: updateEntry, send, locks: locks(), now: () => Date.now(), sessionUser: () => USER };
}

const submit = (send: (key: string) => Promise<Incident>, deps = directDeps()) =>
  submitThroughOutbox(
    (operationId) => queueIncident(account, body, minutesAgo(1), operationId),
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

  it("refus définitif (validation) : l'erreur remonte au formulaire et la saisie reste « refusée » sur l'appareil (P12-04b)", async () => {
    await expect(submit(() => Promise.reject(apiError(422, "VALIDATION_ERROR")))).rejects.toMatchObject({ status: 422 });
    const [refused] = await listForAccount(account);
    expect(refused).toMatchObject({ status: "rejected", attempts: 1, errorCode: "VALIDATION_ERROR", errorMessage: "Erreur fictive" });
    expect(readJournal(USER).map((r) => r.event)).toEqual(["envoi-direct-refuse", "saisie-enregistree"]);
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
    await queueIncident(account, body, minutesAgo(1));
    const result = await syncAccount(account, syncDeps(() => Promise.reject(apiError(409, "IDEMPOTENCY_IN_PROGRESS"))));
    expect(result).toMatchObject({ kind: "done", synchronized: 0, rejected: 0 });
    const [entry] = await listForAccount(account);
    expect(entry).toMatchObject({ status: "pending", errorCode: "IDEMPOTENCY_IN_PROGRESS" });
  });

  it("un autre 409 reste un refus définitif", async () => {
    await queueIncident(account, body, minutesAgo(1));
    await syncAccount(account, syncDeps(() => Promise.reject(apiError(409, "IDEMPOTENCY_KEY_REUSED"))));
    const [entry] = await listForAccount(account);
    expect(entry?.status).toBe("rejected");
  });
});

describe("P12-04b : saisie refusée lors d'un envoi direct", () => {
  const OTHER = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
  const otherUser = { tenantId: account.tenantId, userId: OTHER };
  const otherTenant = { tenantId: "societe-beta", userId: USER };

  it("formulaire fermé : la trace « refusée » et son motif restent dans la file, relue depuis le stockage", async () => {
    await expect(submit(() => Promise.reject(apiError(403, "PERMISSION_DENIED")))).rejects.toMatchObject({ status: 403 });
    // Aucun état en mémoire n'est réutilisé : relecture IndexedDB, comme à la réouverture de « Mes saisies ».
    const entries = await listForAccount(account);
    expect(entries).toHaveLength(1);
    expect(entries[0]).toMatchObject({
      status: "rejected", errorCode: "PERMISSION_DENIED", errorMessage: "Erreur fictive", siteId: SITE, payload: { title: "Constat fictif" },
    });
    // Conservée à l'expiration de session (rétention annoncée), comme un refus reçu pendant une reprise.
    await purgeAfterSessionExpiry(profile);
    expect(await listForAccount(account)).toHaveLength(1);
  });

  it("jamais rejouée automatiquement : la reprise ne renvoie rien", async () => {
    await expect(submit(() => Promise.reject(apiError(409, "IDEMPOTENCY_KEY_REUSED")))).rejects.toMatchObject({ status: 409 });
    const send = vi.fn(async (_entry: OutboxEntry) => ({ id: "x", reference: "y" }));
    expect(await syncAccount(account, syncDeps(send))).toEqual({ kind: "done", synchronized: 0, rejected: 0, waiting: 0 });
    expect(await syncAccount(account, syncDeps(send))).toEqual({ kind: "done", synchronized: 0, rejected: 0, waiting: 0 });
    expect(send).not.toHaveBeenCalled();
    expect((await listForAccount(account))[0]?.status).toBe("rejected");
  });

  it("retirée seulement par une action explicite : une saisie suivante, envoyée ou refusée, ne l'efface pas", async () => {
    await expect(submit(() => Promise.reject(apiError(422, "VALIDATION_ERROR")))).rejects.toBeInstanceOf(ApiError);
    const [refused] = await listForAccount(account);
    // Saisie corrigée puis acceptée : nouvelle opération, la trace refusée reste.
    expect(await submit(async () => created)).toEqual({ kind: "sent", data: created });
    expect((await listForAccount(account)).map((e) => e.operationId)).toEqual([refused!.operationId]);
    // Action explicite de l'auteur (bouton « Retirer de la liste » confirmé).
    await removeEntry(account, refused!.operationId);
    expect(await listForAccount(account)).toEqual([]);
  });

  it("inspection HSE refusée : même comportement que l'incident", async () => {
    const inspection = { site_id: SITE, template_id: "t1", target_type: "VEHICLE", answers: [] } as unknown as Parameters<typeof queueInspection>[1];
    await expect(
      submitThroughOutbox(
        (operationId) => queueInspection(account, inspection, "Checklist fictive", minutesAgo(1), operationId),
        () => Promise.reject(apiError(422, "VALIDATION_ERROR")),
        () => ({ id: "x", reference: "y" }),
        directDeps(),
      ),
    ).rejects.toMatchObject({ status: 422 });
    const [refused] = await listForAccount(account);
    expect(refused).toMatchObject({ endpoint: "/hse/inspections", status: "rejected", summary: "Checklist fictive" });
  });

  it("isolation : un autre compte, ou le même compte dans une autre société, ne la voit pas et ne peut pas la retirer", async () => {
    await expect(submit(() => Promise.reject(apiError(422, "VALIDATION_ERROR")))).rejects.toBeInstanceOf(ApiError);
    const [refused] = await listForAccount(account);
    expect(await listForAccount(otherUser)).toEqual([]);
    expect(await listForAccount(otherTenant)).toEqual([]);
    await removeEntry(otherUser, refused!.operationId).catch(() => undefined);
    await removeEntry(otherTenant, refused!.operationId).catch(() => undefined);
    expect(await listForAccount(account)).toHaveLength(1);
  });

  it("stockage devenu indisponible au moment du refus (cas dégradé) : motif remonté, puis un seul rejeu qui marque « refusée »", async () => {
    const deps: DirectSubmitDeps = {
      ...directDeps(),
      update: async (entry) => {
        if (entry.status === "rejected") throw new Error("IndexedDB indisponible");
        await updateEntry(entry);
      },
    };
    await expect(submit(() => Promise.reject(apiError(422, "VALIDATION_ERROR")), deps)).rejects.toMatchObject({ status: 422 });
    const [stuck] = await listForAccount(account);
    expect(stuck).toMatchObject({ status: "syncing" });
    // Stockage revenu : la reprise renvoie la même clé une fois, le serveur refuse encore, la saisie devient « refusée ».
    const send = vi.fn((_entry: OutboxEntry) => Promise.reject(apiError(422, "VALIDATION_ERROR")));
    expect(await syncAccount(account, syncDeps(send))).toMatchObject({ kind: "done", rejected: 1 });
    expect(await syncAccount(account, syncDeps(send))).toMatchObject({ kind: "done", rejected: 0 });
    expect(send).toHaveBeenCalledOnce();
    expect(send.mock.calls[0]![0].operationId).toBe(stuck!.operationId);
    expect((await listForAccount(account))[0]).toMatchObject({ status: "rejected", errorCode: "VALIDATION_ERROR" });
  });
});
