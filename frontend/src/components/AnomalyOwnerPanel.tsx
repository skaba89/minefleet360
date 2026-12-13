import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { call, read, type Schemas } from "../api/client";
import { formatDateTime } from "../lib/time";
import { DataState, ErrorMessage } from "./common";

type AnomalyCase = Schemas["AnomalyCaseOut"];
const PATH = "/fuel/anomaly-cases/{fuel_pump_anomaly_case_id}";

/** Responsable d'un dossier d'anomalie de pompe : désignation, remplacement motivé et historique. */
export function AnomalyOwnerPanel({ entry, canManage, timeZone }: { entry: AnomalyCase; canManage: boolean; timeZone: string }) {
  const queryClient = useQueryClient();
  const id = entry.fuel_pump_anomaly_case_id;
  const path = { fuel_pump_anomaly_case_id: id };
  const current = entry.assignment ?? null;
  const editable = canManage && entry.status !== "CLOSED";
  const [assignee, setAssignee] = useState("");
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const people = useQuery({
    queryKey: ["fuel-anomaly-assignees", id],
    enabled: editable,
    queryFn: () => read(`${PATH}/assignees`, { path }),
  });
  const history = useQuery({
    queryKey: ["fuel-anomaly-assignments", id],
    queryFn: () => read(`${PATH}/assignments`, { path, query: { page: 1, page_size: 25 } }),
  });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await call("post", `${PATH}/assignments`, {
        path,
        body: {
          assignee_user_id: assignee,
          current_assignment_id: current?.fuel_pump_anomaly_assignment_id ?? null,
          reason: current ? reason.trim() : null,
        },
      });
      setAssignee("");
      setReason("");
    } catch (err) {
      setError(err);
    } finally {
      // Après un refus aussi : un collègue a peut-être désigné quelqu'un entre-temps.
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["fuel-anomaly-cases"] }),
        queryClient.invalidateQueries({ queryKey: ["fuel-anomaly-assignments", id] }),
      ]);
      setSaving(false);
    }
  }

  const ready = assignee !== "" && (!current || reason.trim().length >= 10);
  return (
    <section aria-label="Responsable du dossier">
      <h3>Responsable du dossier</h3>
      <p>{current ? <strong>{current.assignee_name ?? "Compte non affiché"}</strong> : "Personne n'est désigné."}</p>
      {editable && (
        <form className="toolbar" aria-label="Désigner le responsable" onSubmit={(e) => void submit(e)}>
          <label>
            {current ? "Remplacer par" : "Désigner"}
            <select required value={assignee} onChange={(e) => setAssignee(e.target.value)}>
              <option value="">Choisir une personne</option>
              {(people.data?.items ?? [])
                .filter((p) => p.user_account_id !== current?.assignee_user_id)
                .map((p) => <option key={p.user_account_id} value={p.user_account_id}>{p.display_name}</option>)}
            </select>
          </label>
          {current && (
            <label>
              Motif du remplacement
              <input required minLength={10} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
          )}
          <button type="submit" disabled={saving || !ready}>{saving ? "Enregistrement…" : current ? "Remplacer" : "Désigner"}</button>
        </form>
      )}
      {people.error && <ErrorMessage error={people.error} />}
      {error !== null && <ErrorMessage error={error} />}
      <DataState loading={history.isLoading} error={history.error} empty={false}>
        {(history.data?.total ?? 0) > 1 && (
          <div className="table-scroll" role="region" aria-label="Responsables successifs" tabIndex={0}>
            <table>
              <thead><tr><th scope="col">Responsable</th><th scope="col">Depuis le</th><th scope="col">Motif</th></tr></thead>
              <tbody>
                {history.data?.items.map((item) => (
                  <tr key={item.fuel_pump_anomaly_assignment_id}>
                    <td>{item.assignee_name ?? "Compte non affiché"}</td>
                    <td>{formatDateTime(item.assigned_at, timeZone)}</td>
                    <td>{item.reason ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </DataState>
    </section>
  );
}
