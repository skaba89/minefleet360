import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { ApiError, call, get, read, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, DataState, Pager } from "../components/common";
import { GatewayCredentialPanel } from "../components/GatewayCredentialPanel";
import { WheelBindingPanel } from "../components/WheelBindingPanel";
import { WheelHistoryPanel } from "../components/WheelHistoryPanel";
import { serverReviewState, WheelReviewPanel, type DecisionExtra, type ReviewAction, type ReviewRow } from "../components/WheelReviewPanel";
import { can } from "../lib/permissions";
import { useSites } from "../site/SiteContext";
import { sensorLabel, type SensorLocale } from "../lib/iotSensorLabels";

type Gateway = Schemas["GatewayOut"];
type Sensor = Schemas["SensorOut"];
type Page<T> = { items: T[]; total: number };
const PAGE_SIZE = 50;
const REVIEW_LIMIT = 100;
const REVIEW_LIMIT_MAX = 500;

export function IoTRegistryPage() {
  const me = useMe();
  const { sites, siteId, timezoneOf } = useSites();
  const siteLabels = new Map(sites.map((site) => [site.site_id, site.code]));
  const allowed = can(me.grants, "iot.registry.read");
  const [locale, setLocale] = useState<SensorLocale>("fr");
  const en = locale === "en";
  const [gatewayPage, setGatewayPage] = useState(1);
  const [sensorPage, setSensorPage] = useState(1);
  const [historyHours, setHistoryHours] = useState(24);
  const [reviewLimit, setReviewLimit] = useState(REVIEW_LIMIT);
  const [unresolvedOnly, setUnresolvedOnly] = useState(false);
  const [selection, setSelection] = useState<{ sensorId: string; end: string; context: string } | null>(null);
  // Passerelle conservée telle quelle : recharger le registre ne doit pas effacer un jeton affiché une seule fois.
  const [credentialsOf, setCredentialsOf] = useState<Gateway | null>(null);
  const gateways = useQuery({
    queryKey: ["iot-gateways", me.workspace_code, me.user_account_id, gatewayPage],
    queryFn: () => get<Page<Gateway>>("/iot/gateways", { page: gatewayPage, page_size: PAGE_SIZE }),
    enabled: allowed,
  });
  const sensors = useQuery({
    queryKey: ["iot-sensors", me.workspace_code, me.user_account_id, sensorPage],
    queryFn: () => get<Page<Sensor>>("/iot/sensors", { page: sensorPage, page_size: PAGE_SIZE }),
    enabled: allowed,
  });
  const context = JSON.stringify([me.workspace_code, me.user_account_id, siteId]);
  const selectedSensor = selection?.context === context && sensors.isSuccess && !sensors.isFetching
    ? sensors.data.items.find((sensor) => sensor.sensor_id === selection?.sensorId && (!siteId || sensor.site_id === siteId) && can(me.grants, "iot.registry.read", sensor.site_id)) : undefined;
  const historyEnd = selection?.end ?? "";
  const history = useQuery({
    queryKey: ["iot-wheel-history", me.workspace_code, me.user_account_id, siteId, selectedSensor?.sensor_id, historyEnd, historyHours],
    queryFn: () => read("/iot/sensors/{sensor_id}/history", {
      path: { sensor_id: selectedSensor!.sensor_id },
      query: { start: new Date(Date.parse(historyEnd) - historyHours * 60 * 60 * 1000).toISOString(), end: historyEnd, limit: 500 },
    }),
    enabled: allowed && !!selectedSensor && !!historyEnd,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  // L'état de chaque observation est calculé par le serveur sur tout son historique de décisions.
  const reviews = useQuery({
    queryKey: ["iot-review-states", me.workspace_code, me.user_account_id, siteId, selectedSensor?.sensor_id, historyEnd, historyHours, reviewLimit, unresolvedOnly],
    queryFn: () => read("/iot/sensors/{sensor_id}/review-states", {
      path: { sensor_id: selectedSensor!.sensor_id },
      query: { start: new Date(Date.parse(historyEnd) - historyHours * 60 * 60 * 1000).toISOString(), end: historyEnd, limit: reviewLimit, unresolved_only: unresolvedOnly },
    }),
    enabled: allowed && !!selectedSensor && !!historyEnd,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const canDecide = !!selectedSensor && can(me.grants, "iot.review.decide", selectedSensor.site_id);
  const assignees = useQuery({
    queryKey: ["iot-review-assignees", me.workspace_code, me.user_account_id, selectedSensor?.sensor_id, historyEnd],
    queryFn: () => read("/iot/sensors/{sensor_id}/review-assignees", { path: { sensor_id: selectedSensor!.sensor_id }, query: { limit: 500 } }),
    enabled: canDecide && !!historyEnd,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const decide = useMutation({
    mutationFn: (body: Schemas["ReviewDecisionCreate"]) => call("post", "/iot/review-decisions", { body }),
    // Aussi après un refus ou une réponse perdue : l'état affiché ou l'annuaire peut être périmé.
    onSettled: (_data, error) => {
      void reviews.refetch();
      if (error) void assignees.refetch();
    },
  });
  if (!allowed) return <AccessDenied />;
  const dateLocale = en ? "en-GB" : "fr-FR";
  const gatewayRows = gateways.data?.items ?? [];
  const sensorRows = sensors.data?.items ?? [];
  return (
    <section>
      <div className="page-head"><div><h1>{en ? "Smart Wheel Safety — IoT equipment" : "Smart Wheel Safety — équipements IoT"}</h1><p className="muted">{en ? "Inventory, measurement history and observations for review" : "Inventaire, historique des mesures et observations à examiner"}</p></div></div>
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
            <tbody>{gateways.data?.items.map((g) => <tr key={g.gateway_id}><td>{g.external_id}{can(me.grants, "iot.credential.manage", g.site_id) && <button type="button" onClick={() => setCredentialsOf(g)}>{en ? "Credentials" : "Identifiants"}</button>}</td><td>{g.model}</td><td>{siteLabels.get(g.site_id) ?? "—"}{siteId === g.site_id ? (en ? " (selected)" : " (sélectionné)") : ""}</td><td>{g.source_kind === "PHYSICAL" ? (en ? "Physical" : "Physique") : (en ? "Simulated" : "Simulée")}</td><td>{g.status === "REGISTERED" ? (en ? "Registered" : "Enregistrée") : (en ? "Retired" : "Retirée")}</td></tr>)}</tbody>
          </table>
          <Pager page={gatewayPage} pageSize={PAGE_SIZE} total={gateways.data?.total ?? 0} onPage={setGatewayPage} />
        </DataState>
      </section>
      {credentialsOf && <GatewayCredentialPanel key={credentialsOf.gateway_id} gateway={credentialsOf} timeZone={timezoneOf(credentialsOf.site_id)} locale={locale} onClose={() => setCredentialsOf(null)} />}
      <section className="card">
        <h2>{en ? "Sensors" : "Capteurs"}</h2>
        <p className="muted small">{en ? "Last successful retrieval" : "Dernière récupération réussie"} : {sensors.dataUpdatedAt > 0 ? new Date(sensors.dataUpdatedAt).toLocaleString(dateLocale, { timeZone: me.timezone }) : "—"}</p>
        <DataState loading={sensors.isLoading} error={sensors.error} empty={!sensors.data?.items.length} emptyText={en ? "No registered sensors." : "Aucun capteur enregistré."}>
          <table><thead><tr><th scope="col">{en ? "Identifier" : "Identifiant"}</th><th scope="col">Type</th><th scope="col">Site</th><th scope="col">{en ? "Origin" : "Origine"}</th><th scope="col">{en ? "Status" : "Statut"}</th></tr></thead>
            <tbody>{sensors.data?.items.map((s) => <tr key={s.sensor_id}><td>{s.external_id}{(!siteId || s.site_id === siteId) && can(me.grants, "iot.registry.read", s.site_id) && <button type="button" onClick={() => { setUnresolvedOnly(false); setSelection({ sensorId: s.sensor_id, end: new Date().toISOString(), context }); }}>{en ? "View history" : "Voir l’historique"}</button>}</td><td>{sensorLabel(s.sensor_kind, locale)}</td><td>{siteLabels.get(s.site_id) ?? "—"}{siteId === s.site_id ? (en ? " (selected)" : " (sélectionné)") : ""}</td><td>{s.source_kind === "PHYSICAL" ? (en ? "Physical" : "Physique") : (en ? "Simulated" : "Simulée")}</td><td>{s.status === "REGISTERED" ? (en ? "Registered" : "Enregistré") : (en ? "Retired" : "Retiré")}</td></tr>)}</tbody>
          </table>
          <Pager page={sensorPage} pageSize={PAGE_SIZE} total={sensors.data?.total ?? 0} onPage={(page) => { setSelection(null); setSensorPage(page); }} />
        </DataState>
      </section>
      {selectedSensor && <section className="card" aria-labelledby="wheel-history-heading">
        <h2 id="wheel-history-heading">{en ? "Selected sensor" : "Capteur sélectionné"} : {selectedSensor.external_id}</h2>
        <p className="muted small">{en ? "Selected period at request time, up to 500 latest records; not a live safety assessment." : "Période sélectionnée à la demande, au maximum 500 relevés récents ; pas de diagnostic de sécurité en temps réel."}</p>
        <p>{en ? "Origin" : "Origine"} : {selectedSensor.source_kind === "PHYSICAL" ? (en ? "Physical" : "Physique") : (en ? "Simulated" : "Simulée")}</p>
        <WheelBindingPanel key={selectedSensor.sensor_id} sensor={selectedSensor} canManage={can(me.grants, "iot.binding.manage", selectedSensor.site_id)} timeZone={timezoneOf(selectedSensor.site_id)} locale={locale} />
        <label>{en ? "History period" : "Période historique"}{" "}
          <select value={historyHours} onChange={(event) => { setUnresolvedOnly(false); setHistoryHours(Number(event.target.value)); }}>
            <option value={6}>{en ? "6 hours" : "6 heures"}</option>
            <option value={24}>{en ? "24 hours" : "24 heures"}</option>
            <option value={168}>{en ? "7 days" : "7 jours"}</option>
          </select>
        </label>
        <button type="button" onClick={() => setSelection(null)}>{en ? "Close history" : "Fermer l’historique"}</button>
        <button type="button" onClick={() => setSelection({ sensorId: selectedSensor.sensor_id, end: new Date().toISOString(), context })}>{en ? "Refresh history" : "Actualiser l’historique"}</button>
        {history.isFetching ? <p role="status">{en ? "Loading history…" : "Chargement de l’historique…"}</p> : history.isError ? <p role="alert">{en ? "History unavailable." : "Historique indisponible."}</p> : history.isSuccess ? <>{history.data.length === 500 && <p role="status">{en ? "Record limit reached. Select a shorter period to inspect recent measurements." : "Limite de relevés atteinte. Sélectionnez une période plus courte pour consulter les mesures récentes."}</p>}<WheelHistoryPanel rows={history.data} locale={locale} /></> : null}
        {reviews.isPending ? <p role="status">{en ? "Loading review observations…" : "Chargement des observations à examiner…"}</p> : reviews.isError ? <p role="alert">{en ? "Review observations unavailable." : "Observations à examiner indisponibles."}</p> : <>
          {unresolvedOnly ? <p role="status">{en ? "Showing every unresolved observation, whatever its date." : "Toutes les observations non clôturées sont affichées, quelle que soit leur date."}{" "}<button type="button" onClick={() => setUnresolvedOnly(false)}>{en ? "Back to the selected period" : "Revenir à la période choisie"}</button></p>
            : reviews.data.older_unresolved && <p className="warn-text" role="status">{en ? "Unresolved observations are older than the selected period." : "Des observations non clôturées sont plus anciennes que la période choisie."}{" "}<button type="button" onClick={() => setUnresolvedOnly(true)}>{en ? "Show all unresolved observations" : "Afficher toutes les observations non clôturées"}</button></p>}
          {reviews.data.truncated && <p role="status">{unresolvedOnly ? (en ? `Only the ${reviewLimit} most recent unresolved observations are shown.` : `Seules les ${reviewLimit} observations non clôturées les plus récentes sont affichées.`) : en ? `Only the ${reviewLimit} most recent observations are shown for this period.` : `Seules les ${reviewLimit} observations les plus récentes de la période sont affichées.`}{reviewLimit < REVIEW_LIMIT_MAX && <>{" "}<button type="button" onClick={() => setReviewLimit(REVIEW_LIMIT_MAX)}>{en ? "Show more observations" : "Afficher plus d’observations"}</button></>}</p>}
          {canDecide && assignees.isError && <p role="status">{en ? "Assignee directory unavailable: you can only assign to yourself." : "Annuaire des affectataires indisponible : vous ne pouvez affecter qu’à vous-même."}</p>}
          {assignees.data?.truncated && <p role="status">{en ? "Assignee directory truncated: some authorized people are not listed." : "Annuaire tronqué : certaines personnes habilitées ne sont pas proposées."}</p>}
          {decide.isError && <p role="alert">{decide.error instanceof ApiError ? decide.error.message : (en ? "Decision refused." : "Décision refusée.")}</p>}
          <WheelReviewPanel
            rows={reviews.data.items.map((row): ReviewRow => ({ measurement_id: row.measurement_id, sensor_id: row.sensor_id, site_id: row.site_id, source_kind: row.source_kind, review_code: row.review_code, evaluated_at: row.evaluated_at, state: serverReviewState(row) }))}
            canDecide={canDecide}
            deciding={decide.isPending || reviews.isFetching || assignees.isLoading}
            currentUserId={me.user_account_id}
            assignees={assignees.data?.items}
            onDecide={(row, action: ReviewAction, note, extra?: DecisionExtra) => {
              decide.mutate({
                measurement_id: row.measurement_id,
                review_code: row.review_code,
                action,
                note,
                assignee_user_id: action === "ASSIGNED" || action === "REASSIGNED" ? extra?.assignee_user_id ?? me.user_account_id : null,
                assignment_decision_id: extra?.assignment_decision_id ?? null,
                resolution_code: extra?.resolution_code ?? null,
              });
            }}
            locale={locale}
          />
        </>}
      </section>}
    </section>
  );
}
