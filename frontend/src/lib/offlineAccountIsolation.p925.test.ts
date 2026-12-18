// @vitest-environment jsdom
/**
 * P9-25 : un compte ne lit rien d'un autre compte du même appareil, et la déconnexion efface ce qui doit l'être.
 * Complète offlineSharedDevice.test.ts (files IndexedDB) pour les stockages hors file : journal des tentatives
 * de synchronisation (mémoire de l'onglet), profil terrain et kit d'inspection (localStorage), jeton d'accès.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "../api/client";
import { clearOfflineDrafts } from "./offlineDrafts";
import { purgeAccountOutbox, purgeOutboxKeepingPending } from "./offline-outbox";
import { loadFieldProfile, saveFieldProfile } from "./offlineFieldProfile";
import { loadInspectionKit, saveInspectionKit, type InspectionKit } from "./offlineInspectionKit";
import { purgeAfterSessionExpiry, purgeDraftsForSignedOutUser } from "./offlineLogout";
import { recentSyncAttempts, recordSyncAttempt, resetSyncAttempts } from "./offlineSyncDiagnostics";

vi.mock("./offlineDrafts", () => ({ clearOfflineDrafts: vi.fn(), listOfflineDrafts: vi.fn() }));
vi.mock("./offline-outbox", () => ({
  purgeAccountOutbox: vi.fn(),
  purgeOutboxKeepingPending: vi.fn(),
  listForAccount: vi.fn(),
  listQuarantine: vi.fn(),
  countHeldForOtherAccounts: vi.fn(),
}));

const A = { workspace_code: "espace-a", user_account_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa" };
const B = { workspace_code: "espace-b", user_account_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb" };

function kit(owner: typeof A, vehicle: string): InspectionKit {
  return {
    ...owner,
    saved_at: new Date().toISOString(),
    sites: [{ site_id: `site-${owner.workspace_code}`, code: "MINE", name: "Mine fictive", timezone: null }],
    templates: [
      {
        hse_checklist_template_id: "tpl-1",
        code: "PRE",
        name: "Prise de poste",
        version: 1,
        target_type: "PRE_SHIFT",
        items: [{ key: "epi", label: "EPI portés", critical: true }],
      },
    ],
    vehicles: [{ vehicle_id: `veh-${vehicle}`, site_id: `site-${owner.workspace_code}`, fleet_number: vehicle }],
  };
}

function profile(owner: typeof A, name: string) {
  return {
    ...owner,
    display_name: name,
    timezone: "Africa/Conakry",
    sites: [{ site_id: `site-${owner.workspace_code}`, code: "S1", name: `Site ${name}`, timezone: null }],
  };
}

/** Tout ce que l'application a écrit dans le stockage durable de l'origine. */
function storedText(): string {
  const parts: string[] = [];
  for (const store of [localStorage, sessionStorage]) {
    for (let i = 0; i < store.length; i += 1) {
      const key = store.key(i)!;
      parts.push(`${key}=${store.getItem(key)}`);
    }
  }
  return parts.join("\n");
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(clearOfflineDrafts).mockResolvedValue(undefined);
  vi.mocked(purgeAccountOutbox).mockResolvedValue(undefined);
  vi.mocked(purgeOutboxKeepingPending).mockResolvedValue(undefined);
  resetSyncAttempts();
});
afterEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  setAccessToken(null);
});

describe("journal des tentatives de synchronisation (diagnostic iPhone)", () => {
  it("la déconnexion volontaire de A le vide : B, dans le même onglet, ne lit pas l'activité de A", async () => {
    recordSyncAttempt({ at: Date.now(), trigger: "bouton", outcome: "envoye", detail: "3 envoyée(s), 0 refusée(s), 1 en attente" });
    expect(recentSyncAttempts()).toHaveLength(1);
    await purgeDraftsForSignedOutUser(A);
    expect(recentSyncAttempts()).toEqual([]);
  });

  it("l'expiration de session de A le vide aussi (le compte suivant peut être un autre)", async () => {
    recordSyncAttempt({ at: Date.now(), trigger: "minuterie", outcome: "session", detail: "session" });
    await purgeAfterSessionExpiry(A);
    expect(recentSyncAttempts()).toEqual([]);
  });

  it("vidé même si la purge IndexedDB échoue", async () => {
    vi.mocked(purgeAccountOutbox).mockRejectedValue(new Error("IndexedDB bloqué"));
    recordSyncAttempt({ at: Date.now(), trigger: "bouton", outcome: "erreur", detail: "Error" });
    await expect(purgeDraftsForSignedOutUser(A)).rejects.toThrow();
    expect(recentSyncAttempts()).toEqual([]);
  });

  it("ne contient que des états, heures et compteurs : jamais de jeton ni d'identifiant de compte", () => {
    setAccessToken("jeton-fictif-de-test");
    recordSyncAttempt({ at: Date.now(), trigger: "bouton", outcome: "envoye", detail: "1 envoyée(s), 0 refusée(s), 0 en attente" });
    const text = JSON.stringify(recentSyncAttempts());
    expect(text).not.toContain("jeton-fictif-de-test");
    expect(text).not.toContain(A.user_account_id);
  });
});

describe("stockage local partagé par deux comptes de sociétés différentes", () => {
  it("le kit d'inspection de A n'est jamais servi à B, et la déconnexion de A l'efface", async () => {
    saveInspectionKit(kit(A, "CAM-A1"));
    expect(loadInspectionKit(B)).toBeNull();
    // La déconnexion de B ne touche pas le kit de A ; celle de A l'efface.
    await purgeDraftsForSignedOutUser(B);
    expect(loadInspectionKit(A)?.vehicles[0]?.fleet_number).toBe("CAM-A1");
    await purgeDraftsForSignedOutUser(A);
    expect(loadInspectionKit(A)).toBeNull();
    expect(storedText()).not.toContain("CAM-A1");
  });

  it("après la déconnexion de A, plus rien du compte A dans le stockage durable", async () => {
    saveFieldProfile(profile(A, "Agent A"));
    saveInspectionKit(kit(A, "CAM-A1"));
    expect(storedText()).toContain(A.user_account_id);
    await purgeDraftsForSignedOutUser(A);
    const left = storedText();
    expect(left).not.toContain(A.user_account_id);
    expect(left).not.toContain("Agent A");
    expect(loadFieldProfile()).toBeNull();
  });

  it("le profil terrain est à place unique : la connexion de B remplace celui de A, sans mélange", () => {
    saveFieldProfile(profile(A, "Agent A"));
    saveFieldProfile(profile(B, "Agent B"));
    const stored = loadFieldProfile();
    expect(stored?.user_account_id).toBe(B.user_account_id);
    expect(storedText()).not.toContain("Agent A");
    expect(storedText()).not.toContain(A.user_account_id);
  });

  it("le jeton d'accès reste en mémoire : jamais écrit dans localStorage ni sessionStorage", () => {
    setAccessToken("jeton-fictif-de-test");
    expect(storedText()).not.toContain("jeton-fictif-de-test");
  });
});
