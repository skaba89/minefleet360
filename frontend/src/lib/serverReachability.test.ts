import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { isOnline } from "./connectivity";
import {
  lastServerResponseAt,
  markNetworkFailure,
  markServerResponse,
  onServerReachabilityChange,
  resetServerReachability,
  serverRecentlyReachable,
} from "./serverReachability";

let browserOnline = true;
beforeEach(() => {
  resetServerReachability();
  browserOnline = true;
  vi.spyOn(navigator, "onLine", "get").mockImplementation(() => browserOnline);
});
afterEach(() => vi.restoreAllMocks());

it("sans réponse du serveur, seul l'état du navigateur compte", () => {
  expect(serverRecentlyReachable()).toBe(false);
  expect(lastServerResponseAt()).toBeNull();
  browserOnline = false;
  expect(isOnline()).toBe(false);
  browserOnline = true;
  expect(isOnline()).toBe(true);
});

it("une réponse du serveur prouve le réseau même si le navigateur se croit hors ligne (iOS installé)", () => {
  browserOnline = false;
  markServerResponse(1_000);
  expect(serverRecentlyReachable()).toBe(true);
  expect(lastServerResponseAt()).toBe(1_000);
  expect(isOnline()).toBe(true);
});

it("une coupure annoncée ou une requête échouée efface la preuve précédente", () => {
  browserOnline = false;
  markServerResponse(1_000);
  markNetworkFailure(2_000);
  expect(serverRecentlyReachable()).toBe(false);
  expect(isOnline()).toBe(false);
  markServerResponse(3_000);
  expect(isOnline()).toBe(true);
  window.dispatchEvent(new Event("offline"));
  expect(isOnline()).toBe(false);
});

it("prévient les écouteurs au passage à joignable et à chaque coupure, une seule fois pour des réponses répétées", () => {
  const listener = vi.fn();
  const stop = onServerReachabilityChange(listener);
  markServerResponse(1_000);
  markServerResponse(1_500);
  expect(listener).toHaveBeenCalledOnce();
  markNetworkFailure(2_000);
  expect(listener).toHaveBeenCalledTimes(2);
  stop();
  markServerResponse(3_000);
  expect(listener).toHaveBeenCalledTimes(2);
});

it("une réponse à une requête partie avant la coupure ne prouve pas le retour du réseau", () => {
  browserOnline = false;
  markNetworkFailure(2_000);
  markServerResponse(1_500); // requête partie avant la coupure, réponse arrivée après
  expect(serverRecentlyReachable()).toBe(false);
  expect(isOnline()).toBe(false);
  markServerResponse(2_500);
  expect(isOnline()).toBe(true);
});
