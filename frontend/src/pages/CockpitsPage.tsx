import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { read, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, DataState } from "../components/common";
import { objectiveLine } from "../components/PeriodIndicators";
import { can } from "../lib/permissions";
import { formatDateTime } from "../lib/time";
import { useSites } from "../site/SiteContext";

type Card = Schemas["CardOut"];
type CockpitCode = NonNullable<Schemas["CockpitOut"]["cockpit"]>;

const PERIODS = [7, 30, 90];

const PERIOD_TEXT: Record<Card["period"], (days: number) => string> = {
  PERIOD: (days) => `Période de ${days} jours`,
  ROLLING: (days) => `${days} derniers jours jusqu'à la lecture`,
  INSTANT: () => "État présent",
  NONE: () => "Aucune valeur calculée",
};

const STATUS_TEXT: Partial<Record<Card["status"], string>> = {
  PARTIAL: "Valeur non arrêtée",
  METHOD_NOT_VALIDATED: "Méthode non validée",
};

/** Valeur affichée d'une carte : jamais un zéro inventé, jamais un chiffre sans méthode validée. */
export function cardValue(card: Card): string {
  if (card.status === "METHOD_NOT_VALIDATED") return "Méthode non validée";
  if (card.value == null) return "—";
  const text = Number(card.value).toLocaleString("fr-FR", { maximumFractionDigits: card.digits });
  const prefix = card.status === "PARTIAL" ? "≥ " : "";
  return `${prefix}${text}${card.unit ? ` ${card.unit}` : ""}`;
}

/** Ligne d'objectif : même règle que l'accueil (docs/OBJECTIFS_SITES.md), sur une valeur exacte seulement. */
export function cardObjective(card: Card, days: number): string | null {
  if (!card.objective) return null;
  const figure = {
    value: card.value == null ? undefined : cardValue(card),
    detail: card.detail,
    raw: card.comparable && card.value != null ? Number(card.value) : undefined,
    unit: card.unit ?? undefined,
    digits: card.digits,
  };
  return objectiveLine(figure, card.objective, days);
}

/**
 * Cockpits de direction par rôle (FINAL99 P9-23, docs/COCKPITS.md). Le serveur choisit les cockpits et les cartes
 * selon les rôles et les sites du compte ; chaque carte dit sa source, sa période et sa définition.
 */
export function CockpitsPage() {
  const me = useMe();
  const { siteId, sites } = useSites();
  const [cockpit, setCockpit] = useState<CockpitCode | undefined>(undefined);
  const [days, setDays] = useState(30);
  const allowed = can(me.grants, "supervision.cockpit.read");
  const query = useQuery({
    queryKey: ["cockpits", me.workspace_code, me.user_account_id, cockpit, siteId, days],
    queryFn: () => read("/cockpits", { query: { cockpit, site_id: siteId, period_days: days } }),
    enabled: allowed,
    staleTime: 5 * 60_000,
    retry: false,
  });
  if (!allowed) return <AccessDenied />;
  const data = query.data;
  const siteName = siteId ? sites.find((s) => s.site_id === siteId)?.name ?? "site sélectionné" : "Tous les sites autorisés";
  return (
    <section>
      <div className="page-head">
        <div>
          <h1>Cockpits de direction</h1>
          <p className="muted small">
            Chiffres lus dans les écrans d'origine, avec les mêmes calculs et vos seuls droits. Un tiret signale une donnée
            absente, jamais un zéro.
          </p>
        </div>
        {data && data.available.length > 1 && (
          <label>
            Cockpit
            <select value={data.cockpit ?? ""} onChange={(e) => setCockpit(e.target.value as CockpitCode)}>
              {data.available.map((c) => <option key={c.code} value={c.code}>{c.title}</option>)}
            </select>
          </label>
        )}
        <label>
          Période
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {PERIODS.map((d) => <option key={d} value={d}>{d} derniers jours</option>)}
          </select>
        </label>
      </div>
      <DataState loading={query.isLoading} error={query.error} empty={!data || data.cockpit == null} emptyText="Aucun cockpit pour vos rôles.">
        {data && (
          <>
            <h2>{data.title}</h2>
            <p className="muted small">
              {siteName} · du {formatDateTime(data.period_start, me.timezone)} au {formatDateTime(data.period_end, me.timezone)}
            </p>
            <p className="muted small">
              {data.objectives === "SITE_REQUIRED"
                ? "Les objectifs se fixent par site : choisissez un site pour voir objectifs et écarts. "
                : data.objectives === "NOT_AUTHORIZED"
                  ? "Objectifs non lisibles avec vos droits sur ce site. "
                  : ""}
              <Link to="/objectifs-sites">Objectifs par site</Link>
              {can(me.grants, "supervision.report.read") && <> · <Link to="/rapports">Rapports périodiques (CSV, impression)</Link></>}
            </p>
            {data.hidden_cards > 0 && (
              <p role="status" className="muted small">
                {data.hidden_cards} carte(s) de ce cockpit masquée(s) : vos droits ne couvrent pas leur module sur ce périmètre.
              </p>
            )}
            {data.cards.length === 0 ? (
              <p className="empty-state">Aucune carte lisible sur ce périmètre.</p>
            ) : (
              <div className="dashboard-metrics">
                {data.cards.map((card) => {
                  const goal = cardObjective(card, data.period_days);
                  const flag = STATUS_TEXT[card.status];
                  return (
                    <div className="metric-card" key={card.code} data-card={card.code}>
                      <div>
                        <span>{card.title}</span>
                        <strong>{cardValue(card)}</strong>
                        <small>{card.detail}</small>
                        {flag && card.status !== "METHOD_NOT_VALIDATED" && <small className="warn-text">{flag}</small>}
                        {goal && <small>{goal}</small>}
                        <small className="muted">{PERIOD_TEXT[card.period](data.period_days)}</small>
                        <details>
                          <summary>Définition et source</summary>
                          <p className="small">{card.definition}</p>
                          <p className="small muted">Source : {card.source}</p>
                        </details>
                        <Link to={card.link}>Écran détaillé</Link>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}
      </DataState>
    </section>
  );
}
