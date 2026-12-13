import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { read } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, Badge, DataState, Pager } from "../components/common";
import { SitesOverview } from "../components/SitesOverview";
import {
  CATEGORY,
  dueText,
  NATURE,
  provenanceText,
  REMINDER,
  responsibleText,
  SEVERITY_FILTER,
  severityTone,
  signalLink,
  signalSeverity,
  signalState,
  signalTitle,
  SOURCE,
  STATE,
  type Signal,
  type SourceCoverage,
} from "../lib/controlTower";
import { can } from "../lib/permissions";
import { formatDateTime, zonedInputToUtc } from "../lib/time";
import { useSites } from "../site/SiteContext";

const PAGE_SIZE = 25;
const NO_FILTER = { fleet: "", category: "", nature: "", severity: "", state: "", from: "", to: "", mine: false, overdue: false, reminders: false };
type Filters = typeof NO_FILTER;
type Query = NonNullable<NonNullable<Parameters<typeof read<"/control-tower/signals">>[1]>["query"]>;

/** Début (ou lendemain) d'un jour saisi, au fuseau affiché : la date de fin est incluse. */
function dayBound(day: string, timeZone: string, offsetDays = 0): string | undefined {
  if (!day) return undefined;
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + offsetDays);
  return zonedInputToUtc(`${date.toISOString().slice(0, 10)}T00:00`, timeZone).toISOString();
}

function Select({ text, value, options, onChange }: { text: string; value: string; options: Record<string, string>; onChange: (value: string) => void }) {
  return (
    <label>
      {text}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Toutes</option>
        {Object.entries(options).map(([code, name]) => (
          <option key={code} value={code}>{name}</option>
        ))}
      </select>
    </label>
  );
}

/** Sources non lues : une absence de droit ou de mesure n'est jamais présentée comme « aucun signal ». */
function Coverage({ sources, siteCode }: { sources: SourceCoverage[]; siteCode: (id: string) => string }) {
  const gaps = sources.filter((s) => s.status !== "AVAILABLE");
  if (gaps.length === 0) return <p className="muted small">Toutes les sources sont consultées sur votre périmètre.</p>;
  const text = (s: SourceCoverage) =>
    s.status === "NOT_AUTHORIZED"
      ? "non consultée, votre rôle n'y a pas accès sur ce périmètre"
      : s.status === "NO_DATA"
        ? "indisponible, aucune mesure reçue : aucune détection possible"
        : `consultée seulement sur ${(s.covered_site_ids ?? []).map(siteCode).join(", ")}`;
  return (
    <div className="card" role="note" aria-label="Sources incomplètes">
      <p><strong>Vue incomplète.</strong> L'absence de signal pour ces sources ne signifie pas qu'il n'y en a aucun :</p>
      <ul>
        {gaps.map((s) => <li key={s.source}>{SOURCE[s.source]} : {text(s)}.</li>)}
      </ul>
    </div>
  );
}

function SignalCard({ signal, siteCode, timeZone, userId }: { signal: Signal; siteCode: string; timeZone: string; userId: string }) {
  const title = signalTitle(signal);
  return (
    <li className="signal-item">
      <div>
        <h2>{title}</h2>
        <p className="row">
          <Badge tone="neutral">{NATURE[signal.nature]}</Badge>
          <Badge tone={severityTone(signal)}>{signalSeverity(signal)}</Badge>
          {signal.overdue && signal.nature !== "DEADLINE" && <Badge tone="bad">En retard</Badge>}
          {signal.reminder && <Badge tone={signal.reminder === "ESCALATED" ? "bad" : "warn"}>{REMINDER[signal.reminder]}</Badge>}
          {signal.immobilizing && <Badge tone="warn">Immobilisant</Badge>}
        </p>
        <p className="muted small">{CATEGORY[signal.category]} — {SOURCE[signal.source]}{signal.reference ? ` — ${signal.reference}` : ""}</p>
      </div>
      <dl>
        <div><dt>Site</dt><dd>{siteCode}</dd></div>
        <div><dt>Engin</dt><dd>{signal.vehicle_fleet_number ?? "Non rattaché"}</dd></div>
        <div><dt>Horodatage (site)</dt><dd>{formatDateTime(signal.occurred_at, timeZone)}</dd></div>
        <div><dt>Échéance (site)</dt><dd>{dueText(signal, timeZone)}</dd></div>
        <div><dt>État</dt><dd>{STATE[signal.state]} <span className="muted small">({signalState(signal)})</span></dd></div>
        <div><dt>Responsable</dt><dd>{responsibleText(signal, userId)}</dd></div>
        <div><dt>Provenance</dt><dd>{provenanceText(signal)}</dd></div>
      </dl>
      <Link to={signal.link} aria-label={`${signalLink(signal)} — ${title}${signal.reference ? ` ${signal.reference}` : ""}`}>{signalLink(signal)}</Link>
    </li>
  );
}

export function ControlTowerPage() {
  const me = useMe();
  const { sites, siteId, timezoneOf } = useSites();
  const [params] = useSearchParams();
  const [filters, setFilters] = useState<Filters>(() => ({ ...NO_FILTER, mine: params.get("responsable") === "moi", reminders: params.get("rappels") === "moi" }));
  const [fleetDraft, setFleetDraft] = useState("");
  // La page ne vaut que pour la sélection affichée : changer de site ou de filtre ramène à la première.
  const selection = JSON.stringify([siteId, filters]);
  const [paging, setPaging] = useState({ selection, page: 1 });
  if (paging.selection !== selection) setPaging({ selection, page: 1 });
  const page = paging.selection === selection ? paging.page : 1;
  const allowed = can(me.grants, "supervision.signal.read", siteId);
  const timeZone = timezoneOf(siteId);
  const query: Query = {
    site_id: siteId,
    fleet_number: filters.fleet || undefined,
    category: (filters.category || undefined) as Query["category"],
    nature: (filters.nature || undefined) as Query["nature"],
    severity: (filters.severity || undefined) as Query["severity"],
    state: (filters.state || undefined) as Query["state"],
    responsible_user_id: filters.mine ? me.user_account_id : undefined,
    overdue_only: filters.overdue || undefined,
    reminders_only: filters.reminders || undefined,
    occurred_from: dayBound(filters.from, timeZone),
    occurred_to: dayBound(filters.to, timeZone, 1),
    page,
    page_size: PAGE_SIZE,
  };
  const badPeriod = filters.from !== "" && filters.to !== "" && filters.from > filters.to;
  const signals = useQuery({
    queryKey: ["control-tower", query],
    queryFn: () => read("/control-tower/signals", { query }),
    enabled: allowed && !badPeriod,
    refetchInterval: 60_000,
  });
  if (!allowed) return <AccessDenied />;

  const set = (change: Partial<Filters>) => setFilters({ ...filters, ...change });
  const siteCode = (id: string) => sites.find((s) => s.site_id === id)?.code ?? "Site non affiché";
  const data = signals.data;
  // Sources réellement interrogées avec les filtres de catégorie et de nature choisis.
  const consulted = (data?.sources ?? []).filter(
    (s) =>
      (s.status === "AVAILABLE" || s.status === "PARTIAL") &&
      (!filters.category || s.category === filters.category) &&
      (!filters.nature || s.nature === filters.nature),
  );
  return (
    <section>
      <div className="page-head">
        <div>
          <h1>Tour de contrôle</h1>
          <p className="muted">
            Signaux encore ouverts dans les modules auxquels vous avez accès. Lecture seule : la prise en compte,
            l'affectation et la clôture se font dans le module d'origine. Aucun signal n'est une alarme certifiée.
          </p>
        </div>
      </div>
      {siteId === null && sites.length > 1 && <SitesOverview />}
      <form
        className="filters"
        aria-label="Filtres"
        onSubmit={(e) => {
          e.preventDefault();
          set({ fleet: fleetDraft.trim() });
        }}
      >
        <label>
          Engin (n° de parc)
          <input type="search" maxLength={40} value={fleetDraft} onChange={(e) => setFleetDraft(e.target.value)} onBlur={() => set({ fleet: fleetDraft.trim() })} />
        </label>
        <Select text="Catégorie" value={filters.category} options={CATEGORY} onChange={(category) => set({ category })} />
        <Select text="Nature" value={filters.nature} options={NATURE} onChange={(nature) => set({ nature })} />
        <Select text="Criticité" value={filters.severity} options={SEVERITY_FILTER} onChange={(severity) => set({ severity })} />
        <label>
          État
          <select value={filters.state} onChange={(e) => set({ state: e.target.value })}>
            <option value="">Tous</option>
            {Object.entries(STATE).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </select>
        </label>
        <label>Du<input type="date" value={filters.from} onChange={(e) => set({ from: e.target.value })} /></label>
        <label>Au (inclus)<input type="date" value={filters.to} onChange={(e) => set({ to: e.target.value })} /></label>
        <label className="checkbox">
          <input type="checkbox" checked={filters.mine} onChange={(e) => set({ mine: e.target.checked })} />
          Dont je suis responsable
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={filters.overdue} onChange={(e) => set({ overdue: e.target.checked })} />
          En retard sur une échéance enregistrée
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={filters.reminders} onChange={(e) => set({ reminders: e.target.checked })} />
          Rappels qui me concernent
        </label>
        <button type="submit">Filtrer</button>
        <button type="button" onClick={() => { setFleetDraft(""); setFilters(NO_FILTER); }}>Effacer les filtres</button>
      </form>
      {badPeriod ? (
        <p className="error" role="alert">La date de fin précède la date de début.</p>
      ) : (
        <DataState loading={signals.isLoading} error={signals.error} empty={false}>
          {data && (
            <>
              <p className="muted small">Données lues le {formatDateTime(data.generated_at, timeZone)}.</p>
              <Coverage sources={data.sources} siteCode={siteCode} />
              {data.total === 0 ? (
                <p className="muted" role="status">
                  {consulted.length === 0
                    ? "Aucune source consultable avec cette sélection : la présence ou l'absence de signaux est indisponible."
                    : `Aucun signal ouvert avec cette sélection dans les sources consultées (${consulted.map((s) => SOURCE[s.source]).join(", ")}).`}
                </p>
              ) : (
                <>
                  <ul className="signal-list" aria-label="Signaux ouverts">
                    {data.items.map((s) => (
                      <SignalCard key={`${s.source}-${s.signal_id}`} signal={s} siteCode={siteCode(s.site_id)} timeZone={timezoneOf(s.site_id)} userId={me.user_account_id} />
                    ))}
                  </ul>
                  <Pager page={page} pageSize={PAGE_SIZE} total={data.total} onPage={(next) => setPaging({ selection, page: next })} />
                </>
              )}
            </>
          )}
        </DataState>
      )}
    </section>
  );
}
