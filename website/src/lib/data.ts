import { z } from 'astro/zod';
import modulesJson from '../content/modules.json';
import sectorsJson from '../content/sectors.json';
import offersJson from '../content/offers.json';
import equipmentJson from '../content/equipment.json';
import articlesJson from '../content/articles.json';
import faqJson from '../content/faq.json';
import siteJson from '../content/site.json';

export const langs = ['fr', 'en'] as const;
export type Lang = (typeof langs)[number];

const str = z.string().min(1);
// Chaque texte est une paire [français, anglais] ; une traduction manquante casse le build.
const text = z.union([
  z.tuple([str, str]),
  z.object({ fr: str, en: str }).transform((v): [string, string] => [v.fr, v.en]),
]);
export type Text = z.output<typeof text>;
export const t = (value: Text, lang: Lang) => value[lang === 'fr' ? 0 : 1];

const moduleSchema = z
  .object({
    id: str, slug: text, name: text,
    status: z.enum(['available', 'pilot', 'qualification', 'planned']),
    evidence: z.array(str),
    summary: text, problem: text, features: z.array(text).min(1), limits: text,
  })
  .refine((m) => m.status !== 'available' || m.evidence.length > 0, 'Un module disponible exige une preuve');

export const modules = z.array(moduleSchema).parse(modulesJson);
export type Module = (typeof modules)[number];

export const moduleById = (id: string): Module => {
  const found = modules.find((m) => m.id === id);
  if (!found) throw new Error(`Module inconnu : ${id}`);
  return found;
};
export const sectors = z.array(z.object({ id: str, slug: text, name: text, text, modules: z.array(str) })).parse(sectorsJson);
export const offers = z.array(z.object({ name: str, for: text, modules: z.array(str) })).parse(offersJson);
export const equipment = z
  .array(z.object({ name: text, level: z.enum(['verified', 'progress', 'considered']), note: text }))
  .parse(equipmentJson);
export const articles = z.array(z.object({ slug: text, title: text, body: z.array(text) })).parse(articlesJson);
export const faq = z.array(z.object({ q: text, a: text })).parse(faqJson);
export const site = siteJson;

for (const item of [...sectors, ...offers]) item.modules.forEach(moduleById);

export const statusLabel: Record<Module['status'], Text> = {
  available: ['Disponible', 'Available'],
  pilot: ['En pilote', 'In pilot'],
  qualification: ['En qualification', 'In qualification'],
  planned: ['Bientôt disponible', 'Coming later'],
};
export const levelLabel: Record<'verified' | 'progress' | 'considered', Text> = {
  verified: ['Compatibilité vérifiée', 'Verified compatibility'],
  progress: ['Intégration en cours', 'Integration in progress'],
  considered: ['Compatibilité envisagée', 'Compatibility considered'],
};

export const indexable = import.meta.env.PUBLIC_SITE_INDEXABLE === 'true';
export const leadsEnabled = import.meta.env.PUBLIC_LEADS_ENABLED === 'true';

type Base = { path: Text; title: Text; description: Text };
export type Page = Base &
  (
    | { kind: 'home' | 'platform' | 'solutions' | 'sectors' | 'offers' | 'equipment' | 'resources' | 'faq' | 'company' | 'security' | 'contact' | 'thanks' | 'privacy' | 'legal' | 'terms' }
    | { kind: 'module'; module: Module }
    | { kind: 'sector'; sector: (typeof sectors)[number] }
    | { kind: 'article'; article: (typeof articles)[number] }
  );

export const pages: Page[] = [
  { kind: 'home', path: ['', ''], title: ['Logiciel de gestion de flotte minière', 'Mining fleet management software'], description: ['Flotte, missions, pesées, carburant, maintenance et HSE dans une même plateforme, conçue pour les sites miniers de Guinée et d\'Afrique.', 'Fleet, missions, weighing, fuel, maintenance and HSE in one platform, designed for mine sites in Guinea and Africa.'] },
  { kind: 'platform', path: ['plateforme', 'platform'], title: ['Plateforme', 'Platform'], description: ['Fonctionnement, multi-sites, mode hors connexion et intégrations de MineFleet360.', 'How MineFleet360 works: multi-site, offline mode and integrations.'] },
  { kind: 'solutions', path: ['solutions', 'solutions'], title: ['Solutions', 'Solutions'], description: ['Tous les modules MineFleet360 et leur état réel de disponibilité.', 'All MineFleet360 modules and their actual availability.'] },
  ...modules.map((m): Page => ({ kind: 'module', module: m, path: [`solutions/${m.slug[0]}`, `solutions/${m.slug[1]}`], title: m.name, description: m.summary })),
  { kind: 'sectors', path: ['secteurs', 'industries'], title: ['Secteurs', 'Industries'], description: ['Mines, carrières, transport, logistique, BTP et flottes d\'entreprises.', 'Mines, quarries, transport, logistics, construction and corporate fleets.'] },
  ...sectors.map((s): Page => ({ kind: 'sector', sector: s, path: [`secteurs/${s.slug[0]}`, `industries/${s.slug[1]}`], title: s.name, description: s.text })),
  { kind: 'offers', path: ['offres', 'plans'], title: ['Offres', 'Plans'], description: ['Les offres modulaires MineFleet360, sur devis.', 'MineFleet360 modular plans, by quotation.'] },
  { kind: 'equipment', path: ['equipements', 'equipment'], title: ['Équipements compatibles', 'Compatible equipment'], description: ['État vérifié de la compatibilité matérielle.', 'Verified status of hardware compatibility.'] },
  { kind: 'resources', path: ['ressources', 'resources'], title: ['Ressources', 'Resources'], description: ['Guides métier pour l\'exploitation de flottes minières.', 'Practical guides for running mining fleets.'] },
  ...articles.map((a): Page => ({ kind: 'article', article: a, path: [`ressources/${a.slug[0]}`, `resources/${a.slug[1]}`], title: a.title, description: a.body[0]! })),
  { kind: 'faq', path: ['questions-frequentes', 'faq'], title: ['Questions fréquentes', 'Frequently asked questions'], description: ['Réponses directes sur MineFleet360.', 'Straight answers about MineFleet360.'] },
  { kind: 'company', path: ['entreprise', 'company'], title: ['Entreprise', 'Company'], description: ['DSIG Consulting, éditeur de MineFleet360.', 'DSIG Consulting, publisher of MineFleet360.'] },
  { kind: 'security', path: ['securite', 'security'], title: ['Confiance et sécurité', 'Trust and security'], description: ['Séparation des données, contrôle des accès, sauvegardes et limites connues.', 'Data separation, access control, backups and known limits.'] },
  { kind: 'contact', path: ['contact', 'contact'], title: ['Demander une démonstration', 'Request a demo'], description: ['Présentez votre flotte et vos besoins.', 'Tell us about your fleet and needs.'] },
  { kind: 'thanks', path: ['merci', 'thank-you'], title: ['Demande reçue', 'Request received'], description: ['Votre demande est enregistrée.', 'Your request has been recorded.'] },
  { kind: 'privacy', path: ['confidentialite', 'privacy'], title: ['Confidentialité', 'Privacy'], description: ['Données traitées par ce site.', 'Data processed by this site.'] },
  { kind: 'legal', path: ['mentions-legales', 'legal-notice'], title: ['Mentions légales', 'Legal notice'], description: ['Éditeur du site.', 'Site publisher.'] },
  { kind: 'terms', path: ['conditions', 'terms'], title: ['Conditions d\'utilisation', 'Terms of use'], description: ['Conditions d\'utilisation du site.', 'Terms for using this site.'] },
];

export const isListed = (p: Page) => p.kind !== 'thanks';
export const href = (p: Page, lang: Lang) => {
  const path = t(p.path, lang);
  return `${lang === 'fr' ? '/' : '/en/'}${path ? `${path}/` : ''}`;
};
export const link = (kind: Page['kind'], lang: Lang) => href(pages.find((p) => p.kind === kind)!, lang);
export const moduleLink = (id: string, lang: Lang) => href(pages.find((p) => p.kind === 'module' && p.module.id === id)!, lang);
