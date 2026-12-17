import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { read } from "../api/client";
import { DataState } from "../components/common";

type AssignmentLabel = { vehicle_assignment_id: string; vehicle_fleet_number: string; driver_display_name: string };

/**
 * Suggestions d'affectation du site (P8-13), classées (P9-14), en lecture seule : le bouton ne fait que
 * pré-remplir le formulaire de mission ; la création reste un acte explicite du régulateur (bouton
 * « Créer la mission »). Chaque suggestion montre son rang, celui de la stratégie de référence et ses raisons.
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
  const [payload, setPayload] = useState("");
  const payloadKg = /^[1-9]\d{0,6}$/.test(payload) && Number(payload) <= 1_000_000 ? Number(payload) : undefined;
  const suggestions = useQuery({
    queryKey: ["dispatch-suggestions", siteId, payloadKg ?? null],
    enabled: Boolean(siteId),
    queryFn: () =>
      read("/sites/{site_id}/dispatch/suggestions", {
        path: { site_id: siteId ?? "" },
        ...(payloadKg === undefined ? {} : { query: { payload_kg: payloadKg } }),
      }),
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
      <label>
        Charge prévue (kg, facultatif)
        <input
          inputMode="numeric"
          value={payload}
          onChange={(e) => setPayload(e.target.value.trim())}
          // Champ de calcul seulement : Entrée ne doit jamais soumettre le formulaire de mission.
          onKeyDown={(e) => {
            if (e.key === "Enter") e.preventDefault();
          }}
          placeholder="Capacité non vérifiée si vide"
        />
      </label>
      {data && (
        <>
          <p className="warn-text">Validation humaine requise — {data.notice}.</p>
          <p className="muted">{data.ranking}</p>
          <p className="muted">
            {data.baseline_strategy}. {data.baseline_comparison}
          </p>
        </>
      )}
      <DataState
        loading={suggestions.isLoading}
        error={suggestions.error}
        empty={(data?.suggestions.length ?? 0) === 0}
        emptyText="Aucun engin éligible à suggérer sur ce site pour le moment."
      >
        <ol>
          {(data?.suggestions ?? []).map((s) => (
            <li key={s.vehicle_assignment_id}>
              <span>
                Rang {s.rank} (référence : {s.baseline_rank})
              </span>{" "}
              <strong>{labelOf(s.vehicle_assignment_id)}</strong>{" "}
              <span className="warn-text">Validation humaine requise</span>{" "}
              <button
                type="button"
                disabled={selected === s.vehicle_assignment_id}
                onClick={() => onPick(s.vehicle_assignment_id)}
              >
                {selected === s.vehicle_assignment_id ? "Repris dans le formulaire" : "Reprendre dans le formulaire"}
              </button>
              <details>
                <summary>Pourquoi ce rang ?</summary>
                <ul>
                  {s.reasons.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
                <p>Critères :</p>
                <ul>
                  {s.criteria.map((k) => (
                    <li key={k.code}>
                      {k.label} : {k.value ?? "non disponible"} ({k.verified ? "vérifié" : "non vérifié"}
                      {k.used_for_ranking ? ", utilisé pour le rang" : ", non utilisé pour le rang"})
                    </li>
                  ))}
                </ul>
                <p>Temps de trajet non estimé : {s.eta_unavailable_reason}.</p>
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
        </ol>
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
