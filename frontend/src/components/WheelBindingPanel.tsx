import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { ApiError, call, read, type Schemas } from "../api/client";
import type { SensorLocale } from "../lib/iotSensorLabels";
import { formatDateTime, utcToZonedInput, zonedInputToUtc } from "../lib/time";
import { DataState } from "./common";

type Binding = Schemas["BindingOut"];
type CloseReason = Schemas["BindingClose"]["reason"];
const HISTORY = 20;
const VEHICLES = 200;

const CLOSE_REASON: Record<CloseReason, [string, string]> = {
  SENSOR_REMOVED: ["Capteur déposé", "Sensor removed"],
  SENSOR_FAILED: ["Capteur en panne", "Sensor failed"],
  VEHICLE_OUT_OF_SERVICE: ["Engin hors service", "Vehicle out of service"],
  ENTRY_ERROR: ["Erreur de saisie", "Entry error"],
  OTHER: ["Autre", "Other"],
};
const REASON: Record<NonNullable<Binding["close_reason"]>, [string, string]> = {
  ...CLOSE_REASON,
  REPLACED: ["Remplacé", "Replaced"],
  TYRE_DISMOUNTED: ["Pneu démonté", "Tyre dismounted"],
};

interface Props {
  sensor: Schemas["SensorOut"];
  canManage: boolean;
  timeZone: string;
  locale?: SensorLocale;
}

/** Pose et dépose d'un capteur sur une roue (P04-B). Le pneu et le site sont déduits par le serveur. */
export function WheelBindingPanel({ sensor, canManage, timeZone, locale = "fr" }: Props) {
  const t = (fr: string, en: string) => (locale === "en" ? en : fr);
  const pick = ([fr, en]: [string, string]) => t(fr, en);
  const now = () => utcToZonedInput(new Date(), timeZone);
  const [form, setForm] = useState({ vehicle: "", position: "", start: now(), replace: false });
  const [end, setEnd] = useState<{ at: string; reason: CloseReason | "" }>({ at: now(), reason: "" });
  const bindings = useQuery({
    queryKey: ["iot-wheel-bindings", sensor.sensor_id],
    queryFn: () => read("/iot/wheel-bindings", { query: { sensor_id: sensor.sensor_id, page: 1, page_size: HISTORY } }),
  });
  const items = bindings.data?.items ?? [];
  const current = items.find((item) => item.valid_to === null);
  const registered = sensor.status === "REGISTERED";
  const vehicles = useQuery({
    queryKey: ["iot-binding-vehicles", sensor.site_id],
    queryFn: () => read("/vehicles", { query: { site_id: sensor.site_id, page: 1, page_size: VEHICLES } }),
    enabled: canManage && registered,
  });
  // Après un refus aussi : une autre personne a pu modifier l'association entre-temps.
  const onSettled = () => void bindings.refetch();
  const open = useMutation({
    mutationFn: (body: Schemas["BindingCreate"]) => call("post", "/iot/wheel-bindings", { body }),
    onSuccess: () => setForm({ vehicle: "", position: "", start: now(), replace: false }),
    onSettled,
  });
  const close = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Schemas["BindingClose"] }) =>
      call("post", "/iot/wheel-bindings/{binding_id}/close", { path: { binding_id: id }, body }),
    onSuccess: () => setEnd({ at: now(), reason: "" }),
    onSettled,
  });
  const error = open.error ?? close.error;
  const busy = open.isPending || close.isPending || bindings.isFetching;

  const submitOpen = (event: FormEvent) => {
    event.preventDefault();
    close.reset();
    open.mutate({
      sensor_id: sensor.sensor_id,
      vehicle_id: form.vehicle,
      position_code: form.position,
      valid_from: zonedInputToUtc(form.start, timeZone).toISOString(),
      replace: form.replace,
    });
  };
  const submitClose = (event: FormEvent) => {
    event.preventDefault();
    if (!current || !end.reason) return;
    open.reset();
    close.mutate({ id: current.binding_id, body: { valid_to: zonedInputToUtc(end.at, timeZone).toISOString(), reason: end.reason } });
  };

  return (
    <section aria-labelledby="wheel-binding-heading">
      <h3 id="wheel-binding-heading">{t("Roue équipée", "Equipped wheel")}</h3>
      <DataState loading={bindings.isLoading} error={bindings.error} empty={false}>
        <p>
          {current
            ? <><strong>{current.vehicle_fleet_number} · {current.position_code}</strong>, {t("depuis le", "since")} {formatDateTime(current.valid_from, timeZone)}{current.tyre_id ? t(", pneu suivi.", ", tracked tyre.") : t(", aucun pneu suivi à cette position.", ", no tracked tyre at this position.")}</>
            : t("Ce capteur n'est posé sur aucune roue : ses mesures ne sont rattachées à aucun engin.", "This sensor is not fitted to any wheel: its measurements are not linked to a vehicle.")}
        </p>
        {error && <p className="error" role="alert">{error instanceof ApiError ? error.message : t("Enregistrement impossible.", "Could not save.")}</p>}
        {canManage && current && (
          <form aria-label={t("Déposer le capteur", "Remove the sensor")} className="filters" onSubmit={submitClose}>
            <label>{t("Déposé le", "Removed on")}<input type="datetime-local" required value={end.at} onChange={(e) => setEnd({ ...end, at: e.target.value })} /></label>
            <label>{t("Motif", "Reason")}
              <select required value={end.reason} onChange={(e) => setEnd({ ...end, reason: e.target.value as CloseReason | "" })}>
                <option value="">{t("Choisir…", "Select…")}</option>
                {Object.entries(CLOSE_REASON).map(([code, name]) => <option key={code} value={code}>{pick(name)}</option>)}
              </select>
            </label>
            <button type="submit" disabled={busy}>{t("Enregistrer la dépose", "Record removal")}</button>
          </form>
        )}
        {canManage && registered && (
          <form aria-label={t("Poser le capteur", "Fit the sensor")} className="filters" onSubmit={submitOpen}>
            <label>{t("Engin", "Vehicle")}
              <select required value={form.vehicle} onChange={(e) => setForm({ ...form, vehicle: e.target.value })}>
                <option value="">{t("Choisir…", "Select…")}</option>
                {(vehicles.data?.items ?? []).filter((v) => v.status !== "RETIRED").map((v) => <option key={v.vehicle_id} value={v.vehicle_id}>{v.fleet_number}</option>)}
              </select>
            </label>
            <label>{t("Position", "Position")}<input required maxLength={16} pattern="[A-Z0-9\-]{1,16}" placeholder="AV-G" value={form.position} onChange={(e) => setForm({ ...form, position: e.target.value.trim().toUpperCase() })} /></label>
            <label>{t("Posé le", "Fitted on")}<input type="datetime-local" required value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} /></label>
            <label className="checkbox"><input type="checkbox" checked={form.replace} onChange={(e) => setForm({ ...form, replace: e.target.checked })} /> {t("Clore les associations en cours de ce capteur et de cette roue", "Close current links of this sensor and this wheel")}</label>
            <button type="submit" disabled={busy || vehicles.isLoading}>{t("Enregistrer la pose", "Record fitting")}</button>
          </form>
        )}
        {vehicles.isError && <p role="status">{t("Liste des engins indisponible : la pose ne peut pas être enregistrée.", "Vehicle list unavailable: fitting cannot be recorded.")}</p>}
        {(vehicles.data?.total ?? 0) > VEHICLES && <p role="status">{t(`Seuls les ${VEHICLES} premiers engins du site sont proposés.`, `Only the first ${VEHICLES} vehicles of the site are listed.`)}</p>}
        {items.some((item) => item.valid_to) && (
          <>
            <h4>{t("Poses précédentes", "Previous fittings")}</h4>
            <ul>
              {items.filter((item) => item.valid_to).map((item) => (
                <li key={item.binding_id}>
                  {item.vehicle_fleet_number} · {item.position_code} : {formatDateTime(item.valid_from, timeZone)} → {formatDateTime(item.valid_to, timeZone)}
                  {item.close_reason && ` (${pick(REASON[item.close_reason])})`}
                </li>
              ))}
            </ul>
            {(bindings.data?.total ?? 0) > HISTORY && <p className="muted small">{t(`Les ${HISTORY} poses les plus récentes sont affichées.`, `The ${HISTORY} most recent fittings are shown.`)}</p>}
          </>
        )}
      </DataState>
    </section>
  );
}
