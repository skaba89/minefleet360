import { Navigate, Route, Routes } from "react-router";

import { useAuth } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { OfflineNotice } from "./components/Connectivity";
import { AdminIndex, AdminLayout, AuditAdminPage, SitesAdminPage, UsersAdminPage } from "./pages/AdminPages";
import { AiCenterPage } from "./pages/AiCenterPage";
import { AssignmentsPage } from "./pages/AssignmentsPage";
import { CockpitsPage } from "./pages/CockpitsPage";
import { ControlTowerPage } from "./pages/ControlTowerPage";
import { CopilotPage } from "./pages/CopilotPage";
import { DataQualityPage } from "./pages/DataQualityPage";
import { SiteObjectivesPage } from "./pages/SiteObjectivesPage";
import { ReportsPage } from "./pages/ReportsPage";
import { MissionDetailPage } from "./pages/MissionDetailPage";
import { MissionsPage } from "./pages/MissionsPage";
import { ReliabilityPage } from "./pages/ReliabilityPage";
import { ReferentialsPage } from "./pages/ReferentialsPage";
import { SubcontractorsPage } from "./pages/SubcontractorsPage";
import { DriverDetailPage } from "./pages/DriverDetailPage";
import { DriversPage } from "./pages/DriversPage";
import { GpsAlertsPage } from "./pages/GpsAlertsPage";
import { GeofencesPage } from "./pages/GpsHistory";
import { HomePage } from "./pages/HomePage";
import { PlatformCreateTenantPage, PlatformHealthPage, PlatformTenantsPage } from "./pages/PlatformPages";
import { PlatformInvoicesPage } from "./pages/PlatformInvoicesPage";
import { PlatformTenantSupportPage } from "./pages/PlatformTenantSupportPage";
import { PlatformPlansPage } from "./pages/PlatformPlansPage";
import { PlatformSubscriptionsPage } from "./pages/PlatformSubscriptionsPage";
import { TenantInvoicesPage } from "./pages/TenantInvoicesPage";
import { TenantOnboardingPage } from "./pages/TenantOnboardingPage";
import { TenantSubscriptionPage } from "./pages/TenantSubscriptionPage";
import { ChecklistTemplatesPage, HseInspectionPage, HseInspectionsPage } from "./pages/HseInspectionsPages";
import { MyEntriesPage, OfflineFieldPage } from "./pages/HseOffline";
import { HseIncidentPage, HsePage } from "./pages/HsePages";
import { IoTRegistryPage } from "./pages/IoTRegistryPage";
import { LoginPage } from "./pages/LoginPage";
import { MiningReadinessPage } from "./pages/MiningReadinessPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { LegalRegistriesPage } from "./pages/LegalRegistriesPage";
import { LiveFleetPage } from "./pages/LiveFleetPage";
import { PhoneTrackingPage } from "./pages/PhoneTrackingPage";
import { PreventivePage } from "./pages/PreventivePage";
import { ActivationPage, ResetConfirmPage, ResetRequestPage } from "./pages/PasswordPages";
import { SecurityPage } from "./pages/SecurityPage";
import { SessionsPage } from "./pages/SessionsPage";
import { VehicleDetailPage } from "./pages/VehicleDetailPage";
import { DueDocumentsPage, RequiredDocumentsPage } from "./pages/VehicleRecords";
import { VehiclesPage } from "./pages/VehiclesPage";
import { IndicatorsPage, WeighingsPage } from "./pages/WeighingPages";
import { WorkOrderPage, WorkshopPage } from "./pages/WorkshopPages";
import { FuelPage } from "./pages/FuelPage";
import { CostsPage } from "./pages/CostsPage";
import { PartsPage } from "./pages/PartsPage";
import { TyrePage, TyresPage } from "./pages/TyresPages";
import { SiteProvider } from "./site/SiteContext";

function Protected() {
  const { status } = useAuth();
  if (status === "loading") return <p className="muted center" role="status">Chargement…</p>;
  if (status === "anonymous") return <Navigate to="/connexion" replace />;
  if (status === "offline") return <OfflineFieldPage />;
  return (
    <SiteProvider>
      <Layout />
    </SiteProvider>
  );
}

export function App() {
  return (
    <>
      <OfflineNotice />
      <Routes>
        <Route path="/connexion" element={<LoginPage />} />
        <Route path="/activation" element={<ActivationPage />} />
        <Route path="/reinitialisation" element={<ResetConfirmPage />} />
        <Route path="/mot-de-passe-oublie" element={<ResetRequestPage />} />
        <Route element={<Protected />}>
          <Route index element={<HomePage />} />
          <Route path="plateforme/societes" element={<PlatformTenantsPage />} />
          <Route path="plateforme/plans" element={<PlatformPlansPage />} />
          <Route path="plateforme/abonnements" element={<PlatformSubscriptionsPage />} />
          <Route path="plateforme/facturation" element={<PlatformInvoicesPage />} />
          <Route path="plateforme/support" element={<PlatformTenantSupportPage />} />
          <Route path="abonnement" element={<TenantSubscriptionPage />} />
          <Route path="factures" element={<TenantInvoicesPage />} />
          <Route path="demarrage" element={<TenantOnboardingPage />} />
          <Route path="plateforme/nouvelle-societe" element={<PlatformCreateTenantPage />} />
          <Route path="plateforme/etat" element={<PlatformHealthPage />} />
          <Route path="tour-de-controle" element={<ControlTowerPage />} />
          <Route path="cockpits" element={<CockpitsPage />} />
          <Route path="rapports" element={<ReportsPage />} />
          <Route path="copilote" element={<CopilotPage />} />
          <Route path="pilotage-ia" element={<AiCenterPage />} />
          <Route path="vehicules" element={<VehiclesPage />} />
          <Route path="flotte-gps" element={<LiveFleetPage />} />
          <Route path="flotte-gps/zones" element={<GeofencesPage />} />
          <Route path="flotte-gps/alertes" element={<GpsAlertsPage />} />
          <Route path="mon-suivi" element={<PhoneTrackingPage />} />
          <Route path="vehicules/echeances" element={<DueDocumentsPage />} />
          <Route path="vehicules/:vehicleId" element={<VehicleDetailPage />} />
          <Route path="conducteurs" element={<DriversPage />} />
          <Route path="conducteurs/:driverId" element={<DriverDetailPage />} />
          <Route path="affectations" element={<AssignmentsPage />} />
          <Route path="missions" element={<MissionsPage />} />
          <Route path="missions/:missionId" element={<MissionDetailPage />} />
          <Route path="atelier" element={<WorkshopPage />} />
          <Route path="maintenance" element={<PreventivePage />} />
          <Route path="carburant" element={<FuelPage />} />
          <Route path="pieces" element={<PartsPage />} />
          <Route path="juridique" element={<LegalRegistriesPage />} />
          <Route path="atelier/fiabilite" element={<ReliabilityPage />} />
          <Route path="atelier/:workOrderId" element={<WorkOrderPage />} />
          <Route path="hse" element={<HsePage />} />
          <Route path="hse/inspections" element={<HseInspectionsPage />} />
          <Route path="hse/inspections/:inspectionId" element={<HseInspectionPage />} />
          <Route path="hse/checklists" element={<ChecklistTemplatesPage />} />
          <Route path="hse/:incidentId" element={<HseIncidentPage />} />
          <Route path="iot" element={<IoTRegistryPage />} />
          <Route path="pneus" element={<TyresPage />} />
          <Route path="pneus/:tyreId" element={<TyrePage />} />
          <Route path="couts" element={<CostsPage />} />
          <Route path="pesees" element={<WeighingsPage />} />
          <Route path="mine" element={<MiningReadinessPage />} />
          <Route path="indicateurs" element={<IndicatorsPage />} />
          <Route path="qualite-donnees" element={<DataQualityPage />} />
          <Route path="objectifs-sites" element={<SiteObjectivesPage />} />
          <Route path="mes-saisies" element={<MyEntriesPage />} />
          <Route path="mon-compte/securite" element={<SecurityPage />} />
          <Route path="mon-compte/sessions" element={<SessionsPage />} />
          <Route path="administration" element={<AdminLayout />}>
            <Route index element={<AdminIndex />} />
            <Route path="sites" element={<SitesAdminPage />} />
            <Route path="utilisateurs" element={<UsersAdminPage />} />
            <Route path="journal" element={<AuditAdminPage />} />
            <Route path="lieux-matieres" element={<ReferentialsPage />} />
            <Route path="documents-exiges" element={<RequiredDocumentsPage />} />
            <Route path="sous-traitants" element={<SubcontractorsPage />} />
          </Route>
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </>
  );
}

