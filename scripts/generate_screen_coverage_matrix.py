"""Matrice de preuve écrans × rôles × formats (FINAL99 P13-12), tirée des tests réellement exécutés en CI.

Sources (lues, jamais modifiées) :
  - frontend/src/App.tsx (routes, via scripts/generate_role_route_matrix.py) ;
  - .github/workflows/*.yml (quelles specs la CI lance vraiment) ;
  - frontend/e2e/ui-gallery.spec.ts (galerie : 5 formats, thème clair, sous-ensemble sombre) ;
  - frontend/e2e/responsive.spec.ts (360 et 768 px, axe, cibles tactiles) ;
  - frontend/e2e-demo/direct-url-access.spec.ts (accès direct par URL, 13 rôles) ;
  - les autres specs e2e/ et e2e-demo/ exécutées en CI (parcours fonctionnels : routes visitées, rôles connectés).

Usage : `python scripts/generate_screen_coverage_matrix.py` écrit docs/qa/MATRICE_ECRANS_ROLES_FORMATS.md ;
`--check` échoue si le document est périmé. Une spec absente des workflows ne compte pas : non exécuté n'est pas prouvé.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_role_route_matrix as rr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "frontend"
TARGET = ROOT / "docs" / "qa" / "MATRICE_ECRANS_ROLES_FORMATS.md"
WORKFLOWS = "\n".join(
    p.read_text(encoding="utf-8") for p in sorted((ROOT / ".github" / "workflows").glob("*.yml"))
)

GALLERY_FORMATS = "390, 768, 1024, 1440, 1920"
# Fiches ouvertes par la galerie depuis leur liste (le slug dit laquelle).
GALLERY_DETAILS = {
    "fiche-vehicule": "/vehicules/:vehicleId",
    "etat-erreur-fiche": "/vehicules/:vehicleId",
    "fiche-conducteur": "/conducteurs/:driverId",
    "fiche-mission": "/missions/:missionId",
    "fiche-ordre-travail": "/atelier/:workOrderId",
    "fiche-incident-hse": "/hse/:incidentId",
    "fiche-inspection-hse": "/hse/inspections/:inspectionId",
    "fiche-pneu": "/pneus/:tyreId",
}
ABBR = {
    "PLATFORM_ADMIN": "PLAT",
    "TENANT_ADMIN": "ADM",
    "DIRECTION": "DIR",
    "OPS_MANAGER": "OPS",
    "DISPATCHER": "DSP",
    "HR": "RH",
    "DRIVER": "CHF",
    "WORKSHOP_CHIEF": "ATL",
    "MECHANIC": "MEC",
    "STOREKEEPER": "MAG",
    "FUEL_MANAGER": "CAR",
    "HSE": "HSE",
    "FINANCE": "FIN",
    "AUDITOR": "AUD",
    "PUBLIC": "anonyme",
}


def full_routes() -> list[str]:
    """Chemins complets : les routes enfants de « administration » reçoivent leur préfixe."""
    paths, parent = ["/"], ""  # route index (tableau de bord), sans attribut path
    for path, component in rr.parse_ui_routes():
        if path == "*":
            continue
        if component == "AdminLayout":
            parent = "/administration"
            paths.append(parent)
            continue
        if (
            parent
            and "/" not in path
            and path
            in {"sites", "utilisateurs", "journal", "lieux-matieres", "documents-exiges", "sous-traitants"}
        ):
            paths.append(f"{parent}/{path}")
            continue
        paths.append(path if path.startswith("/") else f"/{path}")
    return paths


def runs_in_ci(spec: Path) -> bool:
    rel = spec.relative_to(FRONT).as_posix()
    if rel.startswith("e2e-field/"):
        return "playwright.field.config.ts" in WORKFLOWS
    if rel.startswith("e2e-demo/"):
        return "playwright.demo.config.ts" in WORKFLOWS
    if rel == "e2e/ui-gallery.spec.ts":
        return "playwright.gallery.config.ts" in WORKFLOWS
    return rel in WORKFLOWS


def matcher(routes: list[str]):
    """Associe un chemin visité (« /vehicules/abc ») au motif de route le plus précis."""
    compiled = sorted(
        ((r, re.compile("^" + re.sub(r":[A-Za-z]+", "[^/]+", r) + "/?$")) for r in routes),
        key=lambda x: (-x[0].count("/"), ":" in x[0]),
    )

    def match(path: str) -> str | None:
        path = path.split("?")[0].split("#")[0] or "/"
        for route, rx in compiled:
            if rx.match(path):
                return route
        return None

    return match


def gallery() -> tuple[dict[str, set[str]], set[str]]:
    text = (FRONT / "e2e" / "ui-gallery.spec.ts").read_text(encoding="utf-8")
    light: dict[str, set[str]] = {}
    slug_route: dict[str, tuple[str, str]] = {}
    for m in re.finditer(r'role: "([A-Z_]+)"[^{}]*?slug: "([^"]+)", route: "([^"]+)"', text):
        role, slug, route = m.groups()
        route = GALLERY_DETAILS.get(slug, route)
        slug_route[slug] = (role, route)
        light.setdefault(route, set()).add(role)
    dark_block = re.search(r"const DARK_SLUGS = new Set\(\[(.*?)\]\)", text, re.S)
    dark = (
        {slug_route[s][1] for s in re.findall(r'"([^"]+)"', dark_block.group(1)) if s in slug_route}
        if dark_block
        else set()
    )
    extra = re.search(r"const DARK_PAGES[^=]*=\s*\[(.*?)\n\];", text, re.S)
    if extra:
        for m in re.finditer(r'slug: "([^"]+)", route: "([^"]+)"', extra.group(1)):
            dark.add(GALLERY_DETAILS.get(m.group(1), m.group(2)))
    return light, dark


def responsive(match) -> dict[str, set[str]]:
    text = (FRONT / "e2e" / "responsive.spec.ts").read_text(encoding="utf-8")
    block = re.search(r"const ROUTES: Record<string, string\[\]> = \{(.*?)\n\};", text, re.S).group(1)
    out: dict[str, set[str]] = {}
    for role, body in re.findall(r"\"?([A-Z_]+)(?::[a-z]+)?\"?: \[(.*?)\]", block, re.S):
        for path in re.findall(r'"([^"]+)"', body):
            route = match(path)
            if route:
                out.setdefault(route, set()).add(role)
    details = re.search(
        r"const DETAILS: Record<string, \[string, string\]\[\]> = \{(.*?)\n\};", text, re.S
    ).group(1)
    for role, body in re.findall(r"\"?([A-Z_]+)(?::[a-z]+)?\"?: \[\[(.*?)\]\]", details, re.S):
        for prefix in re.findall(r'"(/[^"]+/)"', body):
            route = match(prefix + "x")
            if route:
                out.setdefault(route, set()).add(role)
    return out


def direct_access(match) -> tuple[dict[str, set[str]], list[str]]:
    text = (FRONT / "e2e-demo" / "direct-url-access.spec.ts").read_text(encoding="utf-8")
    routes = re.findall(
        r'^\s+"(/[^"]*)",$', re.search(r"const routes = \[(.*?)\] as const", text, re.S).group(1), re.M
    )
    roles = re.findall(
        r'\["([A-Z_]+)", ', re.search(r"const roles[^=]*=\s*\[(.*?)\n\];", text, re.S).group(1)
    )
    out: dict[str, set[str]] = {}
    for path in routes:
        route = match(path)
        if route:
            out.setdefault(route, set()).update(roles)
    plat = re.search(r"for \(const route of \[(.*?)\]\)", text, re.S)
    for path in re.findall(r'"(/[^"]*)"', plat.group(1)) if plat else []:
        route = match(path)
        if route:
            out.setdefault(route, set()).add("PLATFORM_ADMIN")
    return out, roles


def journeys(match) -> tuple[dict[str, dict[str, set[str]]], list[str]]:
    """Par route : spec → rôles connectés dans la spec (approximation lexicale, voir Limites)."""
    out: dict[str, dict[str, set[str]]] = {}
    skipped: list[str] = []
    excluded = {
        "ui-gallery.spec.ts",
        "responsive.spec.ts",
        "direct-url-access.spec.ts",
        "demo-gallery.spec.ts",
    }
    specs = [s for d in ("e2e", "e2e-field", "e2e-demo") for s in sorted((FRONT / d).glob("*.spec.ts"))]
    for spec in specs:
        if spec.name in excluded:
            continue
        if not runs_in_ci(spec):
            skipped.append(spec.relative_to(FRONT).as_posix())
            continue
        text = spec.read_text(encoding="utf-8")
        roles = set(re.findall(r'(?:account|demo)\(\s*"([A-Z_]+)"', text))
        roles |= set(
            re.findall(r"for \(const role of \[([^\]]*)\]", text)
            and re.findall(r'"([A-Z_]+)"', " ".join(re.findall(r"for \(const role of \[([^\]]*)\]", text)))
        )
        if "platformAccount(" in text:
            roles.add("PLATFORM_ADMIN")
        paths = re.findall(r'goto\(\s*[`"](/[^`"$]*)', text)
        paths += [p + "x" for p in re.findall(r"goto\(\s*`(/[^`$]*/)\$\{", text)]
        name = spec.relative_to(FRONT).as_posix()
        for path in paths:
            route = match(path)
            # La page de connexion est le point de départ de presque tous les parcours : seule la galerie la compte.
            if route and route != "/connexion":
                out.setdefault(route, {}).setdefault(name, set()).update(roles)
    return out, skipped


def label(spec: str) -> str:
    name = Path(spec).name.removesuffix(".spec.ts")
    return f"terrain/{name}" if spec.startswith("e2e-field/") else name


def fmt_roles(roles: set[str]) -> str:
    order = list(ABBR)
    return " ".join(ABBR.get(r, r) for r in sorted(roles, key=lambda r: order.index(r) if r in order else 99))


def render() -> str:
    routes = full_routes()
    match = matcher(routes)
    light, dark = gallery()
    resp = responsive(match)
    direct, direct_roles = direct_access(match)
    flows, skipped = journeys(match)
    lines = [
        "# Matrice de preuve écrans × rôles × formats (FINAL99 P13-12)",
        "",
        "Document **généré** par `python scripts/generate_screen_coverage_matrix.py` (`--check` : périmé ou non).",
        "Il ne dit que ce qu'un test **exécuté en CI** prouve ; une spec présente mais absente des workflows ne compte pas.",
        "Les droits par rôle (menus, permissions) sont dans `docs/qa/ROLE_PAGE_ACTION_MATRIX.md`.",
        "",
        "## Ce que prouve chaque colonne",
        "",
        f"- **Galerie** (`ui-gallery.spec.ts`, étape « UI gallery ») : la page s'ouvre aux 5 formats ({GALLERY_FORMATS} px), "
        "sans retour à la connexion, sans page introuvable, avec un titre h1, sans débordement horizontal de la page, "
        "sans erreur de console, et passe axe (WCAG 2.2 A/AA, aucune règle désactivée). La colonne donne le rôle utilisé.",
        "- **Sombre** : même contrôle en thème sombre, aux 5 formats.",
        "- **360/768** (`responsive.spec.ts`) : téléphone 360 px et tablette 768 px, aucun débordement, aucun élément "
        "interactif hors écran, cibles tactiles ≥ 32 px, axe.",
        "- **URL directe** (`direct-url-access.spec.ts`, job demo-journeys) : pour chaque rôle listé, l'accès direct par "
        "l'adresse donne un contenu autorisé ou un refus propre, jamais « Page introuvable. » ni « Erreur inattendue. » "
        f"({len(direct_roles)} rôles + PLATFORM_ADMIN sur ses pages ; format de bureau).",
        "- **Parcours** : specs fonctionnelles exécutées en CI qui ouvrent la page, avec les rôles qu'elles connectent. "
        "Les parcours `terrain/…` (`e2e-field`, hors ligne) sont joués en bureau, en Android émulé (Pixel 7) et en "
        "iPhone émulé (WebKit, sauf coupures réseau simulées).",
        "",
        "Abréviations : " + ", ".join(f"{v} = {k}" for k, v in ABBR.items()) + ".",
        "",
        "| Écran | Galerie | Sombre | 360/768 | URL directe | Parcours (spec : rôles) |",
        "|---|---|---|---|---|---|",
    ]
    gaps: list[str] = []
    for route in routes:
        g = fmt_roles(light.get(route, set())) or "—"
        d = "oui" if route in dark else "—"
        r = fmt_roles(resp.get(route, set())) or "—"
        u = (
            (f"{len(direct[route])} rôles" if len(direct.get(route, ())) > 2 else fmt_roles(direct[route]))
            if route in direct
            else "—"
        )
        f = (
            "<br>".join(
                f"`{label(s)}` : {fmt_roles(rs) or 'comptes créés par le test'}"
                for s, rs in sorted(flows.get(route, {}).items())
            )
            or "—"
        )
        lines.append(f"| `{route}` | {g} | {d} | {r} | {u} | {f} |")
        if g == "—" and f == "—":
            gaps.append(route)
    lines += [
        "",
        "## Écrans sans capture ni parcours",
        "",
        *(f"- `{r}`" for r in gaps),
        *([] if gaps else ["Aucun."]),
        "",
        "## Specs présentes mais non exécutées en CI",
        "",
        *(f"- `{s}`" for s in skipped),
        *([] if skipped else ["Aucune."]),
        "",
        "## Limites",
        "",
        '- Les rôles d\'un parcours sont lus dans le texte de la spec (`account("…")`, `demo("…")`, boucles de rôles) : '
        "une spec qui connecte plusieurs rôles les liste tous pour chacune de ses pages.",
        "- Un chemin construit dynamiquement autrement que par `goto(`/préfixe/${…}`)` n'est pas vu ; "
        "un clic de menu non plus. La colonne peut donc sous-estimer, jamais surestimer.",
        "- La galerie et 360/768 ne prouvent que le rendu et l'accessibilité automatique, pas l'usage au doigt sur un "
        "vrai téléphone (action du propriétaire, voir l'audit P13).",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    text = render()
    if "--check" in sys.argv:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != text:
            print(
                "matrice écrans périmée : python scripts/generate_screen_coverage_matrix.py", file=sys.stderr
            )
            return 1
        print("matrice écrans à jour")
        return 0
    TARGET.write_text(text, encoding="utf-8")
    print(f"écrit {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
