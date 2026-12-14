import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, call, read, type Schemas } from "../api/client";
import { GatewayCredentialPanel } from "./GatewayCredentialPanel";

vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn(), call: vi.fn() }));

type Credential = Schemas["CredentialOut"];
const gateway = { gateway_id: "g1", site_id: "s1", external_id: "GW-1", status: "REGISTERED", source_kind: "PHYSICAL" } as Schemas["GatewayOut"];
const TOKEN = "iot_tenant.cccccccc-1.secret-fictif";
const inDays = (n: number) => new Date(Date.now() + n * 86_400_000).toISOString();
const credential = (id: string, extra: Partial<Credential> = {}): Credential => ({
  credential_id: id, created_at: "2026-12-01T08:00:00Z", expires_at: inDays(60), revoked_at: null, status: "USABLE", ...extra,
});
let items: Credential[];
let client: QueryClient;

beforeEach(() => {
  items = [];
  vi.mocked(read).mockReset();
  vi.mocked(read).mockImplementation((async () => items) as never);
  vi.mocked(call).mockReset();
});
afterEach(cleanup);

function show(shown = gateway) {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><GatewayCredentialPanel gateway={shown} timeZone="Africa/Conakry" onClose={() => undefined} /></QueryClientProvider>);
}
const issueForm = () => screen.findByRole("form", { name: "Émettre un identifiant" });
const enabled = (name: string) => waitFor(() => {
  const button = screen.getByRole("button", { name }) as HTMLButtonElement;
  expect(button.disabled).toBe(false);
  return button;
});

it("affiche le jeton une seule fois et ne le garde dans aucun cache", async () => {
  vi.mocked(call).mockImplementation((async () => {
    items = [credential("cccccccc-1")];
    return { data: { credential_id: "cccccccc-1", expires_at: inDays(30), token: TOKEN }, etag: null };
  }) as never);
  const view = show();
  expect(await screen.findByText(/ne peut pas envoyer de mesures/)).toBeTruthy();
  fireEvent.change(within(await issueForm()).getByLabelText("Durée de validité (jours)"), { target: { value: "30" } });
  fireEvent.click(await enabled("Émettre un identifiant"));
  expect(await screen.findByText(TOKEN)).toBeTruthy();
  expect(call).toHaveBeenCalledWith("post", "/iot/gateways/{gateway_id}/credentials", { path: { gateway_id: "g1" }, body: { expires_in_days: 30 } });
  const cached = JSON.stringify([
    client.getQueryCache().getAll().map((q) => q.state), client.getMutationCache().getAll().map((m) => m.state),
    { ...localStorage }, { ...sessionStorage }, location.href,
  ]);
  expect(cached).not.toContain("secret-fictif");
  fireEvent.click(screen.getByRole("button", { name: "J'ai enregistré le jeton" }));
  expect(screen.queryByText(TOKEN)).toBeNull();
  view.unmount();
  show();
  expect(await screen.findByText("cccccccc")).toBeTruthy();
  expect(document.body.textContent).not.toContain("secret-fictif");
});

it("signale qu'un identifiant a pu être créé quand la réponse se perd, pas après un refus", async () => {
  vi.mocked(call).mockRejectedValue(new ApiError(0, { code: "NETWORK_ERROR", message_fr: "Connexion impossible.", details: null, request_id: null }));
  show();
  await issueForm();
  fireEvent.click(await enabled("Émettre un identifiant"));
  expect((await screen.findByRole("alert")).textContent).toContain("s'il figure dans la liste, révoquez-le");
  await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
  expect(call).toHaveBeenCalledTimes(1);

  vi.mocked(call).mockRejectedValue(new ApiError(409, { code: "CONFLICT", message_fr: "Deux identifiants sont déjà utilisables.", details: null, request_id: null }));
  fireEvent.click(await enabled("Émettre un identifiant"));
  await waitFor(() => expect(screen.getByRole("alert").textContent?.trim()).toBe("Deux identifiants sont déjà utilisables."));
});

it("révoque après confirmation, en annonçant la coupure du dernier identifiant", async () => {
  items = [credential("aaaaaaaa-1", { expires_at: inDays(3) }), credential("bbbbbbbb-2", { status: "EXPIRED", expires_at: inDays(-3) })];
  vi.mocked(call).mockResolvedValue({ data: undefined, etag: null } as never);
  show();
  expect(await screen.findByText("Expire dans 3 jour(s)")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Révoquer bbbbbbbb" })).toBeNull();
  fireEvent.click(await enabled("Révoquer aaaaaaaa"));
  const confirm = within(screen.getByRole("group", { name: "Confirmer la révocation de aaaaaaaa" }));
  expect(confirm.getByText(/seul identifiant utilisable/)).toBeTruthy();
  expect(call).not.toHaveBeenCalled();
  fireEvent.click(confirm.getByRole("button", { name: "Annuler" }));
  expect(call).not.toHaveBeenCalled();
  fireEvent.click(await enabled("Révoquer aaaaaaaa"));
  fireEvent.click(await enabled("Révoquer définitivement"));
  await waitFor(() => expect(call).toHaveBeenCalledWith("post", "/iot/gateways/{gateway_id}/credentials/{credential_id}/revoke", {
    path: { gateway_id: "g1", credential_id: "aaaaaaaa-1" },
  }));
});

it("plafonne à deux identifiants et refuse une passerelle simulée ou retirée", async () => {
  items = [credential("aaaaaaaa-1"), credential("bbbbbbbb-2")];
  show();
  expect((await screen.findByRole("note")).textContent).toContain("Deux identifiants sont utilisables");
  expect(screen.queryByRole("form")).toBeNull();
  for (const extra of [{ source_kind: "SIMULATED" }, { status: "RETIRED" }] as Partial<Schemas["GatewayOut"]>[]) {
    cleanup();
    show({ ...gateway, ...extra });
    expect((await screen.findByRole("note")).textContent).toContain("Seule une passerelle physique");
    // La révocation reste possible sur une passerelle retirée.
    expect(await enabled("Révoquer aaaaaaaa")).toBeTruthy();
  }
});
