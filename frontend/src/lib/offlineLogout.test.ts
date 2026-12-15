import { beforeEach, expect, it, vi } from "vitest";
import { clearOfflineDrafts } from "./offlineDrafts";
import { purgeAccountOutbox } from "./offline-outbox";
import { purgeDraftsForSignedOutUser } from "./offlineLogout";
import { loadInspectionKit, saveInspectionKit } from "./offlineInspectionKit";

vi.mock("./offlineDrafts", () => ({ clearOfflineDrafts: vi.fn() }));
vi.mock("./offline-outbox", () => ({ purgeAccountOutbox: vi.fn() }));
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(clearOfflineDrafts).mockResolvedValue(undefined);
  vi.mocked(purgeAccountOutbox).mockResolvedValue(undefined);
});

const profile = {
  workspace_code: "minefleet",
  user_account_id: "33333333-3333-4333-8333-333333333333",
};

it("purge les brouillons du compte et toute sa file locale (et seulement la sienne)", async () => {
  await purgeDraftsForSignedOutUser(profile);
  expect(clearOfflineDrafts).toHaveBeenCalledExactlyOnceWith(
    "minefleet:33333333-3333-4333-8333-333333333333",
  );
  expect(purgeAccountOutbox).toHaveBeenCalledExactlyOnceWith({
    tenantId: "minefleet",
    userId: "33333333-3333-4333-8333-333333333333",
  });
});

it("tente toujours la purge outbox si les brouillons échouent", async () => {
  vi.mocked(clearOfflineDrafts).mockRejectedValue(new Error("Stockage indisponible"));
  await expect(purgeDraftsForSignedOutUser(profile)).rejects.toThrow("pas pu être confirmée");
  expect(purgeAccountOutbox).toHaveBeenCalledOnce();
});

it("signale l'échec outbox sans déclarer la purge réussie", async () => {
  vi.mocked(purgeAccountOutbox).mockRejectedValue(new Error("IndexedDB bloqué"));
  await expect(purgeDraftsForSignedOutUser(profile)).rejects.toThrow("pas pu être confirmée");
  expect(clearOfflineDrafts).toHaveBeenCalledOnce();
});

it("la déconnexion volontaire efface aussi le kit d'inspection hors ligne", async () => {
  saveInspectionKit({
    workspace_code: profile.workspace_code,
    user_account_id: profile.user_account_id,
    saved_at: new Date().toISOString(),
    sites: [{ site_id: "site-1", code: "MINE", name: "Mine fictive", timezone: null }],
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
    vehicles: [],
  });
  expect(loadInspectionKit(profile)).not.toBeNull();
  await purgeDraftsForSignedOutUser(profile);
  expect(loadInspectionKit(profile)).toBeNull();
});

it("la déconnexion de A laisse le kit d'inspection d'un autre compte de la tablette", async () => {
  const other = { workspace_code: "autre-societe", user_account_id: "44444444-4444-4444-8444-444444444444" };
  saveInspectionKit({
    ...other,
    saved_at: new Date().toISOString(),
    sites: [{ site_id: "site-2", code: "MINE2", name: "Mine fictive 2", timezone: null }],
    templates: [
      {
        hse_checklist_template_id: "tpl-2",
        code: "PRE",
        name: "Prise de poste",
        version: 1,
        target_type: "PRE_SHIFT",
        items: [{ key: "epi", label: "EPI portés", critical: true }],
      },
    ],
    vehicles: [],
  });
  await purgeDraftsForSignedOutUser(profile);
  expect(loadInspectionKit(other)).not.toBeNull();
});
