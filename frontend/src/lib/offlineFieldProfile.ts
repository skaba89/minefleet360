/**
 * Profil terrain minimal mémorisé pour ouvrir l'application sans réseau (déclaration HSE uniquement).
 *
 * Contenu volontairement réduit : identifiants du compte et de l'espace, nom affiché, fuseau et sites sur
 * lesquels le compte peut déclarer. Jamais de jeton, d'e-mail ni de donnée métier. Il ne donne aucun accès
 * serveur : toute synchronisation exige une session rétablie pour le même compte.
 */
const KEY = "minefleet-field-profile-v1";
/**
 * P13-13 : sur une tablette partagée, le profil (avec le nom affiché) ne survit pas indéfiniment à une session expirée.
 * Même durée que le kit d'inspection ; chaque session en ligne le réenregistre et relance le délai.
 */
export const FIELD_PROFILE_MAX_AGE_MS = 7 * 24 * 3600 * 1000;

export interface FieldSite {
  site_id: string;
  code: string;
  name: string;
  timezone: string | null;
}

export interface FieldProfile {
  workspace_code: string;
  user_account_id: string;
  display_name: string;
  timezone: string;
  sites: FieldSite[];
}

function storage(): Storage | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

function isText(value: unknown): value is string {
  return typeof value === "string" && value.length > 0 && value.length <= 200;
}

function valid(value: unknown): value is FieldProfile {
  if (!value || typeof value !== "object") return false;
  const p = value as Record<string, unknown>;
  return (
    isText(p.workspace_code) &&
    isText(p.user_account_id) &&
    isText(p.display_name) &&
    isText(p.timezone) &&
    Array.isArray(p.sites) &&
    p.sites.length <= 200 &&
    p.sites.every((s) => {
      if (!s || typeof s !== "object" || Array.isArray(s)) return false;
      const site = s as Record<string, unknown>;
      return isText(site.site_id) && isText(site.code) && isText(site.name) && (site.timezone === null || isText(site.timezone));
    })
  );
}

export function saveFieldProfile(profile: FieldProfile, now: number = Date.now()): void {
  try {
    const store = storage();
    if (!store) return;
    if (profile.sites.length === 0) store.removeItem(KEY);
    else if (valid(profile)) {
      // Explicit allowlist: runtime objects may carry additional fields.
      const { workspace_code, user_account_id, display_name, timezone, sites } = profile;
      store.setItem(KEY, JSON.stringify({
        workspace_code, user_account_id, display_name, timezone,
        sites: sites.map(({ site_id, code, name, timezone }) => ({ site_id, code, name, timezone })),
        saved_at: new Date(now).toISOString(),
      }));
    } else store.removeItem(KEY);
  } catch {
    // Stockage plein ou interdit : le mode hors ligne ne sera simplement pas proposé.
  }
}

export function loadFieldProfile(now: number = Date.now()): FieldProfile | null {
  try {
    const raw = storage()?.getItem(KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    if (!valid(parsed) || parsed.sites.length === 0) return null;
    const stamp = (parsed as { saved_at?: unknown }).saved_at;
    // Profil antérieur à P13-13 (sans date) : daté de cette lecture, il expire donc au plus tard dans 7 jours.
    const savedAt = typeof stamp === "string" && Number.isFinite(Date.parse(stamp)) ? Date.parse(stamp) : now;
    const age = now - savedAt;
    if (age < 0 || age > FIELD_PROFILE_MAX_AGE_MS) {
      try { storage()?.removeItem(KEY); } catch { /* absent ou illisible : rien n'est rendu */ }
      return null;
    }
    const { workspace_code, user_account_id, display_name, timezone, sites } = parsed;
    const minimal = { workspace_code, user_account_id, display_name, timezone, sites: sites.map(({ site_id, code, name, timezone }) => ({ site_id, code, name, timezone })) };
    // Scrub legacy extra fields without allowing a failed write to expose them.
    try { storage()?.setItem(KEY, JSON.stringify({ ...minimal, saved_at: new Date(savedAt).toISOString() })); } catch { /* read remains safe */ }
    return minimal;
  } catch {
    return null;
  }
}

/** Vrai seulement si l'élément stocké est lisible et désigne un autre compte que `owner`. */
function belongsToAnotherAccount(raw: string | null, owner: { workspace_code: string; user_account_id: string }): boolean {
  if (!raw) return false;
  try {
    const stored: unknown = JSON.parse(raw);
    if (!stored || typeof stored !== "object") return false;
    const { workspace_code: workspace, user_account_id: user } = stored as Record<string, unknown>;
    return typeof user === "string" && user.length > 0 && (user !== owner.user_account_id || workspace !== owner.workspace_code);
  } catch {
    return false;
  }
}

/**
 * Sans argument : effacement inconditionnel. Avec un compte : effacé seulement s'il appartient à ce compte (ou s'il
 * est illisible) ; celui d'un autre compte de la tablette reste en place.
 */
export function clearFieldProfile(owner?: { workspace_code: string; user_account_id: string }): void {
  try {
    const store = storage();
    if (owner && belongsToAnotherAccount(store?.getItem(KEY) ?? null, owner)) return;
    store?.removeItem(KEY);
  } catch {
    // Rien à faire : l'absence de stockage vaut absence de profil.
  }
}
