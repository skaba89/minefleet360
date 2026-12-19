import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { read, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, Badge, DataState } from "../components/common";
import { can } from "../lib/permissions";
import { formatDateTime } from "../lib/time";
import { useSites } from "../site/SiteContext";
import { figureValue } from "./ReportsPage";

type Answer = Schemas["CopilotAnswer"];
type Figure = Schemas["ReportFigure"];
type QuestionCode = Answer["question"];
type Ai = Schemas["CopilotAi"];

const PERIODS = [7, 30, 90];

export const DETERMINISTIC = "Calcul déterministe — IA non activée";

const STATUS: Record<Answer["status"], { tone: "ok" | "warn" | "bad"; text: string }> = {
  ANSWERED: { tone: "ok", text: "Réponse calculée" },
  NOT_AUTHORIZED: { tone: "bad", text: "Non autorisé pour ce périmètre" },
  METHOD_NOT_VALIDATED: { tone: "warn", text: "Méthode non validée — aucun chiffre produit" },
};

const FIGURE_STATUS: Record<Figure["status"], { tone: "ok" | "warn" | "bad" | "neutral"; text: string }> = {
  OK: { tone: "ok", text: "Calculé" },
  PARTIAL: { tone: "warn", text: "Partiel" },
  NO_DATA: { tone: "neutral", text: "Données manquantes" },
  METHOD_NOT_VALIDATED: { tone: "warn", text: "Méthode non validée" },
};

const PERIOD_TEXT: Record<Figure["period"], (days: number) => string> = {
  PERIOD: (days) => `Période de ${days} jours`,
  ROLLING: (days) => `${days} derniers jours jusqu'à la lecture`,
  INSTANT: () => "État présent",
  NONE: () => "Aucune valeur calculée",
  LAST_24H: () => "24 dernières heures",
};

const AI_REASON: Record<NonNullable<Ai["reason"]>, string> = {
  DISABLED: "passerelle IA coupée",
  NOT_REQUESTED: "reformulation non demandée",
  BUSY: "passerelle occupée",
  REFUSED: "demande refusée",
  UNAVAILABLE: "passerelle indisponible",
  INVALID_RESPONSE: "réponse invalide de la passerelle",
  UNFAITHFUL: "texte écarté par le contrôle de fidélité",
};

/** Mention IA : jamais « IA » sans texte réellement reçu et passerelle disponible (docs/AI_COPILOT.md §7). */
export function AiNotice({ ai }: { ai: Ai }) {
  if (!ai.available && ai.reason === "DISABLED") {
    return <p role="note" className="card"><strong>{DETERMINISTIC}</strong> : chiffres, explication et recommandations sont calculés par l'application à partir des écrans d'origine, sans modèle.</p>;
  }
  if (ai.available && ai.text) {
    return (
      <section aria-labelledby="copilot-ai" className="card">
        <h3 id="copilot-ai">Reformulation IA{ai.model ? ` (modèle ${ai.model})` : ""}</h3>
        <p>{ai.text}</p>
        <p className="muted small">Texte produit par un modèle à partir des seuls constats calculés ; l'explication calculée ci-dessus fait foi.</p>
      </section>
    );
  }
  return <p role="note" className="muted small">Calcul déterministe — aucune reformulation IA ({ai.reason ? AI_REASON[ai.reason] : "non disponible"}).</p>;
}

function FigureTable({ figures, days }: { figures: Figure[]; days: number }) {
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr><th>Indicateur</th><th>Valeur et unité</th><th>État</th><th>Période</th><th>Source</th><th>Définition</th></tr>
        </thead>
        <tbody>
          {figures.map((figure) => (
            <tr key={figure.code} data-figure={figure.code}>
              <td>{figure.title}</td>
              <td><strong>{figureValue(figure)}</strong>{figure.detail && <><br /><span className="muted small">{figure.detail}</span></>}</td>
              <td><Badge tone={FIGURE_STATUS[figure.status].tone}>{FIGURE_STATUS[figure.status].text}</Badge></td>
              <td>{PERIOD_TEXT[figure.period](days)}</td>
              <td>{figure.source} <Link to={figure.link}>Ouvrir l'écran</Link></td>
              <td>{figure.definition}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AnswerView({ answer, timezone }: { answer: Answer; timezone: string }) {
  const status = STATUS[answer.status];
  // Écrans sources : ceux des chiffres et des recommandations, sans doublon.
  const screens = new Map<string, string>();
  for (const section of answer.sections) for (const figure of section.figures) if (!screens.has(figure.link)) screens.set(figure.link, figure.title);
  for (const rec of answer.recommendations) if (!screens.has(rec.link)) screens.set(rec.link, rec.text);
  return (
    <article aria-labelledby="copilot-answer" data-status={answer.status}>
      <h2 id="copilot-answer">{answer.title}</h2>
      <p><Badge tone={status.tone}>{status.text}</Badge></p>
      <dl className="small">
        <dt>Période</dt>
        <dd>du {formatDateTime(answer.period_start, timezone)} au {formatDateTime(answer.period_end, timezone)} ({answer.period_days} jours)</dd>
        <dt>Sites</dt>
        <dd>{answer.sites.map((s) => `${s.name} (${s.code})`).join(", ") || "Aucun site"}</dd>
        <dt>Fraîcheur</dt>
        <dd>Calculé le {formatDateTime(answer.generated_at, timezone)}</dd>
      </dl>
      <p className="small"><strong>{answer.computed_by}</strong></p>
      <AiNotice ai={answer.ai} />
      <h3>Explication (gabarits fixes)</h3>
      <ul>{answer.explanation.map((line) => <li key={line}>{line}</li>)}</ul>
      {answer.status === "METHOD_NOT_VALIDATED" && (
        <p role="status" className="muted">Aucun chiffre ni aucun contrat désigné : la méthode de calcul n'est pas validée.</p>
      )}
      {answer.hidden_sections.length > 0 && (
        <section aria-labelledby="copilot-hidden">
          <h3 id="copilot-hidden">Parties masquées</h3>
          <p className="muted small">Vos droits sur ce périmètre ne couvrent pas leur écran d'origine : aucune valeur n'est affichée.</p>
          <ul>{answer.hidden_sections.map((title) => <li key={title}>{title} <Badge tone="neutral">Masquée</Badge></li>)}</ul>
        </section>
      )}
      {answer.sections.map((section) => (
        <section key={section.code} data-section={section.code} aria-labelledby={`copilot-section-${section.code}`}>
          <h3 id={`copilot-section-${section.code}`}>{section.title}</h3>
          {section.figures.length > 0 && <FigureTable figures={section.figures} days={answer.period_days} />}
          {section.tables.map((table) => (
            <div key={table.code} data-table={table.code}>
              <h4>{table.title}</h4>
              <p className="muted small">{table.definition} {PERIOD_TEXT[table.period](answer.period_days)}. Source : {table.source}.</p>
              {table.rows.length === 0 ? (
                <p className="empty-state">Aucune ligne sur ce périmètre.</p>
              ) : (
                <div className="table-scroll">
                  <table>
                    <thead><tr>{table.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                    <tbody>
                      {table.rows.map((row, i) => (
                        <tr key={i}>{row.map((cell, j) => <td key={j}>{cell ?? <span title="Valeur absente">—</span>}</td>)}</tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {table.truncated && <p className="muted small">Tableau limité aux premières lignes : écran d'origine pour la suite.</p>}
              {table.limits.length > 0 && <ul className="small muted">{table.limits.map((l) => <li key={l}>{l}</li>)}</ul>}
            </div>
          ))}
          <p className="small muted">Sources (route et permission) : {section.sources.join(" ; ")}</p>
          {section.limits.length > 0 && <ul className="small muted">{section.limits.map((l) => <li key={l}>{l}</li>)}</ul>}
        </section>
      ))}
      {answer.recommendations.length > 0 && (
        <section aria-labelledby="copilot-reco">
          <h3 id="copilot-reco">Recommandations (règles existantes, rien n'est déclenché)</h3>
          <ul>
            {answer.recommendations.map((rec) => (
              <li key={rec.code}>{rec.text} <span className="muted small">— fondement : {rec.basis}</span> <Link to={rec.link}>Agir dans l'écran</Link></li>
            ))}
          </ul>
        </section>
      )}
      {screens.size > 0 && (
        <nav aria-label="Écrans sources" className="tiles">
          {[...screens].map(([to, title]) => <Link key={to} className="tile" to={to}>Écran source : {title}</Link>)}
        </nav>
      )}
      <h3>Limites</h3>
      <ul className="small">{answer.limits.map((l) => <li key={l}>{l}</li>)}</ul>
    </article>
  );
}

/**
 * Copilote (FINAL99 P12-07, docs/AI_COPILOT.md) : questions d'un registre FERMÉ, aucune saisie libre. Le serveur
 * lit chaque partie dans son écran d'origine avec les droits du compte ; l'écran ne calcule rien.
 */
export function CopilotPage() {
  const me = useMe();
  const { sites, siteId: currentSite } = useSites();
  const allowed = can(me.grants, "supervision.copilot.ask");
  const [question, setQuestion] = useState<QuestionCode | "">("");
  const [siteId, setSiteId] = useState<string | null>(currentSite);
  const [days, setDays] = useState(30);
  const [withAi, setWithAi] = useState(false);
  const catalog = useQuery({
    queryKey: ["copilot-questions", me.workspace_code, me.user_account_id],
    queryFn: () => read("/copilot/questions"),
    enabled: allowed,
    staleTime: 5 * 60_000,
    retry: false,
  });
  const aiOffered = catalog.data?.ai.available === true;
  const answer = useQuery({
    queryKey: ["copilot-answer", me.workspace_code, me.user_account_id, question, siteId, days, aiOffered && withAi],
    queryFn: () => read("/copilot/ask", {
      query: { question: question as QuestionCode, site_id: siteId, period_days: days, with_ai: aiOffered && withAi },
    }),
    enabled: allowed && question !== "",
    staleTime: 5 * 60_000,
    retry: false,
  });
  if (!allowed) return <AccessDenied />;
  const chosen = catalog.data?.questions.find((q) => q.code === question);
  return (
    <section>
      <div className="page-head">
        <div>
          <h1>Copilote</h1>
          <p className="muted small">
            Questions d'un registre fermé : chaque réponse est lue dans les écrans d'origine, avec vos seuls droits.
            Aucune saisie libre. <Link to="/rapports">Rapports</Link>
          </p>
        </div>
      </div>
      <DataState loading={catalog.isLoading} error={catalog.error} empty={!catalog.data?.questions.length} emptyText="Aucune question disponible.">
        {catalog.data && (
          <>
            {!aiOffered && <p role="note" className="muted small"><strong>{DETERMINISTIC}</strong> : passerelle IA coupée, réponses calculées sans modèle.</p>}
            <div className="toolbar">
              <label>
                Question
                <select value={question} onChange={(e) => setQuestion(e.target.value as QuestionCode | "")}>
                  <option value="">— Choisir une question —</option>
                  {catalog.data.questions.map((q) => (
                    <option key={q.code} value={q.code}>{q.title}{q.readable ? "" : " (non lisible avec vos droits)"}</option>
                  ))}
                </select>
              </label>
              <label>
                Site
                <select value={siteId ?? ""} onChange={(e) => setSiteId(e.target.value || null)}>
                  <option value="">Tous mes sites</option>
                  {sites.map((s) => <option key={s.site_id} value={s.site_id}>{s.code} — {s.name}</option>)}
                </select>
              </label>
              <label>
                Période
                <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
                  {PERIODS.map((d) => <option key={d} value={d}>{d} derniers jours</option>)}
                </select>
              </label>
              {aiOffered && (
                <label className="checkbox">
                  <input type="checkbox" checked={withAi} onChange={(e) => setWithAi(e.target.checked)} />
                  Demander une reformulation IA (facultative, l'explication calculée fait foi)
                </label>
              )}
            </div>
            {chosen && (
              <section aria-labelledby="copilot-parts" className="card">
                <h2 id="copilot-parts">{chosen.title}</h2>
                <p className="muted small">{chosen.description}</p>
                <ul className="small">
                  {chosen.parts.map((p) => (
                    <li key={p.title}><strong>{p.title}</strong> — source {p.route} ; permission exigée : {p.permissions.join(" + ")}</li>
                  ))}
                </ul>
              </section>
            )}
            {question === "" ? (
              <p className="empty-state">Choisissez une question du registre pour obtenir la réponse calculée.</p>
            ) : (
              <DataState loading={answer.isLoading} error={answer.error} empty={!answer.data} emptyText="Aucune réponse.">
                {answer.data && <AnswerView answer={answer.data} timezone={me.timezone} />}
              </DataState>
            )}
          </>
        )}
      </DataState>
    </section>
  );
}
