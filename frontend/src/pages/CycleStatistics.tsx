import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { read } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { DataState } from "../components/common";
import { formatDuration } from "../lib/labels";
import { can } from "../lib/permissions";
import { formatDateTime } from "../lib/time";
import { useSites } from "../site/SiteContext";

/** Temps de rotation par trajet : statistique descriptive, aucune cause avancée ni conducteur nommé. */
export function CycleStatistics({ siteId, start, end }: { siteId: string | null; start: string; end: string }) {
  const me = useMe();
  const { sites, timezoneOf } = useSites();
  const cycles = useQuery({
    queryKey: ["dispatch-indicators", "cycles", siteId, start, end],
    queryFn: () =>
      read("/dispatch-indicators/cycles", { query: { site_id: siteId, period_start: start, period_end: end } }),
  });
  const siteCode = new Map(sites.map((s) => [s.site_id, s.code]));
  const data = cycles.data;
  const routes = data?.routes ?? [];
  const unusual = data?.unusual ?? [];
  return (
    <section aria-labelledby="cycle-title">
      <h2 id="cycle-title">Temps de rotation par trajet</h2>
      <p className="muted small">
        Du début du chargement à la fin du déchargement. La durée habituelle est la médiane : la moitié des rotations
        sont plus courtes, l'autre moitié plus longues. Une rotation est dite inhabituelle quand elle est nettement plus
        longue que les autres du même trajet. Ce constat ne dit pas pourquoi : attente, panne, détour ou étape saisie en
        retard sont à vérifier.
      </p>
      <DataState
        loading={cycles.isLoading}
        error={cycles.error}
        empty={routes.length === 0}
        emptyText="Aucune durée de rotation exploitable sur cette période."
      >
        <table>
          <thead>
            <tr>
              <th scope="col">Site</th>
              <th scope="col">Trajet</th>
              <th scope="col">Rotations</th>
              <th scope="col">Durée habituelle</th>
              <th scope="col">La moitié centrale dure</th>
              <th scope="col">Inhabituelles</th>
            </tr>
          </thead>
          <tbody>
            {routes.map((r) => (
              <tr key={`${r.site_id}-${r.origin_location_id}-${r.destination_location_id}`}>
                <td>{siteCode.get(r.site_id) ?? "—"}</td>
                <td>
                  {r.origin_name} → {r.destination_name}
                </td>
                <td>{r.rotations}</td>
                {r.median_seconds === null ? (
                  <td colSpan={3} className="muted small">
                    Pas assez de rotations pour conclure ({data?.minimum_rotations} au moins).
                  </td>
                ) : (
                  <>
                    <td>{formatDuration(r.median_seconds)}</td>
                    <td>
                      de {formatDuration(r.lower_quartile_seconds)} à {formatDuration(r.upper_quartile_seconds)}
                    </td>
                    <td>{r.unusual_rotations}</td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </DataState>
      {data && data.excluded_short > 0 && (
        <p className="warn-text small">
          {data.excluded_short} rotation(s) trop courte(s) pour être plausible(s), écartée(s) de ce calcul.
        </p>
      )}
      {data && unusual.length > 0 && (
        <>
          <h3>Rotations inhabituelles à examiner</h3>
          {data.unusual_total > unusual.length && (
            <p className="muted small">
              Les {unusual.length} plus éloignées de la durée habituelle, sur {data.unusual_total}.
            </p>
          )}
          <table>
            <thead>
              <tr>
                <th scope="col">Déchargée le</th>
                <th scope="col">Trajet</th>
                <th scope="col">Durée</th>
                <th scope="col">Habituelle</th>
                <th scope="col">Chargement</th>
                <th scope="col">Trajet en charge</th>
                <th scope="col">Déchargement</th>
                <th scope="col">Mission</th>
              </tr>
            </thead>
            <tbody>
              {unusual.map((r) => (
                <tr key={`${r.mission_id}-${r.sequence}`}>
                  <td>{formatDateTime(r.unloaded_at, timezoneOf(r.site_id))}</td>
                  <td>
                    {r.origin_name} → {r.destination_name}
                  </td>
                  <td>
                    <strong>{formatDuration(r.duration_seconds)}</strong>
                  </td>
                  <td>{formatDuration(r.median_seconds)}</td>
                  <td>{formatDuration(r.loading_seconds)}</td>
                  <td>{formatDuration(r.haul_seconds)}</td>
                  <td>{formatDuration(r.unloading_seconds)}</td>
                  <td>
                    {can(me.grants, "dispatch.mission.read", r.site_id) ? (
                      <Link to={`/missions/${r.mission_id}`}>Rotation {r.sequence}</Link>
                    ) : (
                      `Rotation ${r.sequence}`
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
