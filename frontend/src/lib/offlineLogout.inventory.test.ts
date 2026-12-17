/**
 * P8-09 : l'avertissement de déconnexion annonce exactement ce que la purge efface et ce qu'elle conserve.
 * File IndexedDB réelle du module (base factice en mémoire), brouillons, profil terrain et kit d'inspection réels.
 */
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { queueIncident } from "./hseOfflineSync";
import { listForAccount, updateEntry } from "./offline-outbox";
import { listOfflineDrafts, saveOfflineDraft } from "./offlineDrafts";
import { loadFieldProfile, saveFieldProfile } from "./offlineFieldProfile";
import { loadInspectionKit, saveInspectionKit } from "./offlineInspectionKit";
import {
  describeLogout,
  inventoryBeforeLogout,
  purgeDraftsForSignedOutUser,
  sameUnsent,
  unsentCount,
  type LogoutInventory,
} from "./offlineLogout";
import { installFakeIndexedDb, seedFakeDatabase } from "./offlineTestIndexedDb";

const USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const SITE_A = "a1a1a1a1-0000-4000-8000-000000000001";
const SITE_B = "b1b1b1b1-0000-4000-8000-000000000003";
const profileA = { workspace_code: "societe-alpha", user_account_id: USER_A };
const profileB = { workspace_code: "societe-beta", user_account_id: USER_B };
const accountA = { tenantId: profileA.workspace_code, userId: USER_A };
const accountB = { tenantId: profileB.workspace_code, userId: USER_B };

function incident(siteId: string, title: string) {
  return {
    site_id: siteId,
    category: "NEAR_MISS",
    severity: "LOW",
    title,
    description: "Constat fictif saisi sur une tablette partagée.",
    occurred_at: "2026-12-15T07:00:00.000Z",
    location_note: null,
    vehicle_id: null,
    injured_count: 0,
    lost_time: false,
    immediate_actions: null,
  } as Parameters<typeof queueIncident>[1];
}

/** Ancienne saisie sans société : la montée de version la place en quarantaine. */
function seedQuarantine() {
  seedFakeDatabase("minefleet-field-outbox-v1", 1, {
    operations: {
      keyPath: "operationId",
      rows: [{
        operationId: "ancienne-sans-societe",
        tenantId: "",
        userId: USER_A,
        siteId: SITE_A,
        endpoint: "/hse/incidents",
        payload: { site_id: SITE_A, title: "Ancienne", description: "Version précédente." },
        createdAt: "2026-12-10T07:00:00.000Z",
        status: "pending",
        attempts: 0,
      }],
    },
  });
}

/** Tablette partagée : A a tout type de donnée locale, B a une saisie en attente. */
async function seedSharedTablet() {
  seedQuarantine();
  await queueIncident(accountA, incident(SITE_A, "A en attente 1"), "2026-12-15T07:00:00.000Z");
  await queueIncident(accountA, incident(SITE_A, "A en attente 2"), "2026-12-15T07:01:00.000Z");
  const refused = await queueIncident(accountA, incident(SITE_A, "A refusée"), "2026-12-15T07:02:00.000Z");
  await updateEntry({ ...refused, status: "rejected", attempts: 1, errorCode: "VALIDATION_ERROR", errorMessage: "Site fermé" });
  const sent = await queueIncident(accountA, incident(SITE_A, "A envoyée"), "2026-12-15T07:03:00.000Z");
  await updateEntry({ ...sent, status: "synchronized", attempts: 1, serverId: "srv-1", serverReference: "HSE-000001" });
  await saveOfflineDraft({
    id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
    ownerScope: `${profileA.workspace_code}:${USER_A}`,
    kind: "work_order_note",
    workOrderId: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
    note: "Note d'atelier fictive",
    createdAt: "2026-12-15T07:04:00.000Z",
  });
  saveFieldProfile({
    ...profileA,
    display_name: "Agent A",
    timezone: "Africa/Conakry",
    sites: [{ site_id: SITE_A, code: "MINE-A", name: "Mine fictive A", timezone: null }],
  });
  saveInspectionKit({
    ...profileA,
    saved_at: new Date().toISOString(),
    sites: [{ site_id: SITE_A, code: "MINE-A", name: "Mine fictive A", timezone: null }],
    templates: [{
      hse_checklist_template_id: "tpl-1",
      code: "PRE",
      name: "Prise de poste",
      version: 1,
      target_type: "PRE_SHIFT",
      items: [{ key: "epi", label: "EPI portés", critical: true }],
    }],
    vehicles: [],
  });
  await queueIncident(accountB, incident(SITE_B, "B en attente"), "2026-12-15T07:05:00.000Z");
}

let uninstall: () => void = () => undefined;
beforeEach(() => {
  uninstall = installFakeIndexedDb();
  localStorage.clear();
});
afterEach(() => uninstall());

describe("inventaire avant déconnexion", () => {
  it("compte exactement les saisies en attente, refusées, brouillons et données de terrain du compte", async () => {
    await seedSharedTablet();
    const inventory = await inventoryBeforeLogout(profileA);
    expect(inventory).toEqual<LogoutInventory>({
      waiting: 2,
      rejected: 1,
      drafts: 1,
      recorded: 1,
      fieldProfile: true,
      inspectionKit: true,
      otherAccounts: 1,
      quarantined: 1,
    });
    expect(unsentCount(inventory)).toBe(4);
  });

  it("un brouillon seul suffit à demander confirmation (il ne disparaît plus en silence)", async () => {
    await saveOfflineDraft({
      id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
      ownerScope: `${profileA.workspace_code}:${USER_A}`,
      kind: "work_order_note",
      workOrderId: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
      note: "Note d'atelier fictive",
      createdAt: "2026-12-15T07:04:00.000Z",
    });
    expect(unsentCount(await inventoryBeforeLogout(profileA))).toBe(1);
  });

  it("rien à perdre : aucune confirmation nécessaire, même avec un profil terrain", async () => {
    saveFieldProfile({ ...profileA, display_name: "Agent A", timezone: "Africa/Conakry", sites: [{ site_id: SITE_A, code: "M", name: "Mine", timezone: null }] });
    const inventory = await inventoryBeforeLogout(profileA);
    expect(unsentCount(inventory)).toBe(0);
    expect(inventory.fieldProfile).toBe(true);
  });

  it("le profil terrain d'un autre compte n'est pas annoncé comme celui de A", async () => {
    saveFieldProfile({ ...profileB, display_name: "Agent B", timezone: "Africa/Conakry", sites: [{ site_id: SITE_B, code: "M", name: "Mine", timezone: null }] });
    expect((await inventoryBeforeLogout(profileA)).fieldProfile).toBe(false);
  });

  it("sameUnsent détecte une nouvelle saisie arrivée entre l'annonce et la confirmation", async () => {
    await seedSharedTablet();
    const announced = await inventoryBeforeLogout(profileA);
    await queueIncident(accountA, incident(SITE_A, "A arrivée entre-temps"), "2026-12-15T07:06:00.000Z");
    expect(sameUnsent(announced, await inventoryBeforeLogout(profileA))).toBe(false);
    expect(sameUnsent(announced, announced)).toBe(true);
  });
});

describe("l'annonce correspond à ce que la déconnexion fait réellement", () => {
  it("chaque catégorie annoncée « supprimée » disparaît, chaque catégorie annoncée « conservée » reste intacte", async () => {
    await seedSharedTablet();
    const before = await inventoryBeforeLogout(profileA);
    const { removed, kept } = describeLogout(before);
    expect(removed.map((i) => i.key)).toEqual(["waiting", "rejected", "drafts", "recorded", "fieldProfile", "inspectionKit"]);
    expect(kept.map((i) => i.key)).toEqual(["otherAccounts", "quarantined"]);
    expect(removed.map((i) => i.text)).toEqual([
      "2 saisie(s) en attente d'envoi, jamais reçues par le serveur",
      "1 saisie(s) refusée(s) par le serveur, conservées jusqu'ici pour relecture",
      "1 brouillon(s) de note d'atelier",
      "la trace locale de 1 saisie(s) déjà enregistrée(s) (elles restent sur le serveur)",
      "votre profil terrain (démarrage hors ligne de l'application)",
      "votre kit d'inspection hors ligne",
    ]);

    await purgeDraftsForSignedOutUser(profileA);
    const after = await inventoryBeforeLogout(profileA);

    const empty: Record<string, number | boolean> = { waiting: 0, rejected: 0, drafts: 0, recorded: 0, fieldProfile: false, inspectionKit: false };
    for (const item of removed) expect(after[item.key], item.key).toBe(empty[item.key]);
    for (const item of kept) expect(after[item.key], item.key).toBe(before[item.key]);
    // Et vérifié directement dans les stockages, sans passer par l'inventaire.
    expect(await listForAccount(accountA)).toEqual([]);
    expect(await listOfflineDrafts(`${profileA.workspace_code}:${USER_A}`)).toEqual([]);
    expect(loadFieldProfile()).toBeNull();
    expect(loadInspectionKit(profileA)).toBeNull();
    expect((await listForAccount(accountB)).map((e) => e.payload.title)).toEqual(["B en attente"]);
    // Aucune catégorie n'est passée sous silence : tout ce que A possédait figure dans l'annonce.
    const announced = new Set([...removed, ...kept].map((i) => i.key));
    for (const [key, value] of Object.entries(before)) if (value) expect(announced.has(key as keyof LogoutInventory), key).toBe(true);
  });

  it("isolation : B, qui se connecte ensuite sur la tablette, ne voit jamais les saisies de A (déconnexion confirmée ou annulée)", async () => {
    await seedSharedTablet();
    // A annule : ses saisies restent, mais B n'en voit que le nombre.
    const seenByB = await inventoryBeforeLogout(profileB);
    expect(seenByB).toMatchObject({ waiting: 1, rejected: 0, drafts: 0, recorded: 0, fieldProfile: false, inspectionKit: false, otherAccounts: 3 });
    // 3 = deux en attente et une refusée de A ; sa saisie déjà enregistrée ne compte pas.
    expect((await listForAccount(accountB)).map((e) => e.payload.title)).toEqual(["B en attente"]);
    // A confirme : rien de A ne subsiste, la saisie de B est intacte.
    await purgeDraftsForSignedOutUser(profileA);
    expect((await inventoryBeforeLogout(profileB)).otherAccounts).toBe(0);
    expect((await listForAccount(accountB)).map((e) => e.payload.title)).toEqual(["B en attente"]);
  });
});
