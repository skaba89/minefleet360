import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { read } from "../api/client";
import { categoryCount, CATEGORY, criticalCount, measureAge, type SiteOverview, type SiteSource } from "../lib/controlTower";
import { formatDateTime } from "../lib/time";
import { useSites } from "../site/SiteContext";
import { DataState, Pager } from "./common";

const PAGE_SIZE = 25;
const CATEGORIES = Object.keys(CATEGORY) as SiteSource["category"][];

/** Âge et date de la dernière mesure : un fait, sans seuil ni jugement « en retard ». */
function LastMeasure({ source, at, timeZone }: { source: SiteSource | undefined; at: string; timeZone: string }) {
  if (!source || source.status === "NOT_AUTHORIZED") return <span className="muted">Non consulté</span>;
  if (!source.last_measured_at) return <span className="muted">Aucune mesure</span>;
  return (
    <>
      {measureAge(source.last_measured_at, at)}
      <div className="small muted">{formatDateTime(source.last_measured_at, timeZone)}</div>
    </>
  );
}

/** Synthèse par site (P03-B) : où regarder d'abord, et quels sites n'envoient plus de mesures. */
export function SitesOverview() {
  const { sites, setSiteId, timezoneOf } = useSites();
  const [page, setPage] = useState(1);
  const query = { page, page_size: PAGE_SIZE };
  const overview = useQuery({
    queryKey: ["control-tower-sites", query],
    queryFn: () => read("/control-tower/sites", { query }),
    refetchInterval: 60_000,
  });
  const data = overview.data;
  const name = (id: string) => sites.find((s) => s.site_id === id)?.code ?? "Site non affiché";
  const source = (site: SiteOverview, code: SiteSource["source"]) => site.sources.find((s) => s.source === code);
  return (
    <section className="card" aria-label="Synthèse par site">
      <h2>Synthèse par site</h2>
      <p className="muted small">
        Tous les signaux ouverts, sans tenir compte des filtres ci-dessous. « Partiel » : une partie des sources de
        la colonne ne vous est pas ouverte ou n'a reçu aucune mesure.
      </p>
      <DataState loading={overview.isLoading} error={overview.error} empty={data?.total === 0} emptyText="Aucun site sur votre périmètre.">
        {data && (
          <>
            <div className="sites-overview" role="region" aria-label="Tableau de synthèse par site" tabIndex={0}>
              <table>
                <thead>
                  <tr>
                    <th scope="col">Site</th>
                    {CATEGORIES.map((c) => <th key={c} scope="col">{CATEGORY[c]}</th>)}
                    <th scope="col">Critiques (atelier, HSE)</th>
                    <th scope="col">Dernière position GPS</th>
                    <th scope="col">Dernière mesure de roue</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((site) => (
                    <tr key={site.site_id}>
                      <th scope="row">
                        {name(site.site_id)}
                        {site.site_status !== "ACTIVE" && <div className="small muted">Site désactivé</div>}
                      </th>
                      {CATEGORIES.map((c) => <td key={c}>{categoryCount(site, c)}</td>)}
                      <td>{criticalCount(site)}</td>
                      <td><LastMeasure source={source(site, "GPS_ALERT")} at={data.generated_at} timeZone={timezoneOf(site.site_id)} /></td>
                      <td><LastMeasure source={source(site, "WHEEL_REVIEW")} at={data.generated_at} timeZone={timezoneOf(site.site_id)} /></td>
                      <td>
                        <button type="button" aria-label={`Voir les signaux de ${name(site.site_id)}`} onClick={() => setSiteId(site.site_id)}>
                          Voir les signaux
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {data.total > PAGE_SIZE && <Pager page={page} pageSize={PAGE_SIZE} total={data.total} onPage={setPage} />}
          </>
        )}
      </DataState>
    </section>
  );
}
