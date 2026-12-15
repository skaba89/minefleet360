/**
 * Disposition à l'écran des marqueurs d'engins proches (WCAG 2.5.8, cible d'au moins 24 px non recouverte).
 *
 * La position géographique d'un engin n'est JAMAIS modifiée : seul un décalage d'affichage en pixels est calculé.
 * Deux issues, toujours signalées à l'écran par l'appelant :
 * - écartement : les marqueurs qui se recouvrent (ou passent sous un bouton de la carte) sont poussés juste assez
 *   pour ne plus se recouvrir ; chacun garde un trait vers sa position mesurée ;
 * - regroupement : un groupe de plus de `maxSpread` engins qui se recouvrent, ou qu'on ne sait pas écarter dans
 *   le cadre de la carte, devient un seul bouton portant le nombre d'engins (tant que la carte peut zoomer).
 */

/** Marqueur à placer : (x, y) = point d'ancrage en pixels (bas-centre du marqueur, position mesurée projetée). */
export interface MarkerBox {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface MarkerCluster {
  ids: string[];
  /** Point d'ancrage du bouton de regroupement (bas-centre), moyenne des points d'ancrage des engins. */
  x: number;
  y: number;
}

export interface MarkerLayout {
  /** Décalage d'affichage (pixels) des seuls marqueurs écartés de leur position mesurée. */
  offsets: Map<string, [number, number]>;
  clusters: MarkerCluster[];
}

export interface Rect {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/** Bouton de regroupement : cercle de 44 px (zone tactile du garde-fou responsive). */
export const CLUSTER_SIZE = 44;
const ITERATIONS = 300;

function rectAt(box: MarkerBox, x: number, y: number): Rect {
  return { left: x - box.width / 2, right: x + box.width / 2, top: y - box.height, bottom: y };
}

function overlap(a: Rect, b: Rect, gap: number): boolean {
  return a.left < b.right + gap && b.left < a.right + gap && a.top < b.bottom + gap && b.top < a.bottom + gap;
}

function inside(r: Rect, bounds: Rect): boolean {
  return r.left >= bounds.left && r.right <= bounds.right && r.top >= bounds.top && r.bottom <= bounds.bottom;
}

function clusterRect(c: MarkerCluster): Rect {
  return { left: c.x - CLUSTER_SIZE / 2, right: c.x + CLUSTER_SIZE / 2, top: c.y - CLUSTER_SIZE, bottom: c.y };
}

/** Composantes connexes du graphe « se recouvrent » (union-find). */
function components(boxes: MarkerBox[], linked: (a: number, b: number) => boolean): number[][] {
  const parent = boxes.map((_, i) => i);
  const root = (i: number): number => (parent[i] === i ? i : (parent[i] = root(parent[i]!)));
  for (let a = 0; a < boxes.length; a++) {
    for (let b = a + 1; b < boxes.length; b++) if (root(a) !== root(b) && linked(a, b)) parent[root(b)] = root(a);
  }
  const groups = new Map<number, number[]>();
  boxes.forEach((_, i) => groups.set(root(i), [...(groups.get(root(i)) ?? []), i]));
  return [...groups.values()];
}

function clusterOf(members: MarkerBox[]): MarkerCluster {
  return {
    ids: members.map((m) => m.id).sort(),
    x: members.reduce((sum, m) => sum + m.x, 0) / members.length,
    y: members.reduce((sum, m) => sum + m.y, 0) / members.length,
  };
}

export function layoutMarkers(
  boxes: MarkerBox[],
  {
    gap = 4,
    maxSpread = 8,
    allowClusters,
    bounds,
    obstacles = [],
  }: {
    gap?: number;
    maxSpread?: number;
    /** Faux au zoom maximal : zoomer ne séparerait plus les engins, ils sont donc toujours écartés. */
    allowClusters: boolean;
    /** Cadre visible de la carte : un marqueur écarté n'en sort pas (s'il y était). */
    bounds?: Rect;
    /** Boutons de la carte (zoom…) : aucun marqueur n'est laissé dessous. */
    obstacles?: Rect[];
  },
): MarkerLayout {
  const sorted = [...boxes].sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const home = sorted.map((b) => rectAt(b, b.x, b.y));
  const clusters: MarkerCluster[] = [];
  const clustered = new Set<number>();
  if (allowClusters) {
    for (const group of components(sorted, (a, b) => overlap(home[a]!, home[b]!, gap))) {
      if (group.length > maxSpread) {
        clusters.push(clusterOf(group.map((i) => sorted[i]!)));
        group.forEach((i) => clustered.add(i));
      }
    }
  }

  const relax = (): { x: number[]; y: number[]; unresolved: Set<number> } => {
    const fixed = [...obstacles, ...clusters.map(clusterRect)];
    const x = sorted.map((b) => b.x);
    const y = sorted.map((b) => b.y);
    // Groupe serré (engins sur la même aire) : départ en cercle autour de leur centre, chacun du côté où il se
    // trouve, pour des traits courts qui ne se croisent pas. Les autres partent de leur position mesurée.
    const free = sorted.map((_, i) => i).filter((i) => !clustered.has(i));
    for (const group of components(free.map((i) => sorted[i]!), (a, b) => overlap(home[free[a]!]!, home[free[b]!]!, gap))) {
      if (group.length < 2) continue;
      const members = group.map((g) => free[g]!);
      const cx = members.reduce((sum, i) => sum + sorted[i]!.x, 0) / members.length;
      const cy = members.reduce((sum, i) => sum + sorted[i]!.y, 0) / members.length;
      const size = Math.max(...members.map((i) => Math.max(sorted[i]!.width, sorted[i]!.height)));
      // Deux voisins qui se touchent à peine : un petit écart suffit (pas de cercle). À partir de trois engins
      // serrés, un empilement les éloignerait davantage que le cercle.
      const reach = members.length === 2 ? size / 4 : size;
      if (members.some((i) => Math.hypot(sorted[i]!.x - cx, sorted[i]!.y - cy) > reach)) continue;
      const stride = Math.max(...members.map((i) => Math.hypot(sorted[i]!.width, sorted[i]!.height))) + gap;
      const k = members.length;
      const radius = k === 2 ? stride / 2 : stride / (2 * Math.sin(Math.PI / k));
      const angleOf = (i: number) =>
        Math.hypot(sorted[i]!.x - cx, sorted[i]!.y - cy) < 0.5 ? Number.POSITIVE_INFINITY : Math.atan2(sorted[i]!.y - cy, sorted[i]!.x - cx);
      const ordered = [...members].sort((a, b) => angleOf(a) - angleOf(b) || a - b);
      const first = angleOf(ordered[0]!);
      const start = Number.isFinite(first) ? first : -Math.PI / 2;
      // Les CENTRES des marqueurs sont sur le cercle (rayon > demi-diagonale) : aucun ne cache le point mesuré.
      ordered.forEach((i, n) => {
        const angle = start + (2 * Math.PI * n) / k;
        x[i] = cx + radius * Math.cos(angle);
        y[i] = cy + radius * Math.sin(angle) + sorted[i]!.height / 2;
      });
      // Cercle coupé par le bord de la carte : il est déplacé d'un bloc vers l'intérieur (les traits suivent).
      if (bounds && members.every((i) => inside(home[i]!, bounds))) {
        const rects = members.map((i) => rectAt(sorted[i]!, x[i]!, y[i]!));
        const left = Math.min(...rects.map((r) => r.left));
        const right = Math.max(...rects.map((r) => r.right));
        const top = Math.min(...rects.map((r) => r.top));
        const bottom = Math.max(...rects.map((r) => r.bottom));
        const shiftX = left < bounds.left ? bounds.left - left : right > bounds.right ? bounds.right - right : 0;
        const shiftY = top < bounds.top ? bounds.top - top : bottom > bounds.bottom ? bounds.bottom - bottom : 0;
        for (const i of members) {
          x[i]! += shiftX;
          y[i]! += shiftY;
        }
      }
    }
    const movable = sorted.map((_, i) => i).filter((i) => !clustered.has(i));
    const keepInside = movable.map((i) => (bounds ? inside(home[i]!, bounds) : false));
    const push = (i: number, other: Rect, share: number): boolean => {
      const box = sorted[i]!;
      const r = rectAt(box, x[i]!, y[i]!);
      if (!overlap(r, other, gap)) return false;
      const dx = (r.left + r.right) / 2 - (other.left + other.right) / 2;
      const dy = (r.top + r.bottom) / 2 - (other.top + other.bottom) / 2;
      const penX = (r.right - r.left + other.right - other.left) / 2 + gap - Math.abs(dx);
      const penY = (r.bottom - r.top + other.bottom - other.top) / 2 + gap - Math.abs(dy);
      // Axe de moindre recouvrement : le plus petit déplacement qui sépare les deux cibles.
      if (penX < penY) x[i]! += (dx >= 0 ? 1 : -1) * (penX * share + 0.01);
      else y[i]! += (dy >= 0 ? 1 : -1) * (penY * share + 0.01);
      return true;
    };
    for (let pass = 0; pass < ITERATIONS; pass++) {
      let moved = false;
      for (let a = 0; a < movable.length; a++) {
        const i = movable[a]!;
        for (let b = a + 1; b < movable.length; b++) {
          const j = movable[b]!;
          const rj = rectAt(sorted[j]!, x[j]!, y[j]!);
          const ri = rectAt(sorted[i]!, x[i]!, y[i]!);
          if (push(i, rj, 0.5)) {
            push(j, ri, 0.5);
            moved = true;
          }
        }
        for (const other of fixed) if (push(i, other, 1)) moved = true;
        if (bounds && keepInside[a]) {
          const box = sorted[i]!;
          const nx = Math.min(Math.max(x[i]!, bounds.left + box.width / 2), bounds.right - box.width / 2);
          const ny = Math.min(Math.max(y[i]!, bounds.top + box.height), bounds.bottom);
          if (nx !== x[i] || ny !== y[i]) {
            x[i] = nx;
            y[i] = ny;
          }
        }
      }
      if (!moved) break;
    }
    const unresolved = new Set<number>();
    for (let a = 0; a < movable.length; a++) {
      const i = movable[a]!;
      const ri = rectAt(sorted[i]!, x[i]!, y[i]!);
      for (let b = a + 1; b < movable.length; b++) {
        const j = movable[b]!;
        if (overlap(ri, rectAt(sorted[j]!, x[j]!, y[j]!), 0)) unresolved.add(i).add(j);
      }
      if (fixed.some((other) => overlap(ri, other, 0))) unresolved.add(i);
    }
    return { x, y, unresolved };
  };

  let result = relax();
  if (allowClusters && result.unresolved.size > 0) {
    // Écartement impossible dans le cadre (coin de carte, bouton) : regrouper les engins qui se recouvraient.
    for (const group of components(sorted, (a, b) => overlap(home[a]!, home[b]!, gap))) {
      if (group.some((i) => result.unresolved.has(i)) && group.length > 1 && !group.some((i) => clustered.has(i))) {
        clusters.push(clusterOf(group.map((i) => sorted[i]!)));
        group.forEach((i) => clustered.add(i));
      }
    }
    result = relax();
  }

  const offsets = new Map<string, [number, number]>();
  sorted.forEach((b, i) => {
    if (clustered.has(i)) return;
    const dx = result.x[i]! - b.x;
    const dy = result.y[i]! - b.y;
    if (Math.hypot(dx, dy) >= 0.5) offsets.set(b.id, [dx, dy]);
  });
  return { offsets, clusters };
}
