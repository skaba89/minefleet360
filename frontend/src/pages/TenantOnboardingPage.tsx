import { useQuery } from "@tanstack/react-query";

import { get, type Schemas } from "../api/client";
import { useMe } from "../auth/AuthContext";
import { AccessDenied, Badge, DataState } from "../components/common";
import { Icon } from "../components/Icon";
import { can } from "../lib/permissions";

type Checklist = Schemas["OnboardingChecklistOut"];
type Step = Checklist["steps"][number];

/** Parcours de démarrage de la société : étapes calculées depuis l'état réel (aucun état saisi). */
export function TenantOnboardingPage() {
  const me = useMe();
  const authorized = can(me.grants, "organization.tenant.read");
  const checklist = useQuery({
    queryKey: ["tenant-onboarding"],
    enabled: authorized,
    queryFn: () => get<Checklist>("/tenant/onboarding"),
    retry: false,
  });

  if (!authorized) {
    return <AccessDenied />;
  }
  return (
    <section>
      <div className="page-head">
        <h1>Démarrage</h1>
        <button type="button" disabled={checklist.isFetching} onClick={() => void checklist.refetch()}>
          {checklist.isFetching ? "Actualisation…" : "Actualiser la progression"}
        </button>
      </div>
      <p className="muted">
        Progression de la mise en service de votre société. Chaque étape se coche automatiquement dès que
        l'action correspondante est réellement constatée dans l'application — rien à déclarer.
      </p>
      <DataState loading={checklist.isLoading} error={checklist.error} empty={false} emptyText="">
        {checklist.data ? <Progress checklist={checklist.data} /> : null}
      </DataState>
    </section>
  );
}

function Progress({ checklist }: { checklist: Checklist }) {
  return (
    <div>
      <div className="dashboard-metrics">
        <div className="metric-card"><div><span>Étapes réalisées</span><strong>{checklist.done_count}</strong><small>Constatées par le serveur</small></div></div>
        <div className="metric-card"><div><span>Étapes restantes</span><strong>{Math.max(0, checklist.total - checklist.done_count)}</strong><small>Préparation de votre espace</small></div></div>
      </div>
      <p className="muted" aria-live="polite">
        {checklist.done_count}/{checklist.total} étapes réalisées ({checklist.progress_percent} %)
      </p>
      <div
        role="progressbar"
        aria-valuenow={checklist.progress_percent}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label="Progression du démarrage"
        className="progress">
        <div style={{ width: `${checklist.progress_percent}%` }} />
      </div>
      <ul className="step-list">
        {checklist.steps.map((step) => (
          <StepRow key={step.key} step={step} />
        ))}
      </ul>
    </div>
  );
}

function StepRow({ step }: { step: Step }) {
  return (
    <li className="card">
      <div className="row">
        <strong>{step.label}</strong>
        <Badge tone={step.done ? "ok" : "neutral"}>
          {step.done && <Icon name="check" />}
          {step.done ? "Réalisée" : "À faire"}
        </Badge>
      </div>
      <div className="muted">
        {step.hint} ({step.count}/{step.target})
      </div>
    </li>
  );
}
