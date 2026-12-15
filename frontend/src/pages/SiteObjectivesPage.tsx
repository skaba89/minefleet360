import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { call, read, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, DataState } from "../components/common";
import { ActionForm } from "../components/forms";
import { can } from "../lib/permissions";
import { formatDateTime, zonedInputToUtc } from "../lib/time";
import { useSites } from "../site/SiteContext";

type Indicator = Schemas["IndicatorObjectives"];
type Version = Schemas["ObjectiveVersion"];

const WISH: Record<NonNullable<Version["direction"]>, string> = { INCREASE: "hausse souhaitée", DECREASE: "baisse souhaitée" };

const value = (v: string) => Number(v).toLocaleString("fr-FR", { maximumFractionDigits: 3 });

/** Une version en une phrase factuelle : cible, unité, sens, durée de référence ; ou le retrait. */
export function describe(v: Version): string {
  if (v.action === "WITHDRAW") return "Objectif retiré";
  const span = v.period_days ? ` sur ${v.period_days} jours` : "";
  return `${value(v.target_value ?? "0")} ${v.unit ?? ""}${span} (${v.direction ? WISH[v.direction] : ""})`;
}

function validity(v: Version, timezone: string): string {
  const from = `à partir du ${formatDateTime(v.valid_from, timezone)}`;
  return v.valid_until ? `${from}, jusqu'au ${formatDateTime(v.valid_until, timezone)}` : from;
}

/**
 * Objectifs par site (FINAL99 P7, lot 17, docs/OBJECTIFS_SITES.md). Aucun objectif par défaut : un indicateur sans
 * saisie affiche « Objectif non défini ». Chaque saisie est une nouvelle version, jamais rétroactive ; l'historique
 * complet reste lisible. Seuls les indicateurs que le compte lit sur ce site sont affichés.
 */
export function SiteObjectivesPage() {
  const me = useMe();
  const { siteId, sites, timezoneOf } = useSites();
  const [editing, setEditing] = useState<Indicator | null>(null);
  const queryClient = useQueryClient();
  const allowed = can(me.grants, "site.objective.read");
  const objectives = useQuery({
    queryKey: ["site-objectives", me.workspace_code, me.user_account_id, siteId],
    queryFn: () => read("/sites/{site_id}/objectives", { path: { site_id: siteId! } }),
    enabled: allowed && siteId != null,
  });
  if (!allowed) return <AccessDenied />;
  const site = sites.find((s) => s.site_id === siteId);
  const timezone = timezoneOf(siteId);
  const indicators = objectives.data?.indicators ?? [];
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Objectifs par site</h1>
          <p className="muted small">
            Valeurs saisies par un responsable autorisé, jamais proposées par l'application. Une nouvelle saisie remplace la
            précédente à partir de sa date d'effet, sans effacer l'historique ; une date d'effet n'est jamais passée.
          </p>
        </div>
      </div>
      {siteId == null ? (
        <p className="empty-state">Choisissez un site : un objectif se fixe pour un site.</p>
      ) : (
        <>
          {editing && (
            <ObjectiveForm
              key={editing.indicator}
              siteId={siteId}
              indicator={editing}
              onCancel={() => setEditing(null)}
              onDone={() => {
                setEditing(null);
                void queryClient.invalidateQueries({ queryKey: ["site-objectives"] });
                void queryClient.invalidateQueries({ queryKey: ["period-indicators", "objectives"] });
              }}
            />
          )}
          <DataState loading={objectives.isLoading} error={objectives.error} empty={indicators.length === 0} emptyText="Aucun indicateur lisible sur ce site.">
            <section className="card" aria-label={`Objectifs du site ${site?.code ?? ""}`}>
              <table>
                <thead>
                  <tr>
                    <th scope="col">Indicateur</th>
                    <th scope="col">Objectif en vigueur</th>
                    <th scope="col">Historique</th>
                    <th scope="col"><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {indicators.map((i) => (
                    <tr key={i.indicator}>
                      <th scope="row">{i.label}</th>
                      <td>
                        {i.current ? (
                          <>
                            {describe(i.current)}
                            <div className="small muted">{validity(i.current, timezone)}</div>
                          </>
                        ) : (
                          <span className="muted">Objectif non défini</span>
                        )}
                      </td>
                      <td>
                        {i.history.length === 0 ? (
                          <span className="muted">Aucune saisie</span>
                        ) : (
                          <ol className="small" aria-label={`Historique : ${i.label}`}>
                            {i.history.map((v) => (
                              <li key={v.site_objective_id}>
                                Version {v.version} : {describe(v)}, {validity(v, timezone)}. Saisie le {formatDateTime(v.created_at, timezone)}
                                {v.created_by_name ? ` par ${v.created_by_name}` : ""}. Motif : {v.reason}
                              </li>
                            ))}
                          </ol>
                        )}
                      </td>
                      <td>
                        {i.can_manage && (
                          <button type="button" onClick={() => setEditing(i)} aria-label={`Saisir un objectif : ${i.label}`}>
                            Saisir
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          </DataState>
        </>
      )}
    </>
  );
}

function ObjectiveForm({ siteId, indicator, onCancel, onDone }: { siteId: string; indicator: Indicator; onCancel: () => void; onDone: () => void }) {
  const { timezoneOf } = useSites();
  const timezone = timezoneOf(siteId);
  const [form, setForm] = useState({
    action: "DEFINE" as "DEFINE" | "WITHDRAW",
    target: "",
    unit: indicator.unit ?? "",
    direction: "" as "" | "INCREASE" | "DECREASE",
    periodDays: indicator.period_bound ? "30" : "",
    validFrom: "",
    validUntil: "",
    reason: "",
  });
  const define = form.action === "DEFINE";
  // Saisie à l'heure du site (H4), envoyée en UTC.
  const isoOrUndefined = (local: string) => (local ? zonedInputToUtc(local, timezone).toISOString() : undefined);
  return (
    <ActionForm
      title={`Objectif : ${indicator.label}`}
      submitLabel="Enregistrer la version"
      onCancel={onCancel}
      onDone={onDone}
      onSubmit={() =>
        call("post", "/sites/{site_id}/objectives", {
          path: { site_id: siteId },
          body: {
            indicator: indicator.indicator,
            action: form.action,
            expected_version: indicator.latest_version,
            reason: form.reason,
            valid_from: isoOrUndefined(form.validFrom),
            ...(define
              ? {
                  target_value: form.target,
                  unit: indicator.unit ?? form.unit.trim().toUpperCase(),
                  direction: form.direction || undefined,
                  period_days: indicator.period_bound ? (Number(form.periodDays) as 7 | 30 | 90) : undefined,
                  valid_until: isoOrUndefined(form.validUntil),
                }
              : {}),
          },
        })
      }
    >
      <label>
        Nature
        <select value={form.action} onChange={(e) => setForm({ ...form, action: e.target.value as "DEFINE" | "WITHDRAW" })}>
          <option value="DEFINE">Définir une valeur cible</option>
          {indicator.latest_version > 0 && <option value="WITHDRAW">Retirer l'objectif</option>}
        </select>
      </label>
      {define && (
        <>
          <label>
            Valeur cible
            <input type="number" required min={0} max={indicator.unit === "%" ? 100 : undefined} step="0.001" value={form.target} onChange={(e) => setForm({ ...form, target: e.target.value })} />
          </label>
          {indicator.unit ? (
            <p className="small muted">Unité : {indicator.unit} (définition de l'indicateur)</p>
          ) : (
            <label>
              Devise (ISO)
              <input required pattern="[A-Za-z]{3}" maxLength={3} value={form.unit} onChange={(e) => setForm({ ...form, unit: e.target.value })} />
            </label>
          )}
          <label>
            Sens souhaité
            <select required value={form.direction} onChange={(e) => setForm({ ...form, direction: e.target.value as "" | "INCREASE" | "DECREASE" })}>
              <option value="">— Choisir —</option>
              <option value="INCREASE">Hausse souhaitée</option>
              <option value="DECREASE">Baisse souhaitée</option>
            </select>
          </label>
          {indicator.period_bound && (
            <label>
              Durée de référence
              <select value={form.periodDays} onChange={(e) => setForm({ ...form, periodDays: e.target.value })}>
                {["7", "30", "90"].map((d) => <option key={d} value={d}>{d} jours</option>)}
              </select>
            </label>
          )}
          <label>
            Fin de validité, heure du site (facultative)
            <input type="datetime-local" value={form.validUntil} onChange={(e) => setForm({ ...form, validUntil: e.target.value })} />
          </label>
        </>
      )}
      <label>
        Date d'effet, heure du site (vide : immédiate)
        <input type="datetime-local" value={form.validFrom} onChange={(e) => setForm({ ...form, validFrom: e.target.value })} />
      </label>
      <label>
        Motif
        <input required minLength={3} maxLength={500} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} />
      </label>
    </ActionForm>
  );
}
