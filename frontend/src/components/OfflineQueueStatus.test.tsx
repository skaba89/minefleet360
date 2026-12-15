import { act, cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { countUnrecorded, syncAccount } from "../lib/hseOfflineSync";
import { registerQueue } from "../lib/offlineEntryInfo";
import { OfflineQueueStatus } from "./OfflineQueueStatus";

const me = { workspace_code: "espace", user_account_id: "u1", mfa_enrollment_required: false };
let online = true;
vi.mock("../auth/AuthContext", () => ({ useMe: () => me }));
vi.mock("../lib/connectivity", () => ({ useConnectivity: () => online }));
vi.mock("../lib/hseOfflineSync", async (original) => ({
  ...(await original<typeof import("../lib/hseOfflineSync")>()), countUnrecorded: vi.fn(), syncAccount: vi.fn(),
}));

beforeEach(() => {
  online = true;
  me.mfa_enrollment_required = false;
  vi.mocked(syncAccount).mockReset();
  vi.mocked(syncAccount).mockResolvedValue({ kind: "done", synchronized: 1, rejected: 0, waiting: 0 });
});
afterEach(cleanup);
const show = async () => { await act(async () => { render(<MemoryRouter><OfflineQueueStatus /></MemoryRouter>); }); };

it("envoie en arrière-plan puis disparaît quand tout est enregistré", async () => {
  vi.mocked(countUnrecorded).mockReset();
  vi.mocked(countUnrecorded).mockResolvedValueOnce({ waiting: 2, rejected: 0 }).mockResolvedValue({ waiting: 0, rejected: 0 });
  await show();
  expect(syncAccount).toHaveBeenCalledExactlyOnceWith({ tenantId: "espace", userId: "u1" });
  expect(screen.queryByRole("link")).toBeNull();
});

it("signale les saisies restantes et les refus avec un lien vers la liste", async () => {
  vi.mocked(countUnrecorded).mockReset();
  vi.mocked(countUnrecorded).mockResolvedValue({ waiting: 1, rejected: 2 });
  await show();
  const link = screen.getByRole("link", { name: "1 saisie(s) à envoyer, 2 refusée(s)" });
  expect(link.getAttribute("href")).toBe("/mes-saisies");
});

it("n'envoie rien hors ligne, avant l'enrôlement du second facteur ou si une file affichée s'en charge", async () => {
  vi.mocked(countUnrecorded).mockReset();
  vi.mocked(countUnrecorded).mockResolvedValue({ waiting: 1, rejected: 0 });
  online = false;
  await show();
  cleanup();
  online = true;
  me.mfa_enrollment_required = true;
  await show();
  cleanup();
  me.mfa_enrollment_required = false;
  const release = registerQueue();
  await show();
  expect(syncAccount).not.toHaveBeenCalled();
  expect(screen.getByRole("link").textContent).toBe("1 saisie(s) à envoyer");
  release();
});

it("au retour du réseau, envoie tout de suite sans attendre la minuterie, puis vérifie toutes les 15 s", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  try {
    vi.mocked(countUnrecorded).mockReset();
    vi.mocked(countUnrecorded).mockResolvedValue({ waiting: 1, rejected: 0 });
    online = false;
    const view = render(<MemoryRouter><OfflineQueueStatus /></MemoryRouter>);
    await act(async () => undefined);
    expect(syncAccount).not.toHaveBeenCalled();
    online = true;
    await act(async () => { view.rerender(<MemoryRouter><OfflineQueueStatus /></MemoryRouter>); });
    expect(syncAccount).toHaveBeenCalledOnce();
    await act(async () => { vi.advanceTimersByTime(15_000); });
    expect(syncAccount).toHaveBeenCalledTimes(2);
  } finally {
    vi.useRealTimers();
  }
});
