import { useQueries, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router";

import { get, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { can, type Permission } from "../lib/permissions";
import { DataState } from "../components/common";
import { Icon, type IconName } from "../components/Icon";
import { PeriodIndicators } from "../components/PeriodIndicators";
import { gpsSignalState, type GpsSignalPoint } from "../lib/gpsSignal";
import { label, VEHICLE_STATUS } from "../lib/labels";
import { useSites } from "../site/SiteContext";

interface VehiclePage { items: Schemas["VehicleOut"][]; total: number }
const states = ["AVAILABLE", "IN_MAINTENANCE", "IMMOBILIZED", "OUT_OF_SERVICE"];
const colors = ["#18b878", "#ffad26", "#6685ad", "#ef5665"];

export function FleetDashboard() {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15_000);
    return () => clearInterval(timer);
  }, []);
  const { siteId, sites } = useSites();
  const me = useMe();
  const operationalModules: { label: string; permission: Permission; path: string; to: string; openOnly?: boolean }[] = [
    { label: "Ordres de travail ouverts", permission: "maintenance.work_order.read", path: "/work-orders", to: "/atelier", openOnly: true },
    { label: "Dossiers anomalies carburant", permission: "fuel.anomaly.read", path: "/fuel/anomaly-cases", to: "/carburant" },
    { label: "Incidents HSE ouverts", permission: "hse.incident.read", path: "/hse/incidents", to: "/hse", openOnly: true },
    { label: "Missions ouvertes", permission: "dispatch.mission.read", path: "/missions", to: "/missions", openOnly: true },
  ];
  const visibleModules = operationalModules.filter((module) => can(me.grants, module.permission, siteId));
  const operationalQueries = useQueries({ queries: visibleModules.map((module) => ({
    queryKey: ["dashboard-operations", me.workspace_code, me.user_account_id, siteId, module.path],
    queryFn: () => get<{ total: number }>(module.path, { site_id: siteId, page_size: 1, ...(module.openOnly ? { open_only: true } : {}) }),
    refetchInterval: 30_000,
    retry: false,
  })) });
  const iotAllowed = can(me.grants, "iot.registry.read");
  const iotInventory = useQuery({
    queryKey: ["dashboard-iot-inventory", me.workspace_code, me.user_account_id],
    queryFn: () => get<{ total: number }>("/iot/sensors", { page_size: 1 }),
    enabled: iotAllowed && !siteId,
    refetchInterval: 30_000,
    retry: false,
  });
  const counts = useQueries({ queries: states.map((status) => ({ queryKey: ["dashboard-status", me.workspace_code, me.user_account_id, siteId, status], queryFn: () => get<VehiclePage>("/vehicles", { site_id: siteId, status, page_size: 1 }), refetchInterval: 30_000 })) });
  const fleet = useQuery({ queryKey: ["dashboard-fleet", me.workspace_code, me.user_account_id, siteId], queryFn: () => get<VehiclePage>("/vehicles", { site_id: siteId, page_size: 5 }), refetchInterval: 30_000 });
  const gps = useQuery({ queryKey: ["gps-latest", siteId, me.workspace_code, me.user_account_id], queryFn: () => get<GpsSignalPoint[]>("/vehicles/gps/latest", { site_id: siteId }), refetchInterval: 15_000 });
  const siteRows = (siteId ? sites.filter((s) => s.site_id === siteId) : sites).slice(0, 6);
  const siteCounts = useQueries({ queries: siteRows.map((s) => ({ queryKey: ["dashboard-site", me.workspace_code, me.user_account_id, s.site_id], queryFn: () => get<VehiclePage>("/vehicles", { site_id: s.site_id, page_size: 1 }), refetchInterval: 30_000 })) });
  const total = fleet.data?.total ?? 0;
  const ready = counts.every((q) => q.isSuccess);
  const active = gps.data?.filter((p) => gpsSignalState(p, now) !== "offline").length;
  const values = counts.map((q) => q.data?.total ?? 0);
  const cards: { label: string; value: number | undefined; icon: IconName; tone: string; detail: string; to: string }[] = [
    { label: "Véhicules disponibles", value: counts[0]?.isSuccess ? counts[0].data?.total : undefined, icon: "truck", tone: "green", detail: fleet.isSuccess ? `Sur ${total} véhicules du parc` : "Parc de votre périmètre", to: "/vehicules" },
    { label: "Signaux GPS récents", value: gps.isSuccess ? active : undefined, icon: "gps", tone: "blue", detail: "Relevés et réception de moins de 2 min", to: "/flotte-gps" },
    { label: "À l'atelier", value: counts[1]?.isSuccess ? counts[1].data?.total : undefined, icon: "tool", tone: "amber", detail: "Véhicules en maintenance", to: "/atelier" },
    { label: "Indisponibles", value: ready ? (values[2] ?? 0) + (values[3] ?? 0) : undefined, icon: "shield", tone: "red", detail: "Immobilisés ou hors service", to: "/vehicules" },
  ];
  const consistent = ready && fleet.isSuccess && [total, ...values].every((v) => Number.isSafeInteger(v) && v >= 0) && values.reduce((sum, value) => sum + value, 0) === total;
  const availability = consistent && total > 0 ? (values[0] ?? 0) / total * 100 : undefined;
  const gpsCoverage = consistent && gps.isSuccess && total > 0 && active !== undefined && active <= total
    ? active / total * 100 : undefined;
  const percent = (value: number | undefined) => value === undefined ? "—" : value.toLocaleString("fr-FR", { maximumFractionDigits: 1 }) + " %";
  const refreshing = [...counts, fleet, gps, ...siteCounts, ...operationalQueries].some((q) => q.isFetching) || (iotAllowed && !siteId && iotInventory.isFetching);
  const primaryQueries = [...counts, fleet, gps];
  const lastCompleteUpdate = primaryQueries.every((q) => q.isSuccess && q.dataUpdatedAt > 0)
    ? Math.min(...primaryQueries.map((q) => q.dataUpdatedAt)) : undefined;
  function refreshDashboard() {
    for (const query of [...counts, fleet, gps, ...siteCounts, ...operationalQueries]) void query.refetch();
    if (iotAllowed && !siteId) void iotInventory.refetch();
  }
  let cumulative = 0;
  return <section>
    <div className="page-head"><div><h1>Tableau de bord</h1><p className="muted">Vue d'ensemble de votre exploitation</p></div><span className="dashboard-live"><span className="connection-dot" />{[...counts, fleet, gps, ...operationalQueries].some((q) => q.isError) ? "Actualisation partielle" : [...counts, fleet, gps, ...operationalQueries].every((q) => q.isSuccess) ? "Données actualisées automatiquement" : "Chargement des indicateurs"}</span></div>
    <div className="page-head"><p className="muted small" role="status">{refreshing ? "Actualisation des données…" : siteId ? `Site : ${sites.find((site) => site.site_id === siteId)?.name ?? "site sélectionné"}` : "Tous les sites autorisés"}</p><button type="button" disabled={refreshing} onClick={refreshDashboard}>Actualiser les indicateurs</button></div>
    <p className="muted small">Dernière récupération la plus ancienne des indicateurs principaux : {lastCompleteUpdate === undefined ? "—" : new Date(lastCompleteUpdate).toLocaleString("fr-FR")}</p>
    <div className="dashboard-metrics">{cards.map((c) => <Link className="metric-card" key={c.label} to={c.to}><span className={`metric-icon ${c.tone}`}><Icon name={c.icon} /></span><div><span>{c.label}</span><strong>{c.value === undefined ? "—" : c.value.toLocaleString("fr-FR")}</strong><small>{c.detail}</small></div></Link>)}</div>
    {[...counts, fleet, gps, ...operationalQueries].some((q) => q.isError) && <p role="alert" className="error">Certains indicateurs ne sont pas disponibles. Les tirets signalent les données non reçues.</p>}
    <div className="card">
      <h2>Indicateurs de pilotage</h2>
      <p className="muted small">Périmètre sélectionné · instantané, sans estimation de disponibilité historique.</p>
      <div className="dashboard-metrics" style={{ gridTemplateColumns: "repeat(auto-fit,minmax(min(100%,220px),1fr))", marginBottom: ".6rem" }}>
        <div className="metric-card"><div><span>Part du parc disponible</span><strong>{percent(availability)}</strong><small>Part disponible rapportée au parc total</small></div></div>
        <div className="metric-card"><div><span>Couverture GPS récente</span><strong>{percent(gpsCoverage)}</strong><small>Signaux récents / parc total</small></div></div>
      </div>
      <p className="muted small">Un tiret indique un indicateur non calculable, des données incohérentes ou un parc vide.</p>
      {fleet.isSuccess && total === 0 && <p role="status" className="muted small">Aucun véhicule dans le périmètre : aucun taux de disponibilité ou de couverture GPS ne peut être calculé.</p>}
      {consistent && gps.isSuccess && active !== undefined && active > total && <p role="status" className="warn-text small">Couverture GPS non calculée : les signaux récents dépassent le nombre de véhicules du périmètre.</p>}
    </div>
    <PeriodIndicators />
    {iotAllowed && !siteId && <div className="card"><h2>Équipements IoT</h2><p>Capteurs enregistrés sur les sites autorisés : <strong>{iotInventory.isSuccess ? iotInventory.data.total : "—"}</strong></p>{iotInventory.isError && <p className="error" role="alert">Inventaire IoT indisponible.</p>}<p className="muted small">Inventaire administratif, sans indication de connexion physique ni de sécurité en temps réel.</p><Link to="/iot">Consulter Smart Wheel Safety</Link></div>}
    {visibleModules.length > 0 && <section className="card"><h2>Supervision opérationnelle</h2><p className="muted small">Comptages issus des registres autorisés pour le périmètre sélectionné. Les dossiers carburant incluent tous les statuts.</p><div className="dashboard-metrics">{visibleModules.map((module, index) => <Link className="metric-card" key={module.path} to={module.to}><div><span>{module.label}</span><strong>{operationalQueries[index]?.isSuccess ? operationalQueries[index]?.data?.total : "—"}</strong><small>{operationalQueries[index]?.isError ? "Indisponible" : "Consulter le registre"}</small></div></Link>)}</div></section>}
    <div className="dashboard-panels">
      <div className="card"><h2>Parc par site</h2><p className="muted small">Véhicules non réformés · {siteRows.length} site(s) affiché(s){!siteId && sites.length > siteRows.length ? ` sur ${sites.length} sites autorisés (vue limitée)` : ""}</p>{siteRows.length === 0 ? <p className="muted">Aucun site disponible.</p> : <svg viewBox={`0 0 500 ${siteRows.length * 43 + 15}`} className="site-chart" role="img" aria-label="Nombre de véhicules par site">{siteRows.map((site, i) => {
        const value = siteCounts[i]?.isSuccess ? siteCounts[i]?.data?.total : undefined;
        const max = Math.max(1, ...siteCounts.map((q) => q.data?.total ?? 0));
        return <g key={site.site_id}><text x="0" y={i * 43 + 22}>{site.code}</text><rect className="chart-track" x="90" y={i * 43 + 6} width="350" height="22" rx="4" fill="#edf3fa" /><rect x="90" y={i * 43 + 6} width={(value ?? 0) / max * 350} height="22" rx="4" fill="#1784ef" /><text x="455" y={i * 43 + 22}>{value ?? "—"}</text><title>{site.name} : {value ?? "indisponible"}</title></g>;
      })}</svg>}{siteCounts.some((q) => q.isError) && <p className="warn-text small">Le comptage de certains sites est indisponible.</p>}</div>
      <div className="card"><h2>Répartition des états</h2><p className="muted small">Parc total : {fleet.isSuccess ? total : "—"} véhicule(s)</p>{ready && fleet.isSuccess && values.reduce((sum, value) => sum + value, 0) !== total && <p className="warn-text small">Répartition temporairement incohérente : actualisation en cours.</p>}<div className="status-distribution"><svg viewBox="0 0 180 180" className="donut-chart" role="img" aria-label="Répartition des statuts des véhicules"><circle className="chart-track" cx="90" cy="90" r="65" fill="none" stroke="#edf3fa" strokeWidth="24" />{consistent && total > 0 && values.map((v, i) => { const start = cumulative; cumulative += v / total * 100; return <circle key={states[i]} cx="90" cy="90" r="65" fill="none" stroke={colors[i]} strokeWidth="24" pathLength="100" strokeDasharray={`${v / total * 100} ${100 - v / total * 100}`} strokeDashoffset={-start} transform="rotate(-90 90 90)" />; })}<text x="90" y="88" textAnchor="middle" className="donut-total">{fleet.isSuccess ? total : "—"}</text><text x="90" y="107" textAnchor="middle" className="donut-caption">véhicules</text></svg><ul className="status-legend">{states.map((s, i) => <li key={s}><span className={`legend-dot legend-dot-${i}`} />{label(VEHICLE_STATUS, s)}<strong>{counts[i]?.isSuccess ? counts[i]?.data?.total ?? "—" : "—"}</strong></li>)}</ul></div></div>
    </div>
    <div className="card"><div className="page-head"><div><h2>Votre parc de véhicules</h2><p className="muted small">Premiers véhicules par numéro de parc</p></div><Link to="/vehicules">Voir tous les véhicules →</Link></div><DataState loading={fleet.isLoading} error={fleet.error} empty={fleet.data?.items.length === 0}><table><thead><tr><th>N° de parc</th><th>Immatriculation</th><th>Marque / modèle</th><th>État</th><th>Accès</th></tr></thead><tbody>{fleet.data?.items.map((v) => <tr key={v.vehicle_id}><td><Link to={`/vehicules/${v.vehicle_id}`}>{v.fleet_number}</Link></td><td>{v.registration_number ?? "—"}</td><td>{[v.make, v.model].filter(Boolean).join(" ") || "—"}</td><td><span className={`badge badge-${v.status === "AVAILABLE" ? "ok" : v.status === "IN_MAINTENANCE" ? "warn" : "bad"}`}>{label(VEHICLE_STATUS, v.status)}</span></td><td><Link to={`/vehicules/${v.vehicle_id}`}>Ouvrir</Link></td></tr>)}</tbody></table></DataState></div>
  </section>;
}
