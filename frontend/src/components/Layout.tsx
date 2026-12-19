import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { isEnterpriseTheme, loadEnterpriseTheme, resolveEnterpriseTheme, saveEnterpriseTheme, type EnterpriseTheme } from "../lib/enterpriseTheme";
import { Link, NavLink, Outlet } from "react-router";

import { read } from "../api/client";
import { useAuth, useMe } from "../auth/AuthContext";
import { inventoryBeforeLogout, unsentCount, type LogoutInventory } from "../lib/offlineLogout";
import { can } from "../lib/permissions";
import { watchScrollable } from "../lib/scrollable";
import { canAdminister } from "../pages/AdminPages";
import { SecurityPage } from "../pages/SecurityPage";
import { useSites } from "../site/SiteContext";
import { Icon, type IconName } from "./Icon";
import { ConnectivityStatus } from "./Connectivity";
import { LogoutConfirmDialog } from "./LogoutConfirmDialog";
import { OfflineQueueStatus } from "./OfflineQueueStatus";

function normalizeModuleSearch(value: string): string {
  return value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim().toLocaleLowerCase("fr");
}

function moduleDomain(path: string): string {
  if (path.startsWith("/plateforme")) return "Plateforme SaaS";
  if (/^\/(tour-de-controle|vehicules|flotte-gps|mon-suivi|conducteurs|affectations|missions|pesees|mine)(\/|$)/.test(path)) return "Exploitation & flotte";
  if (/^\/(atelier|maintenance|carburant|iot|pneus|pieces)(\/|$)/.test(path)) return "Maintenance & équipements";
  if (/^\/(hse|juridique)(\/|$)/.test(path)) return "Sécurité & conformité";
  if (/^\/(cockpits|rapports|copilote|pilotage-ia|couts|indicateurs|qualite-donnees)(\/|$)/.test(path)) return "Performance & coûts";
  return "Gestion de l'entreprise";
}

const MODULE_DOMAINS = ["Exploitation & flotte", "Maintenance & équipements", "Sécurité & conformité", "Performance & coûts", "Gestion de l'entreprise", "Plateforme SaaS"];

export function Layout() {
  const me = useMe();
  const { logout } = useAuth();
  const { sites, siteId, setSiteId } = useSites();
  // Préférence mémorisée lue avant le premier rendu : pas de passage par le thème clair au chargement.
  const [theme, setTheme] = useState<EnterpriseTheme>(loadEnterpriseTheme);
  const [systemDark, setSystemDark] = useState(() => typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () => setSystemDark(media.matches);
    update();
    if (typeof media.addEventListener !== "function") return;
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  const resolvedTheme = resolveEnterpriseTheme(theme, systemDark);
  // Aussi sur <html> : fond hors du cadre et contrôles natifs (color-scheme) suivent le thème ; retiré à la sortie.
  useEffect(() => {
    document.documentElement.dataset.enterpriseTheme = resolvedTheme;
    return () => { delete document.documentElement.dataset.enterpriseTheme; };
  }, [resolvedTheme]);
  const [logoutFailed, setLogoutFailed] = useState(false);
  /** Inventaire à confirmer avant déconnexion (null : stockage illisible) ; undefined : pas de confirmation ouverte. */
  const [logoutCheck, setLogoutCheck] = useState<LogoutInventory | null | undefined>(undefined);
  const [menuOpen, setMenuOpen] = useState(false);
  const [moduleSearch, setModuleSearch] = useState("");
  const canReadFuel = can(me.grants, "fuel.stock.read", siteId);
  // P9-24 : sans lecture des sites, la liste ne se charge jamais (SiteContext) et le sélecteur ne propose que
  // « Tous mes sites » : sans effet (console plateforme, conducteur), il est masqué. Un site déjà choisi reste
  // affiché pour pouvoir revenir à « Tous mes sites ». Aucun droit n'est modifié.
  const siteSelectable = can(me.grants, "organization.site.read") || siteId !== null;
  const fuelAlerts = useQuery({
    queryKey: ["fuel-stock-alerts", siteId],
    enabled: canReadFuel,
    queryFn: () => read("/fuel/alerts", { query: { site_id: siteId, active_only: true, page: 1, page_size: 1 } }),
    refetchInterval: 60_000,
  });
  const links = [
    { to: "/plateforme/societes", text: "Sociétés clientes", show: can(me.grants, "organization.tenant.list") },
    { to: "/plateforme/nouvelle-societe", text: "Nouvelle société", show: can(me.grants, "organization.tenant.create") },
    { to: "/plateforme/plans", text: "Plans SaaS", show: can(me.grants, "billing.plan.list") },
    { to: "/plateforme/abonnements", text: "Abonnements", show: can(me.grants, "billing.subscription.manage") },
    { to: "/plateforme/facturation", text: "Facturation", show: can(me.grants, "billing.invoice.manage") },
    { to: "/plateforme/support", text: "Support société", show: can(me.grants, "organization.tenant.support") },
    { to: "/plateforme/etat", text: "État des services", show: can(me.grants, "organization.tenant.list") },
    { to: "/abonnement", text: "Abonnement", show: can(me.grants, "billing.subscription.read") },
    { to: "/demarrage", text: "Démarrage", show: can(me.grants, "organization.tenant.read") },
    { to: "/factures", text: "Factures", show: can(me.grants, "billing.invoice.read") },
    { to: "/tour-de-controle", text: "Tour de contrôle", show: can(me.grants, "supervision.signal.read") },
    { to: "/vehicules", text: "Véhicules", show: can(me.grants, "fleet.vehicle.read") },
    { to: "/vehicules/echeances", text: "Échéances documents", show: can(me.grants, "fleet.document.read") },
    { to: "/flotte-gps", text: "Flotte GPS", show: can(me.grants, "fleet.vehicle.read") },
    { to: "/flotte-gps/zones", text: "Zones GPS", show: can(me.grants, "fleet.geofence.read") },
    { to: "/flotte-gps/alertes", text: "Alertes GPS", show: can(me.grants, "fleet.gps_alert.read") },
    { to: "/mon-suivi", text: "Mon partage GPS", show: can(me.grants, "fleet.gps.share") },
    { to: "/conducteurs", text: "Conducteurs", show: can(me.grants, "workforce.driver.read") },
    { to: "/affectations", text: "Affectations", show: can(me.grants, "assignment.vehicle_assignment.read") },
    { to: "/missions", text: "Missions", show: can(me.grants, "dispatch.mission.read") },
    { to: "/atelier", text: "Atelier", show: can(me.grants, "maintenance.work_order.read") },
    { to: "/atelier/fiabilite", text: "Fiabilité parc", show: can(me.grants, "maintenance.reliability.read") },
    { to: "/maintenance", text: "Maintenance", show: can(me.grants, "maintenance.preventive.read") },
    {
      to: "/carburant",
      text: "Carburant",
      show:
        can(me.grants, "fuel.stock.read") ||
        can(me.grants, "fuel.stock.manage") ||
        can(me.grants, "fuel.issue.request") ||
        can(me.grants, "fuel.stocktake.record") ||
        can(me.grants, "fuel.stock.threshold") ||
        can(me.grants, "fuel.purchase.read") ||
        can(me.grants, "fuel.purchase.create"),
    },
    { to: "/iot", text: "Équipements IoT", show: can(me.grants, "iot.registry.read") },
    { to: "/pneus", text: "Pneus", show: can(me.grants, "maintenance.tyre.read") },
    { to: "/pieces", text: "Pièces", show: can(me.grants, "maintenance.parts.read", siteId) },
    {
      to: "/hse",
      text: "Sécurité (HSE)",
      show:
        can(me.grants, "hse.incident.read") ||
        can(me.grants, "hse.incident.report") ||
        can(me.grants, "hse.inspection.perform"),
    },
    { to: "/hse/inspections", text: "Inspections HSE", show: can(me.grants, "hse.inspection.read") || can(me.grants, "hse.inspection.perform") },
    { to: "/hse/checklists", text: "Checklists HSE", show: can(me.grants, "hse.checklist.manage") },
    { to: "/pesees", text: "Pesées", show: can(me.grants, "dispatch.weighing.read") },
    { to: "/mine", text: "Revue minière", show: can(me.grants, "dispatch.readiness.read") },
    { to: "/juridique", text: "Contrats & assurances", show: can(me.grants, "legal.contract.read", siteId) || can(me.grants, "legal.insurance.read", siteId) },
    { to: "/couts", text: "Coût complet", show: can(me.grants, "cost.vehicle.read") },
    { to: "/cockpits", text: "Cockpits", show: can(me.grants, "supervision.cockpit.read") },
    { to: "/rapports", text: "Rapports", show: can(me.grants, "supervision.report.read") },
    // P12-07 / P12-08 : menus masqués sans la permission (le serveur refuse de toute façon, 403).
    { to: "/copilote", text: "Copilote", show: can(me.grants, "supervision.copilot.ask") },
    { to: "/pilotage-ia", text: "Pilotage IA", show: can(me.grants, "supervision.ai.read") },
    { to: "/indicateurs", text: "Indicateurs", show: can(me.grants, "dispatch.indicators.read") },
    { to: "/qualite-donnees", text: "Qualité des données", show: can(me.grants, "supervision.quality.read") },
    { to: "/administration", text: "Administration", show: canAdminister(me.grants) },
  ];
  const visibleLinks = links.filter((l) => l.show && normalizeModuleSearch(l.text).includes(normalizeModuleSearch(moduleSearch)));
  // Associer l'icône au chemin, jamais à la position du lien : les permissions filtrent des entrées.
  const iconFor = (to: string): IconName => {
    if (to.startsWith("/plateforme") || to.startsWith("/administration")) return "settings";
    if (to.startsWith("/flotte-gps")) return "gps";
    if (to === "/tour-de-controle") return "bell";
    if (to === "/mon-suivi") return "phone";
    if (to.startsWith("/vehicules")) return "truck";
    if (to.startsWith("/conducteurs")) return "users";
    if (to.startsWith("/affectations")) return "assignment";
    if (to.startsWith("/missions")) return "mission";
    if (to.startsWith("/atelier") || to.startsWith("/maintenance") || to.startsWith("/pieces") || to.startsWith("/pneus")) return "tool";
    if (to.startsWith("/carburant")) return "fuel";
    if (to.startsWith("/hse")) return "shield";
    if (to.startsWith("/pesees") || to.startsWith("/mine")) return "scale";
    if (to === "/pilotage-ia") return "settings";
    if (to.startsWith("/copilote")) return "check";
    if (to.startsWith("/cockpits") || to.startsWith("/rapports") || to.startsWith("/indicateurs") || to.startsWith("/couts")) return "chart";
    if (to.startsWith("/iot")) return "wheel";
    if (to.startsWith("/juridique") || to.startsWith("/factures")) return "document";
    if (to.startsWith("/abonnement")) return "card";
    if (to.startsWith("/demarrage") || to === "/qualite-donnees") return "check";
    return "calendar";
  };
  return (
    <div className={`shell${menuOpen ? " menu-open" : ""}`} data-enterprise-theme={resolvedTheme}>
      <header className="topbar">
        <button type="button" className="menu-toggle" aria-label="Afficher le menu" aria-expanded={menuOpen} aria-controls="main-navigation" onClick={() => setMenuOpen(!menuOpen)}><Icon name="menu" /></button>
        <div className="workspace-brand">
          <span className="muted">{me.tenant_display_name}</span>
        </div>
        {siteSelectable && <label className="site-picker">
          Site
          <select value={siteId ?? ""} onChange={(e) => setSiteId(e.target.value || null)}>
            <option value="">Tous mes sites</option>
            {sites.map((s) => (
              <option key={s.site_id} value={s.site_id}>
                {s.code} — {s.name}
              </option>
            ))}
          </select>
        </label>}
        <ConnectivityStatus />
        <OfflineQueueStatus />
        <label className="theme-picker">Thème
          <select value={theme} onChange={(event) => {
            const value = isEnterpriseTheme(event.target.value) ? event.target.value : "light";
            setTheme(value);
            saveEnterpriseTheme(value);
          }}>
            <option value="light">Clair</option>
            <option value="dark">Sombre</option>
            <option value="system">Système</option>
          </select>
        </label>
        {canReadFuel && <Link className="notification-link" to="/carburant" aria-label={`${fuelAlerts.data?.total ?? 0} alerte(s) de stock carburant`}><Icon name="bell" />{(fuelAlerts.data?.total ?? 0) > 0 && <span>{fuelAlerts.data?.total}</span>}</Link>}
        <div className="user">
          <span className="user-avatar" aria-hidden="true">{me.display_name.slice(0, 1).toUpperCase()}</span>
          <span className="user-name">{me.display_name}<small>Mon espace</small></span>
          <Link to="/mon-compte/securite">Sécurité</Link>
          <Link to="/mon-compte/sessions">Mes sessions</Link>
          <button
            type="button"
            className="link"
            onClick={() => {
              setLogoutFailed(false);
              void (async () => {
                // La déconnexion volontaire efface les saisies, brouillons, profil terrain et kit de CE compte (lot 14) :
                // s'il reste des saisies non enregistrées, confirmation détaillée d'abord (P8-09, LogoutConfirmDialog).
                const inventory = await inventoryBeforeLogout(me).catch(() => null);
                if (inventory === null || unsentCount(inventory) > 0) {
                  setLogoutCheck(inventory);
                  return;
                }
                await logout();
              })().catch(() => setLogoutFailed(true));
            }}
          >
            Se déconnecter
          </button>
        </div>
      </header>
      {logoutCheck !== undefined && (
        <LogoutConfirmDialog
          owner={me}
          initial={logoutCheck}
          onCancel={() => setLogoutCheck(undefined)}
          onConfirm={async () => {
            try {
              await logout();
            } catch {
              setLogoutFailed(true);
            } finally {
              setLogoutCheck(undefined);
            }
          }}
        />
      )}
      {logoutFailed && (
        <p className="error" role="alert">
          Déconnexion non confirmée par le serveur (réseau indisponible ?). Votre session reste ouverte :
          réessayez avant de quitter ce poste.
        </p>
      )}
      {me.mfa_enrollment_required ? (
        // Enrôlement doux (C-03) : seule la configuration du second facteur est accessible.
        <main className="content">
          <SecurityPage />
        </main>
      ) : (
        <>
          <nav id="main-navigation" className="mainnav" aria-label="Navigation principale">
            <Link to="/" className="sidebar-brand"><img className="sidebar-logo" src="/assets/minefleet360-logo.webp" alt="" /><span><strong>MINEFLEET 360</strong><small>by DSIG Consulting</small></span></Link>
            <NavLink to="/" end onClick={() => { setMenuOpen(false); setModuleSearch(""); }}>
              <Icon name="dashboard" /> Tableau de bord
            </NavLink>
            <label className="muted small">Rechercher un module<input type="search" value={moduleSearch} onChange={(e) => setModuleSearch(e.target.value)} placeholder="GPS, maintenance…" /></label>
            {moduleSearch.trim() && visibleLinks.length === 0 && <p className="muted small" role="status">Aucun module autorisé ne correspond.</p>}
            {MODULE_DOMAINS.map((domain) => {
              const group = visibleLinks.filter((l) => moduleDomain(l.to) === domain);
              if (!group.length) return null;
              return <div key={domain} role="group" aria-label={domain}>
                <p className="nav-domain">{domain}</p>
                {group.map((l) => (
                // Lien exact si une sous-page a son propre lien (Flotte GPS / Alertes GPS, Atelier / Fiabilité).
                <NavLink key={l.to} to={l.to} end={links.some((o) => o.to.startsWith(`${l.to}/`))} onClick={() => { setMenuOpen(false); setModuleSearch(""); }}>
                  <Icon name={iconFor(l.to)} />{l.text}
                </NavLink>
              ))}
              </div>;
            })}
            <div className="sidebar-footer"><span className="connection-dot" /> Exploitation minière<small>{me.workspace_code}</small></div>
          </nav>
          <main className="content" ref={watchScrollable}>
            {me.is_demo && (
              <p className="demo-banner" role="note">
                Espace de démonstration : sociétés, personnes et opérations fictives ; les positions GPS peuvent être simulées.
              </p>
            )}
            <Outlet />
          </main>
        </>
      )}
    </div>
  );
}

