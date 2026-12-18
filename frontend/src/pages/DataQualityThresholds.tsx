import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { call, read, type Schemas } from "../api/client";
import { Badge, DataState, ErrorMessage } from "../components/common";
import { CHECK, formatCount, type QualityThreshold } from "../lib/dataQuality";
import { can } from "../lib/permissions";
import { formatDateTime } from "../lib/time";

type Grant = Schemas["GrantOut"];

/** Réglage d'un paramètre : motif obligatoire ; « Revenir à la valeur de travail » envoie une valeur vide. */
function ThresholdForm({ item, onDone }: { item: QualityThreshold; onDone: () => void }) {
  const [value, setValue] = useState(String(item.value));
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: (reset: boolean) => call("post", "/data-quality/thresholds", {
      body: { check_code: item.check_code, parameter_code: item.parameter_code, value: reset ? null : Number(value), reason: reason.trim() },
    }),
    onSuccess: () => { setReason(""); onDone(); },
  });
  const ready = reason.trim().length >= 10;
  return (
    <div className="filters">
      <label>
        Nouvelle valeur ({item.unit}, de {formatCount(item.minimum)} à {formatCount(item.maximum)})
        <input type="number" min={item.minimum} max={item.maximum} value={value} onChange={(e) => setValue(e.target.value)} />
      </label>
      <label>
        Motif (10 caractères au moins)
        <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
      </label>
      <button type="button" disabled={!ready || value === "" || save.isPending} onClick={() => save.mutate(false)}>Enregistrer</button>
      {item.origin === "SOCIETE" && (
        <button type="button" disabled={!ready || save.isPending} onClick={() => save.mutate(true)}>Revenir à la valeur de travail</button>
      )}
      {save.error !== null && <ErrorMessage error={save.error} />}
    </div>
  );
}

/**
 * Seuils des contrôles (FINAL99 P9-08) : de portée société. Les défauts sont des valeurs de travail, non
 * validées par l'exploitant ; chaque réglage est conservé (ajout seul) et audité.
 */
export function DataQualityThresholds({ grants, timezone }: { grants: readonly Grant[]; timezone: string }) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<string | null>(null);
  // Réglage de portée société : une attribution limitée à un site ne suffit pas.
  const configure = can(grants.filter((g) => g.scope_type !== "SITE"), "supervision.quality.configure");
  const list = useQuery({ queryKey: ["data-quality-thresholds"], queryFn: () => read("/data-quality/thresholds") });
  return (
    <section className="card" aria-label="Seuils des contrôles">
      <h2>Seuils des contrôles</h2>
      <p className="muted small">
        Valables pour toute la société. Une « valeur de travail » est un défaut de l'application, non validé par
        l'exploitation : à confirmer ou à régler avant de s'appuyer sur le contrôle.
      </p>
      <DataState loading={list.isLoading} error={list.error} empty={(list.data?.items.length ?? 0) === 0} emptyText="Aucun contrôle paramétrable.">
        {list.data && (
          <table>
            <thead>
              <tr>
                <th scope="col">Contrôle</th>
                <th scope="col">Paramètre</th>
                <th scope="col">Valeur</th>
                <th scope="col">Origine</th>
                <th scope="col">Dernier réglage</th>
                {configure && <th scope="col"><span className="sr-only">Régler</span></th>}
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((item) => {
                const key = `${item.check_code}.${item.parameter_code}`;
                return (
                  <tr key={key}>
                    <td>{CHECK[item.check_code].title}</td>
                    <td>{item.label}</td>
                    <td>{formatCount(item.value)} {item.unit}</td>
                    <td>
                      <Badge tone="neutral">{item.origin === "VALEUR_DE_TRAVAIL" ? "Valeur de travail" : "Réglé par la société"}</Badge>
                    </td>
                    <td>{item.set_at ? `${formatDateTime(item.set_at, timezone)}${item.reason ? ` — ${item.reason}` : ""}` : "—"}</td>
                    {configure && (
                      <td>
                        {editing === key ? (
                          <ThresholdForm item={item} onDone={() => { setEditing(null); void queryClient.invalidateQueries({ queryKey: ["data-quality-thresholds"] }); }} />
                        ) : (
                          <button type="button" onClick={() => setEditing(key)}>Régler</button>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </DataState>
    </section>
  );
}
