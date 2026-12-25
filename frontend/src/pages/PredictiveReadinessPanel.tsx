import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { read, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { Badge, DataState } from "../components/common";
import { Fact } from "../components/forms";
import { SYMPTOMS } from "../lib/labels";
import { can } from "../lib/permissions";
import { formatDateTime } from "../lib/time";
import { useSites } from "../site/SiteContext";

type Criterion = Schemas["ReadinessCriterionOut"];

const number = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });

function measure(value: string | null | undefined, unit: string): string {
  if (value == null) return "—";
  return unit === "part (0 à 1)" ? `${number.format(Number(value) * 100)} %` : `${number.format(Number(value))} ${unit}`;
}

function verdict(criterion: Criterion) {
  if (criterion.met) return <Badge tone="ok">Atteint</Badge>;
  return <Badge tone="warn">{criterion.missing_data ? "Données absentes" : "Non atteint"}</Badge>;
}

/**
 * Données disponibles pour un futur modèle de maintenance prédictive (P14-07) : diagnostic en lecture seule.
 * Aucune prédiction n'existe ; rien n'est demandé au serveur tant que l'utilisateur n'ouvre pas le panneau.
 */
export function PredictiveReadinessPanel() {
  const me = useMe();
  const { siteId } = useSites();
  const [open, setOpen] = useState(false);
  const allowed = can(me.grants, "maintenance.reliability.read", siteId);
  const diagnosis = useQuery({
    queryKey: ["predictive-readiness", siteId],
    enabled: allowed && open,
    queryFn: () => read("/maintenance/predictive-readiness", { query: { site_id: siteId } }),
  });
  if (!allowed) return null;
  const d = diagnosis.data;
  return (
    <section aria-label="Données pour la maintenance prédictive">
      <h2>Données pour la maintenance prédictive</h2>
      <p className="muted small">
        Aucune prédiction n'est produite : ni probabilité, ni score, ni date de panne. Ce diagnostic mesure seulement les données
        disponibles ; toute décision de maintenance reste humaine.
      </p>
      <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        {open ? "Masquer le diagnostic" : "Afficher le diagnostic des données"}
      </button>
      {open && (
        <DataState
          loading={diagnosis.isLoading}
          error={diagnosis.error}
          empty={!d || (d.vehicles_in_scope === 0 && d.reported_failures === 0)}
          emptyText="Prédictif non qualifié : aucun engin ni aucune panne dans ce périmètre."
        >
          {d && (
            <>
              <p role="status">
                <Badge tone="warn">Non qualifié</Badge> {d.status_label}
              </p>
              <dl className="facts" aria-label="Données mesurées">
                <Fact label="Engins dans le périmètre">{d.vehicles_in_scope}</Fact>
                <Fact label="Pannes signalées">{d.reported_failures}</Fact>
                <Fact label="Pannes clôturées avec diagnostic">{d.labelled_failures}</Fact>
                <Fact label="Données arrêtées au">{formatDateTime(d.cutoff, me.timezone)}</Fact>
              </dl>
              <div className="table-scroll" tabIndex={0} role="region" aria-label="Critères mesurés">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Critère</th>
                      <th scope="col">Mesuré</th>
                      <th scope="col">Seuil</th>
                      <th scope="col">Résultat</th>
                      <th scope="col">Raison</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.criteria.map((c) => (
                      <tr key={c.code}>
                        <td>{c.label}</td>
                        <td>{measure(c.value, c.unit)}</td>
                        <td>{measure(c.threshold, c.unit)}</td>
                        <td>{verdict(c)}</td>
                        <td>{c.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {d.by_symptom.length > 0 && (
                <>
                  <h3>Pannes par symptôme déclaré</h3>
                  <ul>
                    {d.by_symptom.map((s) => (
                      <li key={s.symptom_code}>
                        {SYMPTOMS[s.symptom_code] ?? s.symptom_code} : {s.reported} signalée(s), {s.labelled} clôturée(s) avec diagnostic
                      </li>
                    ))}
                  </ul>
                </>
              )}
              <h3>Conditions préalables encore absentes</h3>
              <ul>
                {d.prerequisites.map((p) => (
                  <li key={p.code}>{p.detail}</li>
                ))}
              </ul>
              <p className="muted small">Seuils : {d.thresholds_qualification}, à arbitrer avec l'exploitant. Ils sont évalués avant arrondi.</p>
            </>
          )}
        </DataState>
      )}
    </section>
  );
}
