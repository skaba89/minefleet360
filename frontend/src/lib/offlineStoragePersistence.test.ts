/**
 * Décision déléguée D-DEL-15b (15 décembre 2026) : persistance du stockage demandée une fois, au premier
 * enregistrement d'une saisie hors ligne, sans jamais bloquer la saisie (API simulée : accord, refus, absente, erreur).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { queueIncident } from "./hseOfflineSync";
import { listForAccount } from "./offline-outbox";
import {
  onStoragePersistenceChange,
  requestStoragePersistenceOnce,
  storagePersistence,
  storagePersistenceText,
} from "./offlineStoragePersistence";
import { installFakeIndexedDb } from "./offlineTestIndexedDb";

const USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const SITE = "a1a1a1a1-0000-4000-8000-000000000001";
const account = { tenantId: "societe-alpha", userId: USER_A };

function incident(title: string) {
  return {
    site_id: SITE,
    category: "NEAR_MISS",
    severity: "LOW",
    title,
    description: "Constat fictif saisi hors ligne.",
    occurred_at: "2026-12-15T07:00:00.000Z",
    location_note: null,
    vehicle_id: null,
    injured_count: 0,
    lost_time: false,
    immediate_actions: null,
  } as Parameters<typeof queueIncident>[1];
}

function stubStorage(storage: unknown) {
  Object.defineProperty(navigator, "storage", { configurable: true, value: storage });
}

/** Laisse s'exécuter les promesses en attente (la demande suit l'enregistrement sans être attendue par lui). */
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

let uninstall: () => void = () => undefined;

beforeEach(() => {
  uninstall = installFakeIndexedDb();
  localStorage.clear();
});

afterEach(() => {
  uninstall();
  // jsdom ne fournit pas `navigator.storage` : on revient à l'état d'origine.
  delete (navigator as { storage?: unknown }).storage;
  localStorage.clear();
});

describe("demande de persistance (API simulée)", () => {
  it("accord : consigné « granted »", async () => {
    const persist = vi.fn(async () => true);
    expect(await requestStoragePersistenceOnce({ persist })).toBe("granted");
    expect(storagePersistence()).toBe("granted");
    expect(storagePersistenceText("granted")).toContain("s'est engagé à conserver");
  });

  it("refus : consigné « denied », sans erreur", async () => {
    expect(await requestStoragePersistenceOnce({ persist: async () => false })).toBe("denied");
    expect(storagePersistence()).toBe("denied");
    expect(storagePersistenceText("denied")).toContain("n'a pas garanti");
  });

  it("API absente : consigné « unavailable », sans erreur", async () => {
    expect(await requestStoragePersistenceOnce(undefined)).toBe("unavailable");
    expect(storagePersistence()).toBe("unavailable");
    localStorage.clear();
    expect(await requestStoragePersistenceOnce({})).toBe("unavailable");
    expect(storagePersistenceText("unavailable")).toContain("ne permet pas");
  });

  it("erreur du navigateur : ne rejette jamais, consigné comme un refus", async () => {
    await expect(requestStoragePersistenceOnce({ persist: async () => Promise.reject(new Error("refus")) })).resolves.toBe("denied");
  });

  it("une seule demande par appareil, même en parallèle", async () => {
    const persist = vi.fn(async () => true);
    await Promise.all([requestStoragePersistenceOnce({ persist }), requestStoragePersistenceOnce({ persist })]);
    await requestStoragePersistenceOnce({ persist });
    expect(persist).toHaveBeenCalledOnce();
  });

  it("prévient l'affichage du résultat", async () => {
    const seen: string[] = [];
    const stop = onStoragePersistenceChange((r) => seen.push(r));
    await requestStoragePersistenceOnce({ persist: async () => true });
    stop();
    expect(seen).toEqual(["granted"]);
    expect(storagePersistenceText(null)).toBeNull();
  });
});

describe("au premier enregistrement d'une saisie hors ligne", () => {
  it("demande la persistance une fois, aux enregistrements suivants plus jamais", async () => {
    const persist = vi.fn(async () => true);
    stubStorage({ persist });
    expect(storagePersistence()).toBeNull();
    await queueIncident(account, incident("première"), "2026-12-15T07:00:00.000Z");
    await settle();
    expect(persist).toHaveBeenCalledOnce();
    expect(storagePersistence()).toBe("granted");
    await queueIncident(account, incident("seconde"), "2026-12-15T07:01:00.000Z");
    await settle();
    expect(persist).toHaveBeenCalledOnce();
  });

  it("ne bloque pas la saisie quand le navigateur ne répond jamais", async () => {
    // Modules neufs : la demande restée sans réponse ne doit pas déborder sur les autres tests.
    vi.resetModules();
    const fresh = await import("./hseOfflineSync");
    const outbox = await import("./offline-outbox");
    const persist = vi.fn(() => new Promise<boolean>(() => undefined));
    stubStorage({ persist });
    await fresh.queueIncident(account, incident("sans réponse"), "2026-12-15T07:00:00.000Z");
    expect(persist).toHaveBeenCalledOnce();
    expect((await outbox.listForAccount(account)).map((e) => e.payload.title)).toEqual(["sans réponse"]);
  });

  it("refus ou API absente : la saisie est enregistrée quand même", async () => {
    stubStorage({ persist: async () => false });
    await queueIncident(account, incident("refus"), "2026-12-15T07:00:00.000Z");
    await settle();
    expect(storagePersistence()).toBe("denied");
    localStorage.clear();
    delete (navigator as { storage?: unknown }).storage;
    await queueIncident(account, incident("absente"), "2026-12-15T07:01:00.000Z");
    await settle();
    expect(storagePersistence()).toBe("unavailable");
    expect((await listForAccount(account)).map((e) => e.payload.title).sort()).toEqual(["absente", "refus"]);
  });

  it("une saisie refusée par la file (route non autorisée) ne déclenche aucune demande", async () => {
    const persist = vi.fn(async () => true);
    stubStorage({ persist });
    const { enqueue } = await import("./offline-outbox");
    await expect(
      enqueue({
        operationId: "f3d97219-6907-43af-a166-8aa61483e7fe", tenantId: "t", userId: USER_A, siteId: SITE,
        endpoint: "/api/v1/unknown", payload: {}, createdAt: "2026-12-15T07:00:00.000Z", status: "pending", attempts: 0,
      }),
    ).rejects.toThrow("indisponible");
    await settle();
    expect(persist).not.toHaveBeenCalled();
  });
});
