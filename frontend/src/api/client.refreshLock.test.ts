/**
 * P11-02 : rafraîchissement de session sérialisé entre onglets, et coupure réseau pendant le renouvellement qui ne
 * vaut pas perte de session. Chaque « onglet » est une instance distincte du module (mémoire propre), comme deux pages
 * de la même application ; le verrou Web Locks et le pot de cookies (simulé par `fetch`) sont partagés.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type ClientModule = typeof import("./client");

async function openTab(): Promise<ClientModule> {
  vi.resetModules();
  return import("./client");
}

/** Verrou exclusif minimal : les demandes d'un même nom passent l'une après l'autre, comme `navigator.locks`. */
function fakeLocks() {
  const tails = new Map<string, Promise<unknown>>();
  const names: string[] = [];
  return {
    names,
    request<T>(name: string, _options: unknown, callback: () => Promise<T>): Promise<T> {
      names.push(name);
      const previous = tails.get(name) ?? Promise.resolve();
      const run = previous.then(() => callback());
      tails.set(name, run.catch(() => undefined));
      return run;
    },
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, "locks");
});

describe("rafraîchissement de session entre onglets", () => {
  it("deux onglets ne présentent jamais le même cookie en même temps : le second attend la rotation du premier", async () => {
    const locks = fakeLocks();
    Object.defineProperty(navigator, "locks", { configurable: true, value: locks });
    // Pot de cookies partagé : chaque rotation réussie remplace le cookie présenté au rafraîchissement suivant.
    let cookie = 1;
    const presented: number[] = [];
    const firstResponse = deferred<Response>();
    fetchMock.mockImplementation(async () => {
      presented.push(cookie);
      if (presented.length === 1) {
        const response = await firstResponse.promise;
        cookie += 1;
        return response;
      }
      cookie += 1;
      return json(200, { access_token: "jeton-onglet-b", token_type: "bearer", expires_in: 900 });
    });
    const tabA = await openTab();
    const tabB = await openTab();
    const a = tabA.refreshSession();
    const b = tabB.refreshSession();
    await Promise.resolve();
    await Promise.resolve();
    // Tant que l'onglet A n'a pas reçu sa réponse, l'onglet B n'a rien envoyé.
    expect(fetchMock).toHaveBeenCalledTimes(1);
    firstResponse.resolve(json(200, { access_token: "jeton-onglet-a", token_type: "bearer", expires_in: 900 }));
    await expect(a).resolves.toBe(true);
    await expect(b).resolves.toBe(true);
    // B a présenté le cookie déjà renouvelé par A, jamais l'ancien (qui aurait reçu 401, puis révoqué la session).
    expect(presented).toEqual([1, 2]);
    expect(locks.names).toEqual([tabA.REFRESH_LOCK_NAME, tabA.REFRESH_LOCK_NAME]);
  });

  it("sans Web Locks (navigateur ancien), le rafraîchissement reste possible", async () => {
    fetchMock.mockResolvedValue(json(200, { access_token: "jeton", token_type: "bearer", expires_in: 900 }));
    const tab = await openTab();
    await expect(tab.refreshSession()).resolves.toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("401 suivi d'une coupure pendant le renouvellement", () => {
  it("lève une erreur réseau (statut 0) sans déclarer la session perdue", async () => {
    const tab = await openTab();
    const lost = vi.fn();
    tab.onSessionExpired(lost);
    tab.setAccessToken("jeton-expire");
    fetchMock
      .mockResolvedValueOnce(json(401, { code: "AUTH_REQUIRED", message_fr: "Session requise", details: null, request_id: null }))
      .mockRejectedValueOnce(new TypeError("Load failed"));
    const error = await tab.request("/hse/incidents", { method: "POST", body: {} }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(tab.ApiError);
    expect((error as InstanceType<ClientModule["ApiError"]>).status).toBe(0);
    expect((error as InstanceType<ClientModule["ApiError"]>).code).toBe("NETWORK_ERROR");
    expect(lost).not.toHaveBeenCalled();
    expect(tab.lastRefreshFailedOffline()).toBe(true);
  });

  it("un refus réel du serveur termine toujours la session (ADR-003 inchangé)", async () => {
    const tab = await openTab();
    const lost = vi.fn();
    tab.onSessionExpired(lost);
    tab.setAccessToken("jeton-expire");
    const refused = { code: "AUTH_REQUIRED", message_fr: "Session requise", details: null, request_id: null };
    fetchMock.mockResolvedValueOnce(json(401, refused)).mockResolvedValueOnce(json(401, refused));
    const error = await tab.request("/hse/incidents", { method: "POST", body: {} }).catch((e: unknown) => e);
    expect((error as InstanceType<ClientModule["ApiError"]>).status).toBe(401);
    expect(lost).toHaveBeenCalledOnce();
  });

  it("publie l'issue de chaque rafraîchissement, sans jeton ni cookie", async () => {
    const tab = await openTab();
    const outcomes: string[] = [];
    tab.onRefreshOutcome((outcome) => outcomes.push(outcome));
    fetchMock
      .mockResolvedValueOnce(json(200, { access_token: "jeton", token_type: "bearer", expires_in: 900 }))
      .mockResolvedValueOnce(json(401, { code: "AUTH_REQUIRED", message_fr: "", details: null, request_id: null }))
      .mockRejectedValueOnce(new TypeError("Load failed"));
    await tab.refreshSession();
    await tab.refreshSession();
    await tab.refreshSession();
    expect(outcomes).toEqual(["renouvelee", "refusee", "reseau"]);
  });
});
