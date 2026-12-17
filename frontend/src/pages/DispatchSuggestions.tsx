import { useQuery } from "@tanstack/react-query";

import { read } from "../api/client";
import { DataState } from "../components/common";

type AssignmentLabel = { vehicle_assignment_id: string; vehicle_fleet_number: string; driver_display_name: string };

/**
 * Suggestions d'affectation du site (P8-13), en lecture seule : le bouton ne fait que pré-remplir le
 * formulaire de mission ; la création reste un acte explicite du régulateur (bouton « Créer la mission »).
 */
export function DispatchSuggestions({
  siteId,
  assignments,
  selected,
  onPick,
}: {
  siteId: string | null;
  assignments: AssignmentLabel[];
  selected: string;
  onPick: (vehicleAssignmentId: string) => void;
}) {
  const suggestions = useQuery({
    queryKey: ["dispatch-suggestions", siteId],
    enabled: Boolean(siteId),
    queryFn: () => read("/sites/{site_id}/dispatch/suggestions", { path: { site_id: siteId ?? "" } }),
  });
  const labelOf = (id: string) => {
    const a = assignments.find((x) => x.vehicle_assignment_id === id);
    return a ? `${a.vehicle_fleet_number} — ${a.driver_display_name}` : "Affectation du site";
  };

  if (!siteId) {
    return <p className="small muted">Choisissez un site pour voir les suggestions d'affectation.</p>;
  }
  const data = suggestions.data;
  return (
    <section aria-label="Suggestions d'affectation" className="small">
      <h3>Suggestions d'affectation</h3>
      {data && (
        <>
          <p className="warn-text">{data.notice}.</p>
          <p className="muted">{data.ranking}</p>
          <p className="muted">{data.baseline_comparison}</p>
        </>
      )}
      <DataState
        loading={suggestions.isLoading}
        error={suggestions.error}
        empty={(data?.suggestions.length ?? 0) === 0}
        emptyText="Aucun engin éligible à suggérer sur ce site pour le moment."
      >
        <ul>
          {(data?.suggestions ?? []).map((s) => (
            <li key={s.vehicle_assignment_id}>
              <strong>{labelOf(s.vehicle_assignment_id)}</strong>{" "}
              <button
                type="button"
                disabled={selected === s.vehicle_assignment_id}
                onClick={() => onPick(s.vehicle_assignment_id)}
              >
                {selected === s.vehicle_assignment_id ? "Repris dans le formulaire" : "Reprendre dans le formulaire"}
              </button>
              <details>
                <summary>Pourquoi cette suggestion ?</summary>
                <ul>
                  {s.reasons.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
                <p>Contraintes respectées :</p>
                <ul>
                  {s.constraints_met.map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
                <p>Non vérifié par le calcul (à contrôler) :</p>
                <ul>
                  {s.constraints_not_evaluated.map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
              </details>
            </li>
          ))}
        </ul>
      </DataState>
      {(data?.excluded.length ?? 0) > 0 && (
        <details>
          <summary>Affectations écartées ({data?.excluded.length})</summary>
          <ul>
            {(data?.excluded ?? []).map((e) => (
              <li key={e.vehicle_assignment_id}>
                {labelOf(e.vehicle_assignment_id)} : {e.reasons.join(" ; ")}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
