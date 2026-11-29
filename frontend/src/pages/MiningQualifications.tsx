import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { call, read, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { Badge, DataState } from "../components/common";
import { ActionForm } from "../components/forms";
import { MINING_TOLERANCE_STATUS, MINING_TOLERANCE_STATUS_TONE, label } from "../lib/labels";
import { can } from "../lib/permissions";

type Qualification = Schemas["ToleranceQualificationOut"];
type Surveyor = Schemas["SurveyorOut"];

type Panel =
  | { kind: "propose" }
  | { kind: "approve"; qualification: Qualification }
  | { kind: "retire"; qualification: Qualification }
  | null;

/**
 * Qualifications de tolérance du site : chaque tolérance est une valeur mesurée,
 * justifiée et approuvée indépendamment (quatre yeux). La liste reste
 * historique — un relevé ne référence qu'une qualification APPROVED courante,
 * mais les qualifications retirées restent visibles pour leurs relevés liés.
 */
export function QualificationsSection({ siteId }: { siteId: string }) {
  const me = useMe();
  const queryClient = useQueryClient();
  const [panel, setPanel] = useState<Panel>(null);
  const qualifications = useQuery({
    queryKey: ["mining-tolerances", siteId],
    queryFn: () =>
      read("/sites/{site_id}/mining/tolerance-qualifications", {
        path: { site_id: siteId },
        query: { limit: 50 },
      }),
  });
  const rows = qualifications.data ?? [];
  const recordable = can(me.grants, "dispatch.readiness.record", siteId);
  const approvable = can(me.grants, "dispatch.readiness.approve", siteId);
  const refresh = () => {
    setPanel(null);
    void queryClient.invalidateQueries({ queryKey: ["mining-tolerances"] });
  };

  return (
    <div className="card">
      <div className="page-head">
        <h2>Qualifications de tolérance</h2>
        {recordable && (
          <button type="button" className="primary" onClick={() => setPanel({ kind: "propose" })}>
            Proposer une qualification
          </button>
        )}
      </div>
      <p className="muted small">
        Chaque tolérance est mesurée, justifiée et approuvée par une autre personne que son auteur et que le
        responsable du levé. Un relevé de préparation ne peut référencer qu'une qualification approuvée courante ; les
        qualifications retirées restent listées pour l'historique de leurs relevés.
      </p>
      <DataState
        loading={qualifications.isLoading}
        error={qualifications.error}
        empty={rows.length === 0}
        emptyText="Aucune qualification pour ce site : proposez d'abord la tolérance du levé de référence."
      >
        <table>
          <thead>
            <tr>
              <th scope="col">Statut</th>
              <th scope="col">Tolérance</th>
              <th scope="col">Source du levé</th>
              <th scope="col">Méthode</th>
              <th scope="col">Précision</th>
              <th scope="col">Levé le</th>
              <th scope="col">Référentiel</th>
              <th scope="col">Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((q) => (
              <tr key={q.qualification_id}>
                <td>
                  <Badge tone={MINING_TOLERANCE_STATUS_TONE[q.status] ?? "neutral"}>
                    {label(MINING_TOLERANCE_STATUS, q.status)}
                  </Badge>
                </td>
                <td>{q.tolerance_m.toFixed(2)} m</td>
                <td>{q.survey_source}</td>
                <td>{q.measurement_method}</td>
                <td>± {q.instrument_precision_m.toFixed(3)} m</td>
                <td>{new Date(q.surveyed_on).toLocaleDateString("fr-FR")}</td>
                <td className="small muted">{q.referential_version}</td>
                <td>
                  <div className="row">
                    {approvable && q.status === "PROPOSED" && (
                      <button
                        type="button"
                        onClick={() => setPanel({ kind: "approve", qualification: q })}
                      >
                        Approuver
                      </button>
                    )}
                    {recordable && (q.status === "PROPOSED" || q.status === "APPROVED") && (
                      <button
                        type="button"
                        onClick={() => setPanel({ kind: "retire", qualification: q })}
                      >
                        Retirer
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </DataState>
      {panel?.kind === "propose" && (
        <ProposeQualificationForm siteId={siteId} onCancel={() => setPanel(null)} onDone={refresh} />
      )}
      {(panel?.kind === "approve" || panel?.kind === "retire") && (
        <ConfirmQualificationAction panel={panel} siteId={siteId} onCancel={() => setPanel(null)} onDone={refresh} />
      )}
    </div>
  );
}

const QUALIFICATIONS = "/sites/{site_id}/mining/tolerance-qualifications";

/** Proposition PROPOSED : la preuve complète du levé, le responsable nommé, l'approbation suivra. */
function ProposeQualificationForm({
  siteId,
  onCancel,
  onDone,
}: {
  siteId: string;
  onCancel: () => void;
  onDone: () => void;
}) {
  const today = new Date().toISOString().slice(0, 10);
  const [form, setForm] = useState({
    tolerance_m: "",
    survey_source: "",
    measurement_method: "",
    instrument_precision_m: "",
    surveyed_on: "",
    referential_version: "",
    justification: "",
    responsible_user_id: "",
  });
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm({ ...form, [key]: e.target.value });
  const surveyors = useQuery({
    queryKey: ["mining-surveyors", siteId],
    queryFn: () => read("/sites/{site_id}/mining/surveyors", { path: { site_id: siteId } }),
  });
  const surveyorList: Surveyor[] = surveyors.data ?? [];
  return (
    <ActionForm
      title="Proposer une qualification de tolérance"
      submitLabel="Proposer"
      onCancel={onCancel}
      onDone={onDone}
      onSubmit={() =>
        call("post", QUALIFICATIONS, {
          path: { site_id: siteId },
          body: {
            tolerance_m: Number(form.tolerance_m),
            survey_source: form.survey_source.trim(),
            measurement_method: form.measurement_method.trim(),
            instrument_precision_m: Number(form.instrument_precision_m),
            surveyed_on: form.surveyed_on,
            referential_version: form.referential_version.trim(),
            justification: form.justification.trim(),
            responsible_user_id: form.responsible_user_id,
          },
        })
      }
    >
      <label>
        Tolérance (m)
        <input required type="number" min="0" step="0.01" value={form.tolerance_m} onChange={set("tolerance_m")} />
      </label>
      <label>
        Source du levé (100 caractères au plus)
        <input required maxLength={100} value={form.survey_source} onChange={set("survey_source")} />
      </label>
      <label>
        Méthode de mesure (100 caractères au plus)
        <input required maxLength={100} value={form.measurement_method} onChange={set("measurement_method")} />
      </label>
      <label>
        Précision d'instrument (m)
        <input
          required
          type="number"
          min="0"
          step="0.001"
          value={form.instrument_precision_m}
          onChange={set("instrument_precision_m")}
        />
      </label>
      <label>
        Date du levé (passée ou du jour)
        <input required type="date" max={today} value={form.surveyed_on} onChange={set("surveyed_on")} />
      </label>
      <label>
        Version du référentiel (100 caractères au plus)
        <input required maxLength={100} value={form.referential_version} onChange={set("referential_version")} />
      </label>
      <label>
        Justification technique (500 caractères au plus)
        <textarea
          required
          maxLength={500}
          rows={3}
          value={form.justification}
          onChange={set("justification")}
          placeholder="Pourquoi cette tolérance est la bonne valeur du site, preuves à l'appui."
        />
      </label>
      <label>
        Responsable du levé
        <select required value={form.responsible_user_id} onChange={set("responsible_user_id")}>
          <option value="" disabled>
            {surveyorList.length === 0 ? "Chargement des collègues…" : "Choisir un collègue actif"}
          </option>
          {surveyorList.map((s) => (
            <option key={s.user_account_id} value={s.user_account_id}>
              {s.display_name}
            </option>
          ))}
        </select>
      </label>
      <p className="muted small">
        La proposition est auditée ; l'approbation est une action séparée, réservée à une autre personne que vous et
        que le responsable nommé (quatre yeux).
      </p>
    </ActionForm>
  );
}

/** Approbation ou retrait : le serveur porte l'indépendance et la concurrence. */
function ConfirmQualificationAction({
  panel,
  siteId,
  onCancel,
  onDone,
}: {
  panel: { kind: "approve" | "retire"; qualification: Qualification };
  siteId: string;
  onCancel: () => void;
  onDone: () => void;
}) {
  const approve = panel.kind === "approve";
  const surveyedOn = new Date(panel.qualification.surveyed_on).toLocaleDateString("fr-FR");
  return (
    <ActionForm
      title={`${approve ? "Approuver" : "Retirer"} la qualification du ${surveyedOn}`}
      submitLabel={approve ? "Approuver" : "Retirer"}
      danger={!approve}
      onCancel={onCancel}
      onDone={onDone}
      onSubmit={() =>
        call(
          "post",
          approve
            ? "/sites/{site_id}/mining/tolerance-qualifications/{qualification_id}/approve"
            : "/sites/{site_id}/mining/tolerance-qualifications/{qualification_id}/retire",
          {
            path: { site_id: siteId, qualification_id: panel.qualification.qualification_id },
          },
        )
      }
    >
      <p>
        Tolérance {panel.qualification.tolerance_m.toFixed(2)} m — {panel.qualification.survey_source} —{" "}
        {panel.qualification.measurement_method}.
      </p>
      {approve ? (
        <p className="muted small">
          Votre approbation engage les quatre yeux : le proposeur et le responsable du levé ne peuvent pas approuver
          leur propre proposition.
        </p>
      ) : (
        <p className="muted small">
          Le retrait est historique : les relevés existants gardent leur rattachement, les nouveaux devront référencer
          une autre qualification.
        </p>
      )}
    </ActionForm>
  );
}

/**
 * Enregistrement d'un relevé de préparation : la tolérance provient d'une
 * qualification APPROVED du site, préremplie depuis la qualification choisie.
 * Le serveur exige l'égalité exacte avec la qualification courante.
 */
export function RecordReportForm({
  siteId,
  revisionId,
  onCancel,
  onDone,
}: {
  siteId: string;
  revisionId: string;
  onCancel: () => void;
  onDone: () => void;
}) {
  const qualifications = useQuery({
    queryKey: ["mining-tolerances", siteId],
    queryFn: () =>
      read(QUALIFICATIONS, { path: { site_id: siteId }, query: { limit: 50 } }),
  });
  const approved: Qualification[] = (qualifications.data ?? []).filter((q) => q.status === "APPROVED");
  const [qualificationId, setQualificationId] = useState("");
  const [tolerance, setTolerance] = useState("");
  const chosen = approved.find((q) => q.qualification_id === qualificationId);
  useEffect(() => {
    if (chosen) setTolerance(String(chosen.tolerance_m));
  }, [chosen]);
  return (
    <ActionForm
      title="Enregistrer un relevé de préparation"
      submitLabel="Enregistrer le relevé"
      onCancel={onCancel}
      onDone={onDone}
      onSubmit={() =>
        call("post", "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports", {
          path: { site_id: siteId, revision_id: revisionId },
          body: {
            tolerance_m: Number(tolerance),
            tolerance_qualification_id: qualificationId,
          },
        })
      }
    >
      {approved.length === 0 ? (
        <p className="warn-text" role="note">
          Aucune qualification approuvée pour ce site : faites d'abord approuver une qualification (quatre yeux), puis
          revenez enregistrer le relevé.
        </p>
      ) : (
        <>
          <label>
            Qualification du levé (approuvée)
            <select required value={qualificationId} onChange={(e) => setQualificationId(e.target.value)}>
              <option value="" disabled>
                Choisir la qualification du levé
              </option>
              {approved.map((q) => (
                <option key={q.qualification_id} value={q.qualification_id}>
                  {q.tolerance_m.toFixed(2)} m — {q.survey_source} — levé le{" "}
                  {new Date(q.surveyed_on).toLocaleDateString("fr-FR")}
                </option>
              ))}
            </select>
          </label>
          <label>
            Tolérance appliquée (m, doit égaler la qualification)
            <input
              required
              type="number"
              min="0"
              step="0.01"
              value={tolerance}
              onChange={(e) => setTolerance(e.target.value)}
            />
          </label>
        </>
      )}
      <p className="muted small">
        Le relevé fige les preuves du réseau à sa tolérance et à sa qualification : l'enregistrement est historique,
        même sans anomalie.
      </p>
    </ActionForm>
  );
}
