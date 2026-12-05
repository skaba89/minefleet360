import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { get, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, DataState, Pager } from "../components/common";
import { can } from "../lib/permissions";
import { sensorLabel, type SensorLocale } from "../lib/iotSensorLabels";

type Gateway = Schemas["GatewayOut"];
type Sensor = Schemas["SensorOut"];
type Page<T> = { items: T[]; total: number };
const PAGE_SIZE = 50;

export function IoTRegistryPage() {
  const me = useMe();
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
  return (
    <section>
      <h1>{en ? "Smart Wheel Safety — IoT equipment" : "Smart Wheel Safety — équipements IoT"}</h1>
      <label>{en ? "Sensor labels language" : "Langue des libellés capteurs"}{" "}
        <select value={locale} onChange={(event) => setLocale(event.target.value === "en" ? "en" : "fr")}>
          <option value="fr">Français</option><option value="en">English</option>
        </select>
      </label>
      <p className="muted">Registre des équipements autorisés par le serveur. Le statut enregistré ne confirme ni la connexion physique ni la réception de mesures.</p>
      <div className="dashboard-metrics">
        <div className="metric-card"><div><span>{en ? "Registered inventory — gateways" : "Inventaire — passerelles"}</span><strong>{gateways.isSuccess ? gateways.data.total : "—"}</strong><small>{en ? "All visible statuses" : "Tous les statuts visibles"}</small></div></div>
        <div className="metric-card"><div><span>{en ? "Registered inventory — sensors" : "Inventaire — capteurs"}</span><strong>{sensors.isSuccess ? sensors.data.total : "—"}</strong><small>{en ? "All visible statuses" : "Tous les statuts visibles"}</small></div></div>
      </div>
      <p role="status">{gateways.isError || sensors.isError ? (en ? "Inventory partially unavailable" : "Inventaire partiellement indisponible") : gateways.isFetching || sensors.isFetching ? (en ? "Refreshing inventory…" : "Actualisation de l’inventaire…") : (en ? "Read-only inventory" : "Inventaire en lecture seule")}</p>
      <button type="button" disabled={gateways.isFetching || sensors.isFetching} onClick={() => { void gateways.refetch(); void sensors.refetch(); }}>{en ? "Refresh inventory" : "Actualiser l’inventaire"}</button>
      <section className="card">
        <h2>Passerelles</h2>
        <DataState loading={gateways.isLoading} error={gateways.error} empty={!gateways.data?.items.length} emptyText="Aucune passerelle enregistrée.">
          <table><thead><tr><th scope="col">Identifiant</th><th scope="col">Modèle</th><th scope="col">Origine</th><th scope="col">Statut</th></tr></thead>
            <tbody>{gateways.data?.items.map((g) => <tr key={g.gateway_id}><td>{g.external_id}</td><td>{g.model}</td><td>{g.source_kind === "PHYSICAL" ? "Physique" : "Simulée"}</td><td>{g.status === "REGISTERED" ? "Enregistrée" : "Retirée"}</td></tr>)}</tbody>
          </table>
          <Pager page={gatewayPage} pageSize={PAGE_SIZE} total={gateways.data?.total ?? 0} onPage={setGatewayPage} />
        </DataState>
      </section>
      <section className="card">
        <h2>Capteurs</h2>
        <DataState loading={sensors.isLoading} error={sensors.error} empty={!sensors.data?.items.length} emptyText="Aucun capteur enregistré.">
          <table><thead><tr><th scope="col">Identifiant</th><th scope="col">Type</th><th scope="col">Origine</th><th scope="col">Statut</th></tr></thead>
            <tbody>{sensors.data?.items.map((s) => <tr key={s.sensor_id}><td>{s.external_id}</td><td>{sensorLabel(s.sensor_kind, locale)}</td><td>{s.source_kind === "PHYSICAL" ? "Physique" : "Simulée"}</td><td>{s.status === "REGISTERED" ? "Enregistré" : "Retiré"}</td></tr>)}</tbody>
          </table>
          <Pager page={sensorPage} pageSize={PAGE_SIZE} total={sensors.data?.total ?? 0} onPage={setSensorPage} />
        </DataState>
      </section>
    </section>
  );
}
