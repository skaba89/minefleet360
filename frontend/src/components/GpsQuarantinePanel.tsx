import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { call, read } from "../api/client";
import { formatDateTime } from "../lib/time";
import { ErrorMessage } from "./common";

const LIMIT = 50;

/** Positions refusées car datées dans le futur : à examiner, puis à rejeter avec un motif. Rien n'est supprimé. */
export function GpsQuarantinePanel({ vehicleId, timeZone }: { vehicleId: string; timeZone: string }) {
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const key = ["gps-quarantine", vehicleId];
  const points = useQuery({
    queryKey: key,
    queryFn: () =>
      read("/vehicles/{vehicle_id}/gps/quarantine", {
        path: { vehicle_id: vehicleId },
        query: { pending_only: true, limit: LIMIT },
      }),
  });
  const pending = points.data ?? [];
  if (points.error) return <section className="card"><h2>Positions GPS en quarantaine</h2><ErrorMessage error={points.error} /></section>;
  if (pending.length === 0 && error === null) return null;

  async function discard(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      for (const point of pending) {
        await call("post", "/vehicles/{vehicle_id}/gps/quarantine/{quarantine_id}/discard", {
          path: { vehicle_id: vehicleId, quarantine_id: point.quarantine_id },
          body: { reason: reason.trim() },
        });
      }
      setReason("");
    } catch (err) {
      setError(err);
    } finally {
      // Même après un échec partiel : la liste montre ce qui reste réellement à décider.
      await queryClient.invalidateQueries({ queryKey: key });
      setBusy(false);
    }
  }

  return (
    <section className="card" aria-label="Positions GPS en quarantaine">
      <h2>Positions GPS en quarantaine</h2>
      <p className="muted small">
        Ces positions sont datées dans le futur : l'horloge du traceur est à vérifier. Elles ne comptent ni dans le suivi
        ni dans les alertes. Un rejet est motivé et reste tracé.
        {pending.length === LIMIT && ` Les ${LIMIT} plus récentes sont affichées.`}
      </p>
      {pending.length > 0 && (
        <>
          <div className="table-scroll" role="region" aria-label="Positions en attente" tabIndex={0}>
            <table>
              <thead><tr><th scope="col">Traceur</th><th scope="col">Date annoncée</th><th scope="col">Reçue le</th></tr></thead>
              <tbody>
                {pending.map((p) => (
                  <tr key={p.quarantine_id}>
                    <td>{p.device_id}</td>
                    <td>{formatDateTime(p.recorded_at, timeZone)}</td>
                    <td>{formatDateTime(p.received_at, timeZone)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <form className="inline" aria-label="Rejeter les positions affichées" onSubmit={(e) => void discard(e)}>
            <label>
              Motif du rejet
              <input required maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
            <button type="submit" disabled={busy || !reason.trim()}>
              {busy ? "Rejet en cours…" : pending.length === 1 ? "Rejeter la position" : `Rejeter les ${pending.length} positions affichées`}
            </button>
          </form>
        </>
      )}
      {error !== null && <ErrorMessage error={error} />}
    </section>
  );
}
