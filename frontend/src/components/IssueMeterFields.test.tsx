import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";

import { read } from "../api/client";
import { IssueMeterFields, issueMeterKind, useVehicleMeters, type IssueMeterKind } from "./IssueMeterFields";

vi.mock("../api/client", async (original) => ({
  ...await original<typeof import("../api/client")>(),
  read: vi.fn(),
}));

function Form() {
  const meters = useVehicleMeters("v1");
  const [chosen, setChosen] = useState<"" | IssueMeterKind>("");
  const [value, setValue] = useState("");
  const kind = issueMeterKind(meters, chosen);
  return <IssueMeterFields vehicleSelected meters={meters} kind={kind} value={value} onKind={setChosen} onValue={setValue} />;
}

function show(category: { has_odometer: boolean; has_hour_meter: boolean } | null) {
  vi.mocked(read).mockImplementation(((path: string) =>
    category === null
      ? Promise.reject(new Error("hors ligne"))
      : Promise.resolve(path === "/vehicle-categories"
        ? [{ vehicle_category_id: "c1", ...category }]
        : { vehicle_id: "v1", vehicle_category_id: "c1" })) as never);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><Form /></QueryClientProvider>);
}

const select = () => screen.getByLabelText<HTMLSelectElement>("Compteur");

afterEach(() => { cleanup(); vi.clearAllMocks(); });

it("retient d'office le seul compteur du véhicule et exige sa valeur", async () => {
  show({ has_odometer: false, has_hour_meter: true });
  await waitFor(() => expect(select().value).toBe("HOUR_METER"));
  expect(select().options).toHaveLength(1);
  expect(screen.getByLabelText<HTMLInputElement>("Valeur (h)").required).toBe(true);
});

it("exige un choix quand le véhicule a deux compteurs", async () => {
  show({ has_odometer: true, has_hour_meter: true });
  await waitFor(() => expect(select().required).toBe(true));
  expect(select().value).toBe("");
  fireEvent.change(select(), { target: { value: "ODOMETER" } });
  expect(screen.getByLabelText<HTMLInputElement>("Valeur (km)").required).toBe(true);
});

it("ne demande aucun relevé à un véhicule sans compteur", async () => {
  show({ has_odometer: false, has_hour_meter: false });
  await screen.findByText(/n'a pas de compteur/);
  expect(screen.queryByLabelText("Compteur")).toBeNull();
});

it("hors ligne, laisse saisir et rappelle la règle sans bloquer", () => {
  show(null);
  expect(select().required).toBe(false);
  expect(screen.getByText(/obligatoire si le véhicule possède un compteur/)).toBeTruthy();
});
