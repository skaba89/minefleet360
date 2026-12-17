/**
 * P8-09 : ce que la fenêtre de déconnexion AFFICHE correspond à ce que la purge réelle FAIT, sur la file IndexedDB
 * réelle (base factice en mémoire) d'une tablette partagée par deux comptes.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";

import { queueIncident } from "../lib/hseOfflineSync";
import { listForAccount, updateEntry } from "../lib/offline-outbox";
import { listOfflineDrafts, saveOfflineDraft } from "../lib/offlineDrafts";
import { loadFieldProfile, saveFieldProfile } from "../lib/offlineFieldProfile";
import { inventoryBeforeLogout, purgeDraftsForSignedOutUser } from "../lib/offlineLogout";
import { installFakeIndexedDb } from "../lib/offlineTestIndexedDb";
import { LogoutConfirmDialog } from "./LogoutConfirmDialog";

const USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const SITE = "a1a1a1a1-0000-4000-8000-000000000001";
const profileA = { workspace_code: "societe-alpha", user_account_id: USER_A, mfa_enrollment_required: false };
const accountA = { tenantId: "societe-alpha", userId: USER_A };
const accountB = { tenantId: "societe-beta", userId: USER_B };

const incident = (title: string) => ({
  site_id: SITE,
  category: "NEAR_MISS",
  severity: "LOW",
  title,
  description: "Constat fictif.",
  occurred_at: "2026-12-15T07:00:00.000Z",
  location_note: null,
  vehicle_id: null,
  injured_count: 0,
  lost_time: false,
  immediate_actions: null,
}) as Parameters<typeof queueIncident>[1];

let uninstall: () => void = () => undefined;
beforeEach(() => {
  uninstall = installFakeIndexedDb();
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  uninstall();
});

it("chaque ligne « supprimé » disparaît réellement de l'appareil, chaque ligne « conservé » y reste", async () => {
  await queueIncident(accountA, incident("A en attente"), "2026-12-15T07:00:00.000Z");
  const refused = await queueIncident(accountA, incident("A refusée"), "2026-12-15T07:01:00.000Z");
  await updateEntry({ ...refused, status: "rejected", attempts: 1, errorCode: "VALIDATION_ERROR" });
  await saveOfflineDraft({
    id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
    ownerScope: `societe-alpha:${USER_A}`,
    kind: "work_order_note",
    workOrderId: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
    note: "Note fictive",
    createdAt: "2026-12-15T07:02:00.000Z",
  });
  saveFieldProfile({
    workspace_code: "societe-alpha",
    user_account_id: USER_A,
    display_name: "Agent A",
    timezone: "Africa/Conakry",
    sites: [{ site_id: SITE, code: "MINE", name: "Mine fictive", timezone: null }],
  });
  await queueIncident(accountB, incident("B en attente"), "2026-12-15T07:03:00.000Z");

  let confirmed = false;
  render(
    <LogoutConfirmDialog
      owner={profileA}
      initial={await inventoryBeforeLogout(profileA)}
      onCancel={() => undefined}
      onConfirm={async () => {
        await purgeDraftsForSignedOutUser(profileA);
        confirmed = true;
      }}
    />,
  );
  const dialog = screen.getByRole("alertdialog");
  const lines = (name: string) => within(within(dialog).getByRole("list", { name })).getAllByRole("listitem").map((li) => li.textContent);
  expect(lines("Supprimé de cet appareil")).toEqual([
    "1 saisie(s) en attente d'envoi, jamais reçues par le serveur",
    "1 saisie(s) refusée(s) par le serveur, conservées jusqu'ici pour relecture",
    "1 brouillon(s) de note d'atelier",
    "votre profil terrain (démarrage hors ligne de l'application)",
  ]);
  expect(lines("Conservé")).toEqual([
    "1 saisie(s) d'autres comptes de cette tablette, qui attendent leur auteur",
    "tout ce que le serveur a déjà enregistré, consultable après reconnexion",
  ]);

  fireEvent.click(within(dialog).getByRole("checkbox"));
  fireEvent.click(within(dialog).getByRole("button", { name: "Supprimer de l'appareil et se déconnecter" }));
  await waitFor(() => expect(confirmed).toBe(true));

  // Supprimé : la saisie en attente, la refusée, le brouillon, le profil terrain de A.
  expect(await listForAccount(accountA)).toEqual([]);
  expect(await listOfflineDrafts(`societe-alpha:${USER_A}`)).toEqual([]);
  expect(loadFieldProfile()).toBeNull();
  // Conservé : la saisie de B, intacte et toujours invisible pour A.
  expect((await listForAccount(accountB)).map((e) => [e.payload.title, e.status])).toEqual([["B en attente", "pending"]]);
});
