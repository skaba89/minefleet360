import type { ReactNode } from "react";

import { ApiError } from "../api/client";
import { issueLabel } from "../lib/labels";

/** États standard d'une zone de données : chargement, erreur (dont 403/404), vide. */
export function DataState({
  loading,
  error,
  empty,
  emptyText = "Aucun élément à afficher.",
  children,
}: {
  loading: boolean;
  error: unknown;
  empty: boolean;
  emptyText?: string;
  children: ReactNode;
}) {
  if (loading) return <div role="status" aria-busy="true" className="data-loading"><p className="muted">Chargement…</p><div aria-hidden="true" className="data-loading-placeholder"><span /><span /><span /></div></div>;
  if (error) return <ErrorMessage error={error} />;
  if (empty) return <p className="empty-state">{emptyText}</p>;
  return <>{children}</>;
}

type Reason = { code: string; date?: string | null; doc_type?: string | null };

function reasonsOf(error: ApiError): Reason[] {
  const details = error.details as { reasons?: Reason[] } | null;
  return details?.reasons ?? [];
}

/** Écriture locale refusée faute de place (`QuotaExceededError` d'IndexedDB) : rien n'a été enregistré. */
function storageFull(error: unknown): boolean {
  return typeof error === "object" && error !== null && (error as { name?: unknown }).name === "QuotaExceededError";
}

export function ErrorMessage({ error }: { error: unknown }) {
  if (storageFull(error)) {
    return (
      <p className="error" role="alert">
        Le stockage de cet appareil est plein : l'enregistrement n'a pas pu se faire. Libérez de l'espace, puis réessayez.
      </p>
    );
  }
  if (!(error instanceof ApiError)) return <p className="error" role="alert">Erreur inattendue.</p>;
  const title =
    error.status === 403
      ? "Vous n'avez pas accès à cette information."
      : error.status === 404
        ? "Élément introuvable ou hors de votre périmètre."
        : error.message;
  const reasons = reasonsOf(error);
  return (
    <div className="error" role="alert">
      <p>{title}</p>
      {reasons.length > 0 && (
        <ul>
          {/* Un même code peut revenir (un par document exigé) : il ne peut pas servir de clé. */}
          {reasons.map((r, index) => (
            <li key={index}>
              {issueLabel(r)}
              {r.date ? ` (échéance ${r.date.split("-").reverse().join("/")})` : ""}
            </li>
          ))}
        </ul>
      )}
      {error.requestId && <p className="muted small">Référence : {error.requestId}</p>}
    </div>
  );
}

export function Badge({ tone, children }: { tone: "ok" | "warn" | "bad" | "neutral"; children: ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

/**
 * Refus d'accès canonique d'une page pré-contrôlée : une seule forme (visuelle, sémantique et
 * textuelle) pour toute l'application. La zone de données d'une page autorisée reste, elle,
 * couverte par ErrorMessage (403 serveur = défense en profondeur) : deux situations distinctes,
 * deux messages stables — « …cette page » pour l'accès direct, « …cette information » pour la donnée.
 */
export function AccessDenied() {
  return (
    <div className="error" role="alert">
      <p>Vous n'avez pas accès à cette page.</p>
    </div>
  );
}

export function Pager({
  page,
  pageSize,
  total,
  onPage,
}: {
  page: number;
  pageSize: number;
  total: number;
  onPage: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <nav className="pager" aria-label="Pagination">
      <button type="button" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Précédent
      </button>
      <span>
        Page {page} sur {pages} — {total} élément{total > 1 ? "s" : ""}
      </span>
      <button type="button" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        Suivant
      </button>
    </nav>
  );
}
