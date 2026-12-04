import { useRef, useState } from "react";

import { ErrorMessage } from "./common";

/** Bouton d'export : un seul envoi à la fois, erreur affichée, avertissement si l'export a été tronqué. */
export function ExportButton({ label = "Exporter (CSV)", run }: { label?: string; run: () => Promise<{ truncated: boolean }> }) {
  const [pending, setPending] = useState(false);
  const inFlight = useRef(false);
  const [error, setError] = useState<unknown>(null);
  const [truncated, setTruncated] = useState(false);
  return (
    <span>
      <button
        type="button"
        disabled={pending}
        onClick={() => {
          if (inFlight.current) return;
          inFlight.current = true;
          setPending(true);
          setError(null);
          setTruncated(false);
          Promise.resolve().then(run)
            .then((r) => setTruncated(r.truncated))
            .catch(setError)
            .finally(() => { inFlight.current = false; setPending(false); });
        }}
      >
        {pending ? "Export en cours…" : label}
      </button>
      {truncated && <span role="status" className="warn-text small"> Export incomplet (limite de 5 000 lignes ou pagination interrompue) : affinez les filtres et réessayez.</span>}
      {error !== null && <ErrorMessage error={error} />}
    </span>
  );
}
