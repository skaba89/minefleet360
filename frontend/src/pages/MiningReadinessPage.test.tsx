import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, call, read } from "../api/client";
import { MiningReadinessPage } from "./MiningReadinessPage";

let grants: {
  role_code: string;
  scope_type: string;
  site_id: string | null;
}[] = [];
vi.mock("../auth/AuthContext", () => ({
  useMe: () => ({ user_account_id: "u1", timezone: "Africa/Conakry", grants }),
}));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId: "s1", timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({
  ...(await original<typeof import("../api/client")>()),
  read: vi.fn(),
  call: vi.fn(),
}));

const revision = {
  revision_id: "rev-1",
  version: 2,
  provenance: "Levé topo 2026-11",
  created_at: "2026-11-20T08:00:00Z",
  report_count: 1,
  status: "DRAFT",
  approved_report_id: null,
  approved_by: null,
  approved_at: null,
};
const report = {
  report_id: "rep-1",
  digest_version: "mining-readiness-v1",
  evidence_digest: "a".repeat(64),
  tolerance_m: 2,
  actor_user_id: "u9",
  created_at: "2026-11-21T09:30:00Z",
  finding_count: 1,
  tolerance_qualification_id: "qual-1",
  evidence_kind: "HISTORICAL_TECHNICAL_INSPECTION",
};
const detail = {
  summary: report,
  findings: [{ code: "MISSING_RESTRICTION", segment_id: "seg-1" }],
};
const review = {
  report_id: "rep-1",
  digest_version: "mining-readiness-v1",
  evidence_digest: "a".repeat(64),
  decisions: [
    {
      decision_id: "dec-1",
      report_id: "rep-1",
      stage: "TECHNICAL",
      decision: "APPROVED",
      actor_user_id: "u8",
      reason: "Réseau conforme au levé",
      created_at: "2026-11-21T10:00:00Z",
      evidence_kind: "MINING_REVIEW_DECISION",
    },
  ],
  evidence_kind: "MINING_REVIEW_HISTORY",
};

const REPORTS = "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports";
const QUALIFICATIONS = "/sites/{site_id}/mining/tolerance-qualifications";

const proposedQualification = {
  qualification_id: "qual-proposee",
  status: "PROPOSED",
  tolerance_m: 1.5,
  survey_source: "Campagne topo",
  measurement_method: "Traverse totale",
  instrument_precision_m: 0.02,
  surveyed_on: "2026-11-19",
  responsible_user_id: "u9",
  referential_version: "topo-ref-v3",
  justification: "Levé périmétrique",
  proposed_by: "u1",
  approved_by: null,
  created_at: "2026-11-20T07:00:00Z",
  approved_at: null,
  retired_at: null,
};
const approvedQualification = {
  ...proposedQualification,
  qualification_id: "qual-approuvee",
  status: "APPROVED",
  tolerance_m: 2,
  measurement_method: "GNSS RTK",
  approved_by: "u8",
  approved_at: "2026-11-20T08:00:00Z",
};
const surveyors = [
  { user_account_id: "u9", display_name: "Topographe Test" },
  { user_account_id: "u1", display_name: "Exploitation Test" },
];

function mockRead() {
  vi.mocked(read)
    .mockReset()
    .mockImplementation(async (path: string) => {
      if (path === "/sites/{site_id}/mining/revisions") return [revision] as never;
      if (path === `${REPORTS}/{report_id}/review`) return review as never;
      if (path === `${REPORTS}/{report_id}`) return detail as never;
      if (path === REPORTS) return { items: [report], next_cursor: null } as never;
      if (path === QUALIFICATIONS) return [proposedQualification, approvedQualification] as never;
      if (path === "/sites/{site_id}/mining/surveyors") return surveyors as never;
      throw new Error(`chemin inattendu : ${path}`);
    });
}

function show() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <MiningReadinessPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  grants = [{ role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null }];
  mockRead();
  vi.mocked(call)
    .mockReset()
    .mockResolvedValue({ data: {}, etag: null } as never);
});
afterEach(() => {
  cleanup();
});

it("liste les relevés d'un levé et détaille preuves, anomalies et historique", async () => {
  show();
  expect(await screen.findByText(/Version 2/)).toBeTruthy();
  expect(await screen.findByText("2.00 m")).toBeTruthy();
  fireEvent.click(await screen.findByRole("button", { name: "Examiner" }));
  expect(await screen.findByText("a".repeat(64))).toBeTruthy();
  expect(screen.getByText("MISSING_RESTRICTION")).toBeTruthy();
  expect(screen.getByText("Réseau conforme au levé")).toBeTruthy();
  expect(screen.getByText("Étape technique")).toBeTruthy();
  expect(read).toHaveBeenCalledWith("/sites/{site_id}/mining/revisions", {
    path: { site_id: "s1" },
  });
  expect(read).toHaveBeenCalledWith(REPORTS, {
    path: { site_id: "s1", revision_id: "rev-1" },
    query: { limit: 50 },
  });
});

it("propose les décisions aux détenteurs de la permission et soumet un rejet motivé", async () => {
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Examiner" }));
  fireEvent.click(await screen.findByRole("button", { name: "Rejeter ce relevé" }));
  expect(await screen.findByText(/Rejeter le relevé du/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText(/Motif/), {
    target: { value: "Le relevé est antérieur au dernier levé." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Rejeter" }));
  await waitFor(() =>
    expect(call).toHaveBeenCalledWith(
      "post",
      `${REPORTS}/{report_id}/reject`,
      expect.objectContaining({
        path: { site_id: "s1", revision_id: "rev-1", report_id: "rep-1" },
        body: {
          stage: "TECHNICAL",
          reason: "Le relevé est antérieur au dernier levé.",
        },
      }),
    ),
  );
});

it("ne propose aucune décision sans la permission correspondante", async () => {
  grants = [{ role_code: "DISPATCHER", scope_type: "SITE", site_id: "s1" }];
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Examiner" }));
  await waitFor(() => expect(screen.getByText("MISSING_RESTRICTION")).toBeTruthy());
  expect(screen.queryByRole("button", { name: "Rejeter ce relevé" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Approuver ce relevé" })).toBeNull();
});

it("signale l'erreur du serveur quand la décision est refusée", async () => {
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Examiner" }));
  fireEvent.click(await screen.findByRole("button", { name: "Approuver ce relevé" }));
  vi.mocked(call).mockRejectedValueOnce(
    new ApiError(422, {
      code: "SELF_APPROVAL_FORBIDDEN",
      message_fr: "Cette action doit être validée par une autre personne que son auteur.",
      details: null,
      request_id: null,
    }),
  );
  fireEvent.click(screen.getByLabelText(/Motif/), {
    target: { value: "Je valide mon propre relevé." },
  });
  // Le bouton « Approuver » du panneau de décision est le submit du formulaire ;
  // le bouton de ligne des qualifications porte le même nom accessible.
  const approveSubmit = screen
    .getAllByRole("button", { name: "Approuver" })
    .find((b) => (b as HTMLButtonElement).type === "submit")!;
  fireEvent.click(approveSubmit);
  expect(await screen.findByText(/autre personne que son auteur/)).toBeTruthy();
});

it("permet à la direction de publier un relevé propre après les deux approbations", async () => {
  grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null }];
  const cleanReport = { ...report, finding_count: 0 };
  const completeReview = {
    ...review,
    decisions: [
      ...review.decisions,
      {
        decision_id: "dec-2",
        report_id: "rep-1",
        stage: "HSE",
        decision: "APPROVED",
        actor_user_id: "u7",
        reason: "Contrôle HSE indépendant",
        created_at: "2026-11-21T11:00:00Z",
        evidence_kind: "MINING_REVIEW_DECISION",
      },
    ],
  };
  vi.mocked(read).mockImplementation(async (path: string) => {
    if (path === "/sites/{site_id}/mining/revisions") return [revision] as never;
    if (path === `${REPORTS}/{report_id}/review`) return completeReview as never;
    if (path === `${REPORTS}/{report_id}`) return { summary: cleanReport, findings: [] } as never;
    if (path === REPORTS) return { items: [cleanReport], next_cursor: null } as never;
    if (path === QUALIFICATIONS) return [proposedQualification, approvedQualification] as never;
    if (path === "/sites/{site_id}/mining/surveyors") return surveyors as never;
    throw new Error(`chemin inattendu : ${path}`);
  });

  show();
  fireEvent.click(await screen.findByRole("button", { name: "Examiner" }));
  const publish = await screen.findByRole("button", {
    name: "Publier le levé approuvé",
  });
  await waitFor(() => expect((publish as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(publish);
  fireEvent.click(await screen.findByRole("button", { name: "Confirmer la publication" }));

  await waitFor(() =>
    expect(call).toHaveBeenCalledWith("post", `${REPORTS}/{report_id}/publish`, {
      path: { site_id: "s1", revision_id: "rev-1", report_id: "rep-1" },
    }),
  );
});

it("liste les qualifications et soumet une proposition complète (OPS)", async () => {
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Proposer une qualification" }));
  expect(await screen.findByText(/Proposer une qualification de tolérance/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText(/Tolérance \(m/), { target: { value: "1.5" } });
  fireEvent.change(screen.getByLabelText(/Source du levé/), { target: { value: "Campagne topo 2026-11" } });
  fireEvent.change(screen.getByLabelText(/Méthode de mesure/), { target: { value: "Traverse totale" } });
  fireEvent.change(screen.getByLabelText(/Précision d'instrument/), { target: { value: "0.02" } });
  fireEvent.change(screen.getByLabelText(/Date du levé/), { target: { value: "2026-11-20" } });
  fireEvent.change(screen.getByLabelText(/Version du référentiel/), { target: { value: "topo-ref-v3" } });
  fireEvent.change(screen.getByLabelText(/Justification technique/), {
    target: { value: "Levé périmétrique du réseau." },
  });
  fireEvent.change(screen.getByLabelText(/Responsable du levé/), { target: { value: "u9" } });
  fireEvent.click(screen.getByRole("button", { name: "Proposer" }));
  await waitFor(() =>
    expect(call).toHaveBeenCalledWith(
      "post",
      QUALIFICATIONS,
      expect.objectContaining({
        path: { site_id: "s1" },
        body: {
          tolerance_m: 1.5,
          survey_source: "Campagne topo 2026-11",
          measurement_method: "Traverse totale",
          instrument_precision_m: 0.02,
          surveyed_on: "2026-11-20",
          referential_version: "topo-ref-v3",
          justification: "Levé périmétrique du réseau.",
          responsible_user_id: "u9",
        },
      }),
    ),
  );
});

it("gère les actions de cycle de vie selon les permissions (HSE)", async () => {
  grants = [{ role_code: "HSE", scope_type: "TENANT", site_id: null }];
  show();
  // HSE approuve une qualification proposée mais ne peut ni proposer ni retirer.
  fireEvent.click(await screen.findByRole("button", { name: "Approuver" }));
  expect(await screen.findByText(/engage les quatre yeux/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Proposer une qualification" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Retirer" })).toBeNull();
  const approveButtons = screen.getAllByRole("button", { name: "Approuver" });
  fireEvent.click(approveButtons[approveButtons.length - 1]!);
  await waitFor(() =>
    expect(call).toHaveBeenCalledWith(
      "post",
      `${QUALIFICATIONS}/{qualification_id}/approve`,
      expect.objectContaining({
        path: { site_id: "s1", qualification_id: "qual-proposee" },
      }),
    ),
  );
});

it("enregistre un relevé depuis la qualification approuvée (OPS)", async () => {
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Enregistrer un relevé de préparation" }));
  const selector = (await screen.findByLabelText(/Qualification du levé/)) as HTMLSelectElement;
  const values = Array.from(selector.options).map((o) => o.value);
  expect(values).toContain("qual-approuvee");
  expect(values).not.toContain("qual-proposee");
  fireEvent.change(selector, { target: { value: "qual-approuvee" } });
  const tolerance = (await screen.findByLabelText(/Tolérance appliquée/)) as HTMLInputElement;
  await waitFor(() => expect(tolerance.value).toBe("2"));
  fireEvent.click(screen.getByRole("button", { name: "Enregistrer le relevé" }));
  await waitFor(() =>
    expect(call).toHaveBeenCalledWith(
      "post",
      REPORTS,
      expect.objectContaining({
        path: { site_id: "s1", revision_id: "rev-1" },
        body: { tolerance_m: 2, tolerance_qualification_id: "qual-approuvee" },
      }),
    ),
  );
});
