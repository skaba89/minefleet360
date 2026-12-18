import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { read } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, Badge, DataState } from "../components/common";
import { CHECK, formatCount, parameterText, resultText, statusText, statusTone, type QualityCheck } from "../lib/dataQuality";
import { can } from "../lib/permissions";
import { formatDateTime } from "../lib/time";
import { useSites } from "../site/SiteContext";
import { DataQualityAnomalies } from "./DataQualityAnomalies";
import { DataQualityHistory } from "./DataQualityHistory";
import { DataQualityThresholds } from "./DataQualityThresholds";

const PERIODS = [7, 30, 90];

const FALLBACK: Record<string, string> = {
  BUSY: "L'assistant de rédaction est occupé : texte calculé par l'application.",
  UNFAITHFUL: "Le texte proposé par l'assistant ne respectait pas les chiffres du rapport : il a été écarté.",
};

/** Synthèse à la demande : jamais demandée d'office, et son origine est toujours affichée. */
function Summary({ query }: { query: { site_id: string | null; period_days: number } }) {
  const [open, setOpen] = useState(false);
  const summary = useQuery({
    queryKey: ["data-quality-summary", query],
    queryFn: () => read("/data-quality/summary", { query }),
    enabled: open,
    refetchOnWindowFocus: false,
    staleTime: Infinity,
    retry: false,
  });
  if (!open) return <p><button type="button" onClick={() => setOpen(true)}>Rédiger une synthèse</button></p>;
  const data = summary.data;
  return (
    <section className="card" aria-label="Synthèse">
      <h2>Synthèse</h2>
      <DataState loading={summary.isLoading} error={summary.error} empty={false}>
        {data && (
          <>
            <p>{data.text}</p>
            <p className="muted small">
              {data.source === "AI"
                ? `Rédigé par un modèle d'intelligence artificielle (${data.model}) à partir des totaux ci-dessous, sans nom d'engin ni de site. À relire : les totaux font foi.`
                : data.fallback && data.fallback !== "DISABLED"
                  ? FALLBACK[data.fallback] ?? "Assistant de rédaction indisponible : texte calculé par l'application."
                  : "Texte calculé par l'application, sans intelligence artificielle."}
            </p>
          </>
        )}
      </DataState>
      <button type="button" disabled={summary.isFetching} onClick={() => void summary.refetch()}>Refaire la synthèse</button>
    </section>
  );
}

function CheckCard({ check, siteCode }: { check: QualityCheck; siteCode: (id: string) => string }) {
  const text = CHECK[check.code];
  const others = check.to_review - check.examples.length;
  return (
    <li className="card quality-check">
      <div className="quality-check-head">
        <h2>{text.title}</h2>
        <Badge tone={statusTone(check)}>{statusText(check)}</Badge>
      </div>
      <p><strong>{resultText(check)}</strong></p>
      {check.status === "TO_REVIEW" && <p>{text.why}</p>}
      <p className="muted small">{check.period_bound ? "Sur la période choisie." : "État actuel, quelle que soit la période."}</p>
      {check.parameters.length > 0 && (
        <ul className="muted small" aria-label={`Paramètres : ${text.title}`}>
          {check.parameters.map((p) => <li key={p.code}>{parameterText(p)}</li>)}
        </ul>
      )}
      {check.examples.length > 0 && (
        <ul aria-label={`Exemples : ${text.title}`}>
          {check.examples.map((example) => {
            const to = text.to(example.entity_id);
            return (
              <li key={`${example.entity_id}-${example.site_id}`}>
                {to ? <Link to={to}>{example.reference}</Link> : example.reference}
                <span className="muted small"> — {siteCode(example.site_id)}</span>
              </li>
            );
          })}
        </ul>
      )}
      {others > 0 && <p className="muted small">Et {formatCount(others)} {others === 1 ? "autre" : "autres"}, non {others === 1 ? "affiché" : "affichés"} ici.</p>}
      {check.status === "TO_REVIEW" && <Link to={text.moduleLink}>{text.link}</Link>}
    </li>
  );
}

/** Qualité des données (P05-B) : constats en lecture seule, sans score ni correction. */
export function DataQualityPage() {
  const me = useMe();
  const { sites, siteId, timezoneOf } = useSites();
  const [days, setDays] = useState(30);
  // Historique à la demande : la page s'ouvre sur l'état présent, sans requête de plus.
  const [showHistory, setShowHistory] = useState(false);
  const [showAnomalies, setShowAnomalies] = useState(false);
  const [showThresholds, setShowThresholds] = useState(false);
  const allowed = can(me.grants, "supervision.quality.read", siteId);
  const query = { site_id: siteId, period_days: days };
  const report = useQuery({
    queryKey: ["data-quality", query],
    queryFn: () => read("/data-quality/report", { query }),
    enabled: allowed,
  });
  if (!allowed) return <AccessDenied />;
  const data = report.data;
  const siteCode = (id: string) => sites.find((s) => s.site_id === id)?.code ?? "Site non affiché";
  return (
    <section>
      <div className="page-head">
        <div>
          <h1>Qualité des données</h1>
          <p className="muted">
            Données manquantes ou douteuses à vérifier avant de s'appuyer sur les indicateurs. Lecture seule : la
            correction se fait dans le module concerné. Un constat n'est pas forcément une erreur.
          </p>
        </div>
      </div>
      <div className="filters">
        <label>
          Période
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {PERIODS.map((value) => <option key={value} value={value}>{value} derniers jours</option>)}
          </select>
        </label>
        <button type="button" disabled={report.isFetching} onClick={() => void report.refetch()}>Actualiser</button>
      </div>
      <DataState loading={report.isLoading} error={report.error} empty={false}>
        {data && (
          <>
            <p className="muted small">Données lues le {formatDateTime(data.generated_at, timezoneOf(siteId))}.</p>
            {data.not_authorized.length > 0 && (
              <div className="card" role="note" aria-label="Contrôles non exécutés">
                <p><strong>Rapport incomplet.</strong> Votre rôle n'a pas accès, sur ce périmètre, aux données de ces contrôles :</p>
                <ul>{data.not_authorized.map((code) => <li key={code}>{CHECK[code].title}</li>)}</ul>
              </div>
            )}
            <Summary key={`${siteId ?? ""}-${days}`} query={query} />
            <ul className="quality-list" aria-label="Contrôles de qualité">
              {data.checks.map((check) => <CheckCard key={check.code} check={check} siteCode={siteCode} />)}
            </ul>
            {showHistory ? (
              <DataQualityHistory key={siteId ?? ""} grants={me.grants} siteId={siteId} days={days} timezone={timezoneOf(siteId)} siteCode={siteCode} />
            ) : (
              <p><button type="button" onClick={() => setShowHistory(true)}>Voir l'historique</button></p>
            )}
            {showAnomalies ? (
              <DataQualityAnomalies key={siteId ?? ""} grants={me.grants} siteId={siteId} days={days} timezone={timezoneOf(siteId)} siteCode={siteCode} />
            ) : (
              <p><button type="button" onClick={() => setShowAnomalies(true)}>Voir les anomalies suivies</button></p>
            )}
            {showThresholds ? (
              <DataQualityThresholds grants={me.grants} timezone={timezoneOf(siteId)} />
            ) : (
              <p><button type="button" onClick={() => setShowThresholds(true)}>Voir les seuils des contrôles</button></p>
            )}
          </>
        )}
      </DataState>
    </section>
  );
}
