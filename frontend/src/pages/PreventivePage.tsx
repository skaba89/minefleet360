import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { get, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, DataState } from "../components/common";
import { can } from "../lib/permissions";
import { useSites } from "../site/SiteContext";
import { VehiclePreventiveDues } from "./VehiclePreventiveDues";
import { VehiclePreventivePlans } from "./VehiclePreventivePlans";
import { VehiclePreventiveStatus } from "./VehiclePreventiveStatus";
import { SitePreventiveDues } from "./SitePreventiveDues";

export function PreventivePage() {
  const me = useMe();
  const { siteId } = useSites();
  const [vehicleId, setVehicleId] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => { setVehicleId(""); setSearch(""); }, [siteId]);
  const permitted = can(me.grants, "maintenance.preventive.read", siteId);
  const vehicles = useQuery({ queryKey: ["preventive-vehicle-choices", siteId], queryFn: () => get<{ items: Schemas["VehicleOut"][] }>("/vehicles", { site_id: siteId, page_size: 200 }), enabled: permitted && can(me.grants, "fleet.vehicle.read", siteId) });
  const selected = vehicles.data?.items.find((v) => v.vehicle_id === vehicleId && (!siteId || v.site_id === siteId));
  const choices = (vehicles.data?.items ?? []).filter((v) => v.vehicle_id === selected?.vehicle_id || [v.fleet_number, v.registration_number].some((value) => value?.toLowerCase().includes(search.trim().toLowerCase())));
  if (!permitted) return <AccessDenied />;
  return <section><div className="page-head"><div><h1>Maintenance préventive</h1><p className="muted">Suivi des plans et échéances d'entretien par véhicule</p></div></div><SitePreventiveDues siteId={siteId} /><div className="card"><DataState loading={vehicles.isLoading} error={vehicles.error} empty={vehicles.data?.items.length === 0}><label>Rechercher dans les véhicules chargés<input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="N° de parc ou immatriculation" /></label><label>Véhicule<select value={selected?.vehicle_id ?? ""} onChange={(e) => setVehicleId(e.target.value)}><option value="">Choisir un véhicule</option>{choices.map((v) => <option value={v.vehicle_id} key={v.vehicle_id}>{v.fleet_number}{v.registration_number ? ` · ${v.registration_number}` : ""}</option>)}</select></label>{choices.length === 0 && <p role="status" className="muted">Aucun véhicule chargé ne correspond à la recherche.</p>}</DataState></div>{selected ? <><VehiclePreventivePlans key={`plans-${selected.vehicle_id}`} vehicleId={selected.vehicle_id} siteId={selected.site_id} /><VehiclePreventiveStatus key={`status-${selected.vehicle_id}`} vehicleId={selected.vehicle_id} siteId={selected.site_id} /><VehiclePreventiveDues key={`dues-${selected.vehicle_id}`} vehicleId={selected.vehicle_id} siteId={selected.site_id} /></> : <div className="card"><p className="muted">Sélectionnez un véhicule pour consulter ses échéances et gérer ses plans d'entretien.</p></div>}</section>;
}
