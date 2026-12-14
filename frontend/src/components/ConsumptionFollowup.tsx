import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { call, read, type Schemas } from "../api/client";
import { formatDateTime } from "../lib/time";
import { DataState, ErrorMessage, Pager } from "./common";

type Gap = Schemas["ConsumptionGapOut"];
export type Outcome = NonNullable<Gap["review"]>["outcome"];
const PATH = "/fuel/issues/{fuel_issue_id}/consumption-reviews";
const PAGE_SIZE = 10;

/** Aucun classement n'accuse : l'outil constate, une personne vérifie. */
export const OUTCOME: Record<Outcome, string> = {
  EXPLAINED: "Expliqué",
  DATA_ERROR: "Erreur de saisie",
  MECHANICAL_CHECK: "Contrôle mécanique à faire",
  MONITOR: "À surveiller",
};

/** Suite donnée à un écart : classement commenté et historique. */
export function ConsumptionFollowup({ gap, canManage, timeZone, onClose }: { gap: Gap; canManage: boolean; timeZone: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  const path = { fuel_issue_id: gap.fuel_issue_id };
  const [outcome, setOutcome] = useState<Outcome | "">("");
  const [comment, setComment] = useState("");
  const [page, setPage] = useState(1);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const history = useQuery({
    queryKey: ["fuel-consumption-followup", gap.fuel_issue_id, gap.meter_kind, page],
    queryFn: () => read(PATH, { path, query: { meter_kind: gap.meter_kind, page, page_size: PAGE_SIZE } }),
  });

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (outcome === "") return;
    setSaving(true);
    setError(null);
    try {
      await call("post", PATH, {
        path,
        body: { meter_kind: gap.meter_kind, outcome, comment: comment.trim(), current_review_id: gap.review?.fuel_consumption_review_id ?? null },
      });
      onClose();
    } catch (err) {
      setError(err);
    } finally {
      // Après un refus aussi : un collègue a peut-être classé cet écart entre-temps.
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["fuel-consumption-review"] }),
        queryClient.invalidateQueries({ queryKey: ["fuel-consumption-followup"] }),
      ]);
      setSaving(false);
    }
  }

  return (
    <section aria-label={`Suivi de l'écart de ${gap.vehicle_fleet_number}`}>
      <h3>Suivi de l'écart de {gap.vehicle_fleet_number}</h3>
      {gap.review?.outdated && (
        <p className="warn-text">Le calcul a changé depuis la dernière vérification : cet écart est à vérifier de nouveau.</p>
      )}
      {canManage && (
        <form className="toolbar" aria-label="Classer l'écart" onSubmit={(e) => void submit(e)}>
          <label>
            Classement
            <select required value={outcome} onChange={(e) => setOutcome(e.target.value as Outcome | "")}>
              <option value="">Choisir</option>
              {Object.entries(OUTCOME).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </select>
          </label>
          <label>
            Commentaire
            <textarea required minLength={10} maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} />
          </label>
          <button type="submit" disabled={saving || outcome === "" || comment.trim().length < 10}>{saving ? "Enregistrement…" : "Enregistrer"}</button>
        </form>
      )}
      {canManage && <p className="muted small">Classer un écart ne corrige aucun relevé et n'ouvre aucun ordre de travail : après « Contrôle mécanique à faire », la demande à l'atelier est une action séparée. Le commentaire est conservé : décrivez les faits, sans mettre en cause une personne.</p>}
      {error !== null && <ErrorMessage error={error} />}
      <DataState loading={history.isLoading} error={history.error} empty={(history.data?.total ?? 0) === 0} emptyText="Aucune vérification enregistrée.">
        <div className="table-scroll" role="region" aria-label="Vérifications enregistrées" tabIndex={0}>
          <table>
            <thead><tr><th scope="col">Date</th><th scope="col">Classement</th><th scope="col">Commentaire</th><th scope="col">Auteur</th></tr></thead>
            <tbody>
              {history.data?.items.map((item) => (
                <tr key={item.fuel_consumption_review_id}>
                  <td>{formatDateTime(item.reviewed_at, timeZone)}</td>
                  <td>{OUTCOME[item.outcome]}</td>
                  <td className="wrap">{item.comment}</td>
                  <td>{item.actor_name ?? "Compte non affiché"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pager page={page} pageSize={PAGE_SIZE} total={history.data?.total ?? 0} onPage={setPage} />
      </DataState>
      <button type="button" onClick={onClose}>Fermer le suivi</button>
    </section>
  );
}
