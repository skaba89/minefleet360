/**
 * Horloge de l'appareil décalée puis corrigée (synchronisation réseau/opérateur au retour du réseau) : la file ne
 * doit jamais rester bloquée par une échéance de rejeu calculée avec l'ancienne heure, et les délais légitimes
 * (backoff, `Retry-After`) restent respectés quand l'horloge avance normalement.
 */
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import { syncAccount, type SyncDeps } from "./hseOfflineSync";
import type { OutboxEntry } from "./offline-outbox";
import type { LockManagerLike } from "./offline-sync-lock";

const account = { tenantId: "espace-a", userId: "user-a" };
const TRUE_NOW = Date.parse("2026-12-15T08:00:00Z");
const DAY = 24 * 3600 * 1000;

function entry(id: string, extra: Partial<OutboxEntry> = {}): OutboxEntry {
  return {
    operationId: id,
    tenantId: "espace-a",
    userId: "user-a",
    siteId: "site-1",
    endpoint: "/hse/incidents",
    payload: { site_id: "site-1", title: `Incident ${id}` },
    createdAt: `2026-12-15T07:0${id.length}:00Z`,
    status: "pending",
    attempts: 0,
    ...extra,
  };
}

const busy = (retryAfterSeconds: number | null = null) =>
  new ApiError(503, { code: "SERVICE_BUSY", message_fr: "Occupé", details: null, request_id: null }, retryAfterSeconds);

function locks(): LockManagerLike {
  return { request: async (name, _options, callback) => callback({ name }) };
}

/** File en mémoire et horloge réglable : `clock.now` est l'heure affichée par l'appareil. */
function harness(entries: OutboxEntry[], send: SyncDeps["send"]) {
  const store = new Map(entries.map((e) => [e.operationId, { ...e }]));
  const clock = { now: TRUE_NOW };
  const deps: SyncDeps = {
    list: async () => [...store.values()].sort((a, b) => a.createdAt.localeCompare(b.createdAt)),
    update: async (e) => {
      store.set(e.operationId, { ...e });
    },
    send: vi.fn(send),
    locks: locks(),
    now: () => clock.now,
  };
  return { store, deps, clock };
}

describe("horloge de l'appareil décalée", () => {
  it("une horloge en avance puis corrigée ne bloque pas la file jusqu'à l'ancienne échéance", async () => {
    const send = vi.fn<SyncDeps["send"]>()
      .mockRejectedValueOnce(busy())
      .mockResolvedValueOnce({ id: "srv-a", reference: "HSE-000101" });
    const { store, deps, clock } = harness([entry("a")], send);
    // Appareil en avance d'un jour : le serveur est occupé, un nouvel essai est programmé « dans 1 s ».
    clock.now = TRUE_NOW + DAY;
    await syncAccount(account, deps);
    expect(store.get("a")).toMatchObject({ status: "pending", attempts: 1 });
    // L'heure est corrigée au retour du réseau, deux minutes plus tard en temps réel.
    clock.now = TRUE_NOW + 120_000;
    const result = await syncAccount(account, deps);
    expect(result).toEqual({ kind: "done", synchronized: 1, rejected: 0, waiting: 0 });
    expect(store.get("a")).toMatchObject({ status: "synchronized", serverReference: "HSE-000101" });
    // Même opération, même clé : le rejeu ne peut pas créer de doublon côté serveur.
    expect(send.mock.calls.map(([e]) => e.operationId)).toEqual(["a", "a"]);
  });

  it("une échéance bloquée ne retient plus les saisies suivantes après correction de l'heure", async () => {
    const send = vi.fn<SyncDeps["send"]>()
      .mockRejectedValueOnce(busy())
      .mockImplementation(async (e) => ({ id: `srv-${e.operationId}`, reference: `HSE-${e.operationId}` }));
    const { store, deps, clock } = harness([entry("a"), entry("bb"), entry("ccc")], send);
    clock.now = TRUE_NOW + 30 * DAY;
    await syncAccount(account, deps);
    clock.now = TRUE_NOW;
    expect(await syncAccount(account, deps)).toEqual({ kind: "done", synchronized: 3, rejected: 0, waiting: 0 });
    // L'ordre de saisie est conservé.
    expect(send.mock.calls.map(([e]) => e.operationId)).toEqual(["a", "a", "bb", "ccc"]);
    expect([...store.values()].every((e) => e.status === "synchronized")).toBe(true);
  });

  it("le délai `Retry-After` reste respecté quand l'horloge avance normalement", async () => {
    const send = vi.fn<SyncDeps["send"]>()
      .mockRejectedValueOnce(busy(120))
      .mockResolvedValueOnce({ id: "srv-a", reference: "HSE-000102" });
    const { store, deps, clock } = harness([entry("a")], send);
    await syncAccount(account, deps);
    expect(store.get("a")?.retryAt).toBe(TRUE_NOW + 120_000);
    clock.now = TRUE_NOW + 60_000;
    expect(await syncAccount(account, deps)).toEqual({ kind: "done", synchronized: 0, rejected: 0, waiting: 1 });
    expect(send).toHaveBeenCalledOnce();
    clock.now = TRUE_NOW + 120_000;
    expect(await syncAccount(account, deps)).toMatchObject({ kind: "done", synchronized: 1 });
  });

  it("le backoff local reste respecté quand l'horloge avance normalement", async () => {
    const send = vi.fn<SyncDeps["send"]>().mockRejectedValue(busy());
    const { deps, clock, store } = harness([entry("a", { attempts: 5 })], send);
    await syncAccount(account, deps);
    // 6e échec : 32 s d'attente avant le prochain essai.
    expect(store.get("a")?.retryAt).toBe(TRUE_NOW + 32_000);
    clock.now = TRUE_NOW + 31_000;
    await syncAccount(account, deps);
    expect(send).toHaveBeenCalledOnce();
  });

  it("un recul d'horloge rend l'échéance douteuse : l'envoi est retenté, avec la même clé", async () => {
    const send = vi.fn<SyncDeps["send"]>().mockRejectedValue(busy(60));
    const { deps, clock } = harness([entry("a")], send);
    await syncAccount(account, deps);
    clock.now = TRUE_NOW - 1_000;
    await syncAccount(account, deps);
    // Recul de 1 s : il resterait 61 s, plus que le délai demandé, ce qu'une horloge qui avance ne produit jamais.
    // Le temps réellement écoulé est inconnu : un essai de plus (idempotent) plutôt qu'une file figée.
    expect(send).toHaveBeenCalledTimes(2);
    expect(send.mock.calls.map(([e]) => e.operationId)).toEqual(["a", "a"]);
  });

  it("une saisie enregistrée avant cette version (sans délai mémorisé) garde l'échéance d'origine", async () => {
    const send = vi.fn<SyncDeps["send"]>().mockResolvedValue({ id: "srv-a", reference: "HSE-1" });
    const { deps } = harness([entry("a", { attempts: 1, retryAt: TRUE_NOW + 300_000 })], send);
    expect(await syncAccount(account, deps)).toEqual({ kind: "done", synchronized: 0, rejected: 0, waiting: 1 });
    expect(send).not.toHaveBeenCalled();
  });
});
