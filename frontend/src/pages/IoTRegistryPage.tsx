import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { get, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, DataState, Pager } from "../components/common";
import { can } from "../lib/permissions";
import { useSites } from "../site/SiteContext";
import { sensorLabel, type SensorLocale } from "../lib/iotSensorLabels";

type Gateway = Schemas["GatewayOut"];
type Sensor = Schemas["SensorOut"];
type Page<T> = { items: T[]; total: number };
const PAGE_SIZE = 50;

export function IoTRegistryPage() {
  const me = useMe();
  const { sites, siteId } = useSites();
  const siteLabels = new Map(sites.map((site) => [site.site_id, site.code]));
  const allowed = can(me.grants, "iot.registry.read");
  const [locale, setLocale] = useState<SensorLocale>("fr");
  const en = locale === "en";
  const [gatewayPage, setGatewayPage] = useState(1);
  const [sensorPage, setSensorPage] = useState(1);
  const gateways = useQuery({
    queryKey: ["iot-gateways", gatewayPage],
    queryFn: () => get<Page<Gateway>>("/iot/gateways", { page: gatewayPage, page_size: PAGE_SIZE }),
    enabled: allowed,
  });
  const sensors = useQuery({
    queryKey: ["iot-sensors", sensorPage],
    queryFn: () => get<Page<Sensor>>("/iot/sensors", { page: sensorPage, page_size: PAGE_SIZE }),
    enabled: allowed,
  });
  if (!allowed) return <AccessDenied />;
  const dateLocale = en ? "en-GB" : "fr-FR";
  const gatewayRows = gateways.data?.items ?? [];
  const sensorRows = sensors.data?.items ?? [];
  return (
    <section>
      <h1>{en ? "Smart Wheel Safety — IoT equipment" : "Smart Wheel Safety — équipements IoT"}</h1>
      <label>{en ? "Language" : "Langue"}{" "}
        <select value={locale} onChange={(event) => setLocale(event.target.value === "en" ? "en" : "fr")}>
          <option value="fr">Français</option><option value="en">English</option>
        </select>
      </label>
      <p className="muted">{en ? "Server-authorized equipment inventory. Registration does not confirm physical connectivity or measurement reception." : "Registre des équipements autorisés par le serveur. Le statut enregistré ne confirme ni la connexion physique ni la réception de mesures."}</p>
      {siteId && <p className="muted small">{en ? "Selected site" : "Site sélectionné"} : {siteLabels.get(siteId) ?? "—"}. {en ? "Inventory includes all authorized sites." : "Le registre inclut tous les sites autorisés."}</p>}
      <div className="dashboard-metrics">
        <div className="metric-card"><div><span>{en ? "Registered inventory — gateways" : "Inventaire — passerelles"}</span><strong>{gateways.isSuccess ? gateways.data.total : "—"}</strong><small>{en ? "All visible statuses" : "Tous les statuts visibles"}</small></div></div>
        <div className="metric-card"><div><span>{en ? "Registered inventory — sensors" : "Inventaire — capteurs"}</span><strong>{sensors.isSuccess ? sensors.data.total : "—"}</strong><small>{en ? "All visible statuses" : "Tous les statuts visibles"}</small></div></div>
      </div>
      <div className="card">
        <h2>{en ? "Equipment provenance — current pages" : "Origine des équipements — pages affichées"}</h2>
        <p className="muted small">{en ? "Counts describe the displayed pages only, not the complete inventory or live connectivity." : "Comptages limités aux pages affichées, sans indication de connexion en temps réel."}</p>
        <p>{en ? "Physical gateways" : "Passerelles physiques"} : <strong>{gateways.isSuccess ? gatewayRows.filter((g) => g.source_kind === "PHYSICAL").length : "—"}</strong> · {en ? "Simulated gateways" : "Passerelles simulées"} : <strong>{gateways.isSuccess ? gatewayRows.filter((g) => g.source_kind === "SIMULATED").length : "—"}</strong></p>
        <p>{en ? "Physical sensors" : "Capteurs physiques"} : <strong>{sensors.isSuccess ? sensorRows.filter((s) => s.source_kind === "PHYSICAL").length : "—"}</strong> · {en ? "Simulated sensors" : "Capteurs simulés"} : <strong>{sensors.isSuccess ? sensorRows.filter((s) => s.source_kind === "SIMULATED").length : "—"}</strong></p>
      </div>
      <p role="status">{gateways.isError || sensors.isError ? (en ? "Inventory partially unavailable" : "Inventaire partiellement indisponible") : gateways.isFetching || sensors.isFetching ? (en ? "Refreshing inventory…" : "Actualisation de l’inventaire…") : (en ? "Read-only inventory" : "Inventaire en lecture seule")}</p>
      <button type="button" disabled={gateways.isFetching || sensors.isFetching} onClick={() => { void gateways.refetch(); void sensors.refetch(); }}>{en ? "Refresh inventory" : "Actualiser l’inventaire"}</button>
      <section className="card">
        <h2>{en ? "Gateways" : "Passerelles"}</h2>
        <p className="muted small">{en ? "Last successful retrieval" : "Dernière récupération réussie"} : {gateways.dataUpdatedAt > 0 ? new Date(gateways.dataUpdatedAt).toLocaleString(dateLocale, { timeZone: me.timezone }) : "—"}</p>
        <DataState loading={gateways.isLoading} error={gateways.error} empty={!gateways.data?.items.length} emptyText={en ? "No registered gateways." : "Aucune passerelle enregistrée."}>
          <table><thead><tr><th scope="col">{en ? "Identifier" : "Identifiant"}</th><th scope="col">{en ? "Model" : "Modèle"}</th><th scope="col">Site</th><th scope="col">{en ? "Origin" : "Origine"}</th><th scope="col">{en ? "Status" : "Statut"}</th></tr></thead>
            <tbody>{gateways.data?.items.map((g) => <tr key={g.gateway_id}><td>{g.external_id}</td><td>{g.model}</td><td>{siteLabels.get(g.site_id) ?? "—"}{siteId === g.site_id ? (en ? " (selected)" : " (sélectionné)") : ""}</td><td>{g.source_kind === "PHYSICAL" ? (en ? "Physical" : "Physique") : (en ? "Simulated" : "Simulée")}</td><td>{g.status === "REGISTERED" ? (en ? "Registered" : "Enregistrée") : (en ? "Retired" : "Retirée")}</td></tr>)}</tbody>
          </table>
          <Pager page={gatewayPage} pageSize={PAGE_SIZE} total={gateways.data?.total ?? 0} onPage={setGatewayPage} />
        </DataState>
      </section>
      <section className="card">
        <h2>{en ? "Sensors" : "Capteurs"}</h2>
        <p className="muted small">{en ? "Last successful retrieval" : "Dernière récupération réussie"} : {sensors.dataUpdatedAt > 0 ? new Date(sensors.dataUpdatedAt).toLocaleString(dateLocale, { timeZone: me.timezone }) : "—"}</p>
        <DataState loading={sensors.isLoading} error={sensors.error} empty={!sensors.data?.items.length} emptyText={en ? "No registered sensors." : "Aucun capteur enregistré."}>
          <table><thead><tr><th scope="col">{en ? "Identifier" : "Identifiant"}</th><th scope="col">Type</th><th scope="col">Site</th><th scope="col">{en ? "Origin" : "Origine"}</th><th scope="col">{en ? "Status" : "Statut"}</th></tr></thead>
            <tbody>{sensors.data?.items.map((s) => <tr key={s.sensor_id}><td>{s.external_id}</td><td>{sensorLabel(s.sensor_kind, locale)}</td><td>{siteLabels.get(s.site_id) ?? "—"}{siteId === s.site_id ? (en ? " (selected)" : " (sélectionné)") : ""}</td><td>{s.source_kind === "PHYSICAL" ? (en ? "Physical" : "Physique") : (en ? "Simulated" : "Simulée")}</td><td>{s.status === "REGISTERED" ? (en ? "Registered" : "Enregistré") : (en ? "Retired" : "Retiré")}</td></tr>)}</tbody>
          </table>
          <Pager page={sensorPage} pageSize={PAGE_SIZE} total={sensors.data?.total ?? 0} onPage={setSensorPage} />
        </DataState>
      </section>
    </section>
  );
}
